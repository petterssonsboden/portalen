"""Behörigheter – API- och UI-test (Playwright) mot testkopia på port 8099 (admin/Admin12345, se run_tests.py).
Kontrollerar de smalare ringlistebehörigheterna, att "Ringlista: administratör" ger dem automatiskt, att fel säger vilken
behörighet som saknas, att ringlistan visar låst läge i stället för att spara och få fel, och behörighetsöversikten.
Skapar bara testdata i testkopian."""
from playwright.sync_api import sync_playwright

B = "http://127.0.0.1:8099"
P = """async([m,u,b])=>{const r=await fetch(u,{method:m,headers:{'Content-Type':'application/json','X-Requested-With':'lagerapp'},body:b?JSON.stringify(b):undefined});let j=null;try{j=await r.json()}catch(e){};return [r.status, j]}"""
chk = {}
with sync_playwright() as p:
    b = p.chromium.launch(); errs = []
    adm = b.new_context(viewport={"width": 1400, "height": 1000}).new_page(); adm.on("pageerror", lambda e: errs.append(str(e)))
    adm.goto(B + "/?app=1")
    A = lambda m, u, body=None: adm.evaluate(P, [m, u, body])
    print("admin login", A("POST", "/api/login", {"username": "admin", "password": "Admin12345"})[0])
    s, g = A("POST", "/api/permgroups", {"name": "Säljare (test)", "perms": ["calls", "sale"]}); gid = g["id"]
    print("grupp", s, A("POST", "/api/users", {"username": "saljtest", "display_name": "Sälj Test", "password": "Salj12345", "group_ids": [gid]})[0])
    pid = A("POST", "/api/ringlista/profiler", {"customer_name": "Behörighetstest AB"})[1]["id"]

    sel = b.new_context(viewport={"width": 1400, "height": 1000}).new_page(); sel.on("pageerror", lambda e: errs.append(str(e))); sel.on("dialog", lambda d: d.accept())
    sel.goto(B + "/?app=1")
    S = lambda m, u, body=None: sel.evaluate(P, [m, u, body])
    S("POST", "/api/login", {"username": "saljtest", "password": "Salj12345"}); S("POST", "/api/me/password", {"old": "Salj12345", "new": "Salj123456"})
    st, r = S("PUT", f"/api/ringlista/profiler/{pid}", {"call_time": "09:15"})
    chk["säljare utan behörighet: 403"] = st == 403
    chk["felet säger vilken behörighet och var den sätts"] = "Ringlista: ändra kundprofiler" in (r or {}).get("error", "") and "Behörighetsöversikt" in r["error"]
    st2, r2 = S("PUT", "/api/leverans/installningar", {"margin_min": 60})
    chk["leveransplanering: tydligt fel"] = st2 == 403 and "leveransformer" in r2["error"]
    chk["bara admin: tydligt fel"] = S("GET", "/api/drift")[1]["error"] == "Det här kan bara Admin göra."
    chk["kan fortfarande se profilen"] = S("GET", f"/api/ringlista/profiler/{pid}")[0] == 200

    # UI: låst läge i stället för spara-och-fel
    sel.goto(B + "/ringlista#kunder"); sel.wait_for_timeout(1800)
    chk["kundadministration visar låst läge"] = sel.is_visible(".nolock") and sel.is_disabled("#cadd")
    sel.click(f"[data-edit='{pid}']"); sel.wait_for_timeout(1000)
    chk["profilen öppnas men Spara är avstängt"] = sel.is_disabled("#pdSave") and "kräver behörigheten" in sel.inner_text("#pdNo")
    sel.screenshot(path="/tmp/perm_profile_locked.png")
    sel.keyboard.press("Escape")
    sel.goto(B + "/ringlista#import"); sel.reload(); sel.wait_for_timeout(1500)
    chk["import låst"] = sel.is_disabled("#imgo") and sel.is_visible(".nolock")

    # Admin kryssar i "ändra kundprofiler" i behörighetsöversikten
    adm.goto(B + "/?app=1"); adm.wait_for_timeout(1200)
    adm.evaluate("document.querySelector('[data-view=users]').click()"); adm.wait_for_timeout(1500)
    box = f"#permMatrix [data-pmg='{gid}'][data-pmk='calls_profiles']"
    chk["översikten visar alla grupper och behörigheter"] = adm.locator("#permMatrix th").count() >= 9 and adm.locator(box).count() == 1
    adm.click(box); adm.wait_for_timeout(1200)
    adm.locator("#permMatrixHead").scroll_into_view_if_needed(); adm.screenshot(path="/tmp/perm_matrix.png", full_page=False)
    st3 = S("PUT", f"/api/ringlista/profiler/{pid}", {"call_time": "09:15"})[0]
    chk["ikryssat i översikten gäller direkt"] = st3 == 200
    chk["men inte leveransplanering"] = S("PUT", "/api/leverans/installningar", {"margin_min": 60})[0] == 403
    sel.goto(B + "/ringlista#kunder"); sel.reload(); sel.wait_for_timeout(1800)
    chk["låst läge försvinner"] = not sel.is_visible(".nolock") and not sel.is_disabled("#cadd")

    # Ringlista: administratör ger de smalare automatiskt (befintliga grupper fungerar som förut)
    A("PUT", f"/api/permgroups/{gid}", {"name": "Säljare (test)", "perms": ["calls", "sale", "calls_admin"]})
    chk["administratör ger import, profiler och leverans"] = (S("GET", "/api/ringlista/importer")[0] == 200 and S("PUT", f"/api/ringlista/profiler/{pid}", {"call_time": "09:30"})[0] == 200
                                                           and S("GET", "/api/leverans")[0] == 200)
    me = S("GET", "/api/me")[1]
    chk["/api/me visar de underförstådda behörigheterna"] = {"calls_profiles", "calls_delivery", "calls_import"} <= set(me["perms"])
    adm.reload(); adm.wait_for_timeout(1200); adm.evaluate("document.querySelector('[data-view=users]').click()"); adm.wait_for_timeout(1500)
    chk["översikten markerar 'ingår'"] = "ingår" in adm.inner_text("#permMatrix")
    # Kvalitet kan ges till fler än admin
    A("PUT", f"/api/permgroups/{gid}", {"name": "Säljare (test)", "perms": ["calls", "sale", "quality_admin"]})
    chk["Kvalitet går att ge en grupp"] = S("GET", "/api/kvalitet/inventering")[0] in (200, 404)
    A("PUT", f"/api/ringlista/profiler/{pid}", {"active": 0})
    b.close()
print("kontroller:"); [print(("  ✓ " if v else "  ✗ ") + k) for k, v in chk.items()]
print("JS-fel:", errs)
ok = all(chk.values()) and not errs
print("RESULTAT:", "OK" if ok else "FEL")
raise SystemExit(0 if ok else 1)
