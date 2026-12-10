"""Säkerhet inför publicering (Mattias 2026-12-10, planen "Portalen på publik server hos GleSYS", steg 1).

Allt här är byggt så att Portalen fungerar exakt som förut på datorn på kontoret. Det som bara gäller på servern slås på
av en administratör i Systemadministration → Säkerhet (inställningen "Publikt läge"), på flyttdagen:

  * Riktig besökaradress bakom webbservern (Caddy). Rubriken X-Forwarded-For litas BARA på när anropet kommer från en
    adress i miljövariabeln LAGER_TRUSTED_PROXY (på servern: 127.0.0.1). Annars används anslutningens egen adress, så
    ingen kan förfalska sin adress genom att skicka rubriken själv. Spärren mot gissade lösenord räknar då per besökare,
    inte en gemensam räknare för alla (som annars skulle låta en angripare låsa ute alla).
  * HTTPS känns igen på X-Forwarded-Proto från samma betrodda webbserver. Då märks inloggningskakan Secure och
    webbläsaren tvingas till HTTPS (HSTS). Över vanlig HTTP på kontoret ändras ingenting.
  * Skyddsrubriker på alla svar: ingen inbäddning på andra sajter, ingen MIME-gissning, inga hänvisningsadresser ut,
    och en innehållspolicy som bara tillåter Portalens egna filer (inga externa skript).
  * Spärr per personalkonto: 10 fel på 15 minuter (kundkonton har redan 5).
  * Tvåstegsinloggning med kod från en app (TOTP, RFC 6238, samma som Microsoft/Google Authenticator) och tio
    reservkoder som visas en gång och sparas som hash. Varje person kan slå på det själv. I Publikt läge är det
    obligatoriskt för administratörer och ledning ("två steg admin och ledning", Mattias 2026-12-10): de kommer
    inte åt något förrän det är inställt.
  * I Publikt läge måste personalens egna lösenord ha minst 12 tecken.
Lösenord, hemliga nycklar och reservkoder skrivs aldrig i loggen eller till en AI.
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import struct
import threading
import time

srv = None
STEP = 30
DIGITS = 6
_lock = threading.Lock()
ISSUER = "Petterssons Portalen"
TRUSTED = {a.strip() for a in os.environ.get("LAGER_TRUSTED_PROXY", "").split(",") if a.strip()}
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self' data:; connect-src 'self'; frame-src 'self' blob:; frame-ancestors 'self'; object-src 'none'; base-uri 'self'; form-action 'self'")


def init(server_module, c):
    global srv
    srv = server_module
    have = {r[1] for r in c.execute("PRAGMA table_info(users)")}
    for col, typ in (("mfa_secret", "TEXT"), ("mfa_pending", "TEXT"), ("mfa_step", "INTEGER"), ("mfa_recovery", "TEXT"), ("mfa_since", "TEXT"),
                     ("mfa_enroll", "TEXT"), ("mfa_enroll_until", "TEXT")):
        if col not in have:
            c.execute(f"ALTER TABLE users ADD COLUMN {col} {typ}")   # additivt
    c.execute("DELETE FROM sessions WHERE length(token)<>64")   # inloggningar från före del 117 (token i klartext) avslutas
    c.execute("CREATE TABLE IF NOT EXISTS security_log (id INTEGER PRIMARY KEY, ts TEXT, who TEXT, what TEXT)")
    if "check_hash" not in {r[1] for r in c.execute("PRAGMA table_info(reset_requests)")}:
        c.execute("ALTER TABLE reset_requests ADD COLUMN check_hash TEXT")   # kontrollkod för "Glömt lösenordet" (F2)
    c.commit()


# ------------------------------------------------------------------ adress och HTTPS
def client_ip(h):
    peer = h.client_address[0]
    if peer in TRUSTED:
        xff = str(h.headers.get("X-Forwarded-For") or "").split(",")
        cand = xff[-1].strip() if xff and xff[-1].strip() else ""   # sista ledet = den adress webbservern själv såg
        try:
            return str(ipaddress.ip_address(cand))
        except ValueError:
            return peer
    return peer


def is_https(h):
    return h.client_address[0] in TRUSTED and str(h.headers.get("X-Forwarded-Proto") or "").lower() == "https"


def security_headers(h):
    out = [("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "SAMEORIGIN"), ("Referrer-Policy", "same-origin"),
           ("Content-Security-Policy", CSP), ("Permissions-Policy", "camera=(), microphone=(), geolocation=()")]
    if is_https(h):
        out.append(("Strict-Transport-Security", "max-age=31536000"))
    return out


def cookie_flags(h):
    return "; Secure" if is_https(h) else ""


# ------------------------------------------------------------------ hjälp mot gissning och utbyte
def prune(d, ttl, now=None):
    """Rensa gamla poster i en räknare {nyckel: (antal, första)} så att den inte växer utan gräns (F11)."""
    now = now or time.time()
    if len(d) > 2000:
        for k in [k for k, v in list(d.items()) if now - (v[1] if isinstance(v, tuple) else v) > ttl]:
            d.pop(k, None)


_CODE_CH = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def check_code():
    """Kontrollkod som personen som glömt lösenordet läser upp för administratören, t.ex. 'KR7-P4Q'."""
    c = "".join(secrets.choice(_CODE_CH) for _ in range(6))
    return c[:3] + "-" + c[3:]


def norm_code(c):
    return "".join(ch for ch in str(c or "").upper() if ch.isalnum())


_pair = {}          # ip -> (fel, första)
_pair_total = [0, 0.0]   # fel totalt sedan senaste kod (alla adresser)


def pair_allowed(ip):
    with _lock:
        n, first = _pair.get(ip, (0, time.time()))
    return not (n >= 10 and time.time() - first < 900)


def pair_failed(ip):
    """Räkna ett fel. Sant när de väntande kopplingskoderna ska ogiltigförklaras (20 fel inom 15 min, oavsett adress)."""
    now = time.time()
    with _lock:
        n, first = _pair.get(ip, (0, now))
        if now - first >= 900:
            n, first = 0, now
        _pair[ip] = (n + 1, first)
        prune(_pair, 900, now)
        if now - _pair_total[1] >= 900:
            _pair_total[0], _pair_total[1] = 0, now
        _pair_total[0] += 1
        if _pair_total[0] >= 20:
            _pair_total[0], _pair_total[1] = 0, now
            return True
    return False


_fake = {}


def fake_reset(th):
    with _lock:
        _fake[th] = time.time()
        if len(_fake) > 5000:
            for k in [k for k, t in _fake.items() if time.time() - t > 86400]:
                _fake.pop(k, None)


def fake_reset_status(th):
    with _lock:
        t = _fake.get(th)
    return t is not None and time.time() - t < 86400


# ------------------------------------------------------------------ inställningar
def public_mode():
    try:
        return srv.get_setting("public_mode", "") == "1"
    except Exception:
        return False


def is_staff(u):
    import kampanjorder
    return u is not None and not kampanjorder.is_customer(u)


def mfa_required(u):
    """Obligatorisk tvåstegsinloggning: i Publikt läge för administratörer och ledning."""
    if not public_mode() or not is_staff(u):
        return False
    ps = srv.perms_of(u)
    return "manage_users" in ps or "mgmt_view" in ps


def mfa_on(u):
    try:
        return bool(u["mfa_secret"])
    except (IndexError, KeyError):
        return False


def setup_needed(u):
    return mfa_required(u) and not mfa_on(u)


def min_password(u):
    import kampanjorder
    if kampanjorder.is_customer(u):
        return 10
    return 12 if public_mode() else 8


# ------------------------------------------------------------------ spärrar vid inloggning (granskningen F4/F8)
# Varje FÖRSÖK räknas innan lösenordet prövas (inte bara misslyckanden efteråt), så parallella anrop inte får fler gissningar.
# Ett lyckat försök nollställer adressens och kontots räknare för den adressen.
#  * per adress: 10 försök på 15 minuter, oavsett användarnamn
#  * per konto OCH adress: kund 5, personal 10 – den som gissar från en adress låser bara ute sig själv
#  * per konto totalt (gissning från många adresser): kund 20, personal 30. Då släpps bara inloggningar igenom från en
#    adress kontot har loggat in från tidigare (90 dagar), eller med rätt kod från appen. Så kan ingen låsa ute admin
#    eller en kund på kontoret genom att skicka fel lösenord var 15:e minut.
WINDOW = 900
_ip, _pair_acct, _acct, _code_fail = {}, {}, {}, {}


def _count(d, k, now):
    n, first = d.get(k, (0, now))
    return (0, now) if now - first >= WINDOW else (n, first)


def _inc(d, k, now):
    n, first = _count(d, k, now)
    d[k] = (n + 1, first)


def login_gate(ip, uid, customer, known_ip):
    """None = släpp igenom; "ip"/"konto" = spärrad; "angrepp" = kontot angrips från många adresser (släpps bara med appkod)."""
    now = time.time()
    with _lock:
        for d in (_ip, _pair_acct, _acct):
            prune(d, WINDOW, now)
        if _count(_ip, ip, now)[0] >= 10:
            return "ip"
        state = None
        if uid is not None:
            if _count(_pair_acct, (uid, ip), now)[0] >= (5 if customer else 10):
                return "konto"
            if _count(_acct, uid, now)[0] >= (20 if customer else 30) and not known_ip:
                state = "angrepp"
            _inc(_pair_acct, (uid, ip), now)
            _inc(_acct, uid, now)
        _inc(_ip, ip, now)
    return state


def login_ok(ip, uid):
    with _lock:
        _ip.pop(ip, None)
        _pair_acct.pop((uid, ip), None)


def code_gate(uid):
    """Kodfälten för den som redan är inloggad (stäng av, nya reservkoder, byt app): 10 fel på 15 minuter (F7)."""
    now = time.time()
    with _lock:
        prune(_code_fail, WINDOW, now)
        if _count(_code_fail, uid, now)[0] >= 10:
            raise srv.ApiError(429, "För många felaktiga koder. Vänta 15 minuter.")


def code_failed(uid):
    with _lock:
        _inc(_code_fail, uid, time.time())


# ------------------------------------------------------------------ TOTP (RFC 6238)
def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _key(secret):
    s = secret.upper().replace(" ", "")
    return base64.b32decode(s + "=" * (-len(s) % 8))


def code_at(secret, step):
    mac = hmac.new(_key(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    o = mac[-1] & 0x0F
    n = (struct.unpack(">I", mac[o:o + 4])[0] & 0x7FFFFFFF) % (10 ** DIGITS)
    return str(n).zfill(DIGITS)


def verify(secret, code, last_step=None, now=None):
    """Steget koden gäller (±30 sekunder) eller None. En kod som redan använts (samma eller tidigare steg) godtas inte igen."""
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(code) != DIGITS or not secret:
        return None
    cur = int((now or time.time()) // STEP)
    for st in (cur, cur - 1, cur + 1):
        if hmac.compare_digest(code_at(secret, st), code) and (last_step is None or st > last_step):
            return st
    return None


def otpauth_uri(secret, username):
    from urllib.parse import quote
    label = quote(f"{ISSUER}:{username}", safe=":@")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}"   # standardvärden: SHA1, 6 siffror, 30 sekunder


def _rhash(code):
    return hashlib.sha256(("ps-recovery:" + code.replace("-", "").replace(" ", "").lower()).encode()).hexdigest()


def new_recovery():
    codes = ["-".join(secrets.token_hex(3)[i:i + 3] for i in (0, 3)) + "-" + secrets.token_hex(2) for _ in range(10)]
    return codes, [_rhash(x) for x in codes]


def check_second_factor(c, u, code):
    """Kod från appen eller en oanvänd reservkod. Sant om godkänd (och den förbrukas).
    Läser raden på nytt och förbrukar med ett villkorat UPDATE, så samma kod inte kan användas i två samtidiga anrop (F8).
    Anroparen håller db_lock."""
    r = c.execute("SELECT id, username, mfa_secret, mfa_step, mfa_recovery FROM users WHERE id=?", (u["id"],)).fetchone()
    if not r or not r["mfa_secret"]:
        return False
    st = verify(r["mfa_secret"], code, r["mfa_step"])
    if st is not None:
        cur = c.execute("UPDATE users SET mfa_step=? WHERE id=? AND (mfa_step IS NULL OR mfa_step<?)", (st, r["id"], st))
        return cur.rowcount == 1
    old = r["mfa_recovery"] or "[]"
    rec = json.loads(old)
    hsh = _rhash(str(code or ""))
    if hsh in rec:
        rec.remove(hsh)
        cur = c.execute("UPDATE users SET mfa_recovery=? WHERE id=? AND mfa_recovery=?", (json.dumps(rec), r["id"], old))
        if cur.rowcount == 1:
            _log(c, r["username"], f"reservkod använd ({len(rec)} kvar)")
            return True
    return False


def _log(c, who, what):
    c.execute("INSERT INTO security_log(ts, who, what) VALUES(?,?,?)", (srv.now(), who, what))


def _who(u):
    return u["display_name"] or u["username"]


# ------------------------------------------------------------------ webb: egen tvåstegsinloggning
def _other_sessions_out(c, h, uid):
    """Logga ut kontots övriga inloggningar; den här enheten fortsätter (granskningen F7)."""
    c.execute("DELETE FROM sessions WHERE user_id=? AND token<>?", (uid, h.session_hash() or ""))


def enroll_needed(r):
    """I Publikt läge får admin/ledning som saknar tvåsteg bara ställa in det med en inställningskod från en annan
    administratör – annars kan den som kommit över lösenordet koppla sin egen telefon (granskningen F6)."""
    return mfa_required(r) and not mfa_on(r)


def api_status(h, u):
    with srv.db_lock:
        r = srv.db().execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
    h.send_json({"enabled": mfa_on(r), "required": mfa_required(r), "since": r["mfa_since"], "recovery_left": len(json.loads(r["mfa_recovery"] or "[]")),
                 "public_mode": public_mode(), "username": r["username"], "needs_enroll_code": enroll_needed(r)})


def _check_pw(c, r, pw):
    code_gate(r["id"])
    if not srv.check_pw(str(pw or ""), r["pw_hash"]):
        code_failed(r["id"])
        return False
    return True


def api_start(h, u):
    d = h.body() or {}
    if not is_staff(u):
        raise srv.ApiError(403, "Tvåstegsinloggning gäller personalens konton")
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
        if not _check_pw(c, r, d.get("password")):
            raise srv.ApiError(400, "Lösenordet stämmer inte")
        if mfa_on(r) and not check_second_factor(c, r, d.get("code")):   # byta app kräver koden från den gamla (F7)
            code_failed(r["id"]); c.commit()
            raise srv.ApiError(400, "Skriv koden från appen du använder i dag (eller en reservkod) för att byta till en ny")
        if enroll_needed(r):
            ok = r["mfa_enroll"] and r["mfa_enroll_until"] and r["mfa_enroll_until"] > srv.now() and \
                hmac.compare_digest(_rhash(norm_code(d.get("enroll_code"))), r["mfa_enroll"])
            if not ok:
                code_failed(r["id"])
                raise srv.ApiError(400, "Skriv inställningskoden du har fått av en administratör")
        sec = new_secret()
        c.execute("UPDATE users SET mfa_pending=? WHERE id=?", (sec, u["id"]))
        c.commit()
    import qrkod
    uri = otpauth_uri(sec, u["username"])
    h.send_json({"secret": " ".join(sec[i:i + 4] for i in range(0, len(sec), 4)), "uri": uri, "qr": qrkod.svg(uri), "issuer": ISSUER})


def api_confirm(h, u):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        code_gate(u["id"])
        r = c.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
        if not r["mfa_pending"]:
            raise srv.ApiError(400, "Börja om: ingen inställning pågår")
        st = verify(r["mfa_pending"], d.get("code"))
        if st is None:
            code_failed(u["id"])
            raise srv.ApiError(400, "Koden stämmer inte – kontrollera att klockan i telefonen går rätt och prova nästa kod")
        codes, hashes = new_recovery()
        c.execute("UPDATE users SET mfa_secret=mfa_pending, mfa_pending=NULL, mfa_step=?, mfa_recovery=?, mfa_since=?, mfa_enroll=NULL, "
                  "mfa_enroll_until=NULL WHERE id=?", (st, json.dumps(hashes), srv.now(), u["id"]))
        _other_sessions_out(c, h, u["id"])
        _log(c, u["username"], "tvåstegsinloggning påslagen" if not mfa_on(r) else "tvåstegsinloggning flyttad till ny app")
        c.commit()
    h.send_json({"ok": True, "recovery": codes})


def api_off(h, u):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
        if mfa_required(r):
            raise srv.ApiError(400, "Tvåstegsinloggning är obligatorisk för ditt konto och kan inte stängas av")
        if not _check_pw(c, r, d.get("password")) or not check_second_factor(c, r, d.get("code")):
            code_failed(r["id"]); c.commit()
            raise srv.ApiError(400, "Lösenordet eller koden stämmer inte")
        c.execute("UPDATE users SET mfa_secret=NULL, mfa_pending=NULL, mfa_step=NULL, mfa_recovery=NULL, mfa_since=NULL WHERE id=?", (u["id"],))
        _other_sessions_out(c, h, u["id"])
        _log(c, u["username"], "tvåstegsinloggning avstängd av användaren")
        c.commit()
    h.send_json({"ok": True})


def api_new_recovery(h, u):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        code_gate(u["id"])
        r = c.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
        if not mfa_on(r) or not check_second_factor(c, r, d.get("code")):
            code_failed(u["id"]); c.commit()
            raise srv.ApiError(400, "Koden stämmer inte")
        codes, hashes = new_recovery()
        c.execute("UPDATE users SET mfa_recovery=? WHERE id=?", (json.dumps(hashes), u["id"]))
        _log(c, u["username"], "nya reservkoder")
        c.commit()
    h.send_json({"ok": True, "recovery": codes})


# ------------------------------------------------------------------ webb: administration
def reset_mfa(c, uid, who):
    """Nollställ tvåstegsinloggningen och skapa en inställningskod (giltig 7 dagar). Returnerar koden."""
    code = check_code() + "-" + check_code()[:3]
    until = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + 7 * 86400))
    c.execute("UPDATE users SET mfa_secret=NULL, mfa_pending=NULL, mfa_step=NULL, mfa_recovery=NULL, mfa_since=NULL, mfa_enroll=?, "
              "mfa_enroll_until=? WHERE id=?", (_rhash(norm_code(code)), until, uid))
    r = c.execute("SELECT username FROM users WHERE id=?", (uid,)).fetchone()
    _log(c, who, f"ny inställningskod för tvåstegsinloggning till {r['username'] if r else uid}")
    return code


def api_admin(h, u):
    with srv.db_lock:
        c = srv.db()
        users = []
        for r in c.execute("SELECT * FROM users WHERE active=1 AND deleted=0 ORDER BY username COLLATE NOCASE").fetchall():
            if not is_staff(r):
                continue
            ps = srv.perms_of(r)
            users.append({"id": r["id"], "username": r["username"], "name": r["display_name"], "enabled": mfa_on(r), "since": r["mfa_since"],
                          "required": "manage_users" in ps or "mgmt_view" in ps,
                          "enroll_open": bool(r["mfa_enroll"] and (r["mfa_enroll_until"] or "") > srv.now())})
        log = [dict(x) for x in c.execute("SELECT ts, who, what FROM security_log ORDER BY id DESC LIMIT 60")]
        fails = [dict(x) for x in c.execute("SELECT ts, username, ip FROM login_log WHERE ok=0 ORDER BY id DESC LIMIT 40")]
    h.send_json({"public_mode": public_mode(), "https": is_https(h), "trusted_proxy": sorted(TRUSTED), "client_ip": client_ip(h), "users": users,
                 "log": log, "failed_logins": fails, "me_enabled": mfa_on(u)})


def api_set_mode(h, u):
    d = h.body() or {}
    on = bool(d.get("public_mode"))
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
        if on and not mfa_on(r):
            raise srv.ApiError(400, "Slå på tvåstegsinloggning för ditt eget konto först – annars låser du ute dig själv")
        if on and not is_https(h):
            # skyddar mot att servern startats utan LAGER_TRUSTED_PROXY eller nås förbi webbservern (granskningen F5)
            raise srv.ApiError(400, "Publikt läge kan bara slås på när Portalen nås över HTTPS via webbservern (LAGER_TRUSTED_PROXY). "
                               "Kontrollera tjänstens inställningar på servern.")
        if on:
            missing = []
            for x in c.execute("SELECT * FROM users WHERE active=1 AND deleted=0").fetchall():
                if is_staff(x) and not mfa_on(x) and ({"manage_users", "mgmt_view"} & set(srv.perms_of(x))):
                    missing.append(x["username"])
            if missing:
                raise srv.ApiError(400, "Alla administratörer och ledning måste ha tvåstegsinloggning innan Publikt läge slås på. Saknas: "
                                   + ", ".join(sorted(missing)), {"missing": sorted(missing)})
        c.execute("INSERT INTO settings(key,value) VALUES('public_mode',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", ("1" if on else "",))
        _log(c, u["username"], "Publikt läge " + ("PÅ" if on else "av"))
        c.commit()
    h.send_json({"ok": True, "public_mode": on})


def api_reset_user(h, u, uid):
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM users WHERE id=?", (int(uid),)).fetchone()
        if not r:
            raise srv.ApiError(404, "Användaren finns inte")
        code = reset_mfa(c, r["id"], u["username"])
        c.execute("DELETE FROM sessions WHERE user_id=?", (r["id"],))
        c.commit()
    h.send_json({"ok": True, "enroll_code": code})


def api_enroll_code(h, u, uid):
    """Ge en inställningskod till någon som ska ställa in tvåstegsinloggning (ny administratör, eller den som fått nytt lösenord)."""
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM users WHERE id=?", (int(uid),)).fetchone()
        if not r:
            raise srv.ApiError(404, "Användaren finns inte")
        if mfa_on(r):
            raise srv.ApiError(400, "Användaren har redan tvåstegsinloggning – använd Återställ om telefonen är borta")
        code = check_code() + "-" + check_code()[:3]
        until = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + 7 * 86400))
        c.execute("UPDATE users SET mfa_enroll=?, mfa_enroll_until=? WHERE id=?", (_rhash(norm_code(code)), until, r["id"]))
        _log(c, u["username"], f"ny inställningskod för tvåstegsinloggning till {r['username']}")
        c.commit()
    h.send_json({"ok": True, "enroll_code": code})


ROUTES = [("GET", r"/api/me/tvasteg", api_status, "any"),
          ("POST", r"/api/me/tvasteg/start", api_start, "any"),
          ("POST", r"/api/me/tvasteg/bekrafta", api_confirm, "any"),
          ("POST", r"/api/me/tvasteg/av", api_off, "any"),
          ("POST", r"/api/me/tvasteg/reservkoder", api_new_recovery, "any"),
          ("GET", r"/api/sakerhet", api_admin, "manage_users"),
          ("PUT", r"/api/sakerhet/lage", api_set_mode, "manage_users"),
          ("POST", r"/api/sakerhet/anvandare/(\d+)/aterstall", api_reset_user, "manage_users"),
          ("POST", r"/api/sakerhet/anvandare/(\d+)/installningskod", api_enroll_code, "manage_users")]
SETUP_OK = {api_status, api_start, api_confirm}
