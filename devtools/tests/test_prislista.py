"""Prislista för personalen: per prislista i Fortnox, PDF (egen skrivare), Excel, mejl med bilaga, dölja artiklar.
Testdata (påhittad) läggs direkt i testkopians databas (PS_TEST_DIR), servern på port 8099 (admin/Admin12345)."""
import json, os, re, sqlite3, sys, zlib
from playwright.sync_api import sync_playwright

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, SRC)
B = "http://127.0.0.1:8099"; DST = os.environ.get("PS_TEST_DIR", "/tmp/ip/live")
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status,j]}"""
BIN = """async(u)=>{const r=await fetch(u,{credentials:'same-origin'});const b=new Uint8Array(await r.arrayBuffer());let s='';for(let i=0;i<b.length;i+=8192)s+=String.fromCharCode.apply(null,b.subarray(i,i+8192));return [r.status,r.headers.get('content-type'),r.headers.get('content-disposition'),btoa(s)]}"""
import base64
chk = {}

# --- minipdf och bilagor i mejl: rena funktioner ---
import minipdf, salj, env
d = minipdf.Doc("Åäö"); d.page(); d.text(196, 20, "1 234,50", 10, True, "r"); d.line(14, 30, 196, 30)
ok_img = d.image(open(os.path.join(SRC, "static", "brand", "petterssons.png"), "rb").read(), 14, 12, 24, 24, "logo"); pdfb = d.render()
chk["minipdf: giltig PDF med sidor, typsnitt och loggan inbäddad"] = pdfb.startswith(b"%PDF-1.4") and pdfb.rstrip().endswith(b"%%EOF") and b"/Helvetica-Bold" in pdfb and ok_img and b"/SMask" in pdfb and len(re.findall(rb"/Type /Page\b", pdfb)) == 1
chk["minipdf: textbredd (siffror 556/1000) och klippning med …"] = abs(minipdf.width("0000", 10) - 4 * 5.56 / minipdf.MM) < 0.01 and minipdf.fit("ABCDEFGHIJKLMNOPQRSTUVWXYZ", 20, 10).endswith("…") and minipdf.width(minipdf.fit("ABCDEFGHIJKLMNOPQRSTUVWXYZ", 20, 10), 10) <= 20
chk["minipdf: trasig bild hoppas över utan fel"] = d.image(b"inte en bild", 0, 0, 1, 1, "x") is False
class Fake:
    def send_message(self, m): self.m = m
f = Fake(); g0, e0 = salj._get, env.is_dev
salj._get = lambda k, dflt="": {"smtp_host": "x", "from_email": "a@b.se"}.get(k, dflt); env.is_dev = lambda: False
err = salj.send_mail([("", "k@x.se")], "Ämne", "text", "<b>text</b>", conn=f, attachments=[("Prislista.pdf", b"%PDF-1.4 x", "application/pdf"), ("Prislista.xlsx", b"PK", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")])
salj._get, env.is_dev = g0, e0
atts = [(p.get_filename(), p.get_content_type()) for p in f.m.iter_attachments()] if err is None else []
chk["mejl: bilagor följer med (PDF och Excel) och texten finns kvar"] = err is None and atts == [("Prislista.pdf", "application/pdf"), ("Prislista.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")] and "text" in f.m.get_body(("plain",)).get_content()

# --- testdata ---
db = sqlite3.connect(os.path.join(DST, "lager.db"), timeout=20)
db.execute("DELETE FROM fx_prices WHERE price_list IN ('PLT1','PLT2')"); db.execute("DELETE FROM fx_pricelists WHERE code IN ('PLT1','PLT2')")
db.execute("DELETE FROM fx_articles WHERE article_number LIKE 'PA%' OR article_number LIKE 'PX%'"); db.execute("DELETE FROM fx_customers WHERE customer_number='PLK1'")
db.execute("DELETE FROM pl_hidden"); db.execute("DELETE FROM settings WHERE key LIKE 'pl_label_%'")
db.execute("INSERT INTO fx_pricelists(code, description, raw) VALUES('PLT1','ICA Test','{}')"); db.execute("INSERT INTO fx_pricelists(code, description, raw) VALUES('PLT2','','{}')")
db.execute("INSERT OR REPLACE INTO fx_articles(article_number, description, unit, active) VALUES('KORDER','Korder','st',1)")
for nr, nm, act, note, ean in (("PA1", "FALUKORV 18% 450 GR KP", 1, "CATEGORY=KORV:FALU\r\nPACK_SIZE=18\r\nVIP=true", "7311234567890"), ("PA2", "Rökt skinka skivad 150 g", 1, "CATEGORY=PÅLÄGG", ""),
                               ("PA3", "Utgången vara", 0, "CATEGORY=KORV", ""), ("PA4", "Saknar pris i listan", 1, "", ""), ("PA5", "Grillkorv Åäö (ej kategori)", 1, "", "")):
    db.execute("INSERT INTO fx_articles(article_number,description,unit,sales_price,active,ean,raw,detail) VALUES(?,?,?,?,?,?,'{}',?)", (nr, nm, "st", 1.0, act, ean, json.dumps({"Note": note})))
for a, q, p in (("PA1", 0, 36.5), ("PA2", 0, 24.0), ("PA2", 10, 22.5), ("PA3", 0, 10.0), ("PA5", 0, 1234.5), ("KORDER", 0, 5.0)):
    db.execute("INSERT INTO fx_prices(price_list,article_number,from_qty,price) VALUES('PLT1',?,?,?)", (a, q, p))
db.execute("INSERT INTO fx_prices(price_list,article_number,from_qty,price) VALUES('PLT2','PA1',0,40.0)")
db.execute("INSERT INTO fx_customers(customer_number,name,city,active,raw,price_list,email) VALUES('PLK1','Hemliga Butiken AB','Testköping',1,'{}','PLT1','butik@hemliga.example')")
db.commit()

def stream_text(pdf):
    out = b""
    for m in re.finditer(rb"/Filter /FlateDecode /Length \d+ >>\nstream\n(.*?)\nendstream", pdf, re.S):
        try: out += zlib.decompress(m.group(1))
        except zlib.error: pass
    return out.decode("cp1252", "replace")

with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    pg = b.new_context(viewport={"width": 1400, "height": 950}, accept_downloads=True).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/?app=1"); A = lambda m, u, body=None: pg.evaluate(P, [m, u, body])
    A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})
    st, ls = A("GET", "/api/prislista/listor"); L = {x["code"]: x for x in ls["lists"]}
    chk["listor: prislistor med priser, namnet ur Fortnox (annars koden), antal artiklar och kunder"] = st == 200 and L["PLT1"]["label"] == "ICA Test" and L["PLT1"]["customers"] == 1 and L["PLT2"]["label"] == "PLT2" and ls["can_admin"] is True
    st, v = A("GET", "/api/prislista?lista=PLT1"); R = {r["article"]: r for r in v["rows"]}
    chk["prislista: bara aktiva artiklar med pris i listan – inte inaktiv, inte utan pris, inte KORDER"] = st == 200 and set(R) == {"PA1", "PA2", "PA5"}
    chk["prislista: pris, EAN, back, produktgrupp och prissteg"] = R["PA1"]["price"] == 36.5 and R["PA1"]["ean"] == "7311234567890" and R["PA1"]["pack"] == 18 and R["PA1"]["group"] == "Korv" and R["PA2"]["tiers"] == [{"from": 10, "price": 22.5}] and R["PA5"]["group"] == "Övrigt"
    chk["prislista: grupperad, Övrigt sist"] = [r["article"] for r in v["rows"]] == ["PA1", "PA2", "PA5"]
    st, vk = A("GET", "/api/prislista?kund=PLK1")
    chk["välj kund: ger kundens prislista och e-post, men kundens namn står ingenstans i svaret"] = st == 200 and vk["list"] == {"code": "PLT1", "label": "ICA Test"} and vk["customer_email"] == "butik@hemliga.example" and "Hemliga" not in json.dumps(vk)
    chk["fel: okänd prislista 404, okänd kund 404"] = A("GET", "/api/prislista?lista=FINNSINTE")[0] == 404 and A("GET", "/api/prislista?kund=FINNSINTE")[0] == 404
    # dölja
    st, hd = A("PUT", "/api/prislista/dolj", {"article": "PA2", "hidden": True}); st2, v2 = A("GET", "/api/prislista?lista=PLT1"); st3, v3 = A("GET", "/api/prislista?lista=PLT1&alla=1")
    chk["dölj: dold artikel försvinner ur listan men syns (märkt) för admin med alla=1"] = st == 200 and [r["article"] for r in v2["rows"]] == ["PA1", "PA5"] and v2["hidden"] == 1 and [r["article"] for r in v3["rows"] if r["hidden"]] == ["PA2"]
    chk["dölj: gäller alla prislistor, okänd artikel 404"] = A("PUT", "/api/prislista/dolj", {"article": "PA1", "hidden": True})[0] == 200 and A("GET", "/api/prislista?lista=PLT2")[1]["rows"] == [] and A("PUT", "/api/prislista/dolj", {"article": "PA1", "hidden": False})[0] == 200 and A("PUT", "/api/prislista/dolj", {"article": "NEJ", "hidden": True})[0] == 404
    # PDF
    st, ct, cd, b64 = pg.evaluate(BIN, "/api/prislista/pdf?kund=PLK1"); pdf = base64.b64decode(b64); tx = stream_text(pdf)
    chk["PDF: giltig fil med rätt filnamn"] = st == 200 and ct == "application/pdf" and pdf.startswith(b"%PDF-1.4") and "Prislista_ICA_Test_" in (cd or "") and (cd or "").endswith('.pdf"')
    chk["PDF: rubrik, prislistans namn, artikel, pris, back, EAN, grupp, sidfot med sidnummer – å/ä/ö rätt"] = all(x in tx for x in ("(PRISLISTA)", "(ICA Test)", "FALUKORV 18% 450 GR KP", "(36,50)", "(18 per back)", "7311234567890", "(KORV)", "Grillkorv Åäö", "(1 234,50)", "(Sida 1 av 1)", "0921-56086", "exkl. moms"))
    chk["PDF: dold artikel och kundens namn finns inte med"] = "skinka" not in tx.lower() and "Hemliga" not in tx and "PLK1" not in tx
    db.executemany("INSERT INTO fx_articles(article_number,description,unit,sales_price,active,ean,raw,detail) VALUES(?,?,?,?,1,'','{}',?)", [(f"PX{i:03d}", f"Testvara nummer {i}", "st", 1.0, json.dumps({"Note": f"CATEGORY=GRUPP{i % 4}"})) for i in range(150)])
    db.executemany("INSERT INTO fx_prices(price_list,article_number,from_qty,price) VALUES('PLT1',?,0,?)", [(f"PX{i:03d}", 10 + i) for i in range(150)]); db.commit()
    st, ct, cd, b64 = pg.evaluate(BIN, "/api/prislista/pdf?lista=PLT1"); pdf2 = base64.b64decode(b64); tx2 = stream_text(pdf2); npg = len(re.findall(rb"/Type /Page\b", pdf2))
    chk["PDF: lång lista (152 artiklar) delas på flera sidor med sidnummer på varje och alla artiklar med"] = npg >= 4 and all(f"(Sida {i + 1} av {npg})" in tx2 for i in range(npg)) and all(f"(PX{i:03d})" in tx2 for i in range(150)) and tx2.count("(PRIS)") == npg
    open("/tmp/prislista_test.pdf", "wb").write(pdf2)
    # Excel
    import xlsxio
    st, ct, cd, b64 = pg.evaluate(BIN, "/api/prislista/excel?lista=PLT1"); xl = xlsxio.read_xlsx(base64.b64decode(b64)); flat = json.dumps(xl, ensure_ascii=False, default=str)
    chk["Excel: giltig fil med rubrikrad, artiklar och pris som tal; dold artikel inte med"] = st == 200 and "spreadsheetml" in ct and (cd or "").endswith('.xlsx"') and "Prislista ICA Test" in flat and "FALUKORV 18% 450 GR KP" in flat and "Pris exkl. moms" in flat and "36.5" in flat and "skinka" not in flat.lower()
    # visningsnamn
    st, rn = A("PUT", "/api/prislista/namn", {"code": "PLT2", "label": "Coop"})
    chk["visningsnamn: admin kan ge prislistan ett eget namn (tomt = Fortnox-namnet)"] = st == 200 and rn["label"] == "Coop" and A("GET", "/api/prislista?lista=PLT2")[1]["list"]["label"] == "Coop" and A("PUT", "/api/prislista/namn", {"code": "PLT2", "label": ""})[1]["label"] == "PLT2"
    # mejl
    st, m1 = A("POST", "/api/prislista/mejl", {"lista": "PLT1", "to": "inte en adress"}); st2, m2 = A("POST", "/api/prislista/mejl", {"lista": "PLT1", "to": "a@b.se", "pdf": False, "excel": False})
    st3, m3 = A("POST", "/api/prislista/mejl", {"lista": "PLT1", "to": "kund@butik.example", "message": "Hej!", "pdf": True, "excel": True})
    lg = db.execute("SELECT price_list, to_email, attachments, error FROM pl_mail ORDER BY id DESC LIMIT 1").fetchone()
    chk["mejl: felaktig adress och ingen bilaga avvisas"] = st == 400 and st2 == 400
    chk["mejl: i testmiljön skickas inget till verkliga mottagare – felet visas och försöket loggas med bilagornas namn"] = st3 == 502 and ("E-post" in m3["error"] or "Utvecklingsmilj" in m3["error"]) and lg[0] == "PLT1" and lg[1] == "kund@butik.example" and ".pdf" in lg[2] and ".xlsx" in lg[2] and lg[3] != ""
    # behörighet
    c2 = b.new_context().new_page(); c2.goto(B + "/?app=1")
    chk["utloggad: ingen prislista, PDF eller Excel"] = [c2.evaluate(P, ["GET", u, None])[0] for u in ("/api/prislista/listor", "/api/prislista?lista=PLT1", "/api/prislista/pdf?lista=PLT1", "/api/prislista/excel?lista=PLT1")] == [401] * 4
    # sidan
    pg.goto(B + "/prislista"); pg.wait_for_timeout(1500)
    pg.locator('[data-l="PLT1"]').click(); pg.wait_for_timeout(1200); t = pg.inner_text("#body")
    chk["sidan: välj prislista → artiklar grupperade med pris, knappar PDF, Excel och Mejla"] = "Prislista ICA Test" in t and "FALUKORV 18% 450 GR KP" in t and "36,50" in t and pg.locator("#bpdf").count() == 1 and pg.locator("#bxls").count() == 1 and pg.locator("#bmail").count() == 1 and "skinka" not in t.lower()
    pg.locator("#fq").fill("falukorv"); pg.wait_for_timeout(300)
    chk["sidan: sök i listan"] = pg.locator("#body tr[data-a]").count() == 1
    pg.locator("#fq").fill(""); pg.locator("#all").check(); pg.wait_for_timeout(1200)
    pg.locator('[data-hide="PA2"]').click(); pg.wait_for_timeout(1200); pg.locator("#all").uncheck(); pg.wait_for_timeout(1200)
    chk["sidan: admin visar dolda och tar fram en artikel igen"] = "Rökt skinka" in pg.inner_text("#body") and db.execute("SELECT COUNT(*) FROM pl_hidden").fetchone()[0] == 0
    pg.locator("#cq").fill("hemliga"); pg.wait_for_timeout(800); pg.locator("#cq").press("Enter"); pg.wait_for_timeout(1200)
    pg.locator("#bmail").click(); pg.wait_for_timeout(300)
    chk["sidan: välj kund → kundens prislista utan kundnamn; mejlrutan har kundens adress ifylld"] = "Prislista ICA Test" in pg.inner_text("#body") and "Hemliga" not in pg.inner_text("#body") and pg.locator("#mto").input_value() == "butik@hemliga.example"
    pg.locator("#mno").click(); pg.screenshot(path="/tmp/prislista.png", full_page=False)
    with pg.expect_download() as dl: pg.locator("#bpdf").click()
    chk["sidan: PDF-knappen laddar ned filen"] = dl.value.suggested_filename.startswith("Prislista_ICA_Test_") and dl.value.suggested_filename.endswith(".pdf")
    chk["inga JS-fel"] = not errs
    if errs: print("JS-fel:", errs[:3])
    db.execute("DELETE FROM fx_prices WHERE price_list IN ('PLT1','PLT2')"); db.execute("DELETE FROM fx_pricelists WHERE code IN ('PLT1','PLT2')")
    db.execute("DELETE FROM fx_articles WHERE article_number LIKE 'PA%' OR article_number LIKE 'PX%'"); db.execute("DELETE FROM fx_customers WHERE customer_number='PLK1'"); db.execute("DELETE FROM pl_hidden"); db.commit()
    b.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items(): print(("OK   " if v else "MISS ") + k)
print("RESULTAT:", "OK" if not bad else "FEL")
raise SystemExit(1 if bad else 0)
