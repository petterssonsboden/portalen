"""Knappen "Hämta ny version nu" (uppdatering.py): bara admin, bara där LAGER_UPDATE_TRIGGER är satt, lämnar bara en signalfil.
Egen testserver på port 8146 med signalfil i en tillfällig mapp; testserver 8099 (utan inställningen) visar "inte tillgänglig"."""
import http.cookiejar, json, os, shutil, sqlite3, subprocess, sys, tempfile, time, urllib.error, urllib.request

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PORT = 8146
B = f"http://127.0.0.1:{PORT}"
tmp = tempfile.mkdtemp(prefix="upd-")
d = os.path.join(tmp, "app")
shutil.copytree(SRC, d, ignore=shutil.ignore_patterns("lager.db*", "lager_dev.db*", "__pycache__", "fortnox_filer", "logs", "backup", "claude-inbox.*"))
TRIG = os.path.join(tmp, "uppdatera-nu")
env = dict(os.environ, LAGER_DB=os.path.join(d, "lager.db"), LAGER_UPDATE_TRIGGER=TRIG, LAGER_BANNER="TESTKOPIA <på> servern")
chk = {}


def start(e):
    log = open(os.path.join(d, "test.log"), "a")
    p = subprocess.Popen([sys.executable, "server.py", "--port", str(PORT)], cwd=d, stdout=log, stderr=subprocess.STDOUT, env=e)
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


def pwhash(pw):
    import hashlib, secrets
    s = secrets.token_hex(16)
    return f"pbkdf2${s}${hashlib.pbkdf2_hmac('sha256', pw.encode(), s.encode(), 200_000).hex()}"


class C:
    def __init__(self):
        self.o = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def req(self, m, path, body=None):
        r = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=m,
                                   headers={"X-Requested-With": "lagerapp", "Content-Type": "application/json"})
        try:
            resp = self.o.open(r, timeout=30); raw, st = resp.read(), resp.status
        except urllib.error.HTTPError as e:
            raw, st = e.read(), e.code
        try:
            return st, json.loads(raw)
        except Exception:
            return st, raw


p = start(env); stop(p)
db = sqlite3.connect(env["LAGER_DB"], timeout=20)
db.execute("UPDATE users SET pw_hash=?, must_change=0 WHERE username='admin'", (pwhash("Admin12345"),)); db.commit()
p = start(env)
try:
    a = C(); a.req("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, s = a.req("GET", "/api/uppdatering")
    chk["servern: knappen är tillgänglig för admin"] = st == 200 and s.get("available") is True and s.get("pending") is False
    st, r = a.req("POST", "/api/uppdatering", {})
    chk["knappen lämnar signalfilen till servern"] = st == 200 and os.path.exists(TRIG)
    st, s = a.req("GET", "/api/uppdatering")
    chk["sidan visar att hämtningen pågår"] = s.get("pending") is True
    groups = {r[0]: json.loads(r[1]) for r in db.execute("SELECT id, perms FROM perm_groups")}
    plain = next(g for g, ps in groups.items() if "manage_users" not in ps)
    a.req("POST", "/api/users", {"username": "upd_staff", "display_name": "P", "password": "Tillfalligt1", "group_ids": [plain]})
    db.execute("UPDATE users SET must_change=0, pw_hash=? WHERE username='upd_staff'", (pwhash("Personal123"),)); db.commit()
    os.remove(TRIG)
    u = C(); u.req("POST", "/api/login", {"username": "upd_staff", "password": "Personal123"})
    st1, _ = u.req("GET", "/api/uppdatering"); st2, _ = u.req("POST", "/api/uppdatering", {})
    chk["bara administratörer: övrig personal nekas och ingen signal lämnas"] = st1 == 403 and st2 == 403 and not os.path.exists(TRIG)
    st, _ = C().req("POST", "/api/uppdatering", {})
    chk["utan inloggning: nekas"] = st == 401 and not os.path.exists(TRIG)
    st, html = a.req("GET", "/admin/uppdatering")
    st, h2 = a.req("GET", "/")
    st3, h3 = a.req("GET", "/kampanj")
    chk["testkopian: svart rand överst på sidorna (texten skyddad)"] = (isinstance(h2, bytes) and b'id="psTestBanner"' in h2 and "TESTKOPIA &lt;på&gt; servern".encode() in h2
        and h2.index(b"psTestBanner") > h2.index(b"<body") and isinstance(h3, bytes) and b"psTestBanner" in h3)
    chk["sidan /admin/uppdatering finns"] = st == 200 and b"H\xc3\xa4mta ny version" in (html if isinstance(html, bytes) else b"")
finally:
    stop(p)

e2 = dict(env); e2.pop("LAGER_UPDATE_TRIGGER"); e2.pop("LAGER_BANNER")
p = start(e2)
try:
    a = C(); a.req("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, s = a.req("GET", "/api/uppdatering")
    st2, r2 = a.req("POST", "/api/uppdatering", {})
    st, h4 = a.req("GET", "/")
    chk["kontoret: ingen rand"] = isinstance(h4, bytes) and b"psTestBanner" not in h4
    chk["kontoret (ingen signalfil inställd): knappen finns inte, inget skrivs"] = st == 200 and s.get("available") is False and st2 == 400 and not os.path.exists(TRIG)
finally:
    stop(p)
shutil.rmtree(tmp, ignore_errors=True)

for k, v in chk.items():
    print(("✓ " if v else "✗ ") + k)
print(f"{sum(chk.values())}/{len(chk)} kontroller godkända")
sys.exit(0 if all(chk.values()) else 1)
