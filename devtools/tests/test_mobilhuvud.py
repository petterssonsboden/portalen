"""Rubrikraden i appen på telefon (nattpass 2026-12-08): sidan får aldrig bli bredare än skärmen.
Före rättningen var Säljinsikter (och alla flikar i appen) 896 px bred på en 390 px telefon för admin, eftersom
knapparna uppe till höger (Min arbetsyta, Systemadministration, klockan, Lösenord, Logga ut) inte fick plats.
Dator (nattpass 2026-12-08 natt): knapparna till höger blev ikoner från 861 px – före var flikraden 25 px bred vid
1280 px för admin och flikarna syntes inte. Nu ska alla Lager-flikar synas vid 1280 px och namnet stå i Logga ut-knappens tips.
Lager-vyn (nattpass 2026-12-09): artikeltabellen gjorde sidan 1245 px bred på skärmar 861–1245 px (på Windows med
rullningslist till ca 1265 px). Kontrolleras nu på alla bredder, även med riktig rullningslist.
Kräver testservern på port 8099 (run_tests.py startar den). Rör aldrig den riktiga databasen eller Fortnox."""
from playwright.sync_api import sync_playwright

B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});return r.status}"""
chk = {}
with sync_playwright() as pw:
    b = pw.chromium.launch(); errs = []
    for w in (360, 390, 560, 768, 1024, 1280, 1400, 1700):
        pg = b.new_context(viewport={"width": w, "height": 820}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(B + "/?app=1"); pg.evaluate(P, ["POST", "/api/login", {"username": "admin", "password": "Admin12345"}])
        pg.goto(B + "/?app=1"); pg.wait_for_timeout(1500)
        # Lager-vyn rullade tidigare i sidled 861–1245 px (artikeltabellen) – rättad nattpasset 2026-12-09, kontrolleras nu på alla bredder.
        for v in ("insights", "stock", "calls"):
            pg.evaluate(f"showView('{v}')"); pg.wait_for_timeout(1200)
            sw = pg.evaluate("document.documentElement.scrollWidth")
            chk[f"{w} px, fliken {v}: ingen sidledsrullning ({sw} px)"] = sw <= w + 1
        chk[f"{w} px: Logga ut, klockan, Lösenord och Meny syns"] = all(pg.is_visible(x) for x in ("#logoutBtn", "#nBell", "#pwBtn", "#psNavB"))
        inside = pg.evaluate("['#logoutBtn','#nBell','#pwBtn','#psNavB'].every(s=>{const r=document.querySelector(s).getBoundingClientRect();return r.left>=0&&r.right<=innerWidth+1})")
        chk[f"{w} px: knapparna ligger inom skärmen"] = inside
        hh = pg.evaluate("document.querySelector('header').offsetHeight")
        if w <= 560:
            chk[f"{w} px: rubriken är två rader (högst 92 px) och flikarna syns"] = hh <= 92 and pg.evaluate("document.querySelector('#tabs').clientWidth") >= 120
            chk[f"{w} px: Min arbetsyta och Systemadministration ligger i Meny i stället"] = not pg.is_visible("#wsLink") and not pg.is_visible("#sysLink")
        else:
            chk[f"{w} px: rubriken är en rad som förut"] = hh <= 64
            chk[f"{w} px: genvägen Systemadministration syns"] = pg.is_visible("#sysLink")
        if w >= 1024:
            pg.evaluate("showView('stock')"); pg.wait_for_timeout(800)
            tw = pg.evaluate("document.querySelector('#tabs').clientWidth")
            full = pg.evaluate("""(()=>{const t=document.querySelector('#tabs'),tr=t.getBoundingClientRect();const v=[...t.querySelectorAll('button')].filter(x=>x.offsetParent);
                return v.length>0&&v.every(x=>{const r=x.getBoundingClientRect();return r.left>=tr.left-1&&r.right<=tr.right+1})})()""")
            if w >= 1280:
                chk[f"{w} px: alla Lager-flikar syns helt (flikraden {tw} px)"] = full
            else:
                chk[f"{w} px: flikraden är minst 250 px bred ({tw} px)"] = tw >= 250
            chk[f"{w} px: Min arbetsyta, Systemadministration och Lösenord är ikoner med förklaring"] = (pg.inner_text("#wsLink").strip() == "🧭" and pg.inner_text("#sysLink").strip() == "⚙"
                and pg.inner_text("#pwBtn").strip() == "🔑" and pg.get_attribute("#wsLink", "title") == "Min arbetsyta" and bool(pg.get_attribute("#sysLink", "title")))
            chk[f"{w} px: Logga ut står kvar i text och visar vem som är inloggad"] = pg.inner_text("#logoutBtn").strip() == "Logga ut" and "Inloggad som" in (pg.get_attribute("#logoutBtn", "title") or "")
            chk[f"{w} px: namnet syns {'i rubriken' if w >= 1500 else 'inte (bara i tipset)'}"] = pg.is_visible("#whoName") == (w >= 1500)
        pg.context.close()
    # Lager-vyn på dator/surfplatta med riktig rullningslist (som på Windows, 17 px) – nattpass 2026-12-09
    b2 = pw.chromium.launch(ignore_default_args=["--hide-scrollbars"])
    for w in (861, 960, 979, 980, 1024, 1079, 1080, 1180, 1245, 1280, 1299, 1300, 1500):
        pg = b2.new_context(viewport={"width": w, "height": 820}).new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(B + "/?app=1"); pg.evaluate(P, ["POST", "/api/login", {"username": "admin", "password": "Admin12345"}])
        pg.goto(B + "/?app=1"); pg.wait_for_timeout(1300); pg.evaluate("showView('stock')"); pg.wait_for_selector("#itemTable tbody td.c-main"); pg.wait_for_timeout(600)
        r = pg.evaluate("""(()=>{const d=document.documentElement,t=document.querySelector('#itemTable'),c=t.parentElement;
            const th=[...t.querySelectorAll('thead th')].map(x=>x.textContent.trim()).filter((x,i)=>t.querySelectorAll('thead th')[i].offsetParent);
            const mid=[...t.querySelectorAll('tbody .sub.lv-mid')].filter(x=>x.offsetParent).map(x=>x.textContent);
            const sup=[...t.querySelectorAll('tbody tr')].map(tr=>tr.children[2]&&tr.children[2].textContent.trim()).filter(Boolean);
            return {sb:innerWidth-d.clientWidth,sw:d.scrollWidth,cw:d.clientWidth,tw:t.scrollWidth,card:c.clientWidth,th,mid,sup:sup.length,
                    cats:Math.round(document.querySelector('#catList').getBoundingClientRect().width),main:Math.round(t.querySelector('tbody td.c-main').getBoundingClientRect().width)}})()""")
        chk[f"rullningslist {w} px, Lager: ingen sidledsrullning ({r['sw']} px av {r['cw']}, tabell {r['tw']} i kort {r['card']})"] = r["sw"] <= r["cw"] + 1 and r["tw"] <= r["card"] + 1
        chk[f"rullningslist {w} px, Lager: produktkolumnen minst 100 px ({r['main']} px)"] = r["main"] >= 100
        if w < 1080:
            chk[f"rullningslist {w} px: Leverantör och Plats ligger under produktnamnet ({len(r['mid'])} rader)"] = "Leverantör" not in r["th"] and "Plats" not in r["th"] and len(r["mid"]) >= min(r["sup"], 1) and "Art.nr" in r["th"]
        else:
            chk[f"rullningslist {w} px: alla kolumner syns som förut"] = all(x in r["th"] for x in ("Produkt", "Art.nr", "Leverantör", "Plats", "Saldo")) and not r["mid"]
        cnt = pg.evaluate("[...document.querySelectorAll('#catList .cat')].every(c=>{const n=c.querySelector('.cnt'),r=c.getBoundingClientRect(),q=n.getBoundingClientRect();return q.right<=r.right+1})")
        chk[f"rullningslist {w} px: antalet syns helt i varje kategori"] = cnt
        cw = 250 if w >= 1300 else 200 if w >= 980 else 180
        chk[f"rullningslist {w} px: kategorilistan {cw} px ({r['cats']})"] = abs(r["cats"] - cw) <= 1
        pg.context.close()
    b2.close()
    chk["inga skriptfel"] = not errs
    b.close()
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK   " if v else "FEL  ") + k)
print(f"{len(chk) - len(bad)}/{len(chk)} godkända")
raise SystemExit(1 if bad else 0)
