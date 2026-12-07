"""Test av omstart efter installation (restart.py + Drift i Utvecklingscentret) mot isolerade kopior.
Kör: python devtools/tests/test_restart.py  (kräver playwright för skärmbilden). Rör aldrig Fortnox eller produktionen.

Simulerar drift\\kor_server.bat: startar servern med PS_SUPERVISED=1 och startar den igen när den avslutats med kod 3."""
import hashlib, http.cookiejar, json, os, re, secrets, shutil, sqlite3, subprocess, sys, time, urllib.request
from datetime import datetime

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DST, PORT = "/tmp/fork-restart", 8117
B = f"http://127.0.0.1:{PORT}"
LOG = "/tmp/fork-restart.log"
FAST = {"PS_RESTART_CHECK_S": "1", "PS_RESTART_STABLE_S": "1", "PS_RESTART_IDLE_S": "3"}
CHK = {}


def check(name, v, extra=""):
    CHK[name] = bool(v)
    print(("  ✓ " if v else "  ✗ ") + name + (f" – {extra}" if extra and not v else ""))


def start(supervised=True, extra=None):
    env = dict(os.environ, **FAST, **(extra or {}))
    env.pop("PS_SUPERVISED", None)
    if supervised:
        env["PS_SUPERVISED"] = "1"
    log = open(LOG, "a")
    p = subprocess.Popen([sys.executable, "server.py", "--port", str(PORT)], cwd=DST, stdout=log, stderr=subprocess.STDOUT, env=env)
    for _ in range(60):
        time.sleep(.5)
        try:
            urllib.request.urlopen(B + "/", timeout=2)
            return p
        except Exception:
            if p.poll() is not None:
                break
    return p


def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()


class Client:
    def __init__(self):
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, path, method="GET", body=None):
        rq = urllib.request.Request(B + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                    headers={"Content-Type": "application/json", "X-Requested-With": "lagerapp"})
        try:
            r = self.op.open(rq, timeout=120)
            return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def login(self):
        return self.call("/api/login", "POST", {"username": "admin", "password": "Admin12345"})[0] == 200


def touch(name, text="\n# installerad testversion\n"):
    with open(os.path.join(DST, name), "a", encoding="utf-8") as f:
        f.write(text)


def notes(key):
    c = sqlite3.connect(os.path.join(DST, "lager.db"))
    r = c.execute("SELECT status, title, body FROM notifications WHERE dedup_key=? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
    c.close()
    return r


def wait_exit(p, s):
    try:
        return p.wait(s)
    except subprocess.TimeoutExpired:
        return None


def unit_due():
    """Nattläget: _due svarar ja mellan 00 och 05, annars nej (utan server, med låtsasmodul)."""
    sys.path.insert(0, DST)
    import restart

    class Fake:
        BASE = DST
        get_setting = staticmethod(lambda k, d="": {"rs_mode": "natt"}.get(k, d))
    restart.srv = Fake
    restart._files0.clear()  # alla filer räknas som nya
    os.environ.update(PS_SUPERVISED="1", PS_RESTART_STABLE_S="0")
    night = restart._due(datetime(2026, 12, 8, 3, 0))
    day = restart._due(datetime(2026, 12, 8, 14, 0))
    Fake.get_setting = staticmethod(lambda k, d="": {"rs_mode": "av"}.get(k, d))
    off = restart._due(datetime(2026, 12, 8, 3, 0))
    os.environ["PS_SUPERVISED"] = "0"
    Fake.get_setting = staticmethod(lambda k, d="": {"rs_mode": "natt"}.get(k, d))
    unsup = restart._due(datetime(2026, 12, 8, 3, 0))
    os.environ.pop("PS_SUPERVISED", None)
    check("Nattläge: omstart kl 03", bool(night))
    check("Nattläge: ingen omstart kl 14", day is None)
    check("Läge 'Bara med knappen': ingen automatisk omstart", off is None)
    check("Inte startad via kor_server.bat: ingen automatisk omstart", unsup is None)


def main():
    shutil.rmtree(DST, ignore_errors=True)
    shutil.copytree(SRC, DST, ignore=shutil.ignore_patterns("lager.db*", "lager_dev.db*", "__pycache__", ".git", "fortnox_filer", "backup", "logs", "claude-inbox.*"))
    open(LOG, "w").close()
    subprocess.run(["pkill", "-f", f"server.py --port {PORT}"])
    p = start()
    stop(p)
    c = sqlite3.connect(os.path.join(DST, "lager.db"))
    salt = secrets.token_hex(16)
    c.execute("UPDATE users SET pw_hash=?, must_change=0 WHERE username='admin'",
              (f"pbkdf2${salt}${hashlib.pbkdf2_hmac('sha256', b'Admin12345', salt.encode(), 200_000).hex()}",))
    c.commit(); c.close()
    p = start()
    try:
        anon = Client()
        check("Utloggad får 401", anon.call("/api/drift/omstart")[0] == 401)
        cl = Client(); check("Inloggning", cl.login())
        s, d = cl.call("/api/drift/omstart")
        check("Status: inget väntar, startad via kor_server.bat, nattläge som standard", s == 200 and d["pending"] == [] and d["supervised"] and d["mode"] == "natt", d)
        check("Ogiltigt läge ger 400", cl.call("/api/drift/omstart", "PUT", {"mode": "x"})[0] == 400)
        check("Byt läge till 'av' (testet ska inte bero på klockslaget)", cl.call("/api/drift/omstart", "PUT", {"mode": "av"})[0] == 200)

        # ny fil installeras
        touch("costsup.py")
        time.sleep(3)
        s, d = cl.call("/api/drift/omstart")
        check("Installerad fil syns som väntande", d["pending"] == ["costsup.py"], d)
        n = notes("drift:restart-pending")
        check("Notis 'Nya programfiler väntar på omstart'", n and n[0] == "open" and "costsup.py" in n[2], n)

        # trasig fil: provstarten stoppar omstarten
        touch("zz_trasig.py", "def x(:\n")
        s, d = cl.call("/api/drift/omstart", "POST")
        check("Trasig fil: omstart nekas (409) med förklaring", s == 409 and "startar inte" in (d or {}).get("error", ""), d)
        time.sleep(1.5)
        check("Trasig fil: appen kör vidare", p.poll() is None and cl.call("/api/drift/omstart")[0] == 200)
        n = notes("drift:restart-fail")
        check("Trasig fil: notis med hög prioritet", n and n[0] == "open", n)
        s, d = cl.call("/api/drift/omstart")
        check("Trasig fil: visas under Drift", d["preflight"]["ok"] is False, d["preflight"])
        os.remove(os.path.join(DST, "zz_trasig.py"))

        # Starta om nu
        s, d = cl.call("/api/drift/omstart", "POST")
        check("Starta om nu: godkänd", s == 200 and d["ok"], d)
        code = wait_exit(p, 20)
        check("Appen avslutas med kod 3 (kor_server.bat startar den igen)", code == 3, code)
        p = start()
        cl = Client(); cl.login()
        s, d = cl.call("/api/drift/omstart")
        check("Efter omstart: inget väntar", s == 200 and d["pending"] == [], d)
        n = notes("drift:restart-pending")
        check("Efter omstart: väntenotisen stängd", n and n[0] == "done", n)
        txt = open(LOG, encoding="utf-8", errors="replace").read()
        check("Loggen visar omstarten och varför", "Omstart begärd: Starta om nu" in txt and "Omstart klar" in txt)

        # läge "tyst": startar om själv när ingen sparat något på en stund
        check("Byt läge till 'tyst'", cl.call("/api/drift/omstart", "PUT", {"mode": "tyst"})[0] == 200)
        touch("costsup.py")
        code = wait_exit(p, 25)
        check("Läge 'tyst': startar om själv efter installation", code == 3, code)
        p = start()
        cl = Client(); cl.login()
        cl.call("/api/drift/omstart", "PUT", {"mode": "av"})
        touch("costsup.py")
        code = wait_exit(p, 8)
        check("Läge 'av': ingen automatisk omstart", code is None)
        stop(p)

        # inte startad via kor_server.bat
        p = start(supervised=False)
        cl = Client(); cl.login()
        touch("costsup.py")
        s, d = cl.call("/api/drift/omstart", "POST")
        check("Utan kor_server.bat: omstart nekas med förklaring", s == 409 and "kor_server.bat" in d.get("error", ""), d)
        check("Utan kor_server.bat: appen kör vidare", p.poll() is None)

        # sidan
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            br = pw.chromium.launch(); errs = []
            pg = br.new_page(viewport={"width": 1300, "height": 1000}); pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(B + "/")
            pg.evaluate("""async()=>fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:JSON.stringify({username:'admin',password:'Admin12345'})})""")
            pg.goto(B + "/admin/development#drift"); pg.wait_for_timeout(2500)
            card = pg.inner_text("#rsCard") if pg.query_selector("#rsCard") else ""
            check("Drift visar 'nya programfiler väntar' och läget", "väntar på omstart" in card and "costsup.py" in card and "Automatisk omstart" in card, card[:300])
            check("Drift förklarar att appen inte startats med kor_server.bat", "kor_server.bat" in card)
            pg.query_selector("#rsCard").scroll_into_view_if_needed()
            pg.screenshot(path="/tmp/restart_drift.png")
            pg.set_viewport_size({"width": 390, "height": 900}); pg.reload(); pg.wait_for_timeout(2500)
            pg.query_selector("#rsCard").scroll_into_view_if_needed(); pg.screenshot(path="/tmp/restart_drift_mobil.png")
            check("Inga JavaScript-fel", not errs, errs)
            br.close()
        stop(p)
        txt = open(LOG, encoding="utf-8", errors="replace").read()
        check("Inga programfel i loggen", "Traceback" not in txt, txt[-600:])
        bat = open(os.path.join(SRC, "drift", "kor_server.bat"), "rb").read()
        check("kor_server.bat sätter PS_SUPERVISED=1 före loopen", bat.index(b"set PS_SUPERVISED=1") < bat.index(b":loop"))
        unit_due()
    finally:
        stop(p)
    ok = all(CHK.values())
    print(f"{sum(CHK.values())}/{len(CHK)} kontroller")
    print("RESULTAT:", "OK" if ok else "FEL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
