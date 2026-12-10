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
    a.req("POST", "/api/users", {"username": "sk_admin2", "display_name": "SK Admin", "password": "Tillfalligt1", "group_ids": [1]})
    a.req("POST", "/api/users", {"username": "sk_staff", "display_name": "SK Personal", "password": "Tillfalligt1", "group_ids": [plain]})
    db.execute("UPDATE users SET must_change=0, pw_hash=? WHERE username IN ('sk_admin2','sk_staff')", (pwhash("Personal123"),)); db.commit()

    # ------------------------------------------------ spärr per personalkonto
    codes = [C().req("POST", "/api/login", {"username": "sk_staff", "password": "fel"}, {"X-Forwarded-For": f"198.51.100.{i}"})[0] for i in range(10)]
    st, _, _ = C().req("POST", "/api/login", {"username": "sk_staff", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.99"})
    chk["personalkonto spärras efter 10 fel på 15 min även från olika adresser (rätt lösenord nekas sedan)"] = codes == [401] * 10 and st == 429
    st, _, _ = C().req("POST", "/api/login", {"username": "sk_admin2", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.99"})
    chk["spärren gäller bara det kontot"] = st == 200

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
    now_step = int(time.time() // 30)
    st, r, _ = a.req("POST", "/api/me/tvasteg/bekrafta", {"code": sakerhet.code_at(sec, now_step)})
    rec = (r or {}).get("recovery", [])
    chk["rätt kod slår på tvåsteg och ger 10 reservkoder"] = st == 200 and len(rec) == 10 and len(set(rec)) == 10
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
    st, j, _ = n.req("POST", "/api/login", {"username": "admin", "password": "Admin12345", "code": sakerhet.code_at(sec, now_step + 1)})
    chk["rätt lösenord + ny kod: inloggad"] = st == 200 and j.get("mfa") is True
    st1, _, _ = C().req("POST", "/api/login", {"username": "admin", "password": "Admin12345", "code": rec[0]})
    st2, _, _ = C().req("POST", "/api/login", {"username": "admin", "password": "Admin12345", "code": rec[0].upper()})
    chk["reservkod fungerar en gång"] = st1 == 200 and st2 == 401
    st, _, _ = a.req("POST", "/api/me/tvasteg/av", {"password": "Admin12345", "code": "999999"})
    chk["avstängning kräver giltig kod"] = st == 400

    # ------------------------------------------------ publikt läge
    s2 = C(); s2.req("POST", "/api/login", {"username": "sk_admin2", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.7"})
    st, _, _ = s2.req("PUT", "/api/sakerhet/lage", {"public_mode": True})
    chk["publikt läge kan inte slås på av någon utan egen tvåstegsinloggning"] = st == 400
    st, _, _ = a.req("PUT", "/api/sakerhet/lage", {"public_mode": True})
    chk["admin med tvåsteg slår på publikt läge"] = st == 200
    st, me2, _ = s2.req("GET", "/api/me")
    st_items, _, _ = s2.req("GET", "/api/categories")
    st_status, _, _ = s2.req("GET", "/api/me/tvasteg")
    chk["publikt läge: admin utan tvåsteg måste ställa in det först, allt annat nekas"] = me2.get("mfa_setup") is True and st_items == 403 and st_status == 200
    # sk_staff är spärrad sedan förra delen (10 fel): spärren lever i minnet, så en omstart rensar den
    stop(p); p = start()
    s3 = C(); st, me3, _ = s3.req("POST", "/api/login", {"username": "sk_staff", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.8"})
    st_cat, _, _ = s3.req("GET", "/api/status")
    chk["publikt läge: vanlig personal utan tvåsteg arbetar som vanligt"] = st == 200 and me3.get("mfa_setup") is False and st_cat == 200
    st, _, _ = s3.req("POST", "/api/me/password", {"old": "Personal123", "new": "Kort12345a"})
    st2, _, _ = s3.req("POST", "/api/me/password", {"old": "Personal123", "new": "Langre12345a"})
    chk["publikt läge: personalens eget lösenord minst 12 tecken"] = st == 400 and st2 == 200 and me3.get("pw_min") == 12
    # admin2 ställer in tvåsteg (tillåtet trots spärren) och kommer sedan åt allt
    s2 = C(); s2.req("POST", "/api/login", {"username": "sk_admin2", "password": "Personal123"}, {"X-Forwarded-For": "198.51.100.7"})
    _, s, _ = s2.req("POST", "/api/me/tvasteg/start", {"password": "Personal123"})
    sec2 = s["secret"].replace(" ", "")
    st, _, _ = s2.req("POST", "/api/me/tvasteg/bekrafta", {"code": sakerhet.code_at(sec2, int(time.time() // 30))})
    st_items, _, _ = s2.req("GET", "/api/categories")
    chk["efter inställning kommer admin/ledning åt allt igen"] = st == 200 and st_items == 200
    st, _, _ = s2.req("POST", "/api/me/tvasteg/av", {"password": "Personal123", "code": sakerhet.code_at(sec2, int(time.time() // 30) + 1)})
    chk["obligatorisk tvåsteg kan inte stängas av"] = st == 400
    uid2 = db.execute("SELECT id FROM users WHERE username='sk_admin2'").fetchone()[0]
    st, _, _ = a.req("POST", f"/api/sakerhet/anvandare/{uid2}/aterstall", {})
    st_after, _, _ = s2.req("GET", "/api/me")
    row = db.execute("SELECT mfa_secret FROM users WHERE id=?", (uid2,)).fetchone()
    chk["admin kan återställa någons tvåsteg (personen loggas ut)"] = st == 200 and row[0] is None and st_after == 401
    st, ad, _ = a.req("GET", "/api/sakerhet")
    whats = [l["what"] for l in ad["log"]]
    chk["säkerhetssidan: läge, personal, misslyckade inloggningar och logg"] = (st == 200 and ad["public_mode"] is True and any(u["username"] == "sk_admin2" for u in ad["users"])
        and not any(u["username"] == "counter" for u in ad["users"]) and ad["failed_logins"] and "Publikt läge PÅ" in whats and any("återställde" in w for w in whats))
    st, _, _ = s3.req("GET", "/api/sakerhet")
    chk["säkerhetssidan bara för admin"] = st == 403
    log = open(os.path.join(d, "test.log")).read()
    chk["lösenord, nycklar och koder hamnar aldrig i serverloggen"] = sec not in log and rec[1] not in log and "Admin12345" not in log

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
        while int(time.time() // 30) <= now_step + 1:  # vänta på ett tidssteg vars kod inte redan är använd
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
        pg2.fill("#sPw", "Personal123"); pg2.click("#startBtn"); pg2.wait_for_selector(".qr svg")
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
