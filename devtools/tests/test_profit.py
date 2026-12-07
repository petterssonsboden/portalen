"""Test av Lönsamhet (profit.py + static/profit.html) mot en isolerad kopia med påhittade fakturor och kostnader.
Kör: python devtools/tests/test_profit.py  (kräver playwright och tools/apitest.py). Rör aldrig Fortnox."""
import json, os, re, shutil, sqlite3, subprocess, sys, time
from datetime import date, timedelta

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DST, PORT = "/tmp/fork-profit", 8113
B = f"http://127.0.0.1:{PORT}"


def seed(db):
    c = sqlite3.connect(db); t = date.today()
    cat = c.execute("SELECT MIN(id) FROM categories").fetchone()[0]
    arts = {"10011": ("Falukorv 450g", 34.0), "10021": ("Parisare 400g", 32.0), "18001": ("Pölsa 400g", 24.0)}
    for a, (d, p) in arts.items():
        c.execute("INSERT OR REPLACE INTO fx_articles(article_number,description,unit,sales_price,purchase_price,active,raw) VALUES(?,?,'st',?,?,1,'{}')",
                  (a, d, p, 21.0 if a == "10021" else None))
    # 10011: lagerpris 10 kr × 2 lagerenheter per såld = 20 kr; för ett år sedan 7,5 kr (=15 kr) -> kostnaden har stigit 33 %
    cur = c.execute("INSERT INTO items(category_id,name,unit,price,fx_article,fx_factor,active,price_auto) VALUES(?,?,?,?,?,?,1,0)", (cat, "Falukorv halv", "st", 10.0, "10011", 2))
    iid = cur.lastrowid
    c.execute("INSERT INTO price_history(item_id,ts,price,source) VALUES(?,?,?,?)", (iid, (t - timedelta(days=500)).isoformat() + "T08:00", 7.5, "test"))
    c.execute("INSERT INTO price_history(item_id,ts,price,source) VALUES(?,?,?,?)", (iid, (t - timedelta(days=100)).isoformat() + "T08:00", 10.0, "test"))
    doc = 1
    for k in range(1, 7):
        for i in range(0, 470, 14):
            d = (t - timedelta(days=i)).isoformat()
            rows = [("10011", 10, 26.0 if k == 6 else 34.0), ("10021", 10, 32.0), ("18001", 5, 24.0)]
            net = sum(q * p for _, q, p in rows)
            c.execute("INSERT INTO fx_cinvoices(doc,customer_number,customer_name,invoice_date,total,net,vat,freight,admin_fee,credit,cancelled,rate,our_ref,rows_fetched,fetched_at) "
                      "VALUES(?,?,?,?,?,?,?,0,0,0,0,1,'AE',1,?)", (str(doc), str(k), f"Butik {k}", d, net * 1.12, net, net * .12, d))
            for a, q, p in rows:
                c.execute("INSERT INTO fx_cinvoice_rows(doc,article_number,description,qty,price,total) VALUES(?,?,?,?,?,?)", (str(doc), a, arts[a][0], q, p, q * p))
            doc += 1
    c.execute("INSERT INTO notifications(module,priority,title,perm,status,link,created_at,updated_at) VALUES('fortnox','high','Testlarm: Fortnox-hämtningen misslyckades','manage_users','open','/?app=1#fortnox',datetime('now'),datetime('now'))")
    c.commit(); c.close()


def sie_file(accumulated=False):
    """Påhittad SIE typ 2 för 2026: 100 000 kr försäljning/mån, 60 000 inköp/mån, lagerförändring 5 000 bara i juni."""
    L = ['#FLAGGA 0', '#FORMAT PC8', '#SIETYP 2', '#PROGRAM "Test" 1', '#RAR 0 20260101 20261231',
         '#KONTO 3010 "Försäljning livsmedel"', '#KONTO 4010 "Inköp råvaror"', '#KONTO 4990 "Lagerförändring"', '#KONTO 1460 "Lager av handelsvaror"', '#KONTO 7010 "Löner"',
         '#IB 0 1460 200000.00']
    acc = {"3010": 0.0, "4010": 0.0, "4990": 0.0, "1460": 0.0, "7010": 0.0}
    for m in range(1, 12):
        mv = {"3010": -100000.0, "4010": 60000.0, "4990": 5000.0 if m == 6 else 0.0, "1460": -5000.0 if m == 6 else 0.0, "7010": 20000.0}
        for a, v in mv.items():
            acc[a] += v
            if v or accumulated:
                L.append(f"#PSALDO 0 2026{m:02d} {a} {{}} {(acc[a] if accumulated else v):.2f}")
    for a in ("3010", "4010", "4990", "7010"):
        L.append(f"#RES 0 {a} {acc[a]:.2f}")
    L.append(f"#UB 0 1460 {200000 + acc['1460']:.2f}")
    return ("\r\n".join(L) + "\r\n").encode("cp437")


def signal_check(db_src):
    """Lönsamhetssignal för säljare (d-profit-access): bara nivå, aldrig belopp. Körs i en egen kopia av testdatabasen."""
    import types
    db = "/tmp/fork-profit-signal.db"
    con = sqlite3.connect(db_src); bk = sqlite3.connect(db); con.backup(bk); con.close()
    bk.row_factory = sqlite3.Row
    bk.execute("UPDATE fx_articles SET purchase_price=30 WHERE article_number='18001'")  # pölsa säljs för 24 kr -> röd
    bk.commit()
    sys.path.insert(0, DST)
    import profit, sales
    S = {}
    fake = types.SimpleNamespace(get_setting=lambda k, d="": S.get(k, d))
    profit.srv = sales.srv = fake
    res = {}
    S["profit_cfg"] = "{}"
    no = profit.seller_signals(bk, today=date.today())
    res["utan mål: bara röd (pölsa under kostnad)"] = no == {"18001": "red"}
    S["profit_cfg"] = json.dumps({"target_margin": 35})
    m35 = profit.seller_signals(bk, today=date.today())
    res["mål 35 %: falukorv grön, parisare gul, pölsa röd"] = m35 == {"10011": "green", "10021": "yellow", "18001": "red"}
    res["signalen innehåller inga belopp"] = all(v in ("green", "yellow", "red") for v in m35.values())
    rl = open(os.path.join(DST, "ringlista.py"), encoding="utf-8").read()
    res["ringlistan skickar bara nivå + text"] = 'o["sig"] = sigs.get' in rl and not any(k in rl.split("def offers")[1].split("# ===")[0] for k in ('["margin"]', '["cost', '["gp"]'))
    bk.close()
    return res


def explain_unit():
    """profit._explain med påhittade siffror: recept med arbetskostnad och en artikel under kostnad."""
    sys.path.insert(0, DST)
    import profit
    known = [{"article": "A", "name": "Korv", "cost_source": "recipe", "rev": 1000.0, "gp": 300.0, "price": 50.0, "cost_unit": 35.0, "cost_label": "Receptkalkyl: Korv"},
             {"article": "B", "name": "Skinka", "cost_source": "stock", "rev": 500.0, "gp": -100.0, "price": 20.0, "cost_unit": 24.0, "cost_label": "Lagerpris: Skinka"}]
    A = {"A": {"qty": 20.0}, "B": {"qty": 25.0}}
    costs = {"A": {"parts": {"raw": 20.0, "pack": 5.0, "work": 8.0, "other": 2.0}}, "B": {"parts": None}}
    x = profit._explain(known, A, costs, 1.0, 1500.0, 200.0)
    return {
        "förklaring: receptdelar × sålt antal": x["recipe_parts"] == {"raw": 400.0, "pack": 100.0, "work": 160.0, "other": 40.0},
        "förklaring: marginal utan arbete (200+160)/1500": abs(x["margin_ex_work"] - 360 / 1500) < 1e-9,
        "förklaring: negativ artikel + marginal utan den": x["negative"]["count"] == 1 and x["negative"]["top"][0]["article"] == "B" and abs(x["negative"]["margin_without"] - 0.3) < 1e-9,
        "förklaring: per källa": abs(x["by_source"]["recipe"]["margin"] - 0.3) < 1e-9 and abs(x["by_source"]["stock"]["share"] - 1 / 3) < 1e-9,
    }


def main():
    shutil.rmtree(DST, ignore_errors=True)
    shutil.copytree(SRC, DST, ignore=shutil.ignore_patterns("lager.db*", "lager_dev.db*", "__pycache__", ".git", "fortnox_filer", "backup", "logs"))
    subprocess.run(["pkill", "-f", f"server.py --port {PORT}"])
    log = open("/tmp/fork-profit.log", "w")
    srv = subprocess.Popen([sys.executable, "server.py", "--port", str(PORT)], cwd=DST, stdout=log, stderr=subprocess.STDOUT)
    ok = True
    try:
        for _ in range(40):
            time.sleep(.5)
            m = re.search(r"Lösenord:\s+(\S+)", open("/tmp/fork-profit.log", encoding="utf-8").read())
            if m:
                break
        at = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "apitest.py"), encoding="utf-8").read().replace("127.0.0.1:8099", f"127.0.0.1:{PORT}")
        open("/tmp/fork-profit-apitest.py", "w", encoding="utf-8").write(at)
        subprocess.run([sys.executable, "/tmp/fork-profit-apitest.py", m.group(1)], capture_output=True, text=True)
        seed(os.path.join(DST, "lager.db"))
        from playwright.sync_api import sync_playwright
        J = """async([u,m,b])=>{const r=await fetch(u,{method:m||'GET',headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});return [r.status, await r.json().catch(()=>null)]}"""
        with sync_playwright() as p:
            br = p.chromium.launch(); errs = []
            anon = br.new_page(); anon.goto(B + "/")
            st = anon.evaluate(J, ["/api/lonsamhet"])[0]; print("utloggad:", st); ok &= st == 401
            pg = br.new_page(viewport={"width": 1400, "height": 1800}); pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(B + "/")
            pg.evaluate(J, ["/api/login", "POST", {"username": "admin", "password": "Admin12345"}])
            s, d = pg.evaluate(J, ["/api/lonsamhet"])
            ok &= s == 200
            A = {x["article"]: x for x in d["articles"]}
            f = A["10011"]
            chk = {
                "falukorv kostnad 20 (lagerpris×2)": abs(f["cost_unit"] - 20) < 1e-6 and f["cost_source"] == "stock",
                "falukorv bruttovinst = intäkt − 20×antal": abs(f["gp"] - (f["rev"] - 20 * f["qty"])) < 0.01,
                "parisare Fortnox inköpspris": A["10021"]["cost_source"] == "fortnox" and abs(A["10021"]["cost_unit"] - 21) < 1e-6,
                "pölsa utan kostnad räknas inte": "gp" not in A["18001"],
                "täckning < 100 %": 0 < d["total"]["coverage"] < 1,
                "summa = artiklar": abs(d["total"]["gp_known"] - sum(x["gp"] for x in d["articles"] if "gp" in x)) < 0.01,
                "prisspridning hittar butik 6": any(o["key"] == "spread:10011:6" for o in d["opportunities"]),
                "kostnad steg mer än pris": any(o["key"] == "costtrend:10011" for o in d["opportunities"]),
                "inga mål-förslag utan mål": not any(o["kind"] == "margin" for o in d["opportunities"]),
                "underlag listas": len(d["inventory"]) >= 10,
            }
            # potential utan dubbelräkning: per artikel max av typerna
            per = {}
            for o in d["opportunities"]:
                per.setdefault(o["article"], {}).setdefault(o["kind"], 0)
                per[o["article"]][o["kind"]] += o["effect_year"]
            chk["potential utan dubbelräkning"] = abs(d["potential"] - sum(max(v.values()) for v in per.values())) < 0.01
            pg.evaluate(J, ["/api/lonsamhet/installningar", "PUT", {"target_margin": 45}])
            d2 = pg.evaluate(J, ["/api/lonsamhet"])[1]
            chk["målmarginal ger förslag"] = any(o["key"] == "margin:10011" for o in d2["opportunities"])
            chk["ogiltigt mål stoppas"] = pg.evaluate(J, ["/api/lonsamhet/installningar", "PUT", {"target_margin": 120}])[0] == 400
            s1 = pg.evaluate(J, ["/api/lonsamhet/lista", "POST", {"key": "spread:10011:6"}])
            s2 = pg.evaluate(J, ["/api/lonsamhet/lista", "POST", {"key": "spread:10011:6"}])
            chk["lägg i lista + dubblett stoppas"] = s1[0] == 200 and s2[0] == 409
            oid = s1[1]["id"]
            pg.evaluate(J, [f"/api/lonsamhet/lista/{oid}", "PUT", {"status": "genomförd", "actual_year": 12000, "owner": "AE"}])
            L = pg.evaluate(J, ["/api/lonsamhet/lista"])[1]
            chk["verifierat utfall summeras"] = L["sum"]["verified"] == 12000 and L["items"][0]["status"] == "genomförd"
            sim = pg.evaluate(J, ["/api/lonsamhet/simulera", "POST", {"price_pct": 2}])[1]
            b, S = sim["base"], sim["scenarios"]
            chk["simulering +2 % pris"] = abs(S["realistisk"]["d_gp"] - b["rev"] * .02) < 0.5 and abs(S["konservativ"]["d_gp"] - b["rev"] * .01) < 0.5
            sim2 = pg.evaluate(J, ["/api/lonsamhet/simulera", "POST", {"raw_pct": 10}])[1]
            chk["simulering råvara +10 %"] = abs(sim2["scenarios"]["realistisk"]["d_gp"] + sim2["scope"]["raw"] * .1) < 0.5
            ask = pg.evaluate(J, ["/api/lonsamhet/fraga", "POST", {"question": "Hur ökar vi bruttovinsten?"}])
            chk["AI utan nyckel ger tydligt fel + underlag"] = ask[0] == 200 and ask[1]["error"] and ask[1]["facts"]["omsättning_12m"] > 0
            # skärmar och kundportal får aldrig lönsamhet
            chk["perm finns"] = "profit" in open(os.path.join(DST, "server.py"), encoding="utf-8").read()
            st5 = pg.evaluate(J, ["/api/systemstatus"])[1]
            chk["statusrad 1–5, Fortnox röd när ej kopplad"] = [l["n"] for l in st5["lights"]] == [1, 2, 3, 4, 5] and st5["lights"][0]["color"] == "red"
            chk["larmlampan visar vilka larm"] = any("Testlarm" in a["title"] for a in st5.get("alarms", [])) and st5["lights"][4]["color"] == "yellow"
            rl = pg.evaluate(J, ["/api/ringlista/idag?scope=mine"])[1]
            chk["ringlistan säger att kunder saknas"] = rl.get("profiles") == 0
            print("statusrad:", [(l["n"], l["color"], l["text"]) for l in st5["lights"]])
            import base64
            up = pg.evaluate(J, ["/api/lonsamhet/bokforing/sie", "POST", {"b64": base64.b64encode(sie_file()).decode()}])
            print("SIE:", up)
            bk = pg.evaluate(J, ["/api/lonsamhet/bokforing"])[1]
            jun = next(m for m in bk["months"] if m["period"] == "2026-06")
            may = next(m for m in bk["months"] if m["period"] == "2026-05")
            chk["SIE inläst + kontroll OK"] = up[0] == 200 and up[1]["check_ok"] is True and up[1]["mode"] == "movement"
            chk["teckenkodning (å/ö)"] = "Försäljning livsmedel" in json.dumps(pg.evaluate(J, ["/api/lonsamhet/bokforing/detalj?grupp=revenue&period=2026-06"])[1], ensure_ascii=False)
            chk["juni: bruttovinst 35 000, marginal 35 %"] = abs(jun["revenue"] - 100000) < .01 and abs(jun["cogs"] - 65000) < .01 and abs(jun["gp"] - 35000) < .01 and abs(jun["margin"] - .35) < 1e-9
            chk["före lagerförändring 40 %"] = abs(jun["margin_before_stock"] - .40) < 1e-9
            chk["lagervärde 200 000 → 195 000"] = abs(may["inventory_value"] - 200000) < .01 and abs(jun["inventory_value"] - 195000) < .01
            chk["rörelseresultat juni 15 000"] = abs(jun["operating"] - 15000) < .01
            chk["helår 2026"] = abs(bk["years"]["2026"]["gp"] - (1100000 - 665000)) < .01
            chk["lagersignal varnar (bara en månad)"] = bk["signal"] and bk["signal"][0] == "warn"
            up2 = pg.evaluate(J, ["/api/lonsamhet/bokforing/sie", "POST", {"b64": base64.b64encode(sie_file(True)).decode()}])
            bk2 = pg.evaluate(J, ["/api/lonsamhet/bokforing"])[1]
            jun2 = next(m for m in bk2["months"] if m["period"] == "2026-06")
            chk["ackumulerad fil räknas om + ersätter året"] = up2[1]["mode"] == "accumulated" and up2[1]["check_ok"] is True and abs(jun2["gp"] - 35000) < .01 and len(bk2["fys"]) == 1
            M = [dict(g) for g in bk2["map"]]
            for g in M:
                if g["key"] == "material": g["ranges"] = [[4000, 4999]]
                if g["key"] == "stock_change": g["ranges"] = []
            pg.evaluate(J, ["/api/lonsamhet/bokforing/konton", "PUT", {"map": M}])
            jun3 = next(m for m in pg.evaluate(J, ["/api/lonsamhet/bokforing"])[1]["months"] if m["period"] == "2026-06")
            chk["ändrad kontoindelning slår igenom"] = abs(jun3["material"] - 65000) < .01 and abs(jun3["stock_change"]) < .01 and abs(jun3["gp"] - 35000) < .01
            pg.evaluate(J, ["/api/lonsamhet/bokforing/konton", "PUT", {"map": "default"}])
            M2 = [dict(g) for g in pg.evaluate(J, ["/api/lonsamhet/bokforing"])[1]["map"]]
            for g in M2:
                if g["key"] == "excluded": g["ranges"] = [[4990, 4990]]
            pg.evaluate(J, ["/api/lonsamhet/bokforing/konton", "PUT", {"map": M2}])
            bk4 = pg.evaluate(J, ["/api/lonsamhet/bokforing"])[1]
            jun4 = next(m for m in bk4["months"] if m["period"] == "2026-06")
            chk["'Räknas inte' (t.ex. backar) tas bort ur bruttovinsten"] = abs(jun4["gp"] - 40000) < .01 and abs(bk4["excluded_total"] - 5000) < .01
            chk["referens 45,26 % 2026-10-31 jämförs"] = bk4["ref"]["margin"] == 45.26 and bk4["ref"]["model_to"] == "2026-10" and bk4["ref"]["model_margin"] is not None
            pg.evaluate(J, ["/api/lonsamhet/bokforing/konton", "PUT", {"map": "default"}])
            chk["fel fil stoppas"] = pg.evaluate(J, ["/api/lonsamhet/bokforing/sie", "POST", {"text": "hej"}])[0] == 400
            chk["hämta utan Fortnox ger tydligt fel"] = pg.evaluate(J, ["/api/lonsamhet/bokforing/hamta", "POST"])[0] == 400
            chk.update(signal_check(os.path.join(DST, "lager.db")))
            # återkoppling [11]: förklaringen av bruttomarginalen – delarna summerar till totalen
            ex = d2["total"]["explain"]; T = d2["total"]
            chk["förklaring: källorna summerar till totalen"] = (abs(sum(b["rev"] for b in ex["by_source"].values()) - T["rev_known"]) < .01
                and abs(sum(b["gp"] for b in ex["by_source"].values()) - T["gp_known"]) < .01 and ex["by_source"]["stock"]["articles"] == 1 and ex["by_source"]["fortnox"]["articles"] == 1)
            chk["förklaring: inga negativa, utan recept = samma marginal"] = ex["negative"]["count"] == 0 and abs(ex["margin_ex_work"] - T["margin_known"]) < 1e-9
            chk.update(explain_unit())
            # återkoppling [9]: fakturerad försäljning – avstämning per månad och faktura för faktura
            fs = pg.evaluate(J, ["/api/forsaljning"])[1]["summary"]
            rc = fs["reconciliation"][-1]
            mi = pg.evaluate(J, [f"/api/forsaljning/manad?m={rc['month']}"])[1]
            chk["månadens fakturor = avstämningsraden"] = mi["count"] == rc["invoices"] and abs(mi["net"] - rc["net"]) <= 1 and mi["credit_count"] == rc["credit_count"] == 0
            chk["faktura för faktura har nummer/kund/belopp"] = all(x["doc"] and x["name"] and x["net"] > 0 for x in mi["invoices"])
            chk["fel månad ger 400"] = pg.evaluate(J, ["/api/forsaljning/manad?m=2026-1"])[0] == 400
            chk["utloggad får inte fakturor"] = anon.evaluate(J, [f"/api/forsaljning/manad?m={rc['month']}"])[0] == 401
            print("kontroller:"); [print(("  ✓ " if v else "  ✗ ") + k) for k, v in chk.items()]
            ok &= all(chk.values())
            pg.goto(B + "/admin/lonsamhet"); pg.wait_for_timeout(1200)
            for tab in ["mojligheter", "lista", "topp", "artiklar", "kunder", "simulering", "bokforing", "fraga", "underlag", "oversikt"]:
                pg.evaluate(f"location.hash='{tab}'"); pg.wait_for_timeout(250)
                if tab == "simulering":
                    pg.click("#sRun"); pg.wait_for_timeout(400); pg.screenshot(path="/tmp/profit_sim.png", full_page=True)
                if tab == "bokforing":
                    pg.wait_for_timeout(500); pg.click("[data-bk='stock_change|2026-06']"); pg.wait_for_timeout(500)
                    ok &= "4990" in pg.inner_text("#bkDet"); pg.screenshot(path="/tmp/profit_books.png", full_page=True)
                if tab == "topp":
                    pg.wait_for_timeout(200); ok &= "står för 80 %" in pg.inner_text("body"); pg.screenshot(path="/tmp/profit_top.png", full_page=True)
                if tab == "mojligheter":
                    pg.screenshot(path="/tmp/profit_opps.png", full_page=True)
            pg.click("#forklaring summary"); pg.wait_for_timeout(200)
            ft = pg.inner_text("#forklaring"); okx = "Totalt" in ft and "Lagerpris" in ft and "Fortnox inköpspris" in ft and "ingen arbetskostnad" in ft; print("förklaring visas:", okx)
            ok &= okx
            pg.screenshot(path="/tmp/profit_overview.png", full_page=True)
            pg.goto(B + "/admin/forsaljning"); pg.wait_for_timeout(1200)
            ft = pg.inner_text("body"); okf = "Hur ser jag om siffrorna stämmer" in ft and pg.query_selector("#months tr[data-m]") is not None
            pg.click("#months tr[data-m]"); pg.wait_for_timeout(800)
            okf &= pg.query_selector("#monthcard") is not None and "Summa" in pg.inner_text("#monthcard")
            print("fakturerad försäljning-sidan:", okf); ok &= okf
            pg.screenshot(path="/tmp/forsaljning.png", full_page=True)
            pg.set_viewport_size({"width": 390, "height": 900}); pg.screenshot(path="/tmp/forsaljning_mobil.png", full_page=False)
            pg.set_viewport_size({"width": 1400, "height": 1800})
            pg.goto(B + "/admin/lonsamhet"); pg.wait_for_timeout(1000)
            ok &= pg.is_visible("#psStat"); pg.click("#psStat"); pg.wait_for_timeout(200); ok &= pg.is_visible("#psStatP")
            pg.screenshot(path="/tmp/status_pop.png")
            ok &= "Testlarm" in pg.inner_text("#psStatP")
            pg.goto(B + "/ringlista"); pg.wait_for_timeout(1500); t_rl = pg.inner_text("body"); print("ringlista tom:", "inga kunder än" in t_rl); ok &= "inga kunder än" in t_rl
            pg.goto(B + "/?app=1"); pg.wait_for_timeout(1500); n_bars = pg.evaluate("document.querySelectorAll('#psStat').length")
            print("statusrader på startsidan:", n_bars); ok &= n_bars == 1
            print("JS-fel:", errs); ok &= not errs
            br.close()
        ok &= "Traceback" not in open("/tmp/fork-profit.log", encoding="utf-8").read()
    finally:
        srv.terminate()
    print("RESULTAT:", "OK" if ok else "FEL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
