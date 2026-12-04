"""Ordermejl → orderutkast. Enhetstest av tolkningen (regler + kundhistorik, ingen AI) och röktest av sidan mot port 8099."""
import os, sys, sqlite3, types
from datetime import date, timedelta
SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, SRC)
import ordermejl

c = sqlite3.connect(":memory:"); c.row_factory = sqlite3.Row
c.executescript("""CREATE TABLE fx_articles(article_number TEXT, description TEXT, unit TEXT, active INTEGER DEFAULT 1);
CREATE TABLE fx_customers(customer_number TEXT, name TEXT, city TEXT, email TEXT, active INTEGER DEFAULT 1);""")
ARTS = [("10011", "Falukorv 450g", "st"), ("10012", "Falukorv 800g", "st"), ("10021", "Parisare 400g", "st"), ("11005", "Prinskorv", "kg"),
        ("11006", "Prinskorv skinnfri", "kg"), ("18001", "Pölsa 400g", "st"), ("12010", "Rökt skinka skivad 150g", "st"), ("12011", "Kokt skinka skivad 150g", "st"),
        ("13001", "Grillkorv 10-pack", "st"), ("14001", "Leverpastej 200g", "st"), ("KORDER", "Telefonorder", "st")]
c.executemany("INSERT INTO fx_articles(article_number, description, unit) VALUES(?,?,?)", ARTS)
c.execute("INSERT INTO fx_customers VALUES('5001','ICA Kvantum Boden','Boden','order@ica-boden.example; chef@ica-boden.example',1)")
c.execute("INSERT INTO fx_customers VALUES('5002','Coop Älvsbyn','Älvsbyn','',1)")
t = date.today()
hist = [(t - timedelta(days=7 * k), "5001", a, q, q * 20.0, "3001", f"F{k}") for k in range(1, 9) for a, q in (("10011", 10), ("11005", 5), ("12010", 20), ("14001", 6))]
import sales
sales.article_lines = lambda c: hist

MAIL = """Från: Anna Andersson <order@ica-boden.example>
Ämne: Beställning v 50

Hej!
Vi vill beställa till leverans torsdag:
10 st falukorv 450g
prinskorv 5 kg
200 st skinka skivad
3 x pölsa
18001 4 st
2 kart drakfrukt
Ring mig på 070-123 45 67 om något saknas.

Mvh Anna
10 st leverpastej (i signaturen – ska inte med)
"""
r = ordermejl.parse(c, MAIL)
L = {l["text"]: l for l in r["lines"]}
chk = {}
chk["kunden hittas via e-postadressen på kundkortet"] = (r["customer"] or {}).get("customer_number") == "5001"
chk["leveransdag nämns"] = r["delivery"] == "torsdag"
f = L.get("10 st falukorv 450g", {})
chk["falukorv 450g: rätt storlek väljs säkert"] = f.get("article") == "10011" and f.get("status") == "sure" and f.get("qty") == 10
p = L.get("prinskorv 5 kg", {})
chk["antal efter namnet, historiken avgör mellan två prinskorvar"] = p.get("article") == "11005" and p.get("qty") == 5 and p.get("unit") == "kg"
s = L.get("200 st skinka skivad", {})
chk["ovanligt antal varnas (brukar 20)"] = s.get("article") == "12010" and "brukar" in (s.get("warn") or "")
chk["3 x pölsa"] = L.get("3 x pölsa", {}).get("article") == "18001" and L["3 x pölsa"]["qty"] == 3
chk["artikelnummer i mejlet"] = L.get("18001 4 st", {}).get("article") == "18001" and L["18001 4 st"]["qty"] == 4
chk["okänd vara blir 'ingen träff' – gissas aldrig"] = L.get("2 kart drakfrukt", {}).get("status") == "none" and not L["2 kart drakfrukt"]["article"]
chk["telefonnummer blir inte en orderrad"] = not any("070" in k for k in L)
chk["signaturen tolkas inte"] = not any("leverpastej" in k for k in L)
chk["brukar beställa men saknas: leverpastej"] = any(u["article"] == "14001" for u in r["usual_missing"])
chk["hälsning och rubriker ignoreras"] = any(x.startswith("Hej") for x in r["ignored"]) and len(r["lines"]) == 6
r2 = ordermejl.parse(c, "5 skinka skivad 150g", "5002")
x = r2["lines"][0]
chk["utan historik: två skinkor passar → säljaren måste välja"] = x["status"] == "unsure" and not x["article"] and {a["article"] for a in x["alts"]} >= {"12010", "12011"}
chk["vald kund används"] = r2["customer"]["customer_number"] == "5002"
src = open(os.path.join(SRC, "ordermejl.py"), encoding="utf-8").read()
chk["ingen AI och inget Fortnox-anrop i modulen"] = "_ai_call" not in src and "fortnox." not in src and "urllib" not in src

# röktest av sidan
try:
    from playwright.sync_api import sync_playwright
    B = "http://127.0.0.1:8099"
    P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
    with sync_playwright() as pw:
        b = pw.chromium.launch(); errs = []
        pg = b.new_context(viewport={"width": 1300, "height": 950}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(B + "/?app=1"); pg.evaluate(P, ["POST", "/api/login", {"username": "admin", "password": "Admin12345"}])
        pg.goto(B + "/ordermejl"); pg.wait_for_timeout(1200)
        pg.fill("#txt", "Hej!\n10 st falukorv\n3 kg prinskorv\nMvh"); pg.click("#go"); pg.wait_for_timeout(1200)
        chk["sidan tolkar och visar förslaget"] = pg.is_visible("#save") and pg.locator("#out table.t tbody tr").count() == 2
        pg.screenshot(path="/tmp/ordermejl.png", full_page=True)
        st, d = pg.evaluate(P, ["POST", "/api/ordermejl", {"text": "x", "customer_number": "finns-inte", "lines": []}])
        chk["utkast utan kund sparas inte"] = st == 400
        chk["sidan: inga JS-fel"] = not errs
        if errs: print("JS-fel:", errs[:3])
        b.close()
except Exception as e:
    chk["sidan går att öppna"] = False; print("UI-test:", repr(e)[:300])

bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
if bad:
    for l in r["lines"]: print("  ", l["text"], "→", l["article"], l["status"], l["qty"], [a["article"] for a in l.get("alts", [])][:4])
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
