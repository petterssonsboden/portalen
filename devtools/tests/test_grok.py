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
        if body.get("model") == "trasig":
            out, code = {"error": {"message": "The model trasig does not exist"}}, 404
        else:
            out, code = {"choices": [{"message": {"role": "assistant", "content": "Svar från låtsas-Grok: höj priset på falukorv."}}]}, 200
        raw = json.dumps(out).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
srv = HTTPServer(("127.0.0.1", 8097), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
c = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
c.execute("INSERT INTO settings(key,value) VALUES('ai_xbase','http://127.0.0.1:8097') ON CONFLICT(key) DO UPDATE SET value=excluded.value")
c.execute("DELETE FROM settings WHERE key IN ('ai_provider','ai_xkey','ai_xmodel','ai_key')"); c.commit(); c.close()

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
    # inställningsrutan
    pg.goto(B + "/?app=1#insights"); pg.wait_for_timeout(1500)
    pg.evaluate("document.querySelector('#dlgInSet').showModal ? (window.openInsightSettings ? window.openInsightSettings() : null) : null")
    ok = pg.evaluate("!!document.querySelector('#isForm [name=provider]') && !!document.querySelector('#isForm [name=xai_key]') && !!document.querySelector('#isForm [name=xai_model]') && !!document.querySelector('#isClearX')")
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
