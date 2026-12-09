"""Portalens MCP-tjänst – leverantörsoberoende, bara läsning (Mattias 2026-12-08, AI-planens etapp 3, steg 1).

Körs som en EGEN process bredvid Portalen:   python mcpserver.py [--port 8765]
- Lyssnar bara på 127.0.0.1. Ingen publik adress, ingen öppen port, ingen DNS. Externa AI-tjänster når den först när
  Mattias uttryckligen godkänt en väg dit (för ChatGPT: OpenAI:s Secure MCP Tunnel, som kopplar upp sig utåt).
- MCP över HTTP (Streamable HTTP, JSON-svar): POST /mcp med JSON-RPC 2.0 – initialize, ping, tools/list, tools/call.
- Varje anrop kräver antingen en anslutningsnyckel (Authorization: Bearer psmcp_…) som skapats under Systemadministration →
  MCP-anslutningar, eller en åtkomsttoken från Microsoft Entra ID (OAuth) för en anslutning med inloggningssättet Entra.
  Entra-tokens kontrolleras i entra.py (signatur, katalog, mottagare, giltighetstid), användaren måste finnas bland de tillåtna
  kontona och klient-id:t avgör vilken anslutning (och därmed vilka verktyg) anropet får. Metadatan för OAuth-upptäckt
  (/.well-known/oauth-protected-resource och /.well-known/oauth-authorization-server) pekar mot Entra.
  Varje anslutning har egna tillåtna verktyg och kunskapsområden, egen logg och kan stängas av eller återkallas direkt.
- Affärsdata läses med en SKRIVSKYDDAD databasanslutning (SQLite mode=ro). Den enda skrivning tjänsten gör är loggen
  (mcp_log), anslutningens statistik (mcp_connections) och Entra-kontots låsta id (mcp_entra_subjects) – via en separat anslutning som bara används till det.
- Inga verktyg skriver, inga verktyg anropar Fortnox, inga svar innehåller inställningar, nycklar eller kontaktuppgifter.
  Siffror räknas i Python/SQL med Portalens egna funktioner (utan moms och emballage, kpi.lines).
- Stoppas tjänsten påverkas inte Portalen.
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
DB_PATH = os.environ.get("LAGER_DB", os.path.join(BASE, "lager.db"))
VERSION = "1.0 (2026-12-08)"


def code_hash():
    """Kontrollsumma över tjänstens programfiler – Portalen jämför den med de installerade filerna och varnar om tjänsten kör en äldre version."""
    h = hashlib.sha256()
    for f in ("mcpserver.py", "entra.py", "mcp.py"):
        try:
            h.update(open(os.path.join(BASE, f), "rb").read())
        except OSError:
            pass
    return h.hexdigest()[:16]


CODE = code_hash()
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_BODY = 256 * 1024
RATE_PER_MIN = 60
DOCS = {"README.md": "Systemdokumentation", "ARCHITECTURE.md": "Arkitektur och tekniska beslut", "PROJECT_PLAN.md": "Projektplan, mål, affärsregler och ägardirektiv",
        "VISION.md": "Långsiktig vision och moduler", "PROGRESS.md": "Status per modul och uppgift (genereras)", "PENDING_DEPLOY.md": "Driftsättningskön: väntande och genomförda installationer", "CHANGELOG.md": "Genomförda ändringar (senaste först)", "CLAUDE.md": "Permanenta utvecklingsinstruktioner och fasta affärsregler"}
INSTRUCTIONS = ("Portalen är Petterssons Charkuteris interna verksamhetssystem. Verktygen läser sammanställd information; inga verktyg kan ändra något. "
                "Belopp är exkl. moms och utan emballage och frakt. Ange alltid källa och datum när du återger siffror. Hitta inte på siffror som inte finns i svaren.")


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------- databas
_lock = threading.Lock()
_ro = None
_rw = None


def ro():
    """Skrivskyddad anslutning för affärsdata."""
    global _ro
    if _ro is None:
        _ro = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, check_same_thread=False, timeout=20)
        _ro.row_factory = sqlite3.Row
    return _ro


def rw():
    """Används BARA för mcp_log och mcp_connections (statistik)."""
    global _rw
    if _rw is None:
        _rw = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=20)
        _rw.row_factory = sqlite3.Row
    return _rw


class _Srv:
    """Det lilla av Portalens servermodul som räknefunktionerna behöver – läser inställningar ur den skrivskyddade kopian."""
    class ApiError(Exception):
        def __init__(self, status, msg):
            super().__init__(msg)
            self.status = status
    db_lock = threading.RLock()

    @staticmethod
    def db():
        return ro()

    @staticmethod
    def now():
        return now()

    @staticmethod
    def txt(d, key, maxlen=300):
        return str(d.get(key) or "").strip()[:maxlen]

    @staticmethod
    def get_setting(key, default=""):
        with _Srv.db_lock:   # en anslutning delas av alla trådar – samtidiga anrop (tunneln) får inte krocka
            r = ro().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r[0] if r else default


def _modules():
    import insikter, kpi, kampanj, crm, signage
    for m in (insikter, kpi, kampanj, crm, signage):
        m.srv = _Srv
    return insikter, kpi, kampanj


def _sales_modules():
    """Modulerna som säljplanen läser med – alla får den skrivskyddade servern."""
    import saljplan, ringlista, delivery, worklist, profit, kampanjorder, direktorder
    _modules()
    for m in (saljplan, ringlista, delivery, worklist, profit, kampanjorder, direktorder):
        m.srv = _Srv
    return saljplan


# ---------------------------------------------------------------------------- hemligheter tvättas bort ur dokument
_SCRUB = [(re.compile(r"[A-Za-z]:\\Users\\[^`\s|)]*(?:\s[^`\s|)\\]*)*[^`\s|)]*"), "(sökväg på servern)"),
          (re.compile(r"[A-Za-z]:\\Petterssons-dev[^`\s|)]*"), "(utvecklingsmappen)"),
          (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b"), "(nätverksadress)"),
          (re.compile(r"Admin12345"), "(testlösenord)"),
          (re.compile(r"\b(?:sk-[A-Za-z0-9_\-]{16,}|xai-[A-Za-z0-9]{16,}|psmcp_[A-Za-z0-9_\-]{16,})"), "(nyckel)")]


def scrub(s):
    for rx, rep in _SCRUB:
        s = rx.sub(rep, s)
    return s


# ---------------------------------------------------------------------------- verktyg (bara läsning)
def _d(s, default):
    try:
        return date.fromisoformat(str(s)[:10]) if s else default
    except ValueError:
        raise ValueError(f"Ogiltigt datum: {s} (skriv ÅÅÅÅ-MM-DD)")


def _period(a):
    today = date.today()
    t = _d(a.get("till"), today)
    f = _d(a.get("fran"), t - timedelta(days=90))
    if f > t:
        f, t = t, f
    if (t - f).days > 3 * 366:
        raise ValueError("Perioden får vara högst tre år")
    return f, t


_cache = {"t": 0, "lines": None}


def _lines():
    if _cache["lines"] is None or time.time() - _cache["t"] > 60:
        _, kpi, _ = _modules()
        with _Srv.db_lock:
            _cache["lines"], _cache["t"] = kpi.lines(ro()), time.time()
    return _cache["lines"]


def t_status(a):
    import sysmap
    mods = [{"modul": k, "omrade": v[0], "beskrivning": v[1], "status": v[2] if len(v) > 2 else ""} for k, v in sysmap.MODULES.items()]
    tests = None
    try:
        tr = json.load(open(os.path.join(BASE, "devtools", "last_test_run.json"), encoding="utf-8"))
        tests = {k: tr.get(k) for k in ("finished", "started", "passed", "total", "ok") if k in tr}
    except Exception:
        pass
    with _Srv.db_lock:
        sync = _Srv.get_setting("fx_ord_last_sync", "") or _Srv.get_setting("fx_last_sync", "")
    return {"system": "Portalen (Petterssons 4.0)", "kalla": "Portalens modulregister (sysmap.py) och senaste testkörning", "hamtad": now(),
            "senaste_fortnox_hamtning": sync, "moduler": mods, "senaste_testkorning": tests}


def t_doc_list(a):
    out = []
    for n, desc in DOCS.items():
        p = os.path.join(BASE, n)
        if os.path.isfile(p):
            out.append({"namn": n, "beskrivning": desc, "andrad": datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M"), "tecken": os.path.getsize(p)})
    return {"dokument": out, "kalla": "Filer i Portalens programmapp", "hamtad": now()}


def t_doc_read(a):
    n = str(a.get("namn") or "")
    if n not in DOCS:
        raise ValueError("Okänt dokument – välj ett namn från dokument_lista")
    p = os.path.join(BASE, n)
    s = scrub(open(p, encoding="utf-8").read())
    off = max(0, int(a.get("fran_tecken") or 0))
    part = s[off:off + 20000]
    return {"namn": n, "andrad": datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M"), "fran_tecken": off,
            "nasta_fran_tecken": off + len(part) if off + len(part) < len(s) else None, "totalt_tecken": len(s), "text": part,
            "kalla": n + " i Portalens programmapp (sökvägar, adresser och nycklar bortplockade)"}


def _chains():
    with _Srv.db_lock:
        return {r[0]: (r[1] or "").strip() or "(utan prislista)" for r in ro().execute("SELECT customer_number, price_list FROM fx_customers")}


def t_sales_period(a):
    f, t = _period(a)
    per = a.get("per") or "vecka"
    if per not in ("vecka", "manad", "dag"):
        raise ValueError("per ska vara vecka, manad eller dag")
    kedja = str(a.get("kedja") or "").strip()
    ch = _chains() if kedja else {}
    agg = defaultdict(lambda: {"belopp": 0.0, "kg": 0.0, "ordrar": set()})
    for od, dd, doc, cn, art, q, v, kg in _lines():
        d = _d(dd, None) if dd else None
        if not d or not (f <= d <= t) or (kedja and ch.get(str(cn), "") != kedja):
            continue
        k = d.isoformat() if per == "dag" else (f"{d.isocalendar()[0]}-V{d.isocalendar()[1]:02d}" if per == "vecka" else d.strftime("%Y-%m"))
        agg[k]["belopp"] += v
        agg[k]["kg"] += kg or 0
        agg[k]["ordrar"].add(doc)
    rows = [{"period": k, "belopp_kr": round(x["belopp"]), "kg": round(x["kg"]), "ordrar": len(x["ordrar"])} for k, x in sorted(agg.items())]
    return {"fran": f.isoformat(), "till": t.isoformat(), "per": per, "kedja": kedja or "alla", "rader": rows,
            "summa_kr": sum(r["belopp_kr"] for r in rows), "definition": "Orderrader per leveransdag, exkl. moms, utan emballage, frakt, kundersättningar och korder-raden. Makulerade ordrar räknas inte. Orderbaserat – inte fakturerat.",
            "kalla": "Portalens kopia av Fortnox-ordrarna (kpi.lines)", "hamtad": now()}


def t_sales_chain(a):
    f, t = _period(a)
    ch = _chains()
    agg = defaultdict(lambda: {"belopp": 0.0, "kg": 0.0, "kunder": set(), "ordrar": set()})
    for od, dd, doc, cn, art, q, v, kg in _lines():
        d = _d(dd, None) if dd else None
        if not d or not (f <= d <= t):
            continue
        k = ch.get(str(cn), "(okänd kund)")
        agg[k]["belopp"] += v
        agg[k]["kg"] += kg or 0
        agg[k]["kunder"].add(cn)
        agg[k]["ordrar"].add(doc)
    rows = sorted(({"kedja": k, "belopp_kr": round(x["belopp"]), "kg": round(x["kg"]), "kunder": len(x["kunder"]), "ordrar": len(x["ordrar"])} for k, x in agg.items()), key=lambda r: -r["belopp_kr"])
    return {"fran": f.isoformat(), "till": t.isoformat(), "rader": rows, "definition": "Kedja = kundens prislista i Fortnox. Exkl. moms, utan emballage.",
            "kalla": "Portalens kopia av Fortnox-ordrarna (kpi.lines)", "hamtad": now()}


def t_top_articles(a):
    f, t = _period(a)
    n = max(1, min(100, int(a.get("antal") or 20)))
    with _Srv.db_lock:
        names = {r[0]: r[1] for r in ro().execute("SELECT article_number, description FROM fx_articles")}
    agg = defaultdict(lambda: {"belopp": 0.0, "antal": 0.0, "kg": 0.0})
    for od, dd, doc, cn, art, q, v, kg in _lines():
        d = _d(dd, None) if dd else None
        if d and f <= d <= t:
            agg[art]["belopp"] += v
            agg[art]["antal"] += q
            agg[art]["kg"] += kg or 0
    rows = sorted(({"artikel": k, "benamning": names.get(k, ""), "belopp_kr": round(x["belopp"]), "antal": round(x["antal"], 1), "kg": round(x["kg"])} for k, x in agg.items()), key=lambda r: -r["belopp_kr"])[:n]
    return {"fran": f.isoformat(), "till": t.isoformat(), "rader": rows, "kalla": "Portalens kopia av Fortnox-ordrarna (kpi.lines)", "hamtad": now()}


def t_campaign_week(a):
    _, _, kampanj = _modules()
    v = a.get("vecka")
    with _Srv.db_lock:
        d = kampanj.build(ro(), date.today(), week=_d(v, None).isoformat() if v else None)
    w = d.get("week") or {}
    return {"vecka": w.get("nr"), "mandag": d.get("selected"), "har_korder_artikel": d.get("has_mark"),
            "ordrar": w.get("orders"), "kunder": w.get("customers"), "belopp_kr": w.get("value"), "kg": w.get("kg"),
            "per_kedja": w.get("by_list"), "artiklar": (w.get("articles") or [])[:25], "forklaring": d.get("notes"),
            "kalla": "Kampanjuppföljningen i Portalen (ordrar med raden KORDER)", "hamtad": now()}


def _json(name):
    try:
        return json.load(open(os.path.join(BASE, name), encoding="utf-8"))
    except Exception:
        return None


def _probe(url):
    """Lokal statuskontroll (bara 127.0.0.1). Returnerar True/False/None."""
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def t_ops(a):
    """Driftstatus: säkerhetskopior, Fortnox-hämtning, omstart, bakgrundsjobb, notiser, MCP och tunnel. Inga nycklar eller personuppgifter."""
    import sysmap
    g = _Srv.get_setting
    jobs = [{"jobb": k, "namn": v[0], "nar": v[2], "senast": g(v[7], "") if len(v) > 7 and v[7] else ""} for k, v in sysmap.JOBS.items()]
    with _Srv.db_lock:
        c = ro()
        try:
            notes = [dict(r) for r in c.execute("SELECT module modul, priority prioritet, COUNT(*) antal FROM notifications WHERE status!='done' GROUP BY module, priority ORDER BY module, priority")]
        except sqlite3.Error:
            notes = []
        try:
            keyexp = [{"nyckel": r[0].replace("_expires", ""), "gar_ut": r[1]} for r in c.execute("SELECT key, value FROM settings WHERE key LIKE '%\\_expires' ESCAPE '\\' AND value<>''")]
        except sqlite3.Error:
            keyexp = []
    fx_err = (g("fx_last_error", "") or "").strip()
    return {"hamtad": now(), "kalla": "Portalens inställningar, notiscentret och tjänsternas egna statusadresser",
            "sakerhetskopia": {"automatisk": g("bk_auto", "") != "0", "senast_lyckad": g("bk_last_ok", ""), "tid": g("bk_time", "")},
            "fortnox": {"senaste_hamtning": g("fx_last_sync", ""), "senaste_orderhamtning": g("fx_ord_last_sync", ""), "fel": scrub(fx_err)[:300] if fx_err else ""},
            "omstart": {"lage": g("rs_mode", ""), "senast": g("rs_last", "")},
            "bakgrundsjobb": jobs, "oppna_notiser": notes, "nycklars_utgangsdatum": keyexp,
            "mcp_tjanst": {"kor": True, "version": VERSION},
            "openai_tunnel": {"kor": _probe("http://127.0.0.1:8769/healthz"), "redo": _probe("http://127.0.0.1:8769/readyz"), "automatisk_start": g("mcp_tunnel_autostart", "0") == "1"}}


def t_dev(a):
    """Utvecklingsuppgifter: projektstatus per modul och uppgift, pågående, nästa, hinder, väntande installationer och beslut."""
    ps = _json("project-status.json") or {}
    status = a.get("status")
    mods = []
    for m in ps.get("modules", []):
        tasks = [{"id": t.get("id"), "uppgift": t.get("title"), "status": t.get("status"), "version": t.get("version")} for t in m.get("tasks", [])
                 if not status or t.get("status") == status]
        if tasks or not status:
            mods.append({"modul": m.get("name"), "genomfort_pct": m.get("implemented_pct"), "testat_pct": m.get("tested_pct"), "uppgifter": tasks})
    pend = []
    try:
        txt = open(os.path.join(BASE, "PENDING_DEPLOY.md"), encoding="utf-8").read()
        sec = txt.split("## Väntar på installation", 1)[1].split("\n## ", 1)[0] if "## Väntar på installation" in txt else ""
        pend = [scrub(x.strip()[4:]) for x in sec.splitlines() if x.startswith("### ")]
    except OSError:
        pass
    dec = (_json("devtools/decisions.json") or {}).get("decisions", [])
    with _Srv.db_lock:
        try:
            ans = {r[0]: r[1] for r in ro().execute("SELECT decision_id, status FROM dev_decision_answers")}
        except sqlite3.Error:
            ans = {}
    waiting = [{"id": d.get("id"), "fraga": scrub(str(d.get("question") or "")), "prioritet": d.get("priority"), "modul": d.get("module"), "rekommendation": scrub(str(d.get("recommended") or ""))}
               for d in dec if d.get("id") not in ans]
    return {"hamtad": now(), "kalla": "project-status.json, PENDING_DEPLOY.md och beslutskön i Min arbetsyta", "uppdaterad": ps.get("updated"),
            "genomfort_pct": ps.get("implemented_pct"), "testat_pct": ps.get("tested_pct"), "antal_per_status": ps.get("counts"), "statusnamn": ps.get("status_names"),
            "pagaende": scrub(str(ps.get("current") or "")), "nasta": [scrub(str(x)) for x in ps.get("next") or []], "hinder": [scrub(str(x)) for x in ps.get("issues") or []],
            "kraver_godkannande": [scrub(str(x)) for x in ps.get("approvals") or []], "vantar_pa_installation": pend, "beslut_som_vantar": waiting, "moduler": mods}


_PERIOD = {"fran": {"type": "string", "description": "Från och med datum ÅÅÅÅ-MM-DD (standard: 90 dagar före till)"},
           "till": {"type": "string", "description": "Till och med datum ÅÅÅÅ-MM-DD (standard: idag)"}}
_who = threading.local()   # vem som anropar (Entra-konto) – sätts per anrop i handle_rpc
_sp_cache = {}
SP_CACHE_S = 300
FULL_PERMS = {"calls_admin", "manage_users"}


def _portal_user(email):
    """Portal-användaren för ett Microsoft-konto: kopplingen på sidan MCP-anslutningar, annars användarens e-post i Portalen."""
    email = (email or "").strip().lower()
    if not email:
        return None
    try:
        m = json.loads(_Srv.get_setting("mcp_entra_user_map", "") or "{}")
    except ValueError:
        m = {}
    with _Srv.db_lock:
        c = ro()
        uid = m.get(email)
        r = c.execute("SELECT * FROM users WHERE id=? AND active=1 AND COALESCE(deleted,0)=0", (int(uid),)).fetchone() if str(uid or "").isdigit() else None
        if not r:
            r = c.execute("SELECT * FROM users WHERE lower(email)=? AND active=1 AND COALESCE(deleted,0)=0 AND COALESCE(customer_number,'')=''", (email,)).fetchone()
        return dict(r) if r else None


def _perms_of(u):
    """Samma regel som Portalen: grupperna användaren tillhör; Admin-gruppen eller admin utan grupp får allt."""
    with _Srv.db_lock:
        c = ro()
        gids = list(dict.fromkeys(([u["group_id"]] if u.get("group_id") else []) + [r[0] for r in c.execute("SELECT group_id FROM user_groups WHERE user_id=?", (u["id"],))]))
        if 1 in gids or (not gids and u.get("role") == "admin"):
            return {"*"}
        out = set()
        for g in gids:
            r = c.execute("SELECT perms FROM perm_groups WHERE id=?", (g,)).fetchone()
            try:
                out |= set(json.loads(r[0] or "[]")) if r else set()
            except ValueError:
                pass
    return out


def _sp_day(v):
    v = str(v or "").strip().lower()
    today = date.today()
    if v in ("", "imorgon", "i morgon", "morgon", "tomorrow"):
        return today + timedelta(days=1)
    if v in ("idag", "i dag", "today"):
        return today
    try:
        return date.fromisoformat(v[:10])
    except ValueError:
        raise ValueError("Ange datum som ÅÅÅÅ-MM-DD, idag eller i morgon")


def _person(what):
    """(Portal-användare, full behörighet, egen säljare) för den inloggade personen. Verktyg med kunder per säljare kräver en person."""
    email = getattr(_who, "user", "") or ""
    if not email:
        raise ValueError(f"{what} visar kunder per säljare och kräver inloggning med Microsoft-konto (anslutning med Entra ID).")
    u = _portal_user(email)
    if not u:
        raise ValueError(f"Kontot {email} är inte kopplat till en användare i Portalen. En administratör kopplar det på sidan "
                         "MCP-anslutningar under Inloggning via Microsoft.")
    perms = _perms_of(u)
    full = "*" in perms or bool(FULL_PERMS & perms)
    with _Srv.db_lock:
        r = ro().execute("SELECT id, name FROM crm_sellers WHERE user_id=? AND active=1", (u["id"],)).fetchone()
    me = {"id": r[0], "name": r[1]} if r else None
    if not full and "sale" not in perms and "calls_view" not in perms and not me:
        raise ValueError("Användaren saknar behörighet till sälj i Portalen.")
    return u, full, me


_CONTACT_RE = re.compile(r"(?:\+?\d[\d\s-]{6,}\d)|(?:[\w.+-]+@[\w-]+\.[\w.]+)")


def t_followups(a):
    """Säljuppföljning: kontakter där kunden tackade nej eller sköt upp, orsak, vad som erbjöds, nästa steg, nästa kontakt och ansvarig,
    och om kunden beställde efteråt. Säljaren ser sina kunder; med ringlisteadministration hela teamet. Bara läsning."""
    u, full, me = _person("Säljuppföljningen")
    try:
        days = max(1, min(365, int(a.get("dagar") or 90)))
    except (TypeError, ValueError):
        days = 90
    seller = str(a.get("saljare") or "").strip().lower()
    if seller and not full and not (me and seller in me["name"].lower()):
        raise ValueError("Du kan bara se dina egna kunder. Hela säljteamets lista kräver behörigheten Ringlista: administratör.")
    only_no = a.get("bara_nej", True) is not False
    reason_f = str(a.get("orsak") or "").strip().lower()
    import worklist, insikter, crm
    _modules()
    worklist.srv = _Srv
    today = date.today()
    with _Srv.db_lock:
        c = ro()
        sysr = crm.system_refs()
        own = {cn: s for cn, s in insikter._owners(c, today).items() if not crm.is_system_ref(s, sysr)}
        cols = {r[1] for r in c.execute("PRAGMA table_info(crm_activity)")}
        rows = [worklist._act_row(r, worklist._followup_days(), today) for r in c.execute(
            "SELECT * FROM crm_activity WHERE at>=? ORDER BY at DESC, id DESC", ((today - timedelta(days=days - 1)).isoformat(),))]
        rows = worklist._results(c, rows, worklist._followup_days(), today)
    out, by_reason, by_outcome = [], defaultdict(int), defaultdict(int)
    for x in rows:
        cn = x["customer_number"]
        resp = own.get(cn) or ""
        if not full and not (me and (resp == me["name"] or x.get("owner") == me["name"])):
            continue
        if seller and seller not in resp.lower() and seller not in (x.get("owner") or "").lower():
            continue
        if only_no and x["outcome"] not in worklist.NEGATIVE:
            continue
        if reason_f and reason_f not in (x.get("reason") or "") and reason_f not in (x.get("reason_sv") or "").lower():
            continue
        by_reason[x.get("reason_sv") or "(ingen orsak angiven)"] += 1
        by_outcome[x["outcome_sv"]] += 1
        fu = x.get("follow_up")
        out.append({"butik": x["customer"], "kundnummer": cn, "datum": x["at"][:16], "typ": x["kind_sv"], "utfall": x["outcome_sv"],
                    "orsak": x.get("reason_sv") or None, "erbjudet": x.get("offered") or None,
                    "anteckning": _CONTACT_RE.sub("(kontaktuppgift borttagen)", x.get("note") or "") or None,
                    "nasta_steg": x.get("next_step") or None, "nasta_kontakt": fu, "nasta_kontakt_passerad": bool(fu and fu < today.isoformat()),
                    "ansvarig": x.get("owner") or resp or None, "ansvarig_saljare": resp or None, "registrerad_av": x["user_name"] or None,
                    "efterat": x["result"]["text"], "bestallde_efterat": x["result"]["state"] == "order"})
    try:
        limit = max(1, min(200, int(a.get("max_rader") or 50)))
    except (TypeError, ValueError):
        limit = 50
    return {"period": {"fran": (today - timedelta(days=days - 1)).isoformat(), "till": today.isoformat()},
            "omfattning": "hela säljteamet" if full else f"kunder för {me['name'] if me else u.get('display_name') or u.get('username')}",
            "bara_nej_eller_uppskjutet": only_no, "antal": len(out), "per_orsak": dict(by_reason), "per_utfall": dict(by_outcome),
            "kontakter": out[:limit], "fler": max(0, len(out) - limit),
            "definition": "Säljkontakter registrerade i Portalen (Registrera säljkontakt). 'Efteråt' räknas ur ordrarna: första order inom uppföljningstiden. "
                          "Orsak, erbjudet, nästa steg och ansvarig finns bara på kontakter registrerade efter 2026-12-08.",
            "kalla": "Portalens säljkontakter (crm_activity) och kopian av Fortnox-ordrarna", "berakning_gjord": now(),
            "saknas": None if rows else "Inga säljkontakter är registrerade under perioden"}


def t_salesplan(a):
    """Säljplan för ett ringdatum. Kräver en person (Entra-inloggning): säljaren ser sina kunder, med ringlisteadministration eller
    administratörsbehörighet syns hela säljteamet. Bara läsning."""
    u, full, me = _person("Säljplanen")
    day = _sp_day(a.get("datum"))
    if not date.today() - timedelta(days=1) <= day <= date.today() + timedelta(days=14):
        raise ValueError("Säljplanen gäller från i går till två veckor framåt")
    seller = str(a.get("saljare") or "").strip()[:80] or None
    if seller and not full and not (me and seller.lower() in me["name"].lower()):
        raise ValueError("Du kan bara se dina egna kunder. Hela säljteamets lista kräver behörigheten Ringlista: administratör.")
    try:
        limit = max(1, min(50, int(a.get("max_kunder") or 10)))
    except (TypeError, ValueError):
        limit = 10
    scope = {"all": full, "user_id": u["id"], "seller": me["name"] if me else None, "seller_id": me["id"] if me else None,
             "name": u.get("display_name") or u.get("username")}
    key = (day.isoformat(), full, u["id"], seller, limit)
    hit = _sp_cache.get(key)
    if hit and time.time() - hit[0] < SP_CACHE_S:
        return hit[1]
    sp = _sales_modules()
    with _Srv.db_lock:
        res = sp.build(ro(), day, scope=scope, seller=seller, limit=limit)
    res["anvandare"] = scope["name"]
    for k in [k for k, v in _sp_cache.items() if time.time() - v[0] >= SP_CACHE_S]:
        del _sp_cache[k]
    _sp_cache[key] = (time.time(), res)
    return res


def t_sales_analysis(a):
    """Fri försäljningsanalys. Butiksnamn bara för personer med behörighet till kunder; nyckelanslutningar ser kundnummer och kedjor."""
    email = getattr(_who, "user", "") or ""
    u = _portal_user(email) if email else None
    perms = _perms_of(u) if u else set()
    names_ok = "*" in perms or bool({"sale", "fx_customers", "calls_view", "calls_admin", "mgmt_view", "manage_users"} & perms)
    import salesq
    _modules()
    import sales
    for m in (salesq, sales):
        m.srv = _Srv
    with _Srv.db_lock:
        res = salesq.analyse(ro(), dict(a), names_ok=names_ok)
    res["kundnamn_visas"] = names_ok
    return res


def t_campaign_outcome(a):
    """Kampanjutfall. Butiksnamn bara för personer med behörighet till kunder."""
    email = getattr(_who, "user", "") or ""
    u = _portal_user(email) if email else None
    perms = _perms_of(u) if u else set()
    names_ok = "*" in perms or bool({"sale", "fx_customers", "calls_view", "calls_admin", "mgmt_view", "manage_users"} & perms)
    import salesq
    _modules()
    salesq.srv = _Srv
    try:
        cid = int(a.get("kampanj"))
    except (TypeError, ValueError):
        raise ValueError("Ange kampanjens id (kampanjer listas med parametern lista=true)")
    with _Srv.db_lock:
        return salesq.campaign_outcome(ro(), cid, names_ok=names_ok, weeks_ref=max(1, min(12, int(a.get("referensveckor") or 4))),
                                       weeks_after=max(1, min(12, int(a.get("aterkopsveckor") or 4))))


def t_campaign_calc(a):
    """Kampanjkalkyl. Kostnad, bruttovinst och bidrag bara för den som har behörighet till Lönsamhet i Portalen."""
    email = getattr(_who, "user", "") or ""
    u = _portal_user(email) if email else None
    perms = _perms_of(u) if u else set()
    costs_ok = "*" in perms or "profit" in perms
    import kampanjkalk, salesq
    _sales_modules()
    kampanjkalk.srv = salesq.srv = _Srv
    with _Srv.db_lock:
        res = kampanjkalk.calc(ro(), dict(a), costs_ok=costs_ok)
    res["kalla"] = "Portalens kampanjregister, prislistor, receptkalkyl/lagerpris och fakturerad försäljning (beräknat, sparas inte)"
    res["hamtad"] = now()
    return res


def t_marketing(a):
    """Marknadsplanen: aktiviteter och kampanjer i en period, med uppföljning för dem som har börjat. Bara läsning."""
    import marknad, salesq
    _modules()
    marknad.srv = salesq.srv = _Srv
    today = date.today()
    f = marknad._d(a.get("fran")) or today
    t = marknad._d(a.get("till")) or f + timedelta(days=14)
    if (t - f).days > 400:
        raise ValueError("Högst ett år åt gången")
    with _Srv.db_lock:
        c = ro()
        try:
            items = marknad.calendar(c, f, t)
        except Exception:
            items = []
        out = []
        for x in items[:60]:
            r = {"typ": x["kind_sv"], "rubrik": x["title"], "fran": x["date_from"], "till": x["date_to"], "kanal": x.get("channel_sv") or None,
                 "kedja": x.get("price_list") or None, "lan": x.get("county") or None, "status": x.get("status_sv"), "ansvarig": x.get("owner") or None,
                 "kostnad": x.get("cost"), "artiklar": [f"{y['nr']} {y['name']}" for y in x.get("article_list", [])], "produktgrupp": x.get("product_group") or None,
                 "anteckning": _CONTACT_RE.sub("(kontaktuppgift borttagen)", x.get("note") or "") or None, "kalla": "kampanjregistret" if x["source"] == "kampanj" else "marknadsplanen"}
            if a.get("utfall", True) and marknad._d(x["date_from"]) and marknad._d(x["date_from"]) <= today:
                try:
                    r["utfall"] = marknad.outcome(c, x, today)
                except Exception as e:
                    r["utfall"] = {"error": str(e)[:200]}
            out.append(r)
        arts = {y.split(" ")[0] for r_ in out for y in r_["artiklar"]} | set(marknad._arts(a.get("artiklar")))
        try:
            txt = [{"artikel": x["article_number"], "benamning": x["name"], "text": x["text"], "sakuppgifter": x["facts"] or None,
                    "godkand_av": x["approved_by"], "godkand": (x["approved_at"] or "")[:10]} for x in marknad.texts(c, True, arts)]
        except Exception:
            txt = []
        tst = []
        try:
            for x in marknad.tests(c):
                if x["date_to"] < f.isoformat() or x["date_from"] > t.isoformat():
                    continue
                r = {"rubrik": x["title"], "hypotes": x["hypothesis"], "fran": x["date_from"], "till": x["date_to"], "status": x["status_sv"],
                     "artiklar": x["articles"] or None, "produktgrupp": x["product_group"] or None, "testbutiker": [y["name"] for y in x["test_list"]],
                     "jamforelsebutiker": [y["name"] for y in x["control_list"]], "slutsats": x["conclusion"] or None}
                if a.get("utfall", True) and x["date_from"] <= today.isoformat():
                    res = marknad.test_result(c, x, today)
                    r["resultat"] = {k: res.get(k) for k in ("status", "period", "jamforelse", "matt", "test", "jamforelsegrupp", "effekt_procentenheter", "extra", "varningar", "text")}
                tst.append(r)
        except Exception as e:
            tst = [{"error": str(e)[:200]}]
    return {"period": f"{f.isoformat()}–{t.isoformat()}", "aktiviteter": out, "fler": max(0, len(items) - 60), "tester": tst,
            "godkanda_produkttexter": txt,
            "regler": ["Portalen skickar eller publicerar ingenting. Utkast till utskick, inlägg och demomanus skrivs i chatten och används av människor.",
                       "Påståenden om produkterna får bara bygga på godkanda_produkttexter (text och sakuppgifter); saknas godkänd text för en artikel, säg det i stället för att hitta på.",
                       "Uppföljningen jämför ordervärde mot lika lång period före – den visar samband, inte orsak."],
            "kalla": "Portalens marknadsplan, kampanjregister och ordrar", "hamtad": now()}


def t_cases(a):
    """Reklamationer och leveransavvikelser. Säljaren ser sina kunders ärenden och ärenden där hen är ägare. Bara läsning."""
    u, full, me = _person("Ärendena")
    st = str(a.get("status") or "oppna").strip().lower()
    import arenden, insikter, crm
    _modules()
    today = date.today()
    with _Srv.db_lock:
        c = ro()
        try:
            rows = arenden.build(c, today, status=None if st == "alla" else st)
        except Exception:
            rows = []
        sysr = crm.system_refs()
        own = {k: s_ for k, s_ in insikter._owners(c, today).items() if not crm.is_system_ref(s_, sysr)}
    rows = [x for x in rows if full or x["owner_id"] == u["id"] or (me and own.get(x["customer_number"]) == me["name"])]
    out = [{"id": x["id"], "butik": x["customer"], "kundnummer": x["customer_number"], "typ": x["kind_sv"], "orsak": x["reason_sv"],
            "beskrivning": arenden.scrub(x["description"]), "vantar_pa": x["waiting_sv"], "status": x["status_sv"], "agare": x["owner"],
            "uppfoljning": x["follow_up"], "forsenad": x["overdue"], "livsmedelssakerhet": x["food_safety"], "artikel": x["article_number"] or None,
            "benamning": x["article"] or None, "order_eller_faktura": x["ref_doc"] or None, "batch_bast_fore": x["batch"] or None,
            "atgard": arenden.scrub(x["resolution"]) or None, "registrerat": (x["created_at"] or "")[:16], "stangt": (x["closed_at"] or "")[:16] or None,
            "kreditfakturor_efter": [{"faktura": y["doc"], "datum": y["date"], "belopp_inkl_moms": y["total"]} for y in x["credits"]]} for x in rows[:200]]
    return {"arenden": out, "antal": len(rows), "forsenade": sum(1 for x in rows if x["overdue"]),
            "omfattning": "hela säljteamet" if full else f"kunder för {me['name'] if me else 'användaren'} och egna ärenden",
            "kalla": "Portalens ärenderegister (reklamationer och leveransavvikelser) och kreditfakturor från Fortnox", "hamtad": now()}


def t_listings(a):
    """Listningar och återköp: bekräftade listningar per butik och artikel, första order, återköp och sena butiker. Säljaren ser sina kunder."""
    u, full, me = _person("Listningarna")
    seller = str(a.get("saljare") or "").strip().lower()
    if seller and not full and not (me and seller in me["name"].lower()):
        raise ValueError("Du kan bara se dina egna kunder. Hela säljteamets listningar kräver behörigheten Ringlista: administratör.")
    st = str(a.get("status") or "").strip().lower() or None
    import listning
    _sales_modules()
    with _Srv.db_lock:
        o = listning.build(ro(), status=st)
    rows = [r for r in o["rows"] if full or (me and me["name"] in (r["responsible"], r["seller"]))]
    if seller:
        rows = [r for r in rows if seller in (r["responsible"] or "").lower() or seller in (r["seller"] or "").lower()]
    out = [{"butik": r["customer"], "kundnummer": r["customer_number"], "artikel": r["article_number"], "benamning": r["article"], "status": r["status_sv"],
            "listad": r["listed_on"], "lage": r["state_sv"], "forsta_order": r["first_order"], "aterkop": r["reorders"] if r["status"] == "listad" else None,
            "senaste_order": r["last_order"], "dagar_sedan": r["days_since"], "kopintervall_dagar": r["interval"], "kopte_fore_listningen": r["bought_before"],
            "ansvarig": r["responsible"] or None, "anteckning": _CONTACT_RE.sub("(kontaktuppgift borttagen)", r["note"] or "") or None} for r in rows[:300]]
    cnt = defaultdict(int)
    for r in rows:
        cnt[r["state_sv"] or r["status_sv"]] += 1
    return {"listningar": out, "per_lage": dict(cnt), "fler_rader": max(0, len(rows) - 300), "forklaring": o["notes"],
            "omfattning": "hela säljteamet" if full else f"kunder för {me['name'] if me else 'användaren'}",
            "kalla": "Portalens listningsregister och ordrar (Fortnox och Portalen)", "hamtad": now()}


def t_prod_commit(a):
    """Produktionsbesked per artikel och leveransvecka med bokat, prognos och kvar. Inga priser."""
    import prodbesked, prognos
    _modules()
    prodbesked.srv = prognos.srv = _Srv
    wk = prodbesked.week_of(a.get("vecka"))
    art = str(a.get("artikel") or "").strip()
    with _Srv.db_lock:
        o = prodbesked.overview(ro(), wk)
    rows = [r for r in o["rows"] if (not art or r["article"] == art) and (not a.get("bara_besked") or r["commit"] or r["campaign"])]
    out = [{"artikel": r["article"], "benamning": r["name"], "enhet": r["unit"], "kampanj": r["campaign"], "prognos": r["forecast"], "bokat": r["booked"],
            "i_portalen": r["portal"], "besked": (r["commit"] or {"besked": "inget besked"}), "kvar_efter_bokat": r["remaining"], "bokat_over_besked": r["over"]}
           for r in rows[:150]]
    return {"vecka": o["week"], "ar": o["year"], "fran": o["from"], "till": o["to"], "antal_besked": o["commits"], "kampanjartiklar_utan_besked": o["campaign_missing"],
            "beskedsdag": o["day_sv"], "artiklar": out, "fler_rader": max(0, len(rows) - 150), "forklaring": o["notes"],
            "kalla": "Portalens produktionsbesked, Fortnox-ordrar och produktionsprognos", "hamtad": now()}


def t_campaign_list(a):
    with _Srv.db_lock:
        rows = [dict(r) for r in ro().execute("SELECT c.id, c.name, c.price_list, c.date_from, c.date_to, c.status, (SELECT COUNT(*) FROM camp_rows r WHERE r.camp_id=c.id) artiklar "
                                              "FROM camp c ORDER BY c.date_from DESC LIMIT 60")]
    return {"kampanjer": rows, "kalla": "Portalens kampanjregister", "hamtad": now()}


TOOLS = {
    "portalen_status": ("system", "Systemets moduler med status, senaste testkörning och senaste hämtning från Fortnox.", {}, t_status),
    "driftstatus": ("system", "Driftstatus: säkerhetskopior, Fortnox-hämtning, omstart, bakgrundsjobb, öppna notiser, nycklarnas utgångsdatum, MCP-tjänsten och OpenAI-tunneln.", {}, t_ops),
    "utvecklingsuppgifter": ("system", "Utvecklingsläget: projektstatus per modul och uppgift, pågående arbete, nästa steg, hinder, väntande installationer och beslut som väntar på Mattias.",
                             {"status": {"type": "string", "description": "Visa bara uppgifter med denna status, t.ex. not_started, in_progress, testing, tested, needs_approval"}}, t_dev),
    "dokument_lista": ("dokumentation", "Lista över systemdokumentationen (arkitektur, projektplan, ägardirektiv, ändringslogg, regler).", {}, t_doc_list),
    "dokument_las": ("dokumentation", "Läser ett dokument ur dokument_lista, 20 000 tecken åt gången. Sökvägar, adresser och nycklar är bortplockade.",
                     {"namn": {"type": "string", "description": "Dokumentets namn, t.ex. PROJECT_PLAN.md"}, "fran_tecken": {"type": "integer", "description": "Läs från detta tecken (för långa dokument)"}}, t_doc_read),
    "forsaljning_per_period": ("forsaljning", "Försäljning (orderbaserad, exkl. moms och emballage) per dag, vecka eller månad, valfritt för en kedja.",
                               {**_PERIOD, "per": {"type": "string", "enum": ["dag", "vecka", "manad"]}, "kedja": {"type": "string", "description": "Prislista, t.ex. ICA"}}, t_sales_period),
    "forsaljning_per_kedja": ("forsaljning", "Försäljning per kedja (kundens prislista) för en period, exkl. moms och emballage.", dict(_PERIOD), t_sales_chain),
    "toppartiklar": ("forsaljning", "De artiklar som sålt mest i kronor under en period.", {**_PERIOD, "antal": {"type": "integer", "description": "Hur många (1–100, standard 20)"}}, t_top_articles),
    "saljplan_for_datum": ("forsaljning", "Ringlista med säljförslag för ett ringdatum: vilka butiker säljaren ska ringa (orderstopp på ringdagen först, "
                           "sedan bokade uppföljningar, påfyllnader och kampanjer), nästa leverans och orderstopp enligt kundkortet, öppna ordrar och "
                           "upp till tre artikelförslag per butik med antal, pris, senaste köp, motivering och en öppningsreplik. Lagersaldot används "
                           "inte – varje förslag ska kontrolleras mot tillgången före orderbekräftelse. Visar den inloggade säljarens kunder; med "
                           "ringlisteadministration hela säljteamet. Använd för frågor som 'Vilka kunder ska jag ringa i morgon och vad ska jag sälja?'.",
                           {"datum": {"type": "string", "description": "Ringdatum ÅÅÅÅ-MM-DD, eller 'idag'/'i morgon' (standard: i morgon). Svensk tid."},
                            "saljare": {"type": "string", "description": "Valfritt: säljarens namn (bara med behörighet till hela teamet, eller ditt eget)"},
                            "max_kunder": {"type": "integer", "description": "Hur många butiker (1–50, standard 10)"}}, t_salesplan),
    "forsaljningsanalys": ("forsaljning", "Fri försäljningsanalys med filter och jämförelse: hela bolaget, artikel (nummer eller namn), produktgrupp (CATEGORY i Fortnox, t.ex. KORV, "
                           "PRINSKORVKP eller JUL för julartiklarna), kund, kedja (prislista), säljare eller kampanj. Uppdelning total/artikel/kund/kedja/säljare/vecka/månad/dag/produktgrupp. "
                           "Jämför standard mot samma datum i fjol (eller hela veckor mot samma veckonummer). Fakturerat (med krediteringar) eller ordervärde; kr, antal, kg, kr/kg och "
                           "förändring i kr, kg och procent. Öppna ordrar redovisas separat. Visar vilka artiklar som ingår, källa och uppdateringstid. Sidindelning med radstart.",
                           {"fran": {"type": "string", "description": "Från datum ÅÅÅÅ-MM-DD (standard: första dagen i till-månaden)"},
                            "till": {"type": "string", "description": "Till datum ÅÅÅÅ-MM-DD (standard: idag)"},
                            "vecka_fran": {"type": "string", "description": "Hela veckor i stället för datum: ÅÅÅÅ-VV, t.ex. 2026-50"},
                            "vecka_till": {"type": "string", "description": "Sista vecka ÅÅÅÅ-VV (standard: samma som vecka_fran)"},
                            "jamfor": {"type": "string", "description": "fjol (standard), budget (aktiv budget), ingen eller period"},
                            "jamfor_fran": {"type": "string", "description": "Jämförelseperiodens start när jamfor=period"},
                            "jamfor_till": {"type": "string", "description": "Jämförelseperiodens slut när jamfor=period"},
                            "grund": {"type": "string", "description": "fakturerat (standard, med krediteringar) eller order (ordervärde per leveransdag)"},
                            "artikel": {"type": "string", "description": "Artikelnummer, flera med komma"},
                            "artikelnamn": {"type": "string", "description": "Sökord i artikelnamnet, t.ex. prinskorv – svaret visar vilka varianter som ingår"},
                            "produktgrupp": {"type": "string", "description": "Grupp eller undergrupp ur CATEGORY, t.ex. KORV, PRINSKORVKP, JUL"},
                            "kund": {"type": "string", "description": "Kundnummer eller del av butiksnamnet"},
                            "kedja": {"type": "string", "description": "Kundens prislista, t.ex. ICA, COOP"},
                            "saljare": {"type": "string", "description": "Ansvarig säljare (del av namnet)"},
                            "kampanj": {"type": "string", "description": "Kampanjens id i Portalens kampanjregister"},
                            "uppdelning": {"type": "string", "description": "total, artikel, kund, kedja, saljare, region (län), vecka, manad, dag eller produktgrupp"},
                            "forklaring": {"type": "boolean", "description": "Visa vilka kunder, kedjor och artiklar som förklarar förändringen mot jämförelseperioden"},
                            "sortering": {"type": "string", "description": "belopp (standard), okning, minskning, okning_kg, minskning_kg"},
                            "endast_tappade": {"type": "boolean", "description": "Med uppdelning=kund: bara kunder som köpte i jämförelseperioden men inte i perioden"},
                            "radstart": {"type": "integer", "description": "Första raden att visa (för att hämta fler rader; summan ändras inte)"},
                            "antal_rader": {"type": "integer", "description": "Antal rader (1–200, standard 50)"}}, t_sales_analysis),
    "saljuppfoljning": ("forsaljning", "Säljuppföljning: vilka butiker som tackat nej eller skjutit upp, varför (pris, platsbrist, central listning, leveransvillkor, "
                        "fel tidpunkt m.m.), vad som erbjöds, nästa steg, nästa kontaktdatum, ansvarig och om kunden beställde efteråt. Säljaren ser sina "
                        "kunder; med ringlisteadministration hela teamet. Använd för 'Vilka butiker tackade nej och vad behöver ändras inför nästa kontakt?'.",
                        {"dagar": {"type": "integer", "description": "Hur långt bakåt (1–365 dagar, standard 90)"},
                         "saljare": {"type": "string", "description": "Valfritt: säljarens namn (bara med behörighet till hela teamet, eller ditt eget)"},
                         "orsak": {"type": "string", "description": "Valfritt: pris, platsbrist, central_listning, leveransvillkor, fel_tidpunkt, annat"},
                         "bara_nej": {"type": "boolean", "description": "Bara kontakter där kunden tackade nej eller sköt upp (standard true)"},
                         "max_rader": {"type": "integer", "description": "Antal kontakter (1–200, standard 50)"}}, t_followups),
    "kampanjutfall": ("kampanjer", "Utfall för en kampanj i kampanjregistret: villkor (rabatt, kampanjpris, minimiantal, rek. utpris), deltagande butiker, volym, "
                      "kr och snittpris per artikel, uppskattad rabatt, kundersättningar, lyft mot referensperioden före kampanjen och återköp efteråt. "
                      "Vår försäljning till butiken – inte butikens försäljning till konsument.",
                      {"kampanj": {"type": "integer", "description": "Kampanjens id (från kampanjlista)"},
                       "referensveckor": {"type": "integer", "description": "Veckor före kampanjen att jämföra med (1–12, standard 4)"},
                       "aterkopsveckor": {"type": "integer", "description": "Veckor efter kampanjen för återköp (1–12, standard 4)"}}, t_campaign_outcome),
    "kampanjkalkyl": ("kampanjer", "Kampanjkalkyl för en artikel: ordinarie pris och normal volym mot kampanjpris och flera volymer. Produktkostnad (receptkalkyl med "
                      "valbart råvarupris, recept eller lager, plus antagande om arbete och indirekta kostnader per kg), rabatt, kundersättning, demo och andra "
                      "kostnader. Ger bruttovinst i kr och per kg, bidrag efter kampanjkostnader, skillnad mot normalfallet, nollpunkt (volym och extra kg för "
                      "samma bidrag som utan kampanj) och varning när bidraget per extra kg är noll eller negativt. Kostnader visas bara för användare med "
                      "behörighet till Lönsamhet. Lagersaldot och produktionens besked ingår inte. Sparas inte.",
                      {"artikel": {"type": "string", "description": "Artikelnummer i Fortnox"},
                       "kampanj": {"type": "integer", "description": "Kampanjens id i kampanjregistret – ger prislista, period och rabatt"},
                       "prislista": {"type": "string", "description": "Prislista/kedja för ordinarie pris och normal volym, t.ex. ICA"},
                       "kampanjpris": {"type": "number", "description": "Kampanjpris per enhet exkl. moms"},
                       "rabatt_pct": {"type": "number", "description": "Rabatt i procent på ordinarie pris (om kampanjpris inte anges)"},
                       "ordinarie_pris": {"type": "number", "description": "Ordinarie pris per enhet (standard: prislistan)"},
                       "veckor": {"type": "number", "description": "Kampanjperiodens längd i veckor (standard: kampanjens längd, annars 1)"},
                       "normal_volym": {"type": "number", "description": "Normal volym i enheter för hela perioden (standard: snittet de åtta senaste hela veckorna)"},
                       "volymer": {"type": "array", "items": {"type": "number"}, "description": "Kampanjvolymer att räkna på (enheter för hela perioden). Standard 1, 1,5, 2 och 3 gånger normal volym"},
                       "kundersattning_per_enhet": {"type": "number", "description": "Kundersättning i kr per såld enhet"},
                       "kundersattning_kr": {"type": "number", "description": "Fast kundersättning i kr"},
                       "demo_kr": {"type": "number", "description": "Demokostnad i kr"},
                       "ovriga_kr": {"type": "number", "description": "Övriga direkta kampanjkostnader i kr"},
                       "ravarupris": {"type": "string", "enum": ["recept", "lager"], "description": "Råvarupris i receptkalkylen (standard recept)"},
                       "arbete_per_kg": {"type": "number", "description": "Antagande: arbete och indirekta kostnader i kr per kg (standard 26,27)"},
                       "recept_id": {"type": "integer", "description": "Räkna på detta recept om artikeln inte är kopplad till något"},
                       "produktkostnad_per_enhet": {"type": "number", "description": "Skriv in produktkostnaden per enhet för hand (ersätter receptet)"}}, t_campaign_calc),
    "marknadsplan": ("kampanjer", "Marknadsplanen: tester med testbutiker mot jämförelsebutiker och resultat, godkända produkttexter, kampanjer ur kampanjregistret och aktiviteter (demo, lansering, inlägg/publicering, utskick) med period, artiklar, "
                     "kedja, län, kanal, ansvarig och kostnad, och för dem som börjat: uppföljning mot försäljningen före, nya listningar och kostnad per "
                     "extra kg. Underlag för utkast till utskick, butiksmaterial, inlägg och demomanus. Bara läsning – publicerar ingenting.",
                     {"fran": {"type": "string", "description": "Från datum ÅÅÅÅ-MM-DD (standard i dag)"},
                      "till": {"type": "string", "description": "Till datum ÅÅÅÅ-MM-DD (standard två veckor fram)"},
                      "artiklar": {"type": "string", "description": "Fler artikelnummer (kommaseparerade) att hämta godkänd produkttext för"},
                      "utfall": {"type": "boolean", "description": "Räkna uppföljning för aktiviteter och tester som har börjat (standard true)"}}, t_marketing),
    "arenden": ("forsaljning", "Reklamationer och leveransavvikelser: typ, orsak, beskrivning, vad kunden väntar på (kreditering, ersättningsleverans, besked), "
                "status (öppet, väntar på kund, åtgärdat), ägare, uppföljningsdatum och om den passerat, om det kan gälla livsmedelssäkerhet, åtgärd och "
                "kreditfakturor till kunden efter ärendet. Säljaren ser sina kunders och sina egna ärenden; Ringlista: administratör ser alla. "
                "Kontaktuppgifter tas bort. Bara läsning.",
                {"status": {"type": "string", "description": "oppna (standard), forsenade, livsmedel, oppet, vantar, atgardat eller alla"}}, t_cases),
    "listningar": ("forsaljning", "Listningar och återköp: bekräftade listningar per butik och artikel (prospekt, erbjuden, bekräftad, avlistad), första order efter "
                   "listningen, antal återköp, senaste order och läge – väntar på första order, sen utan första order, aktiv eller sen med återköp. "
                   "Köp före listningen hålls isär. Säljaren ser sina kunder; med Ringlista: administratör hela teamet. Bara läsning.",
                   {"status": {"type": "string", "description": "Filter: uppfoljning (sena), forsta, forsta_sen, sen, aktiv, prospekt, erbjuden, listad, avlistad"},
                    "saljare": {"type": "string", "description": "Ansvarig säljare (kräver Ringlista: administratör för andras kunder)"}}, t_listings),
    "produktionsbesked": ("produktion", "Produktionens besked om hur mycket som får säljas per artikel och leveransvecka (preliminärt eller bekräftat, sista dag "
                          "för extra volym, hinder: råvara, kapacitet, förpackning), bredvid bokat i Fortnox-ordrar, ordrar i Portalen, produktionsprognos och "
                          "kvar efter bokat. Inget besked betyder att produktionen inte har svarat – inte noll. Besked äldre än sju dagar märks inaktuella. "
                          "Lagersaldot används inte. Inga priser.",
                          {"vecka": {"type": "string", "description": "Leveransvecka: ÅÅÅÅ-VV, ett datum i veckan, eller 0–4 veckor framåt (standard nästa vecka)"},
                           "artikel": {"type": "string", "description": "Bara denna artikel (artikelnummer)"},
                           "bara_besked": {"type": "boolean", "description": "Bara artiklar med besked eller kampanj"}}, t_prod_commit),
    "kampanjlista": ("kampanjer", "Kampanjerna i Portalens kampanjregister: id, namn, prislista, datum, status och antal artiklar.", {}, t_campaign_list),
    "kampanjvecka": ("kampanjer", "Kampanjförsäljning för en kampanjvecka: ordrar, belopp, per kedja och per artikel (ordrar med raden KORDER).",
                     {"vecka": {"type": "string", "description": "Ett datum i veckan ÅÅÅÅ-MM-DD (standard: pågående kampanjvecka)"}}, t_campaign_week),
}


# ---------------------------------------------------------------------------- anslutningar, logg och gränser
def _hash(tok):
    return hashlib.sha256(tok.encode()).hexdigest()


_KEYS = None


def _entra():
    import mcp
    return mcp.entra_settings(lambda k, d="": _Srv.get_setting(k, d))


def _auth(header):
    """Returnerar (anslutningsraden, användare, felorsak). Nyckel i header, testnyckel (60 s) eller Entra-token."""
    global _KEYS
    m = re.fullmatch(r"\s*Bearer\s+(\S+)\s*", header or "")
    if not m:
        return None, "", "Nyckel eller token saknas"
    tok = m.group(1)
    if tok.count(".") == 2 and not tok.startswith("psmcp_"):   # JWT från Entra ID
        import entra
        es = _entra()
        if not es["configured"]:
            return None, "", "Inloggning via Entra är inte inställd i Portalen"
        if _KEYS is None:
            _KEYS = entra.Keys()
        try:
            claims = entra.verify(tok, es["tenant"], es["audiences"], _KEYS, scope=es["scope"])
        except entra.TokenError as e:
            return None, "", str(e)
        except Exception:   # granskning 2026-12-08: allt oväntat i en token betyder nekad, aldrig ett avbrott
            return None, "", "Ingen giltig token"
        user, client, oid = entra.user_of(claims), entra.client_of(claims), entra.oid_of(claims)
        if not user or user not in es["users"]:
            return None, user, "Kontot får inte ansluta (lägg till det under Tillåtna konton)"
        if not oid or not client:
            return None, user, "Token saknar konto-id eller klient-id"
        with _lock:
            c = rw()
            rows = c.execute("SELECT * FROM mcp_connections WHERE auth_mode='entra' AND lower(oauth_client_id)=? AND oauth_client_id<>'' AND revoked_at IS NULL ORDER BY id", (client,)).fetchall()
            if len(rows) != 1:
                return None, user, "Ingen anslutning har det här klient-id:t" if not rows else "Flera anslutningar har samma klient-id"
            # Kontot låses vid sitt oföränderliga id (oid) första gången det loggar in. Samma adress med ett annat id nekas
            # (adressen kan ha fått en ny ägare) tills kontot tagits bort och lagts till igen under Tillåtna konton.
            pin = c.execute("SELECT oid FROM mcp_entra_subjects WHERE email=?", (user,)).fetchone()
            if pin and pin[0] != oid:
                return None, user, "Kontots identitet har ändrats sedan första inloggningen – ta bort och lägg till kontot igen om det är rätt"
            if not pin:
                c.execute("INSERT INTO mcp_entra_subjects(email, oid, first_seen) VALUES(?,?,?)", (user, oid, now()))
                c.commit()
        return rows[0], user, ""
    hsh = _hash(tok)
    with _lock:
        c = rw()
        r = c.execute("SELECT * FROM mcp_connections WHERE token_hash=? AND token_hash<>'' AND revoked_at IS NULL AND COALESCE(auth_mode,'key')='key'", (hsh,)).fetchone()
        if not r:
            r = c.execute("SELECT * FROM mcp_connections WHERE test_hash=? AND test_hash<>'' AND test_expires>=? AND revoked_at IS NULL", (hsh, now())).fetchone()
    return (r, "", "") if r else (None, "", "Nyckeln godtogs inte")


def _log(conn_id, method, tool, ok, error, ms, subject=""):
    try:
        with _lock:
            c = rw()
            c.execute("INSERT INTO mcp_log(ts, conn_id, method, tool, ok, error, ms, subject) VALUES(?,?,?,?,?,?,?,?)", (now(), conn_id, method or "", tool or "", 1 if ok else 0, (error or "")[:300], int(ms), (subject or "")[:120]))
            if conn_id:
                if ok:
                    c.execute("UPDATE mcp_connections SET last_used=?, calls=calls+1 WHERE id=?", (now(), conn_id))
                else:
                    c.execute("UPDATE mcp_connections SET last_used=?, calls=calls+1, last_error=?, last_error_at=? WHERE id=?", (now(), (error or "")[:300], now(), conn_id))
            c.commit()
    except Exception:
        pass


_rate = defaultdict(list)


def _rate_ok(cid):
    t = time.time()
    q = [x for x in _rate[cid] if t - x < 60]
    if len(q) >= RATE_PER_MIN:
        _rate[cid] = q
        return False
    q.append(t)
    _rate[cid] = q
    return True


def _allowed(conn):
    try:
        areas, tools = set(json.loads(conn["areas"] or "[]")), set(json.loads(conn["tools"] or "[]"))
    except ValueError:
        return []
    return [n for n, (area, *_r) in TOOLS.items() if n in tools and area in areas]


def handle_rpc(msg, conn, user=""):
    """Ett JSON-RPC-meddelande. Returnerar svaret (dict) eller None för notiser. user = Entra-kontot (tomt vid nyckel)."""
    _who.user = user or ""
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if "id" not in msg:   # notis (t.ex. notifications/initialized) – inget svar
        return None
    def ok(res):
        return {"jsonrpc": "2.0", "id": mid, "result": res}
    def err(code, text):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": text}}
    if method == "initialize":
        pv = params.get("protocolVersion")
        return ok({"protocolVersion": pv if pv in PROTOCOLS else PROTOCOLS[0], "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": "Portalen", "title": "Portalen – Petterssons Charkuteri (läsbehörighet)", "version": VERSION}, "instructions": INSTRUCTIONS})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [{"name": n, "description": TOOLS[n][1], "inputSchema": {"type": "object", "properties": TOOLS[n][2], "additionalProperties": False},
                              "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}} for n in _allowed(conn)]})
    if method == "tools/call":
        name = params.get("name")
        if name not in _allowed(conn):
            return err(-32602, f"Okänt verktyg: {name}")
        args = params.get("arguments") or {}
        if not isinstance(args, dict) or set(args) - set(TOOLS[name][2]):
            return err(-32602, "Ogiltiga argument")
        try:
            data = TOOLS[name][3](args)
            return ok({"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, default=str)}], "structuredContent": data, "isError": False})
        except ValueError as e:
            return ok({"content": [{"type": "text", "text": str(e)}], "isError": True})
    return err(-32601, f"Metoden finns inte: {method}")


class Handler(BaseHTTPRequestHandler):
    server_version = "PortalenMCP"
    sys_version = ""

    def log_message(self, *a):
        pass

    def _send(self, code, obj=None, extra=None):
        raw = b"" if obj is None else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        if obj is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if raw:
            self.wfile.write(raw)

    def _local_only(self):
        """Skydd mot DNS-rebinding: bara lokala Host/Origin godtas. OpenAI:s tunnelprogram kör på samma dator och anropar
        127.0.0.1; ChatGPT:s Origin godtas eftersom tunneln kan skicka den vidare. Nekade värden loggas så att de syns i Portalen."""
        p = self.server.server_address[1]
        hosts = {f"127.0.0.1:{p}", f"localhost:{p}", "127.0.0.1", "localhost"}
        host, o = (self.headers.get("Host") or "").lower(), (self.headers.get("Origin") or "").lower()
        chat = {"https:" + "//chatgpt.com", "https:" + "//chat.openai.com"}   # ihopfogat: det är bara jämförelsevärden, inga adresser som anropas
        ok = host in hosts and (not o or o in {f"http://127.0.0.1:{p}", f"http://localhost:{p}"} | chat)
        if not ok and _rate_ok("nekad"):
            _log(None, self.command, "", False, f"Nekad adress: Host={host[:60]} Origin={o[:60]}", 0)
        return ok

    def _resource(self):
        return f"http://{self.headers.get('Host') or '127.0.0.1'}/mcp"

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"ok": True, "name": "Portalen MCP", "version": VERSION, "pid": os.getpid(), "code": CODE})
        path = self.path.split("?")[0]
        if path.startswith("/.well-known/"):
            if not self._local_only():
                return self._send(403, {"error": "Endast lokala anrop"})
            es = _entra()
            if not es["configured"]:
                return self._send(404, {"error": "Inloggning via Entra är inte inställd"})
            import entra
            ep = entra.endpoints(es["tenant"])
            if path in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"):
                # Resursen anges som appens id-URI (api://<app-id>): Entra kräver att resource-parametern som ChatGPT skickar
                # (RFC 8707) stämmer med scopet api://<app-id>/mcp.read – annars AADSTS9010010 (Mattias 2026-12-08 17:08).
                return self._send(200, {"resource": f"api://{es['app_id']}", "authorization_servers": [ep["issuer"]], "bearer_methods_supported": ["header"],
                                        "scopes_supported": es["client_scope"].split(), "resource_name": "Portalen – Petterssons Charkuteri (läsbehörighet)"})
            if path.startswith("/.well-known/oauth-authorization-server") or path.startswith("/.well-known/openid-configuration"):
                return self._send(200, {**ep, "response_types_supported": ["code"], "grant_types_supported": ["authorization_code", "refresh_token"],
                                        "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic"],
                                        "scopes_supported": es["client_scope"].split()})
            return self._send(404, {"error": "Finns inte"})
        self._send(405, {"error": "Använd POST /mcp"}, {"Allow": "POST"})

    def do_DELETE(self):
        self._send(405, {"error": "Använd POST /mcp"}, {"Allow": "POST"})

    def do_POST(self):
        t0 = time.time()
        if self.path.split("?")[0] not in ("/mcp", "/"):   # tunnelns inloggningskontroll anropar roten
            return self._send(404, {"error": "Finns inte"})
        if not self._local_only():
            return self._send(403, {"error": "Endast lokala anrop"})
        conn, user, why = _auth(self.headers.get("Authorization"))
        if not conn:
            if _rate_ok("nekad"):   # granskning 2026-12-08: nekade försök loggas högst 60 gånger per minut, så loggen inte kan fyllas
                _log(None, "", "", False, why or "Nyckeln saknas eller godtogs inte", (time.time() - t0) * 1000, user)
            wa = 'Bearer realm="Portalen"'
            if _entra()["configured"]:
                wa += f', resource_metadata="http://{self.headers.get("Host") or "127.0.0.1"}/.well-known/oauth-protected-resource"'
            return self._send(401, {"error": "Nyckel eller token saknas eller är ogiltig"}, {"WWW-Authenticate": wa})
        self._user = user
        if not conn["enabled"]:
            _log(conn["id"], "", "", False, "Anslutningen är avstängd", (time.time() - t0) * 1000, user)
            return self._send(403, {"error": "Anslutningen är avstängd i Portalen"})
        if not _rate_ok(conn["id"]):
            if _rate_ok(("over", conn["id"])):
                _log(conn["id"], "", "", False, "För många anrop", (time.time() - t0) * 1000, user)
            return self._send(429, {"error": f"Högst {RATE_PER_MIN} anrop per minut"}, {"Retry-After": "30"})
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BODY:
            return self._send(413 if n > MAX_BODY else 400, {"error": "Ogiltig storlek"})
        try:
            msg = json.loads(self.rfile.read(n))
        except ValueError:
            return self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Ogiltig JSON"}})
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Ogiltigt anrop"}})
        method = str(msg.get("method") or "")
        tool = str((msg.get("params") or {}).get("name") or "") if method == "tools/call" else ""
        try:
            res = handle_rpc(msg, conn, user)
        except Exception as e:
            res = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": "Internt fel i Portalens MCP-tjänst"}}
            _log(conn["id"], method, tool, False, e.__class__.__name__, (time.time() - t0) * 1000, user)
            return self._send(200, res)
        bad = res is not None and ("error" in res or (res.get("result") or {}).get("isError"))
        if method not in ("ping",) and not method.startswith("notifications/"):
            _log(conn["id"], method, tool, not bad, ((res or {}).get("error") or {}).get("message", "") if bad and "error" in res else ("Verktyget svarade med fel" if bad else ""), (time.time() - t0) * 1000, user)
        if res is None:
            return self._send(202)
        self._send(200, res)


def main():
    ap = argparse.ArgumentParser(description="Portalens MCP-tjänst (bara läsning, bara 127.0.0.1)")
    ap.add_argument("--port", type=int, default=None)
    a = ap.parse_args()
    port = a.port
    if port is None:
        try:
            port = int(_Srv.get_setting("mcp_port", "8765") or 8765)
        except Exception:
            port = 8765
    with _lock:   # tabellerna skapas av Portalen; finns de inte (äldre databas) skapas de här, additivt
        import mcp
        mcp.migrate(rw())
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    import signal
    try:
        signal.signal(signal.SIGTERM, lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    except (ValueError, OSError):
        pass
    print(f"{now()} Portalens MCP-tjänst lyssnar på http://127.0.0.1:{port}/mcp (bara den här datorn). Stoppa med Ctrl+C.", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
