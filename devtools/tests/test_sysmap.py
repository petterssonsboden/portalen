"""Systemöversikt (sysmap.py, /admin/systemoversikt) – mot testservern (port 8099).
Kontrollerar att kartläggningen stämmer med systemet självt, att den bara nås av administratörer, att inga hemligheter lämnas ut,
att ändringsloggen fångar nya publika funktioner, och – som kontroll i utvecklingsprocessen – att inga nya publika funktioner,
Fortnox-skrivningar eller externa adresser tillkommit utan att vara godkända här."""
import os, sys, json, sqlite3
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, SRC)
chk = {}
# Godkända listor. Tillkommer något här måste det läggas till medvetet – annars blir testet rött och installationen stoppas.
PUBLIC_OK = {"POST /api/login", "POST /api/logout", "POST /api/reset/request", "POST /api/reset/status", "POST /api/reset/cancel", "POST /api/display/pair", "GET /api/display/data", "GET /api/display/dold",
             "GET /api/skylt/data", "GET /api/fortnox/callback", "GET /api/bestall/<länk>", "POST /api/bestall/<länk>", "POST /api/bestall/<länk>/avregistrera"}
FX_WRITE_OK = {"salj._create_fortnox_order POST /orders"}
HOSTS_OK = {"api.fortnox.se", "apps.fortnox.se", "api.anthropic.com", "api.x.ai", "api.openai.com", "login.microsoftonline.com", "api.celsiview.se", "bestall.petterssonscharkuteri.se", "(e-postserver enligt inställning)"}
CUSTOMER_OK = {"GET /api/direktorder/underlag", "GET /api/direktorder/artiklar", "POST /api/direktorder", "GET /api/direktorder", "DELETE /api/direktorder/<id>", "GET /api/kampanjorder/underlag", "POST /api/kampanjorder", "DELETE /api/kampanjorder/<id>", "GET /api/kampanjorder/historik", "GET /api/kampanjorder/foljesedel/<x>", "PUT /api/kampanjorder/mina-uppgifter", "GET /api/overskott/kund", "GET /api/shoppen/sortiment", "POST /api/shoppen/favorit", "GET /api/shoppen/forslag"}  # överskott: kundens egna, bara läsning (Mattias 2026-12-09)
import glob, re
_known = set(re.findall(r'^    "(\w+)": \("', open(os.path.join(SRC, "sysmap.py"), encoding="utf-8").read(), re.M))
_files = {os.path.basename(f)[:-3] for f in glob.glob(os.path.join(SRC, "*.py"))}
chk["KONTROLL: varje programfil hör till en modul i registret (ny fil utan modul stoppar installationen)"] = _files <= _known
if not _files <= _known: print("filer utan modul:", sorted(_files - _known))
try:
    from playwright.sync_api import sync_playwright
    B = "http://127.0.0.1:8099"
    P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
    with sync_playwright() as p:
        b = p.chromium.launch(); errs = []
        pg = b.new_context(viewport={"width": 1500, "height": 950}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
        chk["utan inloggning nås varken översikten, uppdateringen eller exporten"] = [A("GET", "/api/systemoversikt")[0], A("POST", "/api/systemoversikt/uppdatera", {})[0], A("GET", "/api/systemoversikt/export")[0]] == [401, 401, 401]
        A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
        st, d = A("GET", "/api/systemoversikt")
        S = d["summary"]; R = d["routes"]
        chk["kartläggningen läser alla rutter ur servern (minst 250) och varje rutt har åtkomstnivå, modul och riskklass med motivering"] = st == 200 and S["routes"] == len(R) >= 250 and all(r["access"] and r["module"] and r["risk"] and r["risk_why"] for r in R)
        pub = {f"{r['method']} {r['url']}" for r in R if r["access"] == "Publik"}
        chk["KONTROLL: inga nya publika funktioner utöver de godkända"] = pub == PUBLIC_OK
        if pub != PUBLIC_OK: print("nya publika:", sorted(pub - PUBLIC_OK), "saknas:", sorted(PUBLIC_OK - pub))
        ext = {f"{r['method']} {r['url']}" for r in R if "Extern" in r["access"]}
        chk["KONTROLL: kundinloggningar når bara de godkända funktionerna"] = ext == CUSTOMER_OK
        if ext != CUSTOMER_OK: print("kund når:", sorted(ext ^ CUSTOMER_OK))
        fxw = {f"{x['file']}.{x['fn']} {x['method']} {x['endpoint']}" for x in d["fortnox"]["calls"] if x["kind"] != "läser"}
        chk["KONTROLL: inga nya funktioner som skriver till Fortnox"] = fxw == FX_WRITE_OK
        if fxw != FX_WRITE_OK: print("fortnox-skrivningar:", sorted(fxw))
        hosts = {x["host"] for x in d["external"]}
        chk["KONTROLL: inga nya externa mottagare"] = hosts == HOSTS_OK
        if hosts != HOSTS_OK: print("externa:", sorted(hosts ^ HOSTS_OK))
        chk["Fortnox: läsningarna hittas med adress, metod, plats i koden och vad som utlöser dem"] = S["fortnox_read_calls"] >= 15 and all(x["method"] == "GET" and x["endpoint"].startswith("/") and x["line"] > 0 for x in d["fortnox"]["calls"] if x["kind"] == "läser")
        chk["inga hemligheter i svaret (lösenord, nycklar, tokens, hashar)"] = not any(w in json.dumps(d).lower() for w in ("pbkdf2$", "sk-ant-"))
        db = sqlite3.connect(os.path.join(os.environ.get("PS_TEST_DIR", "/tmp/ip/live"), "lager.db"), timeout=20)
        sec = [r[0] for r in db.execute("SELECT value FROM settings WHERE (key LIKE '%secret%' OR key LIKE '%token%' OR key LIKE '%password%' OR key LIKE '%ai_key%' OR key LIKE '%xai_key%') AND LENGTH(value)>=8")]
        chk["inget inställningsvärde som är en hemlighet finns i svaret"] = not any(v in json.dumps(d, ensure_ascii=False) for v in sec)
        tb = {t["table"] for t in d["tables"]}
        chk["databasen: alla tabeller listas med rader och märkning av känsliga uppgifter"] = {"users", "fx_customers", "fx_orders", "camp_orders", "r_recipes", "sys_snapshots"} <= tb and len(tb) == db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0] and any(t["sensitive"] for t in d["tables"])
        chk["automatiseringar: alla bakgrundstrådar i koden finns med och är dokumenterade"] = len(d["jobs"]) >= 8 and all(j["documented"] for j in d["jobs"])
        chk["sidor: alla html-sidor finns med, med adresser"] = S["pages"] == len([f for f in os.listdir(os.path.join(SRC, "static")) if f.endswith(".html")]) and any("/admin/systemoversikt" in p_["urls"] for p_ in d["pages"])
        chk["granskningsmatris: ingen modul påstås vara produktionsklar, produktionslåsning står som åtgärd krävs"] = all(m["checks"]["Produktionslåsning"] == "Åtgärd krävs" and m["checks"]["Driftsättningsberedskap"] == "Åtgärd krävs" and not m["locked"] for m in d["modules"]) and len(d["checkpoints"]) == 14
        chk["funktioner utan beskrivning räknas och märks – inget gissas"] = S["undocumented"] == sum(1 for r in R if not r["documented"]) and all(r["desc"] == "" for r in R if not r["documented"])
        # ögonblicksbild och ändringslogg
        st, u1 = A("POST", "/api/systemoversikt/uppdatera", {})
        chk["Uppdatera kartläggningen sparar en första ögonblicksbild"] = st == 200 and u1["history"]["verified_at"] and any("Första kartläggningen" in c_["text"] for c_ in u1["history"]["changes"])
        last = db.execute("SELECT id, data FROM sys_snapshots ORDER BY id DESC LIMIT 1").fetchone()
        fp = json.loads(last[1]); fp["public"] = [x for x in fp["public"] if x != "GET /api/display/dold"]; fp["routes"] = [x for x in fp["routes"] if not x.startswith("GET /api/display/dold")] + ["GET /api/gammal [Intern]"]
        fp["hosts"] = [x for x in fp["hosts"] if x != "api.x.ai"]; fp["fx_write"] = []
        db.execute("UPDATE sys_snapshots SET data=?, digest='gammal' WHERE id=?", (json.dumps(fp), last[0])); db.commit()
        st, u2 = A("POST", "/api/systemoversikt/uppdatera", {})
        txt = [(c_["important"], c_["text"]) for c_ in u2["history"]["changes"]]
        chk["ändringsloggen: ny publik funktion, ny Fortnox-skrivning och ny extern mottagare loggas som viktiga; borttagen funktion loggas"] = st == 200 and u2["new_changes"] >= 4 and any(i == 1 and "PUBLIK" in t and "/api/display/dold" in t for i, t in txt) and any(i == 1 and "SKRIVER till Fortnox" in t for i, t in txt) and any(i == 1 and "extern mottagare" in t and "api.x.ai" in t for i, t in txt) and any("Borttagen" in t and "/api/gammal" in t for i, t in txt)
        st, u3 = A("POST", "/api/systemoversikt/uppdatera", {})
        chk["ändringsloggen: ingen ändring ger ingen ny rad"] = st == 200 and u3["new_changes"] == 0
        csv = pg.evaluate("""async()=>{const r=await fetch('/api/systemoversikt/export');return [r.status, r.headers.get('content-type'), await r.text()]}""")
        chk["export: funktionsregistret som CSV med en rad per funktion"] = csv[0] == 200 and "text/csv" in csv[1] and csv[2].count("\n") >= S["routes"] and "Skriver till Fortnox" in csv[2]
        # sidan
        pg.goto(B + "/admin/systemoversikt"); pg.wait_for_timeout(2500)
        t = pg.inner_text("body")
        chk["sidan: alla undersidor finns i menyn"] = all(x in t for x in ("Översikt", "Alla sidor och funktioner", "Systemkarta", "Dataflöden", "Fortnoxintegration", "Externa integrationer", "Databaser och lagring", "Behörigheter och åtkomst", "Automatiseringar", "Säkerhet och risker", "Systemberoenden", "Ändringshistorik", "Utvecklingsstatus", "Moduler och driftsättning", "Granskningsmatris"))
        tabs = pg.evaluate("[...document.querySelectorAll('[data-t]')].map(b=>b.dataset.t)"); okt = True
        for k in tabs:
            pg.evaluate("k=>document.querySelector(`[data-t=\"${k}\"]`).click()", k); pg.wait_for_timeout(350)
            if len(pg.inner_text("#body")) < 80: okt = False; print("tom undersida:", k)
        chk["sidan: alla undersidor ritas med innehåll"] = okt and len(tabs) == 16
        pg.evaluate("document.querySelector('[data-t=\"karta\"]').click()"); pg.wait_for_timeout(600)
        nn, ne = pg.locator("svg#map .nd").count(), pg.locator("svg#map .ed").count()
        pg.locator('svg#map .nd[data-n="d_fx"]').click(); pg.wait_for_timeout(200); det = pg.inner_text("#det")
        print("karta:", nn, ne, det[:200].replace("\n", " | "))
        chk["systemkartan: moduler, datakällor och pilar ritas; klick på Fortnox visar flödena och skrivningen"] = nn >= 25 and ne >= 40 and "Fortnox" in det and "SKAPA order" in det
        pg.screenshot(path="/tmp/systemkarta.png")
        pg.select_option("#mapf", "fortnox"); pg.wait_for_timeout(300)
        chk["systemkartan: filtret tonar ned det som inte rör Fortnox"] = pg.locator("svg#map .ed.dim").count() > 20
        pg.evaluate("document.querySelector('[data-t=\"funktioner\"]').click()"); pg.wait_for_timeout(400); pg.select_option("#fsp", "fxw"); pg.wait_for_timeout(300)
        chk["funktionsregistret: filtret 'Skriver till Fortnox' visar bara de funktionerna"] = 1 <= pg.locator("#body table.t >> nth=0 >> tbody tr").count() <= 4 and "skriver" in pg.inner_text("#body")
        pg.evaluate("document.querySelector('[data-t=\"oversikt\"]').click()"); pg.wait_for_timeout(300); pg.screenshot(path="/tmp/systemoversikt.png")
        # behörighet: bara administratörer
        import time as _t
        tag = str(int(_t.time()) % 1000000)
        g = A("POST", "/api/permgroups", {"name": "Systest ledning " + tag, "perms": ["mgmt_view", "sale", "calls_admin", "profit"]})[1]["id"]
        A("POST", "/api/users", {"username": "systest" + tag, "display_name": "Sys Test", "password": "Systest12345", "group_ids": [g]})
        p2 = b.new_context().new_page(); p2.goto(B + "/?app=1"); A2 = lambda m, u, body=None: p2.evaluate(P, [m, u, body])
        A2("POST", "/api/login", {"username": "systest" + tag, "password": "Systest12345"}); A2("POST", "/api/me/password", {"old": "Systest12345", "new": "Systest123456"})
        chk["bara administratörer: en ledningsanvändare utan administratörsbehörighet nekas"] = [A2("GET", "/api/systemoversikt")[0], A2("POST", "/api/systemoversikt/uppdatera", {})[0], A2("GET", "/api/systemoversikt/export")[0]] == [403, 403, 403]
        chk["inga JS-fel"] = not errs
        if errs: print("JS-fel:", errs[:3])
        b.close()
except Exception as e:
    import traceback; traceback.print_exc()
    chk["test mot testservern gick att köra"] = False
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
