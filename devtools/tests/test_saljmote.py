"""Säljmötet (Mattias 2026-12-10): en sida som samlar förra veckans försäljning, kampanjveckor, produktionsbesked, listningar, ärenden,
marknadsplan och överskott, och punkter (beslut/att göra) som följer med tills de bockas av. Servern på 8099 (admin/Admin12345)."""
import json, os, sqlite3, time
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

B = "http://127.0.0.1:8099"; DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status,j]}"""
chk = {}; T = date.today(); MON = T - timedelta(days=T.weekday()); PMON = MON - timedelta(days=7)
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
db.execute("DELETE FROM sm_points WHERE text LIKE 'SM %'")
db.execute("DELETE FROM camp_rows WHERE camp_id IN (SELECT id FROM camp WHERE name LIKE 'SM %')"); db.execute("DELETE FROM camp WHERE name LIKE 'SM %'")
cid = db.execute("INSERT INTO camp(name, price_list, date_from, date_to, status) VALUES('SM Vecka', 'SMKEDJA', ?, ?, 'publicerad')", ((MON + timedelta(days=7)).isoformat(), (MON + timedelta(days=11)).isoformat())).lastrowid
db.execute("INSERT OR REPLACE INTO fx_articles(article_number,description,unit,sales_price,active,raw) VALUES('SMA1','SM MÖTESKORV','st',10,1,'{}')")
db.execute("INSERT INTO camp_rows(camp_id, article_number, discount_pct) VALUES(?, 'SMA1', 3)", (cid,))
# en gammal öppen punkt från förra veckans möte ska följa med, en gammal klar punkt ska inte
db.execute("INSERT INTO sm_points(meeting, kind, text, status, created_at) VALUES(?, 'gora', 'SM gammal öppen', 'oppen', ?)", (PMON.isoformat(), PMON.isoformat()))
db.execute("INSERT INTO sm_points(meeting, kind, text, status, done_at, created_at) VALUES(?, 'gora', 'SM gammal klar', 'klar', ?, ?)", (PMON.isoformat(), PMON.isoformat() + " 10:00", PMON.isoformat()))
db.commit()
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 1000}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, d = A("GET", "/api/saljmote")
    keys = ("sales", "campaigns", "production", "listings", "cases", "marketing", "surplus")
    chk["alla delar räknas utan fel (försäljning, kampanjer, produktionsbesked, listningar, ärenden, marknadsplan, överskott)"] = st == 200 and d["meeting"] == MON.isoformat() and all("error" not in d[k] for k in keys)
    chk["försäljningen gäller förra veckan (måndag–söndag före mötet)"] = d["sales"]["week_from"] == PMON.isoformat() and d["sales"]["week_to"] == (MON - timedelta(days=1)).isoformat()
    sm = [k for k in d["campaigns"]["rows"] if k["name"] == "SM Vecka"]
    chk["kampanjveckorna framåt med varor"] = len(sm) == 1 and sm[0]["articles"] == ["SM MÖTESKORV"] and sm[0]["n_rows"] == 1
    chk["produktionsbesked för mötesveckan och nästa"] = len(d["production"]["weeks"]) == 2 and d["production"]["weeks"][0]["from"] == MON.isoformat()
    tx = [x["text"] for x in d["points"]]
    chk["öppna punkter från tidigare möten följer med, klara från tidigare veckor gör det inte"] = "SM gammal öppen" in tx and "SM gammal klar" not in tx and next(x for x in d["points"] if x["text"] == "SM gammal öppen")["carried"]
    bad = [A("POST", "/api/saljmote/punkt", x)[0] for x in ({"text": " "}, {"text": "SM x", "kind": "fel"}, {"text": "SM x", "due": "imorgon"}, {"text": "SM ring 070-123 45 67"}, {"text": "SM x", "owner_id": 999999})]
    chk["punkter: tom text, okänd typ, fel datum, kontaktuppgift och okänd ansvarig nekas"] = bad == [400] * 5
    # sidan
    pg.goto(B + "/saljmote"); pg.wait_for_selector("#grid .sec")
    t = pg.inner_text("body")
    pg.screenshot(path="/tmp/saljmote.png", full_page=True)
    chk["sidan visar alla delar"] = all(w in t for w in ("Förra veckans försäljning", "Kampanjveckor framåt", "Produktionsbesked", "Listningar att följa upp", "Öppna ärenden", "Marknadsplan två veckor fram", "Överskott att sälja", "Beslut och att göra")) and "SM MÖTESKORV" in t
    pg.fill("#add [name=text]", "SM Ring alla ICA om julkampanjen"); pg.select_option("#add [name=kind]", "beslut"); pg.fill("#add [name=due]", (T + timedelta(days=3)).isoformat())
    with pg.expect_response(lambda x: "/api/saljmote/punkt" in x.url and x.request.method == "POST"):
        pg.click("#add button")
    pg.wait_for_selector(".pt:has-text('SM Ring alla ICA')")
    row = db.execute("SELECT kind, meeting, status FROM sm_points WHERE text='SM Ring alla ICA om julkampanjen'").fetchone()
    chk["ny punkt sparas på mötesveckan som beslut"] = row == ("beslut", MON.isoformat(), "oppen")
    with pg.expect_response(lambda x: "/api/saljmote/punkt/" in x.url and x.request.method == "PUT"):
        pg.locator(".pt:has-text('SM gammal öppen') input[type=checkbox]").check()
    pg.wait_for_selector(".pt.done:has-text('SM gammal öppen')")
    r2 = db.execute("SELECT status, done_by FROM sm_points WHERE text='SM gammal öppen'").fetchone()
    chk["bocka av: punkten blir klar med vem och när"] = r2[0] == "klar" and r2[1]
    pg.click("#next"); pg.wait_for_timeout(1500)
    chk["nästa vecka: avbockad punkt följer inte med, öppen gör det"] = "SM gammal öppen" not in pg.inner_text("#points") and "SM Ring alla ICA" in pg.inner_text("#points") and "Vecka" in pg.inner_text("#wk")
    chk["inga JS-fel"] = not errs
    if errs: print(errs[:3])
    # behörighet: lager når inte
    tag = str(int(time.time()) % 1000000)
    g = A("POST", "/api/permgroups", {"name": "Säljmötestest lager " + tag, "perms": ["stock_view"]})[1]["id"]
    A("POST", "/api/users", {"username": "smtest" + tag, "display_name": "Sm Test", "password": "Smtest12345", "group_ids": [g]})
    p2 = b.new_context().new_page(); p2.goto(B + "/?app=1"); A2 = lambda m, u, body=None: p2.evaluate(P, [m, u, body])
    A2("POST", "/api/login", {"username": "smtest" + tag, "password": "Smtest12345"}); A2("POST", "/api/me/password", {"old": "Smtest12345", "new": "Smtest123456"})
    chk["behörighet: lager når inte säljmötet"] = A2("GET", "/api/saljmote")[0] == 403 and A2("POST", "/api/saljmote/punkt", {"text": "SM x"})[0] == 403
    b.close()
db.execute("DELETE FROM sm_points WHERE text LIKE 'SM %'"); db.execute("DELETE FROM camp_rows WHERE camp_id=?", (cid,)); db.execute("DELETE FROM camp WHERE id=?", (cid,)); db.commit()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
raise SystemExit(1 if bad else 0)
