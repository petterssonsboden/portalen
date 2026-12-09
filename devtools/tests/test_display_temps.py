"""Vyn Temperaturer i skärmprofilerna (Mattias 2026-12-09): samma mätplatser, ordning och larmfärger som temperaturskylten.
Körs i testläge (exempelvärden) – ingen trafik till Celsiview."""
import json, os, sqlite3
from playwright.sync_api import sync_playwright

DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
for k, v in (("sk_demo", "1"), ("sk_hidden", '["demo3"]'), ("sk_order", '["demo0","demo4"]')):
    db.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
db.execute("DELETE FROM disp_profiles WHERE name='TT Temperaturer'")
pid = db.execute("INSERT INTO disp_profiles(name,views,settings,private,updated_at) VALUES('TT Temperaturer',?,?,0,'2026-12-09')",
                 (json.dumps([{"type": "temps", "seconds": 30}, {"type": "sales", "seconds": 20}]), json.dumps({"animations": False, "refresh": 30, "names": False}))).lastrowid
db.commit()
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1600, "height": 900}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, j = A("GET", "/api/display/admin")
    chk["Temperaturer finns att välja bland vyerna i skärmprofilerna"] = st == 200 and j["views"].get("temps", "").startswith("Temperaturer")
    pg.goto(f"{B}/display?preview={pid}"); pg.wait_for_timeout(3000)
    t = pg.inner_text("body")
    chk["vyn ritas i en vanlig (inte privat) profil, med testlägesmärkning"] = "TESTLÄGE" in t and "Kyl 1" in t
    chk["larm: för varmt visas (Kvarnrum 9,2 över 8)"] = "FÖR VARMT" in t and pg.locator(".tp.bad", has_text="Kvarnrum").count() == 1
    chk["ingen kontakt visas för givare som inte rapporterat (Chockkyl)"] = "INGEN KONTAKT" in t and pg.locator(".tp.lost", has_text="Chockkyl").count() == 1
    names = pg.locator(".tp > div:first-child > span:first-child").all_inner_texts()
    chk["skyltens ordning efter larmen och dolda mätplatser (Kvarnrum larmar först, sedan Kyl 1, Chockkyl; Expedition dold)"] = names[:3] == ["Kvarnrum", "Kyl 1", "Chockkyl"] and "Expedition" not in names
    big = pg.locator(".tp.bad").first
    chk["larmande mätplats står först och är dubbelt så bred"] = names[0] == "Kvarnrum" and big.bounding_box()["width"] > 1.8 * pg.locator(".tp.ok").first.bounding_box()["width"]
    chk["lågt batteri visas som BYT BATTERI på rätt givare och i rubriken"] = pg.locator(".tp.lb", has_text="Kyl 2").count() == 1 and "BYT BATTERI" in t and "1 byt batteri" in t
    bl = lambda sel: pg.evaluate(f"getComputedStyle(document.querySelector('{sel}')).borderLeftColor")
    chk["färger som skylten: grön kant för OK, röd för larm, grå för ingen kontakt"] = bl(".tp.ok") == "rgb(47, 158, 91)" and bl(".tp.bad") == "rgb(229, 72, 77)" and bl(".tp.lost") == "rgb(91, 98, 93)"
    chk["källraden säger Celsiview på temperaturvyn"] = pg.inner_text("#src") == "Källa: Celsiview"
    pg.screenshot(path="/tmp/display_temps.png")
    chk["inga JS-fel"] = not errs
    if errs: print(errs[:3])
    b.close()
for k in ("sk_demo", "sk_hidden", "sk_order"):
    db.execute("DELETE FROM settings WHERE key=?", (k,))
db.execute("DELETE FROM disp_profiles WHERE id=?", (pid,)); db.commit()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
raise SystemExit(1 if bad else 0)
