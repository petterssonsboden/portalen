"""Försäljningsanalys (MCP-verktyget forsaljningsanalys, Mattias 2026-12-08). Egen kopia av testdatabasen med påhittade fakturor:
samma datum i fjol, krediteringar med minus, emballage räknas inte, kg och kr/kg, produktgrupp JUL ur CATEGORY, artikelnamn visar
varianterna, kedja och säljare (Mattias/B2B aldrig säljare), tappade kunder, hela veckor, sidindelning utan att summan ändras,
butiksnamn bara med behörighet, saknat underlag skiljs från noll, bara läsning."""
import hashlib, json, os, sqlite3, sys, tempfile
from datetime import date

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TD = os.environ.get("PS_TEST_DIR", "/tmp/r")
tmp = tempfile.mkdtemp(prefix="fa_")
DB = os.path.join(tmp, "lager.db")
s0, c = sqlite3.connect(os.path.join(TD, "lager.db")), sqlite3.connect(DB)
s0.backup(c)
s0.close()
FAIL = []


def check(name, ok, detail=""):
    print(("OK  " if ok else "FEL ") + name + ("" if ok else f" – {detail}"))
    if not ok:
        FAIL.append(name)


for t in ("fx_cinvoice_rows", "fx_cinvoices"):
    c.execute(f"DELETE FROM {t}")
for nr, d, u, note, w in (("8801", "TESTPRINSKORV 500G", "kg", "CATEGORY=KORV:PRINSKORVKP", None), ("8802", "TESTPRINSKORV LÖSVIKT", "kg", "CATEGORY=KORV:PRINSKORVLV", None),
                          ("8803", "TESTJULKORV 300G", "st", "CATEGORY=SÄSONG:JUL", 300), ("8899", "EMBALLAGE TEST", "emballage", "", None)):
    raw = json.dumps({"ArticleNumber": nr, "Description": d, "Note": note, **({"Weight": w} if w else {})})
    c.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, active, raw, detail) VALUES(?,?,?,1,?,?)", (nr, d, u, raw, raw))
for nr, name, pl in (("88001", "TEST ICA ETT", "ICA"), ("88002", "TEST COOP TVÅ", "COOP"), ("88003", "TEST ICA TRE", "ICA")):
    c.execute("INSERT OR REPLACE INTO fx_customers(customer_number, name, active, price_list, raw) VALUES(?,?,1,?,'{}')", (nr, name, pl))
doc = [770000]


def inv(cn, d, rows, credit=0):
    doc[0] += 1
    net = sum(r[2] for r in rows)
    c.execute("INSERT INTO fx_cinvoices(doc, customer_number, customer_name, invoice_date, total, net, vat, freight, admin_fee, credit, cancelled, rows_fetched, rate) "
              "VALUES(?,?,?,?,?,?,0,0,0,?,0,1,1)", (str(doc[0]), cn, cn, d, net * 1.12, net, credit))
    for a, q, v in rows:
        c.execute("INSERT INTO fx_cinvoice_rows(doc, article_number, description, qty, price, total, unit) VALUES(?,?,?,?,?,?,?)", (str(doc[0]), a, a, q, v / q if q else 0, v, "kg"))


inv("88001", "2026-11-10", [("8801", 10, 1000), ("8899", 2, 50)])
inv("88001", "2026-11-20", [("8801", -2, -200)], credit=1)
inv("88002", "2026-11-15", [("8803", 100, 1500), ("8802", 5, 400)])
inv("88001", "2025-11-12", [("8801", 5, 450)])
inv("88003", "2025-11-14", [("8801", 4, 380)])          # köpte i fjol men inte i år
inv("88002", "2025-12-05", [("8803", 50, 700)])
c.execute("DELETE FROM crm_assign WHERE customer_number LIKE '880%'")
mid = c.execute("SELECT id FROM crm_sellers WHERE name='John Mattias Vestberg'").fetchone()
mid = mid[0] if mid else c.execute("INSERT INTO crm_sellers(name, refs, active, created_at) VALUES('John Mattias Vestberg','John Mattias Vestberg',1,'2026-12-01')").lastrowid
s1 = c.execute("INSERT INTO crm_sellers(name, refs, active, created_at) VALUES('Säljare Test','Säljare Test',1,'2026-12-01')").lastrowid
c.execute("INSERT INTO crm_assign(customer_number, primary_id, since, updated_at) VALUES('88001',?,'2026-01-01','2026-01-01')", (s1,))
c.execute("INSERT INTO crm_assign(customer_number, primary_id, since, updated_at) VALUES('88002',?,'2026-01-01','2026-01-01')", (mid,))
c.commit()
c.close()
os.environ["LAGER_DB"] = DB
sys.path.insert(0, SRC)
import mcpserver as M   # noqa: E402
import salesq   # noqa: E402
M._modules()
salesq.srv = M._Srv
import sales   # noqa: E402
sales.srv = M._Srv
before = hashlib.sha256(open(DB, "rb").read()).hexdigest()


def A(names_ok=True, **a):
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        sales._cache["key"] = None
        return salesq.analyse(con, a, names_ok=names_ok, today=date(2026, 12, 8))
    finally:
        con.close()


r = A(fran="2026-11-01", till="2026-12-07")
check("jämförelsen är samma datum i fjol och visas", r["jamforelse"]["fran"] == "2025-11-01" and r["jamforelse"]["till"] == "2025-12-07", r["jamforelse"])
check("krediteringar dras av och emballage räknas inte (1000 − 200 + 1500 + 400 = 2700)", r["totalt"]["kr"] == 2700, r["totalt"])
check("fjolåret med samma grund (450 + 380 + 700 = 1530)", r["totalt"]["jmf_kr"] == 1530, r["totalt"])
check("förändring i kr och procent", r["totalt"]["forandring_kr"] == 1170 and r["totalt"]["forandring_pct"] == round(1170 / 1530 * 100, 1), r["totalt"])
check("kg: kg-artiklar direkt och styckartiklar via vikten (8 + 5 + 100 × 0,3 = 43 kg)", r["totalt"]["kg"] == 43.0, r["totalt"])
check("grunden är fakturerad nettoförsäljning", r["grund"].startswith("fakturerad"))
j = A(fran="2026-11-01", till="2026-12-07", produktgrupp="JUL", uppdelning="artikel")
check("julartiklarna ur CATEGORY (SÄSONG:JUL) och hela försäljningen hålls isär", [x["artikel"] for x in j["artikelurval"]] == ["8803"] and j["totalt"]["kr"] == 1500
      and j["hela_forsaljningen_samma_urval"]["kr"] == 2700, (j["artikelurval"], j["totalt"], j["hela_forsaljningen_samma_urval"]))
n = A(fran="2026-11-01", till="2026-12-07", artikelnamn="testprinskorv", uppdelning="artikel")
check("artikelnamn visar varianterna och redovisar dem var för sig", {x["artikel"] for x in n["artikelurval"]} == {"8801", "8802"} and {x["nyckel"] for x in n["rader"]} == {"8801", "8802"}, n["artikelurval"])
k = A(fran="2026-11-01", till="2026-12-07", uppdelning="kedja", sortering="okning")
check("uppdelning per kedja (prislista)", {x["nyckel"]: x["kr"] for x in k["rader"]}.get("ICA") == 800 and {x["nyckel"]: x["kr"] for x in k["rader"]}.get("COOP") == 1900, k["rader"])
s = A(fran="2026-11-01", till="2026-12-07", uppdelning="saljare")
sk = {x["nyckel"]: x["kr"] for x in s["rader"]}
check("säljare enligt kundfördelningen; Mattias räknas aldrig som säljare", sk.get("Säljare Test") == 800 and "John Mattias Vestberg" not in sk and sk.get("(saknar säljare)") == 1900, sk)
t = A(fran="2026-11-01", till="2026-12-07", artikel="8801", uppdelning="kund", endast_tappade=True)
check("butiker som köpte i fjol men inte i år", [x["nyckel"] for x in t["rader"]] == ["88003"] and t["rader"][0]["butik"] == "TEST ICA TRE", t["rader"])
h = A(fran="2026-11-01", till="2026-12-07", artikel="8801", uppdelning="kund", endast_tappade=True, names_ok=False) if False else None
try:
    A(fran="2026-11-01", till="2026-12-07", uppdelning="kund", names_ok=False)
    check("uppdelning per kund kräver behörighet", False)
except ValueError:
    check("uppdelning per kund kräver behörighet", True)
kk = A(fran="2026-11-01", till="2026-12-07", uppdelning="kedja", names_ok=False)
check("utan behörighet går kedjor att se men inga butiksnamn", "butik" not in json.dumps(kk["rader"]), kk["rader"])
p1 = A(fran="2026-11-01", till="2026-12-07", uppdelning="artikel", antal_rader=1)
p2 = A(fran="2026-11-01", till="2026-12-07", uppdelning="artikel", antal_rader=1, radstart=1)
check("fler rader kan hämtas utan att summan ändras", p1["totalt"] == p2["totalt"] and p1["rader"][0]["nyckel"] != p2["rader"][0]["nyckel"] and p1["nasta_radstart"] == 1, (p1["rader"], p2["rader"]))
w = A(vecka_fran="2026-47", vecka_till="2026-48")
check("hela veckor jämförs med samma veckonummer föregående år", w["period"] == {"fran": "2026-11-16", "till": "2026-11-29"} and w["jamforelse"]["fran"] == "2025-11-17", (w["period"], w["jamforelse"]))
old = A(fran="2025-01-01", till="2025-03-31")
check("saknat underlag skiljs från noll", old["saknat_underlag"] and "saknas" in old["saknat_underlag"][0], old["saknat_underlag"])
check("databasen är oförändrad (bara läsning)", before == hashlib.sha256(open(DB, "rb").read()).hexdigest())
src = open(os.path.join(SRC, "salesq.py"), encoding="utf-8").read()
check("modulen innehåller inga skrivningar och läser inte lagersaldot", not any(x in src.upper() for x in ("INSERT ", "UPDATE ", "DELETE ", ".COMMIT(")) and "quantity_in_stock" not in src)
check("verktyget finns i MCP-tjänsten och i Portalens verktygslista", "forsaljningsanalys" in M.TOOLS and "forsaljningsanalys" in __import__("mcp").TOOL_AREAS)
print("FEL: " + ", ".join(FAIL) if FAIL else "Alla kontroller godkända")
sys.exit(1 if FAIL else 0)
