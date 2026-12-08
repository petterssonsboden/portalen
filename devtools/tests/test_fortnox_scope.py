"""Fortnox: nekad koppling (invalid_scope) syns som en ruta på Anslutning tills den är löst, med vilka behörigheter
som är nya och en knapp för att gå tillbaka till de senast godkända. Bakgrund: produktionens logg 2026-12-07 14:48–14:51,
fem försök i rad som alla nekades – felet visades bara som ett meddelande som försvann och sidan öppnade fliken Artiklar.
Kör mot testkopian på port 8099 (run_tests.py, t_live). Inget går till Fortnox: callback-anropet görs direkt mot testservern."""
import os, sqlite3, urllib.parse
from playwright.sync_api import sync_playwright

TD = os.environ.get("PS_TEST_DIR", "/tmp/r")
B = "http://127.0.0.1:8099"
LOGIN = """async(c)=>{const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:JSON.stringify(c)});return r.status}"""
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,redirect:'manual',headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
FAIL = []


def check(name, ok, detail=""):
    print(("OK  " if ok else "FEL ") + name + ("" if ok else f" – {detail}"))
    if not ok:
        FAIL.append(name)


def setting(**kv):
    c = sqlite3.connect(os.path.join(TD, "lager.db"))
    for k, v in kv.items():
        c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", ("fx_" + k, v))
    c.commit(); c.close()


with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    ctx = b.new_context(viewport={"width": 1400, "height": 1000}); pg = ctx.new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("dialog", lambda d: d.dismiss())
    pg.goto(B + "/?app=1"); check("inloggning", pg.evaluate(LOGIN, {"username": "admin", "password": "Admin12345"}) == 200)
    api = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    setting(auto="0", tenant_id="", refresh_token="", scopes_ok="", scope_fail="")

    def refused():
        """Startar en koppling och låter 'Fortnox' svara invalid_scope – som i produktionens logg."""
        s, r = api("POST", "/api/fortnox/connect", {"redirect_uri": B + "/api/fortnox/callback"})
        st = urllib.parse.parse_qs(urllib.parse.urlparse(r["url"]).query)["state"][0]
        loc = pg.request.get(B + "/api/fortnox/callback?error=invalid_scope&error_description=An+unsupported+scope+was+requested&state=" + st,
                             max_redirects=0).headers.get("location", "")
        return urllib.parse.unquote(loc)

    # 1. Inte kopplad, senast godkända okända: rutan visas men pekar inte ut någon behörighet
    s, st = api("PUT", "/api/fortnox/settings", {"client_id": "test-cid", "scopes": ["article", "customer"]})
    check("inget nekat från början", s == 200 and st.get("scope_fail") == "", st)
    loc = refused()
    s, st = api("GET", "/api/fortnox/status")
    check("nekad koppling sparas (okända tidigare)", "fortnox=fel" in loc and st["scope_fail"] and st["scopes_new"] == [], (loc, st))
    check("meddelandet påstår inte att kopplingen fungerar när den inte är kopplad", "fungerar som förut" not in loc, loc)

    # 2. Kopplad med Artikel+Kund godkända, Bokföring ikryssad efteråt (som i produktionen)
    setting(tenant_id="999", refresh_token="test", scopes_ok="article customer", scope_fail="")
    s, st = api("PUT", "/api/fortnox/settings", {"scopes": ["article", "customer", "bookkeeping"]})
    check("ny behörighet räknas som ny", st["scopes_new"] == ["bookkeeping"] and st["scope_fail"] == "", st)
    loc = refused()
    check("meddelandet nämner Bokföring och att kopplingen fungerar", "Bokföring" in loc and "fungerar som förut" in loc, loc)
    s, st = api("GET", "/api/fortnox/status")
    check("status: nekad + ny behörighet", st["scope_fail"] and st["scopes_new"] == ["bookkeeping"] and st["scopes_ok"] == ["article", "customer"], st)
    check("kopplingen finns kvar efter nekat försök", st["connected"], st)
    check("förbjudna lagerbehörigheter kan inte väljas", api("PUT", "/api/fortnox/settings", {"scopes": ["article", "warehouse", "customer", "bookkeeping"]})[1]["scopes"] == ["article", "customer", "bookkeeping"])

    # 3. Sidan: efter omdirigeringen öppnas Anslutning (inte Artiklar) och rutan förklarar
    pg.goto(B + "/?fortnox=fel&msg=" + urllib.parse.quote("Fortnox godkände inte")); pg.wait_for_timeout(2500)
    warn = pg.locator("#fxScopeWarn")
    check("fliken Anslutning öppnas", warn.count() == 1 and warn.is_visible(), pg.url)
    txt = warn.inner_text() if warn.count() else ""
    check("rutan nämner Bokföring, Developer Portal och att kopplingen fungerar", all(x in txt for x in ("Bokföring", "Developer Portal", "fungerar som förut")), txt[:300])
    check("Bokföring märkt 'ej godkänd av Fortnox'", pg.locator('label:has([data-scope="bookkeeping"]) .fxNewScope').count() == 1)
    check("Artikel inte märkt", pg.locator('label:has([data-scope="article"]) .fxNewScope').count() == 0)
    check("varningsrad i Fortnox-raden överst", "nekade senaste försöket" in pg.inner_text("#fxBar"))
    pg.screenshot(path="/tmp/fxscope1.png", full_page=True)
    mob = b.new_context(viewport={"width": 390, "height": 844}, storage_state=ctx.storage_state()).new_page(); mob.on("pageerror", lambda e: errs.append(str(e)))
    mob.goto(B + "/?fortnox=fel&msg=x"); mob.wait_for_timeout(2500); mob.locator("#fxScopeWarn").screenshot(path="/tmp/fxscope_mob.png")
    check("mobil: rutan ryms i bredden", mob.evaluate("document.querySelector('#fxScopeWarn').getBoundingClientRect().right <= innerWidth + 1"))

    # 4. Bocka ur och i: rutan följer med utan omladdning
    pg.uncheck('[data-scope="bookkeeping"]'); pg.wait_for_timeout(800)
    s, st = api("GET", "/api/fortnox/status")
    check("urbockad ny behörighet → nekandet inte längre aktuellt", st["scope_fail"] == "" and st["scopes_new"] == [], st)
    check("rutan försvinner när den bockas ur", pg.inner_text("#fxScopeWarn").strip() == "")
    pg.check('[data-scope="bookkeeping"]'); pg.wait_for_timeout(800)
    check("ikryssning ensam skapar ingen varning (bara Fortnox svar gör det)", api("GET", "/api/fortnox/status")[1]["scope_fail"] == "")

    # 5. Knappen Återställ till senast godkända
    refused(); pg.goto(B + "/?fortnox=fel&msg=x"); pg.wait_for_timeout(2500)
    btn = pg.locator("#fxScopeRestore")
    check("knappen Återställ visas", btn.count() == 1)
    if btn.count():
        btn.click(); pg.wait_for_timeout(1200)
    s, st = api("GET", "/api/fortnox/status")
    check("återställt till Artikel+Kund, varningen borta", st["scopes"] == ["article", "customer"] and st["scope_fail"] == "", st)
    check("rutan borta efter återställning", pg.inner_text("#fxScopeWarn").strip() == "" and pg.locator(".fxNewScope").count() == 0)
    pg.screenshot(path="/tmp/fxscope2.png", full_page=True)

    # 6. Lyckad koppling nollställer (kodkontroll – en riktig lyckad koppling kräver Fortnox)
    src = open(os.path.join(TD, "fortnox.py"), encoding="utf-8").read()
    check("lyckad koppling nollställer nekandet", 'scopes_ok=" ".join(scopes()), scope_fail=""' in src)
    setting(tenant_id="", refresh_token="", scopes_ok="", scope_fail="", client_id="")
    check("inga JavaScript-fel", not errs, errs)
    b.close()

print("FEL: " + ", ".join(FAIL) if FAIL else "Alla kontroller godkända")
