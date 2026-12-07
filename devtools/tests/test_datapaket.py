"""Datapaket för AI (Lönsamhet → Datapaket). Kontrollerar innehåll, att känsliga uppgifter aldrig följer med och att exporten loggas.
Server på port 8099 (testkopia, PS_TEST_DIR)."""
import os, sqlite3, urllib.request
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

B = "http://127.0.0.1:8099"; DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
T = """async(u)=>{const r=await fetch(u,{headers:{'X-Requested-With':'lagerapp'}});return [r.status, r.headers.get('content-disposition')||'', await r.text()]}"""
c = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
t = date.today(); d1 = (t - timedelta(days=20)).isoformat()
cols = [r[1] for r in c.execute("PRAGMA table_info(fx_customers)")]
c.execute("DELETE FROM fx_customers WHERE customer_number='DP1'")
vals = {"customer_number": "DP1", "name": "Hemliga Butiken AB", "city": "Boden", "active": 1, "email": "inkop@hemligabutiken.example", "phone": "070-555 01 23", "your_reference": "Kontakt Kontaktsson"}
use = [k for k in vals if k in cols]
c.execute(f"INSERT INTO fx_customers({','.join(use)}) VALUES({','.join('?' * len(use))})", [vals[k] for k in use])
c.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, active, purchase_price) VALUES('DPA1','Datapaketskorv 400g','st',1,12)")
icols = [r[1] for r in c.execute("PRAGMA table_info(fx_invoices)")]; rcols = [r[1] for r in c.execute("PRAGMA table_info(fx_invoice_rows)")]
c.commit(); c.close()

chk = {}
# enhetskontroll med exempeldata: kundnamn, receptnamn och kundmöjligheter följer bara med när det är valt
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import datapaket, profit
_orig = profit.analyze
profit.analyze = lambda c: {"total": {"from": "2025-12-01", "to": "2026-11-30", "rev": 1000000, "coverage": .8, "gp_known": 300000, "margin_known": .375, "articles": 2, "articles_known": 1},
    "articles": [{"article": "10011", "name": "Falukorv 450g", "rev": 600000, "qty": 20000, "unit": "st", "gp": 200000, "margin": .33, "cost_source": "recipe", "cost_label": "Receptkalkyl: Hemligt recept 7"},
                 {"article": "X9", "name": "Utan kostnad", "rev": 400000, "qty": 5, "unit": "kg"}],
    "customers": [{"customer": "5001", "name": "ICA Hemlig", "rev": 500000, "gp_known": 150000, "margin": .3, "coverage": .9, "articles": 12}],
    "opportunities": [{"title": "ICA Hemlig betalar 12 % under median för Falukorv", "effect_year": 20000, "basis": "b", "uncertainty": "u", "kind": "spread", "customer": "5001"},
                      {"title": "Falukorv under målmarginal", "effect_year": 5000, "basis": "b", "uncertainty": "u", "kind": "margin", "customer": ""}], "potential": 25000}
mem = sqlite3.connect(":memory:"); mem.row_factory = sqlite3.Row
u1 = datapaket.build(mem, False, False, ["oversikt", "artiklar", "kunder", "mojligheter"])[0]; u2 = datapaket.build(mem, True, False, ["kunder", "mojligheter"])[0]
profit.analyze = _orig
chk["exempeldata utan kundnamn: kund som nummer, inga namn, inga kundmöjligheter"] = "ICA Hemlig" not in u1 and "Kund 5001" in u1 and "under målmarginal" in u1
chk["receptets namn följer aldrig med – bara 'receptkalkyl'"] = "Hemligt recept" not in u1 and "receptkalkyl" in u1
chk["artikel utan kostnad visas som 'kostnad saknas', inte som förlust"] = "kostnad saknas" in u1
chk["exempeldata med kundnamn: namn och kundmöjligheter med"] = "ICA Hemlig (5001)" in u2 and "under median" in u2
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1300, "height": 950}, accept_downloads=True).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1")
    A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, info = A("GET", "/api/datapaket")
    chk["avsnitten och 'finns aldrig med' visas"] = st == 200 and len(info["sections"]) == 9 and any("Recept" in x for x in info["never"])
    st, cd, txt = pg.evaluate(T, "/api/datapaket/fil?kundnamn=0&saljare=0")
    chk["filen laddas ner som .md"] = st == 200 and "petterssons-datapaket-" in cd and cd.endswith('.md"') and txt.startswith("# Petterssons Charkuteri – datapaket")
    chk["inledningen förklarar siffrorna och säger att inget ska hittas på"] = "Läs detta först" in txt and "exklusive moms" in txt and "Hitta inte på siffror" in txt
    chk["utan kundnamn: inga kundnamn i filen"] = "Hemliga Butiken" not in txt and "Kunder står som kundnummer" in txt
    chk["kontaktuppgifter finns aldrig med"] = all(x not in txt for x in ("hemligabutiken.example", "070-555", "Kontaktsson"))
    st, cd, txt2 = pg.evaluate(T, "/api/datapaket/fil?kundnamn=1&saljare=1")
    chk["med kundnamn: fortfarande inga kontaktuppgifter"] = st == 200 and all(x not in txt2 for x in ("hemligabutiken.example", "070-555", "Kontaktsson")) and "Kunder står med namn" in txt2
    chk["inga recept eller nycklar i filen"] = all(x not in (txt + txt2).lower() for x in ("ingrediens", "api-nyckel", "lösenord:", "sk-ant", "xai-"))
    st, cd, txt3 = pg.evaluate(T, "/api/datapaket/fil?delar=prognos")
    chk["valda avsnitt: bara det som kryssats i"] = st == 200 and "## Fakturerad försäljning per månad" not in txt3 and "## Kunder" not in txt3
    log = A("GET", "/api/datapaket")[1]["log"]
    chk["varje export loggas med vem och vilka val"] = len(log) >= 3 and log[0]["username"] == "admin" and [l["names"] for l in log[:3]] == [0, 1, 0]
    g = A("POST", "/api/permgroups", {"name": "Sälj (datapakettest)", "perms": ["stock_view", "sale", "calls"]})[1]["id"]
    A("POST", "/api/users", {"username": "dptest", "display_name": "Dp Test", "password": "Dptest12345", "group_ids": [g]})
    p2 = b.new_context().new_page(); p2.goto(B + "/?app=1")
    p2.evaluate(P, ["POST", "/api/login", {"username": "dptest", "password": "Dptest12345"}]); p2.evaluate(P, ["POST", "/api/me/password", {"old": "Dptest12345", "new": "Dptest123456"}])
    chk["utan behörigheten Lönsamhet går filen inte att hämta"] = p2.evaluate(T, "/api/datapaket/fil")[0] == 403
    pg.goto(B + "/admin/lonsamhet#datapaket"); pg.wait_for_timeout(2500)
    body = pg.inner_text("#body")
    chk["fliken Datapaket visas med knapp och logg"] = "Ladda ner datapaketet" in body and "Finns aldrig med" in body and pg.locator("#dpGo").count() == 1
    pg.check("#dpn"); pg.wait_for_timeout(400)
    chk["val av kundnamn ändrar länken"] = "kundnamn=1" in pg.get_attribute("#dpGo", "href")
    pg.screenshot(path="/tmp/datapaket.png", full_page=True)
    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    b.close()
open("/tmp/datapaket_exempel.md", "w").write(txt2)
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
