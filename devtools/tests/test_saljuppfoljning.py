"""Etapp 1: nej-orsak och nästa kontakt (Mattias 2026-12-08) – mot testservern på port 8099 och MCP-verktyget saljuppfoljning.
Registrera säljkontakt med erbjuden artikel/kampanj, orsak, nästa steg och ansvarig; felaktig orsak och ansvarig som inte är säljare nekas;
Mattias och B2B kan aldrig väljas som ansvarig; dialogen visar orsaken bara vid nej/uppskjutet; historiken visar de nya fälten;
befintliga kontakter utan de nya fälten fungerar; MCP-verktyget listar nej med orsak, tar bort kontaktuppgifter ur anteckningen,
visar om kunden beställde efteråt, följer behörigheten och ändrar ingenting."""
import hashlib, json, os, sqlite3, sys, tempfile
from datetime import date, timedelta
from playwright.sync_api import sync_playwright

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
T = date.today()
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
for nr, n in (("SU1", "Nejbutiken"), ("SU2", "Senarebutiken"), ("SU3", "Gammalbutiken")):
    db.execute("INSERT OR REPLACE INTO fx_customers(customer_number,name,city,active) VALUES(?,?,'Boden',1)", (nr, n))
db.execute("DELETE FROM crm_activity WHERE customer_number LIKE 'SU%'")
if not db.execute("SELECT 1 FROM crm_sellers WHERE name='Säljare Uppföljning'").fetchone():
    db.execute("INSERT INTO crm_sellers(name, refs, active, created_at) VALUES('Säljare Uppföljning','Säljare Uppföljning',1,'2026-12-08')")
if not db.execute("SELECT 1 FROM crm_sellers WHERE name='John Mattias Vestberg'").fetchone():
    db.execute("INSERT INTO crm_sellers(name, refs, active, created_at) VALUES('John Mattias Vestberg','John Mattias Vestberg',1,'2026-12-08')")
# en kontakt registrerad före etapp 1 (utan de nya fälten) ska fungera som förut
db.execute("INSERT INTO crm_activity(customer_number, customer_name, kind, outcome, note, at, user_name) VALUES('SU3','Gammalbutiken','samtal','pris','Gammal kontakt',?, 'admin')", ((T - timedelta(days=3)).isoformat() + " 09:00:00",))
db.execute("INSERT OR REPLACE INTO fx_orders(doc,customer_number,customer_name,order_date,delivery_date,total,cancelled,rows_fetched) VALUES('SUO1','SU2','Senarebutiken',?,?,500,0,1)", (T.isoformat(), (T + timedelta(days=1)).isoformat()))
db.commit()
with sync_playwright() as pw:
    b = pw.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 900}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, d = A("GET", "/api/aktiviteter/kund/SU1")
    chk["kundvyn ger orsakslistan och säljarna"] = st == 200 and list(d["reasons"]) == ["pris", "platsbrist", "central_listning", "leveransvillkor", "fel_tidpunkt", "annat"] and "Säljare Uppföljning" in d["sellers"]
    chk["Mattias och B2B kan inte väljas som ansvarig"] = not any(n in ("John Mattias Vestberg", "B2B") for n in d["sellers"])
    bad = [A("POST", "/api/aktiviteter", x)[0] for x in (
        {"customer_number": "SU1", "kind": "samtal", "outcome": "behov", "reason": "humör"},
        {"customer_number": "SU1", "kind": "samtal", "outcome": "behov", "owner": "John Mattias Vestberg"},
        {"customer_number": "SU1", "kind": "samtal", "outcome": "behov", "owner": "Någon Annan"})]
    chk["okänd orsak och ansvarig som inte är säljare nekas"] = bad == [400] * 3
    fu = (T + timedelta(days=14)).isoformat()
    st, r = A("POST", "/api/aktiviteter", {"customer_number": "SU1", "kind": "samtal", "outcome": "behov", "reason": "central_listning", "offered": "1007 Prinskorv, kampanj v.50",
                                           "note": "Inköparen nås på 070-123 45 67 eller inkop@butik.se", "next_step": "Ring efter centrala listningen v.3", "owner": "Säljare Uppföljning", "follow_up": fu})
    chk["kontakt med erbjudet, orsak, nästa steg och ansvarig sparas"] = st == 200
    st, r = A("POST", "/api/aktiviteter", {"customer_number": "SU2", "kind": "besok", "outcome": "uppehall", "reason": "fel_tidpunkt", "owner": "Säljare Uppföljning"})
    st, d = A("GET", "/api/aktiviteter/kund/SU1")
    a = d["activities"][0] if st == 200 and d["activities"] else {}
    chk["historiken visar de nya fälten"] = a.get("reason_sv") == "Central listning" and a.get("offered") == "1007 Prinskorv, kampanj v.50" and a.get("next_step", "").startswith("Ring efter") and a.get("owner") == "Säljare Uppföljning" and a.get("follow_up") == fu
    st, d3 = A("GET", "/api/aktiviteter/kund/SU3")
    chk["kontakter från före etapp 1 fungerar som förut"] = st == 200 and d3["activities"][0]["outcome_sv"] == "Priset" and d3["activities"][0]["reason"] == "" and d3["activities"][0]["owner"] == ""
    st, l = A("GET", "/api/aktiviteter?dagar=30")
    chk["översikten fungerar som förut"] = st == 200 and l["total"] >= 3
    # dialogen: orsaken visas bara vid nej/uppskjutet
    pg.goto(B + "/?app=1"); pg.wait_for_timeout(800)
    pg.evaluate("""()=>{ if(!window.psAct){ const s=document.createElement('script'); s.src='/static/aktivitet.js'; document.head.appendChild(s); } }""")
    pg.wait_for_function("!!window.psAct", timeout=10000)
    pg.evaluate("()=>{ window._r = window.psAct.open({customer_number:'SU1', customer:'Nejbutiken'}); }")
    pg.wait_for_selector("dialog.pa[open] [data-g=outcome]")
    hidden0 = pg.evaluate("getComputedStyle(document.querySelector('[data-reasonbox]')).display") == "none"
    pg.click("dialog.pa [data-g=outcome] button[data-v=pris]")
    shown = pg.evaluate("getComputedStyle(document.querySelector('[data-reasonbox]')).display") != "none"
    pg.click("dialog.pa [data-g=outcome] button[data-v=order]")
    hidden1 = pg.evaluate("getComputedStyle(document.querySelector('[data-reasonbox]')).display") == "none"
    chk["dialogen visar orsaken bara vid nej eller uppskjutet"] = hidden0 and shown and hidden1
    chk["dialogen har fälten erbjudet, nästa steg och ansvarig"] = pg.locator("dialog.pa [data-offered]").count() == 1 and pg.locator("dialog.pa [data-next]").count() == 1 and pg.locator("dialog.pa select[data-owner] option", has_text="Säljare Uppföljning").count() == 1
    pg.click("dialog.pa [data-pax] >> nth=0")
    chk["inga skriptfel"] = not errs
    if errs: print(errs)
    b.close()
db.close()

# MCP-verktyget på en kopia av testdatabasen
tmp = tempfile.mkdtemp(prefix="su_")
DB = os.path.join(tmp, "lager.db")
s0, c = sqlite3.connect(os.path.join(DST, "lager.db")), sqlite3.connect(DB)
s0.backup(c); s0.close()
gid = c.execute("INSERT INTO perm_groups(name, perms, sort) VALUES('SU-admin','[\"calls_admin\"]',20)").lastrowid
uid = c.execute("INSERT INTO users(username, display_name, role, pw_hash, active, created_at, group_id, email) VALUES('su_chef','SU Chef','user','x',1,'2026-12-08',?,'suchef@test.se')", (gid,)).lastrowid
gs = c.execute("INSERT INTO perm_groups(name, perms, sort) VALUES('SU-sälj','[\"sale\"]',21)").lastrowid
us = c.execute("INSERT INTO users(username, display_name, role, pw_hash, active, created_at, group_id, email) VALUES('su_salj','Annan Säljare','user','x',1,'2026-12-08',?,'susalj@test.se')", (gs,)).lastrowid
c.execute("INSERT INTO crm_sellers(name, user_id, refs, active, created_at) VALUES('Annan Säljare',?,'Annan Säljare',1,'2026-12-08')", (us,))
c.commit(); c.close()
os.environ["LAGER_DB"] = DB
sys.path.insert(0, SRC)
import mcpserver as M   # noqa: E402
before = hashlib.sha256(open(DB, "rb").read()).hexdigest()
M._who.user = "suchef@test.se"
r = M.t_followups({"dagar": 30, "max_rader": 200})
mine = {x["kundnummer"]: x for x in r["kontakter"] if x["kundnummer"].startswith("SU")}
x1 = mine.get("SU1", {})
chk["MCP: nej med orsak, erbjudet, nästa steg, nästa kontakt och ansvarig"] = x1.get("orsak") == "Central listning" and x1.get("erbjudet", "").startswith("1007") and x1.get("nasta_kontakt") == fu and x1.get("ansvarig") == "Säljare Uppföljning"
chk["MCP: telefonnummer och e-post tas bort ur anteckningen"] = "070" not in (x1.get("anteckning") or "") and "@" not in (x1.get("anteckning") or "") and "kontaktuppgift borttagen" in (x1.get("anteckning") or "")
chk["MCP: visar att kunden beställde efteråt"] = mine.get("SU2", {}).get("bestallde_efterat") is True
chk["MCP: sammanställning per orsak"] = r["per_orsak"].get("Central listning", 0) >= 1 and r["per_orsak"].get("Fel tidpunkt", 0) >= 1
chk["MCP: gamla kontakter utan orsak räknas som (ingen orsak angiven)"] = "SU3" in mine and mine["SU3"]["orsak"] is None
r2 = M.t_followups({"dagar": 30, "orsak": "fel_tidpunkt"})
chk["MCP: filter på orsak"] = {x["kundnummer"] for x in r2["kontakter"] if x["kundnummer"].startswith("SU")} == {"SU2"}
M._who.user = "susalj@test.se"
r3 = M.t_followups({"dagar": 30})
chk["MCP: säljare utan kunden eller uppföljningen ser den inte"] = not any(x["kundnummer"].startswith("SU") for x in r3["kontakter"])
try:
    M.t_followups({"saljare": "Säljare Uppföljning"}); chk["MCP: säljare kan inte se annan säljares lista"] = False
except ValueError:
    chk["MCP: säljare kan inte se annan säljares lista"] = True
M._who.user = ""
try:
    M.t_followups({}); chk["MCP: nyckelanslutning nekas"] = False
except ValueError:
    chk["MCP: nyckelanslutning nekas"] = True
chk["MCP: verktyget finns och databasen är oförändrad"] = "saljuppfoljning" in M.TOOLS and "saljuppfoljning" in __import__("mcp").TOOL_AREAS and before == hashlib.sha256(open(DB, "rb").read()).hexdigest()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
sys.exit(1 if bad else 0)
