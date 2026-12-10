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
STAFF_LIMIT = 10          # fel per personalkonto på 15 minuter
_fail = {}
_lock = threading.Lock()
ISSUER = "Petterssons Portalen"
TRUSTED = {a.strip() for a in os.environ.get("LAGER_TRUSTED_PROXY", "").split(",") if a.strip()}
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self' data:; connect-src 'self'; frame-src 'self' blob:; frame-ancestors 'self'; object-src 'none'; base-uri 'self'; form-action 'self'")


def init(server_module, c):
    global srv
    srv = server_module
    have = {r[1] for r in c.execute("PRAGMA table_info(users)")}
    for col, typ in (("mfa_secret", "TEXT"), ("mfa_pending", "TEXT"), ("mfa_step", "INTEGER"), ("mfa_recovery", "TEXT"), ("mfa_since", "TEXT")):
        if col not in have:
            c.execute(f"ALTER TABLE users ADD COLUMN {col} {typ}")   # additivt
    c.execute("CREATE TABLE IF NOT EXISTS security_log (id INTEGER PRIMARY KEY, ts TEXT, who TEXT, what TEXT)")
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


# ------------------------------------------------------------------ spärr per personalkonto
def staff_locked(uid):
    with _lock:
        n, first = _fail.get(uid, (0, 0))
    return n >= STAFF_LIMIT and time.time() - first < 900


def staff_failed(uid):
    with _lock:
        n, first = _fail.get(uid, (0, time.time()))
        if time.time() - first >= 900:
            n, first = 0, time.time()
        _fail[uid] = (n + 1, first)


def staff_cleared(uid):
    with _lock:
        _fail.pop(uid, None)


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
    """Kod från appen eller en oanvänd reservkod. Sant om godkänd (och den förbrukas)."""
    st = verify(u["mfa_secret"], code, u["mfa_step"])
    if st is not None:
        c.execute("UPDATE users SET mfa_step=? WHERE id=?", (st, u["id"]))
        return True
    rec = json.loads(u["mfa_recovery"] or "[]")
    hsh = _rhash(str(code or ""))
    if hsh in rec:
        rec.remove(hsh)
        c.execute("UPDATE users SET mfa_recovery=? WHERE id=?", (json.dumps(rec), u["id"]))
        _log(c, u["username"], f"reservkod använd ({len(rec)} kvar)")
        return True
    return False


def _log(c, who, what):
    c.execute("INSERT INTO security_log(ts, who, what) VALUES(?,?,?)", (srv.now(), who, what))


def _who(u):
    return u["display_name"] or u["username"]


# ------------------------------------------------------------------ webb: egen tvåstegsinloggning
def api_status(h, u):
    with srv.db_lock:
        r = srv.db().execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
    h.send_json({"enabled": mfa_on(r), "required": mfa_required(r), "since": r["mfa_since"], "recovery_left": len(json.loads(r["mfa_recovery"] or "[]")),
                 "public_mode": public_mode(), "username": r["username"]})


def api_start(h, u):
    d = h.body() or {}
    if not is_staff(u):
        raise srv.ApiError(403, "Tvåstegsinloggning gäller personalens konton")
    if not srv.check_pw(str(d.get("password") or ""), u["pw_hash"]):
        raise srv.ApiError(400, "Lösenordet stämmer inte")
    sec = new_secret()
    with srv.db_lock:
        c = srv.db()
        c.execute("UPDATE users SET mfa_pending=? WHERE id=?", (sec, u["id"]))
        c.commit()
    import qrkod
    uri = otpauth_uri(sec, u["username"])
    h.send_json({"secret": " ".join(sec[i:i + 4] for i in range(0, len(sec), 4)), "uri": uri, "qr": qrkod.svg(uri), "issuer": ISSUER})


def api_confirm(h, u):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
        if not r["mfa_pending"]:
            raise srv.ApiError(400, "Börja om: ingen inställning pågår")
        st = verify(r["mfa_pending"], d.get("code"))
        if st is None:
            raise srv.ApiError(400, "Koden stämmer inte – kontrollera att klockan i telefonen går rätt och prova nästa kod")
        codes, hashes = new_recovery()
        c.execute("UPDATE users SET mfa_secret=mfa_pending, mfa_pending=NULL, mfa_step=?, mfa_recovery=?, mfa_since=? WHERE id=?",
                  (st, json.dumps(hashes), srv.now(), u["id"]))
        _log(c, u["username"], "tvåstegsinloggning påslagen")
        c.commit()
    h.send_json({"ok": True, "recovery": codes})


def api_off(h, u):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
        if mfa_required(r):
            raise srv.ApiError(400, "Tvåstegsinloggning är obligatorisk för ditt konto och kan inte stängas av")
        if not srv.check_pw(str(d.get("password") or ""), r["pw_hash"]) or not check_second_factor(c, r, d.get("code")):
            raise srv.ApiError(400, "Lösenordet eller koden stämmer inte")
        c.execute("UPDATE users SET mfa_secret=NULL, mfa_pending=NULL, mfa_step=NULL, mfa_recovery=NULL, mfa_since=NULL WHERE id=?", (u["id"],))
        _log(c, u["username"], "tvåstegsinloggning avstängd av användaren")
        c.commit()
    h.send_json({"ok": True})


def api_new_recovery(h, u):
    d = h.body() or {}
    with srv.db_lock:
        c = srv.db()
        r = c.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
        if not mfa_on(r) or not check_second_factor(c, r, d.get("code")):
            raise srv.ApiError(400, "Koden stämmer inte")
        codes, hashes = new_recovery()
        c.execute("UPDATE users SET mfa_recovery=? WHERE id=?", (json.dumps(hashes), u["id"]))
        _log(c, u["username"], "nya reservkoder")
        c.commit()
    h.send_json({"ok": True, "recovery": codes})


# ------------------------------------------------------------------ webb: administration
def api_admin(h, u):
    with srv.db_lock:
        c = srv.db()
        users = []
        for r in c.execute("SELECT * FROM users WHERE active=1 AND deleted=0 ORDER BY username COLLATE NOCASE").fetchall():
            if not is_staff(r):
                continue
            users.append({"id": r["id"], "username": r["username"], "name": r["display_name"], "enabled": mfa_on(r), "since": r["mfa_since"],
                          "required": "manage_users" in srv.perms_of(r) or "mgmt_view" in srv.perms_of(r)})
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
        c.execute("UPDATE users SET mfa_secret=NULL, mfa_pending=NULL, mfa_step=NULL, mfa_recovery=NULL, mfa_since=NULL WHERE id=?", (r["id"],))
        c.execute("DELETE FROM sessions WHERE user_id=?", (r["id"],))
        _log(c, u["username"], f"återställde tvåstegsinloggningen för {r['username']}")
        c.commit()
    h.send_json({"ok": True})


ROUTES = [("GET", r"/api/me/tvasteg", api_status, "any"),
          ("POST", r"/api/me/tvasteg/start", api_start, "any"),
          ("POST", r"/api/me/tvasteg/bekrafta", api_confirm, "any"),
          ("POST", r"/api/me/tvasteg/av", api_off, "any"),
          ("POST", r"/api/me/tvasteg/reservkoder", api_new_recovery, "any"),
          ("GET", r"/api/sakerhet", api_admin, "manage_users"),
          ("PUT", r"/api/sakerhet/lage", api_set_mode, "manage_users"),
          ("POST", r"/api/sakerhet/anvandare/(\d+)/aterstall", api_reset_user, "manage_users")]
SETUP_OK = {api_status, api_start, api_confirm}
