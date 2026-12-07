"""Test av Kontrollcenter och avvikelsekontroll (control.py + static/control.html) mot en isolerad kopia med påhittade ordrar.
Kör: python devtools/tests/test_control.py  (kräver playwright). Rör aldrig Fortnox."""
import os, re, shutil, sqlite3, subprocess, sys, time
from datetime import date, timedelta

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DST, PORT = "/tmp/fork-control", 8114
B = f"http://127.0.0.1:{PORT}"


def seed(db):
    c = sqlite3.connect(db); t = date.today()
    doc = 1000

    def order(cn, name, d, deliv, rows, total=None):
        nonlocal doc
        doc += 1
        tot = total if total is not None else sum(q * p for _, q, p in rows)
        c.execute("INSERT INTO fx_orders(doc,customer_number,customer_name,order_date,delivery_date,cancelled,rows_fetched,total,our_ref) VALUES(?,?,?,?,?,0,1,?,?)",
                  (str(doc), cn, name, d, deliv, tot, "AE"))
        for a, q, p in rows:
            c.execute("INSERT INTO fx_order_rows(doc,article_number,description,ordered,delivered,price,total) VALUES(?,?,?,?,?,?,?)",
                      (str(doc), a, {"A": "Falukorv", "B": "Bacon", "C": "Isterband"}[a], q, q, p, q * p))
        return str(doc)

    for cn, name in (("1", "Butik Ett"), ("2", "Butik Två"), ("3", "Butik Tre")):
        for k in range(10, 0, -1):
            d = (t - timedelta(days=7 * k)).isoformat()
            order(cn, name, d, d, [("A", 10, 30.0), ("B", 5, 20.0)])
    tm = (t + timedelta(days=1)).isoformat()
    x = order("1", "Butik Ett", t.isoformat(), tm, [("A", 120, 30.0), ("C", 4, 25.0)])   # 12× mängd, ny artikel, B saknas
    y = order("1", "Butik Ett", t.isoformat(), tm, [("B", 5, 20.0)])                     # dubbel leveransdag
    z = order("2", "Butik Två", t.isoformat(), tm, [("A", 10, 40.0), ("B", 5, 20.0)])    # pris +33 %
    w = order("3", "Butik Tre", t.isoformat(), tm, [("A", 10, 30.0), ("B", 5, 20.0)])    # normal
    v = order("3", "Butik Tre", t.isoformat(), (t + timedelta(days=2)).isoformat(), [("A", 200, 30.0)])  # avvikande men fakturerad
    c.execute("UPDATE fx_orders SET invoice_ref='5001' WHERE doc=?", (v,))
    c.commit(); c.close()
    return x, y, z, w


def main():
    shutil.rmtree(DST, ignore_errors=True)
    shutil.copytree(SRC, DST, ignore=shutil.ignore_patterns("lager.db*", "lager_dev.db*", "__pycache__", ".git", "fortnox_filer", "backup", "logs"))
    subprocess.run(["pkill", "-f", f"server.py --port {PORT}"])
    log = open("/tmp/fork-control.log", "w")
    srv = subprocess.Popen([sys.executable, "server.py", "--port", str(PORT)], cwd=DST, stdout=log, stderr=subprocess.STDOUT)
    ok = True
    try:
        for _ in range(40):
            time.sleep(.5)
            m = re.search(r"Lösenord:\s+(\S+)", open("/tmp/fork-control.log", encoding="utf-8").read())
            if m:
                break
        at = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "apitest.py"), encoding="utf-8").read().replace("127.0.0.1:8099", f"127.0.0.1:{PORT}")
        open("/tmp/fork-control-apitest.py", "w", encoding="utf-8").write(at)
        subprocess.run([sys.executable, "/tmp/fork-control-apitest.py", m.group(1)], capture_output=True, text=True)
        x, y, z, w = seed(os.path.join(DST, "lager.db"))
        from playwright.sync_api import sync_playwright
        J = """async([u,m,b])=>{const r=await fetch(u,{method:m||'GET',headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});return [r.status, await r.json().catch(()=>null)]}"""
        with sync_playwright() as p:
            br = p.chromium.launch(); errs = []
            anon = br.new_page(); anon.goto(B + "/")
            ok &= anon.evaluate(J, ["/api/kontrollcenter"])[0] == 401
            pg = br.new_page(viewport={"width": 1300, "height": 1600}); pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(B + "/"); pg.evaluate(J, ["/api/login", "POST", {"username": "admin", "password": "Admin12345"}])
            d = pg.evaluate(J, ["/api/kontrollcenter"])[1]
            by = {o["doc"]: o for o in d["orders"]}
            kinds = lambda doc: {f["kind"]: f for f in by.get(doc, {"flags": []})["flags"]}
            chk = {
                "12× mängd = hög": kinds(x).get("qty_high", {}).get("sev") == "hög",
                "ny artikel": "new_article" in kinds(x),
                "brukar ingå: tilläggsorder räknas ihop (Bacon finns i 2:a ordern)": "missing_usual" not in kinds(x) and "missing_usual" not in kinds(y),
                "dubbel leveransdag": "duplicate" in kinds(x) and "duplicate" in kinds(y),
                "pris +33 % = medel": kinds(z).get("price_diff", {}).get("sev") == "medel",
                "normal order flaggas inte": w not in by,
                "fakturerad order visas inte": not any(o["customer_number"] == "3" for o in d["orders"]),
                "högst prioritet först": d["orders"][0]["max"] == "hög",
                "räknare": d["sections"]["orders"]["high"] == 2,
            }
            s1 = pg.evaluate(J, [f"/api/kontrollcenter/order/{z}", "PUT", {"status": "checked"}])
            d2 = pg.evaluate(J, ["/api/kontrollcenter"])[1]
            chk["markera kontrollerad"] = s1[0] == 200 and next(o for o in d2["orders"] if o["doc"] == z)["review"]["status"] == "checked" and d2["sections"]["orders"]["open"] == 2
            c = sqlite3.connect(os.path.join(DST, "lager.db")); c.execute("UPDATE fx_order_rows SET ordered=1 WHERE doc=? AND article_number='B'", (z,)); c.commit(); c.close()
            d3 = pg.evaluate(J, ["/api/kontrollcenter"])[1]
            chk["ändrad order visas igen"] = next(o for o in d3["orders"] if o["doc"] == z)["review"] is None
            chk["fel status stoppas"] = pg.evaluate(J, [f"/api/kontrollcenter/order/{z}", "PUT", {"status": "x"}])[0] == 400
            for k, v in chk.items():
                print(("  ✓ " if v else "  ✗ ") + k)
            ok &= all(chk.values())
            print("exempel:", [(f["sev"], f["text"], f["basis"]) for f in by[x]["flags"]])
            pg.goto(B + "/admin/kontrollcenter"); pg.wait_for_timeout(1500)
            ok &= "Avvikelser i kommande ordrar" in pg.inner_text("body")
            # återkoppling [10]: förklaringen syns öppen första gången, stängd efter att man fällt ihop den (även efter uppdatering)
            intro = pg.is_visible("#intro[open]") and "Vad är Kontrollcentret till för?" in pg.inner_text("#intro") and "Ovanligt stor mängd" in pg.inner_text("#intro")
            print("förklaring öppen första gången:", intro); ok &= intro
            pg.screenshot(path="/tmp/control_intro.png", full_page=False)
            pg.click("#intro summary"); pg.wait_for_timeout(200); pg.reload(); pg.wait_for_timeout(1500)
            closed = pg.query_selector("#intro") is not None and pg.query_selector("#intro[open]") is None
            print("förklaring stängd efter omladdning:", closed); ok &= closed
            pg.click(f"[data-rv='{x}'][data-st='checked']"); pg.wait_for_timeout(800)
            pg.screenshot(path="/tmp/control.png", full_page=True)
            print("JS-fel:", errs); ok &= not errs
            br.close()
        ok &= "Traceback" not in open("/tmp/fork-control.log", encoding="utf-8").read()
    finally:
        srv.terminate()
    print("RESULTAT:", "OK" if ok else "FEL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
