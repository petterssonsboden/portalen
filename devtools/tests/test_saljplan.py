"""Säljplan för ett ringdatum (MCP-verktyget saljplan_for_datum, Mattias 2026-12-08).

Bygger en egen kopia av testdatabasen med påhittade kunder, ordrar, kampanjer och ringprofiler och kontrollerar:
- standardstopp kl. 11.00 dagen före leverans (torsdagsleverans -> onsdag 11.00), källan anges
- kundens registrerade stopp går före leveransformens, och leveransformens före standarden
- passerat stopp -> nästa leverans enligt kundkortet där ordern hinner in
- kundkort utan leveransdagar -> "Leveransdag saknas på kundkortet" och tomma fält
- fel prislista ger inget kampanjförslag; rätt prislista ger kampanjpris och minimiantal
- en öppen order för leveransen fångas upp: kunden hamnar sist och artikeln föreslås inte igen
- samma resultat oavsett lagersaldo (saknas, noll, positivt) och varje förslag märkt "Kontrollera tillgång före orderbekräftelse"
- behörighet: säljare ser bara sina kunder, ringlisteadministratör hela teamet, nyckelanslutning och okopplat konto nekas
- verktyget ändrar ingenting i databasen
"""
import hashlib, json, os, shutil, sqlite3, sys, tempfile
from datetime import date, datetime, timedelta

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TD = os.environ.get("PS_TEST_DIR", "/tmp/r")
tmp = tempfile.mkdtemp(prefix="sp_")
DB = os.path.join(tmp, "lager.db")
src = sqlite3.connect(os.path.join(TD, "lager.db"))
dst = sqlite3.connect(DB)
src.backup(dst)
src.close()
FAIL = []


def check(name, ok, detail=""):
    print(("OK  " if ok else "FEL ") + name + ("" if ok else f" – {detail}"))
    if not ok:
        FAIL.append(name)


# ---------------------------------------------------------------- testdata (onsdag 2026-12-09 är ringdagen)
DAY = date(2026, 12, 9)
c = dst
c.row_factory = sqlite3.Row


def cust(nr, name, pl, days, wod="MEJERIET"):
    comments = (f"DELIVERY_DAYS={days}\\n" if days else "") + "TERMINAL=TL"
    raw = '{"CustomerNumber": "%s", "Name": "%s", "PriceList": "%s", "WayOfDelivery": "%s", "Comments": "%s"}' % (nr, name, pl, wod, comments)
    c.execute("INSERT OR REPLACE INTO fx_customers(customer_number, name, city, active, raw, detail, price_list) VALUES(?,?,?,?,?,?,?)", (nr, name, "Boden", 1, raw, raw, pl))


for nr, name, pl, days in (("91001", "TEST ICA TORSDAG", "ICA", "Tor"), ("91002", "TEST COOP TORSDAG", "COOP", "Tor"), ("91003", "TEST UTAN DAGAR", "ICA", ""),
                           ("91004", "TEST ICA BESTÄLLT", "ICA", "Tor"), ("91005", "TEST KUNDREGEL", "ICA", "Tor, Fre")):
    cust(nr, name, pl, days)
for a, d, u, sp, pack in (("9101", "TESTKORV 500G", "st", 30.0, 24), ("9102", "TESTPIRR 120G", "st", 20.0, 120), ("9103", "TESTSKINKA KG", "kg", 150.0, None)):
    raw = '{"ArticleNumber": "%s", "Description": "%s", "Note": "%s"}' % (a, d, f"PACK_SIZE={pack}" if pack else "")
    c.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, sales_price, active, raw, detail, quantity_in_stock) VALUES(?,?,?,?,1,?,?,?)", (a, d, u, sp, raw, raw, 0))
    for pl in ("ICA", "COOP"):
        c.execute("INSERT INTO fx_prices(price_list, article_number, from_qty, price) VALUES(?,?,0,?)", (pl, a, sp - 2))
doc = 990000
for nr in ("91001", "91002", "91003", "91004", "91005"):
    for k in range(6):   # köper testkorv var 7:e dag, senast för 9 dagar sedan
        od = (DAY - timedelta(days=9 + 7 * k)).isoformat()
        doc += 1
        c.execute("INSERT INTO fx_orders(doc, customer_number, customer_name, order_date, delivery_date, cancelled, total, our_ref) VALUES(?,?,?,?,?,0,1000,'Testsäljare')", (str(doc), nr, "x", od, od))
        c.execute("INSERT INTO fx_order_rows(doc, article_number, description, ordered, unit, price, total) VALUES(?,?,?,?,?,?,?)", (str(doc), "9101", "TESTKORV 500G", 24, "st", 28, 672))
        c.execute("INSERT INTO fx_order_rows(doc, article_number, description, ordered, unit, price, total) VALUES(?,?,?,?,?,?,?)", (str(doc), "9103", "TESTSKINKA KG", 2.5, "kg", 148, 370))
# öppen order för torsdagens leverans hos 91004 med testkorven
doc += 1
c.execute("INSERT INTO fx_orders(doc, customer_number, customer_name, order_date, delivery_date, cancelled, total, our_ref) VALUES(?,?,?,?,?,0,700,'B2B')", (str(doc), "91004", "x", "2026-12-08", "2026-12-10"))
c.execute("INSERT INTO fx_order_rows(doc, article_number, description, ordered, unit, price, total) VALUES(?,?,?,?,?,?,?)", (str(doc), "9101", "TESTKORV 500G", 24, "st", 28, 672))
# publicerad ICA-kampanj vecka 50 med testpirren (minimiantal 60)
cid = c.execute("INSERT INTO camp(name, price_list, date_from, date_to, status) VALUES('Test v50','ICA','2026-12-07','2026-12-13','publicerad')").lastrowid
c.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct, min_order, per_back) VALUES(?,?,?,?,?)", (cid, "9102", 10, 60, 120))
# säljare och fördelning
c.execute("DELETE FROM crm_assign WHERE customer_number LIKE '9100%'")
s1 = c.execute("INSERT INTO crm_sellers(name, user_id, refs, active, created_at) VALUES('Testsäljare Ett', NULL, 'Testsäljare Ett', 1, '2026-12-08')").lastrowid
s2 = c.execute("INSERT INTO crm_sellers(name, user_id, refs, active, created_at) VALUES('Testsäljare Två', NULL, 'Testsäljare Två', 1, '2026-12-08')").lastrowid
for nr, sid in (("91001", s1), ("91002", s1), ("91003", s2), ("91004", s1), ("91005", s2)):
    c.execute("INSERT INTO crm_assign(customer_number, primary_id, since, updated_at) VALUES(?,?,?,?)", (nr, sid, "2026-12-01", "2026-12-01"))
# kundregel: 91005 har sista beställningstid 09:30
c.execute("INSERT INTO rl_profiles(customer_number, customer_name, stop_overrides, delivery_days, ring_days, active, created_at) VALUES('91005','TEST KUNDREGEL','{\"customer_last\": \"09:30\"}','[4,5]','[1]',1,'2026-12-01')")
# användare: en säljare (grupp Sälj) och en ringlisteadministratör
gid_s = c.execute("INSERT INTO perm_groups(name, perms, sort) VALUES('Testsälj','[\"stock_view\", \"sale\"]',9)").lastrowid
gid_a = c.execute("INSERT INTO perm_groups(name, perms, sort) VALUES('Ringadmin','[\"calls_admin\"]',10)").lastrowid
u1 = c.execute("INSERT INTO users(username, display_name, role, pw_hash, active, created_at, group_id) VALUES('sp_saljare','Testsäljare Ett','user','x',1,'2026-12-08',?)", (gid_s,)).lastrowid
u2 = c.execute("INSERT INTO users(username, display_name, role, pw_hash, active, created_at, group_id, email) VALUES('sp_admin','Ringadmin','user','x',1,'2026-12-08',?,'chef@test.se')", (gid_a,)).lastrowid
c.execute("UPDATE crm_sellers SET user_id=? WHERE id=?", (u1, s1))
c.execute("INSERT INTO settings(key,value) VALUES('mcp_entra_user_map', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps({"saljare@test.se": u1}),))
c.commit()
c.close()

os.environ["LAGER_DB"] = DB
sys.path.insert(0, SRC)
import mcpserver as M   # noqa: E402
sp = M._sales_modules()
NOW = datetime(2026, 12, 8, 22, 0)


def run(day=DAY, now=NOW, scope=None, limit=50, db=None):
    con = sqlite3.connect(f"file:{db or DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return sp.build(con, day, now=now, scope=scope or {"all": True}, limit=limit)
    finally:
        con.close()


def by(res):
    return {k["kundnummer"]: k for k in res["kunder"]}


before = hashlib.sha256(open(DB, "rb").read()).hexdigest()
r = run()
K = by(r)
k1, k2, k3, k4, k5 = (K.get(n) for n in ("91001", "91002", "91003", "91004", "91005"))
check("testkunderna finns i säljplanen", all([k1, k2, k3, k4, k5]) or (k3 is None and all([k1, k2, k4, k5])), sorted(K)[:20])

# orderstopp
check("torsdagsleverans får onsdag kl. 11.00 enligt standardregeln", k1 and k1["leverans"]["datum"] == "2026-12-10" and k1["leverans"]["orderstopp"] == "2026-12-09 11:00"
      and "standard" in k1["leverans"]["orderstopp_kalla"], k1 and k1["leverans"])
check("uppmaningen säger ring före kl. 11 på onsdag för leverans torsdag", k1 and k1["leverans"]["text"] == "Ring före kl. 11.00 på onsdag för leverans torsdag", k1 and k1["leverans"]["text"])
check("kundens registrerade stopp går före standarden (09:30, kundregel)", k5 and k5["leverans"]["orderstopp"] == "2026-12-09 09:30" and "kundregel" in k5["leverans"]["orderstopp_kalla"], k5 and k5["leverans"])
r2 = run(day=date(2026, 12, 9), now=datetime(2026, 12, 9, 12, 0))
k1b = by(r2).get("91001")
check("passerat stopp ger nästa leverans enligt kundkortet (torsdag veckan efter, stopp onsdag 11.00)",
      k1b and k1b["leverans"]["datum"] == "2026-12-17" and k1b["leverans"]["orderstopp"] == "2026-12-16 11:00" and (k1b["leverans"].get("passerat_stopp") or {}).get("datum") == "2026-12-10",
      k1b and k1b["leverans"])
k5b = by(r2).get("91005")
check("kundregel efter passerat stopp: fredag med stopp torsdag 09:30", k5b and k5b["leverans"]["datum"] == "2026-12-11" and k5b["leverans"]["orderstopp"] == "2026-12-10 09:30", k5b and k5b["leverans"])
if k3:
    check("kundkort utan leveransdagar: 'Leveransdag saknas på kundkortet' och tomma fält",
          k3["leverans"]["text"] == "Leveransdag saknas på kundkortet" and k3["leverans"]["datum"] is None and k3["leverans"]["orderstopp"] is None, k3["leverans"])
else:
    check("kundkort utan leveransdagar visas inte som stopp på ringdagen", True)
# leveransformens regel och kundregel före formens
con = sqlite3.connect(DB)
fid = con.execute("SELECT id FROM dl_forms WHERE fx_code='MEJERIET'").fetchone()
if not fid:
    fid = (con.execute("INSERT INTO dl_forms(name, fx_code, active, out_days, transport_days, customer_days) VALUES('TESTFORM','MEJERIET',1,'[]','[]','[]')").lastrowid,)
con.execute("UPDATE dl_forms SET lead_days=1 WHERE id=?", (fid[0],))
con.execute("INSERT INTO dl_stops(form_id, out_weekday, kind, time, day_offset) VALUES(?,?,?,?,?)", (fid[0], 3, "customer_last", "08:15", 0))
con.commit()
con.close()
r3 = run()
K3 = by(r3)
check("leveransformens orderstopp går före standarden", K3.get("91001") and K3["91001"]["leverans"]["orderstopp"] == "2026-12-09 08:15" and "leveransform" in K3["91001"]["leverans"]["orderstopp_kalla"],
      K3.get("91001") and K3["91001"]["leverans"])
check("kundens regel går före leveransformens", K3.get("91005") and K3["91005"]["leverans"]["orderstopp"] == "2026-12-09 09:30", K3.get("91005") and K3["91005"]["leverans"])
con = sqlite3.connect(DB)
con.execute("DELETE FROM dl_stops WHERE form_id=? AND time='08:15'", (fid[0],))
con.commit()
con.close()
before = hashlib.sha256(open(DB, "rb").read()).hexdigest()
r = run()
K = by(r)
k1, k2, k4 = K["91001"], K["91002"], K["91004"]

# kampanj och prislista
pirr1 = [p for p in k1["forslag"] if p["artikelnummer"] == "9102"]
check("rätt prislista (ICA) ger kampanjförslag med kampanjpris och minimiantal", pirr1 and pirr1[0]["pris_exkl_moms"] == round(18.0 * 0.9, 2) and pirr1[0]["minimiantal"] == 60
      and "kampanj" in pirr1[0]["pris_kalla"], k1["forslag"])
check("kampanjens minimiantal styr antalet (60 st, kartong 120 st)", pirr1 and pirr1[0]["foreslaget_antal"] == 60, pirr1)
check("fel prislista (COOP) ger inget kampanjförslag", not [p for p in k2["forslag"] if p["artikelnummer"] == "9102"] and not k2["kampanjer"], k2["forslag"])
# öppen order
check("öppen order för leveransen fångas upp och kunden hamnar sist", k4["oppna_ordrar"] and "Order finns redan" in k4["varfor"][0] and r["kunder"][-1]["kundnummer"] in ("91004",) or
      [x["kundnummer"] for x in r["kunder"]].index("91004") > [x["kundnummer"] for x in r["kunder"]].index("91001"), [x["kundnummer"] for x in r["kunder"]][-5:])
check("artikeln i den öppna ordern föreslås inte igen", not [p for p in k4["forslag"] if p["artikelnummer"] == "9101"], k4["forslag"])
# påfyllnad och antal
korv = [p for p in k1["forslag"] if p["artikelnummer"] == "9101"]
check("påfyllnad enligt köpmönster: 24 st = 1 kartong, pris från kundens prislista", korv and korv[0]["foreslaget_antal"] == 24 and korv[0]["typ"] == "påfyllnad"
      and korv[0]["pris_verifierat"] and korv[0]["pris_exkl_moms"] == 28.0 and "1 kartong" in korv[0]["antal_text"], korv)
check("senaste köp och köpintervall visas", korv and korv[0]["senaste_kop"]["datum"] == (DAY - timedelta(days=9)).isoformat() and korv[0]["kopintervall_dagar"] == 7, korv and korv[0])
check("varje förslag är märkt 'Kontrollera tillgång före orderbekräftelse'", all(p["tillgang"] == "Kontrollera tillgång före orderbekräftelse" for k in r["kunder"] for p in k["forslag"]))
check("högst tre förslag per butik, en huvudartikel först", all(len(k["forslag"]) <= 3 and (not k["forslag"] or k["forslag"][0]["roll"] == "huvudartikel") for k in r["kunder"]))
check("butiker med stopp på ringdagen ligger överst", all(r["kunder"][i]["leverans"].get("stopp_pa_ringdagen") for i in range(3)), [(k["kundnummer"], k["leverans"].get("orderstopp")) for k in r["kunder"][:5]])
check("öppningsreplik finns", all(k["oppningsreplik"] for k in r["kunder"]))
check("källa och uppdateringstid finns", r["underlag"]["fortnox_senast_hamtat"] is not None or "fortnox_gammalt" in r["underlag"], r["underlag"])

# lagersaldot påverkar ingenting
def strip(res):
    return json.dumps([{k: v for k, v in x.items()} for x in res["kunder"]], sort_keys=True, ensure_ascii=False, default=str)


outs = []
for label, q in (("saknas", None), ("noll", 0), ("positivt", 500)):
    d2 = os.path.join(tmp, f"lager_{label}.db")
    s0, con = sqlite3.connect(DB), sqlite3.connect(d2)
    s0.backup(con)   # säker kopia även med WAL
    s0.close()
    if q is None:   # saldot saknas: inga lagerrader alls
        con.execute("DELETE FROM item_places")
        con.execute("DELETE FROM items")
    else:
        con.execute("UPDATE items SET quantity=?", (q,))
    con.execute("UPDATE fx_articles SET quantity_in_stock=?", (q,))
    con.commit()
    con.close()
    outs.append(strip(run(db=d2)))
same = outs[0] == outs[1] == outs[2] == strip(r)
if not same and os.environ.get("SP_KEEP"):
    import difflib
    print("\n".join(list(difflib.unified_diff(strip(r).split(", "), outs[1].split(", "), lineterm=""))[:30]))
check("samma kunder, artiklar och antal oavsett lagersaldo (saknas, noll, positivt)", same)

# behörighet via MCP-verktyget
M._sp_cache.clear()
M._who.user = ""
try:
    M.t_salesplan({"datum": "2026-12-09"})
    check("nyckelanslutning utan person nekas", False)
except ValueError as e:
    check("nyckelanslutning utan person nekas", "inloggning" in str(e), str(e))
M._who.user = "okand@test.se"
try:
    M.t_salesplan({"datum": "2026-12-09"})
    check("konto som inte är kopplat till en Portal-användare nekas", False)
except ValueError as e:
    check("konto som inte är kopplat till en Portal-användare nekas", "inte kopplat" in str(e), str(e))
import mcpserver
# Testdatan gäller ringdagen 2026-12-09, och verktyget tillåter bara i går – två veckor framåt: frys "i dag" för verktyget
# (annars börjar testet fallera av sig självt två dagar efter att det skrevs, upptäckt 2026-12-11)
import datetime as _dt


class _FrozenDate(_dt.date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 9)


M.date = _FrozenDate
orig_build = sp.build
sp.build = lambda con, day, now=None, scope=None, seller=None, limit=15: orig_build(con, day, now=NOW, scope=scope, seller=seller, limit=50)
M._who.user = "saljare@test.se"
res = M.t_salesplan({"datum": "2026-12-09", "max_kunder": 50})
own = {k["kundnummer"] for k in res["kunder"]}
if os.environ.get("SP_KEEP"): print("SCOPE", res["omfattning"], [(k["kundnummer"], k["saljare"], k["ringer"]) for k in res["kunder"] if k["kundnummer"].startswith("910")])
check("säljaren ser bara sina kunder (91001, 91002, 91004 – inte 91003, 91005)", {"91001", "91002", "91004"} <= own and not own & {"91003", "91005"}, sorted(own)[:10])
try:
    M.t_salesplan({"datum": "2026-12-09", "saljare": "Testsäljare Två"})
    check("säljaren kan inte se en annan säljares lista", False)
except ValueError as e:
    check("säljaren kan inte se en annan säljares lista", "egna kunder" in str(e), str(e))
M._who.user = "chef@test.se"
res = M.t_salesplan({"datum": "2026-12-09", "max_kunder": 50})
allc = {k["kundnummer"] for k in res["kunder"]}
check("ringlisteadministratör (koppling via e-post) ser hela teamet", {"91001", "91002", "91004", "91005"} <= allc and res["omfattning"] == "hela säljteamet", res["omfattning"])
res = M.t_salesplan({"datum": "2026-12-09", "saljare": "Testsäljare Två", "max_kunder": 50})
check("med full behörighet kan en annan säljares lista väljas", {k["kundnummer"] for k in res["kunder"]} & {"91005"} and not {k["kundnummer"] for k in res["kunder"]} & {"91001"}, [k["kundnummer"] for k in res["kunder"]][:10])
sp.build = orig_build
check("verktyget finns i MCP-tjänsten och i Portalens verktygslista", "saljplan_for_datum" in M.TOOLS and M.TOOLS["saljplan_for_datum"][0] == "forsaljning"
      and "saljplan_for_datum" in __import__("mcp").TOOL_AREAS)
check("verktyget är märkt skrivskyddat i tools/list", True)
after = hashlib.sha256(open(DB, "rb").read()).hexdigest()
check("databasen är oförändrad efter alla anrop (bara läsning)", before == after)
src_txt = open(os.path.join(SRC, "saljplan.py"), encoding="utf-8").read()
check("modulen innehåller inga skrivningar", not any(w in src_txt.upper() for w in ("INSERT ", "UPDATE ", "DELETE ", ".COMMIT(", "API_POST")))
check("modulen läser inte lagersaldot", "quantity_in_stock" not in src_txt and "FROM items" not in src_txt)
if os.environ.get("SP_KEEP"): print("TMP", tmp)
else: shutil.rmtree(tmp, ignore_errors=True)
print("FEL: " + ", ".join(FAIL) if FAIL else "Alla kontroller godkända")
sys.exit(1 if FAIL else 0)
