"""MCP-tjänsten (mcpserver.py) och MCP-anslutningarna i Portalen (mcp.py, /admin/mcp).
Portalen körs på port 8099 (testkopia, PS_TEST_DIR). MCP-tjänsten startas här på 127.0.0.1:8766 mot testkopians databas.
Inget går ut på internet, inget skrivs till Fortnox."""
import json, os, re, sqlite3, subprocess, sys, time, urllib.error, urllib.request
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

B = "http://127.0.0.1:8099"; DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live"); PORT = 8766
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status,j]}"""
DB = os.path.join(DST, "lager.db")
T = date.today()
c = sqlite3.connect(DB, timeout=20)
c.execute("INSERT INTO settings(key,value) VALUES('mcp_port',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(PORT),))
c.execute("INSERT INTO settings(key,value) VALUES('ai_key','sk-ant-HEMLIGNYCKEL1234567890') ON CONFLICT(key) DO UPDATE SET value=excluded.value")
c.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, sales_price, active) VALUES('MC1','MCP-KORV 500G','st',50,1)")
c.execute("INSERT OR REPLACE INTO fx_customers(customer_number, name, price_list, email, phone) VALUES('MCK1','MCP-butiken','MCPKEDJA','hemlig@butik.se','070-1234567')") if {"email", "phone", "price_list"} <= {r[1] for r in c.execute("PRAGMA table_info(fx_customers)")} else \
    c.execute("INSERT OR REPLACE INTO fx_customers(customer_number, name, price_list) VALUES('MCK1','MCP-butiken','MCPKEDJA')")
for i, n in enumerate((10, 20)):
    d = (T - timedelta(days=3 + 7 * i)).isoformat()
    c.execute("INSERT OR REPLACE INTO fx_orders(doc, customer_number, customer_name, order_date, delivery_date, cancelled) VALUES(?,?,?,?,?,0)", (f"MCO{i}", "MCK1", "MCP-butiken", d, d))
    c.execute("DELETE FROM fx_order_rows WHERE doc=?", (f"MCO{i}",))
    c.execute("INSERT INTO fx_order_rows(doc, article_number, description, unit, ordered, delivered, price, total) VALUES(?,?,?,?,?,?,?,?)", (f"MCO{i}", "MC1", "MCP-KORV 500G", "st", n, n, 50, n * 50))
c.commit(); c.close()

env = {**os.environ, "LAGER_DB": DB, "PYTHONDONTWRITEBYTECODE": "1"}
proc = subprocess.Popen([sys.executable, os.path.join(SRC, "mcpserver.py"), "--port", str(PORT)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
U = f"http://127.0.0.1:{PORT}"
for _ in range(50):
    try:
        urllib.request.urlopen(U + "/health", timeout=0.5); break
    except Exception:
        time.sleep(0.2)


def rpc(tok, method, params=None, mid=1, headers=None, raw=None):
    body = raw if raw is not None else json.dumps({"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}}).encode()
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **({"Authorization": "Bearer " + tok} if tok else {}), **(headers or {})}
    try:
        with urllib.request.urlopen(urllib.request.Request(U + "/mcp", data=body, method="POST", headers=h), timeout=20) as r:
            t = r.read(); return r.status, (json.loads(t) if t else None)
    except urllib.error.HTTPError as e:
        t = e.read(); return e.code, (json.loads(t) if t else None)


chk = {}
try:
    st, hl = 0, None
    with urllib.request.urlopen(U + "/health", timeout=2) as r:
        st, hl = r.status, json.loads(r.read())
    chk["tjänsten startar som egen process och svarar på /health"] = st == 200 and hl["ok"] is True
    src = open(os.path.join(SRC, "mcpserver.py"), encoding="utf-8").read()
    chk["tjänsten binder bara 127.0.0.1 och läser affärsdata skrivskyddat (mode=ro)"] = 'ThreadingHTTPServer(("127.0.0.1", port)' in src and "mode=ro" in src and "0.0.0.0" not in src
    chk["tjänsten har inga Fortnox-anrop och inga externa adresser"] = not re.search(r"import fortnox|fortnox\.|urlopen|https://", src)
    with sync_playwright() as p:
        b = p.chromium.launch(); errs = []
        pg = b.new_context(viewport={"width": 1300, "height": 950}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(B + "/?app=1")
        A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
        A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
        st, ov = A("GET", "/api/mcp")
        chk["Portalen: tjänsten syns som Kör, adressen är lokal"] = st == 200 and ov["service"]["running"] is True and ov["url"] == f"http://127.0.0.1:{PORT}/mcp" and ov["write_tools"] == []
        chk["Portalen: namn och känd AI-tjänst krävs"] = A("POST", "/api/mcp", {"name": "", "provider": "chatgpt"})[0] == 400 and A("POST", "/api/mcp", {"name": "X", "provider": "okänd"})[0] == 400
        st, n1 = A("POST", "/api/mcp", {"name": "ChatGPT test", "provider": "chatgpt"})
        tok1 = n1["token"]; c1 = n1["connection"]
        chk["ny anslutning: nyckel visas en gång, bara system och dokumentation från start, skriv låst"] = st == 201 and tok1.startswith("psmcp_") and c1["areas"] == ["system", "dokumentation"] and set(c1["tools"]) == {"portalen_status", "dokument_lista", "dokument_las"} and c1["write"] is False
        st, ov = A("GET", "/api/mcp")
        chk["nyckeln sparas bara som kontrollsumma och visas aldrig igen"] = tok1 not in json.dumps(ov) and "token_hash" not in json.dumps(ov)
        cdb = sqlite3.connect(DB); hs = cdb.execute("SELECT token_hash FROM mcp_connections WHERE id=?", (c1["id"],)).fetchone()[0]; cdb.close()
        chk["…i databasen står sha256, inte nyckeln"] = len(hs) == 64 and tok1 not in hs
        st, n2 = A("POST", "/api/mcp", {"name": "Grok test", "provider": "grok"}); tok2 = n2["token"]; c2 = n2["connection"]
        # protokollet
        st, ini = rpc(tok1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
        chk["MCP: initialize svarar med protokoll, verktygsstöd och instruktioner"] = st == 200 and ini["result"]["protocolVersion"] == "2025-06-18" and "tools" in ini["result"]["capabilities"] and "exkl. moms" in ini["result"]["instructions"]
        st, nt = rpc(tok1, "notifications/initialized", raw=json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode())
        chk["MCP: notis får 202 utan svar"] = st == 202 and nt is None
        st, tl = rpc(tok1, "tools/list")
        names = [t["name"] for t in tl["result"]["tools"]]
        chk["MCP: tools/list visar bara anslutningens verktyg, alla märkta som läsande"] = sorted(names) == ["dokument_las", "dokument_lista", "portalen_status"] and all(t["annotations"]["readOnlyHint"] for t in tl["result"]["tools"])
        st, r = rpc(tok1, "tools/call", {"name": "portalen_status", "arguments": {}})
        chk["MCP: portalen_status ger modulerna med källa och tid"] = st == 200 and r["result"]["isError"] is False and any(m["modul"] == "mcpserver" for m in r["result"]["structuredContent"]["moduler"]) and r["result"]["structuredContent"]["hamtad"]
        st, r = rpc(tok1, "tools/call", {"name": "dokument_las", "arguments": {"namn": "CLAUDE.md"}})
        txt = json.dumps(r, ensure_ascii=False)
        chk["MCP: dokument läses utan sökvägar, adresser, testlösenord och nycklar"] = st == 200 and r["result"]["isError"] is False and "Admin12345" not in txt and "C:\\\\Users" not in txt and "Petterssons-dev" not in txt and "Kontrollerad driftsättning" in txt
        st, r = rpc(tok1, "tools/call", {"name": "dokument_las", "arguments": {"namn": "../lager.db"}})
        chk["MCP: bara dokument i listan går att läsa (inga sökvägar)"] = st == 200 and r["result"]["isError"] is True
        st, r = rpc(tok1, "tools/call", {"name": "forsaljning_per_kedja", "arguments": {}})
        chk["behörighet: verktyg utanför anslutningens områden finns inte för den"] = st == 200 and r["error"]["code"] == -32602
        st, r = rpc(tok1, "tools/call", {"name": "portalen_status", "arguments": {"sql": "DELETE FROM users"}})
        chk["behörighet: okända argument avvisas"] = r["error"]["code"] == -32602
        # affärsdata kryssas i aktivt, per anslutning
        st, u2 = A("PUT", f"/api/mcp/{c2['id']}", {"areas": ["system", "forsaljning"], "tools": ["forsaljning_per_kedja", "forsaljning_per_period", "toppartiklar", "dokument_las"]})
        chk["behörighet: verktyg kräver att området är valt (dokument_las utan dokumentation tas bort)"] = st == 200 and "dokument_las" not in u2["connection"]["tools"] and "forsaljning_per_kedja" in u2["connection"]["tools"]
        st, r = rpc(tok2, "tools/call", {"name": "forsaljning_per_kedja", "arguments": {"fran": (T - timedelta(days=60)).isoformat()}})
        rows = {x["kedja"]: x for x in r["result"]["structuredContent"]["rader"]}
        if rows.get("MCPKEDJA", {}).get("belopp_kr") != 1500: print("per kedja:", json.dumps(r, ensure_ascii=False)[:800])
        chk["MCP: försäljning per kedja räknas i Python med Portalens regler (MCPKEDJA 1 500 kr)"] = rows.get("MCPKEDJA", {}).get("belopp_kr") == 1500 and rows["MCPKEDJA"]["ordrar"] == 2 and "exkl. moms" in r["result"]["structuredContent"]["definition"].lower()
        st, r = rpc(tok2, "tools/call", {"name": "forsaljning_per_period", "arguments": {"fran": (T - timedelta(days=60)).isoformat(), "per": "vecka", "kedja": "MCPKEDJA"}})
        chk["MCP: försäljning per vecka för en kedja"] = r["result"]["structuredContent"]["summa_kr"] == 1500 and len(r["result"]["structuredContent"]["rader"]) == 2
        st, r = rpc(tok2, "tools/call", {"name": "forsaljning_per_period", "arguments": {"fran": "igår"}})
        chk["MCP: felaktigt datum ger begripligt fel, inget krasch"] = r["result"]["isError"] is True and "ÅÅÅÅ-MM-DD" in r["result"]["content"][0]["text"]
        allt = json.dumps([rpc(tok2, "tools/call", {"name": n, "arguments": {}})[1] for n in ("forsaljning_per_kedja", "toppartiklar", "portalen_status")])
        chk["informationssäkerhet: inga kundnamn, e-post, telefon eller API-nycklar i några svar"] = "MCP-butiken" not in allt and "hemlig@butik.se" not in allt and "070-1234567" not in allt and "HEMLIGNYCKEL" not in allt and "sk-ant" not in allt
        st, r = rpc(tok1, "tools/call", {"name": "forsaljning_per_kedja", "arguments": {}})
        chk["anslutningarna är åtskilda: ChatGPT-anslutningen når fortfarande inte försäljning"] = r["error"]["code"] == -32602
        # nyckel, avstängning, återkallelse
        chk["autentisering: utan nyckel 401"] = rpc(None, "tools/list")[0] == 401
        chk["autentisering: fel nyckel 401"] = rpc("psmcp_fel", "tools/list")[0] == 401
        chk["säkerhet: anrop med främmande Origin eller Host nekas (DNS-rebinding)"] = rpc(tok1, "tools/list", headers={"Origin": "https://evil.example"})[0] == 403 and rpc(tok1, "tools/list", headers={"Host": "evil.example"})[0] == 403
        A("PUT", f"/api/mcp/{c1['id']}", {"enabled": False})
        chk["avstängning: avstängd anslutning nekas direkt (403) – den andra fungerar"] = rpc(tok1, "tools/list")[0] == 403 and rpc(tok2, "tools/list")[0] == 200
        A("PUT", f"/api/mcp/{c1['id']}", {"enabled": True})
        st, rot = A("POST", f"/api/mcp/{c1['id']}/nyckel")
        chk["ny nyckel: den gamla slutar gälla, den nya fungerar"] = rpc(tok1, "tools/list")[0] == 401 and rpc(rot["token"], "tools/list")[0] == 200
        st, te = A("POST", f"/api/mcp/{c2['id']}/test")
        chk["Testa anslutning: riktigt anrop med anslutningens behörigheter"] = st == 200 and te["ok"] is True and sorted(te["tools"]) == ["forsaljning_per_kedja", "forsaljning_per_period", "toppartiklar"]
        cdb = sqlite3.connect(DB); th = cdb.execute("SELECT test_hash FROM mcp_connections WHERE id=?", (c2["id"],)).fetchone()[0]; cdb.close()
        chk["Testa anslutning: testnyckeln tas bort direkt efteråt"] = th == ""
        A("DELETE", f"/api/mcp/{c2['id']}")
        chk["återkallelse: nyckeln slutar gälla för gott och går inte att aktivera igen"] = rpc(tok2, "tools/list")[0] == 401 and A("PUT", f"/api/mcp/{c2['id']}", {"enabled": True})[0] == 400
        st, lg = A("GET", f"/api/mcp/logg?id={c2['id']}")
        chk["logg: varje anrop loggas per anslutning med verktyg, resultat och tid – aldrig nyckel eller svar"] = st == 200 and any(x["tool"] == "forsaljning_per_kedja" and x["ok"] == 1 for x in lg["rows"]) and any(x["ok"] == 0 for x in lg["rows"]) and tok2 not in json.dumps(lg) and "MCPKEDJA" not in json.dumps(lg)
        st, ov = A("GET", "/api/mcp"); cc = {x["id"]: x for x in ov["connections"]}
        chk["översikten: senaste aktivitet, antal anrop och senaste fel per anslutning"] = cc[c2["id"]]["calls"] >= 5 and cc[c2["id"]]["last_used"] and cc[c2["id"]]["last_error"] and cc[c2["id"]]["revoked"] is True
        # skrivskydd
        ro = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        try:
            ro.execute("DELETE FROM fx_orders"); wrote = True
        except sqlite3.OperationalError:
            wrote = False
        chk["skrivskydd: tjänstens dataanslutning kan inte skriva"] = wrote is False
        # sidan
        pg.goto(B + "/admin/mcp"); pg.wait_for_timeout(1800); t = pg.inner_text("body")
        chk["sidan MCP-anslutningar: tjänst, anslutningar, verktyg, områden, logg och knappar"] = all(x in t for x in ("Kör", "ChatGPT test", "Testa anslutning", "Stäng av", "Ny nyckel", "Återkalla", "Kunskapsområden", "Tillåtna verktyg", "Återkallad")) and "psmcp_" not in t
        pg.fill("#nName", "Claude Code test"); pg.select_option("#nProv", "claude_code"); pg.click("#nAdd"); pg.wait_for_timeout(1500)
        t = pg.inner_text("body")
        chk["sidan: ny anslutning visar nyckeln en gång och installationsguiden med kopieringsbart kommando"] = "visas bara nu" in t and "claude mcp add --transport http portalen" in t and pg.locator(".tok [data-copy]").count() >= 2
        pg.click("#tokDone"); pg.wait_for_timeout(500)
        chk["sidan: nyckeln försvinner när man trycker Klar"] = "psmcp_" not in pg.inner_text("body")
        pg.locator(".cn", has_text="ChatGPT test").locator("[data-act=test]").click(); pg.wait_for_timeout(2000)
        chk["sidan: Testa anslutning visar resultatet"] = "Anslutningen fungerar" in pg.locator(".cn", has_text="ChatGPT test").inner_text()
        pg.screenshot(path="/tmp/mcp_admin.png", full_page=True)
        pg.goto(B + "/admin/system"); pg.wait_for_timeout(1200); pg.fill("#q", "mcp"); pg.wait_for_timeout(300)
        chk["Systemadministration: MCP-anslutningar finns under AI"] = "MCP-anslutningar" in pg.inner_text("#body")
        chk["inga JS-fel"] = not errs
        if errs: print("JS-fel:", errs[:3])
        b.close()
    proc.terminate(); proc.wait(5)
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_context(viewport={"width": 1300, "height": 950}).new_page(); pg.goto(B + "/?app=1")
        A = lambda m, u, body=None: pg.evaluate(P, [m, u, body]); A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
        st, ov = A("GET", "/api/mcp"); st2, me = A("GET", "/api/me")
        chk["tjänsten stoppad: Portalen fungerar som vanligt och visar Kör inte"] = st == 200 and ov["service"]["running"] is False and st2 == 200
        st, s1 = A("POST", "/api/mcp/tjanst", {"action": "start"})
        chk["Starta från Portalen: tjänsten startas som egen process och svarar"] = st == 200 and s1["service"]["running"] is True and s1["service"]["pid"]
        tokS = A("POST", "/api/mcp", {"name": "Start-test", "provider": "other"})[1]["token"]
        chk["…och tar emot MCP-anrop"] = rpc(tokS, "tools/list")[0] == 200
        st, s2 = A("POST", "/api/mcp/tjanst", {"action": "start"})
        chk["Starta när den redan kör: ingen andra process"] = st == 200 and s2.get("already") is True
        st, s3 = A("POST", "/api/mcp/tjanst", {"action": "stop"})
        chk["Stoppa från Portalen: tjänsten stannar, Portalen kör vidare"] = st == 200 and s3["service"]["running"] is False and A("GET", "/api/me")[0] == 200
        st, s4 = A("POST", "/api/mcp/tjanst", {"autostart": True})
        chk["Starta automatiskt: inställningen sparas (av som standard)"] = ov.get("autostart") is False and st == 200 and s4["autostart"] is True and A("POST", "/api/mcp/tjanst", {"autostart": False})[1]["autostart"] is False
        chk["okänd åtgärd avvisas"] = A("POST", "/api/mcp/tjanst", {"action": "rm -rf"})[0] == 400
        pg.goto(B + "/admin/mcp"); pg.wait_for_timeout(1500)
        chk["sidan: knappen Starta och valet Starta automatiskt finns"] = pg.is_visible("#svcStart") and pg.is_visible("#svcAuto")
        pg.click("#svcStart"); pg.wait_for_timeout(3500)
        chk["sidan: Starta startar tjänsten och visar Kör och Stoppa"] = pg.is_visible("#svcStop") and "Kör" in pg.inner_text(".ps-card")
        pg.click("#svcStop"); pg.wait_for_timeout(3500)
        chk["sidan: Stoppa stoppar tjänsten"] = pg.is_visible("#svcStart")
        b.close()
finally:
    if proc.poll() is None:
        proc.terminate()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
