"""Test av ledningsdashboarden (mgmt.py + static/ledning.html) mot en isolerad kopia med syntetiska data.
Kör: python devtools/tests/test_mgmt.py   (kräver playwright; tools/apitest.py för att sätta admin-lösenordet)
Skapar ALDRIG något i Fortnox – all data är påhittad och ligger i /tmp/fork-mgmt."""
import json, os, random, re, shutil, sqlite3, subprocess, sys, time
from datetime import date, timedelta

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DST, PORT = "/tmp/fork-mgmt", 8111
B = f"http://127.0.0.1:{PORT}"


def setup():
    shutil.rmtree(DST, ignore_errors=True)
    shutil.copytree(SRC, DST, ignore=shutil.ignore_patterns("lager.db*", "__pycache__", ".git", "fortnox_filer"))
    p = os.path.join(DST, "server.py"); s = open(p, encoding="utf-8").read()
    if "import mgmt" not in s:  # registrera modulen i testkopian (originalet rörs inte)
        s = s.replace("import crm\n", "import crm\nimport mgmt\n", 1)
        s = s.replace("        crm.init(sys.modules[__name__], c)\n", "        crm.init(sys.modules[__name__], c)\n        mgmt.init(sys.modules[__name__], c)\n", 1)
        s = s.replace("+ crm.ROUTES", "+ crm.ROUTES + mgmt.ROUTES", 1)
        s = s.replace('        if path == "/admin/project-status":', '        if path == "/admin/ledning":\n            path = "/ledning.html"\n        if path == "/admin/project-status":', 1)
        open(p, "w", encoding="utf-8").write(s)


def seed(db):
    random.seed(5)
    c = sqlite3.connect(db); t = date.today()
    arts = [("10011", "Gammeldags falukorv 450g", 34), ("10021", "Parisare 400g", 32), ("14001", "Bacon 140g", 22), ("12001", "Isterband 300g", 38),
            ("16001", "Ost & Bacon 400g", 36), ("18001", "Pölsa 400g", 24)]
    for a, d, p in arts:
        c.execute("INSERT OR REPLACE INTO fx_articles(article_number,description,unit,sales_price,active,raw) VALUES(?,?,'st',?,1,'{}')", (a, d, p))
    doc = 1
    for k in range(1, 41):
        basket = random.sample(arts, random.randint(2, 5)); ref = random.choice(["AE", "EL", "SN"])
        stop = k % 7 == 0; lose = k % 5 == 0
        for i in range(0, 560, random.choice([7, 14])):
            d = t - timedelta(days=i)
            if stop and i < 120:
                continue
            c.execute("INSERT INTO fx_orders(doc,customer_number,customer_name,order_date,delivery_date,cancelled,rows_fetched,our_ref) VALUES(?,?,?,?,?,0,1,?)",
                      (str(doc), str(k), f"ICA Butik {k}", d.isoformat(), d.isoformat(), ref))
            for a, n, p in basket:
                if k % 4 == 0 and a == basket[0][0] and i < 100:
                    continue  # slutat köpa en artikel
                q = 10 * (0.5 if lose and i < 90 else 1)
                c.execute("INSERT INTO fx_order_rows(doc,article_number,description,ordered,delivered,price,total) VALUES(?,?,?,?,?,?,?)", (str(doc), a, n, q, q, p, p * q))
            doc += 1
    c.commit(); c.close()


def main():
    setup()
    subprocess.run(["pkill", "-f", f"server.py --port {PORT}"])
    log = open("/tmp/fork-mgmt.log", "w")
    srv = subprocess.Popen([sys.executable, "server.py", "--port", str(PORT)], cwd=DST, stdout=log, stderr=subprocess.STDOUT)
    ok = True
    try:
        for _ in range(40):
            time.sleep(.5)
            m = re.search(r"Lösenord:\s+(\S+)", open("/tmp/fork-mgmt.log", encoding="utf-8").read())
            if m:
                break
        # apitest sätter admin-lösenordet till Admin12345; kör en kopia mot testporten
        at = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "apitest.py"), encoding="utf-8").read().replace("127.0.0.1:8099", f"127.0.0.1:{PORT}")
        open("/tmp/fork-mgmt-apitest.py", "w", encoding="utf-8").write(at)
        r = subprocess.run([sys.executable, "/tmp/fork-mgmt-apitest.py", m.group(1)], capture_output=True, text=True)
        print("apitest:", (r.stdout.strip().splitlines() or ["?"])[-1])
        seed(os.path.join(DST, "lager.db"))
        from playwright.sync_api import sync_playwright
        LOGIN = """async(c)=>{const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:JSON.stringify(c)});return r.status}"""
        with sync_playwright() as p:
            b = p.chromium.launch(); errs = []
            anon = b.new_page(); anon.goto(B + "/admin/ledning"); anon.wait_for_timeout(1200)
            st = anon.evaluate("fetch('/api/ledning',{headers:{'X-Requested-With':'lagerapp'}}).then(r=>r.status)")
            print("utloggad /api/ledning:", st); ok &= st == 401
            pg = b.new_page(viewport={"width": 1400, "height": 2600}); pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(B + "/"); print("login:", pg.evaluate(LOGIN, {"username": "admin", "password": "Admin12345"}))
            t0 = time.time()
            d = pg.evaluate("fetch('/api/ledning',{headers:{'X-Requested-With':'lagerapp'}}).then(r=>r.json())")
            print("svarstid s:", round(time.time() - t0, 2))
            need = ["k", "forecast", "sellers", "opportunities", "contact", "losing", "growth_articles", "unassigned", "calc", "notes"]
            miss = [x for x in need if x not in d]; print("saknade nycklar:", miss); ok &= not miss
            checks = {"r12>0": d["k"]["r12"]["value"] > 0, "opps": len(d["opportunities"]) > 0, "opps<=20": len(d["opportunities"]) <= 20,
                      "contact": len(d["contact"]) > 0, "losing": len(d["losing"]) > 0, "growth": len(d["growth_articles"]) > 0,
                      "unassigned=40": d["unassigned_count"] == 40, "calc.customers": d["calc"]["customers"] == 40,
                      "calc.median>0": d["calc"]["median_month_per_article"] > 0, "sorterat": all(d["opportunities"][i]["value_year"] >= d["opportunities"][i + 1]["value_year"] for i in range(len(d["opportunities"]) - 1))}
            print("kontroller:", checks); ok &= all(checks.values())
            print("exempel möjlighet:", d["opportunities"][0]); print("kalkyl-indata:", d["calc"])
            pg.goto(B + "/admin/ledning"); pg.wait_for_timeout(1800)
            pg.click("#cSug"); pg.wait_for_timeout(300)
            pg.screenshot(path="/tmp/ledning.png", full_page=True)
            hero = pg.inner_text("#cOut .hero b"); print("kalkylator realistisk:", hero); ok &= hero.strip() not in ("", "0 kr")
            print("JS-fel:", errs); ok &= not errs
            b.close()
    finally:
        srv.terminate()
    print("RESULTAT:", "OK" if ok else "FEL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
