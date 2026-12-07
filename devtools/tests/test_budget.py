"""Test av budgetverktyget (budget.py + static/budget.html + kpi.budget) mot en isolerad kopia med syntetiska data.
Kör: python devtools/tests/test_budget.py   (kräver playwright; devtools/tests/apitest.py sätter admin-lösenordet)
Skapar ALDRIG något i Fortnox – all data är påhittad och ligger i /tmp/fork-budget. Originalets databas rörs inte."""
import json, os, random, re, shutil, sqlite3, subprocess, sys, time
from datetime import date, timedelta

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DST, PORT = "/tmp/fork-budget", 8112
B = f"http://127.0.0.1:{PORT}"
LOG = "/tmp/fork-budget.log"
# Säsong i den syntetiska datan: hög december/juni (jul, midsommar), låg juli/januari
SEASON = [0.80, 0.95, 1.00, 1.05, 1.10, 1.25, 0.55, 0.90, 1.00, 1.05, 1.10, 1.45]
OUTLIER_DOC = "F-EXTREM"


def setup():
    shutil.rmtree(DST, ignore_errors=True)
    shutil.copytree(SRC, DST, ignore=shutil.ignore_patterns("lager.db*", "__pycache__", ".git", "fortnox_filer"))
    p = os.path.join(DST, "server.py"); s = open(p, encoding="utf-8").read()
    if "import budget" not in s:  # registrera modulen i testkopian (originalet rörs inte)
        s = s.replace("import crm\n", "import crm\nimport budget\n", 1)
        s = s.replace("        crm.init(sys.modules[__name__], c)\n", "        crm.init(sys.modules[__name__], c)\n        budget.init(sys.modules[__name__], c)\n", 1)
        s = s.replace("+ crm.ROUTES", "+ crm.ROUTES + budget.ROUTES", 1)
        s = s.replace('        if path == "/admin/project-status":', '        if path == "/admin/budget":\n            path = "/budget.html"\n        if path == "/admin/project-status":', 1)
        open(p, "w", encoding="utf-8").write(s)
    assert "budget.ROUTES" in s and '"/admin/budget"' in s, "kunde inte patcha server.py i testkopian"


def workday(d):
    return d.weekday() < 5


def seed(db):
    random.seed(11)
    c = sqlite3.connect(db); t = date.today()
    arts = [("10011", "Falukorv 450g", 34), ("10021", "Parisare 400g", 32), ("14001", "Bacon 140g", 22), ("12001", "Isterband 300g", 38)]
    for a, d, p in arts:
        c.execute("INSERT OR REPLACE INTO fx_articles(article_number,description,unit,sales_price,active,raw) VALUES(?,?,'st',?,1,'{}')", (a, d, p))
    refs = ["AE", "EL", "SN"]
    start = date(t.year - 3, 1, 1)
    inv_n, ord_n = 1000, 1
    d = start
    while d <= t:
        if workday(d):
            yrs = (d - start).days / 365.0
            for k in range(1, 31):
                if (k + d.toordinal()) % 5:  # varje kund handlar ungefär var femte arbetsdag
                    continue
                if k > 26 and d.year < t.year - 1:
                    continue  # nya kunder de senaste åren
                if k == 3 and d.year >= t.year - 1:
                    continue  # tappad kund (slutade efter förrförra året)
                base = 2600 * SEASON[d.month - 1] * (1.08 ** yrs) * random.uniform(.8, 1.2)
                price_f = 1.03 ** yrs
                rows, net = [], 0
                for a, desc, p in random.sample(arts, 2):
                    q = max(1, round(base / 2 / (p * price_f)))
                    tot = round(q * p * price_f, 2); rows.append((a, desc, q, p * price_f, tot)); net += tot
                doc = f"F{inv_n}"; inv_n += 1
                c.execute("INSERT INTO fx_cinvoices(doc,customer_number,customer_name,invoice_date,total,net,vat,freight,admin_fee,credit,cancelled,rate,our_ref,rows_fetched,fetched_at) "
                          "VALUES(?,?,?,?,?,?,?,0,0,0,0,1,?,1,?)", (doc, str(k), f"Butik {k}", d.isoformat(), net * 1.12, net, net * .12, refs[k % 3], t.isoformat()))
                for a, desc, q, p, tot in rows:
                    c.execute("INSERT INTO fx_cinvoice_rows(doc,article_number,description,qty,price,total) VALUES(?,?,?,?,?,?)", (doc, a, desc, q, p, tot))
                # orderingång (samma affär som order)
                od = str(ord_n); ord_n += 1
                c.execute("INSERT INTO fx_orders(doc,customer_number,customer_name,order_date,delivery_date,cancelled,rows_fetched,our_ref) VALUES(?,?,?,?,?,0,1,?)",
                          (od, str(k), f"Butik {k}", d.isoformat(), d.isoformat(), refs[k % 3]))
                for a, desc, q, p, tot in rows:
                    c.execute("INSERT INTO fx_order_rows(doc,article_number,description,ordered,delivered,price,total) VALUES(?,?,?,?,?,?,?)", (od, a, desc, q, q, p, tot))
                # enstaka kreditfakturor
                if random.random() < 0.01:
                    cd = f"K{inv_n}"; inv_n += 1; cr = -round(net * .3, 2)
                    c.execute("INSERT INTO fx_cinvoices(doc,customer_number,customer_name,invoice_date,total,net,vat,freight,admin_fee,credit,credit_ref,cancelled,rate,our_ref,rows_fetched,fetched_at) "
                              "VALUES(?,?,?,?,?,?,?,0,0,1,?,0,1,?,1,?)", (cd, str(k), f"Butik {k}", d.isoformat(), cr * 1.12, cr, cr * .12, doc, refs[k % 3], t.isoformat()))
                    c.execute("INSERT INTO fx_cinvoice_rows(doc,article_number,description,qty,price,total) VALUES(?,?,?,?,?,?)", (cd, rows[0][0], rows[0][1], -1, -cr, cr))
        d += timedelta(days=1)
    # en extrem engångsfaktura (ska flaggas och inte styra budgeten)
    od = date(t.year - 1, 5, 14)
    while not workday(od):
        od += timedelta(days=1)
    c.execute("INSERT INTO fx_cinvoices(doc,customer_number,customer_name,invoice_date,total,net,vat,freight,admin_fee,credit,cancelled,rate,our_ref,rows_fetched,fetched_at) "
              "VALUES(?,?,?,?,?,?,?,0,0,0,0,1,'AE',1,?)", (OUTLIER_DOC, "5", "Butik 5", od.isoformat(), 450000 * 1.12, 450000, 450000 * .12, t.isoformat()))
    c.execute("INSERT INTO fx_cinvoice_rows(doc,article_number,description,qty,price,total) VALUES(?,?,?,?,?,?)", (OUTLIER_DOC, "10011", "Falukorv 450g", 13000, 34.6, 450000))
    # kundregister för okategoriserade kunder (återkoppling [8]): BK/PK = kommun, LKAB är ingen kommun, ICA i Stockholm = Övriga Sverige
    for cn, name, zipc, city in [("1", "BK Hedenskolan", "", ""), ("2", "PK Strömnäs förskola", "", ""),
                                 ("4", "LKAB Testgruvan", "98132", "Kiruna"), ("6", "ICA Nära Testbutiken", "11122", "Stockholm")]:
        c.execute("INSERT OR REPLACE INTO fx_customers(customer_number,name,zip,city) VALUES(?,?,?,?)", (cn, name, zipc, city))
    # en gammal manuell budget i kpi_budget (ska migreras till utkast, aldrig användas direkt)
    c.commit(); c.close()
    return od


def kpi_budget_value(year):
    """Kör kpi.budget i en egen process mot testkopians databas (samma kod som skärmarna använder)."""
    code = ("import sys,sqlite3; sys.path.insert(0,'.'); import kpi; from datetime import date\n"
            "c=sqlite3.connect('lager.db'); v=kpi.budget(c,'orders',date(%d,1,1),date(%d,12,31)); print(repr(v))" % (year, year))
    r = subprocess.run([sys.executable, "-c", code], cwd=DST, capture_output=True, text=True)
    return r.stdout.strip() or r.stderr.strip()


def main():
    setup()
    subprocess.run(["pkill", "-f", f"server.py --port {PORT}"])
    log = open(LOG, "w")
    srv = subprocess.Popen([sys.executable, "server.py", "--port", str(PORT)], cwd=DST, stdout=log, stderr=subprocess.STDOUT)
    ok, res = True, {}

    def check(name, cond, info=""):
        nonlocal ok
        res[name] = bool(cond); ok &= bool(cond)
        print(("OK  " if cond else "FEL ") + name + (f"  [{info}]" if info else ""))

    try:
        m = None
        for _ in range(60):
            time.sleep(.5)
            m = re.search(r"Lösenord:\s+(\S+)", open(LOG, encoding="utf-8").read())
            if m:
                break
        at = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "apitest.py"), encoding="utf-8").read().replace("127.0.0.1:8099", f"127.0.0.1:{PORT}")
        open("/tmp/fork-budget-apitest.py", "w", encoding="utf-8").write(at)
        r = subprocess.run([sys.executable, "/tmp/fork-budget-apitest.py", m.group(1)], capture_output=True, text=True)
        print("apitest:", (r.stdout.strip().splitlines() or ["?"])[-1])
        seed(os.path.join(DST, "lager.db"))
        ny = date.today().year + 1

        check("kpi.budget utan aktiv version = None", kpi_budget_value(ny) == "None", kpi_budget_value(ny))

        from playwright.sync_api import sync_playwright
        LOGIN = """async(c)=>{const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:JSON.stringify(c)});return r.status}"""
        API = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status,j]}"""
        with sync_playwright() as p:
            b = p.chromium.launch(); errs = []
            anon = b.new_page(); anon.goto(B + "/admin/budget"); anon.wait_for_timeout(800)
            st = anon.evaluate("fetch('/api/budget/analys',{headers:{'X-Requested-With':'lagerapp'}}).then(r=>r.status)")
            check("utloggad /api/budget/analys = 401", st == 401, st)
            pg = b.new_page(viewport={"width": 1400, "height": 2400}); pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(B + "/"); print("login:", pg.evaluate(LOGIN, {"username": "admin", "password": "Admin12345"}))
            call = lambda m, u, body=None: pg.evaluate(API, [m, u, body])

            t0 = time.time(); s, an = call("GET", "/api/budget/analys"); print("analys svarstid s:", round(time.time() - t0, 2))
            check("analys tillgänglig, fakturerat underlag", s == 200 and an["available"] and an["basis"] == "invoiced", f"{s} {an.get('basis') if an else ''}")
            docs = [o["doc"] for o in an["outliers"]]
            check("extrem engångsfaktura flaggas", OUTLIER_DOC in docs, docs[:5])
            check("inga vanliga fakturor flaggas", len(docs) <= 2, len(docs))
            idx = an["season_index"]
            check("säsongsindex: dec > jul", idx[11] > idx[6] * 1.8, [round(x, 2) for x in idx])
            check("R12-tillväxt mellan 0 och 20 %", 0 < (an["growth_r12_pct"] or 0) < 20, an["growth_r12_pct"])
            check("nya och förlorade kunder", any(x["new"] for x in an["customers"][1:]) and any(x.get("lost") for x in an["customers"]), an["customers"])
            check("dimensioner säljare/län/grupp/kedja", all(an["dims"][k] for k in ("seller", "county", "group", "chain")), {k: len(v) for k, v in an["dims"].items()})
            U = {g["key"]: {r["customer_number"] for r in g["rows"]} for g in an.get("uncat") or []}
            check("okategoriserade: tre listor", set(U) == {"county_unknown", "county_other", "chain_none"}, list(U))
            check("BK/PK-kunder = kommun + Norrbotten (inte okategoriserade)", not ({"1", "2"} & (U.get("county_unknown", set()) | U.get("chain_none", set()))), U.get("county_unknown"))
            check("kedjetabellen har Bodens och Piteå kommun", {"Bodens kommun", "Piteå kommun"} <= {x["key"] for x in an["dims"]["chain"]}, [x["key"] for x in an["dims"]["chain"]][:8])
            check("LKAB räknas inte som Luleå kommun", "4" in U.get("chain_none", set()) and "4" not in U.get("county_unknown", set()), "")
            check("Stockholmskund under Övriga Sverige", U.get("county_other") == {"6"}, U.get("county_other"))
            check("kund utan kundkort under Okänt län", "7" in U.get("county_unknown", set()), len(U.get("county_unknown", ())))
            check("pris-/volymeffekt", an["price_volume"] and an["price_volume"]["price_pct"] > 0, an["price_volume"] and an["price_volume"]["price_pct"])

            s, pr = call("POST", "/api/budget/forslag", {"years": [ny, ny + 1]})
            check("förslag svarar", s == 200, s)
            p1 = pr["proposals"][0]; sc = {x["scenario"]: x for x in p1["scenarios"]}
            amts = [sc[k]["amount"] for k in ("cautious", "realistic", "offensive")]
            check("scenarierna skiljer sig (försiktig < realistisk < offensiv)", amts[0] < amts[1] < amts[2], amts)
            check("målscenario 50 Mkr finns", "target" in sc, list(sc))
            p2 = pr["proposals"][1]
            tg = {x["scenario"]: x for x in p2["scenarios"]}.get("target")
            if p2["year"] == 2028:
                check("målscenario 2028 = 50 Mkr", tg and abs(tg["amount"] - 50e6) < 1000, tg and tg["amount"])
            mon = list(sc["realistic"]["months"].values())
            check("månadsfördelning summerar till årsbudget", abs(sum(mon) - sc["realistic"]["amount"]) < 2, (sum(mon), sc["realistic"]["amount"]))
            check("månadsfördelning följer säsongen (dec > jul, ej lika månader)", mon[11] > mon[6] * 1.8 and len(set(round(x) for x in mon)) > 6, [round(x / 1000) for x in mon])
            s, cu = call("POST", "/api/budget/forslag", {"years": [ny], "growth": 12})
            cs = {x["scenario"]: x for x in cu["proposals"][0]["scenarios"]}
            check("egen tillväxt 12 % ger eget scenario", "custom" in cs and abs(cs["custom"]["growth_pct"] - 12) < .01, cs.get("custom", {}).get("growth_pct"))
            s, ca = call("POST", "/api/budget/forslag", {"years": [ny], "amount": 9000000})
            cs = {x["scenario"]: x for x in ca["proposals"][0]["scenarios"]}
            check("eget belopp 9 Mkr", "custom" in cs and abs(cs["custom"]["amount"] - 9e6) < 2, cs.get("custom", {}).get("amount"))

            s, vl = call("GET", "/api/budget/versioner")
            check("versionslista", s == 200, s)
            s, v = call("POST", "/api/budget/versioner", {"year": ny, "scenario": "realistic", "name": f"Test realistisk {ny}"})
            check("spara som utkast", s == 200 and v["status"] == "draft", (s, v and v.get("status")))
            vid = v["id"]
            s, v = call("GET", f"/api/budget/versioner/{vid}")
            L = v["lines"]; co = L["company"]
            for dim in ("seller", "group", "county"):
                keys = [k for k in L if k.startswith(dim + ":")]
                diff = max(abs(sum(L[k].get(per, 0) for k in keys) - co[per]) for per in co) if keys else 1e9
                check(f"{dim}-summor = företaget per månad", keys and diff <= 1, f"{len(keys)} st, max diff {diff}")
            per = f"{ny}-03"; nv = co[per] + 100000
            s, v2 = call("PUT", f"/api/budget/versioner/{vid}", {"months": {per: nv}})
            s, v2 = call("GET", f"/api/budget/versioner/{vid}")
            keys = [k for k in v2["lines"] if k.startswith("seller:")]
            check("manuell månad i utkast + säljare räknas om", v2["lines"]["company"][per] == nv and abs(sum(v2["lines"][k][per] for k in keys) - nv) <= 1, v2["lines"]["company"][per])

            s, _ = call("POST", f"/api/budget/versioner/{vid}/aktivera", {"confirm": True})
            check("utkast kan inte aktiveras (kräver godkänd)", s in (400, 409), s)
            s, _ = call("POST", f"/api/budget/versioner/{vid}/godkann", {})
            check("godkänn", s == 200, s)
            s, _ = call("PUT", f"/api/budget/versioner/{vid}", {"months": {per: 1}})
            check("godkänd version är låst", s in (400, 409), s)
            s, _ = call("POST", f"/api/budget/versioner/{vid}/aktivera", {})
            check("aktivering utan confirm nekas", s in (400, 409), s)
            check("kpi.budget fortfarande None (godkänd men ej aktiv)", kpi_budget_value(ny) == "None", kpi_budget_value(ny))
            s, _ = call("POST", f"/api/budget/versioner/{vid}/aktivera", {"confirm": True})
            check("aktivera med confirm", s == 200, s)
            kv = kpi_budget_value(ny)
            check("kpi.budget med aktiv version = årsbudget", kv not in ("None", "") and abs(float(kv) - sum(v2["lines"]["company"].values())) < 5, kv)
            # ny version för samma år → den gamla arkiveras vid aktivering
            s, w = call("POST", "/api/budget/versioner", {"year": ny, "scenario": "cautious", "name": f"Test försiktig {ny}"})
            call("POST", f"/api/budget/versioner/{w['id']}/godkann", {}); call("POST", f"/api/budget/versioner/{w['id']}/aktivera", {"confirm": True})
            s, vl = call("GET", "/api/budget/versioner")
            stv = {x["id"]: x["status"] for x in vl["versions"]}
            check("bara en aktiv per år, den tidigare arkiveras", stv[vid] == "archived" and stv[w["id"]] == "active", stv)
            check("logg förs", len(vl["log"]) >= 4, len(vl["log"]))
            s, ak = call("GET", f"/api/budget/aktiv?year={ny}")
            check("/api/budget/aktiv ger aktiv version", s == 200 and ak["version"]["id"] == w["id"], s)

            r = pg.request.get(B + f"/api/budget/versioner/{w['id']}/export", headers={"X-Requested-With": "lagerapp"})
            body = r.body()
            check("Excel-export (xlsx)", r.status == 200 and body[:2] == b"PK", (r.status, len(body)))
            open("/tmp/budget-export.xlsx", "wb").write(body)

            s, fc = call("GET", f"/api/budget/prognos?year={date.today().year}")
            check("prognos svarar med 12 månader och årsprognos", s == 200 and len(fc["rows"]) == 12 and fc["expected_year"] > 0, (s, fc and fc.get("expected_year")))
            s, fn = call("GET", f"/api/budget/prognos?year={ny}")
            check("prognos nästa år mot aktiv budget", s == 200 and fn["budget_version"] and fn["budget_year"] > 0, s)

            for tab in ("analys", "forslag", "versioner", "prognos"):
                pg.goto(B + "/admin/budget#" + tab); pg.wait_for_timeout(1800)
                txt = pg.inner_text("#body")
                check(f"sidan /admin/budget#{tab} renderar", "Laddar" not in txt[:20] and "Fel" not in txt[:10] and len(txt) > 200, txt[:80].replace("\n", " "))
                pg.screenshot(path=f"/tmp/budget-{tab}.png", full_page=True)
            pg.goto(B + "/admin/budget#analys"); pg.wait_for_timeout(1800)
            txt = pg.inner_text("#body")
            check("analysen visar okategoriserade kunder", "okategoriserade kunder" in txt.lower() and "okänt län" in txt.lower() and pg.locator("a[href='/?kundfilter=county_other#customers']").count() == 1, "")
            pg.goto(B + "/?kundfilter=county_other#customers"); pg.wait_for_timeout(2500)
            rows = pg.inner_text("#cuList")
            check("länken öppnar Kunder filtrerat på Övriga Sverige", pg.eval_on_selector("#crCounty", "e=>e.value") == "Övriga Sverige" and "ICA Nära Testbutiken" in rows and "BK Hedenskolan" not in rows, pg.eval_on_selector("#crCounty", "e=>e.value"))
            pg.screenshot(path="/tmp/budget-kunder-filter.png", full_page=False)
            pg.goto(B + "/?kundfilter=county_unknown#customers"); pg.wait_for_timeout(2500)
            rows = pg.inner_text("#cuList")
            check("filtret Okänt län", pg.eval_on_selector("#crCounty", "e=>e.value") == "__none" and "Butik 7" in rows and "BK Hedenskolan" not in rows, "")
            pg.goto(B + "/#screens"); pg.wait_for_timeout(1500)
            check("Budget-länk i appen (Skärmar & mål)", pg.locator("#view-screens .sectionhead a[href='/admin/budget']").is_visible(), "")
            pg.goto(B + "/admin/budget#versioner"); pg.wait_for_timeout(1500)
            pg.click(f"[data-open='{w['id']}']"); pg.wait_for_timeout(800)
            check("versionsdetalj visas", "per säljare" in pg.inner_text("#vDet").lower())
            check("inga JS-fel", not errs, errs)
            b.close()
    finally:
        srv.terminate()
    print("RESULTAT:", "OK" if ok else "FEL", f"({sum(res.values())}/{len(res)})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
