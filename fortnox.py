"""
Fortnox-koppling (version 1: bara läsning).

- Anslutning med OAuth2 och servicekonto (account_type=service). En systemadministratör i Fortnox godkänner en gång.
- Därefter hämtas åtkomstnycklar med client credentials (TenantId), med refresh token som reserv.
- Artiklar (artikelnummer, benämning, enhet, inköpspris, försäljningspris, saldo) läses in till tabellen fx_articles.
- Ingenting skrivs till Fortnox.
"""
import base64
import json
import os
import platform
import secrets
import ssl
import sys
import threading
import time
import urllib.error
from datetime import datetime
import urllib.parse
import urllib.request

AUTH_BASE = os.environ.get("FORTNOX_AUTH_BASE", "https://apps.fortnox.se/oauth-v1").rstrip("/")
API_BASE = os.environ.get("FORTNOX_API_BASE", "https://api.fortnox.se/3").rstrip("/")
ALL_SCOPES = ["article", "customer", "supplierinvoice", "connectfile", "archive", "bookkeeping", "order", "invoice", "price", "settings", "companyinformation"]
DEFAULT_SCOPES = ["article", "customer", "supplierinvoice", "companyinformation"]
PART_SCOPE = {"articles": "article", "customers": "customer", "invoices": "supplierinvoice", "files": "connectfile",
              "accounts": "bookkeeping", "orders": "order", "prices": "price", "cinvoices": "invoice", "wod": "settings"}


FORBIDDEN_SCOPES = {"warehouse", "inbound-v1", "outbound-v1"}  # Fortnox Lager används inte (ingen licens) – får aldrig begäras


SCOPE_NAMES = {"settings": "Inställningar", "article": "Artikel", "customer": "Kund", "supplierinvoice": "Leverantörsfaktura", "connectfile": "Filkoppling",
               "archive": "Arkivplats", "bookkeeping": "Bokföring", "order": "Order", "invoice": "Faktura", "price": "Pris",
               "companyinformation": "Företagsinformation"}


def scopes_ok():
    """Behörigheterna vid senaste lyckade kopplingen (tom lista = okänt, kopplat före 2026-12-04)."""
    return [x for x in (_get("scopes_ok") or "").split() if x in ALL_SCOPES]


def new_scopes():
    """Valda behörigheter som inte fanns med vid senaste lyckade kopplingen."""
    ok = set(scopes_ok())
    return [x for x in scopes() if ok and x not in ok]


def scopes():
    """Valda behörigheter (inställning fx_scopes), standard alla. Företagsinformation är valfri."""
    raw = _get("scopes")
    sel = [x for x in raw.split() if x in ALL_SCOPES and x not in FORBIDDEN_SCOPES] if raw else list(DEFAULT_SCOPES)
    return sel or ["article"]
INVOICE_DAYS = 365  # första hämtningen av leverantörsfakturor går så här långt bakåt
SYNC_HOUR = 2  # automatisk hämtning varje natt efter kl. 02

SCHEMA = """
CREATE TABLE IF NOT EXISTS fx_articles (
  article_number TEXT PRIMARY KEY,
  description TEXT NOT NULL DEFAULT '',
  unit TEXT NOT NULL DEFAULT '',
  purchase_price REAL,
  sales_price REAL,
  quantity_in_stock REAL,
  ean TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1,
  raw TEXT NOT NULL DEFAULT '{}',
  fetched_at TEXT
);
CREATE TABLE IF NOT EXISTS fx_customers (
  customer_number TEXT PRIMARY KEY,
  name TEXT NOT NULL DEFAULT '',
  org_number TEXT NOT NULL DEFAULT '',
  address TEXT NOT NULL DEFAULT '',
  zip TEXT NOT NULL DEFAULT '',
  city TEXT NOT NULL DEFAULT '',
  phone TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1,
  raw TEXT NOT NULL DEFAULT '{}',
  fetched_at TEXT
);
CREATE TABLE IF NOT EXISTS fx_sinvoices (
  given_number TEXT PRIMARY KEY,
  supplier_number TEXT NOT NULL DEFAULT '',
  supplier_name TEXT NOT NULL DEFAULT '',
  invoice_number TEXT NOT NULL DEFAULT '',
  invoice_date TEXT NOT NULL DEFAULT '',
  due_date TEXT NOT NULL DEFAULT '',
  total REAL, vat REAL, balance REAL,
  currency TEXT NOT NULL DEFAULT 'SEK',
  booked INTEGER NOT NULL DEFAULT 0,
  cancelled INTEGER NOT NULL DEFAULT 0,
  raw TEXT NOT NULL DEFAULT '{}',
  rows_fetched INTEGER NOT NULL DEFAULT 0,
  fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_fx_si_date ON fx_sinvoices(invoice_date);
CREATE TABLE IF NOT EXISTS fx_sinvoice_rows (
  id INTEGER PRIMARY KEY,
  given_number TEXT NOT NULL,
  article_number TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  quantity REAL, price REAL, total REAL,
  unit TEXT NOT NULL DEFAULT '',
  account TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_fx_sir_given ON fx_sinvoice_rows(given_number);
CREATE INDEX IF NOT EXISTS idx_fx_sir_art ON fx_sinvoice_rows(article_number);
-- bilagor (skannade fakturabilder/PDF) till leverantörsfakturor; filerna sparas i mappen fortnox_filer
CREATE TABLE IF NOT EXISTS fx_sinvoice_files (
  given_number TEXT NOT NULL,
  file_id TEXT NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  ctype TEXT NOT NULL DEFAULT '',
  size INTEGER,
  cached INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (given_number, file_id)
);
CREATE INDEX IF NOT EXISTS idx_fx_sif_file ON fx_sinvoice_files(file_id);
CREATE TABLE IF NOT EXISTS fx_pricelists (
  code TEXT PRIMARY KEY,
  description TEXT NOT NULL DEFAULT '',
  raw TEXT
);
CREATE TABLE IF NOT EXISTS fx_prices (
  price_list TEXT NOT NULL,
  article_number TEXT NOT NULL,
  from_qty REAL NOT NULL DEFAULT 0,
  price REAL,
  date TEXT,
  raw TEXT,
  PRIMARY KEY (price_list, article_number, from_qty)
);
CREATE TABLE IF NOT EXISTS fx_cinvoices (
  doc TEXT PRIMARY KEY,                 -- fakturanummer i Fortnox
  customer_number TEXT NOT NULL DEFAULT '',
  customer_name TEXT NOT NULL DEFAULT '',
  invoice_date TEXT NOT NULL DEFAULT '',
  due_date TEXT,
  total REAL, net REAL, vat REAL, freight REAL, admin_fee REAL, roundoff REAL,
  credit INTEGER NOT NULL DEFAULT 0,    -- kreditfaktura (beloppen lagras negativa)
  credit_ref TEXT,
  cancelled INTEGER NOT NULL DEFAULT 0,
  booked INTEGER NOT NULL DEFAULT 0,
  currency TEXT, rate REAL,
  our_ref TEXT, your_ref TEXT, order_ref TEXT, invoice_type TEXT,
  raw TEXT,
  rows_fetched INTEGER NOT NULL DEFAULT 0,
  fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_fx_cinv_date ON fx_cinvoices(invoice_date);
CREATE INDEX IF NOT EXISTS idx_fx_cinv_cust ON fx_cinvoices(customer_number);
CREATE TABLE IF NOT EXISTS fx_cinvoice_rows (
  id INTEGER PRIMARY KEY,
  doc TEXT NOT NULL,
  article_number TEXT NOT NULL DEFAULT '',
  description TEXT,
  qty REAL, price REAL, total REAL, discount REAL, vat REAL, unit TEXT, account TEXT, cost_center TEXT
);
CREATE INDEX IF NOT EXISTS idx_fx_cinvr_doc ON fx_cinvoice_rows(doc);
CREATE INDEX IF NOT EXISTS idx_fx_cinvr_art ON fx_cinvoice_rows(article_number);
CREATE TABLE IF NOT EXISTS fx_orders (
  doc TEXT PRIMARY KEY,
  customer_number TEXT NOT NULL DEFAULT '',
  customer_name TEXT NOT NULL DEFAULT '',
  order_date TEXT NOT NULL DEFAULT '',
  delivery_date TEXT NOT NULL DEFAULT '',
  cancelled INTEGER NOT NULL DEFAULT 0,
  not_completed INTEGER NOT NULL DEFAULT 0,
  invoice_ref TEXT NOT NULL DEFAULT '',
  delivery_state TEXT NOT NULL DEFAULT '',
  total REAL,
  rows_fetched INTEGER NOT NULL DEFAULT 0,
  fetched_at TEXT
);
CREATE TABLE IF NOT EXISTS fx_order_rows (
  id INTEGER PRIMARY KEY,
  doc TEXT NOT NULL,
  article_number TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  ordered REAL, delivered REAL,
  unit TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_fx_or_doc ON fx_order_rows(doc);
-- kontoplanen (för kontobenämningar på leverantörsfakturornas rader)
CREATE TABLE IF NOT EXISTS fx_accounts (
  number TEXT PRIMARY KEY,
  description TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1
);
-- fler Fortnox-artiklar som säljs ur samma lagerartikel (t.ex. 310012 = B-pack till Willys, 1 st = 9 st i lagret)
CREATE TABLE IF NOT EXISTS fx_sale_links (
  article_number TEXT PRIMARY KEY,
  item_id INTEGER NOT NULL,
  factor REAL NOT NULL DEFAULT 1
);
-- vad som redan dragits av från lagret per order och lagerartikel (gör avdragen idempotenta)
CREATE TABLE IF NOT EXISTS fx_sales_applied (
  doc TEXT NOT NULL,
  item_id INTEGER NOT NULL,
  article_number TEXT NOT NULL,
  factor REAL NOT NULL DEFAULT 1,
  qty REAL NOT NULL,
  ts TEXT NOT NULL,
  PRIMARY KEY (doc, item_id, article_number)
);
"""

srv = None
_states = {}          # OAuth-state -> (user_id, redirect_uri, utgång)
_token = {"value": None, "exp": 0}
_sync_lock = threading.Lock()
_progress = {"running": False, "text": "", "started": 0}


class FortnoxError(Exception):
    pass


def init(server_module, conn):
    global srv
    srv = server_module
    conn.executescript(SCHEMA)
    for table in ("items", "r_ingredients"):
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if "fx_article" not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN fx_article TEXT")
    if "price" not in {r[1] for r in conn.execute("PRAGMA table_info(fx_order_rows)")}:
        conn.execute("ALTER TABLE fx_order_rows ADD COLUMN price REAL")  # orderradens pris (för säljanalysen)
        conn.execute("ALTER TABLE fx_order_rows ADD COLUMN total REAL")
    if "raw" not in {r[1] for r in conn.execute("PRAGMA table_info(fx_orders)")}:
        conn.execute("ALTER TABLE fx_orders ADD COLUMN raw TEXT")  # hela ordern från Fortnox (JSON)
    if "detail" not in {r[1] for r in conn.execute("PRAGMA table_info(fx_articles)")}:
        conn.execute("ALTER TABLE fx_articles ADD COLUMN detail TEXT")       # hela artikelkortet från Fortnox (JSON) – bl.a. anteckningen med CATEGORY=… och vikt
        conn.execute("ALTER TABLE fx_articles ADD COLUMN detail_at TEXT")
    cc = {r[1] for r in conn.execute("PRAGMA table_info(fx_customers)")}
    if "detail" not in cc:
        conn.execute("ALTER TABLE fx_customers ADD COLUMN detail TEXT")      # hela kundkortet från Fortnox (JSON)
        conn.execute("ALTER TABLE fx_customers ADD COLUMN detail_at TEXT")
        conn.execute("ALTER TABLE fx_customers ADD COLUMN price_list TEXT NOT NULL DEFAULT ''")
    cc = {r[1] for r in conn.execute("PRAGMA table_info(fx_customers)")}
    if "delivery_city" not in cc:  # leveransadress från kundkortet styr ort/adress (Mattias 2026-12-04); fakturaadressen sparas separat
        for col in ("invoice_address", "invoice_zip", "invoice_city", "delivery_address", "delivery_zip", "delivery_city"):
            conn.execute(f"ALTER TABLE fx_customers ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
        conn.execute("UPDATE fx_customers SET invoice_address=address, invoice_zip=zip, invoice_city=city")
        for nr, det in conn.execute("SELECT customer_number, detail FROM fx_customers WHERE detail IS NOT NULL").fetchall():
            _apply_delivery(conn, nr, det)
    if "our_ref" not in {r[1] for r in conn.execute("PRAGMA table_info(fx_orders)")}:
        conn.execute("ALTER TABLE fx_orders ADD COLUMN our_ref TEXT")  # Vår referens = säljaren (NULL = inte hämtad än)
    if "files_fetched" not in {r[1] for r in conn.execute("PRAGMA table_info(fx_sinvoices)")}:
        conn.execute("ALTER TABLE fx_sinvoices ADD COLUMN files_fetched INTEGER NOT NULL DEFAULT 0")
    if "fx_factor" not in {r[1] for r in conn.execute("PRAGMA table_info(items)")}:
        # hur många lagerenheter en såld Fortnox-enhet motsvarar (t.ex. Fortnox kartong = 10 st i lagret)
        conn.execute("ALTER TABLE items ADD COLUMN fx_factor REAL NOT NULL DEFAULT 1")


def _get(key, default=""):
    return srv.get_setting("fx_" + key, default)


def _set(**kv):
    with srv.db_lock:
        for k, v in kv.items():
            srv.db().execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                             ("fx_" + k, "" if v is None else str(v)))
        srv.db().commit()


def connected():
    return bool(_get("tenant_id") or _get("refresh_token"))


# ---------------------------------------------------------------------------- HTTP
# Certifikat: Python kontrollerar alltid Fortnox certifikat mot datorns rotcertifikat. Saknas ett rotcertifikat i
# Windows (Windows hämtar dem först när en webbläsare behöver dem) får man CERTIFICATE_VERIFY_FAILED. Då görs ett
# andra försök mot Mozillas lista (paketet certifi, om det finns) eller en fil i PS_CA_FILE. Kontrollen stängs aldrig av.
_ca_ctx = [None]


def _is_cert_error(e):
    r = getattr(e, "reason", e)
    return isinstance(r, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(r)


def _fallback_ctx():
    cafile = os.environ.get("PS_CA_FILE", "")
    if not cafile:
        try:
            import certifi
            cafile = certifi.where()
        except Exception:
            return None
    if not os.path.isfile(cafile):
        return None
    return ssl.create_default_context(cafile=cafile)


def _urlopen(req, timeout):
    if _ca_ctx[0] is not None:
        return urllib.request.urlopen(req, timeout=timeout, context=_ca_ctx[0])
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError:
        raise
    except urllib.error.URLError as e:
        ctx = _fallback_ctx() if _is_cert_error(e) else None
        if ctx is None:
            raise
        r = urllib.request.urlopen(req, timeout=timeout, context=ctx)  # misslyckas även detta får anroparen felet
        _ca_ctx[0] = ctx
        print("Fortnox: datorns rotcertifikat räckte inte – använder certifikatlistan från certifi/PS_CA_FILE.")
        return r


def cert_help(e):
    """Felmeddelande på svenska när certifikatet inte kunde kontrolleras."""
    r = getattr(e, "reason", e)
    return ("Fortnox certifikat kunde inte kontrolleras på den här datorn, så anslutningen stoppades – inget hämtades eller skickades "
            f"({r}). Oftast beror det på datorn, inte på Fortnox: "
            "1) Öppna https://api.fortnox.se i Edge på datorn där appen körs (Windows hämtar då rotcertifikat som saknas) och tryck Hämta nu igen. "
            "2) Kontrollera att datorns datum och tid stämmer. "
            "3) Har ni antivirus eller brandvägg som granskar HTTPS-trafik behöver Fortnox undantas där. "
            f"[Python {platform.python_version()}, {ssl.OPENSSL_VERSION}, {sys.executable}]")


# ---------------------------------------------------------------------------- Nåbarhet
# Mattias 2026-12-07: tydlig varning i Portalen och på skärmarna när Fortnox inte nås – sedan när, och hur gamla
# siffrorna är. Varje anrop som går ut på nätet registreras här: svarar Fortnox (även med 4xx) nås Fortnox; nätverksfel,
# certifikatfel och 5xx (driftstörning hos Fortnox) räknas som "nås inte". Utvecklingsmiljöns spärrar räknas inte.
# Läget sparas i settings (fx_down_since, fx_down_count, fx_down_reason, fx_data_ok) så att det överlever en omstart.
# Ingen extra trafik till Fortnox – bara det som redan hämtas.
DOWN_MIN_FAILS = 2      # varning först efter två misslyckade försök i rad …
DOWN_GRACE_MIN = 10     # … eller när det första misslyckade försöket är minst så här många minuter gammalt
_reach = {"loaded": False, "down_since": "", "count": 0, "reason": "", "data_ok": "", "saved": 0.0}
_reach_lock = threading.Lock()


def _reach_load():
    if _reach["loaded"] or srv is None:
        return
    _reach.update(loaded=True, down_since=_get("down_since"), count=int(_get("down_count", "0") or 0),
                  reason=_get("down_reason"), data_ok=_get("data_ok"))


def _reach_save(**kv):
    if srv is None:
        return
    try:
        _set(**kv)
    except Exception as e:  # pragma: no cover – status får aldrig stoppa själva hämtningen
        print("Fortnox: kunde inte spara nåbarhet:", e)


def _reach_answered(data=False):
    """Fortnox svarade. data=True när svaret innehöll data (200 på ett GET) – då uppdateras 'siffrorna är från'."""
    with _reach_lock:
        _reach_load()
        now = srv.now() if srv is not None else time.strftime("%Y-%m-%dT%H:%M:%S")
        was = _reach["down_since"]
        kv = {}
        if was or _reach["count"]:
            kv.update(down_since="", down_count="0", down_reason="")
            _reach.update(down_since="", count=0, reason="")
        if data:
            _reach["data_ok"] = now
            if kv or time.time() - _reach["saved"] > 60:  # sparas högst en gång i minuten under en hämtning
                kv["data_ok"] = now
                _reach["saved"] = time.time()
        if kv:
            _reach_save(**kv)
        if was:
            print(f"Fortnox: nås igen (nåddes inte sedan {was.replace('T', ' ')[:16]}).")


def _reach_failed(reason):
    with _reach_lock:
        _reach_load()
        now = srv.now() if srv is not None else time.strftime("%Y-%m-%dT%H:%M:%S")
        first = not _reach["down_since"]
        _reach.update(down_since=_reach["down_since"] or now, count=_reach["count"] + 1, reason=str(reason)[:300])
        _reach_save(down_since=_reach["down_since"], down_count=str(_reach["count"]), down_reason=_reach["reason"])
        if first:
            print(f"Fortnox: nås inte ({str(reason)[:160]}). Portalen visar en varning om det håller i sig.")


def _minutes_since(ts):
    try:
        return (datetime.now() - datetime.fromisoformat(str(ts).replace(" ", "T")[:19])).total_seconds() / 60
    except Exception:
        return None


def health():
    """Läget för varningen (bara läsning, inga anrop till Fortnox). down=True när Fortnox inte nåtts sedan down_since
    och det hållit i sig (DOWN_MIN_FAILS försök eller DOWN_GRACE_MIN minuter). data_at = senaste gången data hämtades."""
    with _reach_lock:
        _reach_load()
        since, cnt, reason, data_ok = _reach["down_since"], _reach["count"], _reach["reason"], _reach["data_ok"]
    if srv is not None:
        data_ok = data_ok or _get("ord_last_sync") or ""  # äldre installation: ingen data_ok sparad än
    mins = _minutes_since(since) if since else None
    down = bool(since) and connected() and (cnt >= DOWN_MIN_FAILS or (mins is not None and mins >= DOWN_GRACE_MIN))
    age = _minutes_since(data_ok) if data_ok else None
    if "certifikat" in reason:
        kind = "Certifikatet kunde inte kontrolleras på datorn där Portalen körs"
    elif "Fortnox svarade 5" in reason or "svarar inte just nu" in reason:
        kind = "Fortnox har driftstörning eller svarar inte"
    else:
        kind = "Ingen kontakt med Fortnox (internet eller Fortnox nere)"
    return {"down": down, "since": since if down else "", "attempts": cnt if down else 0, "kind": kind if down else "",
            "data_at": data_ok, "data_age_min": None if age is None else int(age)}


def age_text(minutes):
    """'45 min' / '3 tim' / '2 dygn' – hur gamla siffrorna är."""
    if minutes is None:
        return "okänd ålder"
    if minutes < 90:
        return f"{max(0, int(minutes))} min"
    if minutes < 48 * 60:
        return f"{int(round(minutes / 60))} tim"
    return f"{int(minutes // 1440)} dygn"


def down_text(hl):
    """En rad på svenska för statusrad och skärmar, eller '' när Fortnox nås."""
    if not hl or not hl.get("down"):
        return ""
    since = str(hl["since"]).replace("T", " ")[:16]
    if since[:10] == time.strftime("%Y-%m-%d"):
        since = "kl " + since[11:]
    data = str(hl.get("data_at") or "").replace("T", " ")[:16]
    tail = f"siffrorna är från {data} ({age_text(hl.get('data_age_min'))} gamla)" if data else "inga siffror är hämtade än"
    return f"Fortnox nås inte sedan {since} – {tail}. Portalen visar det som senast hämtades."


_guard = {"auth": None, "ok": False, "why": ""}


def _norm_orgnr(v):
    return "".join(ch for ch in str(v or "") if ch.isdigit())[-10:]


def test_company_check(db, orgnr, name):
    """Testkopian: får kopplingen gälla det här företaget? Returnerar (ok, varför).
    Petterssons riktiga databas (env.FORBIDDEN_DB) stoppas alltid. Ett företag med Petterssons namn eller org.nr – t.ex.
    Mattias övningsföretag "ORDER - PETTERSSONS CHARKUTERI I BODEN AB" – släpps bara igenom när en administratör har godkänt
    just den databasen (fx_test_db); förslaget sparas som fx_test_db_candidate."""
    import env
    db, orgnr, name = str(db or "").strip(), _norm_orgnr(orgnr), str(name or "")
    if not db and not orgnr:
        return False, "Företaget i Fortnox kunde inte kontrolleras (behörigheten Företagsinformation behövs)"
    if db in env.FORBIDDEN_DB:
        return False, f"Kopplingen gäller Petterssons riktiga Fortnox ({name or 'databas ' + db}) – testkopian skriver aldrig dit"
    if db and db == str(_get("test_db") or ""):
        return True, ""
    if orgnr in env.FORBIDDEN_ORGNR or env.FORBIDDEN_NAME in name.lower():
        if db:
            _set(test_db_candidate=db, test_db_candidate_name=name)
            return False, (f"{name or 'Företaget'} (databas {db}) liknar Petterssons riktiga företag. Är det ditt övningsföretag: "
                           "gå till Fortnox → Anslutning, tryck Godkänn som övningsföretag och koppla igen")
        return False, f"{name or 'Företaget'} liknar Petterssons riktiga företag och databasnumret saknas"
    return True, ""


def _guard_test_company(headers):
    """Testkopian (PS_FORTNOX_TEST): kontrollera före VARJE skrivning att kopplingen gäller övningsföretaget och inte
    Petterssons Charkuteri. Svaret sparas per åtkomstnyckel; en ny nyckel kontrolleras på nytt. Går det inte att
    kontrollera stoppas skrivningen."""
    auth = headers.get("Authorization") or ""
    if _guard["auth"] != auth or not auth:
        _guard.update(auth=auth, ok=False, why="Företaget i Fortnox kunde inte kontrolleras")
        try:
            st, info = _http("GET", API_BASE + "/companyinformation", headers={"Authorization": auth, "Accept": "application/json"})
            ci = (info or {}).get("CompanyInformation") or {} if st == 200 else {}
            ok, why = test_company_check(ci.get("DatabaseNumber"), ci.get("OrganizationNumber"), ci.get("CompanyName"))
            _guard.update(ok=ok, why=why)
        except FortnoxError as e:
            _guard["why"] = "Företaget i Fortnox kunde inte kontrolleras: " + str(e)
    if not _guard["ok"]:
        raise FortnoxError("Testkopian: skrivningen stoppades. " + _guard["why"] + ".")


def _http(method, url, headers=None, data=None, timeout=30):
    import env
    if env.is_dev():  # utvecklingsmiljön: aldrig skriva till Fortnox; läsa bara om det uttryckligen tillåtits
        if not env.fortnox_read_allowed():
            raise FortnoxError("Utvecklingsmiljö: Fortnox-anrop är avstängda (sätt PS_FORTNOX_READ=1 för att läsa).")
        is_token = url.startswith(AUTH_BASE)
        if method.upper() != "GET" and not is_token:
            if not env.fortnox_test_company():
                raise FortnoxError("Utvecklingsmiljö: skrivning till Fortnox är spärrad – inga ordrar eller ändringar skickas.")
            _guard_test_company(headers or {})
    body = None
    if data is not None:
        body = urllib.parse.urlencode(data).encode() if isinstance(data, dict) else data
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with _urlopen(req, timeout) as r:
            raw = r.read()
            out = r.status, (json.loads(raw) if raw else {})
        _reach_answered(data=method.upper() == "GET" and out[0] == 200)
        return out
    except urllib.error.HTTPError as e:
        raw = e.read()
        if e.code >= 500:
            _reach_failed(f"Fortnox svarade {e.code}")
        else:
            _reach_answered()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"error": raw.decode("utf-8", "replace")[:300]}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        if _is_cert_error(e):
            _reach_failed("certifikat")
            raise FortnoxError(cert_help(e))
        _reach_failed(f"Kunde inte nå Fortnox ({getattr(e, 'reason', e)})")
        raise FortnoxError(f"Kunde inte nå Fortnox ({getattr(e, 'reason', e)}). Kontrollera att servern har internetåtkomst.")


def _basic():
    cid, sec = _get("client_id"), _get("client_secret")
    if not cid or not sec:
        raise FortnoxError("Client ID och Client Secret saknas. Fyll i dem under Fortnox → Anslutning.")
    return "Basic " + base64.b64encode(f"{cid}:{sec}".encode()).decode()


def _err(d):
    if isinstance(d, dict):
        e = d.get("ErrorInformation") or {}
        return d.get("error_description") or d.get("message") or e.get("message") or e.get("Message") or d.get("error") or str(d)[:200]
    return str(d)[:200]


def _jwt_claim(token, claim):
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        return json.loads(base64.urlsafe_b64decode(part)).get(claim)
    except Exception:
        return None


# ---------------------------------------------------------------------------- OAuth
def auth_url(user_id, redirect_uri):
    if not _get("client_id"):
        raise FortnoxError("Fyll i Client ID och Client Secret först.")
    st = secrets.token_urlsafe(24)
    _states[st] = (user_id, redirect_uri, time.time() + 900)
    q = {"client_id": _get("client_id"), "redirect_uri": redirect_uri, "scope": " ".join(scopes()), "state": st,
         "access_type": "offline", "response_type": "code", "account_type": "service"}
    return f"{AUTH_BASE}/auth?" + urllib.parse.urlencode(q)


def handle_callback(params):
    """Anropas när Fortnox skickar tillbaka webbläsaren. Returnerar (ok, meddelande)."""
    st = params.get("state", "")
    entry = _states.pop(st, None)
    if not entry or entry[2] < time.time():
        return False, "Kopplingen hann gå ut eller startades inte härifrån. Försök igen."
    if params.get("error"):
        if params.get("error") == "invalid_scope":
            new = [SCOPE_NAMES.get(x, x) for x in new_scopes()]
            _set(scope_fail=srv.now())  # visas som ruta på Anslutning tills det är löst – ett meddelande som försvinner räcker inte
            hint = (f"Troligen gäller det: {', '.join(new)} (valdes efter senaste lyckade kopplingen). " if new else "")
            still = " Den nuvarande kopplingen till Fortnox fungerar som förut." if connected() else ""
            return False, ("Fortnox godkände inte alla behörigheter som är valda. " + hint +
                           "Antingen lägger du till samma behörighet på integrationen i Fortnox Developer Portal (Mina appar → appen → Behörigheter), "
                           "eller bockar ur den under Fortnox → Anslutning och kopplar igen. Ingen data har försvunnit." + still)
        return False, "Fortnox: " + (params.get("error_description") or params.get("error"))
    code = params.get("code")
    if not code:
        return False, "Fortnox skickade ingen kod."
    status, d = _http("POST", AUTH_BASE + "/token",
                      headers={"Authorization": _basic(), "Content-Type": "application/x-www-form-urlencoded"},
                      data={"grant_type": "authorization_code", "code": code, "redirect_uri": entry[1]})
    if status != 200 or "access_token" not in d:
        return False, "Fortnox nekade kopplingen: " + _err(d)
    access = d["access_token"]
    _token.update(value=access, exp=time.time() + int(d.get("expires_in", 3600)) - 60)
    tenant = _jwt_claim(access, "tenantId")
    company, orgnr, dbnr = "", "", ""
    try:
        if "companyinformation" not in scopes():
            raise FortnoxError("ej vald")
        s2, info = _http("GET", API_BASE + "/companyinformation",
                         headers={"Authorization": "Bearer " + access, "Accept": "application/json"})
        if s2 == 200:
            ci = info.get("CompanyInformation", {})
            company = ci.get("CompanyName", "")
            tenant = tenant or ci.get("DatabaseNumber")
            orgnr = _norm_orgnr(ci.get("OrganizationNumber"))
            dbnr = str(ci.get("DatabaseNumber") or "")
    except FortnoxError:
        pass
    import env
    if env.fortnox_test_company():
        # testkopian får bara kopplas till övningsföretaget – aldrig Petterssons riktiga Fortnox (inte ens för läsning)
        ok_co, why = test_company_check(dbnr or tenant, orgnr, company)
        if not ok_co:
            _token.update(value=None, exp=0)
            return False, "Testkopian får bara kopplas till övningsföretaget i Fortnox. " + why + "."
    _set(tenant_id=tenant or "", refresh_token=d.get("refresh_token", ""), company=company,
         connected_at=srv.now(), connected_by=entry[0], last_error="", scopes_ok=" ".join(scopes()), scope_fail="")
    return True, f"Kopplad till Fortnox{(' (' + company + ')') if company else ''}."


def disconnect():
    _token.update(value=None, exp=0)
    _set(tenant_id="", refresh_token="", company="", connected_at="")


def access_token():
    if _token["value"] and _token["exp"] > time.time():
        return _token["value"]
    tenant = _get("tenant_id")
    last = "Inte kopplad till Fortnox."
    if tenant:  # servicekonto: client credentials, ingen refresh token behövs
        status, d = _http("POST", AUTH_BASE + "/token",
                          headers={"Authorization": _basic(), "TenantId": str(tenant),
                                   "Content-Type": "application/x-www-form-urlencoded"},
                          data={"grant_type": "client_credentials"})
        if status == 200 and "access_token" in d:
            _token.update(value=d["access_token"], exp=time.time() + int(d.get("expires_in", 3600)) - 60)
            return _token["value"]
        last = _err(d)
    rt = _get("refresh_token")
    if rt:  # reserv: refresh token (byts ut vid varje användning)
        status, d = _http("POST", AUTH_BASE + "/token",
                          headers={"Authorization": _basic(), "Content-Type": "application/x-www-form-urlencoded"},
                          data={"grant_type": "refresh_token", "refresh_token": rt})
        if status == 200 and "access_token" in d:
            _set(refresh_token=d.get("refresh_token", rt))
            _token.update(value=d["access_token"], exp=time.time() + int(d.get("expires_in", 3600)) - 60)
            return _token["value"]
        last = _err(d)
    raise FortnoxError("Kunde inte logga in mot Fortnox: " + last + ". Koppla om under Fortnox → Anslutning.")


_last_call = [0.0]
_rl_lock = threading.Lock()


def _ratelimit():
    """Fortnox tillåter ca 25 anrop per 5 sekunder. Starttiderna sprids ut (gäller även när flera trådar hämtar)."""
    with _rl_lock:
        wait = 0.21 - (time.time() - _last_call[0])
        if wait > 0:
            time.sleep(wait)
        _last_call[0] = time.time()


def api_get(path, params=None):
    url = API_BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    for attempt in range(4):
        _ratelimit()
        status, d = _http("GET", url, headers={"Authorization": "Bearer " + access_token(), "Accept": "application/json"})
        if status == 429:  # Fortnox begränsar antalet anrop – vänta och försök igen
            time.sleep(5)
            continue
        if status == 401 and attempt == 0:
            _token.update(value=None, exp=0)
            continue
        if status != 200:
            raise FortnoxError(f"Fortnox svarade {status}: {_err(d)}")
        return d
    raise FortnoxError("Fortnox svarar inte just nu (för många anrop). Försök igen om en stund.")


WRITE_OFF_MSG = "Skrivning till Fortnox är avstängd tills Portalen är i drift för order (beslut av Mattias 2026-12-08) – lägg in ordern i Fortnox för hand"


def order_write_enabled():
    """Får Portalen skriva till Fortnox? Bara i produktion OCH när inställningen fortnox_order_write = 1.
    Inställningen finns inte i gränssnittet: den slås på genom ett beslut när orderskrivningen tas i drift (Mattias 2026-12-08:
    "Knappen för att skriva till fortnox ska inte användas i produktion förrän vi är i drift")."""
    try:
        import env
        if not env.fortnox_write_allowed():
            return False
        if env.fortnox_test_company():   # testkopian mot övningsföretaget: alltid på, skyddet ligger i _guard_test_company
            return True
        return srv is not None and str(srv.get_setting("fortnox_order_write", "") or "").strip() == "1"
    except Exception:
        return False


def api_post(path, body):
    """POST med JSON, t.ex. ny kundorder: api_post("/orders", {"Order": {...}}). Spärrad tills orderskrivningen är beslutad."""
    if not order_write_enabled():
        raise FortnoxError(WRITE_OFF_MSG)
    url = API_BASE + path
    data = json.dumps(body).encode("utf-8")
    for attempt in range(3):
        _ratelimit()
        status, d = _http("POST", url, headers={"Authorization": "Bearer " + access_token(), "Accept": "application/json",
                                                "Content-Type": "application/json"}, data=data)
        if status == 429:
            time.sleep(5)
            continue
        if status == 401 and attempt == 0:
            _token.update(value=None, exp=0)
            continue
        if status not in (200, 201):
            raise FortnoxError(f"Fortnox svarade {status}: {_err(d)}")
        return d
    raise FortnoxError("Fortnox svarar inte just nu. Försök igen om en stund.")


def api_get_raw(path):
    """Hämtar en fil (t.ex. från arkivet). Returnerar (bytes, content-type)."""
    url = API_BASE + path
    for attempt in range(4):
        _ratelimit()
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + access_token(), "Accept": "*/*"})
        try:
            with _urlopen(req, 60) as r:
                return r.read(), r.headers.get("Content-Type") or ""
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(5)
                continue
            if e.code == 401 and attempt == 0:
                _token.update(value=None, exp=0)
                continue
            raw = e.read()
            try:
                msg = _err(json.loads(raw))
            except ValueError:
                msg = raw.decode("utf-8", "replace")[:200]
            raise FortnoxError(f"Fortnox svarade {e.code}: {msg}")
        except (urllib.error.URLError, OSError) as e:
            if _is_cert_error(e):
                raise FortnoxError(cert_help(e))
            raise FortnoxError(f"Kunde inte nå Fortnox: {e}")
    raise FortnoxError("Fortnox svarar inte just nu (för många anrop). Försök igen om en stund.")


def files_dir():
    d = os.path.join(os.path.dirname(os.path.abspath(srv.DB_PATH)), "fortnox_filer")
    os.makedirs(d, exist_ok=True)
    return d


def _file_path(file_id):
    safe = "".join(ch for ch in file_id if ch.isalnum() or ch in "-_")
    return os.path.join(files_dir(), safe + ".bin")


def _sniff(data, ctype=""):
    if data[:4] == b"%PDF":
        return "application/pdf"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "image/tiff"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    ctype = (ctype or "").split(";")[0].strip()
    return ctype if ctype and ctype != "application/octet-stream" else "application/octet-stream"


def _fetch_file_list(gn):
    """Vilka bilagor hör till leverantörsfakturan (behörigheten Filkoppling)."""
    d = api_get("/supplierinvoicefileconnections", {"supplierinvoicenumber": gn})
    conns = d.get("SupplierInvoiceFileConnections") or d.get("SupplierInvoiceFileConnection") or []
    if isinstance(conns, dict):
        conns = [conns]
    with srv.db_lock:
        c = srv.db()
        keep = set()
        for f in conns:
            fid = str(f.get("FileId") or "").strip()
            if not fid or str(f.get("SupplierInvoiceNumber") or gn) != str(gn):
                continue
            keep.add(fid)
            c.execute("INSERT INTO fx_sinvoice_files(given_number,file_id,name) VALUES(?,?,?) "
                      "ON CONFLICT(given_number,file_id) DO UPDATE SET name=excluded.name",
                      (gn, fid, f.get("Name") or f.get("FileName") or ""))
        for r in c.execute("SELECT file_id FROM fx_sinvoice_files WHERE given_number=?", (gn,)).fetchall():
            if r[0] not in keep:
                c.execute("DELETE FROM fx_sinvoice_files WHERE given_number=? AND file_id=?", (gn, r[0]))
        c.execute("UPDATE fx_sinvoices SET files_fetched=1 WHERE given_number=?", (gn,))
        c.commit()


def _download_file(file_id):
    """Hämtar själva filen från arkivet (behörigheten Arkivplats) och sparar den lokalt."""
    data, ctype = api_get_raw(f"/archive/{urllib.parse.quote(file_id)}")
    ctype = _sniff(data, ctype)
    path = _file_path(file_id)
    with open(path + ".tmp", "wb") as fh:
        fh.write(data)
    os.replace(path + ".tmp", path)
    with srv.db_lock:
        srv.db().execute("UPDATE fx_sinvoice_files SET ctype=?, size=?, cached=1 WHERE file_id=?", (ctype, len(data), file_id))
        srv.db().commit()
    return data, ctype


def _sync_invoice_files():
    """Bilagor till leverantörsfakturorna: först vilka filer som finns, sedan själva filerna."""
    sc = scopes()
    if "connectfile" not in sc:
        return 0
    with srv.db_lock:
        todo = [r[0] for r in srv.db().execute(
            "SELECT given_number FROM fx_sinvoices WHERE files_fetched=0 AND cancelled=0 ORDER BY invoice_date DESC")]
    for i, gn in enumerate(todo, 1):
        _progress["text"] = f"Kollar fakturabilder {i} av {len(todo)}…"
        _fetch_file_list(gn)
    n = 0
    if "archive" in sc:
        with srv.db_lock:
            files = [r[0] for r in srv.db().execute(
                "SELECT DISTINCT f.file_id FROM fx_sinvoice_files f JOIN fx_sinvoices i ON i.given_number=f.given_number "
                "WHERE f.cached=0 ORDER BY i.invoice_date DESC")]
        for i, fid in enumerate(files, 1):
            _progress["text"] = f"Hämtar fakturabilder {i} av {len(files)}…"
            try:
                _download_file(fid)
                n += 1
            except FortnoxError as e:
                if "404" in str(e):
                    continue
                raise
    return n


# ---------------------------------------------------------------------------- hämtning
def _num(v):
    if v in (None, ""):
        return None
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        return None


def _pages(path, key, params):
    out, page, pages = [], 1, 1
    while page <= pages:
        d = api_get(path, dict(params, limit=500, page=page))
        pages = int((d.get("MetaInformation") or {}).get("@TotalPages", 1) or 1)
        out += d.get(key) or []
        page += 1
    return out


def _bool(v):
    return 1 if v in (True, "true", "True", 1, "1") else 0


ARTICLE_DETAILS_PER_RUN = 800


def _sync_articles():
    rows = _pages("/articles", "Articles", {"filter": "active"})
    ts = srv.now()
    with srv.db_lock:
        c = srv.db()
        seen = set()
        for a in rows:
            nr = str(a.get("ArticleNumber") or "").strip()
            if not nr:
                continue
            seen.add(nr)
            c.execute("INSERT INTO fx_articles(article_number,description,unit,purchase_price,sales_price,quantity_in_stock,"
                      "ean,active,raw,fetched_at) VALUES(?,?,?,?,?,?,?,1,?,?) ON CONFLICT(article_number) DO UPDATE SET "
                      "description=excluded.description, unit=excluded.unit, purchase_price=excluded.purchase_price, "
                      "sales_price=excluded.sales_price, quantity_in_stock=excluded.quantity_in_stock, ean=excluded.ean, "
                      "active=1, raw=excluded.raw, fetched_at=excluded.fetched_at",
                      (nr, a.get("Description") or "", a.get("Unit") or "", _num(a.get("PurchasePrice")),
                       _num(a.get("SalesPrice")), _num(a.get("QuantityInStock")), a.get("EAN") or "",
                       json.dumps(a, ensure_ascii=False), ts))
        # artiklar som inte längre är aktiva i Fortnox markeras som inaktiva (kopplingar behålls)
        if seen:
            c.execute(f"UPDATE fx_articles SET active=0 WHERE article_number NOT IN ({','.join('?' * len(seen))})", list(seen))
        c.commit()
        # hela artikelkortet (anteckning med produktkategori, vikt …) – listan ovan innehåller bara grunduppgifterna.
        # Nya artiklar och de som inte hämtats på 30 dagar, högst ARTICLE_DETAILS_PER_RUN per hämtning. Bara läsning.
        old = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 30 * 86400))
        todo = [r[0] for r in c.execute("SELECT article_number FROM fx_articles WHERE active=1 AND (detail IS NULL OR detail_at < ?) "
                                        "ORDER BY detail IS NOT NULL, detail_at", (old,))][:ARTICLE_DETAILS_PER_RUN]
    for i, nr in enumerate(todo):
        _progress["text"] = f"Hämtar artikelkort {i + 1} av {len(todo)}…"
        try:
            d = api_get(f"/articles/{urllib.parse.quote(nr, safe='')}").get("Article") or {}
        except Exception:
            continue
        if d:
            with srv.db_lock:
                srv.db().execute("UPDATE fx_articles SET detail=?, detail_at=? WHERE article_number=?", (json.dumps(d, ensure_ascii=False), srv.now(), nr))
                srv.db().commit()
    return len(seen)


def _apply_delivery(c, nr, detail_json):
    """Leveransadressen på kundkortet styr kundens ort, adress och postnummer i hela appen.
    Saknas leveransadress används fakturaadressen (som alltid finns kvar i invoice_*)."""
    try:
        d = json.loads(detail_json or "{}")
    except ValueError:
        return
    city = (d.get("DeliveryCity") or "").strip()
    addr = (d.get("DeliveryAddress1") or "").strip()
    zp = (d.get("DeliveryZipCode") or "").strip()
    if d.get("City") is not None:
        c.execute("UPDATE fx_customers SET invoice_address=?, invoice_zip=?, invoice_city=? WHERE customer_number=?",
                  ((d.get("Address1") or "").strip(), (d.get("ZipCode") or "").strip(), (d.get("City") or "").strip(), nr))
    if city:
        c.execute("UPDATE fx_customers SET delivery_address=?, delivery_zip=?, delivery_city=?, address=?, zip=?, city=? WHERE customer_number=?",
                  (addr, zp, city, addr, zp, city, nr))
    else:
        c.execute("UPDATE fx_customers SET delivery_address='', delivery_zip='', delivery_city='', address=invoice_address, zip=invoice_zip, "
                  "city=invoice_city WHERE customer_number=?", (nr,))


def _sync_customers():
    rows = _pages("/customers", "Customers", {})
    ts = srv.now()
    with srv.db_lock:
        c = srv.db()
        for a in rows:
            nr = str(a.get("CustomerNumber") or "").strip()
            if not nr:
                continue
            c.execute("INSERT INTO fx_customers(customer_number,name,org_number,address,zip,city,phone,email,active,raw,fetched_at) "
                      "VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(customer_number) DO UPDATE SET name=excluded.name, "
                      "org_number=excluded.org_number, "
                      "address=CASE WHEN fx_customers.delivery_city<>'' THEN fx_customers.delivery_address ELSE excluded.address END, "
                      "zip=CASE WHEN fx_customers.delivery_city<>'' THEN fx_customers.delivery_zip ELSE excluded.zip END, "
                      "city=CASE WHEN fx_customers.delivery_city<>'' THEN fx_customers.delivery_city ELSE excluded.city END, "
                      "invoice_address=excluded.address, invoice_zip=excluded.zip, invoice_city=excluded.city, "
                      "phone=excluded.phone, email=excluded.email, active=excluded.active, raw=excluded.raw, fetched_at=excluded.fetched_at",
                      (nr, a.get("Name") or "", a.get("OrganisationNumber") or "", a.get("Address1") or "", a.get("ZipCode") or "",
                       a.get("City") or "", a.get("Phone") or a.get("Phone1") or "", a.get("Email") or "",
                       0 if a.get("Active") in (False, "false") else 1, json.dumps(a, ensure_ascii=False), ts))
            c.execute("UPDATE fx_customers SET invoice_address=?, invoice_zip=?, invoice_city=? WHERE customer_number=?",
                      (a.get("Address1") or "", a.get("ZipCode") or "", a.get("City") or "", nr))
        c.commit()
        # hela kundkortet (prislista, referenser, leveransadress, villkor …) – nya kunder och de som inte hämtats på en vecka
        old = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 7 * 86400))
        todo = [r[0] for r in c.execute("SELECT customer_number FROM fx_customers WHERE detail IS NULL OR detail_at < ? "
                                        "ORDER BY detail IS NOT NULL, detail_at", (old,))][:400]
    for i, nr in enumerate(todo):
        _progress["text"] = f"Hämtar kundkort {i + 1} av {len(todo)}…"
        try:
            d = api_get(f"/customers/{urllib.parse.quote(nr)}").get("Customer") or {}
        except Exception:
            continue
        with srv.db_lock:
            dj = json.dumps(d, ensure_ascii=False)
            srv.db().execute("UPDATE fx_customers SET detail=?, detail_at=?, price_list=? WHERE customer_number=?",
                             (dj, srv.now(), d.get("PriceList") or "", nr))
            _apply_delivery(srv.db(), nr, dj)
            srv.db().commit()
    return len(rows)


CINV_FROM = "2010-01-01"  # första hämtningen av kundfakturor: så långt bakåt Fortnox har


def _sign(credit, v):
    """Kreditfakturor räknas negativt (oavsett hur Fortnox skickar tecknet)."""
    if v is None:
        return None
    return -abs(v) if credit else v


def _sync_cust_invoices():
    """Kundfakturor inkl. kreditfakturor: huvuden inkrementellt (första gången så långt bakåt som möjligt),
    sedan hela fakturan med rader för nya/ändrade fakturor – i omgångar som fortsätter automatiskt."""
    last = _get("cinv_last_sync")
    params = {"lastmodified": last[:16]} if last else {"fromdate": CINV_FROM}
    started = srv.now()
    heads = _pages("/invoices", "Invoices", params)
    with srv.db_lock:
        c = srv.db()
        for a in heads:
            doc = str(a.get("DocumentNumber") or "").strip()
            if not doc:
                continue
            c.execute("INSERT INTO fx_cinvoices(doc,customer_number,customer_name,invoice_date,due_date,total,cancelled,booked,currency,rate,rows_fetched,fetched_at) "
                      "VALUES(?,?,?,?,?,?,?,?,?,?,0,?) ON CONFLICT(doc) DO UPDATE SET customer_number=excluded.customer_number, customer_name=excluded.customer_name, "
                      "invoice_date=excluded.invoice_date, due_date=excluded.due_date, cancelled=excluded.cancelled, booked=excluded.booked, "
                      "currency=excluded.currency, rate=excluded.rate, fetched_at=excluded.fetched_at, "
                      "rows_fetched=CASE WHEN fx_cinvoices.total IS NOT excluded.total OR fx_cinvoices.cancelled<>excluded.cancelled THEN 0 ELSE fx_cinvoices.rows_fetched END, "
                      "total=excluded.total",
                      (doc, str(a.get("CustomerNumber") or ""), a.get("CustomerName") or "", a.get("InvoiceDate") or "", a.get("DueDate") or "",
                       _num(a.get("Total")), _bool(a.get("Cancelled")), _bool(a.get("Booked")), a.get("Currency") or "SEK",
                       _num(a.get("CurrencyRate")) or 1, started))
        c.commit()
        todo = [r[0] for r in c.execute("SELECT doc FROM fx_cinvoices WHERE rows_fetched=0 AND cancelled=0 ORDER BY invoice_date DESC")]
        c.execute("UPDATE fx_cinvoices SET rows_fetched=1 WHERE rows_fetched=0 AND cancelled=1")
        c.commit()
    total_todo = len(todo)
    todo = todo[:ROWS_PER_RUN]
    done, t0 = [0], time.time()

    def fetch_one(doc):
        inv = api_get(f"/invoices/{urllib.parse.quote(doc)}").get("Invoice") or {}
        done[0] += 1
        left = (time.time() - t0) / done[0] * (len(todo) - done[0])
        _progress["text"] = f"Hämtar kundfakturor {done[0]} av {total_todo}" + (f" – ca {round(left / 60)} min kvar" if left > 90 else "") + "…"
        return doc, inv

    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        for doc, inv in ex.map(fetch_one, todo):
            _store_cust_invoice(doc, inv)
    _set(cinv_rows_left=str(total_todo - len(todo)) if total_todo > len(todo) else "", cinv_last_sync=started)
    return len(heads)


def _store_cust_invoice(doc, inv):
    cr = _bool(inv.get("Credit"))
    rate = _num(inv.get("CurrencyRate")) or 1
    with srv.db_lock:
        c = srv.db()
        c.execute("UPDATE fx_cinvoices SET customer_number=?, customer_name=?, invoice_date=?, total=?, net=?, vat=?, freight=?, admin_fee=?, roundoff=?, "
                  "credit=?, credit_ref=?, cancelled=?, booked=?, currency=?, rate=?, our_ref=?, your_ref=?, order_ref=?, invoice_type=?, raw=?, rows_fetched=1 WHERE doc=?",
                  (str(inv.get("CustomerNumber") or ""), inv.get("CustomerName") or "", inv.get("InvoiceDate") or "",
                   _sign(cr, _num(inv.get("Total"))), _sign(cr, _num(inv.get("Net"))), _sign(cr, _num(inv.get("TotalVAT"))),
                   _sign(cr, _num(inv.get("Freight"))), _sign(cr, _num(inv.get("AdministrationFee"))), _num(inv.get("RoundOff")),
                   cr, str(inv.get("CreditInvoiceReference") or ""), _bool(inv.get("Cancelled")), _bool(inv.get("Booked")),
                   inv.get("Currency") or "SEK", rate, str(inv.get("OurReference") or "").strip(), str(inv.get("YourReference") or "").strip(),
                   str(inv.get("OrderReference") or ""), inv.get("InvoiceType") or "", json.dumps(inv, ensure_ascii=False), doc))
        c.execute("DELETE FROM fx_cinvoice_rows WHERE doc=?", (doc,))
        for r in inv.get("InvoiceRows") or []:
            c.execute("INSERT INTO fx_cinvoice_rows(doc,article_number,description,qty,price,total,discount,vat,unit,account,cost_center) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (doc, str(r.get("ArticleNumber") or "").strip(), r.get("Description") or "", _sign(cr, _num(r.get("DeliveredQuantity"))),
                       _num(r.get("Price")), _sign(cr, _num(r.get("Total"))), _num(r.get("Discount")), _num(r.get("VAT")), r.get("Unit") or "",
                       str(r.get("AccountNumber") or ""), str(r.get("CostCenter") or "")))
        c.commit()


SCOPE_TEST = [("article", "Artikel", "/articles", {"limit": 1}), ("customer", "Kund", "/customers", {"limit": 1}),
              ("order", "Order", "/orders", {"limit": 1}), ("invoice", "Faktura", "/invoices", {"limit": 1}),
              ("price", "Pris", "/pricelists", {"limit": 1}), ("supplierinvoice", "Leverantörsfaktura", "/supplierinvoices", {"limit": 1}),
              ("bookkeeping", "Bokföring", "/accounts", {"limit": 1}), ("companyinformation", "Företagsinformation", "/companyinformation", None)]


def scope_test(h, u):
    """Provar varje behörighet med ett litet läsanrop och svarar ok/fel per behörighet (skriver inget)."""
    out = []
    chosen = scopes()
    for key, name, path, params in SCOPE_TEST:
        r = {"scope": key, "name": name, "selected": key in chosen}
        try:
            d = api_get(path, params)
            r["ok"] = True
            if key == "price":
                r["detail"] = f"{len(d.get('PriceLists') or [])} prislistor synliga"
            elif key == "invoice":
                r["detail"] = f"{(d.get('MetaInformation') or {}).get('@TotalResources', '?')} kundfakturor i Fortnox"
            elif key == "order":
                r["detail"] = f"{(d.get('MetaInformation') or {}).get('@TotalResources', '?')} ordrar"
        except FortnoxError as e:
            r["ok"] = False
            r["detail"] = str(e)[:200]
        except Exception as e:
            r["ok"] = False
            r["detail"] = "Fel: " + str(e)[:200]
        out.append(r)
    missing = [r["name"] for r in out if not r["ok"] and r["scope"] in ("invoice", "price", "order", "customer", "article")]
    h.send_json({"results": out, "missing": missing,
                 "advice": ("Kryssa i saknade behörigheter under Anslutning (samma som i Fortnox utvecklarportal) och tryck Koppla om – "
                            "Fortnox ger nya behörigheter först när integrationen godkänns på nytt.") if missing else "Alla behörigheter som behövs fungerar."})


def _sync_prices():
    """Alla prislistor och deras priser (kundernas ordinarie priser) – för rabattanalysen."""
    lists = _pages("/pricelists", "PriceLists", {})
    n = 0
    for pl in lists:
        code = str(pl.get("Code") or "").strip()
        if not code:
            continue
        _progress["text"] = f"Hämtar prislista {code}…"
        rows = _pages(f"/prices/sublist/{urllib.parse.quote(code)}", "Prices", {})
        with srv.db_lock:
            c = srv.db()
            c.execute("INSERT INTO fx_pricelists(code,description,raw) VALUES(?,?,?) ON CONFLICT(code) DO UPDATE SET "
                      "description=excluded.description, raw=excluded.raw", (code, pl.get("Description") or "", json.dumps(pl, ensure_ascii=False)))
            c.execute("DELETE FROM fx_prices WHERE price_list=?", (code,))
            for r in rows:
                art = str(r.get("ArticleNumber") or "").strip()
                if not art:
                    continue
                c.execute("INSERT OR REPLACE INTO fx_prices(price_list,article_number,from_qty,price,date,raw) VALUES(?,?,?,?,?,?)",
                          (code, art, _num(r.get("FromQuantity")) or 0, _num(r.get("Price")), r.get("Date") or "", json.dumps(r, ensure_ascii=False)))
                n += 1
            c.commit()
    return n


def _sync_supplier_invoices():
    """Hämtar fakturahuvuden (inkrementellt) och därefter raderna för nya/ändrade fakturor."""
    last = _get("inv_last_sync")
    if last:
        params = {"lastmodified": last[:16]}
    else:
        params = {"fromdate": time.strftime("%Y-%m-%d", time.localtime(time.time() - INVOICE_DAYS * 86400))}
    started = srv.now()
    heads = _pages("/supplierinvoices", "SupplierInvoices", params)
    with srv.db_lock:
        c = srv.db()
        for a in heads:
            gn = str(a.get("GivenNumber") or "").strip()
            if not gn:
                continue
            c.execute("INSERT INTO fx_sinvoices(given_number,supplier_number,supplier_name,invoice_number,invoice_date,due_date,"
                      "total,vat,balance,currency,booked,cancelled,raw,rows_fetched,fetched_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,?) "
                      "ON CONFLICT(given_number) DO UPDATE SET supplier_number=excluded.supplier_number, supplier_name=excluded.supplier_name, "
                      "invoice_number=excluded.invoice_number, invoice_date=excluded.invoice_date, due_date=excluded.due_date, "
                      "total=excluded.total, vat=excluded.vat, balance=excluded.balance, currency=excluded.currency, booked=excluded.booked, "
                      "cancelled=excluded.cancelled, raw=excluded.raw, rows_fetched=0, fetched_at=excluded.fetched_at",
                      (gn, str(a.get("SupplierNumber") or ""), a.get("SupplierName") or "", str(a.get("InvoiceNumber") or ""),
                       a.get("InvoiceDate") or "", a.get("DueDate") or "", _num(a.get("Total")), _num(a.get("VAT")),
                       _num(a.get("Balance")), a.get("Currency") or "SEK", _bool(a.get("Booked")),
                       _bool(a.get("Cancelled") or a.get("Cancel")), json.dumps(a, ensure_ascii=False), started))
        c.commit()
        todo = [r[0] for r in c.execute("SELECT given_number FROM fx_sinvoices WHERE rows_fetched=0 ORDER BY invoice_date DESC")]
    for i, gn in enumerate(todo, 1):
        _progress["text"] = f"Hämtar fakturarader {i} av {len(todo)}…"
        d = api_get(f"/supplierinvoices/{urllib.parse.quote(gn)}")
        inv = d.get("SupplierInvoice") or {}
        with srv.db_lock:
            c = srv.db()
            c.execute("DELETE FROM fx_sinvoice_rows WHERE given_number=?", (gn,))
            for r in inv.get("SupplierInvoiceRows") or []:
                c.execute("INSERT INTO fx_sinvoice_rows(given_number,article_number,description,quantity,price,total,unit,account) "
                          "VALUES(?,?,?,?,?,?,?,?)",
                          (gn, str(r.get("ArticleNumber") or "").strip(), r.get("ItemDescription") or r.get("Description") or "",
                           _num(r.get("Quantity")), _num(r.get("Price")), _num(r.get("Total")), r.get("Unit") or "",
                           str(r.get("Account") or "")))
            c.execute("UPDATE fx_sinvoices SET rows_fetched=1, files_fetched=0 WHERE given_number=?", (gn,))
            c.commit()
    _set(inv_last_sync=started)
    return len(heads)


# ---------------------------------------------------------------------------- kundordrar och försäljningsavdrag
SALES_RULES = {"klar": "Ordern är klarmarkerad (inte \"Ej klar\")",
               "faktura": "Ordern är fakturerad"}


def sales_on():
    return _get("sales_on") == "1"


def sales_from():
    return _get("sales_from") or default_sales_from()


def default_sales_from():
    """Dagen efter senaste inventeringen (antas vara räknad i slutet av dagen), annars idag."""
    with srv.db_lock:
        r = srv.db().execute("SELECT MAX(substr(ts,1,10)) FROM changes WHERE kind IN ('inventering','import')").fetchone()[0]
    if not r:
        return srv.today()
    t = time.mktime(time.strptime(r, "%Y-%m-%d")) + 36 * 3600
    return min(time.strftime("%Y-%m-%d", time.localtime(t)), srv.today())


def _order_done(o, rule):
    if o["cancelled"]:
        return False
    if rule == "lager":
        return (o["delivery_state"] or "").lower() == "delivery"
    if rule == "faktura":
        return (o["invoice_ref"] or "0") not in ("", "0")
    return not o["not_completed"]


def _sync_orders():
    """Hämtar kundordrar (inkrementellt) och raderna för nya/ändrade ordrar. Drar sedan av sålt från lagret."""
    last = _get("ord_last_sync")
    if last:
        params = {"lastmodified": last[:16]}
    else:
        t = time.mktime(time.strptime(sales_from(), "%Y-%m-%d")) - 60 * 86400  # ordrar läggs ofta före leveransdagen
        params = {"fromdate": time.strftime("%Y-%m-%d", time.localtime(t))}
    started = srv.now()
    heads = _pages("/orders", "Orders", params)
    hist = _get("ord_history_from")  # äldre ordrar för säljanalysen (hämtas en gång, bakåt till detta datum)
    if hist and _get("ord_history_done") != hist:
        with srv.db_lock:
            first = srv.db().execute("SELECT MIN(order_date) FROM fx_orders WHERE order_date<>''").fetchone()[0]
        if not first or hist < first:
            _progress["text"] = "Hämtar äldre ordrar för säljanalysen…"
            heads = heads + _pages("/orders", "Orders", {"fromdate": hist, **({"todate": first} if first else {})})
        _set(ord_history_done=hist)
    with srv.db_lock:
        c = srv.db()
        for a in heads:
            doc = str(a.get("DocumentNumber") or "").strip()
            if not doc:
                continue
            c.execute("INSERT INTO fx_orders(doc,customer_number,customer_name,order_date,delivery_date,cancelled,total,rows_fetched,fetched_at) "
                      "VALUES(?,?,?,?,?,?,?,0,?) ON CONFLICT(doc) DO UPDATE SET customer_number=excluded.customer_number, "
                      "customer_name=excluded.customer_name, order_date=excluded.order_date, delivery_date=excluded.delivery_date, "
                      "cancelled=excluded.cancelled, total=excluded.total, fetched_at=excluded.fetched_at, "
                      # ändrad order (eller inkrementell hämtning) -> hämta raderna igen; annars behålls redan hämtade rader,
                      # så att en avbruten hämtning fortsätter där den slutade
                      + ("rows_fetched=0" if "lastmodified" in params else
                         "rows_fetched=CASE WHEN fx_orders.total IS NOT excluded.total OR fx_orders.cancelled<>excluded.cancelled "
                         "OR fx_orders.delivery_date<>excluded.delivery_date THEN 0 ELSE fx_orders.rows_fetched END"),
                      (doc, str(a.get("CustomerNumber") or ""), a.get("CustomerName") or "", a.get("OrderDate") or "",
                       a.get("DeliveryDate") or "", _bool(a.get("Cancelled")), _num(a.get("Total")), started))
        c.commit()
        # makulerade ordrar behöver inga rader (de räknas inte i försäljningen)
        c.execute("UPDATE fx_orders SET rows_fetched=1 WHERE rows_fetched=0 AND cancelled=1")
        c.commit()
        todo = [r[0] for r in c.execute("SELECT doc FROM fx_orders WHERE rows_fetched=0 ORDER BY order_date DESC")]
        # rader hämtade innan priset sparades: hämta om dem för att få kundens eget pris (rows_fetched rörs inte, saldot påverkas inte)
        todo += [r[0] for r in c.execute("SELECT DISTINCT o.doc FROM fx_orders o JOIN fx_order_rows r ON r.doc=o.doc "
                                         "WHERE o.rows_fetched=1 AND o.cancelled=0 AND r.article_number<>'' AND r.price IS NULL "
                                         "ORDER BY o.order_date DESC")]
        # korder hämtade innan säljaren (Vår referens) sparades
        seen = set(todo)
        todo += [r[0] for r in c.execute("SELECT DISTINCT o.doc FROM fx_orders o JOIN fx_order_rows r ON r.doc=o.doc "
                                         "LEFT JOIN fx_articles a ON a.article_number=r.article_number "
                                         "WHERE o.rows_fetched=1 AND o.cancelled=0 AND o.our_ref IS NULL "
                                         "AND (r.description LIKE '%korder%' OR a.description LIKE '%korder%') ORDER BY o.order_date DESC")
                 if r[0] not in seen]
        # allt om ordern sparas: hämta om ordrar som saknar hela orderdatan (nyast först)
        seen = set(todo)
        todo += [r[0] for r in c.execute("SELECT doc FROM fx_orders WHERE rows_fetched=1 AND raw IS NULL ORDER BY order_date DESC")
                 if r[0] not in seen]
    total_todo = len(todo)
    todo = todo[:ROWS_PER_RUN]  # resten hämtas vid nästa hämtning (så att fakturor m.m. inte blir stående)
    done = [0]
    t0 = time.time()

    def fetch_one(doc):
        o = api_get(f"/orders/{urllib.parse.quote(doc)}").get("Order") or {}
        done[0] += 1
        left = (time.time() - t0) / done[0] * (len(todo) - done[0])
        _progress["text"] = (f"Hämtar orderrader {done[0]} av {total_todo}" +
                             (f" – ca {round(left / 60)} min kvar" if left > 90 else "") + "…")
        return doc, o

    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:  # flera samtidigt – Fortnox svarstid är flaskhalsen
        results = ex.map(fetch_one, todo)
        for doc, o in results:
            _store_order_rows(doc, o)
    if total_todo > len(todo):
        _set(ord_rows_left=str(total_todo - len(todo)))
    else:
        _set(ord_rows_left="")
    _set(ord_last_sync=started)
    if sales_on():
        _progress["text"] = "Drar av försäljning från lagret…"
        apply_sales()
    return len(heads)


ROWS_PER_RUN = 3000


def _store_order_rows(doc, o):
    if True:
        with srv.db_lock:
            c = srv.db()
            c.execute("UPDATE fx_orders SET cancelled=?, not_completed=?, invoice_ref=?, delivery_state=?, delivery_date=?, "
                      "our_ref=?, raw=?, rows_fetched=1 WHERE doc=?",
                      (_bool(o.get("Cancelled")), _bool(o.get("NotCompleted")), str(o.get("InvoiceReference") or ""),
                       str(o.get("DeliveryState") or ""), o.get("DeliveryDate") or "", str(o.get("OurReference") or "").strip(),
                       json.dumps(o, ensure_ascii=False), doc))
            c.execute("DELETE FROM fx_order_rows WHERE doc=?", (doc,))
            for r in o.get("OrderRows") or []:
                c.execute("INSERT INTO fx_order_rows(doc,article_number,description,ordered,delivered,unit,price,total) VALUES(?,?,?,?,?,?,?,?)",
                          (doc, str(r.get("ArticleNumber") or "").strip(), r.get("Description") or "",
                           _num(r.get("OrderedQuantity")), _num(r.get("DeliveredQuantity")), r.get("Unit") or "",
                           _num(r.get("Price")) or 0, _num(r.get("Total")) or 0))  # radens eget pris = kundens prislista
            c.commit()


def _sync_accounts():
    rows = _pages("/accounts", "Accounts", {})
    with srv.db_lock:
        c = srv.db()
        for a in rows:
            nr = str(a.get("Number") or "").strip()
            if nr:
                c.execute("INSERT INTO fx_accounts(number,description,active) VALUES(?,?,?) ON CONFLICT(number) DO UPDATE SET "
                          "description=excluded.description, active=excluded.active",
                          (nr, a.get("Description") or "", 0 if a.get("Active") is False else 1))
        c.commit()
    return len(rows)


def sale_links(c):
    """Fortnox-artikel -> lista av (item_id, faktor). Huvudkopplingen (items.fx_article) plus extra försäljningsartiklar."""
    links = {}
    for r in c.execute("SELECT id, fx_article, fx_factor FROM items WHERE active=1 AND fx_article IS NOT NULL AND fx_article<>''"):
        links.setdefault(r["fx_article"], []).append((r["id"], r["fx_factor"] or 1))
    for r in c.execute("SELECT l.article_number, l.item_id, l.factor FROM fx_sale_links l JOIN items i ON i.id=l.item_id WHERE i.active=1"):
        lst = links.setdefault(r["article_number"], [])
        if r["item_id"] not in [x[0] for x in lst]:
            lst.append((r["item_id"], r["factor"] or 1))
    return links


def _row_qty(r):
    return r["delivered"] if r["delivered"] is not None else (r["ordered"] or 0)


def apply_sales():
    """Jämför vad klara ordrar säger att lagret ska minskas med, mot vad som redan dragits av, och bokför skillnaden.
    Säkert att köra hur många gånger som helst. Ändras eller makuleras en order efteråt rättas saldot."""
    rule, since = _get("sales_rule") or "klar", sales_from()
    out = {"changes": 0, "items": set()}
    with srv.db_lock:
        c = srv.db()
        orders = {r["doc"]: r for r in c.execute("SELECT * FROM fx_orders WHERE rows_fetched=1")}
        rows = {}
        for r in c.execute("SELECT doc, article_number, ordered, delivered FROM fx_order_rows WHERE article_number<>''"):
            rows.setdefault(r["doc"], []).append(r)
        links = sale_links(c)
        mats = {}
        try:
            for r in c.execute("SELECT m.article_number, m.item_id, m.qty FROM r_fx_materials m JOIN items i ON i.id=m.item_id "
                               "WHERE m.deduct=1 AND i.active=1"):
                mats.setdefault(r["article_number"], []).append((r["item_id"], r["qty"]))
        except Exception:
            pass
        try:  # material per kg på recepten, omräknat med produktens vikt
            import recipes
            for art, lst in recipes.sale_materials_per_kg(c).items():
                cur = mats.setdefault(art, [])
                for iid, q in lst:
                    if iid in [x[0] for x in cur]:
                        cur[[x[0] for x in cur].index(iid)] = (iid, cur[[x[0] for x in cur].index(iid)][1] + q)
                    else:
                        cur.append((iid, q))
        except Exception:
            pass
        applied = {(r["doc"], r["item_id"], r["article_number"]): r for r in c.execute("SELECT * FROM fx_sales_applied")}
        want = {}
        # 1) det som redan dragits av följs upp mot ordern som den ser ut nu (oavsett startdatum och koppling)
        for (doc, iid, art), a in applied.items():
            o = orders.get(doc)
            q = sum(_row_qty(r) for r in rows.get(doc, []) if r["article_number"] == art) if o and _order_done(o, rule) else 0
            want[(doc, iid, art)] = (q * a["factor"], a["factor"])
        # 2) nya klara ordrar från startdatumet, för artiklar som är kopplade till exakt en lagerartikel
        for doc, o in orders.items():
            day = o["delivery_date"] or o["order_date"]
            if day < since or not _order_done(o, rule):
                continue
            for r in rows.get(doc, []):
                its = links.get(r["article_number"]) or []
                if len(its) != 1:
                    continue
                key = (doc, its[0][0], r["article_number"])
                if key in applied:
                    continue
                f = its[0][1]
                q = want.get(key, (0, f))[0] + _row_qty(r) * f
                want[key] = (q, f)
            # 3) övrigt material (förpackningsfilm m.m.) som ska dras från lagret per såld enhet
            for r in rows.get(doc, []):
                for iid, f in mats.get(r["article_number"], []):
                    key = (doc, iid, r["article_number"])
                    if key in applied or any(x[0] == iid for x in links.get(r["article_number"]) or []):
                        continue
                    q = want.get(key, (0, f))[0] + _row_qty(r) * f
                    want[key] = (q, f)
        ts = srv.now()
        for key, (q, f) in want.items():
            doc, iid, art = key
            prev = applied[key]["qty"] if key in applied else 0
            diff = round(q - prev, 6)
            if abs(diff) < 1e-9:
                continue
            it = c.execute("SELECT quantity, active FROM items WHERE id=?", (iid,)).fetchone()
            if not it:
                continue
            old = it["quantity"]
            new = round(old - diff, 6)
            pl = c.execute("SELECT id FROM item_places WHERE item_id=? ORDER BY sort, id LIMIT 1", (iid,)).fetchone()
            if pl:  # artikel med flera lagerplatser: försäljningen dras från den första platsen
                c.execute("UPDATE item_places SET quantity=round(quantity-?,6) WHERE id=?", (diff, pl[0]))
                srv.sync_places(c, iid)
                new = c.execute("SELECT quantity FROM items WHERE id=?", (iid,)).fetchone()[0]
            o = orders.get(doc)
            who = o["customer_name"] if o else ""
            note = f"Order {doc}" + (f" · {who}" if who else "") + ("" if prev == 0 else " (ändrad)" if q else " (makulerad/ej klar)")
            c.execute("UPDATE items SET quantity=?, updated_at=? WHERE id=?", (new, ts, iid))  # (samma värde om platser)
            c.execute("INSERT INTO changes(item_id,user_id,ts,kind,old_qty,new_qty,comment) VALUES(?,?,?,?,?,?,?)",
                      (iid, None, ts, "försäljning", old, new, note[:300]))
            if q:
                c.execute("INSERT INTO fx_sales_applied(doc,item_id,article_number,factor,qty,ts) VALUES(?,?,?,?,?,?) "
                          "ON CONFLICT(doc,item_id,article_number) DO UPDATE SET qty=excluded.qty, ts=excluded.ts",
                          (doc, iid, art, f, q, ts))
            else:
                c.execute("DELETE FROM fx_sales_applied WHERE doc=? AND item_id=? AND article_number=?", key)
            out["changes"] += 1
            out["items"].add(iid)
        c.commit()
    out["items"] = len(out["items"])
    _set(sales_last=srv.now())
    return out


def _sync_wod():
    """Leveranssätten i Fortnox register (Inställningar → Leveranssätt). Bara läsning. Ringlistans leveransformer
    byggs från dem (delivery.sync_forms_from_fortnox) – inte från Excel och inte från ordrarna (Mattias 2026-12-04)."""
    rows = _pages("/wayofdeliveries", "WayOfDeliveries", {})
    with srv.db_lock:
        c = srv.db()
        c.execute("CREATE TABLE IF NOT EXISTS fx_wayofdelivery (code TEXT PRIMARY KEY, description TEXT NOT NULL DEFAULT '', fetched_at TEXT)")
        for r in rows:
            code = str(r.get("Code") or "").strip()
            if code:
                c.execute("INSERT INTO fx_wayofdelivery(code, description, fetched_at) VALUES(?,?,?) ON CONFLICT(code) DO UPDATE SET "
                          "description=excluded.description, fetched_at=excluded.fetched_at", (code, r.get("Description") or "", srv.now()))
        c.commit()
    try:
        import delivery
        delivery.sync_forms_from_fortnox()
    except Exception as e:
        print("Leveransformer från Fortnox:", e)
    return len(rows)


PARTS = [("articles", "artiklar", _sync_articles), ("customers", "kunder", _sync_customers), ("wod", "leveranssätt", _sync_wod),
         ("invoices", "leverantörsfakturor", _sync_supplier_invoices), ("files", "fakturabilder", _sync_invoice_files),
         ("accounts", "kontoplan", _sync_accounts),
         ("prices", "prislistor", _sync_prices),
         ("orders", "kundordrar", _sync_orders),
         ("cinvoices", "kundfakturor", _sync_cust_invoices)]


def sync_all():
    """Hämtar allt. Varje del hämtas för sig – saknas licens för en del fortsätter resten."""
    if not _sync_lock.acquire(blocking=False):
        raise FortnoxError("En hämtning pågår redan.")
    _progress.update(running=True, text="Startar…", started=time.time())
    result, errors = {}, []
    try:
        access_token()  # fånga inloggningsfel direkt
        chosen = scopes()
        for key, label, fn in PARTS:
            if PART_SCOPE[key] not in chosen:
                continue
            _progress["text"] = f"Hämtar {label}…"
            try:
                result[key] = fn()
            except FortnoxError as e:
                if "certifikat kunde inte kontrolleras" in str(e):  # gäller alla delar – visa felet en gång och sluta
                    errors = [str(e)]
                    break
                errors.append(f"{label.capitalize()}: {e}")
        ts = srv.now()
        _set(last_sync=ts, last_count=result.get("articles", 0), last_error=" · ".join(errors),
             last_error_at=ts if errors else "")
        try:  # vikter och artiklar kan ha ändrats i Fortnox: räkna om färdigvarornas lagerpris
            import recipes
            recipes.refresh_finished_prices()
        except Exception:
            pass
        return {"result": result, "errors": errors, "at": ts}
    except FortnoxError as e:
        _set(last_error=str(e), last_error_at=srv.now())
        raise
    finally:
        _progress.update(running=False, text="")
        _sync_lock.release()


def sync_articles():  # bakåtkompatibelt namn
    return sync_all()


def continue_orders(max_rounds=100):
    """Fortsätter hämta orderrader i omgångar (3 000 åt gången) tills inget återstår – utan att någon behöver trycka igen."""
    for _ in range(max_rounds):
        inv_left = _get("cinv_rows_left") and "invoice" in scopes()
        ord_left = _get("ord_rows_left") and "order" in scopes()
        if not (inv_left or ord_left) or not connected():
            return
        if not _sync_lock.acquire(blocking=False):
            return
        _progress.update(running=True, text="Fortsätter hämta ordrar och fakturor…", started=time.time())
        try:
            if ord_left:
                _sync_orders()
            if inv_left:
                _sync_cust_invoices()
        except FortnoxError as e:
            _set(last_error=f"Kundordrar: {e}", last_error_at=srv.now())
            return
        finally:
            _progress.update(running=False, text="")
            _sync_lock.release()
        time.sleep(2)


def start_sync_background():
    if _progress["running"]:
        raise FortnoxError("En hämtning pågår redan.")
    def run():
        try:
            sync_all()
            continue_orders()
        except Exception as e:  # felet sparas i last_error
            print("Fortnox:", e)
    threading.Thread(target=run, daemon=True).start()
    time.sleep(0.2)


ORDER_EVERY_S = 60   # kundordrar hämtas varje minut (Mattias 2026-12-08; förut var tionde). Bara ändrade ordrar frågas efter (lastmodified).


def _scheduler():
    while True:
        time.sleep(ORDER_EVERY_S)
        try:
            if not connected() or _get("auto", "1") != "1":
                continue
            now = time.localtime()
            if sales_on() and "order" in scopes() and _sync_lock.acquire(blocking=False):
                try:  # försäljningen hämtas oftare än resten så att lagret hålls aktuellt under dagen
                    _sync_orders()
                except FortnoxError as e:
                    _set(last_error=f"Kundordrar: {e}", last_error_at=srv.now())
                finally:
                    _sync_lock.release()
            if now.tm_hour >= SYNC_HOUR and _get("last_sync")[:10] != time.strftime("%Y-%m-%d", now) \
                    and _get("last_error_at")[:13] != time.strftime("%Y-%m-%d %H", now):
                sync_all()
                print("Fortnox: data hämtad automatiskt.")
            continue_orders()  # rester från en stor hämtning fortsätter av sig själv
        except Exception as e:  # pragma: no cover
            print("Fortnox: automatisk hämtning misslyckades:", e)


def _sync_at_start():
    """Hämtar direkt när appen startar (efter en kort paus så att servern hunnit komma igång), och fortsätter
    sedan med eventuella ordrar som återstår."""
    try:
        if not connected() or _get("auto", "1") != "1":
            return
        _start_pending[0] = True
        time.sleep(15)
        _start_pending[0] = False
        sync_all()
        print("Fortnox: data hämtad vid start.")
        continue_orders()
    except Exception as e:  # felet sparas i last_error
        print("Fortnox: hämtning vid start misslyckades:", e)


def start_scheduler():
    import env
    if env.is_dev() and not env.fortnox_read_allowed():
        print("Utvecklingsmiljö: automatisk Fortnox-hämtning är avstängd.")
        return
    threading.Thread(target=_scheduler, daemon=True).start()
    threading.Thread(target=_sync_at_start, daemon=True).start()


# ---------------------------------------------------------------------------- API (route-hanterare)
def progress(h, u):
    """Lätt statusanrop för indikatorn i sidhuvudet (alla inloggade)."""
    left = sum(int(x) for x in (_get("ord_rows_left"), _get("cinv_rows_left")) if x.isdigit())
    h.send_json({"running": _progress["running"], "text": _progress["text"], "connected": connected(),
                 "starting": _start_pending[0], "left": left, "last_sync": _get("last_sync")})


_start_pending = [False]


def _wrap(fn):
    def inner(h, u, *a):
        try:
            return fn(h, u, *a)
        except FortnoxError as e:
            raise srv.ApiError(502, str(e))
    inner.__name__ = fn.__name__
    return inner


def status(h, u):
    with srv.db_lock:
        c = srv.db()
        n = c.execute("SELECT COUNT(*) FROM fx_articles WHERE active=1").fetchone()[0]
        li = c.execute("SELECT COUNT(*) FROM items WHERE active=1 AND fx_article IS NOT NULL AND fx_article<>''").fetchone()[0]
        lr = c.execute("SELECT COUNT(*) FROM r_ingredients WHERE fx_article IS NOT NULL AND fx_article<>''").fetchone()[0]
        nc = c.execute("SELECT COUNT(*) FROM fx_customers").fetchone()[0]
        ni = c.execute("SELECT COUNT(*) FROM fx_sinvoices").fetchone()[0]
        no = c.execute("SELECT COUNT(*) FROM fx_orders").fetchone()[0]
        nf = c.execute("SELECT COUNT(*) FROM fx_sinvoice_files WHERE cached=1").fetchone()[0]
    out = {"connected": connected(), "company": _get("company"), "connected_at": _get("connected_at"),
           "last_sync": _get("last_sync"), "last_error": _get("last_error"), "articles": n,
           "linked_items": li, "linked_ingredients": lr, "auto": _get("auto", "1") == "1",
           "has_client": bool(_get("client_id")), "can_admin": srv.can(u, "manage_users"),
           "customers": nc, "invoices": ni, "orders": no, "files": nf, "sales_on": sales_on(), "running": _progress["running"], "progress": _progress["text"],
           "see_invoices": srv.can(u, "fx_invoices"), "see_customers": srv.can(u, "fx_customers")}
    if srv.can(u, "manage_users"):
        out["scopes"] = scopes()
        out["scopes_ok"] = scopes_ok()
        out["scopes_new"] = new_scopes()
        out["scope_fail"] = _get("scope_fail")  # tid för senaste nekade kopplingen (invalid_scope), tom = inget problem
        out["redirect"] = _get("redirect")
        out["client_id"] = _get("client_id")
        out["has_secret"] = bool(_get("client_secret"))
        import env
        if env.fortnox_test_company():
            out["test_company"] = {"approved_db": _get("test_db"), "candidate_db": _get("test_db_candidate"),
                                   "candidate_name": _get("test_db_candidate_name")}
    h.send_json(out)


def approve_test_db(h, u):
    """Testkopian: godkänn den senast nekade databasen som Mattias övningsföretag. Petterssons riktiga databas kan aldrig godkännas."""
    import env
    if not env.fortnox_test_company():
        raise srv.ApiError(400, "Finns bara i testkopian")
    db = str(_get("test_db_candidate") or "")
    if not db:
        raise srv.ApiError(400, "Det finns inget företag att godkänna – koppla först")
    if db in env.FORBIDDEN_DB:
        raise srv.ApiError(400, "Det är Petterssons riktiga Fortnox och kan aldrig godkännas här")
    _set(test_db=db, test_db_candidate="", test_db_candidate_name="")
    try:
        import sakerhet
        with srv.db_lock:
            sakerhet._log(srv.db(), u["username"], f"godkände Fortnox-databas {db} som övningsföretag (testkopian)")
            srv.db().commit()
    except Exception:
        pass
    h.send_json({"ok": True, "approved_db": db})


def save_settings(h, u):
    d = h.body()
    kv = {}
    if "client_id" in d:
        kv["client_id"] = srv.txt(d, "client_id", 200)
    if d.get("client_secret"):  # tomt fält = behåll nuvarande
        kv["client_secret"] = str(d["client_secret"]).strip()[:300]
    if "redirect" in d:
        r = str(d.get("redirect") or "").strip()
        if r and not r.startswith("https://"):
            raise srv.ApiError(400, "Den egna returadressen måste börja med https://")
        if "#" in r or "?" in r or len(r) > 256:
            raise srv.ApiError(400, "Returadressen får inte innehålla # eller ? och högst vara 256 tecken")
        kv["redirect"] = r[:300]
    if "scopes" in d:
        sel = [x for x in (d.get("scopes") or []) if x in ALL_SCOPES]
        if not any(x in sel for x in PART_SCOPE.values()):
            raise srv.ApiError(400, "Välj minst en av Artikel, Kund, Leverantörsfaktura eller Order")
        kv["scopes"] = " ".join(sel)
        ok = set(scopes_ok())
        if ok and set(sel) <= ok:  # tillbaka till godkända behörigheter – det nekade försöket är inte längre aktuellt
            kv["scope_fail"] = ""
    if "auto" in d:
        kv["auto"] = "1" if d["auto"] else "0"
    if kv:
        if "client_id" in kv or "client_secret" in kv:
            _token.update(value=None, exp=0)
        _set(**kv)
    status(h, u)


def connect(h, u):
    d = h.body()
    own = _get("redirect")  # egen https-adress (manuellt läge)
    redirect = own or str(d.get("redirect_uri") or "").strip()
    if not own and (not redirect.startswith(("http://", "https://")) or not redirect.endswith("/api/fortnox/callback")):
        raise srv.ApiError(400, "Ogiltig returadress")
    h.send_json({"url": auth_url(u["id"], redirect), "manual": bool(own)})


def finish(h, u):
    """Manuellt läge: användaren klistrar in adressen hen hamnade på efter godkännandet i Fortnox."""
    d = h.body()
    raw = str(d.get("url") or "").strip()
    q = urllib.parse.urlparse(raw).query or raw.lstrip("?")
    params = {k: v[0] for k, v in urllib.parse.parse_qs(q).items()}
    if not params.get("code") and not params.get("error"):
        raise srv.ApiError(400, "Hittar ingen kod i adressen. Kopiera hela adressen från adressfältet, inklusive ?code=…")
    ok, msg = handle_callback(params)
    if not ok:
        raise srv.ApiError(400, msg)
    try:
        start_sync_background()
        msg += " Hämtningen har startat."
    except FortnoxError as e:
        msg += " " + str(e)
    h.send_json({"ok": True, "message": msg})


def callback(h, u):
    try:
        ok, msg = handle_callback(h.query)
    except FortnoxError as e:
        ok, msg = False, str(e)
    if ok:
        try:
            start_sync_background()
            msg += " Hämtningen av artiklar, kunder och leverantörsfakturor har startat."
        except FortnoxError as e:
            msg += " " + str(e)
    loc = "/?fortnox=" + ("ok" if ok else "fel") + "&msg=" + urllib.parse.quote(msg)
    h.send_response(302)
    h.send_header("Location", loc)
    h.send_header("Content-Length", "0")
    h.end_headers()


def do_disconnect(h, u):
    disconnect()
    status(h, u)


def do_sync(h, u):
    start_sync_background()
    h.send_json({"started": True})


def articles(h, u):
    with srv.db_lock:
        c = srv.db()
        rows = c.execute("SELECT article_number,description,unit,purchase_price,sales_price,quantity_in_stock,ean,active,"
                         "fetched_at FROM fx_articles ORDER BY description COLLATE NOCASE").fetchall()
        items = {}
        for r in c.execute("SELECT id,name,fx_article FROM items WHERE active=1 AND fx_article IS NOT NULL AND fx_article<>''"):
            items.setdefault(r["fx_article"], []).append({"id": r["id"], "name": r["name"]})
        ings = {}
        for r in c.execute("SELECT id,name,fx_article FROM r_ingredients WHERE fx_article IS NOT NULL AND fx_article<>''"):
            ings.setdefault(r["fx_article"], []).append({"id": r["id"], "name": r["name"]})
        last = last_invoice_prices(c)
    prices = srv.can(u, "see_prices") or srv.can(u, "manage_stock") or srv.can(u, "rec_ingredients")
    out = []
    for r in rows:
        d = dict(r)
        d["active"] = bool(d["active"])
        if not prices:
            d.pop("purchase_price"); d.pop("sales_price")
        lp = last.get(r["article_number"])
        if prices and lp:
            d["last_invoice"] = lp
        d["items"] = items.get(r["article_number"], [])
        d["ingredients"] = ings.get(r["article_number"], [])
        out.append(d)
    h.send_json(out)


def last_invoice_prices(c):
    """Senaste fakturerade inköpspris per artikelnummer (ej makulerade fakturor)."""
    out = {}
    for r in c.execute(
            "SELECT r.article_number, r.price, r.quantity, r.unit, i.invoice_date, i.supplier_name, i.given_number "
            "FROM fx_sinvoice_rows r JOIN fx_sinvoices i ON i.given_number=r.given_number "
            "WHERE r.article_number<>'' AND r.price IS NOT NULL AND i.cancelled=0 "
            "ORDER BY i.invoice_date, i.given_number"):
        out[r["article_number"]] = {"price": r["price"], "date": r["invoice_date"], "supplier": r["supplier_name"],
                                    "unit": r["unit"], "given_number": r["given_number"]}
    return out


def customers(h, u):
    with srv.db_lock:
        rows = srv.db().execute("SELECT customer_number,name,org_number,address,zip,city,phone,email,active "
                                "FROM fx_customers ORDER BY name COLLATE NOCASE").fetchall()
    h.send_json([dict(r) for r in rows])


def customer_names(h, u):
    with srv.db_lock:
        rows = srv.db().execute("SELECT name FROM fx_customers WHERE active=1 AND name<>'' ORDER BY name COLLATE NOCASE").fetchall()
    h.send_json([r[0] for r in rows])


def invoices(h, u):
    q = h.query
    sql = ("SELECT given_number,supplier_number,supplier_name,invoice_number,invoice_date,due_date,total,vat,balance,currency,"
           "booked,cancelled,rows_fetched FROM fx_sinvoices WHERE 1=1")
    args = []
    if q.get("from"):
        sql += " AND invoice_date>=?"; args.append(q["from"])
    if q.get("to"):
        sql += " AND invoice_date<=?"; args.append(q["to"])
    if q.get("supplier"):
        sql += " AND supplier_name=?"; args.append(q["supplier"])
    if q.get("article"):
        sql += " AND given_number IN (SELECT given_number FROM fx_sinvoice_rows WHERE article_number=?)"; args.append(q["article"])
    sql += " ORDER BY invoice_date DESC, given_number DESC LIMIT 2000"
    with srv.db_lock:
        rows = srv.db().execute(sql, args).fetchall()
        sups = [r[0] for r in srv.db().execute("SELECT DISTINCT supplier_name FROM fx_sinvoices WHERE supplier_name<>'' "
                                                "ORDER BY supplier_name COLLATE NOCASE")]
    term = (q.get("q") or "").strip().lower()
    out = [dict(r) for r in rows if not term or term in f"{r['supplier_name']} {r['invoice_number']} {r['given_number']}".lower()]
    h.send_json({"invoices": out, "suppliers": sups})


def invoice_rows(h, u, gn):
    with srv.db_lock:
        rows = srv.db().execute("SELECT r.*, a.description AS article_description, k.description AS account_name FROM fx_sinvoice_rows r "
                                "LEFT JOIN fx_articles a ON a.article_number=r.article_number "
                                "LEFT JOIN fx_accounts k ON k.number=r.account WHERE r.given_number=? ORDER BY r.id",
                                (str(gn),)).fetchall()
    h.send_json([dict(r) for r in rows])


def invoice_files(h, u, gn):
    """Bilagor till en leverantörsfaktura. Hämtas från Fortnox om listan inte finns ännu."""
    gn = str(gn)
    with srv.db_lock:
        inv = srv.db().execute("SELECT files_fetched FROM fx_sinvoices WHERE given_number=?", (gn,)).fetchone()
    if not inv:
        raise srv.ApiError(404, "Fakturan finns inte")
    sc, note = scopes(), ""
    if "connectfile" not in sc or "archive" not in sc:
        note = "Behörigheterna Filkoppling och Arkivplats behövs för att hämta fakturabilder. Kryssa i dem under Anslutning och koppla om."
    if not inv["files_fetched"] and "connectfile" in sc and connected():
        try:
            _fetch_file_list(gn)
        except FortnoxError as e:
            note = str(e)
    with srv.db_lock:
        files = [dict(r) for r in srv.db().execute(
            "SELECT file_id, name, ctype, size, cached FROM fx_sinvoice_files WHERE given_number=? ORDER BY name", (gn,))]
    h.send_json({"files": files, "note": note})


def file_get(h, u, file_id):
    """Visar en fakturabild. Bara filer som hör till en hämtad leverantörsfaktura lämnas ut."""
    file_id = str(file_id)
    with srv.db_lock:
        f = srv.db().execute("SELECT * FROM fx_sinvoice_files WHERE file_id=? LIMIT 1", (file_id,)).fetchone()
    if not f:
        raise srv.ApiError(404, "Filen finns inte")
    path = _file_path(file_id)
    if f["cached"] and os.path.exists(path):
        with open(path, "rb") as fh:
            data = fh.read()
        ctype = f["ctype"] or _sniff(data)
    else:
        if "archive" not in scopes():
            raise srv.ApiError(400, "Behörigheten Arkivplats saknas. Kryssa i den under Anslutning och koppla om.")
        data, ctype = _download_file(file_id)
    name = (f["name"] or file_id).replace('"', "")
    dl = (h.query.get("dl") or "") == "1"
    h.send_response(200)
    h.send_header("Content-Type", ctype)
    h.send_header("Content-Length", str(len(data)))
    h.send_header("Cache-Control", "private, max-age=3600")
    h.send_header("X-Content-Type-Options", "nosniff")
    h.send_header("Content-Disposition", ("attachment" if dl or ctype.split(";")[0].strip().lower() not in ("image/png", "image/jpeg", "image/gif", "image/webp", "application/pdf") else "inline")
                  + f"; filename*=UTF-8''{urllib.parse.quote(name)}")
    h.end_headers()
    h.wfile.write(data)


def link_items(h, u):
    """Koppla lagerartiklar till Fortnox-artiklar. Body: {"links": [{"item_id": 1, "article": "1001" | null}]}"""
    d = h.body()
    links = d.get("links") or []
    with srv.db_lock:
        c = srv.db()
        for ln in links:
            art = (str(ln.get("article") or "").strip()) or None
            if art and not c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (art,)).fetchone():
                raise srv.ApiError(400, f"Fortnox-artikel {art} finns inte – hämta artiklar först")
            iid = int(ln.get("item_id") or 0)
            if "factor" in ln:
                f = srv.num(ln.get("factor") or 1, "Faktor")
                if f <= 0:
                    raise srv.ApiError(400, "Faktorn måste vara större än 0")
                c.execute("UPDATE items SET fx_factor=? WHERE id=?", (f, iid))
                if "article" not in ln:
                    continue
            c.execute("UPDATE items SET fx_article=? WHERE id=?", (art, iid))
        c.commit()
    h.send_json({"ok": True, "count": len(links)})


def sales(h, u):
    h.send_json(sales_data(u))


def sales_data(u):
    """Översikt för fliken Försäljning."""
    rule, since = _get("sales_rule") or "klar", sales_from()
    with srv.db_lock:
        c = srv.db()
        orders = [dict(r) for r in c.execute("SELECT * FROM fx_orders WHERE rows_fetched=1 AND "
                                             "COALESCE(NULLIF(delivery_date,''),order_date)>=? ORDER BY doc DESC", (since,))]
        names = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM items WHERE active=1")}
        links = {a: [{"id": i, "name": names.get(i, "?"), "factor": f} for i, f in lst] for a, lst in sale_links(c).items()}
        sold = {}
        done = [o for o in orders if _order_done(o, rule)]
        for o in done:
            for r in c.execute("SELECT article_number, description, ordered, delivered, unit FROM fx_order_rows WHERE doc=? AND article_number<>''",
                               (o["doc"],)):
                s = sold.setdefault(r["article_number"], {"article": r["article_number"], "description": r["description"],
                                                          "unit": r["unit"], "qty": 0, "orders": 0})
                s["qty"] += _row_qty(r)
                s["orders"] += 1
        recent = [dict(r) for r in c.execute(
            "SELECT ch.ts, ch.old_qty, ch.new_qty, ch.comment, i.id AS item_id, i.name, i.unit FROM changes ch JOIN items i ON i.id=ch.item_id "
            "WHERE ch.kind='försäljning' ORDER BY ch.id DESC LIMIT 200")]
    unlinked = sorted([s for a, s in sold.items() if a not in links], key=lambda s: -s["qty"])
    multi = [{"article": a, "items": [i["name"] for i in its]} for a, its in links.items() if len(its) > 1 and a in sold]
    pending = sum(1 for o in orders if not o["cancelled"] and not _order_done(o, rule))
    return ({"on": sales_on(), "from": since, "from_set": bool(_get("sales_from")), "default_from": default_sales_from(),
                 "rule": rule, "rules": SALES_RULES, "has_scope": "order" in scopes(), "last": _get("sales_last"),
                 "orders": len(orders), "done": len(done), "pending": pending,
                 "linked_sold": sum(1 for a in sold if len(links.get(a, [])) == 1),
                 "unlinked": unlinked[:100], "multi": multi, "recent": recent,
                 "can_edit": srv.can(u, "manage_stock")})


def sales_settings(h, u):
    d = h.body()
    kv = {}
    if "rule" in d:
        if d["rule"] not in SALES_RULES:
            raise srv.ApiError(400, "Okänt val")
        kv["sales_rule"] = d["rule"]
    if "from" in d:
        v = str(d.get("from") or "")
        if v and not srv.re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise srv.ApiError(400, "Ogiltigt datum")
        kv["sales_from"] = v
    if "on" in d:
        if d["on"] and "order" not in scopes():
            raise srv.ApiError(400, "Behörigheten Order saknas. Kryssa i den under Anslutning (och i Fortnox) och koppla om.")
        kv["sales_on"] = "1" if d["on"] else ""
    if kv:
        _set(**kv)
    res = None
    if sales_on() and not _progress["running"]:
        with srv.db_lock:
            has = srv.db().execute("SELECT 1 FROM fx_orders LIMIT 1").fetchone()
        if has:
            res = apply_sales()
        else:
            try:
                start_sync_background()
            except FortnoxError:
                pass
    out = sales_data(u)
    out["applied"] = res
    h.send_json(out)


def list_sale_links(h, u):
    with srv.db_lock:
        rows = [dict(r) for r in srv.db().execute(
            "SELECT l.article_number, l.item_id, l.factor, a.description, a.unit AS fx_unit, i.name AS item_name, i.unit AS item_unit "
            "FROM fx_sale_links l LEFT JOIN fx_articles a ON a.article_number=l.article_number LEFT JOIN items i ON i.id=l.item_id "
            "ORDER BY i.name, l.article_number")]
    h.send_json(rows)


def save_sale_link(h, u):
    """Body: {"article": "310012", "item_id": 5, "factor": 9} – eller {"article": "...", "remove": true}."""
    d = h.body()
    art = str(d.get("article") or "").strip()
    if not art:
        raise srv.ApiError(400, "Ange Fortnox-artikel")
    with srv.db_lock:
        c = srv.db()
        if d.get("remove"):
            c.execute("DELETE FROM fx_sale_links WHERE article_number=?", (art,))
            c.commit()
            return h.send_json({"ok": True})
        iid = int(d.get("item_id") or 0)
        if not c.execute("SELECT 1 FROM items WHERE id=? AND active=1", (iid,)).fetchone():
            raise srv.ApiError(400, "Välj en lagerartikel")
        if not c.execute("SELECT 1 FROM fx_articles WHERE article_number=?", (art,)).fetchone():
            raise srv.ApiError(400, f"Fortnox-artikel {art} finns inte – hämta artiklar först")
        other = c.execute("SELECT name FROM items WHERE active=1 AND fx_article=? AND id<>?", (art, iid)).fetchone()
        if other:
            raise srv.ApiError(409, f"Artikel {art} är redan huvudkopplad till {other['name']}. Ta bort den kopplingen först.")
        f = srv.num(d.get("factor") or 1, "Antal")
        if f <= 0:
            raise srv.ApiError(400, "Antalet måste vara större än 0")
        c.execute("INSERT INTO fx_sale_links(article_number,item_id,factor) VALUES(?,?,?) "
                  "ON CONFLICT(article_number) DO UPDATE SET item_id=excluded.item_id, factor=excluded.factor", (art, iid, f))
        c.commit()
    # redan klara ordrar (från startdatumet) med den nya kopplingen dras av direkt
    h.send_json({"ok": True, "applied": apply_sales() if sales_on() else None})


def order_rows(h, u, doc):
    with srv.db_lock:
        c = srv.db()
        o = c.execute("SELECT * FROM fx_orders WHERE doc=?", (doc,)).fetchone()
        if not o:
            raise srv.ApiError(404, "Ordern finns inte")
        rows = [dict(r) for r in c.execute(
            "SELECT r.*, (SELECT GROUP_CONCAT(i.name, ', ') FROM items i WHERE i.active=1 AND i.fx_article=r.article_number) AS items "
            "FROM fx_order_rows r WHERE r.doc=? ORDER BY r.id", (doc,))]
    h.send_json({"order": dict(o), "done": _order_done(o, _get("sales_rule") or "klar"), "rows": rows})


ADMIN = ("manage_users",)
STOCKADM = ("manage_users", "manage_stock")
VIEW = ("manage_users", "manage_stock", "rec_ingredients", "fx_invoices", "fx_customers")
ROUTES = [
    ("GET", r"/api/fortnox/status", _wrap(status), VIEW + ("rec_edit", "calls_admin")),   # rec_edit: fliken Koppla recepten (2026-12-09)
    ("POST", r"/api/fortnox/behorigheter", _wrap(scope_test), "manage_users"),
    ("GET", r"/api/fortnox/progress", progress, "any"),
    ("PUT", r"/api/fortnox/settings", _wrap(save_settings), ADMIN),
    ("POST", r"/api/fortnox/connect", _wrap(connect), ADMIN),
    ("POST", r"/api/fortnox/finish", _wrap(finish), ADMIN),
    ("GET", r"/api/fortnox/callback", callback, None),
    ("POST", r"/api/fortnox/disconnect", _wrap(do_disconnect), ADMIN),
    ("POST", r"/api/fortnox/testforetag", _wrap(approve_test_db), ADMIN),
    ("POST", r"/api/fortnox/sync", _wrap(do_sync), STOCKADM + ("rec_ingredients",)),
    ("GET", r"/api/fortnox/articles", _wrap(articles), VIEW),
    ("POST", r"/api/fortnox/link-items", _wrap(link_items), STOCKADM),
    ("GET", r"/api/fortnox/sales", _wrap(sales), STOCKADM),
    ("PUT", r"/api/fortnox/sales", _wrap(sales_settings), STOCKADM),
    ("GET", r"/api/fortnox/orders/(\d+)", _wrap(order_rows), STOCKADM),
    ("GET", r"/api/fortnox/sale-links", _wrap(list_sale_links), STOCKADM),
    ("POST", r"/api/fortnox/sale-links", _wrap(save_sale_link), STOCKADM),
    ("GET", r"/api/fortnox/customers", _wrap(customers), ("fx_customers",)),
    ("GET", r"/api/fortnox/customer-names", _wrap(customer_names), ("fx_customers", "rec_edit")),
    ("GET", r"/api/fortnox/invoices", _wrap(invoices), ("fx_invoices",)),
    ("GET", r"/api/fortnox/invoices/(\d+)", _wrap(invoice_rows), ("fx_invoices",)),
    ("GET", r"/api/fortnox/invoices/(\d+)/files", _wrap(invoice_files), ("fx_invoices",)),
    ("GET", r"/api/fortnox/files/([A-Za-z0-9_-]{1,80})", _wrap(file_get), ("fx_invoices",)),
]
