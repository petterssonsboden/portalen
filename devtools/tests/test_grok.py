"""Grok (xAI) som valbar AI-motor. En låtsas-xAI-server på 127.0.0.1:8097 tar emot anropet – inget går ut på internet.
Appen körs på port 8099 (testkopia, PS_TEST_DIR)."""
import json, os, sqlite3, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from playwright.sync_api import sync_playwright

B = "http://127.0.0.1:8099"; DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
got = []
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        got.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body, "xkey": self.headers.get("x-api-key")})
        if self.path == "/v1/responses":   # låtsas-OpenAI (Responses API)
            out, code = ({"error": {"message": "The model trasig does not exist"}}, 404) if body.get("model") == "trasig" else \
                ({"output": [{"type": "reasoning", "summary": []}, {"type": "message", "content": [{"type": "output_text", "text": "Svar från låtsas-OpenAI: följ upp skinkan."}]}], "usage": {"input_tokens": 321, "output_tokens": 45}}, 200)
        elif body.get("model") == "trasig":
            out, code = {"error": {"message": "The model trasig does not exist"}}, 404
        else:
            out, code = {"choices": [{"message": {"role": "assistant", "content": "Svar från låtsas-Grok: höj priset på falukorv."}}]}, 200
        raw = json.dumps(out).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
srv = HTTPServer(("127.0.0.1", 8097), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
c = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
c.execute("INSERT INTO settings(key,value) VALUES('ai_xbase','http://127.0.0.1:8097') ON CONFLICT(key) DO UPDATE SET value=excluded.value")
c.execute("INSERT INTO settings(key,value) VALUES('ai_obase','http://127.0.0.1:8097') ON CONFLICT(key) DO UPDATE SET value=excluded.value")
c.execute("DELETE FROM settings WHERE key IN ('ai_provider','ai_xkey','ai_xmodel','ai_key','ai_okey','ai_omodel','ai_enabled','ai_daily_max_calls')"); c.commit(); c.close()

chk = {}
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1300, "height": 950}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1")
    A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    ask = lambda: A("POST", "/api/lonsamhet/fraga", {"question": "Vad ska vi göra?"})
    st, d = ask()
    E = lambda d: (d or {}).get("error") or ""
    chk["standard är Claude – utan nyckel sägs det tydligt"] = "Anthropic" in E(d) and not got
    chk["okänd motor stoppas"] = A("PUT", "/api/insikter/settings", {"provider": "chatgpt"})[0] == 400
    chk["Anthropic-nyckel godtas inte som xAI-nyckel"] = A("PUT", "/api/insikter/settings", {"xai_key": "sk-ant-" + "a" * 40})[0] == 400
    st, d = A("PUT", "/api/insikter/settings", {"provider": "xai"})
    chk["Grok vald"] = st == 200 and d["settings"]["provider"] == "xai" and d["settings"]["has_ai_key"] is False
    st, d = ask()
    chk["Grok utan nyckel: tydligt fel, inget anrop"] = "xAI-nyckel" in E(d) and not got
    A("PUT", "/api/insikter/settings", {"xai_key": "xai-" + "T" * 40})
    st, d = ask()
    chk["Grok utan modellnamn: tydligt fel – modellen gissas aldrig"] = "modell" in E(d).lower() and not got
    st, d = A("PUT", "/api/insikter/settings", {"xai_model": "grok-test"})
    chk["nyckeln visas aldrig, bara att den finns"] = d["settings"]["has_xai_key"] is True and "TTTT" not in json.dumps(d)
    st, d = ask()
    g = got[-1] if got else {}
    chk["frågan går till xAI:s chat completions med Bearer-nyckel"] = st == 200 and g.get("path") == "/v1/chat/completions" and g.get("auth") == "Bearer xai-" + "T" * 40 and g.get("xkey") is None
    chk["modell, systemtext och fråga skickas"] = g.get("body", {}).get("model") == "grok-test" and [m["role"] for m in g["body"]["messages"]] == ["system", "user"] and "Vad ska vi göra?" in g["body"]["messages"][1]["content"]
    chk["svaret visas"] = "låtsas-Grok" in (d.get("answer") or "") and not d.get("error")
    A("PUT", "/api/insikter/settings", {"xai_model": "trasig"})
    st, d = ask()
    chk["fel från xAI visas begripligt"] = "Grok (xAI) svarade 404" in E(d) and "does not exist" in E(d)
    A("PUT", "/api/insikter/settings", {"xai_model": "grok-test", "provider": "anthropic"}); n = len(got)
    chk["byter man tillbaka till Claude går inget till xAI"] = "Anthropic" in E(ask()[1]) and len(got) == n
    # OpenAI via AI-gatewayen (Mattias 2026-12-08): Responses API, logg per anrop, avstängning och dygnsgräns
    st, d = A("PUT", "/api/insikter/settings", {"provider": "openai"})
    chk["OpenAI går att välja som motor"] = st == 200 and d["settings"]["provider"] == "openai" and d["settings"]["ai_name"] == "OpenAI" and d["settings"]["has_ai_key"] is False
    n = len(got); st, d = ask()
    chk["OpenAI utan nyckel: tydligt fel, inget anrop"] = "OpenAI-nyckel" in E(d) and len(got) == n
    chk["Anthropic- och xAI-nyckel godtas inte som OpenAI-nyckel"] = A("PUT", "/api/insikter/settings", {"openai_key": "sk-ant-" + "a" * 40})[0] == 400 and A("PUT", "/api/insikter/settings", {"openai_key": "xai-" + "a" * 40})[0] == 400
    A("PUT", "/api/insikter/settings", {"openai_key": "sk-proj-" + "Q" * 40}); st, d = ask()
    chk["OpenAI utan modellnamn: tydligt fel – modellen gissas aldrig"] = "OpenAI-modell" in E(d) and len(got) == n
    st, d = A("PUT", "/api/insikter/settings", {"openai_model": "gpt-test"})
    chk["OpenAI-nyckeln visas aldrig, bara att den finns"] = d["settings"]["has_openai_key"] is True and "QQQQ" not in json.dumps(d)
    st, d = ask(); g = got[-1]
    chk["frågan går till OpenAI:s Responses API med Bearer-nyckel, systemtexten som instructions och frågan som input"] = st == 200 and g["path"] == "/v1/responses" and g["auth"] == "Bearer sk-proj-" + "Q" * 40 and g["body"]["model"] == "gpt-test" and "Vad ska vi göra?" in g["body"]["input"] and len(g["body"]["instructions"]) > 20 and g["body"]["max_output_tokens"] >= 16
    chk["svaret från OpenAI visas (resonemangsdelen hoppas över)"] = "låtsas-OpenAI" in (d.get("answer") or "") and not d.get("error")
    st, lg = A("GET", "/api/insikter/ai-logg"); r0 = (lg.get("rows") or [{}])[0]
    chk["AI-loggen: anropet loggas med leverantör, modell, funktion, tokens och svarstid – aldrig fråga, svar eller nyckel"] = st == 200 and r0.get("provider") == "openai" and r0.get("model") == "gpt-test" and r0.get("ok") == 1 and r0.get("in_tokens") == 321 and r0.get("out_tokens") == 45 and "profit" in (r0.get("function") or "") and r0.get("ms") is not None and "Vad ska vi" not in json.dumps(lg) and "låtsas" not in json.dumps(lg) and "QQQQ" not in json.dumps(lg)
    chk["AI-loggen: Grok-anropen och felet från xAI finns också där"] = any(x["provider"] == "xai" and x["ok"] == 1 for x in lg["rows"]) and any(x["provider"] == "xai" and x["ok"] == 0 and "404" in x["error"] for x in lg["rows"])
    A("PUT", "/api/insikter/settings", {"openai_model": "trasig"}); st, d = ask()
    chk["fel från OpenAI visas begripligt"] = "OpenAI svarade 404" in E(d) and "does not exist" in E(d)
    A("PUT", "/api/insikter/settings", {"openai_model": "gpt-test", "ai_enabled": False}); n = len(got); st, d = ask()
    chk["avstängning: AI-funktionerna går att stänga av direkt – inget skickas"] = "avstängda" in E(d) and len(got) == n
    A("PUT", "/api/insikter/settings", {"ai_enabled": True, "ai_daily_max_calls": "1"}); st, d = ask()
    chk["dygnsgräns: över gränsen stoppas anropet – inget skickas"] = "gräns" in E(d).lower() and len(got) == n and A("PUT", "/api/insikter/settings", {"ai_daily_max_calls": "massor"})[0] == 400
    st, d = A("PUT", "/api/insikter/settings", {"ai_daily_max_calls": "500", "provider": "anthropic"})
    chk["dagens förbrukning visas i inställningarna"] = d["settings"]["ai_usage"]["calls"] >= 4 and d["settings"]["ai_usage"]["limit"] == 500 and d["settings"]["ai_usage"]["enabled"] is True
    A("PUT", "/api/insikter/settings", {"clear_openai_key": True})
    chk["OpenAI-nyckeln går att ta bort"] = A("GET", "/api/insikter")[1]["settings"]["has_openai_key"] is False
    # inställningsrutan
    pg.goto(B + "/?app=1#insights"); pg.wait_for_timeout(1500)
    pg.evaluate("document.querySelector('#dlgInSet').showModal ? (window.openInsightSettings ? window.openInsightSettings() : null) : null")
    ok = pg.evaluate("!!document.querySelector('#isForm [name=provider]') && !!document.querySelector('#isForm [name=xai_key]') && !!document.querySelector('#isForm [name=xai_model]') && !!document.querySelector('#isClearX') && !!document.querySelector('#isForm [name=openai_key]') && !!document.querySelector('#isForm [name=openai_model]') && !!document.querySelector('#isForm [name=ai_daily_max_calls]') && !!document.querySelector('#isForm [name=ai_enabled]') && !!document.querySelector('#isClearO') && [...document.querySelectorAll('#isForm [name=provider] option')].map(o => o.value).join() === 'anthropic,xai,openai'")
    chk["inställningsrutan har val av motor, xAI-nyckel och modell"] = ok
    A("PUT", "/api/insikter/settings", {"clear_xai_key": True})
    chk["xAI-nyckeln går att ta bort"] = A("GET", "/api/insikter")[1]["settings"]["has_xai_key"] is False
    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    b.close()
srv.shutdown()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
