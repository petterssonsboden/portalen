"""Statusrad 1–5 som syns på alla sidor (grön/gul/röd), som i B2B.
1 Fortnox-anslutning · 2 Senaste hämtning · 3 Fakturor (fakturerad försäljning) · 4 Säkerhetskopia · 5 Larm.
Visar inga hemligheter eller affärsdata – bara status. Kräver inloggning."""
from datetime import datetime

srv = None


def init(server_module, c):
    global srv
    srv = server_module


def _age_h(ts):
    try:
        return (datetime.now() - datetime.fromisoformat((ts or "").replace("T", " ")[:16])).total_seconds() / 3600
    except Exception:
        return None


def lights(c, u):
    gs = srv.get_setting
    admin = srv.can(u, "manage_users")
    out = []
    # 1 Fortnox-anslutning
    try:
        import fortnox
        conn = fortnox.connected()
    except Exception:
        conn = False
    err = gs("fx_last_error", "")
    try:  # Fortnox nås inte (nätverk, certifikat, driftstörning) – sedan när och hur gamla siffrorna är
        hl = fortnox.health() if conn else None
        down = fortnox.down_text(hl)
    except Exception:
        hl, down = None, ""
    if not gs("fx_client_id", ""):
        out.append(("red", "Fortnox", "Inte uppsatt – klient-id saknas"))
    elif not conn:
        out.append(("red", "Fortnox", "Inte kopplad – gå till Fortnox → Anslutning och koppla"))
    elif down:
        out.append(("red", "Fortnox", down + (" – " + hl["kind"] if hl.get("kind") else "")))
    elif err:
        out.append(("yellow", "Fortnox", "Kopplad, men senaste anropet gav fel: " + err[:160]))
    else:
        out.append(("green", "Fortnox", "Kopplad" + (f" till {gs('fx_company', '')}" if gs("fx_company", "") else "")))
    # 2 Senaste hämtning
    a = _age_h(gs("fx_last_sync", ""))
    if not conn:
        out.append(("grey", "Hämtning", "Ingen hämtning – Fortnox är inte kopplat"))
    elif down:
        d_at = str(hl.get("data_at") or "").replace("T", " ")[:16]
        out.append(("red", "Hämtning", (f"Senast hämtat {d_at} ({fortnox.age_text(hl.get('data_age_min'))} sedan)" if d_at else "Inget hämtat än")
                    + " – Fortnox nås inte, siffrorna uppdateras inte"))
    elif a is None:
        out.append(("yellow", "Hämtning", "Har inte hämtat än"))
    else:
        out.append(("green" if a <= 26 else "yellow" if a <= 72 else "red", "Hämtning", f"Senast {gs('fx_last_sync', '')[:16].replace('T', ' ')}"))
    # 3 Fakturor
    sc = (gs("fx_scopes", "") or "").split()
    try:
        n = c.execute("SELECT COUNT(*) FROM fx_cinvoices WHERE cancelled=0").fetchone()[0]
    except Exception:
        n = 0
    if "invoice" not in sc:
        out.append(("grey", "Fakturor", "Behörigheten Faktura är inte vald – fakturerad försäljning och lönsamhet saknas"))
    elif n == 0:
        out.append(("yellow", "Fakturor", "Faktura är vald men inga fakturor är hämtade än"))
    else:
        out.append(("green", "Fakturor", f"{n} kundfakturor hämtade"))
    # 4 Säkerhetskopia
    b = _age_h(gs("bk_last_ok", ""))
    if b is None:
        out.append(("red", "Säkerhetskopia", "Ingen lyckad säkerhetskopia registrerad"))
    else:
        out.append(("green" if b <= 26 else "yellow" if b <= 50 else "red", "Säkerhetskopia", f"Senast {gs('bk_last_ok', '')}"))
    # 5 Larm (notiser med hög prioritet som användaren får se)
    ps = srv.perms_of(u)
    try:
        rows = c.execute("SELECT priority, perm, title, link FROM notifications WHERE status!='done' AND priority IN ('high','critical') ORDER BY id DESC").fetchall()
        hi = [r for r in rows if not r["perm"] or r["perm"] in ps]
    except Exception:
        hi = []
    crit = sum(1 for r in hi if r["priority"] == "critical")
    out.append(("red" if crit else "yellow" if hi else "green", "Larm", (f"{len(hi)} viktig notis öppen" if len(hi) == 1 else f"{len(hi)} viktiga notiser öppna") if hi else "Inga viktiga notiser"))
    alarms = [{"title": r["title"], "link": r["link"] or "", "critical": r["priority"] == "critical"} for r in hi[:6]]
    return alarms, [{"n": i + 1, "color": col, "name": name, "text": txt if admin or i in (0, 1, 2) else txt.split(" – ")[0]}
            for i, (col, name, txt) in enumerate(out)], admin


def fortnox_down():
    """Varningsremsan överst på alla sidor när Fortnox inte nås (None när allt är som vanligt). Bara läsning."""
    try:
        import fortnox
        if not fortnox.connected():
            return None
        hl = fortnox.health()
        txt = fortnox.down_text(hl)
    except Exception:
        return None
    return {"text": txt, "kind": hl["kind"], "since": hl["since"], "data_at": hl.get("data_at") or ""} if txt else None


def api(h, u):
    with srv.db_lock:
        alarms, L, admin = lights(srv.db(), u)
    fx_down = fortnox_down()
    h.send_json({"lights": L, "alarms": alarms, "admin": admin, "link": "/?app=1#fortnox" if admin else "", "fortnox_down": fx_down})


ROUTES = [("GET", r"/api/systemstatus", api, "any")]
