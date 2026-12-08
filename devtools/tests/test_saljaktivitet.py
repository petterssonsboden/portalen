"""Säljaraktivitet – öppnade kunder, kontakter, inskrivna ordrar (kampanj = med raden KORDER, övrig = utan) och ordervärde per säljare.
Testdata läggs direkt i testkopians databas (PS_TEST_DIR), servern på port 8099 (admin/Admin12345)."""
import os, sqlite3
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

B = "http://127.0.0.1:8099"; DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
t = date.today().isoformat(); y = (date.today() - timedelta(days=7)).isoformat()
c = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
adm = c.execute("SELECT id FROM users WHERE username='admin'").fetchone()[0]
c.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, active) VALUES('KORDER','Korder','st',1)")
c.execute("DELETE FROM crm_sellers WHERE name IN ('Anna Aktiv','Bo Blyg')")
c.execute("INSERT INTO crm_sellers(name, user_id, refs, active, created_at) VALUES('Anna Aktiv', ?, 'Anna A, AA', 1, ?)", (adm, t))
c.execute("INSERT INTO crm_sellers(name, user_id, refs, active, created_at) VALUES('Bo Blyg', NULL, 'Bo', 1, ?)", (t,))
ORD = [("SA1", t, "Anna A", 1000, True), ("SA2", t, "AA", 2000, True), ("SA3", t, "Anna Aktiv", 5000, False), ("SA4", t, "Bo", 700, False),
       ("SA5", t, "B2B", 9000, False), ("SA6", t, "Mattias Vestberg", 8000, True), ("SA7", t, "Okänd Olle", 300, False), ("SA8", y, "Anna A", 400, True),
       ("SA9", t, "Anna A", 99999, True), ("SA10", (date.today() - timedelta(days=14)).isoformat(), "Anna A", 600, True), ("SA11", t, "B2B", 500, True)]
for doc, d, ref, tot, kor in ORD:
    c.execute("INSERT OR REPLACE INTO fx_orders(doc, customer_number, customer_name, order_date, delivery_date, cancelled, total, our_ref, rows_fetched) VALUES(?,?,?,?,?,?,?,?,1)",
              (doc, "SAK1", "Aktivitetskund AB", d, d, 1 if doc == "SA9" else 0, tot, ref))
    c.execute("DELETE FROM fx_order_rows WHERE doc=?", (doc,))
    c.execute("INSERT INTO fx_order_rows(doc, article_number, description, ordered) VALUES(?, 'X1', 'Falukorv', 5)", (doc,))
    if kor:
        c.execute("INSERT INTO fx_order_rows(doc, article_number, description, ordered) VALUES(?, 'KORDER', 'Korder', 1)", (doc,))
pid = c.execute("INSERT INTO rl_profiles(customer_name, customer_number, ring_days, active, created_at) VALUES('Aktivitetskund AB', 'SAK1', '[1,2,3,4,5]', 1, ?)", (y,)).lastrowid
pid2 = c.execute("INSERT INTO rl_profiles(customer_name, customer_number, ring_days, active, created_at) VALUES('Aktivitetskund 2 AB', 'SAK2', '[1,2,3,4,5]', 1, ?)", (y,)).lastrowid
for ans, out, pit in ((1, "order", 1), (0, "no_answer", 0), (1, "done", 0)):
    c.execute("INSERT INTO rl_contacts(profile_id, customer_number, dkey, at, weekday, hhmm, user_id, outcome, answered, pitched) VALUES(?,?,?,?,?,?,?,?,?,?)", (pid, "SAK1", t, t + " 09:15:00", date.today().isoweekday(), "09:15", adm, out, ans, pit))
c.commit(); c.close()

chk = {}
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1500, "height": 1000}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1")
    A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    for q in (pid, pid, pid2):  # samma kund två gånger samma dag = en öppnad kund
        A("POST", f"/api/ringlista/{q}/reservera", {"action": "open", "dkey": t})
    st, d = A("GET", "/api/saljaktivitet?days=14")
    S = {s["seller"]: s for s in d["sellers"]}
    a = S.get("Anna Aktiv", {}).get("today", {})
    chk["API svarar"] = st == 200
    chk["kampanj = ordrar med raden KORDER (2 st, 3 000 kr)"] = a.get("korder_n") == 2 and a.get("korder_value") == 3000
    chk["övrig försäljning = ordrar utan Korder (1 st, 5 000 kr)"] = a.get("other_n") == 1 and a.get("other_value") == 5000
    chk["alla ordrar där säljaren är referens, makulerad räknas inte"] = a.get("orders_n") == 3 and a.get("orders_value") == 8000 and a.get("avg_order") == 2667
    chk["alias för Vår referens slås ihop till en säljare"] = "Anna A" not in S and "AA" not in S
    chk["öppnade kunder: samma kund räknas en gång per dag"] = a.get("opened") == 2
    chk["kontakter, svar och merförsäljning"] = a.get("contacts") == 3 and a.get("answer_pct") == 67 and a.get("pitched") == 1
    chk["B2B och Mattias räknas inte som säljare"] = not any("B2B" in k or "Mattias" in k for k in S)
    chk["veckan innehåller förra veckans order bara i månad/daglista"] = S["Anna Aktiv"]["week"]["orders_n"] >= 3 and any(x["day"] == y and x["korder_n"] == 1 for x in S["Anna Aktiv"]["days"]) or date.today().weekday() == 0
    chk["eget snitt samma veckodag finns"] = (S["Anna Aktiv"]["avg_weekday"] or {}).get("korder_n") == 1
    chk["okänd referens visas och flaggas"] = S.get("Okänd Olle", {}).get("known") is False and any(r["ref"] == "Okänd Olle" for r in d["unknown_refs"])
    chk["teamet summerar säljarna"] = d["team"]["today"]["orders_n"] == sum(s["today"]["orders_n"] for s in d["sellers"])
    # Kampanjordrar framhävs (Mattias 2026-12-08): andel av ordervärdet och säljarna i ordning efter veckans kampanjordrar
    chk["kampanjens andel av ordervärdet (3 000 av 8 000 = 38 %)"] = a.get("korder_pct") == 38
    wk = [s["week"]["korder_value"] for s in d["sellers"]]
    chk["säljarna står i ordning efter veckans kampanjordrar"] = wk == sorted(wk, reverse=True) and d["sellers"][0]["seller"] == "Anna Aktiv"
    # skärmen Säljarna – kampanjorder (Mattias 2026-12-08): var och en mot sitt eget snitt, inga kundnamn
    st, k = A("GET", "/api/saljaktivitet/kampanj"); KS = {s["seller"]: s for s in (k or {}).get("sellers", [])}; ka = KS.get("Anna Aktiv", {})
    chk["kampanjskärm: säljarens kampanjorder idag och i veckan (2 st, 3 000 kr, 1 kund) – övriga order räknas inte"] = st == 200 and ka.get("today") == {"n": 2, "value": 3000, "customers": 1} and ka["week"]["n"] == 2 and ka["week"]["value"] == 3000
    chk["kampanjskärm: veckan mot eget snitt de senaste åtta veckorna ((400 + 600) / 8 = 125 → 2 400 %), bästa dag märks"] = ka.get("pace_avg") == 125 and ka.get("pace_pct") == 2400 and ka.get("record_day") is True and ka.get("streak") == 1
    chk["kampanjskärm: dagens aktivitet och dag-för-dag följer med"] = ka.get("opened") == 2 and ka.get("contacts") == 3 and ka["days"][date.today().weekday()] == 2 if date.today().weekday() < 5 else True
    chk["kampanjskärm: B2B och Mattias står med som egna rader märkta ej säljare, sist, och räknas inte i laget; den som saknar kampanjorder (Bo, Administratör) står inte med"] = KS.get("B2B", {}).get("system") is True and KS["B2B"]["week"] == {"n": 1, "value": 500, "customers": 1} and KS.get("Mattias Vestberg", {}).get("system") is True and KS["Mattias Vestberg"]["today"]["value"] == 8000 and [x["system"] for x in k["sellers"]] == sorted(x["system"] for x in k["sellers"]) and "Bo Blyg" not in KS and not any("dministrat" in x for x in KS) and k["team"]["week"]["value"] == 3000
    chk["kampanjskärm: laget mot förra veckan vid samma tid (3 000 mot 400 = +650 %) och uppmuntrande rader"] = k["team"]["week"]["value"] == 3000 and k["team"]["last_same"]["value"] == 400 and k["team"]["vs_last_pct"] == 650 and any("Anna" in h for h in k["highlights"]) and any("Laget" in h for h in k["highlights"])
    chk["kampanjskärm: inga kundnamn eller kundnummer i datat"] = "Aktivitetskund" not in str(k) and "SAK1" not in str(k)
    st, adm_ = A("GET", "/api/display/admin"); kp_ = [x for x in adm_["profiles"] if "kampanjorder per säljare" in x["name"]]
    chk["kampanjskärm: skärmmallen Säljkontoret – kampanjorder per säljare finns"] = len(kp_) == 1
    if kp_:
        sp = b.new_context(viewport={"width": 1920, "height": 1080}).new_page(); sp.on("pageerror", lambda e: errs.append(str(e)))
        sp.goto(B + "/?app=1"); sp.evaluate(P, ["POST", "/api/login", {"username": "admin", "password": "Admin12345"}])
        sp.goto(f"{B}/display?preview={kp_[0]['id']}"); sp.wait_for_timeout(3500); stx = sp.inner_text("body").replace("\xa0", " ").replace("\u202f", " ")
        chk["kampanjskärm: skärmen visar säljaren, veckan, eget tempo och B2B-raden utan att något hamnar utanför"] = "Anna Aktiv" in stx and "2 400 %" in stx and "bästa dag" in stx and "ej säljare" in stx and "B2B" in stx and sp.evaluate("document.documentElement.scrollHeight <= innerHeight + 2 && document.documentElement.scrollWidth <= innerWidth + 2")
        sp.screenshot(path="/tmp/skarm_korder.png")
    st, ap = A("POST", "/api/display/profiles", {"name": "Test säljaraktivitet", "views": [{"type": "activity", "seconds": 600}], "settings": {"names": True, "rotate": False}})
    if st == 200:
        sp2 = b.new_context(viewport={"width": 1920, "height": 1080}).new_page(); sp2.on("pageerror", lambda e: errs.append(str(e)))
        sp2.goto(B + "/?app=1"); sp2.evaluate(P, ["POST", "/api/login", {"username": "admin", "password": "Admin12345"}])
        sp2.goto(f"{B}/display?preview={ap['id']}"); sp2.wait_for_timeout(3500); atx = sp2.inner_text("body").replace("\xa0", " ").replace("\u202f", " ").lower()  # etiketterna visas med versaler (CSS)
        chk["skärmen Säljaraktivitet: kampanjordrar först, per säljare, inget utanför skärmen"] = ("kampanjordrar idag" in atx and "3 000 kr" in atx and "2 st kampanj" in atx
            and atx.index("kampanjordrar idag") < atx.index("övrig försäljning") and sp2.evaluate("document.documentElement.scrollHeight <= innerHeight + 2 && document.documentElement.scrollWidth <= innerWidth + 2"))
        sp2.screenshot(path="/tmp/skarm_aktivitet.png")
    else:
        chk["skärmen Säljaraktivitet: kampanjordrar först, per säljare, inget utanför skärmen"] = False
    pg.goto(B + "/ringlista#aktivitet"); pg.wait_for_timeout(2500)
    if not pg.locator("#v-aktivitet table").count():
        pg.click("#tabs [data-tab=aktivitet]"); pg.wait_for_timeout(2000)
    txt = pg.inner_text("#v-aktivitet")
    chk["fliken Säljaraktivitet visar säljarna"] = "Anna Aktiv" in txt and "kampanjordrar (korder)" in txt.lower() and "övrig försäljning" in txt.lower()
    ths = pg.locator("#v-aktivitet > .ps-card table thead th").all_inner_texts()
    chk["fliken: kampanjordrar är första kolumnen efter säljaren och första kortet"] = len(ths) > 1 and ths[1].lower().startswith("kampanjordrar") and txt.lower().index("kampanjordrar (korder)") < txt.lower().index("öppnade kunder")
    pg.click("#v-aktivitet tr[data-as] >> nth=0"); pg.wait_for_timeout(1500)
    chk["dag för dag visas vid klick"] = pg.locator("#v-aktivitet table table").count() == 1
    pg.screenshot(path="/tmp/saljaktivitet.png", full_page=True)
    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    b.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
if bad: print({k: {x: v["today"][x] for x in ("opened", "contacts", "korder_n", "korder_value", "other_n", "other_value")} for k, v in S.items()})
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
