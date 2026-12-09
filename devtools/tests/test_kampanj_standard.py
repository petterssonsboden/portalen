"""Standardvärden på nya kampanjrader (Mattias 2026-12-09) – mot testservern på port 8099.
Saknas tidigare villkor: rabatt 3 %, min order = antal i back, förslag brutto = utpris inkl. 12 % moms som ger butiken ca 22 % marginal,
avrundat till hel krona. Finns tidigare villkor används de som förut. Förslagslistan visar standardvärdena."""
import hashlib, json, os, secrets, sqlite3, sys
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
T = date.today()
MON = T - timedelta(days=T.weekday()) + timedelta(weeks=3)
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
db.execute("DELETE FROM camp_rows WHERE article_number LIKE 'KS%'")
db.execute("DELETE FROM camp WHERE price_list IN ('KSA','KSB')")
db.execute("DELETE FROM fx_prices WHERE price_list IN ('KSA','KSB')")
db.execute("DELETE FROM fx_articles WHERE article_number='KS4'")
for nr in ("KS1", "KS2", "KS3"):
    db.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, sales_price, active, raw) VALUES(?,?,'st',50,1,?)", (nr, nr + " TESTKORV", json.dumps({"ArticleNumber": nr})))
    for pl in ("KSA", "KSB"):
        db.execute("INSERT INTO fx_prices(price_list, article_number, from_qty, price) VALUES(?,?,0,30)", (pl, nr))
# KS1 har legat på kampanj i KSA med 20 % rabatt och 12 i back: i KSB finns ingen rabatt sedan tidigare (rabatten följer kedjan)
old = db.execute("INSERT INTO camp(name, price_list, date_from, date_to, status) VALUES('KS gammal','KSA',?,?,'publicerad')", ((MON - timedelta(weeks=10)).isoformat(), (MON - timedelta(weeks=10) + timedelta(days=4)).isoformat())).lastrowid
db.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct, per_back, min_order, rec_price) VALUES(?,?,20,12,NULL,NULL)", (old, "KS1"))
# KS2 har tidigare villkor i KSB: 5 % rabatt, min order 6, förslag brutto 45 – de ska användas som förut
db.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct, per_back, min_order, rec_price) VALUES(?,?,5,10,6,45)", (old, "KS2"))
db.execute("UPDATE camp SET price_list='KSB' WHERE id=?", (old,))
db.execute("UPDATE camp_rows SET discount_pct=20 WHERE camp_id=? AND article_number='KS1'", (old,))
salt = secrets.token_hex(16)
db.execute("INSERT OR REPLACE INTO perm_groups(id, name, perms, sort) VALUES(94701,'KS-ring','[\"calls_admin\"]',43)")
db.execute("INSERT OR REPLACE INTO users(id, username, display_name, role, pw_hash, active, created_at, group_id) VALUES(94701,'ks_ring','KS Ring','user',?,1,'2026-12-09',94701)",
           (f"pbkdf2${salt}${hashlib.pbkdf2_hmac('sha256', b'Ringlista12345', salt.encode(), 200_000).hex()}",))
db.commit()
with sync_playwright() as pw:
    b = pw.chromium.launch(); pg = b.new_context().new_page()
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, r1 = A("PUT", "/api/kampanjer/rad", {"lista": "KSA", "monday": MON.isoformat(), "article": "KS1"})
    x = (r1 or {}).get("row", {})
    exp = round(30 * 0.97 / 0.78 * 1.12)
    chk["ingen rabatt i kedjan sedan tidigare → 3 %"] = st == 200 and x.get("discount_pct") == 3
    chk["min order saknas → samma som antal i back (12)"] = x.get("per_back") == 12 and x.get("min_order") == 12
    chk[f"förslag brutto saknas → ca 22 % butiksmarginal, hel krona ({exp} kr)"] = x.get("rec_price") == exp and 21.5 <= (x.get("margin_pct") or 0) <= 23.5
    db.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, sales_price, active, raw) VALUES('KS4','KS4 FALUKORV LÖSVIKT','kg',50,1,'{}')")
    db.execute("INSERT INTO fx_prices(price_list, article_number, from_qty, price) VALUES('KSA','KS4',0,30)"); db.commit()
    st, r5 = A("PUT", "/api/kampanjer/rad", {"lista": "KSA", "monday": MON.isoformat(), "article": "KS4"})
    chk["lösviktsartikeln märks LÖSVIKT, paketerad inte"] = st == 200 and r5["row"]["deli"] is True and x.get("deli") is False
    st, r2 = A("PUT", "/api/kampanjer/rad", {"lista": "KSB", "monday": MON.isoformat(), "article": "KS2"})
    y = (r2 or {}).get("row", {})
    chk["tidigare villkor används som förut (5 %, min order 6, brutto 45)"] = st == 200 and y.get("discount_pct") == 5 and y.get("min_order") == 6 and y.get("rec_price") == 45
    st, r3 = A("PUT", "/api/kampanjer/rad", {"lista": "KSA", "monday": MON.isoformat(), "article": "KS3", "discount_pct": 10})
    z = (r3 or {}).get("row", {})
    chk["rabatt som skrivs in går före standard, bruttot räknas på den (10 %)"] = st == 200 and z.get("discount_pct") == 10 and z.get("rec_price") == round(30 * 0.9 / 0.78 * 1.12)
    chk["ingen antal i back → min order lämnas tom"] = z.get("min_order") is None
    st, r4 = A("PUT", "/api/kampanjer/rad", {"lista": "KSA", "monday": MON.isoformat(), "article": "KS1", "min_order": 30})
    chk["befintlig rad ändras utan att standardvärden skriver över"] = st == 200 and r4["row"]["min_order"] == 30 and r4["row"]["discount_pct"] == 3
    p2 = b.new_context().new_page(); p2.goto(B + "/?app=1"); A2 = lambda m, u, body=None: p2.evaluate(P, [m, u, body])
    A2("POST", "/api/login", {"username": "ks_ring", "password": "Ringlista12345"})
    s403, _ = A2("POST", "/api/kampanjer/vecka", {"lista": "KSA", "monday": MON.isoformat(), "clear": True})
    _, v2 = A2("GET", "/api/kampanjer/veckor?lista=KSA")
    chk["Töm veckan nekas för den som inte är administratör, och knappen visas inte"] = s403 == 403 and v2.get("can_clear") is False and v2.get("can_edit") is True
    # Töm veckan: bara administratör, och inte om kampanjorder finns
    st, _ = A("POST", "/api/kampanjer/vecka", {"lista": "KSA", "monday": MON.isoformat(), "clear": True})
    st2, v = A("GET", f"/api/kampanjer/veckor?lista=KSA&fran={MON.isocalendar()[0]}-{MON.isocalendar()[1]:02d}&till={MON.isocalendar()[0]}-{MON.isocalendar()[1]:02d}")
    chk["Töm veckan tar bort alla artiklar i veckan (administratör)"] = st == 200 and v["weeks"][0]["rows"] == [] and v["can_clear"] is True
    b.close()
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import kampanj, types, threading   # noqa: E401,E402
c = sqlite3.connect(os.path.join(DST, "lager.db")); c.row_factory = sqlite3.Row
kampanj.srv = types.SimpleNamespace(get_setting=lambda k, d="": d, db_lock=threading.RLock(), db=lambda: c)
v = {"discount_pct": None, "rec_price": None, "min_order": None, "per_back": 8}
used = kampanj.defaults(v, 40)
chk["standardfunktionen: rabatt, min order och brutto markeras som standard"] = used == ["discount_pct", "min_order", "rec_price"] and v["min_order"] == 8 and v["rec_price"] == round(40 * 0.97 / 0.78 * 1.12)
chk["lösvikt/paketerat ur benämningen: KP per kg är paketerat, LÖSVIKT/LV är lösvikt"] = (not kampanj.is_bulk("RÖKT SIDFLÄSK CA 400 GR KP", "kg") and kampanj.is_bulk("FÄRSK BOG LÖSVIKT", "")
    and kampanj.is_bulk("PARISARE HEL CA 3,5 KG LV", "kg") and not kampanj.is_bulk("PRINSKORV CA 500G X 8 ST", "kg") and kampanj.is_bulk("KÖTTFÄRS", "kg") and not kampanj.is_bulk("FALUKORV 800G", "st")
    and not kampanj.is_bulk("TORKAD HJORTSTEK CA 400G", "kg") and kampanj.is_bulk("HÄSTINNANLÅR NÄTAD VACCAD CA 2500G", "kg") and not kampanj.is_bulk("OXFILÉ BITPACK CA 500g", "kg"))
c.close(); db.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
sys.exit(1 if bad else 0)
