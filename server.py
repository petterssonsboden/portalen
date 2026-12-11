#!/usr/bin/env python3
"""
Lagersaldo – enkel lagerapp för det lokala intranätet.

Kräver bara Python 3.9 eller senare (inga extra paket).
Start:   python server.py              (port 8080)
         python server.py --port 80
Data sparas i lager.db (SQLite) i samma mapp.
"""
import argparse
import csv
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import sys
import threading

import report
import recipes
import fortnox
import skylt
import salj
import insikter
import crm
import budget
import modules
import notify
import workspace
import delivery
import ringlista
import quality
import profit
import systatus
import books
import control
import plock
import prislista
import direktorder
import mcp
import itemprop
import ordermejl
import saljaktivitet
import kampanj
import kampanjorder
import kampanjkalk
import prodbesked
import reclink
import artkind
import listning
import arenden
import marknad
import sakerhet
import overskott
import shoppen
import saljmote
import uppdatering
import sysmap
import costsup
import prognos
import datapaket
import haccp
import env
import backup
import restart
import mgmt
import sales
import devcenter
import worklist
import kpi
import display
import time
from datetime import datetime
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("LAGER_DB", os.path.join(BASE, "lager.db"))
STATIC = os.path.join(BASE, "static")
SEED = os.path.join(BASE, "seed_data.json")
SESSION_HOURS = 12
COOKIE = "lager_session"

db_lock = threading.RLock()
_conn = None


# --------------------------------------------------------------------------- databas
def db():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA foreign_keys = ON")
        _conn.execute("PRAGMA journal_mode = WAL")
    return _conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  username TEXT UNIQUE NOT NULL COLLATE NOCASE,
  display_name TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL CHECK (role IN ('admin','user','counter')),
  pw_hash TEXT NOT NULL,
  must_change INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires REAL NOT NULL
);
-- inloggningar (lyckade och misslyckade) för admin
CREATE TABLE IF NOT EXISTS login_log (
  id INTEGER PRIMARY KEY,
  user_id INTEGER,
  username TEXT NOT NULL DEFAULT '',
  ts TEXT NOT NULL,
  ip TEXT NOT NULL DEFAULT '',
  ok INTEGER NOT NULL DEFAULT 1,
  agent TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_login_user ON login_log(user_id, ts);
CREATE TABLE IF NOT EXISTS categories (
  id INTEGER PRIMARY KEY,
  name TEXT UNIQUE NOT NULL,
  sort INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY,
  category_id INTEGER NOT NULL REFERENCES categories(id),
  name TEXT NOT NULL,
  usage TEXT NOT NULL DEFAULT '',
  article_no TEXT NOT NULL DEFAULT '',
  supplier TEXT NOT NULL DEFAULT '',
  unit TEXT NOT NULL DEFAULT '',
  location TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  quantity REAL NOT NULL DEFAULT 0,
  price REAL NOT NULL DEFAULT 0,
  min_qty REAL,
  needs_price INTEGER NOT NULL DEFAULT 0,
  recipe_price REAL,
  needs_review INTEGER NOT NULL DEFAULT 0,
  reviewed_by INTEGER REFERENCES users(id),
  reviewed_at TEXT,
  remove_by INTEGER REFERENCES users(id),
  remove_at TEXT,
  remove_reason TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT,
  active INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT,
  updated_by INTEGER REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_items_cat ON items(category_id);
-- lagerplatser: samma artikel kan ligga på flera platser med eget saldo (items.quantity = summan)
CREATE TABLE IF NOT EXISTS item_places (
  id INTEGER PRIMARY KEY,
  item_id INTEGER NOT NULL REFERENCES items(id),
  location TEXT NOT NULL DEFAULT '',
  quantity REAL NOT NULL DEFAULT 0,
  sort INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_places_item ON item_places(item_id);
CREATE TABLE IF NOT EXISTS changes (
  id INTEGER PRIMARY KEY,
  item_id INTEGER NOT NULL REFERENCES items(id),
  user_id INTEGER REFERENCES users(id),
  ts TEXT NOT NULL,
  kind TEXT NOT NULL,
  old_qty REAL,
  new_qty REAL,
  comment TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_changes_item ON changes(item_id);
CREATE INDEX IF NOT EXISTS idx_changes_ts ON changes(ts);
CREATE TABLE IF NOT EXISTS price_history (
  id INTEGER PRIMARY KEY,
  item_id INTEGER NOT NULL REFERENCES items(id),
  ts TEXT NOT NULL,
  price REAL NOT NULL,
  user_id INTEGER REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_price_item ON price_history(item_id, ts);
CREATE TABLE IF NOT EXISTS reset_requests (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  token_hash TEXT NOT NULL,
  created_at TEXT NOT NULL,
  ip TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',
  temp_pw TEXT,
  decided_by INTEGER REFERENCES users(id),
  decided_at TEXT
);
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL DEFAULT ''
);
"""


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()
    return f"pbkdf2${salt}${h}"


def check_pw(pw, stored):
    try:
        _, salt, _h = stored.split("$")
    except ValueError:
        return False
    return hmac.compare_digest(hash_pw(pw, salt), stored)


ROLES = ("admin", "user", "counter")

# Behörigheter som admin kryssar i per behörighetsgrupp. "modes" = tre lägen (aldrig / bara inventeringsdagen / alltid).
PERM_DEFS = [
    {"section": "Lager", "perms": [
        {"key": "stock_view", "label": "Se lagret och saldon"},
        {"key": "stock_move", "label": "Ta ut och lägga in"},
        {"key": "count", "label": "Inventera (registrera räknat saldo)", "modes": True},
        {"key": "item_create", "label": "Lägga upp nya artiklar (utan pris)", "modes": True},
        {"key": "see_prices", "label": "Se priser och lagervärde"},
        {"key": "view_log", "label": "Se ändringsloggen"},
        {"key": "manage_stock", "label": "Administrera lagret: priser, redigera/ta bort artiklar, kategorier, export (godkänner också ändringsförslag)"},
        {"key": "forecast", "label": "Se orderprognosen för produktionen (antal per artikel och dag – inga priser)"},
        {"key": "prod_commit", "label": "Produktionsbesked: lämna besked om hur mycket som får säljas per artikel och leveransvecka"},
        {"key": "item_approve", "label": "Godkänna personalens ändringsförslag på artiklar (namn, art.nr, leverantör, plats) – ser inga priser"},
        {"key": "inventory_admin", "label": "Inventering och revisorsrapport: välja inventeringsdag, avvikelser, rapport"},
    ]},
    {"section": "Recept", "perms": [
        {"key": "rec_view", "label": "Se recept och skriva ut satsningslistor"},
        {"key": "rec_edit", "label": "Skapa och ändra recept"},
        {"key": "rec_ingredients", "label": "Hantera ingredienser: näringsvärden, priser, koppling till lagret"},
    ]},
    {"section": "Sälj", "perms": [
        {"key": "sale", "label": "Sälj: erbjudanden till kunder och säljinsikter (inställningar för e-post och AI är bara för admin)"},
        {"key": "crm_assign", "label": "Fördela kunder mellan säljare, hantera säljare och kundklassificering"},
        {"key": "calls", "label": "Ringlista: arbeta med defektering (dagens lista, kö, registrera kontakter)"},
        {"key": "calls_profiles", "label": "Ringlista: ändra kundprofiler (ringdagar, ringtid, kontakter, ansvarig, lägga till/ta bort, massändring)"},
        {"key": "calls_delivery", "label": "Ringlista: leveransformer, orderstopp, terminaler och leveranskalender"},
        {"key": "calls_import", "label": "Ringlista: importera Excel-ringlistan och ångra import"},
        {"key": "mkt_plan", "label": "Marknadsplan: lägga in och ändra aktiviteter (demo, lansering, publicering, utskick)"},
        {"key": "calls_admin", "label": "Ringlista: administratör (allt ovan + förbättringsförslag och fördela kunder i dagens lista)"},
    ]},
    {"section": "Kvalitet", "perms": [
        {"key": "quality_admin", "label": "Kvalitet: HACCP-inventering och granskningspunkter"},
    ]},
    {"section": "Ledning", "perms": [
        {"key": "mgmt_view", "label": "Ledningsvyer: individuella säljarresultat, lönsamhet, privata ledningsskärmar"},
        {"key": "budget_admin", "label": "Hantera budget och försäljningsmål"},
        {"key": "profit", "label": "Lönsamhet: marginaler, produktkalkyler, kostnader och förbättringslista (känsligt – visas aldrig på skärmar eller i kundportalen)"},
        {"key": "display_admin", "label": "Hantera informationsskärmar (profiler, kiosk-PC, koppla/återkalla)"},
    ]},
    {"section": "Fortnox", "perms": [
        {"key": "fx_invoices", "label": "Se leverantörsfakturor från Fortnox"},
        {"key": "fx_customers", "label": "Se kunder från Fortnox"},
    ]},
]
MODE_PERMS = {"count", "item_create"}
ALL_PERMS = set()
for _sec in PERM_DEFS:
    for _p in _sec["perms"]:
        if _p.get("modes"):
            ALL_PERMS |= {_p["key"] + "_day", _p["key"] + "_always"}
        else:
            ALL_PERMS.add(_p["key"])
ADMIN_GROUP = 1
ADMIN_PERMS = frozenset(ALL_PERMS | {"manage_users"})
PERM_LABEL = {p["key"]: p["label"] for _sec in PERM_DEFS for p in _sec["perms"]}
PERM_LABEL["manage_users"] = "Admin (användare och behörigheter)"
# En bred behörighet ger automatiskt de smalare (befintliga grupper med "calls_admin" fungerar som förut).
PERM_IMPLIES = {"calls_admin": {"calls_profiles", "calls_delivery", "calls_import"}, "manage_stock": {"item_approve"}}
# Det här kan bara Admin-gruppen göra (visas i behörighetsöversikten).
ADMIN_ONLY = ["Användare och behörighetsgrupper", "Moduler (slå på/av)", "Drift och säkerhetskopior", "Fortnox-anslutning och behörighetstest",
              "Min arbetsyta och utvecklingscentret", "Temperaturskyltens inställningar", "Recept: dölja, original och återställning"]


def perm_denied(allowed):
    """Felmeddelande som säger vilken behörighet som saknas och var den sätts."""
    allowed = [a for a in ((allowed,) if isinstance(allowed, str) else allowed) if a not in ("admin", "manage_users")]
    if not allowed:
        return "Det här kan bara Admin göra."
    base = lambda a: a.rsplit("_", 1)[0] if a.endswith(("_day", "_always")) else a
    names = list(dict.fromkeys(f"”{PERM_LABEL.get(base(a), a)}”" for a in allowed))
    return (f"Du saknar behörigheten {' eller '.join(names[:2])}. "
            "En administratör lägger till den under Användare → Behörighetsöversikt.")

DEFAULT_GROUPS = [
    (1, "Admin", sorted(ADMIN_PERMS)),
    (2, "Produktionschef", ["stock_view", "stock_move", "count_always", "item_create_always", "see_prices",
                            "view_log", "manage_stock", "inventory_admin",
                            "rec_view", "rec_edit", "rec_ingredients", "fx_invoices", "fx_customers"]),
    (3, "Tillverkning", ["stock_view", "stock_move", "count_always", "item_create_always", "rec_view"]),
    (4, "Paketeringsansvarig", ["stock_view", "stock_move", "count_always", "item_create_always", "view_log",
                                "rec_view"]),
    (5, "Paketering", ["stock_view", "stock_move", "count_day"]),
    (6, "Sälj", ["stock_view", "sale"]),  # ser lagersaldot och Sälj-delen
    (7, "Inventerare", ["stock_view", "count_day", "item_create_day", "view_log"]),
]
OLD_ROLE_GROUP = {"admin": 1, "user": 3, "counter": 7}

_perm_cache = {}


_ug_cache = {}  # user_id -> grupper


def groups_of(u):
    """Alla behörighetsgrupper användaren tillhör (huvudgruppen först)."""
    uid = u["id"]
    if uid not in _ug_cache:
        with db_lock:
            extra = [r[0] for r in db().execute("SELECT group_id FROM user_groups WHERE user_id=? ORDER BY rowid", (uid,))]
        gid = u["group_id"] if "group_id" in u.keys() else None
        _ug_cache[uid] = tuple(dict.fromkeys(([gid] if gid else []) + extra))
    return _ug_cache[uid]


def perms_of(u):
    gids = groups_of(u)
    if ADMIN_GROUP in gids or (not gids and u["role"] == "admin"):
        return ADMIN_PERMS
    out = set()
    for gid in gids:  # en användare i flera grupper får alla gruppernas behörigheter
        if gid not in _perm_cache:
            with db_lock:
                r = db().execute("SELECT perms FROM perm_groups WHERE id=?", (gid,)).fetchone()
            _perm_cache[gid] = frozenset(json.loads(r[0])) if r else frozenset()
        out |= _perm_cache[gid]
    for k, more in PERM_IMPLIES.items():
        if k in out:
            out |= more
    return frozenset(out)


def can(u, p):
    return p in perms_of(u)


def can_mode(u, key):
    """Lägesbehörighet (count / item_create): alltid, eller bara på inventeringsdagen."""
    if can(u, key + "_always"):
        return True
    return can(u, key + "_day") and get_setting("inventory_date") == today()


def migrate_groups(c):
    c.execute("""CREATE TABLE IF NOT EXISTS perm_groups (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, perms TEXT NOT NULL DEFAULT '[]', sort INTEGER NOT NULL DEFAULT 0)""")
    if "group_id" not in {r[1] for r in c.execute("PRAGMA table_info(users)")}:
        c.execute("ALTER TABLE users ADD COLUMN group_id INTEGER REFERENCES perm_groups(id)")
    if c.execute("SELECT COUNT(*) FROM perm_groups").fetchone()[0] == 0:
        for i, (gid, name, perms) in enumerate(DEFAULT_GROUPS):
            c.execute("INSERT INTO perm_groups(id,name,perms,sort) VALUES(?,?,?,?)", (gid, name, json.dumps(perms), i))
    for role, gid in OLD_ROLE_GROUP.items():
        c.execute("UPDATE users SET group_id=? WHERE group_id IS NULL AND role=?", (gid, role))
    # flera grupper per användare
    c.execute("CREATE TABLE IF NOT EXISTS user_groups (user_id INTEGER NOT NULL, group_id INTEGER NOT NULL, PRIMARY KEY (user_id, group_id))")
    c.execute("INSERT OR IGNORE INTO user_groups(user_id,group_id) SELECT id, group_id FROM users WHERE group_id IS NOT NULL")
    # Sälj-gruppen: bara lagersaldo (utan priser) och Sälj-delen (en gång)
    if c.execute("SELECT 1 FROM settings WHERE key='grp_sale_v1'").fetchone() is None:
        c.execute("UPDATE perm_groups SET perms=? WHERE name='Sälj'", (json.dumps(["stock_view", "sale"]),))
        c.execute("INSERT INTO settings(key,value) VALUES('grp_sale_v1','1')")
ROLE_NAMES = {"admin": "Administratör", "user": "Användare", "counter": "Inventerare"}


def migrate_roles(c):
    """Äldre databaser tillät bara rollerna admin/user – bygg om tabellen så att 'counter' tillåts."""
    r = c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
    if not r or "counter" in r[0]:
        return
    c.commit()
    c.execute("PRAGMA foreign_keys = OFF")
    c.executescript("""
    BEGIN;
    CREATE TABLE users_new (
      id INTEGER PRIMARY KEY,
      username TEXT UNIQUE NOT NULL COLLATE NOCASE,
      display_name TEXT NOT NULL DEFAULT '',
      role TEXT NOT NULL CHECK (role IN ('admin','user','counter')),
      pw_hash TEXT NOT NULL,
      must_change INTEGER NOT NULL DEFAULT 0,
      active INTEGER NOT NULL DEFAULT 1,
      created_at TEXT NOT NULL
    );
    INSERT INTO users_new SELECT id, username, display_name, role, pw_hash, must_change, active, created_at FROM users;
    DROP TABLE users;
    ALTER TABLE users_new RENAME TO users;
    COMMIT;
    """)
    c.execute("PRAGMA foreign_keys = ON")


def project_status(h, u):
    """Projektdashboard: läser project-status.json, CHANGELOG.md och TEST_REPORT.md från kodbasen (bara admin)."""
    def rd(name):
        try:
            with open(os.path.join(BASE, name), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""
    try:
        st = json.loads(rd("project-status.json") or "{}")
    except ValueError:
        st = {"error": "project-status.json kunde inte läsas"}
    try:
        mtime = datetime.fromtimestamp(os.path.getmtime(os.path.join(BASE, "project-status.json"))).strftime("%Y-%m-%d %H:%M")
    except OSError:
        mtime = None
    h.send_json({"status": st, "file_updated": mtime, "changelog": rd("CHANGELOG.md")[:20000], "tests": rd("TEST_REPORT.md")[:20000]})


def init_db():
    with db_lock:
        c = db()
        migrate_roles(c)
        c.executescript(SCHEMA)
        cols = {r[1] for r in c.execute("PRAGMA table_info(items)")}
        if "needs_price" not in cols:
            c.execute("ALTER TABLE items ADD COLUMN needs_price INTEGER NOT NULL DEFAULT 0")
            c.execute("UPDATE items SET needs_price=1 WHERE price=0 AND active=1")
        if "created_by" not in cols:
            c.execute("ALTER TABLE items ADD COLUMN created_by INTEGER REFERENCES users(id)")
        if "needs_review" not in cols:
            c.execute("ALTER TABLE items ADD COLUMN needs_review INTEGER NOT NULL DEFAULT 0")
            c.execute("ALTER TABLE items ADD COLUMN reviewed_by INTEGER REFERENCES users(id)")
            c.execute("ALTER TABLE items ADD COLUMN reviewed_at TEXT")
            # artiklar som personalen redan lagt upp och som väntar på pris räknas som nya
            c.execute("UPDATE items SET needs_review=1 WHERE needs_price=1 AND created_by IS NOT NULL AND active=1")
        if "recipe_price" not in cols:
            # receptpris: används i receptkalkylen. Tomt = samma som lagerpriset
            c.execute("ALTER TABLE items ADD COLUMN recipe_price REAL")
        if "recipe_price_at" not in {r[1] for r in c.execute("PRAGMA table_info(items)")}:
            c.execute("ALTER TABLE items ADD COLUMN recipe_price_at TEXT")  # när receptpriset senast sparades
        ccols = {r[1] for r in c.execute("PRAGMA table_info(changes)")}
        if "place_id" not in ccols:
            c.execute("ALTER TABLE changes ADD COLUMN place_id INTEGER")
            c.execute("ALTER TABLE changes ADD COLUMN place_old REAL")
            c.execute("ALTER TABLE changes ADD COLUMN place_new REAL")
        ucols = {r[1] for r in c.execute("PRAGMA table_info(users)")}
        if "last_seen" not in ucols:
            c.execute("ALTER TABLE users ADD COLUMN last_seen TEXT")
        if "merged_into" not in cols:
            c.execute("ALTER TABLE items ADD COLUMN merged_into INTEGER")
        if "remove_by" not in cols:
            c.execute("ALTER TABLE items ADD COLUMN remove_by INTEGER REFERENCES users(id)")
            c.execute("ALTER TABLE items ADD COLUMN remove_at TEXT")
            c.execute("ALTER TABLE items ADD COLUMN remove_reason TEXT")
        if "created_at" not in cols:
            c.execute("ALTER TABLE items ADD COLUMN created_at TEXT")
        if "deleted" not in {r[1] for r in c.execute("PRAGMA table_info(users)")}:
            c.execute("ALTER TABLE users ADD COLUMN deleted INTEGER NOT NULL DEFAULT 0")
        migrate_groups(c)
        recipes.init(sys.modules[__name__], c, os.path.join(BASE, "seed_recipes.json"))
        fortnox.init(sys.modules[__name__], c)
        skylt.init(sys.modules[__name__], c)
        salj.init(sys.modules[__name__], c)
        insikter.init(sys.modules[__name__], c)
        crm.init(sys.modules[__name__], c)
        budget.init(sys.modules[__name__], c)
        modules.init(sys.modules[__name__], c)
        notify.init(sys.modules[__name__], c)
        workspace.init(sys.modules[__name__], c)
        delivery.init(sys.modules[__name__], c)
        ringlista.init(sys.modules[__name__], c)
        quality.init(sys.modules[__name__], c)
        profit.init(sys.modules[__name__], c)
        systatus.init(sys.modules[__name__], c)
        books.init(sys.modules[__name__], c)
        control.init(sys.modules[__name__], c)
        plock.init(sys.modules[__name__], c)
        prislista.init(sys.modules[__name__], c)
        direktorder.init(sys.modules[__name__], c)
        mcp.init(sys.modules[__name__], c)
        itemprop.init(sys.modules[__name__], c)
        ordermejl.init(sys.modules[__name__], c)
        saljaktivitet.init(sys.modules[__name__], c)
        kampanj.init(sys.modules[__name__], c)
        kampanjorder.init(sys.modules[__name__], c)
        kampanjkalk.init(sys.modules[__name__], c)
        prodbesked.init(sys.modules[__name__], c)
        reclink.init(sys.modules[__name__], c)
        artkind.init(sys.modules[__name__], c)
        listning.init(sys.modules[__name__], c)
        arenden.init(sys.modules[__name__], c)
        marknad.init(sys.modules[__name__], c)
        sakerhet.init(sys.modules[__name__], c)
        overskott.init(sys.modules[__name__], c)
        shoppen.init(sys.modules[__name__], c)
        saljmote.init(sys.modules[__name__], c)
        uppdatering.init(sys.modules[__name__], c)
        sysmap.init(sys.modules[__name__], c)
        costsup.init(sys.modules[__name__], c)
        prognos.init(sys.modules[__name__], c)
        datapaket.init(sys.modules[__name__], c)
        haccp.init(sys.modules[__name__], c)
        backup.init(sys.modules[__name__], c)
        restart.init(sys.modules[__name__], c)
        mgmt.init(sys.modules[__name__], c)
        sales.init(sys.modules[__name__], c)
        devcenter.init(sys.modules[__name__], c)
        worklist.init(sys.modules[__name__], c)
        kpi.init(sys.modules[__name__], c)
        display.init(sys.modules[__name__], c)
        if not c.execute("SELECT 1 FROM settings WHERE key='perm_v2'").fetchone():
            # nya Fortnox-behörigheter till befintliga standardgrupper (Produktionschef, Sälj)
            for gid, add in ((2, ["fx_invoices", "fx_customers"]),):  # Sälj-gruppen: bara lagersaldo + Sälj
                r = c.execute("SELECT perms FROM perm_groups WHERE id=?", (gid,)).fetchone()
                if r:
                    c.execute("UPDATE perm_groups SET perms=? WHERE id=?",
                              (json.dumps(sorted(set(json.loads(r[0])) | set(add))), gid))
            c.execute("INSERT INTO settings(key,value) VALUES('perm_v2','1')")
        first_run = c.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
        if c.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 0 and os.path.exists(SEED):
            data = json.load(open(SEED, encoding="utf-8"))
            # Importen dateras till inventeringsdagen så att rapporter per det datumet stämmer med Excel-filen
            mt = re.search(r"(\d{4}-\d{2}-\d{2})", data.get("source", ""))
            ts = (mt.group(1) + " 23:59:59") if mt else now()
            for i, cat in enumerate(data["categories"]):
                cid = c.execute("INSERT INTO categories(name, sort) VALUES(?,?)", (cat["name"], i)).lastrowid
                for it in cat["items"]:
                    iid = c.execute(
                        "INSERT INTO items(category_id,name,usage,article_no,supplier,unit,location,note,"
                        "quantity,price,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (cid, it["name"], it["usage"], it["article_no"], it["supplier"], it["unit"],
                         it["location"], it["note"], it["quantity"], it["price"], ts)).lastrowid
                    c.execute("INSERT INTO changes(item_id,user_id,ts,kind,old_qty,new_qty,comment) "
                              "VALUES(?,?,?,?,?,?,?)",
                              (iid, None, ts, "import", None, it["quantity"], data.get("source", "Import")))
                    c.execute("INSERT INTO price_history(item_id,ts,price) VALUES(?,?,?)", (iid, ts, it["price"]))
            c.execute("UPDATE items SET needs_price=1 WHERE price=0")
            print(f"Läste in startdata från {os.path.basename(SEED)}.")
        # Artiklar utan prishistorik (äldre databaser) får sitt nuvarande pris från första ändringen
        c.execute("INSERT INTO price_history(item_id,ts,price) "
                  "SELECT i.id, COALESCE((SELECT MIN(ts) FROM changes ch WHERE ch.item_id=i.id), ?), i.price "
                  "FROM items i WHERE NOT EXISTS (SELECT 1 FROM price_history p WHERE p.item_id=i.id)", (now(),))
        if first_run:
            pw = secrets.token_urlsafe(9)
            c.execute("INSERT INTO users(username,display_name,role,group_id,pw_hash,must_change,created_at) "
                      "VALUES('admin','Administratör','admin',1,?,1,?)", (hash_pw(pw), now()))
            out = sys.__stdout__   # lösenordet skrivs bara till konsolen, aldrig till logs/app.log (granskningen F12)
            print("=" * 60, file=out)
            print("  Första start – ett adminkonto har skapats:", file=out)
            print("    Användarnamn: admin", file=out)
            print(f"    Lösenord:     {pw}", file=out)
            print("  Du ombeds byta lösenord vid första inloggningen.", file=out)
            print("=" * 60, file=out)
            print("Första start: adminkonto skapat (lösenordet visades i konsolen).")
        c.commit()


def get_setting(key, default=""):
    with db_lock:
        r = db().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def deviation_pct():
    try:
        return float(get_setting("deviation_pct", "25") or 25)
    except ValueError:
        return 25.0


def today():
    return datetime.now().strftime("%Y-%m-%d")


def inv_scope():
    """Kategorier som ingår i inventeringen (set med id), eller None = hela lagret."""
    raw = get_setting("inventory_categories", "")
    if not raw:
        return None
    try:
        ids = {int(x) for x in json.loads(raw)}
    except (ValueError, TypeError):
        return None
    return ids or None


def scope_sql(alias="i"):
    sc = inv_scope()
    if sc is None:
        return "", []
    return f" AND {alias}.category_id IN ({','.join('?' * len(sc))})", sorted(sc)


def day_limited(u, key):
    """True om användaren bara får (key) på inventeringsdagen – då gäller inventeringens omfattning."""
    return not can(u, key + "_always") and can(u, key + "_day") and not can(u, "manage_stock")


def counted_on(day):
    """Id:n för artiklar som inventerats (räknats) under en viss dag.
    En artikel med flera lagerplatser räknas som klar först när alla platser är räknade."""
    if not day:
        return set()
    with db_lock:
        c = db()
        seen = {}
        for r in c.execute("SELECT item_id, place_id FROM changes WHERE kind='inventering' AND substr(ts,1,10)=?", (day,)):
            seen.setdefault(r[0], set()).add(r[1])
        need = {}
        for r in c.execute("SELECT item_id, id FROM item_places"):
            need.setdefault(r[0], set()).add(r[1])
    return {iid for iid, ps in seen.items() if iid not in need or need[iid] <= ps}


def counted_places(day):
    if not day:
        return set()
    with db_lock:
        return {r[0] for r in db().execute("SELECT DISTINCT place_id FROM changes WHERE kind='inventering' "
                                           "AND place_id IS NOT NULL AND substr(ts,1,10)=?", (day,))}


def places_map(ids=None):
    """item_id -> lista med lagerplatser."""
    with db_lock:
        sql = "SELECT id, item_id, location, quantity FROM item_places"
        args = []
        if ids is not None:
            ids = list(ids)
            if not ids:
                return {}
            sql += f" WHERE item_id IN ({','.join('?' * len(ids))})"
            args = ids
        out = {}
        for r in db().execute(sql + " ORDER BY sort, id", args):
            out.setdefault(r["item_id"], []).append({"id": r["id"], "location": r["location"], "quantity": r["quantity"]})
    return out


def sync_places(c, iid):
    """Efter ändring av platser: artikelns totalsaldo och platstext följer platserna."""
    ps = c.execute("SELECT location, quantity FROM item_places WHERE item_id=? ORDER BY sort, id", (iid,)).fetchall()
    if not ps:
        return
    total = round(sum(p["quantity"] for p in ps), 4)
    loc = ", ".join(p["location"] or "–" for p in ps)[:300]
    c.execute("UPDATE items SET quantity=?, location=? WHERE id=?", (total, loc, iid))


def ensure_places(c, iid):
    """Gör om en artikel med ett saldo till en artikel med lagerplatser (första platsen = nuvarande)."""
    if c.execute("SELECT 1 FROM item_places WHERE item_id=?", (iid,)).fetchone():
        return
    r = c.execute("SELECT location, quantity FROM items WHERE id=?", (iid,)).fetchone()
    c.execute("INSERT INTO item_places(item_id,location,quantity,sort) VALUES(?,?,?,0)", (iid, r["location"] or "", r["quantity"]))


def normname(n):
    return re.sub(r"[^a-zåäö0-9]+", " ", (n or "").lower()).strip()


def fmtq(x):
    return ("%.4f" % x).rstrip("0").rstrip(".").replace(".", ",") if x is not None else ""


# --------------------------------------------------------------------------- hjälpare
class ApiError(Exception):
    def __init__(self, status, msg, extra=None):
        super().__init__(msg)
        self.status, self.msg, self.extra = status, msg, extra or {}


def num(v, field, allow_none=False):
    if v is None or v == "":
        if allow_none:
            return None
        raise ApiError(400, f"{field} saknas")
    try:
        return float(str(v).replace(",", ".").replace(" ", ""))
    except ValueError:
        raise ApiError(400, f"{field} måste vara ett tal")


def txt(d, key, maxlen=300):
    return str(d.get(key) or "").strip()[:maxlen]


ITEM_FIELDS = ("name", "usage", "article_no", "supplier", "unit", "location", "note")


def item_dict(r, admin, pm=None):
    d = {k: r[k] for k in ("id", "category_id", "name", "usage", "article_no", "supplier", "unit",
                           "location", "note", "quantity", "min_qty", "updated_at")}
    d["places"] = (pm if pm is not None else places_map([r["id"]])).get(r["id"], [])
    d["updated_by"] = r["updated_by_name"] if "updated_by_name" in r.keys() else None
    d["fx_article"] = r["fx_article"] if "fx_article" in r.keys() else None
    d["fx_factor"] = r["fx_factor"] if "fx_factor" in r.keys() else 1
    d["kg_per_unit"] = r["kg_per_unit"] if "kg_per_unit" in r.keys() else None  # förpackningens vikt, t.ex. 5 för en 5 kg-säck
    if r["remove_by"]:
        d["remove"] = {"by": r["remove_by_name"] if "remove_by_name" in r.keys() else None,
                       "at": r["remove_at"], "reason": r["remove_reason"] or ""}
    pr = itemprop.pending_map().get(r["id"])  # väntande ändringsförslag (namn, art.nr, leverantör, plats)
    if pr:
        d["props"] = pr
    if admin:
        d["price"] = r["price"]
        d["needs_price"] = bool(r["needs_price"])
        d["recipe_price"] = r["recipe_price"] if "recipe_price" in r.keys() else None
        keys0 = r.keys()
        # när priserna senast sparades (tomt "price_by" = import/systemet)
        d["price_at"] = r["price_at"] if "price_at" in keys0 else None
        d["price_by"] = r["price_by"] if "price_by" in keys0 else None
        d["recipe_price_at"] = r["recipe_price_at"] if "recipe_price_at" in keys0 else None
        if "price_auto" in keys0:
            d["price_auto"] = bool(r["price_auto"])
            try:
                d["price_calc"] = json.loads(r["price_calc"]) if r["price_calc"] and r["price_recipe_id"] else None
            except ValueError:
                d["price_calc"] = None
            d["price_from_recipe"] = bool(r["price_auto"] and d["price_calc"] and not d["price_calc"].get("error"))
        d["needs_review"] = bool(r["needs_review"])
        keys = r.keys()
        d["created_by"] = r["created_by_name"] if "created_by_name" in keys else None
        d["created_at"] = r["created_at"]
        d["reviewed_by"] = r["reviewed_by_name"] if "reviewed_by_name" in keys else None
        d["reviewed_at"] = r["reviewed_at"]
    return d


reset_attempts = {}  # ip -> (count, first_ts)
RESET_PENDING_HOURS = 24      # obesvarad begäran gäller i 24 timmar
RESET_COLLECT_MINUTES = 60    # godkänt lösenord kan hämtas i 60 minuter


def temp_password():
    """Lättläst tillfälligt lösenord, t.ex. 'hrkdm-4827' (inga tvetydiga tecken som l/1/o/0)."""
    letters, digits = "abcdefghjkmnpqrstuvwxyz", "23456789"
    return "".join(secrets.choice(letters) for _ in range(5)) + "-" + "".join(secrets.choice(digits) for _ in range(4))


def token_hash(tok):
    return hashlib.sha256(tok.encode()).hexdigest()


def expire_resets(c):
    c.execute("UPDATE reset_requests SET status='expired', temp_pw=NULL WHERE status='pending' AND created_at<?",
              (datetime.fromtimestamp(time.time() - RESET_PENDING_HOURS * 3600).strftime("%Y-%m-%d %H:%M:%S"),))
    c.execute("UPDATE reset_requests SET status='expired', temp_pw=NULL WHERE status='approved' AND decided_at<?",
              (datetime.fromtimestamp(time.time() - RESET_COLLECT_MINUTES * 60).strftime("%Y-%m-%d %H:%M:%S"),))


# --------------------------------------------------------------------------- HTTP
# Webbläsaren har stängt anslutningen innan svaret hann skickas (stängd flik, ny sida,
# avbruten hämtning). Inget fel i appen – loggas med en rad i stället för tracebacks och "500".
CLIENT_GONE = (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)


BANNER = os.environ.get("LAGER_BANNER", "").strip()   # svart rand överst på alla sidor, t.ex. på testkopian hos GleSYS


def add_banner(data):
    """Lägg in en svart rand överst i sidan (bara när LAGER_BANNER är satt) – så att ingen tar testkopian för den riktiga."""
    import html as _h
    bar = ('<div id="psTestBanner" style="position:sticky;top:0;left:0;right:0;z-index:2147483647;background:#000;color:#fff;'
           'font:600 13px/1.2 system-ui,sans-serif;text-align:center;padding:6px 10px;letter-spacing:.02em">'
           + _h.escape(BANNER) + '</div>').encode("utf-8")
    i = data.find(b"<body")
    if i < 0:
        return bar + data
    j = data.find(b">", i)
    return data[:j + 1] + bar + data[j + 1:] if j > 0 else data


class Handler(BaseHTTPRequestHandler):
    timeout = 120   # en anslutning som slutar skicka låser inte en tråd för alltid (granskningen F10)
    server_version = "Lagersaldo/1.0"

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except CLIENT_GONE:
            self.client_gone()

    def client_gone(self):
        """En rad i loggen när webbläsaren gått innan svaret skickats. Anslutningen stängs."""
        self.close_connection = True
        try:
            what = (self.command or "") + " " + urlparse(self.path or "").path
        except Exception:
            what = "?"
        sys.stderr.write("%s - %s: webbläsaren stängde anslutningen innan svaret skickats (ingen åtgärd behövs)\n"
                         % (self.address_string(), what.strip()))

    def log_message(self, fmt, *args):
        if "/api/" in (args[0] if args else ""):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    # ---- svar
    def end_headers(self):
        for k, v in sakerhet.security_headers(self):  # skyddsrubriker på alla svar (del 116)
            self.send_header(k, v)
        super().end_headers()

    def client_ip(self):
        return sakerhet.client_ip(self)

    def send_json(self, obj, status=200, headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_bytes(self, data, ctype, filename=None):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    # ---- session
    def session_hash(self):
        try:
            ck = SimpleCookie(self.headers.get("Cookie", ""))
        except Exception:
            return None
        return token_hash(ck[COOKIE].value) if COOKIE in ck and ck[COOKIE].value else None

    def current_user(self):
        tok = self.session_hash()
        if not tok:
            return None
        with db_lock:
            r = db().execute(
                "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
                "WHERE s.token=? AND s.expires>? AND u.active=1", (tok, time.time())).fetchone()
            if r and (r["last_seen"] or "") < datetime.fromtimestamp(time.time() - 60).strftime("%Y-%m-%d %H:%M:%S"):
                db().execute("UPDATE users SET last_seen=? WHERE id=?", (now(), r["id"]))  # senast aktiv, högst en gång per minut
                db().commit()
        return r

    def body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError(400, "Ogiltig längd")
        if n < 0:
            raise ApiError(400, "Ogiltig längd")
        if n > 1_000_000:
            raise ApiError(413, "För stor förfrågan")
        raw = self.rfile.read(n) if n else b"{}"
        try:
            return json.loads(raw or b"{}")
        except json.JSONDecodeError:
            raise ApiError(400, "Ogiltig JSON")

    # ---- routing
    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_PUT(self):
        self.dispatch("PUT")

    def do_DELETE(self):
        self.dispatch("DELETE")

    def dispatch(self, method):
        url = urlparse(self.path)
        path = url.path
        try:
            salj.public_guard(self, path)  # via den publika adressen nås bara beställningssidan
            modules.guard(path)  # avstängda moduler spärras på servern
            if not path.startswith("/api/"):
                if method != "GET":
                    raise ApiError(405, "Metod ej tillåten")
                if kampanjorder.static_blocked(self, path):  # kundinloggning: bara beställningssidan, aldrig resten av Portalen
                    self.send_response(302)
                    self.send_header("Location", "/bestallning")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                return self.serve_static(path)
            # undantag: e-postprogrammens "avregistrera med ett klick" (RFC 8058) skickar en vanlig POST utan vårt huvud
            one_click = method == "POST" and re.fullmatch(r"/api/bestall/[A-Za-z0-9_\-]{10,60}/avregistrera", path or "")
            if method != "GET" and not one_click and self.headers.get("X-Requested-With") != "lagerapp":
                raise ApiError(403, "Saknar säkerhetshuvud")
            if method != "GET":
                restart.mark_write()  # automatisk omstart väntar tills ingen sparat något på en stund
            self.query = {k: v[0] for k, v in parse_qs(url.query).items()}
            for (m, pattern, fn, role) in ROUTES:
                if m != method:
                    continue
                mt = re.fullmatch(pattern, path)
                if not mt:
                    continue
                user = None
                if role:
                    user = self.current_user()
                    if not user:
                        raise ApiError(401, "Inte inloggad")
                    if user["must_change"] and fn.__name__ not in ("me", "change_password", "logout"):
                        raise ApiError(403, "Du måste byta lösenord först")
                    if sakerhet.setup_needed(user) and fn not in sakerhet.SETUP_OK and fn.__name__ not in ("me", "change_password", "logout"):
                        raise ApiError(403, "Ställ in tvåstegsinloggning först")
                    if kampanjorder.is_customer(user):  # kundinloggning: bara egna beställningsrutter, oavsett ruttens behörighet
                        if fn not in kampanjorder.CUSTOMER_OK and fn.__name__ not in ("me", "change_password", "logout"):
                            raise ApiError(403, "Kundinloggningen når bara beställningssidan")
                    elif role != "any":
                        allowed = (role,) if isinstance(role, str) else role
                        allowed = ["manage_users" if a == "admin" else a for a in allowed]
                        ps = perms_of(user)
                        if not any(a in ps or (a in MODE_PERMS and (a + "_day" in ps or a + "_always" in ps))
                                   for a in allowed):
                            raise ApiError(403, perm_denied(allowed))
                res = fn(self, user, *[int(g) if g.isdigit() else g for g in mt.groups()])
                if method != "GET":
                    try:  # färdigvarors lagerpris följer recepten (självkostnad med lagerpriser)
                        recipes.refresh_finished_prices()
                    except Exception as e:
                        print("Kunde inte räkna färdigvarupriser:", e)
                return res
            raise ApiError(404, "Hittades inte")
        except CLIENT_GONE:
            self.client_gone()
        except ApiError as e:
            try:
                self.send_json({"error": e.msg, **getattr(e, "extra", {})}, e.status)
            except CLIENT_GONE:
                self.client_gone()
        except Exception as e:  # pragma: no cover
            import traceback
            traceback.print_exc()
            try:
                # felets text stannar i loggen – besökaren får inga detaljer om koden (granskningen F10)
                self.send_json({"error": "Serverfel – något gick fel. Försök igen eller kontakta administratören."}, 500)
            except CLIENT_GONE:
                self.client_gone()

    def serve_static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        if path == "/display" or path.startswith("/display/"):  # informationsskärmar (kiosk-PC)
            path = "/display.html"
        if path in ("/kampanj", "/admin/kampanj"):
            path = "/kampanj.html"
        if path in ("/admin/uppdatering", "/uppdatering"):   # knappen "Hämta ny version nu" (servern)
            path = "/uppdatering.html"
        if path in ("/saljmote", "/säljmöte"):
            path = "/saljmote.html"
        if path == "/shoppen":
            path = "/shoppen.html"
        if path in ("/overskott", "/admin/overskott"):
            path = "/overskott.html"
        if path in ("/marknad", "/marknadsplan"):
            path = "/marknad.html"
        if path in ("/arenden", "/admin/arenden", "/reklamationer"):
            path = "/arenden.html"
        if path in ("/listningar", "/admin/listningar"):
            path = "/listningar.html"
        if path in ("/prodbesked", "/produktionsbesked"):
            path = "/prodbesked.html"
        if path in ("/kampanjkalkyl", "/admin/kampanjkalkyl"):
            path = "/kampanjkalkyl.html"
        if path in ("/bestallning", "/kampanjorder"):
            path = "/kampanjorder.html"
        if path == "/kund":
            path = "/kund.html"
        if path == "/foljesedel":
            path = "/foljesedel.html"
        if path in ("/admin/mcp", "/admin/mcp-anslutningar"):   # MCP-anslutningar (bara admin ser innehållet)
            path = "/mcp.html"
        if path in ("/admin/sakerhet", "/admin/säkerhet", "/tvasteg"):   # säkerhet och tvåstegsinloggning (del 116)
            path = "/sakerhet.html"
        if path in ("/admin/system", "/admin/systemadministration"):   # samlad ingång till alla inställningar (bara admin ser innehållet)
            path = "/systemadmin.html"
        if path in ("/admin/kundinloggningar", "/kundinloggningar"):
            path = "/kundkonton.html"
        if path in ("/admin/systemoversikt", "/systemoversikt"):
            path = "/systemoversikt.html"
        if path in ("/dolj", "/skarmar/dolj"):  # mobilsida: visa bara loggan på alla skärmar
            path = "/dolj.html"
        if path == "/admin/ledning":
            path = "/ledning.html"
        if path == "/admin/development":
            path = "/development.html"
        if path in ("/admin/kontrollcenter", "/kontrollcenter"):
            path = "/control.html"
        if path in ("/direktorder", "/admin/direktorder"):  # direktorder: personalen skriver in en order (bara i Portalen än så länge)
            path = "/direktorder.html"
        if path in ("/prislista", "/admin/prislista"):  # prislista för personalen: PDF, Excel, mejl
            path = "/prislista.html"
        if path in ("/plocklista", "/admin/plocklista"):  # plocklista ur Portalens kopia (fungerar när Fortnox är nere)
            path = "/plocklista.html"
        if path in ("/admin/prognos", "/prognos"):
            path = "/prognos.html"
        if path in ("/ordermejl", "/salj/ordermejl"):
            path = "/ordermejl.html"
        if path in ("/admin/lonsamhet", "/admin/profit"):
            path = "/profit.html"
        if path in ("/admin/kvalitet/planer", "/admin/haccp"):
            path = "/haccp.html"
        if path in ("/admin/kvalitet", "/admin/quality"):
            path = "/quality.html"
        if path in ("/ringlista", "/salj/ringlista"):
            path = "/ringlista.html"
        if path in ("/admin/my-workspace", "/admin/arbetsyta"):
            path = "/workspace.html"
        if path == "/admin/budget":
            path = "/budget.html"
        if path in ("/admin/forsaljning", "/admin/fakturerat"):
            path = "/forsaljning.html"
        if path == "/admin/project-status":  # projektdashboard (data skyddas av /api/project-status)
            path = "/project-status.html"
        full = os.path.normpath(os.path.join(STATIC, path.lstrip("/")))
        if not full.startswith(STATIC) or not os.path.isfile(full):
            full = os.path.join(STATIC, "index.html")
        ext = os.path.splitext(full)[1]
        ctype = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
                 ".ico": "image/x-icon"}.get(ext, "application/octet-stream")
        with open(full, "rb") as f:
            data = f.read()
        if ext == ".html" and BANNER:
            data = add_banner(data)
        self.send_bytes(data, ctype)

    # ================================================================= API: auth
    def login(self, _u):
        d = self.body()
        ip = self.client_ip()
        uname = txt(d, "username", 60)
        with db_lock:
            u = db().execute("SELECT * FROM users WHERE username=? AND active=1", (uname,)).fetchone()
            known = bool(u) and db().execute(
                "SELECT 1 FROM login_log WHERE user_id=? AND ip=? AND ok=1 AND ts>? LIMIT 1",
                (u["id"], ip, datetime.fromtimestamp(time.time() - 90 * 86400).strftime("%Y-%m-%d"))).fetchone() is not None
        agent = str(self.headers.get("User-Agent") or "")[:200]
        cust = bool(u) and bool(kampanjorder.is_customer(u))
        gate = sakerhet.login_gate(ip, u["id"] if u else None, cust, known)
        if gate == "ip":
            raise ApiError(429, "För många misslyckade försök. Vänta 15 minuter.")
        if gate == "konto":
            raise ApiError(429, "För många misslyckade försök på det här kontot. Vänta 15 minuter" + (" eller be Petterssons om ett nytt lösenord." if cust else "."))
        if gate == "angrepp" and not sakerhet.mfa_on(u):
            raise ApiError(429, "Kontot är tillfälligt spärrat efter många felaktiga försök. Logga in från en dator eller telefon du använt förut, eller vänta.")
        pw_ok = bool(u) and check_pw(str(d.get("password") or ""), u["pw_hash"])
        mfa_bad = False
        if pw_ok and sakerhet.mfa_on(u):  # andra steget: kod från appen eller reservkod
            code = str(d.get("code") or "").strip()
            if not code:
                raise ApiError(401, "Skriv koden från appen", {"mfa": True})
            with db_lock:
                mfa_bad = not sakerhet.check_second_factor(db(), u, code)
                db().commit()
        if not pw_ok or mfa_bad:
            with db_lock:
                db().execute("INSERT INTO login_log(user_id,username,ts,ip,ok,agent) VALUES(?,?,?,?,0,?)",
                             (u["id"] if u else None, uname, now(), ip, agent))
                db().commit()
            time.sleep(0.5)
            raise ApiError(401, "Koden stämmer inte" if mfa_bad else "Fel användarnamn eller lösenord")
        sakerhet.login_ok(ip, u["id"])
        tok = secrets.token_urlsafe(32)
        with db_lock:
            c = db()
            c.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
            c.execute("INSERT INTO sessions VALUES(?,?,?)", (token_hash(tok), u["id"], time.time() + SESSION_HOURS * 3600))  # bara hashen sparas (F12)
            c.execute("INSERT INTO login_log(user_id,username,ts,ip,ok,agent) VALUES(?,?,?,?,1,?)",
                      (u["id"], u["username"], now(), ip, agent))
            c.execute("UPDATE users SET last_seen=? WHERE id=?", (now(), u["id"]))
            c.execute("DELETE FROM login_log WHERE ts<?", (datetime.fromtimestamp(time.time() - 400 * 86400).strftime("%Y-%m-%d"),))
            c.commit()
        cookie = f"{COOKIE}={tok}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_HOURS * 3600}{sakerhet.cookie_flags(self)}"
        self.send_json(self.me_data(u), headers={"Set-Cookie": cookie})

    def logout(self, u):
        th = self.session_hash()
        if th:
            with db_lock:
                db().execute("DELETE FROM sessions WHERE token=?", (th,))
                db().commit()
        self.send_json({"ok": True}, headers={"Set-Cookie": f"{COOKIE}=; Path=/; Max-Age=0{sakerhet.cookie_flags(self)}"})

    # ================================================================= API: glömt lösenord
    def reset_request(self, _u):
        d = self.body()
        ip = self.client_ip()
        cnt, first = reset_attempts.get(ip, (0, time.time()))
        if time.time() - first > 900:
            cnt, first = 0, time.time()
        if cnt >= 5:
            raise ApiError(429, "För många försök. Vänta en stund och försök igen.")
        reset_attempts[ip] = (cnt + 1, first)
        sakerhet.prune(reset_attempts, 900)
        if sakerhet.public_mode() and get_setting("reset_self_service", "") != "1":
            raise ApiError(403, "Be en administratör om ett nytt lösenord.")
        username = txt(d, "username", 60)
        tok, code = secrets.token_urlsafe(24), sakerhet.check_code()
        with db_lock:
            c = db()
            u = c.execute("SELECT * FROM users WHERE username=? AND active=1 AND deleted=0", (username,)).fetchone()
            if u:
                # En ny begäran avbryter INTE en annan som väntar: annars kan vem som helst byta ut någons begäran mot sin egen
                # (säkerhetsgranskningen 2026-12-10, F2). Administratören godkänner den vars kontrollkod personen läser upp.
                expire_resets(c)
                c.execute("INSERT INTO reset_requests(user_id,token_hash,created_at,ip,check_hash) VALUES(?,?,?,?,?)",
                          (u["id"], token_hash(tok), now(), ip, token_hash(sakerhet.norm_code(code))))
                c.commit()
            else:
                sakerhet.fake_reset(token_hash(tok))   # samma svar som för en riktig användare: avslöjar inte vilka namn som finns
        self.send_json({"token": tok, "username": u["username"] if u else username, "code": code})

    def reset_status(self, _u):
        d = self.body()
        tok = str(d.get("token") or "")
        with db_lock:
            c = db()
            expire_resets(c)
            r = c.execute("SELECT r.*, u.username FROM reset_requests r JOIN users u ON u.id=r.user_id "
                          "WHERE token_hash=?", (token_hash(tok),)).fetchone()
            if not r:
                if sakerhet.fake_reset_status(token_hash(tok)):
                    self.send_json({"status": "pending"}); return
                raise ApiError(404, "Begäran finns inte")
            out = {"status": r["status"], "username": r["username"]}
            if r["status"] == "approved" and r["temp_pw"]:
                out["password"] = r["temp_pw"]
                # lösenordet visas en gång – sedan raderas klartexten
                c.execute("UPDATE reset_requests SET status='collected', temp_pw=NULL WHERE id=?", (r["id"],))
            c.commit()
        self.send_json(out)

    def reset_cancel(self, _u):
        d = self.body()
        with db_lock:
            db().execute("UPDATE reset_requests SET status='cancelled', temp_pw=NULL "
                         "WHERE token_hash=? AND status='pending'", (token_hash(str(d.get("token") or "")),))
            db().commit()
        self.send_json({"ok": True})

    def reset_pending(self, u):
        with db_lock:
            c = db()
            expire_resets(c)
            c.commit()
            rows = c.execute(
                "SELECT r.id, r.created_at, r.ip, u.id AS user_id, u.username, u.display_name, u.role "
                "FROM reset_requests r JOIN users u ON u.id=r.user_id WHERE r.status='pending' "
                "ORDER BY r.id DESC").fetchall()
        self.send_json([dict(r) for r in rows])

    def reset_decide(self, u, rid, approve):
        d = self.body() if approve else {}
        with db_lock:
            c = db()
            expire_resets(c)
            r = c.execute("SELECT * FROM reset_requests WHERE id=? AND status='pending'", (rid,)).fetchone()
            if not r:
                raise ApiError(404, "Begäran finns inte längre (den kan ha gått ut eller avbrutits)")
            if r["user_id"] == u["id"]:
                raise ApiError(400, "Du kan inte godkänna din egen begäran")
            if approve and (not r["check_hash"] or not hmac.compare_digest(
                    token_hash(sakerhet.norm_code(d.get("code"))), r["check_hash"])):
                raise ApiError(400, "Kontrollkoden stämmer inte. Be personen läsa upp koden som visas på skärmen där begäran skickades.")
            if approve:
                c.execute("UPDATE reset_requests SET status='cancelled', temp_pw=NULL WHERE user_id=? AND status='pending' AND id<>?",
                          (r["user_id"], rid))
                pw = temp_password()
                c.execute("UPDATE users SET pw_hash=?, must_change=1 WHERE id=?", (hash_pw(pw), r["user_id"]))
                c.execute("DELETE FROM sessions WHERE user_id=?", (r["user_id"],))
                c.execute("UPDATE reset_requests SET status='approved', temp_pw=?, decided_by=?, decided_at=? WHERE id=?",
                          (pw, u["id"], now(), rid))
            else:
                c.execute("UPDATE reset_requests SET status='denied', decided_by=?, decided_at=? WHERE id=?",
                          (u["id"], now(), rid))
            c.commit()
        self.send_json({"ok": True})

    def reset_approve(self, u, rid):
        self.reset_decide(u, rid, True)

    def reset_deny(self, u, rid):
        self.reset_decide(u, rid, False)

    def admin_reset_password(self, u, uid):
        """Admin skapar ett nytt tillfälligt lösenord direkt (när personen står bredvid)."""
        with db_lock:
            c = db()
            t = c.execute("SELECT * FROM users WHERE id=? AND deleted=0", (uid,)).fetchone()
            if not t:
                raise ApiError(404, "Användaren finns inte")
            if t["id"] == u["id"]:
                raise ApiError(400, "Byt ditt eget lösenord via knappen Lösenord")
            pw = temp_password()
            c.execute("UPDATE users SET pw_hash=?, must_change=1 WHERE id=?", (hash_pw(pw), uid))
            c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            c.execute("UPDATE reset_requests SET status='cancelled', temp_pw=NULL "
                      "WHERE user_id=? AND status IN ('pending','approved')", (uid,))
            c.commit()
        self.send_json({"password": pw, "username": t["username"]})

    @staticmethod
    def user_public(u):
        return {"id": u["id"], "username": u["username"], "display_name": u["display_name"],
                "role": u["role"], "group_id": u["group_id"], "group_ids": list(groups_of(u)), "must_change": bool(u["must_change"]),
                "active": bool(u["active"])}

    def me_data(self, u):
        d = self.user_public(u)
        d["perms"] = sorted(perms_of(u))
        with db_lock:
            names = {r[0]: r[1] for r in db().execute("SELECT id, name FROM perm_groups")}
        d["group_name"] = " + ".join(names[g] for g in groups_of(u) if g in names)
        d["env"] = env.NAME
        d["customer_number"] = kampanjorder.is_customer(u) or ""
        d["mfa"] = sakerhet.mfa_on(u)
        d["mfa_setup"] = sakerhet.setup_needed(u)
        d["pw_min"] = sakerhet.min_password(u)
        return d

    def me(self, u):
        self.send_json(self.me_data(u))

    def change_password(self, u):
        d = self.body()
        if not check_pw(str(d.get("old") or ""), u["pw_hash"]):
            raise ApiError(400, "Nuvarande lösenord stämmer inte")
        new = str(d.get("new") or "")
        if new == str(d.get("old") or ""):
            raise ApiError(400, "Välj ett nytt lösenord – inte samma som förut")
        mn = sakerhet.min_password(u)
        if len(new) < mn:
            raise ApiError(400, f"Nytt lösenord måste ha minst {mn} tecken")
        if kampanjorder.is_customer(u) and (len(new) < 10 or new == u["username"] or new.isdigit()):
            raise ApiError(400, "Lösenordet måste ha minst 10 tecken och får inte vara bara siffror eller kundnumret")
        with db_lock:
            db().execute("UPDATE users SET pw_hash=?, must_change=0 WHERE id=?", (hash_pw(new), u["id"]))
            # andra inloggningar för samma konto avslutas – den här enheten fortsätter (granskningen F7)
            db().execute("DELETE FROM sessions WHERE user_id=? AND token<>?", (u["id"], self.session_hash() or ""))
            db().commit()
        self.send_json({"ok": True})

    # ================================================================= API: lager
    def list_categories(self, u):
        admin = can(u, "see_prices")
        with db_lock:
            rows = db().execute(
                "SELECT c.id, c.name, c.sort, COUNT(i.id) AS n, COALESCE(SUM(i.quantity*i.price),0) AS value, "
                "SUM(CASE WHEN i.min_qty IS NOT NULL AND i.quantity<=i.min_qty THEN 1 ELSE 0 END) AS low "
                "FROM categories c LEFT JOIN items i ON i.category_id=c.id AND i.active=1 "
                "GROUP BY c.id ORDER BY c.sort, c.name").fetchall()
        out = []
        for r in rows:
            d = {"id": r["id"], "name": r["name"], "sort": r["sort"], "count": r["n"], "low": r["low"] or 0}
            if admin:
                d["value"] = round(r["value"], 2)
            out.append(d)
        self.send_json(out)

    ITEM_SELECT = ("SELECT i.*, COALESCE(NULLIF(u.display_name,''), u.username) AS updated_by_name, "
                   "COALESCE(NULLIF(cu.display_name,''), cu.username) AS created_by_name, "
                   "COALESCE(NULLIF(ru.display_name,''), ru.username) AS reviewed_by_name, "
                   "COALESCE(NULLIF(xu.display_name,''), xu.username) AS remove_by_name, "
                   "(SELECT ph.ts FROM price_history ph WHERE ph.item_id=i.id ORDER BY ph.ts DESC, ph.id DESC LIMIT 1) AS price_at, "
                   "(SELECT COALESCE(NULLIF(pu.display_name,''), pu.username, NULLIF(ph.source,''), '') FROM price_history ph LEFT JOIN users pu ON pu.id=ph.user_id "
                   " WHERE ph.item_id=i.id ORDER BY ph.ts DESC, ph.id DESC LIMIT 1) AS price_by "
                   "FROM items i LEFT JOIN users u ON u.id=i.updated_by LEFT JOIN users cu ON cu.id=i.created_by "
                   "LEFT JOIN users ru ON ru.id=i.reviewed_by LEFT JOIN users xu ON xu.id=i.remove_by ")

    def list_items(self, u):
        q = self.query
        sql, args = self.ITEM_SELECT + "WHERE i.active=1", []
        if q.get("category"):
            sql += " AND i.category_id=?"
            args.append(int(q["category"]))
        if q.get("low"):
            sql += " AND i.min_qty IS NOT NULL AND i.quantity<=i.min_qty"
        if q.get("missing_price") and can(u, "manage_stock"):
            sql += " AND i.needs_price=1"
        if q.get("review") and can(u, "manage_stock"):
            sql += " AND i.needs_review=1"
        if q.get("remove") and can(u, "manage_stock"):
            sql += " AND i.remove_by IS NOT NULL"
        if q.get("proposals") and can(u, "item_approve"):
            ids = sorted(itemprop.pending_map()) or [0]
            sql += f" AND i.id IN ({','.join(str(int(x)) for x in ids)})"
        sql += " ORDER BY i.name COLLATE NOCASE"
        with db_lock:
            rows = db().execute(sql, args).fetchall()
        term = (q.get("q") or "").strip().lower()
        admin = can(u, "see_prices")
        inv_day = get_setting("inventory_date")
        done = counted_on(inv_day)
        done_today = done if inv_day == today() else counted_on(today())
        cp_today = counted_places(today())
        scope = inv_scope()
        pm = places_map()
        res = []
        for r in rows:
            if term:
                hay = " ".join(str(r[k] or "") for k in ITEM_FIELDS).lower()
                if not all(t in hay for t in term.split()):
                    continue
            if q.get("uncounted") and (r["id"] in done or (scope is not None and r["category_id"] not in scope)):
                continue
            d = item_dict(r, admin, pm)
            d["counted"] = r["id"] in done_today
            for pl in d["places"]:
                pl["counted"] = pl["id"] in cp_today
            res.append(d)
        self.send_json(res)

    def get_item_row(self, iid):
        r = db().execute(self.ITEM_SELECT + "WHERE i.id=?", (iid,)).fetchone()
        if not r or not r["active"]:
            raise ApiError(404, "Artikeln finns inte")
        return r

    def adjust(self, u, iid):
        d = self.body()
        mode = d.get("mode")
        val = num(d.get("value"), "Värde")
        comment = txt(d, "comment", 500)
        with db_lock:
            c = db()
            r = self.get_item_row(iid)
            old = r["quantity"]
            if mode == "delta" and not can(u, "stock_move"):
                raise ApiError(403, "Du har inte behörighet att ta ut eller lägga in")
            if mode == "set" and not can_mode(u, "count"):
                inv_day = get_setting("inventory_date")
                if can(u, "count_day"):
                    raise ApiError(403, "Inventeringen är inte öppen idag." +
                                   (f" Inventeringsdag: {inv_day}." if inv_day else " Ingen inventeringsdag är vald."))
                raise ApiError(403, "Du har inte behörighet att inventera")
            if mode == "set" and day_limited(u, "count"):
                sc = inv_scope()
                if sc is not None and r["category_id"] not in sc:
                    raise ApiError(403, "Den här kategorin ingår inte i dagens inventering")
            if mode == "set":
                new, kind = val, "inventering"
            elif mode == "delta":
                if val == 0:
                    raise ApiError(400, "Ändringen kan inte vara 0")
                new, kind = old + val, ("in" if val > 0 else "ut")
            else:
                raise ApiError(400, "Okänt läge")
            new = round(new, 4)
            place = None
            if c.execute("SELECT 1 FROM item_places WHERE item_id=?", (iid,)).fetchone():
                pid = int(d.get("place_id") or 0)
                place = c.execute("SELECT * FROM item_places WHERE id=? AND item_id=?", (pid, iid)).fetchone()
                if not place:
                    raise ApiError(400, "Välj vilken lagerplats det gäller")
                pold = place["quantity"]
                pnew = round(val if mode == "set" else pold + val, 4)
                if pnew < 0:
                    raise ApiError(400, f"Saldot på platsen kan inte bli negativt (nuvarande: {pold:g})")
                c.execute("UPDATE item_places SET quantity=? WHERE id=?", (pnew, pid))
                sync_places(c, iid)
                new = c.execute("SELECT quantity FROM items WHERE id=?", (iid,)).fetchone()[0]
                c.execute("UPDATE items SET updated_at=?, updated_by=? WHERE id=?", (now(), u["id"], iid))
                note = f"Plats {place['location'] or '–'}: {fmtq(pold)} → {fmtq(pnew)}"
                c.execute("INSERT INTO changes(item_id,user_id,ts,kind,old_qty,new_qty,comment,place_id,place_old,place_new) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?)",
                          (iid, u["id"], now(), kind, old, new, (note + (" · " + comment if comment else ""))[:600], pid, pold, pnew))
                c.commit()
                r = self.get_item_row(iid)
                return self.send_json(item_dict(r, can(u, "see_prices")))
            if new < 0:
                raise ApiError(400, f"Saldot kan inte bli negativt (nuvarande saldo: {old:g})")
            if mode == "delta":
                cur = c.execute("UPDATE items SET quantity=round(quantity+?,4), updated_at=?, updated_by=? "
                                "WHERE id=? AND quantity+?>=0", (val, now(), u["id"], iid, val))
                if cur.rowcount == 0:
                    raise ApiError(409, "Saldot ändrades samtidigt, försök igen")
                new = c.execute("SELECT quantity FROM items WHERE id=?", (iid,)).fetchone()[0]
            else:
                c.execute("UPDATE items SET quantity=?, updated_at=?, updated_by=? WHERE id=?",
                          (new, now(), u["id"], iid))
            c.execute("INSERT INTO changes(item_id,user_id,ts,kind,old_qty,new_qty,comment) VALUES(?,?,?,?,?,?,?)",
                      (iid, u["id"], now(), kind, old, new, comment))
            c.commit()
            r = self.get_item_row(iid)
        self.send_json(item_dict(r, can(u, "see_prices")))

    def item_history(self, u, iid):
        with db_lock:
            rows = db().execute(
                "SELECT ch.*, COALESCE(NULLIF(us.display_name,''), us.username, 'System') AS who "
                "FROM changes ch LEFT JOIN users us ON us.id=ch.user_id WHERE ch.item_id=? "
                "ORDER BY ch.id DESC LIMIT 200", (iid,)).fetchall()
        self.send_json([dict(r) for r in rows])

    # ---- admin: artiklar
    def item_payload(self, d, partial=False):
        out = {k: txt(d, k) for k in ITEM_FIELDS if k in d or not partial}
        if not partial or "name" in d:
            if not out.get("name"):
                raise ApiError(400, "Namn måste anges")
        if "price" in d or not partial:
            out["price"] = num(d.get("price") or 0, "Pris")
        if "recipe_price" in d:
            rp = str(d.get("recipe_price") if d.get("recipe_price") is not None else "").strip()
            out["recipe_price"] = None if rp == "" else num(rp, "Receptpris")
            if out["recipe_price"] is not None and out["recipe_price"] < 0:
                raise ApiError(400, "Receptpriset kan inte vara negativt")
        if "price_auto" in d:
            out["price_auto"] = 1 if d.get("price_auto") else 0
        if "kg_per_unit" in d:
            kv = str(d.get("kg_per_unit") if d.get("kg_per_unit") is not None else "").strip()
            out["kg_per_unit"] = None if kv == "" else num(kv, "Vikt per enhet")
            if out["kg_per_unit"] is not None and out["kg_per_unit"] <= 0:
                raise ApiError(400, "Vikten per enhet måste vara större än 0")
        if "min_qty" in d or not partial:
            out["min_qty"] = num(d.get("min_qty"), "Beställningspunkt", allow_none=True)
        if "category_id" in d or not partial:
            cid = int(d.get("category_id") or 0)
            if not db().execute("SELECT 1 FROM categories WHERE id=?", (cid,)).fetchone():
                raise ApiError(400, "Ogiltig kategori")
            out["category_id"] = cid
        return out

    def create_item(self, u):
        d = self.body()
        admin = can(u, "manage_stock")
        if not can_mode(u, "item_create") and not admin:
            if can(u, "item_create_day"):
                raise ApiError(403, "Du kan bara lägga upp artiklar på inventeringsdagen")
            raise ApiError(403, "Du har inte behörighet att lägga upp artiklar")
        if not admin:  # personalen sätter aldrig pris eller beställningspunkt
            d.pop("price", None)
            d.pop("recipe_price", None)
            d.pop("min_qty", None)
        with db_lock:
            c = db()
            p = self.item_payload(d)
            sc = inv_scope()
            if day_limited(u, "item_create") and sc is not None and p["category_id"] not in sc:
                raise ApiError(403, "Du kan bara lägga upp artiklar i kategorier som ingår i dagens inventering")
            if c.execute("SELECT 1 FROM items WHERE active=1 AND category_id=? AND lower(trim(name))=lower(?)",
                         (p["category_id"], p["name"])).fetchone() and not d.get("force"):
                raise ApiError(409, "Det finns redan en artikel med samma namn i kategorin")
            qty = num(d.get("quantity") or 0, "Saldo")
            if qty < 0:
                raise ApiError(400, "Saldot kan inte vara negativt")
            needs = 0 if (admin and str(d.get("price") or "").strip() != "") else 1
            cols = list(p) + ["quantity", "updated_at", "updated_by", "needs_price", "needs_review", "created_by", "created_at"]
            vals = list(p.values()) + [qty, now(), u["id"], needs, 0 if admin else 1, u["id"], now()]
            iid = c.execute(f"INSERT INTO items({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                            vals).lastrowid
            c.execute("INSERT INTO changes(item_id,user_id,ts,kind,old_qty,new_qty,comment) VALUES(?,?,?,?,?,?,?)",
                      (iid, u["id"], now(), "ny artikel", None, qty, ""))
            c.execute("INSERT INTO price_history(item_id,ts,price,user_id) VALUES(?,?,?,?)",
                      (iid, now(), p["price"], u["id"]))
            c.commit()
            r = self.get_item_row(iid)
        self.send_json(item_dict(r, can(u, "see_prices")), 201)

    def update_item(self, u, iid):
        d = self.body()
        d.pop("quantity", None)  # saldo ändras bara via adjust (loggas)
        with db_lock:
            c = db()
            old = self.get_item_row(iid)
            p = self.item_payload(d, partial=True)
            if c.execute("SELECT 1 FROM item_places WHERE item_id=?", (iid,)).fetchone():
                p.pop("location", None)  # platserna styrs under Lagerplatser
            if "price" in p and p["price"] != old["price"]:
                c.execute("INSERT INTO price_history(item_id,ts,price,user_id) VALUES(?,?,?,?)",
                          (iid, now(), p["price"], u["id"]))
            if "recipe_price" in p and p["recipe_price"] != old["recipe_price"]:
                p["recipe_price_at"] = now()
            if str(d.get("price") or "").strip() != "":
                p["needs_price"] = 0
            if d.get("approve"):
                if old["needs_price"] and "needs_price" not in p:
                    raise ApiError(400, "Sätt ett lagerpris innan du godkänner (0 går bra)")
                p.update(needs_review=0, reviewed_by=u["id"], reviewed_at=now())
            if p:
                sets = ", ".join(f"{k}=?" for k in p)
                c.execute(f"UPDATE items SET {sets} WHERE id=?", list(p.values()) + [iid])
                c.commit()
            r = self.get_item_row(iid)
        self.send_json(item_dict(r, True))

    def bulk_prices(self, u):
        """Uppdatera många priser i en transaktion. Body: {"items": [{"id": 1, "price": "12,50"}, ...]}
        Med "field": "recipe" ändras receptpriset i stället för lagerpriset (tomt pris = samma som lagerpriset)."""
        d = self.body()
        if d.get("field") == "recipe":
            return self.bulk_recipe_prices(u, d)
        rows = d.get("items") or []
        if not isinstance(rows, list) or not rows:
            raise ApiError(400, "Inga priser att spara")
        if len(rows) > 2000:
            raise ApiError(400, "För många artiklar på en gång")
        ts = now()
        changed = 0
        with db_lock:
            c = db()
            try:
                for row in rows:
                    iid = int(row.get("id") or 0)
                    price = num(row.get("price"), "Pris")
                    if price < 0:
                        raise ApiError(400, "Priset kan inte vara negativt")
                    old = c.execute("SELECT price, needs_price, name FROM items WHERE id=? AND active=1",
                                    (iid,)).fetchone()
                    if not old:
                        raise ApiError(400, f"Artikel {iid} finns inte")
                    price = round(price, 6)
                    # även ett oförändrat pris som sparas räknas som uppdaterat (t.ex. kontrollerat mot en faktura)
                    c.execute("INSERT INTO price_history(item_id,ts,price,user_id) VALUES(?,?,?,?)",
                              (iid, ts, price, u["id"]))
                    if price == old["price"] and not old["needs_price"]:
                        continue
                    c.execute("UPDATE items SET price=?, needs_price=0 WHERE id=?", (price, iid))
                    changed += 1
                c.commit()
            except Exception:
                c.rollback()
                raise
        self.send_json({"ok": True, "changed": changed})

    def bulk_recipe_prices(self, u, d):
        rows = d.get("items") or []
        if not isinstance(rows, list) or not rows or len(rows) > 2000:
            raise ApiError(400, "Inga eller för många priser")
        changed = 0
        with db_lock:
            c = db()
            try:
                for row in rows:
                    iid = int(row.get("id") or 0)
                    raw = str(row.get("price") if row.get("price") is not None else "").strip()
                    price = None if raw == "" else round(num(raw, "Receptpris"), 6)
                    if price is not None and price < 0:
                        raise ApiError(400, "Priset kan inte vara negativt")
                    old = c.execute("SELECT recipe_price FROM items WHERE id=? AND active=1", (iid,)).fetchone()
                    if not old:
                        raise ApiError(400, f"Artikel {iid} finns inte")
                    if old["recipe_price"] == price:
                        continue
                    c.execute("UPDATE items SET recipe_price=?, recipe_price_at=? WHERE id=?", (price, now(), iid))
                    changed += 1
                c.commit()
            except Exception:
                c.rollback()
                raise
        self.send_json({"ok": True, "changed": changed})

    def delete_item(self, u, iid):
        with db_lock:
            c = db()
            r = self.get_item_row(iid)
            c.execute("UPDATE items SET active=0 WHERE id=?", (iid,))
            note = ""
            if r["remove_by"]:
                note = f"Föreslagen av {r['remove_by_name']}" + (f": {r['remove_reason']}" if r["remove_reason"] else "")
            c.execute("INSERT INTO changes(item_id,user_id,ts,kind,old_qty,new_qty,comment) VALUES(?,?,?,?,?,?,?)",
                      (iid, u["id"], now(), "borttagen", r["quantity"], None, note[:300]))
            c.commit()
        self.send_json({"ok": True})

    def merge_items(self, u):
        """Slå ihop artiklar som är samma produkt. Body: {"keep": id, "merge": [id, ...], "price": "weighted"|"keep"}.
        Varje artikels saldo blir en lagerplats på den artikel som behålls. De andra tas bort (historiken finns kvar)."""
        d = self.body()
        keep = int(d.get("keep") or 0)
        others = [int(x) for x in (d.get("merge") or []) if int(x) != keep]
        if not keep or not others:
            raise ApiError(400, "Välj minst två artiklar")
        if len(set(others)) != len(others):
            raise ApiError(400, "Samma artikel är vald två gånger")
        ts = now()
        with db_lock:
            c = db()
            try:
                k = self.get_item_row(keep)
                rows = [self.get_item_row(i) for i in others]
                cats = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM categories")}
                old_total = k["quantity"]
                ensure_places(c, keep)
                # artikelns egen plats får kategorinamnet om platsen saknas och kategorierna skiljer sig
                mixed = any(r["category_id"] != k["category_id"] for r in rows)
                if mixed:
                    c.execute("UPDATE item_places SET location=? WHERE item_id=? AND location=''", (cats.get(k["category_id"], ""), keep))
                sort = c.execute("SELECT COALESCE(MAX(sort),0) FROM item_places WHERE item_id=?", (keep,)).fetchone()[0]
                value = (k["quantity"] or 0) * (k["price"] or 0)
                qty_priced = k["quantity"] if not k["needs_price"] else 0
                any_price = not k["needs_price"]
                names = []
                for r in rows:
                    src = c.execute("SELECT location, quantity FROM item_places WHERE item_id=? ORDER BY sort, id", (r["id"],)).fetchall() \
                        or [{"location": r["location"] or "", "quantity": r["quantity"]}]
                    for pl in src:
                        loc = pl["location"] or (cats.get(r["category_id"], "") if r["category_id"] != k["category_id"] else "")
                        if not pl["location"] and normname(r["name"]) != normname(k["name"]):
                            loc = (f"{loc} ({r['name']})" if loc else r["name"])[:100]  # skilj platser utan namn åt
                        sort += 1
                        c.execute("INSERT INTO item_places(item_id,location,quantity,sort) VALUES(?,?,?,?)", (keep, loc, pl["quantity"], sort))
                    c.execute("DELETE FROM item_places WHERE item_id=?", (r["id"],))
                    if not r["needs_price"]:
                        value += (r["quantity"] or 0) * (r["price"] or 0)
                        qty_priced += r["quantity"] or 0
                        any_price = True
                    names.append(r["name"] + (f" ({r['location']})" if r["location"] else ""))
                    # kopplingar flyttas till artikeln som behålls
                    c.execute("UPDATE r_ingredients SET item_id=? WHERE item_id=?", (keep, r["id"]))
                    if r["fx_article"]:
                        if not k["fx_article"] and not c.execute("SELECT fx_article FROM items WHERE id=?", (keep,)).fetchone()[0]:
                            c.execute("UPDATE items SET fx_article=?, fx_factor=? WHERE id=?", (r["fx_article"], r["fx_factor"] or 1, keep))
                        elif r["fx_article"] != c.execute("SELECT fx_article FROM items WHERE id=?", (keep,)).fetchone()[0]:
                            c.execute("INSERT OR IGNORE INTO fx_sale_links(article_number,item_id,factor) VALUES(?,?,?)",
                                      (r["fx_article"], keep, r["fx_factor"] or 1))
                    c.execute("UPDATE fx_sale_links SET item_id=? WHERE item_id=?", (keep, r["id"]))
                    for a in c.execute("SELECT * FROM fx_sales_applied WHERE item_id=?", (r["id"],)).fetchall():
                        ex = c.execute("SELECT qty FROM fx_sales_applied WHERE doc=? AND item_id=? AND article_number=?",
                                       (a["doc"], keep, a["article_number"])).fetchone()
                        if ex:
                            c.execute("UPDATE fx_sales_applied SET qty=qty+? WHERE doc=? AND item_id=? AND article_number=?",
                                      (a["qty"], a["doc"], keep, a["article_number"]))
                        else:
                            c.execute("INSERT INTO fx_sales_applied(doc,item_id,article_number,factor,qty,ts) VALUES(?,?,?,?,?,?)",
                                      (a["doc"], keep, a["article_number"], a["factor"], a["qty"], a["ts"]))
                    c.execute("DELETE FROM fx_sales_applied WHERE item_id=?", (r["id"],))
                    c.execute("UPDATE items SET active=0, merged_into=?, fx_article=NULL WHERE id=?", (keep, r["id"]))
                    c.execute("INSERT INTO changes(item_id,user_id,ts,kind,old_qty,new_qty,comment) VALUES(?,?,?,?,?,?,?)",
                              (r["id"], u["id"], ts, "sammanslagen", r["quantity"], None, f"Ihopslagen med {k['name']}"[:600]))
                sync_places(c, keep)
                total = c.execute("SELECT quantity FROM items WHERE id=?", (keep,)).fetchone()[0]
                if d.get("price") != "keep" and qty_priced > 0:
                    newp = round(value / qty_priced, 6)
                    if abs(newp - (k["price"] or 0)) > 1e-9 or k["needs_price"]:
                        c.execute("INSERT INTO price_history(item_id,ts,price,user_id) VALUES(?,?,?,?)", (keep, ts, newp, u["id"]))
                        c.execute("UPDATE items SET price=?, needs_price=0 WHERE id=?", (newp, keep))
                c.execute("UPDATE items SET updated_at=?, updated_by=?, needs_review=0 WHERE id=?", (ts, u["id"], keep))
                c.execute("INSERT INTO changes(item_id,user_id,ts,kind,old_qty,new_qty,comment) VALUES(?,?,?,?,?,?,?)",
                          (keep, u["id"], ts, "sammanslagen", old_total, total, ("Ihopslagen med: " + "; ".join(names))[:600]))
                c.commit()
            except Exception:
                c.rollback()
                raise
            r = self.get_item_row(keep)
        self.send_json(item_dict(r, True))

    def save_places(self, u, iid):
        """Admin: byt namn på, lägg till eller ta bort lagerplatser.
        Body: {"places": [{"id": 1, "location": "A-36-2"}, {"location": "Ny plats"}, {"id": 3, "delete": true}]}"""
        d = self.body()
        with db_lock:
            c = db()
            try:
                self.get_item_row(iid)
                ensure_places(c, iid)
                sort = c.execute("SELECT COALESCE(MAX(sort),0) FROM item_places WHERE item_id=?", (iid,)).fetchone()[0]
                for pl in d.get("places") or []:
                    loc = txt(pl, "location", 100)
                    if pl.get("id"):
                        row = c.execute("SELECT * FROM item_places WHERE id=? AND item_id=?", (int(pl["id"]), iid)).fetchone()
                        if not row:
                            raise ApiError(400, "Okänd lagerplats")
                        if pl.get("delete"):
                            if abs(row["quantity"]) > 1e-9:
                                raise ApiError(400, f"Platsen {row['location'] or '–'} har saldo {row['quantity']:g}. Flytta eller nollställ saldot först.")
                            c.execute("DELETE FROM item_places WHERE id=?", (row["id"],))
                        else:
                            c.execute("UPDATE item_places SET location=? WHERE id=?", (loc, row["id"]))
                    elif loc:
                        sort += 1
                        c.execute("INSERT INTO item_places(item_id,location,quantity,sort) VALUES(?,?,0,?)", (iid, loc, sort))
                n = c.execute("SELECT COUNT(*) FROM item_places WHERE item_id=?", (iid,)).fetchone()[0]
                if n == 0:
                    raise ApiError(400, "Artikeln måste ha minst en lagerplats")
                sync_places(c, iid)
                if n == 1:  # en plats kvar: tillbaka till vanlig artikel
                    c.execute("DELETE FROM item_places WHERE item_id=?", (iid,))
                c.commit()
            except Exception:
                c.rollback()
                raise
            r = self.get_item_row(iid)
        self.send_json(item_dict(r, True))

    def move_between_places(self, u, iid):
        """Flytta saldo mellan två lagerplatser på samma artikel (påverkar inte totalen). Body: {from, to, qty}"""
        d = self.body()
        qty = num(d.get("qty"), "Antal")
        if qty <= 0:
            raise ApiError(400, "Antalet måste vara större än 0")
        with db_lock:
            c = db()
            a = c.execute("SELECT * FROM item_places WHERE id=? AND item_id=?", (int(d.get("from") or 0), iid)).fetchone()
            b = c.execute("SELECT * FROM item_places WHERE id=? AND item_id=?", (int(d.get("to") or 0), iid)).fetchone()
            if not a or not b or a["id"] == b["id"]:
                raise ApiError(400, "Välj två olika lagerplatser")
            if a["quantity"] - qty < -1e-9:
                raise ApiError(400, f"Det finns bara {a['quantity']:g} på {a['location'] or '–'}")
            c.execute("UPDATE item_places SET quantity=round(quantity-?,4) WHERE id=?", (qty, a["id"]))
            c.execute("UPDATE item_places SET quantity=round(quantity+?,4) WHERE id=?", (qty, b["id"]))
            sync_places(c, iid)
            tot = c.execute("SELECT quantity FROM items WHERE id=?", (iid,)).fetchone()[0]
            c.execute("INSERT INTO changes(item_id,user_id,ts,kind,old_qty,new_qty,comment) VALUES(?,?,?,?,?,?,?)",
                      (iid, u["id"], now(), "flytt", tot, tot, f"{fmtq(qty)} från {a['location'] or '–'} till {b['location'] or '–'}"))
            c.commit()
            r = self.get_item_row(iid)
        self.send_json(item_dict(r, can(u, "see_prices")))

    def request_remove(self, u, iid):
        """Personalen föreslår att en artikel ska tas bort. Admin beslutar."""
        d = self.body()
        reason = txt(d, "reason", 300)
        with db_lock:
            c = db()
            r = self.get_item_row(iid)
            if r["remove_by"] and r["remove_by"] != u["id"]:
                raise ApiError(409, f"{r['remove_by_name']} har redan föreslagit att artikeln ska tas bort")
            c.execute("UPDATE items SET remove_by=?, remove_at=?, remove_reason=? WHERE id=?", (u["id"], now(), reason, iid))
            c.commit()
            r = self.get_item_row(iid)
        self.send_json(item_dict(r, can(u, "see_prices")))

    def cancel_remove(self, u, iid):
        """Admin behåller artikeln, eller den som föreslog ångrar sig."""
        with db_lock:
            c = db()
            r = self.get_item_row(iid)
            if not can(u, "manage_stock") and r["remove_by"] != u["id"]:
                raise ApiError(403, "Bara den som föreslog eller en admin kan ångra förslaget")
            c.execute("UPDATE items SET remove_by=NULL, remove_at=NULL, remove_reason=NULL WHERE id=?", (iid,))
            c.commit()
            r = self.get_item_row(iid)
        self.send_json(item_dict(r, can(u, "see_prices")))

    # ---- admin: kategorier
    def create_category(self, u):
        d = self.body()
        name = txt(d, "name", 100)
        if not name:
            raise ApiError(400, "Namn måste anges")
        with db_lock:
            c = db()
            try:
                s = c.execute("SELECT COALESCE(MAX(sort),0)+1 FROM categories").fetchone()[0]
                cid = c.execute("INSERT INTO categories(name,sort) VALUES(?,?)", (name, s)).lastrowid
                c.commit()
            except sqlite3.IntegrityError:
                raise ApiError(400, "Det finns redan en kategori med det namnet")
        self.send_json({"id": cid, "name": name}, 201)

    def update_category(self, u, cid):
        d = self.body()
        name = txt(d, "name", 100)
        if not name:
            raise ApiError(400, "Namn måste anges")
        with db_lock:
            try:
                db().execute("UPDATE categories SET name=? WHERE id=?", (name, cid))
                db().commit()
            except sqlite3.IntegrityError:
                raise ApiError(400, "Det finns redan en kategori med det namnet")
        self.send_json({"ok": True})

    def delete_category(self, u, cid):
        with db_lock:
            c = db()
            if c.execute("SELECT 1 FROM items WHERE category_id=? AND active=1", (cid,)).fetchone():
                raise ApiError(400, "Kategorin innehåller artiklar. Flytta eller ta bort dem först.")
            if c.execute("SELECT 1 FROM items WHERE category_id=?", (cid,)).fetchone():
                raise ApiError(400, "Kategorin har borttagna artiklar med historik och kan inte raderas.")
            c.execute("DELETE FROM categories WHERE id=?", (cid,))
            c.commit()
        self.send_json({"ok": True})

    # ---- admin: användare
    def list_users(self, u):
        with db_lock:
            c = db()
            rows = c.execute("SELECT * FROM users WHERE deleted=0 ORDER BY group_id, username").fetchall()
            last = {r[0]: r[1] for r in c.execute("SELECT user_id, MAX(ts) FROM login_log WHERE ok=1 GROUP BY user_id")}
            fails = {r[0]: r[1] for r in c.execute("SELECT user_id, COUNT(*) FROM login_log WHERE ok=0 AND ts>? GROUP BY user_id",
                                                   (datetime.fromtimestamp(time.time() - 7 * 86400).strftime("%Y-%m-%d"),))}
            online = {r[0] for r in c.execute("SELECT DISTINCT user_id FROM sessions WHERE expires>?", (time.time(),))}
        out = []
        for r in rows:
            d = self.user_public(r)
            d.update(last_login=last.get(r["id"]), last_seen=r["last_seen"], failed_7d=fails.get(r["id"], 0),
                     has_session=r["id"] in online)
            out.append(d)
        self.send_json(out)

    def user_logins(self, u, uid):
        with db_lock:
            rows = db().execute("SELECT ts, ip, ok, agent FROM login_log WHERE user_id=? ORDER BY id DESC LIMIT 200",
                                (uid,)).fetchall()
        self.send_json([dict(r) for r in rows])

    def groups_from(self, d, default=None):
        """Lista med grupper ur body (group_ids, eller group_id). Admin-gruppen läggs först."""
        ids = d.get("group_ids")
        if ids is None:
            g = self.group_from(d, default=default[0] if default else None)
            return [g]
        ids = [int(x) for x in ids if str(x).strip()]
        if not ids:
            if default:
                return list(default)
            raise ApiError(400, "Välj minst en behörighetsgrupp")
        for g in ids:
            if not db().execute("SELECT 1 FROM perm_groups WHERE id=?", (g,)).fetchone():
                raise ApiError(400, "Ogiltig behörighetsgrupp")
        ids = list(dict.fromkeys(ids))
        if ADMIN_GROUP in ids:
            ids = [ADMIN_GROUP] + [g for g in ids if g != ADMIN_GROUP]
        return ids

    def set_user_groups(self, c, uid, gids):
        c.execute("DELETE FROM user_groups WHERE user_id=?", (uid,))
        for g in gids:
            c.execute("INSERT INTO user_groups(user_id,group_id) VALUES(?,?)", (uid, g))
        _ug_cache.pop(uid, None)

    def group_from(self, d, default=None):
        gid = d.get("group_id")
        if gid in (None, "") and d.get("role") in OLD_ROLE_GROUP:  # bakåtkompatibelt
            gid = OLD_ROLE_GROUP[d["role"]]
        if gid in (None, ""):
            if default is None:
                raise ApiError(400, "Välj behörighetsgrupp")
            return default
        gid = int(gid)
        if not db().execute("SELECT 1 FROM perm_groups WHERE id=?", (gid,)).fetchone():
            raise ApiError(400, "Ogiltig behörighetsgrupp")
        return gid

    def create_user(self, u):
        d = self.body()
        username = txt(d, "username", 60)
        if not re.fullmatch(r"[A-Za-z0-9._\-åäöÅÄÖ]{2,60}", username):
            raise ApiError(400, "Användarnamn: 2–60 tecken, bokstäver, siffror, punkt, bindestreck")
        pw = str(d.get("password") or "")
        if len(pw) < 8:
            raise ApiError(400, "Lösenordet måste ha minst 8 tecken")
        with db_lock:
            gids = self.groups_from(d)
            gid = gids[0]
            role = "admin" if gid == ADMIN_GROUP else "user"
            try:
                uid = db().execute("INSERT INTO users(username,display_name,role,group_id,pw_hash,must_change,created_at) "
                                   "VALUES(?,?,?,?,?,1,?)",
                                   (username, txt(d, "display_name", 100), role, gid, hash_pw(pw), now())).lastrowid
                self.set_user_groups(db(), uid, gids)
                db().commit()
            except sqlite3.IntegrityError:
                raise ApiError(400, "Användarnamnet är upptaget")
        self.send_json({"ok": True}, 201)

    def update_user(self, u, uid):
        d = self.body()
        with db_lock:
            c = db()
            target = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if not target:
                raise ApiError(404, "Användaren finns inte")
            gids = self.groups_from(d, default=groups_of(target))
            gid = gids[0]
            role = "admin" if gid == ADMIN_GROUP else "user"
            active = int(bool(d.get("active", target["active"])))
            if ADMIN_GROUP in groups_of(target) and (ADMIN_GROUP not in gids or not active):
                left = c.execute("SELECT COUNT(DISTINCT u.id) FROM users u JOIN user_groups g ON g.user_id=u.id "
                                 "WHERE g.group_id=? AND u.active=1 AND u.deleted=0 AND u.id<>?",
                                 (ADMIN_GROUP, uid)).fetchone()[0]
                if left == 0:
                    raise ApiError(400, "Det måste finnas minst en aktiv administratör")
            c.execute("UPDATE users SET display_name=?, role=?, group_id=?, active=? WHERE id=?",
                      (txt(d, "display_name", 100) if "display_name" in d else target["display_name"],
                       role, gid, active, uid))
            self.set_user_groups(c, uid, gids)
            if d.get("password"):
                if len(d["password"]) < 8:
                    raise ApiError(400, "Lösenordet måste ha minst 8 tecken")
                c.execute("UPDATE users SET pw_hash=?, must_change=1 WHERE id=?", (hash_pw(d["password"]), uid))
                c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            if not active:
                c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            c.commit()
        self.send_json({"ok": True})

    def delete_user(self, u, uid):
        """Tar bort ett konto. Namnet finns kvar i historiken; användarnamnet blir ledigt igen."""
        with db_lock:
            c = db()
            t = c.execute("SELECT * FROM users WHERE id=? AND deleted=0", (uid,)).fetchone()
            if not t:
                raise ApiError(404, "Användaren finns inte")
            if ADMIN_GROUP in groups_of(t):
                raise ApiError(400, "Administratörer kan inte tas bort. Byt behörighetsgrupp först om det behövs.")
            if t["id"] == u["id"]:
                raise ApiError(400, "Du kan inte ta bort dig själv")
            display = t["display_name"] or t["username"]
            c.execute("UPDATE users SET deleted=1, active=0, display_name=?, username=?, pw_hash='!' WHERE id=?",
                      (display, f"{t['username']}~borttagen-{uid}", uid))
            c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            c.commit()
        self.send_json({"ok": True})

    # ---- behörighetsgrupper
    def list_groups(self, u):
        with db_lock:
            rows = db().execute("SELECT g.*, (SELECT COUNT(*) FROM user_groups ug JOIN users u ON u.id=ug.user_id "
                                "WHERE ug.group_id=g.id AND u.deleted=0) AS users "
                                "FROM perm_groups g ORDER BY g.sort, g.name").fetchall()
        groups = [{"id": r["id"], "name": r["name"], "users": r["users"], "locked": r["id"] == ADMIN_GROUP,
                   "perms": sorted(ADMIN_PERMS) if r["id"] == ADMIN_GROUP else json.loads(r["perms"])} for r in rows]
        self.send_json({"groups": groups, "defs": PERM_DEFS, "implies": {k: sorted(v) for k, v in PERM_IMPLIES.items()}, "admin_only": ADMIN_ONLY})

    def group_payload(self, d):
        name = txt(d, "name", 60)
        if not name:
            raise ApiError(400, "Gruppen måste ha ett namn")
        perms = [p for p in (d.get("perms") or []) if p in ALL_PERMS]
        for k in MODE_PERMS:  # aldrig både "dag" och "alltid"
            if k + "_always" in perms and k + "_day" in perms:
                perms.remove(k + "_day")
        return name, sorted(set(perms))

    def create_group(self, u):
        name, perms = self.group_payload(self.body())
        with db_lock:
            try:
                s = db().execute("SELECT COALESCE(MAX(sort),0)+1 FROM perm_groups").fetchone()[0]
                gid = db().execute("INSERT INTO perm_groups(name,perms,sort) VALUES(?,?,?)",
                                   (name, json.dumps(perms), s)).lastrowid
                db().commit()
            except sqlite3.IntegrityError:
                raise ApiError(400, "Det finns redan en grupp med det namnet")
        _perm_cache.clear(); _ug_cache.clear()
        self.send_json({"id": gid}, 201)

    def update_group(self, u, gid):
        name, perms = self.group_payload(self.body())
        with db_lock:
            if not db().execute("SELECT 1 FROM perm_groups WHERE id=?", (gid,)).fetchone():
                raise ApiError(404, "Gruppen finns inte")
            try:
                if gid == ADMIN_GROUP:  # admin-gruppen har alltid allt – bara namnet kan ändras
                    db().execute("UPDATE perm_groups SET name=? WHERE id=?", (name, gid))
                else:
                    db().execute("UPDATE perm_groups SET name=?, perms=? WHERE id=?", (name, json.dumps(perms), gid))
                db().commit()
            except sqlite3.IntegrityError:
                raise ApiError(400, "Det finns redan en grupp med det namnet")
        _perm_cache.clear(); _ug_cache.clear()
        self.send_json({"ok": True})

    def delete_group(self, u, gid):
        with db_lock:
            if gid == ADMIN_GROUP:
                raise ApiError(400, "Admin-gruppen kan inte tas bort")
            n = db().execute("SELECT COUNT(*) FROM users WHERE group_id=? AND deleted=0", (gid,)).fetchone()[0]
            if n:
                raise ApiError(400, f"{n} användare har gruppen som huvudgrupp. Flytta dem till en annan grupp först.")
            db().execute("DELETE FROM user_groups WHERE group_id=?", (gid,))
            db().execute("DELETE FROM perm_groups WHERE id=?", (gid,))
            db().commit()
        _perm_cache.clear(); _ug_cache.clear()
        self.send_json({"ok": True})

    # ---- admin: logg, export, backup
    def change_log(self, u):
        q = self.query
        sql = ("SELECT ch.*, i.name AS item_name, i.unit, c.name AS category, "
               "COALESCE(NULLIF(us.display_name,''), us.username, 'System') AS who "
               "FROM changes ch JOIN items i ON i.id=ch.item_id JOIN categories c ON c.id=i.category_id "
               "LEFT JOIN users us ON us.id=ch.user_id WHERE ch.kind<>'import'")
        args = []
        if q.get("user"):
            sql += " AND ch.user_id=?"
            args.append(int(q["user"]))
        if q.get("from"):
            sql += " AND ch.ts>=?"
            args.append(q["from"])
        if q.get("to"):
            sql += " AND ch.ts<=?"
            args.append(q["to"] + " 23:59:59")
        sql += " ORDER BY ch.id DESC LIMIT ? OFFSET ?"
        args += [min(int(q.get("limit", 200)), 1000), int(q.get("offset", 0))]
        with db_lock:
            rows = db().execute(sql, args).fetchall()
        self.send_json([dict(r) for r in rows])

    def export_csv(self, u):
        with db_lock:
            rows = db().execute(
                "SELECT c.name AS kategori, i.* FROM items i JOIN categories c ON c.id=i.category_id "
                "WHERE i.active=1 ORDER BY c.sort, i.name COLLATE NOCASE").fetchall()
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["Kategori", "Produktbeskrivning", "Användningsområde", "Artikelnummer", "Leverantör",
                    "Enhet", "Lagerplats", "Saldo", "Pris", "Summa", "Beställningspunkt", "Anteckning",
                    "Senast ändrad"])
        f = lambda x: ("" if x is None else (f"{x:.4f}".rstrip("0").rstrip(".").replace(".", ",")))
        for r in rows:
            w.writerow([r["kategori"], r["name"], r["usage"], r["article_no"], r["supplier"], r["unit"],
                        r["location"], f(r["quantity"]), f(r["price"]), f(round(r["quantity"] * r["price"], 2)),
                        f(r["min_qty"]), r["note"], r["updated_at"] or ""])
        data = ("﻿" + buf.getvalue()).encode("utf-8")
        self.send_bytes(data, "text/csv; charset=utf-8", f"Lagersaldo_{datetime.now():%Y-%m-%d}.csv")

    # ---- admin: inställningar och rapport
    PUBLIC_SETTINGS = ("company_name", "inventory_date", "deviation_pct", "inventory_categories")

    def settings(self):
        """Bara lagrets egna inställningar. Tabellen innehåller också nycklar till Fortnox, e-post, AI m.m. – de lämnas
        aldrig ut här (säkerhetsgranskningen 2026-12-10, F1)."""
        keys = self.PUBLIC_SETTINGS
        with db_lock:
            return {r["key"]: r["value"] for r in db().execute(
                f"SELECT key, value FROM settings WHERE key IN ({','.join('?' * len(keys))})", keys)}

    def status(self, u):
        inv = get_setting("inventory_date")
        ssql, sargs = scope_sql()
        sc = inv_scope()
        with db_lock:
            total = db().execute("SELECT COUNT(*) FROM items i WHERE i.active=1" + ssql, sargs).fetchone()[0]
            counted = db().execute(
                "SELECT COUNT(DISTINCT ch.item_id) FROM changes ch JOIN items i ON i.id=ch.item_id "
                "WHERE i.active=1 AND ch.kind='inventering' AND substr(ch.ts,1,10)=?" + ssql,
                [inv] + sargs).fetchone()[0] if inv else 0
            names = [r[0] for r in db().execute(
                f"SELECT name FROM categories WHERE id IN ({','.join('?' * len(sc))}) ORDER BY sort", sorted(sc))] if sc else []
        out = {"inventory_date": inv, "today": today(), "open": bool(inv) and inv == today(),
               "counted": counted, "total": total, "deviation_pct": deviation_pct(),
               "scope": sorted(sc) if sc else None, "scope_names": names,
               "count_limited": day_limited(u, "count"), "create_limited": day_limited(u, "item_create")}
        if can(u, "manage_stock"):
            with db_lock:
                out["missing_price"] = db().execute(
                    "SELECT COUNT(*) FROM items WHERE active=1 AND needs_price=1").fetchone()[0]
                out["new_items"] = db().execute(
                    "SELECT COUNT(*) FROM items WHERE active=1 AND needs_review=1").fetchone()[0]
                out["remove_requests"] = db().execute(
                    "SELECT COUNT(*) FROM items WHERE active=1 AND remove_by IS NOT NULL").fetchone()[0]
        if can(u, "item_approve"):
            out["item_proposals"] = itemprop.pending_count()
        if can(u, "manage_users"):
            with db_lock:
                expire_resets(db())
                db().commit()
                out["pending_resets"] = db().execute(
                    "SELECT COUNT(*) FROM reset_requests WHERE status='pending' AND user_id<>?", (u["id"],)).fetchone()[0]
        self.send_json(out)

    def get_settings(self, u):
        self.send_json(self.settings())

    def put_settings(self, u):
        d = self.body()
        with db_lock:
            if "inventory_date" in d and d["inventory_date"] and \
                    not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(d["inventory_date"])):
                raise ApiError(400, "Datum ska skrivas ÅÅÅÅ-MM-DD")
            if "deviation_pct" in d:
                v = num(d["deviation_pct"], "Gräns för avvikelse")
                if not 1 <= v <= 1000:
                    raise ApiError(400, "Gränsen ska vara mellan 1 och 1000 %")
                d["deviation_pct"] = f"{v:g}"
            if "inventory_categories" in d:
                ids = d.get("inventory_categories") or []
                if not isinstance(ids, list):
                    raise ApiError(400, "Ogiltigt urval av kategorier")
                ids = sorted({int(x) for x in ids})
                for cid in ids:
                    if not db().execute("SELECT 1 FROM categories WHERE id=?", (cid,)).fetchone():
                        raise ApiError(400, "Okänd kategori i urvalet")
                db().execute("INSERT INTO settings(key,value) VALUES('inventory_categories',?) "
                             "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(ids) if ids else "",))
            for k in ("company_name", "inventory_date", "deviation_pct"):
                if k in d:
                    db().execute("INSERT INTO settings(key,value) VALUES(?,?) "
                                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, txt(d, k, 200)))
            db().commit()
        self.send_json(self.settings())

    def report_params(self):
        q = self.query
        date = q.get("date") or datetime.now().strftime("%Y-%m-%d")
        cmp_ = q.get("compare") or None
        for v in (date, cmp_):
            if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                raise ApiError(400, "Datum ska skrivas ÅÅÅÅ-MM-DD")
        if cmp_ and cmp_ >= date:
            raise ApiError(400, "Jämförelsedatumet måste vara före rapportdatumet")
        with db_lock:
            rep = report.build(db(), date, cmp_, hide_zero=q.get("hide_zero") == "1", threshold=deviation_pct())
        return rep

    def deviations_json(self, u):
        day = self.query.get("date") or get_setting("inventory_date") or today()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            raise ApiError(400, "Datum ska skrivas ÅÅÅÅ-MM-DD")
        with db_lock:
            self.send_json(report.deviations(db(), day, deviation_pct()))

    def report_json(self, u):
        rep = self.report_params()
        rep["company"] = self.settings().get("company_name", "")
        rep["made_by"] = u["display_name"] or u["username"]
        rep["made_at"] = now()[:16]
        self.send_json(rep)

    def report_xlsx(self, u):
        rep = self.report_params()
        data = report.to_xlsx(rep, self.settings().get("company_name", ""), u["display_name"] or u["username"])
        self.send_bytes(data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        f"Inventering_{rep['date']}.xlsx")

    def backup(self, u):
        tmp = DB_PATH + ".backup"
        with db_lock:
            dst = sqlite3.connect(tmp)
            db().backup(dst)
            dst.close()
        with open(tmp, "rb") as fh:
            data = fh.read()
        os.remove(tmp)
        self.send_bytes(data, "application/octet-stream", f"lager_backup_{datetime.now():%Y-%m-%d_%H%M}.db")


H = Handler
ROUTES = [
    ("POST", r"/api/login", H.login, None),
    ("POST", r"/api/reset/request", H.reset_request, None),
    ("POST", r"/api/reset/status", H.reset_status, None),
    ("POST", r"/api/reset/cancel", H.reset_cancel, None),
    ("GET", r"/api/reset/pending", H.reset_pending, "admin"),
    ("POST", r"/api/reset/(\d+)/approve", H.reset_approve, "admin"),
    ("POST", r"/api/reset/(\d+)/deny", H.reset_deny, "admin"),
    ("POST", r"/api/users/(\d+)/reset", H.admin_reset_password, "admin"),
    ("POST", r"/api/logout", H.logout, None),
    ("GET", r"/api/me", H.me, "any"),
    ("POST", r"/api/me/password", H.change_password, "any"),
    ("GET", r"/api/categories", H.list_categories, ("stock_view", "manage_stock", "rec_ingredients", "rec_edit")),
    ("GET", r"/api/items", H.list_items, ("stock_view", "manage_stock", "rec_ingredients")),
    ("POST", r"/api/items/(\d+)/adjust", H.adjust, ("stock_move", "count")),
    ("GET", r"/api/items/(\d+)/history", H.item_history, ("stock_view", "manage_stock")),
    ("POST", r"/api/items", H.create_item, ("item_create", "manage_stock")),
    ("PUT", r"/api/items/(\d+)", H.update_item, "manage_stock"),
    ("DELETE", r"/api/items/(\d+)", H.delete_item, "manage_stock"),
    ("POST", r"/api/items/merge", H.merge_items, "manage_stock"),
    ("POST", r"/api/items/(\d+)/places", H.save_places, "manage_stock"),
    ("POST", r"/api/items/(\d+)/move", H.move_between_places, ("stock_move", "manage_stock")),
    ("POST", r"/api/items/(\d+)/remove-request", H.request_remove,
     ("stock_move", "count_day", "count_always", "item_create_day", "item_create_always", "manage_stock")),
    ("DELETE", r"/api/items/(\d+)/remove-request", H.cancel_remove,
     ("stock_move", "count_day", "count_always", "item_create_day", "item_create_always", "manage_stock")),
    ("POST", r"/api/prices", H.bulk_prices, "manage_stock"),
    ("POST", r"/api/categories", H.create_category, "manage_stock"),
    ("PUT", r"/api/categories/(\d+)", H.update_category, "manage_stock"),
    ("DELETE", r"/api/categories/(\d+)", H.delete_category, "manage_stock"),
    ("GET", r"/api/users", H.list_users, "admin"),
    ("GET", r"/api/users/(\d+)/logins", H.user_logins, "admin"),
    ("POST", r"/api/users", H.create_user, "admin"),
    ("PUT", r"/api/users/(\d+)", H.update_user, "admin"),
    ("DELETE", r"/api/users/(\d+)", H.delete_user, "admin"),
    ("GET", r"/api/permgroups", H.list_groups, "admin"),
    ("POST", r"/api/permgroups", H.create_group, "admin"),
    ("PUT", r"/api/permgroups/(\d+)", H.update_group, "admin"),
    ("DELETE", r"/api/permgroups/(\d+)", H.delete_group, "admin"),
    ("GET", r"/api/log", H.change_log, "view_log"),
    ("GET", r"/api/status", H.status, "any"),
    ("GET", r"/api/settings", H.get_settings, ("inventory_admin", "manage_users")),
    ("PUT", r"/api/settings", H.put_settings, "inventory_admin"),
    ("GET", r"/api/report", H.report_json, "inventory_admin"),
    ("GET", r"/api/deviations", H.deviations_json, "inventory_admin"),
    ("GET", r"/api/report\.xlsx", H.report_xlsx, "inventory_admin"),
    ("GET", r"/api/export\.csv", H.export_csv, "manage_stock"),
    ("GET", r"/api/backup", H.backup, "admin"),
    ("GET", r"/api/project-status", project_status, "manage_users"),
] + recipes.ROUTES + fortnox.ROUTES + skylt.ROUTES + salj.ROUTES + insikter.ROUTES + crm.ROUTES + budget.ROUTES + modules.ROUTES + notify.ROUTES + workspace.ROUTES + delivery.ROUTES + ringlista.ROUTES + quality.ROUTES + books.ROUTES + control.ROUTES + itemprop.ROUTES + ordermejl.ROUTES + saljaktivitet.ROUTES + kampanj.ROUTES + kampanjorder.ROUTES + kampanjkalk.ROUTES + prodbesked.ROUTES + reclink.ROUTES + artkind.ROUTES + listning.ROUTES + arenden.ROUTES + marknad.ROUTES + sakerhet.ROUTES + overskott.ROUTES + shoppen.ROUTES + saljmote.ROUTES + uppdatering.ROUTES + sysmap.ROUTES + costsup.ROUTES + prognos.ROUTES + datapaket.ROUTES + haccp.ROUTES + profit.ROUTES + systatus.ROUTES + backup.ROUTES + restart.ROUTES + mgmt.ROUTES + sales.ROUTES + devcenter.ROUTES + worklist.ROUTES + kpi.ROUTES + display.ROUTES + plock.ROUTES + prislista.ROUTES + direktorder.ROUTES + mcp.ROUTES


def reset_admin_password():
    init_db()
    pw = secrets.token_urlsafe(9)
    with db_lock:
        c = db()
        r = c.execute("SELECT id FROM users WHERE username='admin'").fetchone()
        if r:
            c.execute("UPDATE users SET pw_hash=?, must_change=1, active=1, deleted=0, role='admin', group_id=1 WHERE id=?",
                      (hash_pw(pw), r["id"]))
            uid = r["id"]
        else:
            uid = c.execute("INSERT INTO users(username,display_name,role,group_id,pw_hash,must_change,created_at) "
                            "VALUES('admin','Administratör','admin',1,?,1,?)", (hash_pw(pw), now())).lastrowid
        # nödutgången när ingen administratör kommer in: tvåstegsinloggningen nollställs och en inställningskod skapas
        code = sakerhet.reset_mfa(c, uid, "kommandoraden (--reset-admin)")
        c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        c.commit()
    print(f"Nytt lösenord för 'admin': {pw}", file=sys.__stdout__)
    print(f"Inställningskod för tvåstegsinloggning: {code}", file=sys.__stdout__)
    print("Admin-lösenordet återställdes från kommandoraden.")


class _Tee:
    """Skriver allt som skrivs ut både till konsolen och till logs/app.log (roterar vid 5 MB, 5 filer)."""
    def __init__(self, stream, path):
        self.stream, self.path, self.lock, self.bol = stream, path, threading.Lock(), True

    def write(self, txt):
        try:
            self.stream.write(txt)
        except Exception:
            pass
        with self.lock:
            try:
                if os.path.exists(self.path) and os.path.getsize(self.path) > 5_000_000:
                    for i in range(4, 0, -1):
                        if os.path.exists(f"{self.path}.{i}"):
                            os.replace(f"{self.path}.{i}", f"{self.path}.{i + 1}")
                    os.replace(self.path, self.path + ".1")
                with open(self.path, "a", encoding="utf-8") as f:
                    for part in txt.splitlines(True):
                        if self.bol:
                            f.write(datetime.now().strftime("%Y-%m-%d %H:%M:%S "))
                        f.write(part)
                        self.bol = part.endswith("\n")
            except Exception:
                pass
        return len(txt)

    def flush(self):
        try:
            self.stream.flush()
        except Exception:
            pass


def _setup_log():
    d = os.path.join(BASE, "logs")
    try:
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "app.log")
        sys.stdout = _Tee(sys.stdout, p)
        sys.stderr = _Tee(sys.stderr, p)
    except OSError as e:
        print("Kunde inte öppna loggfilen:", e)


def main():
    ap = argparse.ArgumentParser(description="Lagersaldo – intranätsapp")
    ap.add_argument("--port", type=int, default=int(os.environ.get("LAGER_PORT", 8080)))
    ap.add_argument("--host", default=None, help="Standard 0.0.0.0 (kontorets nätverk); 127.0.0.1 när LAGER_TRUSTED_PROXY är satt (bakom webbserver)")
    ap.add_argument("--reset-admin", action="store_true", help="Sätt ett nytt lösenord på kontot 'admin'")
    ap.add_argument("--backup-now", action="store_true", help="Ta en säkerhetskopia nu och avsluta")
    ap.add_argument("--verify-backup", metavar="FIL", help="Kontrollera en säkerhetskopia")
    ap.add_argument("--restore", metavar="FIL", help="Återställ databasen från en säkerhetskopia (stäng appen först)")
    ap.add_argument("--yes", action="store_true", help="Svara ja på frågan vid --restore")
    a = ap.parse_args()
    _setup_log()
    if a.reset_admin:
        return reset_admin_password()
    if a.verify_backup:
        backup.srv = sys.modules[__name__]
        ok, msg = backup.verify(a.verify_backup)
        print(msg)
        return 0 if ok else 1
    if a.restore:
        backup.srv = sys.modules[__name__]
        return backup.restore(a.restore, a.yes)
    init_db()
    if a.backup_now:
        r = backup.run("kommandorad")
        return 0 if r.get("ok") else 1
    print(f"Miljö: {env.info()['label']}" + ((" – skriver bara till övningsföretaget i Fortnox, aldrig Petterssons; e-post till kunder är spärrad"
                                              if env.fortnox_test_company() else " – Fortnox-skrivning och e-post till kunder är spärrade") if env.is_dev() else ""))
    try:
        recipes.refresh_finished_prices()
    except Exception as e:
        print("Kunde inte räkna färdigvarupriser:", e)
    fortnox.start_scheduler()
    skylt.start_poller()
    backup.start()
    host = a.host or ("127.0.0.1" if sakerhet.TRUSTED else "0.0.0.0")
    if sakerhet.public_mode() and not sakerhet.TRUSTED:
        print("!" * 70 + "\nVARNING: Publikt läge är på men LAGER_TRUSTED_PROXY saknas. Spärrarna ser då alla besökare som samma adress\n"
              "och inloggningskakan märks inte Secure. Sätt LAGER_TRUSTED_PROXY=127.0.0.1 och starta om.\n" + "!" * 70)
    srv = ThreadingHTTPServer((host, a.port), Handler)
    restart.httpd = srv
    restart.after_start()
    restart.start()
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
    except OSError:
        ip = "localhost"
    if host == "127.0.0.1":
        ip = "127.0.0.1"   # nås bara på den här datorn (bakom webbservern eller via SSH-tunnel)
    print(f"Portalen körs. Öppna  http://{ip}:{a.port}  i webbläsaren (Ctrl+C för att stänga).")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStänger.")
    if restart.requested:
        print("Startar om:", restart.requested)
        for f in (sys.stdout, sys.stderr):
            try:
                f.flush()
            except Exception:
                pass
        os._exit(restart.EXIT_CODE)  # kor_server.bat startar appen igen; db_lock hålls så ingen skrivning avbryts


if __name__ == "__main__":
    main()
