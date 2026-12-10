"""Säkerhet inför publicering (del 116, planen "Portalen på publik server hos GleSYS", steg 1).
Egen testserver (port 8144) med LAGER_TRUSTED_PROXY=127.0.0.1, som bakom Caddy på servern:
riktig besökaradress, Secure-kaka och HSTS bara över HTTPS, skyddsrubriker, spärr per personalkonto,
tvåstegsinloggning (TOTP + reservkoder), Publikt läge (obligatoriskt för admin/ledning, 12 tecken) och att sidorna
inte bryts av innehållspolicyn. Plus: utan betrodd webbserver går det inte att förfalska sin adress."""
import http.cookiejar, json, os, shutil, sqlite3, subprocess, sys, tempfile, time, urllib.error, urllib.request

SRC = "/home/claude/lagerapp"
PORT = 8144
B = f"http://127.0.0.1:{PORT}"
tmp = tempfile.mkdtemp(prefix="sak-")
d = os.path.join(tmp, "app")
shutil.copytree(SRC, d, ignore=shutil.ignore_patterns("lager.db*", "lager_dev.db*", "__pycache__", ".git", "fortnox_filer", "logs", "backup", "claude-inbox.*"))
env = dict(os.environ, LAGER_DB=os.path.join(d, "lager.db"), LAGER_TRUSTED_PROXY="127.0.0.1")
chk = {}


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


def pwhash(pw):
    import hashlib, secrets
    s = secrets.token_hex(16)
    return f"pbkdf2${s}${hashlib.pbkdf2_hmac('sha256', pw.encode(), s.encode(), 200_000).hex()}"


class C:
    """En webbläsare: egen kakburk."""
    def __init__(self):
        self.j = http.cookiejar.CookieJar()
        self.o = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.j))

    def req(self, m, path, body=None, hdr=None):
        h = {"X-Requested-With": "lagerapp", "Content-Type": "application/json", **(hdr or {})}
        r = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=m, headers=h)
        try:
            resp = self.o.open(r, timeout=30)
            raw, st, hs = resp.read(), resp.status, resp.headers
        except urllib.error.HTTPError as e:
            raw, st, hs = e.read(), e.code, e.headers
        try:
            j = json.loads(raw)
        except Exception:
            j = None
        return st, j, hs


p = start(); stop(p)
db = sqlite3.connect(env["LAGER_DB"], timeout=20)
db.execute("UPDATE users SET pw_hash=?, must_change=0 WHERE username='admin'", (pwhash("Admin12345"),)); db.commit()
p = start()
sys.path.insert(0, d)
os.environ.pop("LAGER_TRUSTED_PROXY", None)
import sakerhet  # noqa: E402  (testprocessen har ingen betrodd webbserver)
try:
    # ------------------------------------------------ rubriker och kaka
    a = C()
    st, _, hs = a.req("GET", "/")
    chk["skyddsrubriker på sidorna: innehållspolicy, ingen MIME-gissning, ingen inbäddning utifrån"] = (
        "default-src 'self'" in (hs.get("Content-Security-Policy") or "") and "frame-ancestors 'self'" in hs.get("Content-Security-Policy")
        and hs.get("X-Content-Type-Options") == "nosniff" and hs.get("X-Frame-Options") == "SAMEORIGIN" and hs.get("Referrer-Policy") == "same-origin")
    st2, _, hs2 = a.req("GET", "/api/me")
    chk["rubrikerna finns även på API-svar (även fel)"] = st2 == 401 and hs2.get("X-Content-Type-Options") == "nosniff"
    chk["ingen HSTS över vanlig HTTP (kontoret)"] = hs.get("Strict-Transport-Security") is None
    _, _, hs3 = a.req("GET", "/", hdr={"X-Forwarded-Proto": "https"})
    chk["HSTS när webbservern säger HTTPS"] = (hs3.get("Strict-Transport-Security") or "").startswith("max-age=")
    st, me, hs = a.req("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    ck = hs.get("Set-Cookie") or ""
    chk["inloggningskakan: HttpOnly, SameSite=Strict, inte Secure över HTTP (annars går det inte att logga in på kontoret)"] = st == 200 and "HttpOnly" in ck and "SameSite=Strict" in ck and "Secure" not in ck
    b2 = C()
    st, _, hs = b2.req("POST", "/api/login", {"username": "admin", "password": "Admin12345"}, {"X-Forwarded-Proto": "https"})
    chk["inloggningskakan är Secure över HTTPS via webbservern"] = st == 200 and "; Secure" in (hs.get("Set-Cookie") or "")
    chk["/api/me berättar om tvåsteg och lösenordskrav"] = me.get("mfa") is False and me.get("mfa_setup") is False and me.get("pw_min") == 8

    # ------------------------------------------------ riktig adress
    x = C()
    x.req("POST", "/api/login", {"username": "admin", "password": "fel-lösen"}, {"X-Forwarded-For": "203.0.113.5"})
    ip = db.execute("SELECT ip FROM login_log WHERE ok=0 ORDER BY id DESC LIMIT 1").fetchone()[0]
    chk["bakom webbservern loggas besökarens riktiga adress (X-Forwarded-For)"] = ip == "203.0.113.5"
    x.req("POST", "/api/login", {"username": "admin", "password": "fel-lösen"}, {"X-Forwarded-For": "skräp"})
    ip = db.execute("SELECT ip FROM login_log WHERE ok=0 ORDER BY id DESC LIMIT 1").fetchone()[0]
    chk["ogiltig adress i rubriken: anslutningens adress används"] = ip == "127.0.0.1"

    class FakeH:
        def __init__(self, peer, hd):
            self.client_address = (peer, 1); self.headers = hd
    chk["utan betrodd webbserver går det inte att förfalska sin adress eller HTTPS"] = (
        sakerhet.client_ip(FakeH("10.0.0.5", {"X-Forwarded-For": "1.2.3.4"})) == "10.0.0.5"
        and not sakerhet.is_https(FakeH("10.0.0.5", {"X-Forwarded-Proto": "https"})) and sakerhet.cookie_flags(FakeH("10.0.0.5", {"X-Forwarded-Proto": "https"})) == "")

    # ------------------------------------------------ användare
    groups = {r[0]: json.loads(r[1]) for r in db.execute("SELECT id, perms FROM perm_groups")}
    plain = next(g for g, ps in groups.items() if g != 1 and "manage_users" not in ps and "mgmt_view" not in ps)
    invadm = next((g for g, ps in groups.items() if g != 1 and "inventory_admin" in ps and "manage_users" not in ps and "mgmt_view" not in ps), None)
    for un, gid in (("sk_staff", plain), ("sk_staff2", plain), ("sk_inv", invadm or plain), ("sk_admin0", 1)):
        a.req("POST", "/api/users", {"username": un, "display_name": un, "password": "Tillfalligt1", "group_ids": [gid]})
    db.execute("UPDATE users SET must_change=0, pw_hash=? WHERE username LIKE 'sk_%'", (pwhash("Personal123"),)); db.commit()

    # ------------------------------------------------ F1: inställningarna lämnar aldrig ut nycklar
    db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('sl_smtp_password','HEMLIGT-SMTP'),('fx_client_secret','HEMLIGT-FX')"); db.commit()
    si = C(); si.req("POST", "/api/login", {"username": "sk_inv", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.30"})
    st, sv, _ = si.req("GET", "/api/settings")
    st_a, sva, _ = a.req("GET", "/api/settings")
    chk["inställnings-API:t ger bara lagrets inställningar – inga nycklar, inte ens till admin (F1)"] = (
        (invadm is None or st == 200) and set(sva) <= {"company_name", "inventory_date", "deviation_pct", "inventory_categories"}
        and "HEMLIGT" not in json.dumps(sv) + json.dumps(sva))

    # ------------------------------------------------ F4/F8: spärrar
    codes = [C().req("POST", "/api/login", {"username": "sk_staff", "password": "fel"}, {"X-Forwarded-For": "198.51.100.1"})[0] for i in range(10)]
    st_same, _, _ = C().req("POST", "/api/login", {"username": "sk_staff", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.1"})
    st_other, _, _ = C().req("POST", "/api/login", {"username": "sk_staff", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.2"})
    chk["gissning från en adress spärrar bara den adressen – personen loggar in från en annan (F4)"] = codes == [401] * 10 and st_same == 429 and st_other == 200
    # många adresser mot samma konto: bara adresser kontot använt förut släpps in
    C().req("POST", "/api/login", {"username": "sk_staff2", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.77"})
    many = [C().req("POST", "/api/login", {"username": "sk_staff2", "password": "fel"}, {"X-Forwarded-For": f"203.0.113.{i}"})[0] for i in range(30)]
    st_new, _, _ = C().req("POST", "/api/login", {"username": "sk_staff2", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.88"})
    st_known, _, _ = C().req("POST", "/api/login", {"username": "sk_staff2", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.77"})
    chk["angrepp från många adresser: nya adresser spärras, kontots vanliga adress kommer in (F4)"] = many[:29] == [401] * 29 and many[-1] == 429 and st_new == 429 and st_known == 200
    import concurrent.futures as cf
    with cf.ThreadPoolExecutor(30) as ex:
        par = list(ex.map(lambda i: C().req("POST", "/api/login", {"username": "sk_staff", "password": f"fel{i}"}, {"X-Forwarded-For": "198.51.100.150"})[0], range(30)))
    tried = db.execute("SELECT COUNT(*) FROM login_log WHERE ip='198.51.100.150'").fetchone()[0]
    chk["samtidiga gissningar: högst 10 prövas per adress (F8)"] = tried <= 10 and par.count(429) >= 20

    # ------------------------------------------------ tvåstegsinloggning
    st, _, _ = a.req("POST", "/api/me/tvasteg/start", {"password": "fel"})
    chk["inställning kräver lösenordet"] = st == 400
    st, s, _ = a.req("POST", "/api/me/tvasteg/start", {"password": "Admin12345"})
    sec = (s or {}).get("secret", "").replace(" ", "")
    chk["inställningen ger nyckel, otpauth-länk och QR-kod"] = st == 200 and len(sec) == 32 and s["uri"].startswith("otpauth://totp/Petterssons%20Portalen:admin?secret=" + sec) and s["qr"].startswith("<svg")
    try:
        import numpy as np, cv2, re as _re
        m = _re.findall(r"M(\d+),(\d+)h1", s["qr"]); w = int(_re.search(r'viewBox="0 0 (\d+)', s["qr"]).group(1)); sc = 8
        img = np.full((w * sc, w * sc), 255, np.uint8)
        for cx, cy in m:
            img[int(cy) * sc:(int(cy) + 1) * sc, int(cx) * sc:(int(cx) + 1) * sc] = 0
        val = cv2.QRCodeDetector().detectAndDecode(img)[0] or cv2.QRCodeDetectorAruco().detectAndDecode(img)[0]
        chk["QR-koden går att skanna och innehåller rätt länk"] = val == s["uri"]
    except ImportError:
        pass
    st, _, _ = a.req("POST", "/api/me/tvasteg/bekrafta", {"code": "000000" if sakerhet.code_at(sec, int(time.time() // 30)) != "000000" else "111111"})
    chk["fel kod vid inställning nekas"] = st == 400
    old = C(); old.req("POST", "/api/login", {"username": "admin", "password": "Admin12345"}, {"X-Forwarded-For": "198.51.100.60"})
    now_step = int(time.time() // 30)
    st, r, _ = a.req("POST", "/api/me/tvasteg/bekrafta", {"code": sakerhet.code_at(sec, now_step)})
    rec = (r or {}).get("recovery", [])
    chk["rätt kod slår på tvåsteg och ger 10 reservkoder"] = st == 200 and len(rec) == 10 and len(set(rec)) == 10
    chk["när tvåsteg slås på loggas kontots andra inloggningar ut (F7)"] = old.req("GET", "/api/me")[0] == 401 and a.req("GET", "/api/me")[0] == 200
    row = db.execute("SELECT mfa_secret, mfa_recovery FROM users WHERE username='admin'").fetchone()
    chk["reservkoderna sparas bara som hash"] = row[0] == sec and all(c not in row[1] for c in rec)
    n = C()
    st, j, _ = n.req("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    chk["inloggning utan kod: 401 med mfa-flagga, ingen kaka"] = st == 401 and j.get("mfa") is True and not list(n.j)
    st, j, _ = n.req("POST", "/api/login", {"username": "admin", "password": "Admin12345", "code": "123"})
    chk["fel kod: nekas"] = st == 401 and j.get("error") == "Koden stämmer inte"
    st, _, _ = n.req("POST", "/api/login", {"username": "admin", "password": "Admin12345", "code": sakerhet.code_at(sec, now_step)})
    chk["samma kod går inte att använda två gånger"] = st == 401
    st, j, _ = n.req("POST", "/api/login", {"username": "admin", "password": "fel", "code": sakerhet.code_at(sec, now_step + 1)})
    chk["rätt kod men fel lösenord: nekas med samma meddelande som vanligt"] = st == 401 and j.get("error") == "Fel användarnamn eller lösenord"
    with cf.ThreadPoolExecutor(8) as ex:
        par = list(ex.map(lambda i: C().req("POST", "/api/login", {"username": "admin", "password": "Admin12345", "code": sakerhet.code_at(sec, now_step + 1)},
                                            {"X-Forwarded-For": f"198.51.100.{170 + i}"})[0], range(8)))
    chk["samma kod i samtidiga inloggningar godtas bara en gång (F8)"] = par.count(200) == 1
    st1, _, _ = C().req("POST", "/api/login", {"username": "admin", "password": "Admin12345", "code": rec[0]})
    st2, _, _ = C().req("POST", "/api/login", {"username": "admin", "password": "Admin12345", "code": rec[0].upper()})
    chk["reservkod fungerar en gång"] = st1 == 200 and st2 == 401
    st, _, _ = a.req("POST", "/api/me/tvasteg/av", {"password": "Admin12345", "code": "999999"})
    chk["avstängning kräver giltig kod"] = st == 400
    st, _, _ = a.req("POST", "/api/me/tvasteg/start", {"password": "Admin12345"})
    chk["byta till ny telefon kräver koden från den gamla (F7)"] = st == 400
    tries = [a.req("POST", "/api/me/tvasteg/reservkoder", {"code": f"{i:06d}"})[0] for i in range(11)]
    chk["kodfälten för inloggade: spärr efter 10 fel (F7)"] = 0 < tries.count(400) <= 10 and tries[-1] == 429 and tries == sorted(tries)
    sakerhet_ok = a.req("GET", "/api/me")[0] == 200
    # angrepp mot ett konto med tvåsteg: rätt lösenord + kod släpps in även från en ny adress
    many = [C().req("POST", "/api/login", {"username": "admin", "password": "fel"}, {"X-Forwarded-For": f"192.0.2.{i}"})[0] for i in range(31)]
    while int(time.time() // 30) <= now_step + 1:
        time.sleep(1)
    st, _, _ = C().req("POST", "/api/login", {"username": "admin", "password": "Admin12345", "code": sakerhet.code_at(sec, int(time.time() // 30))}, {"X-Forwarded-For": "192.0.2.200"})
    chk["angrepp mot admin: rätt lösenord och kod från appen kommer ändå in (F4)"] = st == 200 and sakerhet_ok
    last_step = int(time.time() // 30)

    # ------------------------------------------------ F7: lösenordsbyte loggar ut andra
    o1, o2 = C(), C()
    o1.req("POST", "/api/login", {"username": "sk_staff", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.3"})
    o2.req("POST", "/api/login", {"username": "sk_staff", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.4"})
    st_same, _, _ = o1.req("POST", "/api/me/password", {"old": "Personal123", "new": "Personal123"})
    st, _, _ = o1.req("POST", "/api/me/password", {"old": "Personal123", "new": "Personal1234"})
    chk["lösenordsbyte: andra inloggningar avslutas, den egna fortsätter; samma lösenord igen nekas (F7, F14)"] = (
        st == 200 and st_same == 400 and o2.req("GET", "/api/me")[0] == 401 and o1.req("GET", "/api/me")[0] == 200)
    tok = db.execute("SELECT token FROM sessions LIMIT 1").fetchone()[0]
    chk["inloggningsnycklar sparas bara som hash (F12)"] = len(tok) == 64 and all(len(t[0]) == 64 for t in db.execute("SELECT token FROM sessions"))

    # ------------------------------------------------ F2: glömt lösenord
    real = C(); st, rq, _ = real.req("POST", "/api/reset/request", {"username": "sk_staff2"}, {"X-Forwarded-For": "198.51.100.40"})
    evil = C(); st2, eq, _ = evil.req("POST", "/api/reset/request", {"username": "sk_staff2"}, {"X-Forwarded-For": "198.51.100.41"})
    _, ghost, _ = C().req("POST", "/api/reset/request", {"username": "finns_inte_alls"}, {"X-Forwarded-For": "198.51.100.42"})
    _, gst, _ = C().req("POST", "/api/reset/status", {"token": ghost["token"]})
    chk["okänt användarnamn ger samma svar som ett riktigt (avslöjar inte vilka som finns)"] = set(ghost) == set(rq) and gst.get("status") == "pending"
    _, pend, _ = a.req("GET", "/api/reset/pending")
    mine = [x for x in pend if x["username"] == "sk_staff2"]
    chk["en ny begäran avbryter inte någon annans – båda väntar (F2)"] = st == 200 and st2 == 200 and len(mine) == 2 and "code" not in json.dumps(pend).lower().replace("check", "")
    evil_id = max(x["id"] for x in mine); real_id = min(x["id"] for x in mine)
    s_no, _, _ = a.req("POST", f"/api/reset/{evil_id}/approve", {})
    s_wrong, _, _ = a.req("POST", f"/api/reset/{evil_id}/approve", {"code": rq["code"]})
    s_ok, _, _ = a.req("POST", f"/api/reset/{real_id}/approve", {"code": rq["code"].lower().replace("-", " ")})
    _, rs, _ = real.req("POST", "/api/reset/status", {"token": rq["token"]})
    _, es, _ = evil.req("POST", "/api/reset/status", {"token": eq["token"]})
    chk["godkännande kräver kontrollkoden från personens skärm; fel kod nekas, angriparens begäran avbryts (F2)"] = (
        s_no == 400 and s_wrong == 400 and s_ok == 200 and rs.get("password") and es.get("status") == "cancelled" and "password" not in es)

    # ------------------------------------------------ F3: skärmkoppling
    import threading as _th
    def _pairspam():
        for _ in range(4):
            C().req("POST", "/api/display/pair", {"code": "000001"}, {"X-Forwarded-For": "198.51.100.90"})
    ts_ = [_th.Thread(target=_pairspam) for _ in range(5)]
    for t_ in ts_: t_.start()
    time.sleep(.5); t0 = time.time(); st, _, _ = a.req("GET", "/api/me"); dt = time.time() - t0
    for t_ in ts_: t_.join()
    chk["felaktiga kopplingskoder fryser inte Portalen (F3)"] = st == 200 and dt < 1.0
    st, _, _ = C().req("POST", "/api/display/pair", {"code": "000002"}, {"X-Forwarded-For": "198.51.100.90"})
    chk["kopplingskoder: spärr per adress efter 10 fel (F3)"] = st == 429

    # ------------------------------------------------ F10: felmeddelanden och trasiga förfrågningar
    st, j, _ = C().req("POST", "/api/login", [1], {"X-Forwarded-For": "198.51.100.91"})
    chk["serverfel visar inga detaljer om koden (F10)"] = st == 500 and "list" not in json.dumps(j) and "attribute" not in json.dumps(j)
    import socket as _so
    sk = _so.create_connection(("127.0.0.1", PORT), timeout=5)
    sk.sendall(b"POST /api/login HTTP/1.1\r\nHost: x\r\nX-Requested-With: lagerapp\r\nContent-Length: -1\r\n\r\n")
    try:
        resp = sk.recv(200)
    except Exception:
        resp = b""
    sk.close()
    chk["negativ längd avvisas direkt (F10)"] = b" 400 " in resp

    # ------------------------------------------------ publikt läge
    s2 = C(); s2.req("POST", "/api/login", {"username": "sk_admin0", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.7"})
    st, _, _ = s2.req("PUT", "/api/sakerhet/lage", {"public_mode": True})
    chk["publikt läge kan inte slås på av någon utan egen tvåstegsinloggning"] = st == 400
    st, _, _ = a.req("PUT", "/api/sakerhet/lage", {"public_mode": True}, {"X-Forwarded-Proto": "https"})
    st_http, _, _ = a.req("PUT", "/api/sakerhet/lage", {"public_mode": True})
    st_missing, jm, _ = st, None, None
    _, jm, _ = a.req("PUT", "/api/sakerhet/lage", {"public_mode": True}, {"X-Forwarded-Proto": "https"})
    chk["publikt läge: bara över HTTPS via webbservern, och inte medan en admin saknar tvåsteg (F5/F6)"] = st == 400 and st_http == 400 and "sk_admin0" in (jm or {}).get("missing", [])
    db.execute("UPDATE users SET active=0 WHERE username='sk_admin0'"); db.commit()
    st, _, _ = a.req("PUT", "/api/sakerhet/lage", {"public_mode": True}, {"X-Forwarded-Proto": "https"})
    chk["admin med tvåsteg slår på publikt läge"] = st == 200
    st, _, _ = C().req("POST", "/api/reset/request", {"username": "sk_staff"}, {"X-Forwarded-For": "198.51.100.43"})
    chk["publikt läge: Glömt lösenordet är avstängt – administratören återställer"] = st == 403
    # en ny administratör efter flytten
    a.req("POST", "/api/users", {"username": "sk_admin2", "display_name": "SK Admin", "password": "Tillfalligt1", "group_ids": [1]})
    db.execute("UPDATE users SET must_change=0, pw_hash=? WHERE username='sk_admin2'", (pwhash("Personal123"),)); db.commit()
    s2 = C(); s2.req("POST", "/api/login", {"username": "sk_admin2", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.7"})
    st, me2, _ = s2.req("GET", "/api/me")
    st_items, _, _ = s2.req("GET", "/api/categories")
    st_status, j2, _ = s2.req("GET", "/api/me/tvasteg")
    chk["publikt läge: admin utan tvåsteg måste ställa in det först, allt annat nekas"] = me2.get("mfa_setup") is True and st_items == 403 and st_status == 200 and j2.get("needs_enroll_code") is True
    st, _, _ = s2.req("POST", "/api/me/tvasteg/start", {"password": "Personal123"})
    chk["publikt läge: lösenordet räcker inte för att koppla en telefon till ett adminkonto (F6)"] = st == 400
    uid2 = db.execute("SELECT id FROM users WHERE username='sk_admin2'").fetchone()[0]
    _, ec, _ = a.req("POST", f"/api/sakerhet/anvandare/{uid2}/installningskod", {})
    _, s, _ = s2.req("POST", "/api/me/tvasteg/start", {"password": "Personal123", "enroll_code": ec["enroll_code"]})
    sec2 = s["secret"].replace(" ", "")
    st, _, _ = s2.req("POST", "/api/me/tvasteg/bekrafta", {"code": sakerhet.code_at(sec2, int(time.time() // 30))})
    st_items, _, _ = s2.req("GET", "/api/categories")
    chk["med inställningskod från en administratör: tvåsteg på och allt nås igen"] = st == 200 and st_items == 200
    st_cat_s = None
    s3 = C(); st, me3, _ = s3.req("POST", "/api/login", {"username": "sk_staff", "password": "Personal1234"}, {"X-Forwarded-For": "198.51.100.8"})
    st_cat, _, _ = s3.req("GET", "/api/status")
    chk["publikt läge: vanlig personal utan tvåsteg arbetar som vanligt"] = st == 200 and me3.get("mfa_setup") is False and st_cat == 200
    st, _, _ = s3.req("POST", "/api/me/password", {"old": "Personal1234", "new": "Kort12345a"})
    st2, _, _ = s3.req("POST", "/api/me/password", {"old": "Personal1234", "new": "Langre12345a"})
    chk["publikt läge: personalens eget lösenord minst 12 tecken"] = st == 400 and st2 == 200 and me3.get("pw_min") == 12
    st, _, _ = s2.req("POST", "/api/me/tvasteg/av", {"password": "Personal123", "code": sakerhet.code_at(sec2, int(time.time() // 30) + 1)})
    chk["obligatorisk tvåsteg kan inte stängas av"] = st == 400
    st, rr, _ = a.req("POST", f"/api/sakerhet/anvandare/{uid2}/aterstall", {})
    st_after, _, _ = s2.req("GET", "/api/me")
    row = db.execute("SELECT mfa_secret FROM users WHERE id=?", (uid2,)).fetchone()
    enroll2 = (rr or {}).get("enroll_code", "")
    chk["admin kan återställa någons tvåsteg (personen loggas ut och får en inställningskod)"] = st == 200 and row[0] is None and st_after == 401 and len(enroll2) >= 9
    st, ad, _ = a.req("GET", "/api/sakerhet")
    whats = [l["what"] for l in ad["log"]]
    chk["säkerhetssidan: läge, personal, misslyckade inloggningar och logg"] = (st == 200 and ad["public_mode"] is True and any(u["username"] == "sk_admin2" for u in ad["users"])
        and not any(u["username"] == "counter" for u in ad["users"]) and ad["failed_logins"] and "Publikt läge PÅ" in whats and any("inställningskod" in w for w in whats))
    st, _, _ = s3.req("GET", "/api/sakerhet")
    chk["säkerhetssidan bara för admin"] = st == 403
    log = open(os.path.join(d, "test.log")).read()
    chk["lösenord, nycklar och koder hamnar aldrig i serverloggen"] = sec not in log and rec[1] not in log and "Admin12345" not in log and enroll2 not in log and rq["code"] not in log

    # ------------------------------------------------ webbläsaren: inloggning med kod, sidan Säkerhet, innehållspolicyn
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        br = pw.chromium.launch(); errs, csp = [], []
        pg = br.new_context(viewport={"width": 1300, "height": 950}).new_page()
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: csp.append(m.text) if "Content Security Policy" in m.text or "Refused to" in m.text else None)
        pg.goto(B + "/?app=1"); pg.wait_for_selector("#loginForm")
        pg.fill("#loginForm [name=username]", "admin"); pg.fill("#loginForm [name=password]", "Admin12345")
        pg.click("#loginForm button.primary"); pg.wait_for_selector("#loginCodeWrap:not(.hidden)")
        chk["inloggningssidan: kodfältet visas efter lösenordet"] = pg.is_visible("#loginForm [name=code]")
        while int(time.time() // 30) <= last_step:  # vänta på ett tidssteg vars kod inte redan är använd
            time.sleep(1)
        pg.fill("#loginForm [name=code]", sakerhet.code_at(sec, int(time.time() // 30)))
        with pg.expect_response(lambda x: x.url.endswith("/api/login")) as lr:
            pg.click("#loginForm button.primary")
        chk["inloggning med kod i webbläsaren fungerar"] = lr.value.status == 200
        pg.goto(B + "/tvasteg")
        try:
            pg.wait_for_selector("#admin h2", timeout=8000)
        except Exception:
            print("DBG", errs, pg.inner_text("body")[:800]); pg.screenshot(path="/tmp/sak_dbg.png"); raise
        t = pg.inner_text("body"); pg.screenshot(path="/tmp/sakerhet.png", full_page=True)
        chk["sidan Säkerhet visar egen status och administrationen"] = "Påslagen" in t and "Publikt läge" in t and "sk_admin2" in t
        for path in ("/?app=1", "/admin/system", "/kampanj", "/prislista", "/saljmote", "/marknad", "/overskott", "/shoppen", "/direktorder",
                     "/admin/development", "/admin/systemoversikt", "/admin/kundinloggningar", "/admin/mcp", "/admin/kvalitet", "/admin/my-workspace", "/display?preview=1"):
            pg.goto(B + path); pg.wait_for_load_state("networkidle"); time.sleep(.4)
        chk["innehållspolicyn stoppar inget på Portalens sidor"] = not csp
        chk["inga skriptfel"] = not errs
        # en admin utan tvåsteg i publikt läge skickas till inställningen
        pg2 = br.new_context().new_page(); pg2.on("pageerror", lambda e: errs.append(str(e)))
        pg2.goto(B + "/?app=1"); pg2.wait_for_selector("#loginForm")
        pg2.fill("#loginForm [name=username]", "sk_admin2"); pg2.fill("#loginForm [name=password]", "Personal123")
        pg2.click("#loginForm button.primary"); pg2.wait_for_url("**/tvasteg", timeout=15000); pg2.wait_for_selector("#startBtn")
        chk["publikt läge: admin utan tvåsteg skickas till inställningen"] = pg2.is_visible("#forcedNote")
        pg2.fill("#sEnroll", enroll2); pg2.fill("#sPw", "Personal123"); pg2.click("#startBtn"); pg2.wait_for_selector(".qr svg")
        sec3 = pg2.text_content(".key").replace(" ", "")
        pg2.fill("#cCode", sakerhet.code_at(sec3, int(time.time() // 30))); pg2.click("#confBtn"); pg2.wait_for_selector(".codes span")
        chk["inställningen i webbläsaren: QR, kod, reservkoder"] = len(pg2.query_selector_all(".codes span")) == 10
        pg2.screenshot(path="/tmp/sakerhet_klar.png", full_page=True)
        pg2.click("#contBtn"); pg2.wait_for_load_state("networkidle"); time.sleep(1)
        chk["därefter öppnas Portalen som vanligt"] = "/tvasteg" not in pg2.url and "Ställ in tvåstegsinloggning" not in pg2.inner_text("body")
        br.close()
    a.req("PUT", "/api/sakerhet/lage", {"public_mode": False})
finally:
    stop(p)

ok = all(chk.values())
for k, v in chk.items():
    print(("✓ " if v else "✗ ") + k)
print(f"{sum(chk.values())}/{len(chk)} kontroller godkända")
sys.exit(0 if ok else 1)
