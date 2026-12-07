"""Leveransformer – ändra flera samtidigt (återkoppling [5]). API + UI (Playwright) mot testservern på port 8099 (admin/Admin12345).
Testdata (tre former) läggs direkt i testkopians databas (PS_TEST_DIR). Inga tider hittas på – testet skriver in egna."""
import json, os, sqlite3
from playwright.sync_api import sync_playwright

B = "http://127.0.0.1:8099"; DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
c = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
c.execute("DELETE FROM dl_stops WHERE form_id IN (SELECT id FROM dl_forms WHERE name LIKE 'MT %')")
c.execute("DELETE FROM dl_forms WHERE name LIKE 'MT %'")
ids = [c.execute("INSERT INTO dl_forms(name, out_days, active, created_at) VALUES(?, ?, 1, '2026-12-04')", (n, od)).lastrowid
       for n, od in (("MT Alfa", "[]"), ("MT Beta", "[2,4]"), ("MT Gamma", "[1]"))]
a, b, g = ids
# Gamma har egna tider, bl.a. en extra stopptid mot en annan terminal som inte får röras av "sätt en tid".
c.executemany("INSERT INTO dl_stops(form_id, out_weekday, kind, time, day_offset, terminal) VALUES(?,?,?,?,?,?)",
              [(g, 1, "customer_last", "09:00", -1, ""), (g, 1, "departure", "15:00", 0, ""), (g, 3, "customer_last", "08:00", 0, "LUL")])
c.execute("INSERT INTO dl_forms(name, active, created_at) VALUES('MT Orörd', 1, '2026-12-04')")
c.commit()
orord = c.execute("SELECT id FROM dl_forms WHERE name='MT Orörd'").fetchone()[0]
c.close()

chk = {}
with sync_playwright() as p:
    br = p.chromium.launch(); errs = []
    pg = br.new_context(viewport={"width": 1500, "height": 1000}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1")
    A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    F = lambda: {f["id"]: f for f in A("GET", "/api/leverans")[1]["forms"]}

    st, r = A("POST", "/api/leverans/former/massandring", {"ids": [a, b], "set": {"out_days": [1, 3, 5], "lead_days": "1", "fx_match": "0,1"}})
    f = F()
    chk["utleveransdagar, ledtid och Fortnox-matchning på två former på en gång"] = st == 200 and r["forms"] == 2 and all(
        f[i]["out_days"] == [1, 3, 5] and f[i]["lead_days"] == 1 and f[i]["fx_match"] == "0,1" for i in (a, b))
    chk["form som inte valdes ändras inte"] = f[orord]["out_days"] == [] and f[orord]["lead_days"] is None
    chk["Gamma orörd när den inte valdes"] = f[g]["out_days"] == [1]

    st, r = A("POST", "/api/leverans/former/massandring", {"ids": [a, b, g], "stop": {"kind": "customer_last", "time": "10.30", "day_offset": -1, "weekdays": [1, 3, 5]}})
    f = F()
    cl = lambda i, d: [(s["time"], s["day_offset"]) for s in f[i]["stops"] if s["kind"] == "customer_last" and s["out_weekday"] == d and not s["terminal"]]
    chk["sista beställningstid satt på tre former × tre dagar (10.30 → 10:30, dagen före)"] = st == 200 and r["stops"] == 9 and all(cl(i, d) == [("10:30", -1)] for i in (a, b, g) for d in (1, 3, 5))
    chk["befintlig tid ersätts, inte dubbleras"] = cl(g, 1) == [("10:30", -1)]
    chk["övriga tider och extra stopptid (terminal) lämnas kvar"] = any(s["kind"] == "departure" for s in f[g]["stops"]) and any(s["terminal"] == "LUL" for s in f[g]["stops"])
    chk["Alfa är nu komplett (inga saknade orderstopp)"] = f[a]["missing"] == []

    st, r = A("POST", "/api/leverans/former/massandring", {"ids": [b], "stop": {"kind": "customer_last", "time": "", "weekdays": [5]}})
    chk["tom tid tar bort just den tiden"] = st == 200 and not [s for s in F()[b]["stops"] if s["kind"] == "customer_last" and s["out_weekday"] == 5]

    st, r = A("POST", "/api/leverans/former/massandring", {"ids": [orord], "copy_from": g})
    f = F()
    chk["kopiera alla stopptider från en annan form"] = st == 200 and sorted((s["out_weekday"], s["kind"], s["time"], s["terminal"]) for s in f[orord]["stops"]) == sorted(
        (s["out_weekday"], s["kind"], s["time"], s["terminal"]) for s in f[g]["stops"])

    bad = [A("POST", "/api/leverans/former/massandring", x) for x in (
        {"ids": [], "set": {"lead_days": 1}}, {"ids": [a]}, {"ids": [a], "stop": {"kind": "customer_last", "time": "25:99", "weekdays": [1]}},
        {"ids": [a], "stop": {"kind": "customer_last", "time": "10:00", "weekdays": []}}, {"ids": [a, 999999], "set": {"lead_days": 1}},
        {"ids": [a], "set": {"lead_days": "x"}}, {"ids": [a], "copy_from": 999999})]
    chk["felaktiga anrop stoppas med tydligt fel (400/404)"] = all(s in (400, 404) and j.get("error") for s, j in bad)
    chk["felaktigt anrop lämnar inga halva ändringar"] = F()[a]["lead_days"] == 1
    c = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
    lg = c.execute("SELECT detail FROM dl_log WHERE what='massändring leveransformer' ORDER BY id DESC LIMIT 1").fetchone()
    c.close()
    chk["ändringen loggas med värdena före"] = bool(lg) and "före" in json.loads(lg[0])

    # UI
    pg.goto(B + "/ringlista#leverans"); pg.wait_for_timeout(2500)
    if not pg.locator("#fbulk").count():
        pg.click("#tabs [data-tab=leverans]"); pg.wait_for_timeout(2000)
    chk["översikten 'Ändra flera samtidigt' visas"] = pg.locator("#fbulk").count() == 1 and "MT Alfa" in pg.inner_text("#fbulk")
    chk["formkorten är hopfällda (mindre att skrolla)"] = pg.locator(f"details.fcard[data-fid='{a}']").get_attribute("open") is None
    pg.check(f"[data-fsel='{a}']"); pg.check(f"[data-fsel='{b}']"); pg.wait_for_timeout(300)
    chk["panelen visas när former valts"] = pg.locator("#fb_panel").is_visible() and "2 valda former" in pg.inner_text("#fb_panel").lower()
    pg.select_option("#fb_lead", "2"); pg.select_option("#fb_kind", "internal"); pg.fill("#fb_time", "11:15")
    pg.check("#fbulk input[name=fb_wd][value='1']"); pg.check("#fbulk input[name=fb_wd][value='3']")
    pg.screenshot(path=os.path.join(DST, "leverans_bulk.png"), full_page=False)
    pg.click("#fb_go"); pg.wait_for_timeout(1500)
    f = F()
    chk["UI: sparar ledtid och intern stopptid på båda"] = all(f[i]["lead_days"] == 2 and [s["time"] for s in f[i]["stops"] if s["kind"] == "internal" and s["out_weekday"] in (1, 3)] == ["11:15", "11:15"] for i in (a, b))
    chk["UI: Gamma (inte vald) orörd"] = f[g]["lead_days"] is None
    pg.click(f"#fbulk [data-goto='{g}']"); pg.wait_for_timeout(800)
    chk["länk i översikten öppnar formens kort"] = pg.locator(f"details.fcard[data-fid='{g}']").get_attribute("open") is not None
    chk["frivilliga tider visas när formen har sådana"] = pg.locator(f"details.fcard[data-fid='{g}'] details.fopt").get_attribute("open") is not None
    # enskild form sparas fortfarande (alla rader finns kvar i kortet)
    pg.locator(f"details.fcard[data-fid='{g}'] [data-ssave]").click(); pg.wait_for_timeout(1200)
    chk["Spara stopptider på ett kort behåller alla tider"] = len(F()[g]["stops"]) == len(f[g]["stops"])
    pg.screenshot(path=os.path.join(DST, "leverans_bulk2.png"), full_page=False)
    chk["inga JavaScript-fel"] = not errs
    br.close()

for k, v in chk.items():
    print(("OK  " if v else "FEL ") + k)
print(f"{sum(chk.values())}/{len(chk)}")
if not all(chk.values()):
    print("FAIL", errs)
