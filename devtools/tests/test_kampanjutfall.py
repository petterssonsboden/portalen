"""Etapp 2: kampanjutfall, budget, region och förklaring (Mattias 2026-12-08). Egen kopia av testdatabasen med påhittade data."""
import hashlib, json, os, sqlite3, sys, tempfile
from datetime import date

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TD = os.environ.get("PS_TEST_DIR", "/tmp/r")
tmp = tempfile.mkdtemp(prefix="ku_")
DB = os.path.join(tmp, "lager.db")
s0, c = sqlite3.connect(os.path.join(TD, "lager.db")), sqlite3.connect(DB)
s0.backup(c); s0.close()
FAIL = []


def check(name, ok, detail=""):
    print(("OK  " if ok else "FEL ") + name + ("" if ok else f" – {detail}"))
    if not ok:
        FAIL.append(name)


raw = json.dumps({"ArticleNumber": "6601", "Description": "KAMPANJKORV 450G", "Weight": 450})
c.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, sales_price, active, raw, detail) VALUES('6601','KAMPANJKORV 450G','st',40,1,?,?)", (raw, raw))
c.execute("INSERT INTO fx_prices(price_list, article_number, from_qty, price) VALUES('KTEST','6601',0,40)")
for nr, name, zp in (("66001", "KAMP ETT", "96133"), ("66002", "KAMP TVÅ", "90325"), ("66003", "KAMP TRE", "")):
    c.execute("INSERT OR REPLACE INTO fx_customers(customer_number, name, active, price_list, raw, delivery_zip) VALUES(?,?,1,'KTEST','{}',?)", (nr, name, zp))
cid = c.execute("INSERT INTO camp(name, price_list, date_from, date_to, status) VALUES('Testkampanj','KTEST','2026-11-16','2026-11-20','publicerad')").lastrowid
c.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct, min_order, rec_price) VALUES(?,?,?,?,?)", (cid, "6601", 10, 24, 59))
doc = [660000]


def order(cn, dd, q, price):
    doc[0] += 1
    c.execute("INSERT INTO fx_orders(doc, customer_number, customer_name, order_date, delivery_date, cancelled, total, our_ref) VALUES(?,?,?,?,?,0,?, 'x')", (str(doc[0]), cn, cn, dd, dd, q * price))
    c.execute("INSERT INTO fx_order_rows(doc, article_number, description, ordered, unit, price, total) VALUES(?,?,?,?,?,?,?)", (str(doc[0]), "6601", "KAMPANJKORV 450G", q, "st", price, q * price))


for wk in ("2026-10-23", "2026-10-30", "2026-11-06"):   # referensperiod: 10 st i veckan
    order("66001", wk, 10, 40)
order("66001", "2026-11-17", 48, 36)   # kampanj, kampanjpris
order("66002", "2026-11-18", 24, 40)   # kampanj, ordinarie pris
order("66001", "2026-12-01", 12, 40)   # återköp efter kampanjen
c.commit(); c.close()
os.environ["LAGER_DB"] = DB
sys.path.insert(0, SRC)
import mcpserver as M   # noqa: E402
import salesq   # noqa: E402
M._modules(); salesq.srv = M._Srv
before = hashlib.sha256(open(DB, "rb").read()).hexdigest()
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True); con.row_factory = sqlite3.Row
r = salesq.campaign_outcome(con, cid, names_ok=True, today=date(2026, 12, 20), weeks_ref=4, weeks_after=4)
x = r["villkor_och_utfall"][0]
check("kampanjfönstret följer kampanjreglerna (fredag före till fredag i veckan)", r["kampanjfonster_leveransdag"]["fran"] == "2026-11-13" and r["kampanjfonster_leveransdag"]["till"] == "2026-11-20", r["kampanjfonster_leveransdag"])
check("villkor: kampanjpris, rabatt, minimiantal och rek. utpris", x["kampanjpris"] == 36.0 and x["rabatt_pct"] == 10 and x["minimiantal"] == 24 and x["rek_utpris"] == 59, x)
check("volym och deltagande butiker (72 st, 2 butiker av 3)", x["kampanj_antal"] == 72 and r["deltagande_butiker"]["antal"] == 2 and r["deltagande_butiker"]["av_butiker_pa_prislistan"] == 3, (x, r["deltagande_butiker"]))
check("kg ur artikelvikten", x["kampanj_kg"] == round(72 * 0.45, 1), x)
check("referensperioden ger lyft mot snitt per vecka (7,5/vecka → +64,5)", x["referens_antal_per_vecka"] == 7.5 and x["lyft_antal"] == 64.5, x)
check("rabatt enligt villkor och enligt orderpriser hålls isär (288 mot 192)", x["rabatt_kr_enligt_villkor"] == 288 and x["rabatt_kr_enligt_orderpriser"] == 192, x)
check("återköp: 1 av 2 kampanjköpare köpte igen", x["aterkop"]["butiker_som_kopte_igen"] == 1 and x["aterkop"]["av_kampanjkopare"] == 2, x["aterkop"])
check("konsumentförsäljning och kampanjkostnader anges som saknade", any("konsument" in s for s in r["saknas"]) and any("kostnader" in s for s in r["saknas"]))
r2 = salesq.campaign_outcome(con, cid, names_ok=False, today=date(2026, 11, 18))
check("pågående kampanj märks preliminär och återköpet väntar", r2["status"].startswith("pågår") and "status" in r2["villkor_och_utfall"][0]["aterkop"], r2["status"])
check("utan behörighet visas inga butiksnamn", isinstance(r2["deltagande_butiker"]["butiker"], str))
a = salesq.analyse(con, {"fran": "2026-11-13", "till": "2026-11-20", "grund": "order", "kedja": "KTEST", "uppdelning": "region"}, today=date(2026, 12, 20))
reg = {y["nyckel"]: y["kr"] for y in a["rader"]}
check("uppdelning per län ur postnumret", reg.get("Norrbotten") == 48 * 36 and reg.get("Västerbotten") == 24 * 40, reg)
b = salesq.analyse(con, {"fran": "2026-11-01", "till": "2026-11-30", "jamfor": "budget"}, today=date(2026, 12, 20))
check("budget utan aktiv version: saknas, inget påhittat", b["budget"]["status"] == "saknas", b["budget"])
e = salesq.analyse(con, {"fran": "2026-11-13", "till": "2026-11-20", "grund": "order", "kedja": "KTEST", "jamfor": "period", "jamfor_fran": "2026-10-23", "jamfor_till": "2026-10-30", "forklaring": True}, today=date(2026, 12, 20))
f = e["vad_forklarar_forandringen"]
check("förklaring: kunder och artiklar som förklarar förändringen med andel", f["artikel"]["okade_mest"][0]["nyckel"] == "6601" and f["kund"]["okade_mest"][0]["butik"] == "KAMP TVÅ"
      and f["artikel"]["okade_mest"][0]["andel_av_forandringen_pct"] == 100.0, f)
con.close()
check("verktygen finns i MCP-tjänsten och i Portalens lista", all(t in M.TOOLS and t in __import__("mcp").TOOL_AREAS for t in ("kampanjutfall", "kampanjlista")))
check("databasen är oförändrad", before == hashlib.sha256(open(DB, "rb").read()).hexdigest())
print("FEL: " + ", ".join(FAIL) if FAIL else "Alla kontroller godkända")
sys.exit(1 if FAIL else 0)
