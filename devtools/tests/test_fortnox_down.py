"""Fortnox nås inte: tydlig varning i Portalen och på skärmarna – sedan när, och hur gamla siffrorna är (Mattias 2026-12-07).
Del A: fortnox.py i samma process mot en låtsas-Fortnox på 127.0.0.1 (inget går ut på internet, ingen riktig Fortnox).
Del B: en egen testserver (port 8143) med en kopia av appen – statusraden, röda remsan på sidorna och skärmförhandsgranskningen,
skärmbilder på dator och mobil. Utvecklingsmiljö: inga Fortnox-anrop görs från testservern."""
import json, os, shutil, sqlite3, subprocess, sys, tempfile, threading, time, types, urllib.request, urllib.error
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, SRC)
os.environ["PS_ENV"] = "utveckling"; os.environ["PS_FORTNOX_READ"] = "1"  # utveckling: bara läsning, aldrig skrivning
import fortnox  # noqa: E402

chk = {}
SHOTS = os.environ.get("PS_SHOTS", tempfile.mkdtemp(prefix="fxdown-shots-"))

# ---------------------------------------------------------------- Del A: nåbarheten i fortnox.py
MODE = {"code": 200}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        code = MODE["code"]
        raw = json.dumps({"ok": code == 200}).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)


fx = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=fx.serve_forever, daemon=True).start()
UP = f"http://127.0.0.1:{fx.server_address[1]}"
_s = __import__("socket").socket(); _s.bind(("127.0.0.1", 0)); DEAD = f"http://127.0.0.1:{_s.getsockname()[1]}"; _s.close()  # ingen lyssnar här

db = sqlite3.connect(":memory:", check_same_thread=False)
db.execute("CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT)")
fake = types.SimpleNamespace(db_lock=threading.RLock(), db=lambda: db,
                             now=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                             get_setting=lambda k, d="": (db.execute("SELECT value FROM settings WHERE key=?", (k,)).fetchone() or [d])[0])
fortnox.srv = fake


def setting(k):
    return fake.get_setting(k, "")


def call(base, path="/3/orders"):
    try:
        return fortnox._http("GET", base + path)
    except fortnox.FortnoxError as e:
        return str(e)


def reload_state():  # som efter en omstart av appen: läget läses om från databasen
    fortnox._reach.update(loaded=False, down_since="", count=0, reason="", data_ok="", saved=0.0)


h = fortnox.health()
chk["inte kopplad: ingen varning"] = h["down"] is False
fortnox._set(tenant_id="test-tenant")  # "kopplad" (inga anrop görs med den)

r = call(UP)
h = fortnox.health()
chk["Fortnox svarar: ingen varning, 'siffrorna är från' sparas"] = r[0] == 200 and not h["down"] and setting("fx_data_ok") and h["data_age_min"] == 0
data_at = setting("fx_data_ok")

r = call(DEAD)
h = fortnox.health()
chk["ett enstaka misslyckat försök ger ingen varning (blink)"] = isinstance(r, str) and "Kunde inte nå Fortnox" in r and not h["down"] \
    and setting("fx_down_since") and setting("fx_down_count") == "1"
first = setting("fx_down_since")
time.sleep(1.1)
call(DEAD)
h = fortnox.health()
chk["två misslyckade försök i rad: varning"] = h["down"] is True and h["attempts"] == 2
chk["varningen räknas från första misslyckade försöket"] = h["since"] == first
txt = fortnox.down_text(h)
chk["texten säger sedan när och hur gamla siffrorna är"] = txt.startswith("Fortnox nås inte sedan kl ") and f"siffrorna är från {data_at[:16]}" in txt \
    and "0 min gamla" in txt
chk["typ: ingen kontakt"] = h["kind"].startswith("Ingen kontakt med Fortnox")
chk["siffrornas tid ändras inte av misslyckade försök"] = setting("fx_data_ok") == data_at

reload_state()
h2 = fortnox.health()
chk["läget finns kvar efter omstart (sparat i databasen)"] = h2["down"] and h2["since"] == first and h2["data_at"] == data_at

MODE["code"] = 503
r = call(UP)
h = fortnox.health()
chk["503 från Fortnox räknas som 'nås inte' (driftstörning)"] = r[0] == 503 and h["down"] and h["kind"].startswith("Fortnox har driftstörning")

MODE["code"] = 404
r = call(UP)
h = fortnox.health()
chk["Fortnox svarar igen (även 404): varningen försvinner direkt"] = r[0] == 404 and not h["down"] and setting("fx_down_since") == "" \
    and setting("fx_down_count") == "0"
chk["svar utan data ändrar inte 'siffrorna är från'"] = setting("fx_data_ok") == data_at

MODE["code"] = 200
call(DEAD)
old = (datetime.now() - timedelta(minutes=12)).strftime("%Y-%m-%d %H:%M:%S")
fortnox._set(down_since=old); reload_state()
h = fortnox.health()
chk["ett misslyckat försök som är 10+ min gammalt (inget nytt svar): varning"] = h["down"] and h["since"] == old

fortnox._set(data_ok=(datetime.now() - timedelta(days=3, hours=2)).strftime("%Y-%m-%d %H:%M:%S")); reload_state()
chk["gamla siffror visas i dygn"] = "(3 dygn gamla)" in fortnox.down_text(fortnox.health())
chk["ålderstext: min / tim / dygn"] = (fortnox.age_text(5), fortnox.age_text(150), fortnox.age_text(60 * 50), fortnox.age_text(None)) == \
    ("5 min", "2 tim", "2 dygn", "okänd ålder")

os.environ.pop("PS_FORTNOX_READ")
cnt = setting("fx_down_count")
call(UP)
chk["utvecklingsmiljöns spärr räknas inte som 'nås inte' eller 'nås'"] = setting("fx_down_count") == cnt
os.environ["PS_FORTNOX_READ"] = "1"
call(UP)
chk["ett lyckat anrop nollställer allt"] = not fortnox.health()["down"] and setting("fx_down_since") == ""
fortnox._set(tenant_id="")
fortnox._set(down_since=old, down_count="5"); reload_state()
chk["frånkopplad Fortnox: ingen 'nås inte'-varning (då gäller 'Inte kopplad')"] = not fortnox.health()["down"]
fx.shutdown()

src = open(os.path.join(SRC, "fortnox.py"), encoding="utf-8").read()
chk["inga extra anrop till Fortnox: nåbarheten registreras bara i _http"] = src.count("_reach_failed(") == 4 and "def health" in src

# ---------------------------------------------------------------- Del B: sidorna och skärmarna mot en testserver
from playwright.sync_api import sync_playwright  # noqa: E402
PORT = 8143
B = f"http://127.0.0.1:{PORT}"
tmp = tempfile.mkdtemp(prefix="fxdown-")
d = os.path.join(tmp, "app")
shutil.copytree(SRC, d, ignore=shutil.ignore_patterns("lager.db*", "lager_dev.db*", "__pycache__", ".git", "fortnox_filer", "logs", "backup", "claude-inbox.*"))
env = {k: v for k, v in os.environ.items() if k not in ("PS_FORTNOX_READ",)}
env["LAGER_DB"] = os.path.join(d, "lager.db")


def start():
    log = open(os.path.join(d, "test.log"), "a")
    p = subprocess.Popen([sys.executable, "server.py", "--port", str(PORT)], cwd=d, stdout=log, stderr=subprocess.STDOUT, env=env)
    for _ in range(60):
        time.sleep(.5)
        try:
            urllib.request.urlopen(B + "/", timeout=2); return p
        except Exception:
            if p.poll() is not None:
                break
    return p


def stop(p):
    p.terminate()
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()


def set_db(**kv):
    c = sqlite3.connect(env["LAGER_DB"])
    for k, v in kv.items():
        c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
    c.commit(); c.close()


p = start(); stop(p)
import hashlib, secrets  # noqa: E402
salt = secrets.token_hex(16)
c = sqlite3.connect(env["LAGER_DB"])
c.execute("UPDATE users SET pw_hash=?, must_change=0 WHERE username='admin'",
          (f"pbkdf2${salt}${hashlib.pbkdf2_hmac('sha256', b'Admin12345', salt.encode(), 200_000).hex()}",))
c.commit(); c.close()
hm = lambda ts: ts[11:16] if ts[:10] == datetime.now().strftime("%Y-%m-%d") else f"{int(ts[8:10])}/{int(ts[5:7])} {ts[11:16]}"  # som skärmen skriver tiden
ago = lambda **kw: (datetime.now() - timedelta(**kw)).strftime("%Y-%m-%d %H:%M:%S")
since, data_ok = ago(minutes=25), ago(hours=3, minutes=5)
set_db(fx_client_id="test", fx_tenant_id="test-tenant", fx_down_since=since, fx_down_count="3",
       fx_down_reason="Kunde inte nå Fortnox (testserver)", fx_data_ok=data_ok, fx_last_sync=ago(minutes=40))
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
p = start()
try:
    with sync_playwright() as pw:
        b = pw.chromium.launch(); errs = []
        ctx = b.new_context(viewport={"width": 1280, "height": 800}); pg = ctx.new_page()
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(B + "/?app=1"); pg.wait_for_timeout(800)
        pg.fill("#loginForm [name=username]", "admin"); pg.fill("#loginForm [name=password]", "Admin12345")
        pg.click("#loginForm .btn.primary"); pg.wait_for_timeout(2500)
        st, s = pg.evaluate(P, ["GET", "/api/systemstatus", None])
        L = {x["name"]: x for x in (s or {}).get("lights", [])}
        chk["statusraden: lampa 1 röd, 'Fortnox nås inte sedan kl …'"] = st == 200 and L["Fortnox"]["color"] == "red" \
            and L["Fortnox"]["text"].startswith("Fortnox nås inte sedan " + (f"kl {since[11:16]}" if since[:10] == datetime.now().strftime("%Y-%m-%d") else since[:16]))
        chk["statusraden: lampa 2 röd med senaste hämtningen och åldern"] = L["Hämtning"]["color"] == "red" \
            and f"Senast hämtat {data_ok[:16]} (3 tim sedan)" in L["Hämtning"]["text"]
        f = (s or {}).get("fortnox_down") or {}
        chk["/api/systemstatus har fortnox_down utan felmeddelandets detaljer"] = f.get("since") == since and f.get("data_at") == data_ok \
            and "testserver" not in json.dumps(s, ensure_ascii=False)
        pg.goto(B + "/?app=1"); pg.wait_for_timeout(2500)
        ban = pg.locator("#psFxDown")
        chk["röd remsa överst i appen"] = ban.is_visible() and "Fortnox nås inte sedan kl" in ban.inner_text() and "3 tim gamla" in ban.inner_text()
        pg.screenshot(path=os.path.join(SHOTS, "fxdown_app.png"))
        chk["remsan täcker inte sidhuvudet (sidan flyttas ned)"] = pg.evaluate(
            "(()=>{const b=document.getElementById('psFxDown').getBoundingClientRect().bottom;const e=[...document.body.children].find(x=>x.id!=='psFxDown'&&getComputedStyle(x).position!=='fixed'&&x.offsetHeight>0);return !!e&&e.getBoundingClientRect().top>=b-1})()")
        pg.goto(B + "/ringlista"); pg.wait_for_timeout(2500)
        chk["remsan syns även på andra sidor (ringlistan)"] = pg.locator("#psFxDown").is_visible()
        pg.click("#psFxDown button"); pg.wait_for_timeout(300)
        chk["Dölj tar bort remsan och sidan flyttas tillbaka"] = pg.locator("#psFxDown").count() == 0 and pg.evaluate("document.body.style.paddingTop") in ("", "0px")
        pg.reload(); pg.wait_for_timeout(2500)
        chk["dold remsa kommer inte tillbaka i samma flik så länge läget är detsamma"] = pg.locator("#psFxDown").count() == 0
        # skärmförhandsgranskning
        st, adm = pg.evaluate(P, ["GET", "/api/display/admin", None]); pid = adm["profiles"][0]["id"]
        st, dd = pg.evaluate(P, ["GET", f"/api/display/data?preview={pid}", None])
        chk["skärmdata har fortnox_down (sedan, siffrornas tid, ålder)"] = st == 200 and dd.get("fortnox_down", {}).get("since") == since \
            and dd["fortnox_down"]["age"] == "3 tim"
        scr = ctx.new_page(); scr.on("pageerror", lambda e: errs.append(str(e)))
        scr.goto(f"{B}/display?preview={pid}"); scr.wait_for_timeout(3000)
        w = scr.locator(".fxw")
        chk["skärmen: röd remsa 'Fortnox nås inte sedan … – siffrorna är från …'"] = w.is_visible() and \
            w.inner_text().startswith(f"Fortnox nås inte sedan {hm(since)} – siffrorna är från {hm(data_ok)} (3 tim gamla)")
        chk["skärmen: statusraden nere säger att Fortnox inte nås"] = "Fortnox nås inte" in scr.inner_text("#stt")
        scr.screenshot(path=os.path.join(SHOTS, "fxdown_display.png"))
        chk["skärmen: remsan täcker inte loggan och klockan"] = scr.evaluate(
            "document.querySelector('.fxw').getBoundingClientRect().bottom <= document.querySelector('.hd').getBoundingClientRect().top + 1")
        mob = b.new_context(viewport={"width": 390, "height": 800}, storage_state=ctx.storage_state()); mp = mob.new_page()
        mp.on("pageerror", lambda e: errs.append(str(e)))
        mp.goto(B + "/?app=1"); mp.wait_for_timeout(2500)
        chk["mobil: remsan ryms i bredden"] = mp.locator("#psFxDown").is_visible() and \
            mp.evaluate("document.getElementById('psFxDown').getBoundingClientRect().right <= window.innerWidth + 1")
        mp.screenshot(path=os.path.join(SHOTS, "fxdown_mobile.png"))
        chk["inga JavaScript-fel"] = not errs
        if errs: print("JS-fel:", errs[:3])
        b.close()
    # Fortnox nås igen (som efter ett lyckat anrop) + omstart: allt som vanligt
    stop(p)
    set_db(fx_down_since="", fx_down_count="0", fx_down_reason="")
    p = start()
    with sync_playwright() as pw:
        b = pw.chromium.launch(); ctx = b.new_context(); pg = ctx.new_page()
        pg.goto(B + "/?app=1"); pg.wait_for_timeout(800)
        pg.fill("#loginForm [name=username]", "admin"); pg.fill("#loginForm [name=password]", "Admin12345")
        pg.click("#loginForm .btn.primary"); pg.wait_for_timeout(2500)
        st, s = pg.evaluate(P, ["GET", "/api/systemstatus", None])
        L = {x["name"]: x for x in s["lights"]}
        chk["Fortnox nås: ingen remsa och ingen 'nås inte' i statusraden"] = s.get("fortnox_down") is None and pg.locator("#psFxDown").count() == 0 \
            and "nås inte" not in L["Fortnox"]["text"] and L["Fortnox"]["color"] != "red"
        st, adm = pg.evaluate(P, ["GET", "/api/display/admin", None]); pid = adm["profiles"][0]["id"]
        st, dd = pg.evaluate(P, ["GET", f"/api/display/data?preview={pid}", None])
        chk["skärmdata utan fortnox_down när Fortnox nås"] = st == 200 and "fortnox_down" not in dd
        b.close()
finally:
    stop(p)
    shutil.rmtree(tmp, ignore_errors=True)

bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("  ✓ " if v else "  ✗ ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända · skärmbilder i {SHOTS}")
sys.exit(1 if bad else 0)
