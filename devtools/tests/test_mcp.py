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

# låtsas-Entra: egen RSA-nyckel och en lokal JWKS-server (inget går till Microsoft)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import threading, test_entra
from http.server import BaseHTTPRequestHandler, HTTPServer
KN, KE, KD = test_entra.rsa_key()
class JW(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        raw = json.dumps({"keys": [test_entra.jwk(KN, KE, "kid1")]}).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
jws = HTTPServer(("127.0.0.1", 8768), JW); threading.Thread(target=jws.serve_forever, daemon=True).start()
TEN, APP, CLI = "11111111-2222-3333-4444-555555555555", "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "cccccccc-0000-0000-0000-000000000001"
def etok(**kw):
    n = time.time()
    return test_entra.sign({"iss": f"https://login.microsoftonline.com/{TEN}/v2.0", "tid": TEN, "aud": APP, "exp": n + 3600, "nbf": n - 5, "scp": "mcp.read", "preferred_username": "mattias@exempel.se", "oid": "0a0a0a0a-1111-2222-3333-444444444444", "azp": CLI, **kw}, KN, KD, "kid1")

env = {**os.environ, "LAGER_DB": DB, "PYTHONDONTWRITEBYTECODE": "1", "PS_MCP_JWKS_URL": "http://127.0.0.1:8768/keys"}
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
    chk["tjänsten har inga Fortnox-anrop och inga externa adresser"] = not re.search(r"import fortnox|fortnox\.|https://", src) and all(h.startswith(("127.0.0.1", "localhost", "{")) for h in re.findall(r'http://([^"\']*)', src))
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
        chk["ny anslutning: nyckel visas en gång, bara system och dokumentation från start, skriv låst"] = st == 201 and tok1.startswith("psmcp_") and c1["areas"] == ["system", "dokumentation"] and set(c1["tools"]) == {"portalen_status", "driftstatus", "utvecklingsuppgifter", "dokument_lista", "dokument_las"} and c1["write"] is False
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
        chk["MCP: tools/list visar bara anslutningens verktyg, alla märkta som läsande"] = sorted(names) == ["dokument_las", "dokument_lista", "driftstatus", "portalen_status", "utvecklingsuppgifter"] and all(t["annotations"]["readOnlyHint"] for t in tl["result"]["tools"])
        st, r = rpc(tok1, "tools/call", {"name": "portalen_status", "arguments": {}})
        chk["MCP: portalen_status ger modulerna med källa och tid"] = st == 200 and r["result"]["isError"] is False and any(m["modul"] == "mcpserver" for m in r["result"]["structuredContent"]["moduler"]) and r["result"]["structuredContent"]["hamtad"]
        st, r = rpc(tok1, "tools/call", {"name": "driftstatus", "arguments": {}}); dr = r["result"]["structuredContent"]
        chk["MCP: driftstatus ger säkerhetskopia, Fortnox, bakgrundsjobb, notiser, MCP och tunnel – utan nycklar"] = st == 200 and r["result"]["isError"] is False and {"sakerhetskopia", "fortnox", "bakgrundsjobb", "oppna_notiser", "mcp_tjanst", "openai_tunnel"} <= set(dr) and any(j["jobb"] == "backup:_loop" for j in dr["bakgrundsjobb"]) and "HEMLIG" not in json.dumps(r)
        st, r = rpc(tok1, "tools/call", {"name": "utvecklingsuppgifter", "arguments": {}}); du = r["result"]["structuredContent"]
        chk["MCP: utvecklingsuppgifter ger projektstatus per modul, nästa steg, väntande installationer och beslut"] = st == 200 and r["result"]["isError"] is False and len(du["moduler"]) > 5 and all(k in du for k in ("nasta", "hinder", "vantar_pa_installation", "beslut_som_vantar")) and "Admin12345" not in json.dumps(r, ensure_ascii=False)
        st, r = rpc(tok1, "tools/call", {"name": "utvecklingsuppgifter", "arguments": {"status": "not_started"}})
        chk["MCP: utvecklingsuppgifter kan filtreras på status"] = all(t["status"] == "not_started" for m in r["result"]["structuredContent"]["moduler"] for t in m["uppgifter"]) and any(m["uppgifter"] for m in r["result"]["structuredContent"]["moduler"])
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
        # ---- inloggning via Microsoft Entra ID (OAuth)
        st, wk = 0, None
        try:
            urllib.request.urlopen(U + "/.well-known/oauth-protected-resource", timeout=3)
        except urllib.error.HTTPError as e:
            st = e.code
        chk["Entra: utan inställning finns ingen OAuth-metadata (404)"] = st == 404
        chk["Entra: katalog och app måste vara GUID, konton e-post"] = A("PUT", "/api/mcp/entra", {"tenant": "abc", "app_id": APP})[0] == 400 and A("PUT", "/api/mcp/entra", {"tenant": TEN, "app_id": APP, "users": "inte en adress"})[0] == 400
        st, es = A("PUT", "/api/mcp/entra", {"tenant": TEN, "app_id": APP, "users": ""})
        chk["Entra: inställningen sparas, inga konton tillåtna från start"] = st == 200 and es["entra"]["configured"] is True and es["entra"]["users"] == []
        st, ne = A("POST", "/api/mcp", {"name": "ChatGPT Entra", "provider": "chatgpt", "auth_mode": "entra", "oauth_client_id": "inte-guid"})
        chk["Entra-anslutning kräver klient-id (GUID)"] = st == 400
        st, ne = A("POST", "/api/mcp", {"name": "ChatGPT Entra", "provider": "chatgpt", "auth_mode": "entra", "oauth_client_id": CLI})
        ce = ne["connection"]
        chk["Entra-anslutning: ingen nyckel skapas, Ny nyckel går inte"] = st == 201 and ne["token"] is None and ce["auth_mode"] == "entra" and A("POST", f"/api/mcp/{ce['id']}/nyckel")[0] == 400
        with urllib.request.urlopen(U + "/.well-known/oauth-protected-resource", timeout=3) as r:
            prm = json.loads(r.read())
        with urllib.request.urlopen(U + "/.well-known/oauth-authorization-server", timeout=3) as r:
            asm = json.loads(r.read())
        chk["OAuth-upptäckt: resursens metadata pekar mot er Entra-katalog med scope mcp.read"] = prm["authorization_servers"] == [f"https://login.microsoftonline.com/{TEN}/v2.0"] and f"api://{APP}/mcp.read" in prm["scopes_supported"] and prm["resource"] == f"api://{APP}"
        chk["OAuth-upptäckt: Entras inloggnings- och tokenadress med PKCE S256"] = asm["authorization_endpoint"] == f"https://login.microsoftonline.com/{TEN}/oauth2/v2.0/authorize" and asm["token_endpoint"].endswith("/oauth2/v2.0/token") and asm["code_challenge_methods_supported"] == ["S256"]
        try:
            rq = urllib.request.Request(U + "/mcp", data=b"{}", method="POST", headers={"Content-Type": "application/json"}); urllib.request.urlopen(rq, timeout=3); wa = ""
        except urllib.error.HTTPError as e:
            wa = e.headers.get("WWW-Authenticate") or ""
        chk["401 pekar ut var inloggningen beskrivs (resource_metadata)"] = "resource_metadata=" in wa and "/.well-known/oauth-protected-resource" in wa
        chk["Entra: giltig token men kontot finns inte bland tillåtna – nekas"] = rpc(etok(), "tools/list")[0] == 401
        A("PUT", "/api/mcp/entra", {"tenant": TEN, "app_id": APP, "users": "Mattias@Exempel.se"})
        st, tl = rpc(etok(), "tools/list")
        chk["Entra: tillåtet konto med giltig token når anslutningens verktyg"] = st == 200 and sorted(t["name"] for t in tl["result"]["tools"]) == ["dokument_las", "dokument_lista", "driftstatus", "portalen_status", "utvecklingsuppgifter"]
        chk["Entra: annat konto nekas"] = rpc(etok(preferred_username="annan@exempel.se"), "tools/list")[0] == 401
        chk["Entra: annat klient-id (annan app) nekas"] = rpc(etok(azp="dddddddd-0000-0000-0000-000000000009"), "tools/list")[0] == 401
        chk["Entra: utgången token, fel katalog och fel mottagare nekas"] = rpc(etok(exp=time.time() - 999), "tools/list")[0] == 401 and rpc(etok(tid="99999999-2222-3333-4444-555555555555"), "tools/list")[0] == 401 and rpc(etok(aud="00000003-0000-0000-c000-000000000000"), "tools/list")[0] == 401
        chk["Entra: förfalskad signatur nekas"] = rpc(etok()[:-6] + "AAAAAA", "tools/list")[0] == 401
        chk["granskning: samma adress med ett annat konto-id nekas (adressen kan ha bytt ägare)"] = rpc(etok(oid="0b0b0b0b-1111-2222-3333-444444444444"), "tools/list")[0] == 401 and rpc(etok(), "tools/list")[0] == 200
        chk["granskning: token utan konto-id nekas; email-anspråket ger ingen behörighet"] = rpc(etok(oid=None), "tools/list")[0] == 401 and rpc(etok(preferred_username=None, email="mattias@exempel.se"), "tools/list")[0] == 401
        chk["granskning: mottagare som lista nekas med 401, tjänsten kör vidare"] = rpc(etok(aud=[APP]), "tools/list")[0] == 401 and rpc(etok(), "tools/list")[0] == 200
        chk["granskning: samma klient-id kan inte läggas på två anslutningar"] = A("POST", "/api/mcp", {"name": "Dubblett", "provider": "grok", "auth_mode": "entra", "oauth_client_id": CLI})[0] == 400
        A("PUT", "/api/mcp/entra", {"tenant": TEN, "app_id": APP, "users": ""}); A("PUT", "/api/mcp/entra", {"tenant": TEN, "app_id": APP, "users": "mattias@exempel.se"})
        chk["granskning: tas kontot bort och läggs till igen låses det på nytt vid nästa inloggning"] = rpc(etok(oid="0b0b0b0b-1111-2222-3333-444444444444"), "tools/list")[0] == 200 and rpc(etok(), "tools/list")[0] == 401
        A("PUT", "/api/mcp/entra", {"tenant": TEN, "app_id": APP, "users": ""}); A("PUT", "/api/mcp/entra", {"tenant": TEN, "app_id": APP, "users": "mattias@exempel.se"})
        cdb = sqlite3.connect(DB); n0 = cdb.execute("SELECT COUNT(*) FROM mcp_log").fetchone()[0]
        for _ in range(90): rpc("psmcp_skrap", "tools/list")
        n1 = cdb.execute("SELECT COUNT(*) FROM mcp_log").fetchone()[0]; cdb.close()
        chk["granskning: nekade försök kan inte fylla loggen (högst 60 rader per minut)"] = n1 - n0 <= 60 and rpc(etok(), "tools/list")[0] == 200
        A("PUT", f"/api/mcp/{ce['id']}", {"enabled": False})
        chk["Entra: avstängd anslutning nekas direkt"] = rpc(etok(), "tools/list")[0] == 403
        A("PUT", f"/api/mcp/{ce['id']}", {"enabled": True})
        st, lg = A("GET", f"/api/mcp/logg?id={ce['id']}")
        chk["Entra: loggen visar vilket konto som anropade – aldrig token"] = any(x.get("subject") == "mattias@exempel.se" and x["ok"] == 1 for x in lg["rows"]) and "eyJ" not in json.dumps(lg)
        st, lg = A("GET", "/api/mcp/logg")
        st, rj = A("GET", "/api/mcp/logg?nekade=1")
        chk["nekade försök går att se samlat (utan anslutning), med orsak och konto"] = st == 200 and rj["rows"] and all(x["conn_id"] is None for x in rj["rows"]) and any("får inte ansluta" in x["error"] and x["subject"] for x in rj["rows"])
        chk["Entra: nekade inloggningar loggas med orsak"] = any("får inte ansluta" in (x.get("error") or "") for x in lg["rows"]) and any("Signaturen" in (x.get("error") or "") for x in lg["rows"])
        A("DELETE", f"/api/mcp/{ce['id']}")
        chk["Entra: återkallad anslutning nekas"] = rpc(etok(), "tools/list")[0] == 401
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
        chk["sidan: rutan för Entra ID med katalog, app, tillåtna konton och guide"] = all(x in t for x in ("Inloggning via Microsoft Entra ID", "Katalog-id", "Tillåtna konton", "Inställt", "Guide: skapa appen")) and pg.input_value("#eTenant") == "11111111-2222-3333-4444-555555555555"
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
        chk["version: nystartad tjänst kör den installerade versionen"] = s1["service"]["outdated"] is False
        pmcp = os.path.join(DST, "mcpserver.py"); orig = open(pmcp, encoding="utf-8").read(); open(pmcp, "w", encoding="utf-8").write(orig + "\n# ny version\n")
        chk["version: efter en installation visas att tjänsten kör en äldre version"] = A("GET", "/api/mcp")[1]["service"]["outdated"] is True
        st, sr = A("POST", "/api/mcp/tjanst", {"action": "restart"})
        chk["version: Starta om ger den nya versionen"] = st == 200 and sr["service"]["running"] is True and sr["service"]["outdated"] is False
        open(pmcp, "w", encoding="utf-8").write(orig); A("POST", "/api/mcp/tjanst", {"action": "restart"})
        st, s2 = A("POST", "/api/mcp/tjanst", {"action": "start"})
        chk["Starta när den redan kör: ingen andra process"] = st == 200 and s2.get("already") is True
        st, s3 = A("POST", "/api/mcp/tjanst", {"action": "stop"})
        chk["Stoppa från Portalen: tjänsten stannar, Portalen kör vidare"] = st == 200 and s3["service"]["running"] is False and A("GET", "/api/me")[0] == 200
        # ---- OpenAI-tunneln (tunnel-client): ett låtsasprogram i tools/ som beter sig som det riktiga (statusport, miljövariabler)
        st, tv = A("GET", "/api/mcp")
        chk["tunnel: utan program visas Programmet saknas och start nekas"] = tv["tunnel"]["installed"] is False and A("POST", "/api/mcp/tunnel", {"action": "start"})[0] == 400
        os.makedirs(os.path.join(DST, "tools"), exist_ok=True)
        fake = os.path.join(DST, "tools", "tunnel-client")
        open(fake, "w").write("#!" + sys.executable + "\n" + r'''
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "args.json"), "w").write(json.dumps({"argv": sys.argv[1:], "has_key": os.environ.get("CONTROL_PLANE_API_KEY", "").startswith("sk-"), "tid": os.environ.get("CONTROL_PLANE_TUNNEL_ID"), "mcp": os.environ.get("MCP_SERVER_URL"), "health": os.environ.get("HEALTH_LISTEN_ADDR")}))
h, p = os.environ["HEALTH_LISTEN_ADDR"].rsplit(":", 1)
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        body = json.dumps({"status": "ready", "tunnel_id": os.environ.get("CONTROL_PLANE_TUNNEL_ID"), "authorization": "Bearer " + os.environ.get("CONTROL_PLANE_API_KEY", ""), "control_plane": {"connected": True}}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
HTTPServer((h, int(p)), H).serve_forever()
''')
        os.chmod(fake, 0o755)
        chk["tunnel: fel tunnel-id och fel nyckel avvisas"] = A("PUT", "/api/mcp/tunnel", {"tunnel_id": "abc"})[0] == 400 and A("PUT", "/api/mcp/tunnel", {"api_key": "inte-en-nyckel"})[0] == 400
        TKEY = "sk-proj-" + "T" * 40
        st, tv = A("PUT", "/api/mcp/tunnel", {"tunnel_id": "tunnel_6b1819f00d888191923ebfda93ddac34", "api_key": TKEY})
        chk["tunnel: id och nyckel sparas; nyckeln visas aldrig"] = st == 200 and tv["tunnel"]["has_key"] is True and tv["tunnel"]["tunnel_id"] == "tunnel_6b1819f00d888191923ebfda93ddac34" and "TTTT" not in json.dumps(A("GET", "/api/mcp")[1])
        A("PUT", "/api/mcp/entra", {"tenant": TEN, "app_id": APP, "users": "mattias@exempel.se"})
        st, tr = A("POST", "/api/mcp/tunnel", {"action": "start"}); time.sleep(0.5)
        ar = json.load(open(os.path.join(DST, "tools", "args.json")))
        chk["tunnel: startas med run, nyckeln som miljövariabel (aldrig på kommandoraden), lokal MCP-adress och egen statusport"] = st == 200 and ar["argv"][0] == "run" and not any("sk-" in x for x in ar["argv"]) and ar["has_key"] and ar["tid"] == "tunnel_6b1819f00d888191923ebfda93ddac34" and ar["mcp"] == f"http://127.0.0.1:{PORT}/mcp" and ar["health"] == "127.0.0.1:8769"
        chk["tunnel: får skicka OAuth-upptäckten lokalt över http och hämta Microsofts metadata när Entra är inställt"] = "--harpoon.allow-plaintext-http" in ar["argv"] and any(x.startswith("--mcp.oauth-trusted-origin=https://login.microsoftonline.com") for x in ar["argv"])
        chk["tunnel: MCP-tjänsten startas först om den inte kör"] = A("GET", "/api/mcp")[1]["service"]["running"] is True
        st, tv = A("GET", "/api/mcp"); T = tv["tunnel"]
        chk["tunnel: verklig status ur programmets egna statusadresser – kör och redo"] = T["running"] is True and T["ready"] is True and T["details"]["tunnel_id"] == "tunnel_6b1819f00d888191923ebfda93ddac34"
        chk["tunnel: nyckeln är bortplockad ur statusdetaljerna"] = "TTTT" not in json.dumps(tv) and "(dold)" in json.dumps(T["details"])
        A("PUT", "/api/mcp/entra", {"tenant": TEN, "app_id": APP, "users": "mattias@exempel.se"})
        st, dc = A("GET", "/api/mcp/upptackt")
        chk["OAuth-upptäckt: kontrollen visar metadata och 401 med resource_metadata"] = st == 200 and dc["ok"] is True and dc["protected_resource"]["data"]["authorization_servers"][0].startswith("https://login.microsoftonline.com/")
        chk["MCP-tjänsten godtar ChatGPT:s Origin men inte andras"] = rpc("psmcp_x", "tools/list", headers={"Origin": "https://chatgpt.com"})[0] == 401 and rpc("psmcp_x", "tools/list", headers={"Origin": "https://evil.example"})[0] == 403
        import datetime as _dt
        soon = (_dt.date.today() + _dt.timedelta(days=5)).isoformat()
        chk["utgångsdatum: felaktigt datum avvisas"] = A("PUT", "/api/mcp/tunnel", {"key_expires": "snart"})[0] == 400
        st, tv = A("PUT", "/api/mcp/tunnel", {"key_expires": soon})
        chk["utgångsdatum: sparas och tunnelrutan varnar när det är under 14 dagar kvar"] = st == 200 and tv["tunnel"]["key_expires"] == soon and tv["tunnel"]["key_expiry"]["level"] == "soon" and tv["tunnel"]["key_expiry"]["days_left"] == 5
        st, nl = A("GET", "/api/notiser")
        cdb = sqlite3.connect(DB); cdb.row_factory = sqlite3.Row
        import importlib
        nrow = cdb.execute("SELECT title, priority, status FROM notifications WHERE dedup_key='keyexp:mcp_tunnel_key' AND status!='done'").fetchone()
        chk["utgångsdatum: notis i notiscentret – 'går ut om 5 dagar'"] = nrow is not None and "går ut om 5 dagar" in nrow["title"] and nrow["priority"] == "normal"
        A("PUT", "/api/mcp/tunnel", {"key_expires": (_dt.date.today() - _dt.timedelta(days=1)).isoformat()}); A("GET", "/api/notiser")
        nrow = cdb.execute("SELECT title, priority FROM notifications WHERE dedup_key='keyexp:mcp_tunnel_key' AND status!='done'").fetchone()
        chk["utgångsdatum: utgången nyckel blir kritisk notis"] = nrow is not None and "har gått ut" in nrow["title"] and nrow["priority"] == "critical"
        A("PUT", "/api/mcp/tunnel", {"key_expires": (_dt.date.today() + _dt.timedelta(days=90)).isoformat()}); A("GET", "/api/notiser")
        chk["utgångsdatum: ny nyckel med nytt datum stänger notisen"] = cdb.execute("SELECT COUNT(*) FROM notifications WHERE dedup_key='keyexp:mcp_tunnel_key' AND status!='done'").fetchone()[0] == 0
        st, ins = A("PUT", "/api/insikter/settings", {"ai_key_expires": (_dt.date.today() + _dt.timedelta(days=2)).isoformat()})
        chk["utgångsdatum: Anthropic-nyckelns datum sparas och varnar i AI-inställningarna (2 dagar kvar = hög)"] = st == 200 and ins["settings"]["key_expires"]["ai_key"] and [(x["key"], x["level"]) for x in ins["settings"]["key_expiry"]] == [("ai_key", "urgent")] and "HEMLIG" not in json.dumps(ins)
        A("PUT", "/api/insikter/settings", {"ai_key_expires": ""})
        cdb.close()
        st, tr = A("POST", "/api/mcp/tunnel", {"action": "stop"})
        chk["tunnel: Stoppa stoppar programmet"] = st == 200 and tr["tunnel"]["running"] is False
        st, ta = A("PUT", "/api/mcp/tunnel", {"autostart": True})
        chk["tunnel: automatisk start slår på även MCP-tjänstens automatiska start"] = ta["tunnel"]["autostart"] is True and A("GET", "/api/mcp")[1]["autostart"] is True
        A("PUT", "/api/mcp/tunnel", {"autostart": False}); A("POST", "/api/mcp/tjanst", {"action": "stop", "autostart": False})
        st, s4 = A("POST", "/api/mcp/tjanst", {"autostart": True})
        chk["Starta automatiskt: inställningen sparas (av som standard)"] = ov.get("autostart") is False and st == 200 and s4["autostart"] is True and A("POST", "/api/mcp/tjanst", {"autostart": False})[1]["autostart"] is False
        chk["okänd åtgärd avvisas"] = A("POST", "/api/mcp/tjanst", {"action": "rm -rf"})[0] == 400
        pg.goto(B + "/admin/mcp"); pg.wait_for_timeout(1500)
        chk["sidan: tunnelrutan med status, tunnel-id, nyckel, start och guide"] = pg.is_visible("#tStart") and pg.input_value("#tId") == "tunnel_6b1819f00d888191923ebfda93ddac34" and "Tunnels: Read" in pg.text_content("body") and "(sparad)" in pg.inner_text("body")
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
