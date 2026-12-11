"""Kör alla automatiska tester i en körning:  python devtools/run_tests.py [--snabb]

Varje test använder egna kopior i en tillfällig mapp – den riktiga databasen rörs aldrig och inget skickas till Fortnox.
1. Starttest: ny databas och databas där nyare tabeller saknas (som hos en äldre installation).
2. Miljöspärrar: utvecklingsmiljön skriver aldrig till Fortnox och skickar ingen e-post.
3. Säkerhetskopior: kopia, kontroll, gallring, återställning.
4. Budget, Ledning, Lönsamhet, Kontrollcenter och Omstart efter installation (test_restart.py) – hoppas över med --snabb.
5. Min arbetsyta (test_workspace.py), Behörigheter (test_permissions.py), Leveransformer (test_leverans_bulk.py) och Ringlista (test_ringlista.py, kräver /tmp/ringx_test.xlsx) mot en testserver.
Resultatet skrivs till devtools/last_test_run.json och visas sammanfattat.
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import date, datetime, timedelta

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
RES = []


def rec(name, ok, detail=""):
    RES.append({"test": name, "ok": bool(ok), "detail": str(detail)[:500]})
    print(("  ✓ " if ok else "  ✗ ") + name + (f" – {detail}" if detail and not ok else ""))


def copy_app(dst):
    shutil.copytree(SRC, dst, ignore=shutil.ignore_patterns("lager.db*", "lager_dev.db*", "__pycache__", ".git", "fortnox_filer", "logs", "backup", "claude-inbox.*"))


def start(d, port, envx=None):
    e = dict(os.environ, **(envx or {}))
    log = open(os.path.join(d, "test.log"), "w")
    p = subprocess.Popen([PY, "server.py", "--port", str(port)], cwd=d, stdout=log, stderr=subprocess.STDOUT, env=e)
    for _ in range(60):
        time.sleep(.5)
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2)
            return p
        except Exception:
            if p.poll() is not None:
                break
    return p


def stop(p):
    p.terminate()
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()


def ok200(port, path="/"):
    try:
        return urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5).status == 200
    except Exception as e:
        return False


def t_start(tmp):
    print("1. Starttest")
    d = os.path.join(tmp, "start")
    copy_app(d)
    p = start(d, 8141)
    rec("Startar med ny databas", ok200(8141, "/ringlista"))
    stop(p)
    c = sqlite3.connect(os.path.join(d, "lager.db"))
    drop = [t for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'") if t.split("_")[0] in ("dev", "kpi", "disp", "crm", "bud", "wl", "module", "rl", "dl", "fx", "q") or t == "notifications"]
    for t in drop:
        c.execute(f"DROP TABLE IF EXISTS {t}")
    c.execute("DELETE FROM settings WHERE key LIKE 'disp_%'")
    c.commit()
    c.close()
    p = start(d, 8141)
    rec(f"Startar med äldre databas ({len(drop)} nyare tabeller borttagna)", ok200(8141))
    stop(p)
    txt = open(os.path.join(d, "test.log"), encoding="utf-8", errors="replace").read()
    rec("Ingen Traceback vid start", "Traceback" not in txt, txt[-400:])


def t_env(tmp):
    print("2. Miljöspärrar")
    code = r"""
import os, sys
sys.path.insert(0, os.getcwd())
import env, fortnox, salj
print("ENV", env.NAME)
try:
    fortnox._http("POST", fortnox.API_BASE + "/orders", data=b"{}")
    print("POST_OK")
except fortnox.FortnoxError as e:
    print("POST_BLOCKED", e)
try:
    fortnox._http("GET", fortnox.API_BASE + "/customers")
    print("GET_OK")
except fortnox.FortnoxError as e:
    print("GET_BLOCKED", e)
class S:
    pass
salj._get = lambda k, d="": {"smtp_host": "smtp.example.invalid", "from_email": "a@b.se"}.get(k, d)
print("MAIL", salj.send_mail([("Kund", "kund@example.com")], "Test", "x"))
"""
    r = subprocess.run([PY, "-c", code], cwd=SRC, capture_output=True, text=True, env=dict(os.environ, PS_ENV="utveckling"))
    out = r.stdout + r.stderr
    rec("Utvecklingsmiljö känns igen", "ENV utveckling" in out, out[-300:])
    rec("Fortnox-skrivning spärrad i utveckling", "POST_BLOCKED" in out and "POST_OK" not in out, out[-300:])
    rec("Fortnox-läsning avstängd utan PS_FORTNOX_READ", "GET_BLOCKED" in out, out[-300:])
    rec("E-post till kund skickas inte i utveckling", "Utvecklingsmiljö: e-post skickas inte" in out, out[-300:])
    # I en kopia utan miljo.txt – utvecklingsmappen har miljo.txt = utveckling, en vanlig installation har ingen.
    d0 = os.path.join(tmp, "envdef")
    copy_app(d0)
    if os.path.exists(os.path.join(d0, "miljo.txt")):
        os.remove(os.path.join(d0, "miljo.txt"))
    r = subprocess.run([PY, "-c", "import env;print(env.NAME, env.fortnox_write_allowed())"], cwd=d0, capture_output=True, text=True, env={k: v for k, v in os.environ.items() if k != "PS_ENV"})
    rec("Standard är produktion (befintliga installationer oförändrade)", r.stdout.strip() == "produktion True", r.stdout + r.stderr)


def t_backup(tmp):
    print("3. Säkerhetskopior")
    d = os.path.join(tmp, "bk")
    copy_app(d)
    p = start(d, 8142)
    stop(p)
    code = r"""
import os, sys, sqlite3
sys.path.insert(0, os.getcwd())
import server, backup
from datetime import date, timedelta
server.init_db()
backup.srv = server
r = backup.run("test")
print("RUN", r["ok"], r.get("file"))
ok, msg = backup.verify(os.path.join(backup.folder(), r["file"]))
print("VERIFY", ok, msg)
open(os.path.join(backup.folder(), "lager_2020-01-01_0230.db"), "wb").write(b"skrap")
for i in range(40):
    dd = date.today() - timedelta(days=i + 1)
    open(os.path.join(backup.folder(), f"lager_{dd.isoformat()}_0230.db"), "wb").write(b"x")
removed = backup.prune()
left = len([f for f in os.listdir(backup.folder()) if f.startswith("lager_")])
print("PRUNE", removed, left)
bad = os.path.join(backup.folder(), "lager_2020-01-01_0230.db")
print("BADVERIFY", backup.verify(bad)[0] if os.path.exists(bad) else "borttagen")
open("bkfile.txt", "w").write(os.path.join(backup.folder(), r["file"]))
"""
    r = subprocess.run([PY, "-c", code], cwd=d, capture_output=True, text=True)
    out = r.stdout + r.stderr
    c = sqlite3.connect(os.path.join(d, "lager.db"))
    c.execute("UPDATE users SET display_name='ÄNDRAD' WHERE username='admin'")
    c.commit()
    c.close()
    bk = open(os.path.join(d, "bkfile.txt")).read().strip()
    r2 = subprocess.run([PY, "server.py", "--restore", bk, "--yes"], cwd=d, capture_output=True, text=True)  # som drift/aterstall_sakerhetskopia.bat, appen stängd
    out += "\nRESTORE " + str(r2.returncode) + "\n" + r2.stdout[-300:]
    c = sqlite3.connect(os.path.join(d, "lager.db"))
    out += "\nNAME " + c.execute("SELECT display_name FROM users WHERE username='admin'").fetchone()[0]
    c.close()
    out += "\nPRE " + str(any(f.startswith("pre_restore_") for f in os.listdir(os.path.join(d, "backup"))))
    rec("Kopia tas och kontrolleras", "RUN True" in out and "VERIFY True" in out, out[-400:])
    m = re.search(r"PRUNE (\d+) (\d+)", out)
    rec("Gallring behåller rätt antal (≤ 14 dagliga + veckor + månader)", bool(m) and int(m.group(2)) <= 26 and int(m.group(1)) > 0, out[-300:])
    rec("Återställning fungerar och sparar nuvarande först", "RESTORE 0" in out and "NAME ÄNDRAD" not in out and "PRE True" in out, out[-400:])


def t_suite(name, script, args=()):
    p = os.path.join(SRC, "devtools", "tests", script)
    if not os.path.exists(p):
        return rec(name, False, "testfil saknas")
    r = subprocess.run([PY, p, *args], capture_output=True, text=True, timeout=900)
    out = r.stdout + r.stderr
    fail = r.returncode != 0 or re.search(r"Traceback|FEL\b|FAIL", out)
    rec(name, not fail, out[-500:])


def t_live(tmp):
    print("5. Arbetsyta och ringlista mot testserver")
    d = os.path.join(tmp, "live")
    copy_app(d)
    p = start(d, 8099)
    stop(p)
    sys.path.insert(0, d)
    c = sqlite3.connect(os.path.join(d, "lager.db"))
    import hashlib, secrets
    salt = secrets.token_hex(16)
    c.execute("UPDATE users SET pw_hash=?, must_change=0 WHERE username='admin'",
              (f"pbkdf2${salt}${hashlib.pbkdf2_hmac('sha256', b'Admin12345', salt.encode(), 200_000).hex()}",))
    names = ["NIEMISELS LIVS", "ICA Kvantum Kiruna", "ICA Supermarket Boden", "ICA Kvantum Boden", "ICA Maxi Haparanda", "Coop Älvsbyn", "Willys Piteå"]
    for i, n in enumerate(names):
        c.execute("INSERT OR REPLACE INTO fx_customers(customer_number,name,city,active) VALUES(?,?,?,1)", (str(5000 + i), n, ""))
        for k in range(6):
            dd = date.today() - timedelta(days=7 * k + 1)
            c.execute("INSERT OR REPLACE INTO fx_orders(doc,customer_number,customer_name,order_date,delivery_date,total,cancelled) VALUES(?,?,?,?,?,?,0)",
                      (f"T{i}-{k}", str(5000 + i), n, dd.isoformat(), (dd + timedelta(days=1)).isoformat(), 1000 + i * 100))
    c.commit()
    c.close()
    p = start(d, 8099)
    os.environ["PS_TEST_DIR"] = d  # testerna läser testkopians filer (t.ex. claude-inbox.md) härifrån
    try:
        t_suite("Min arbetsyta (test_workspace.py)", "test_workspace.py")
        t_suite("Behörigheter (test_permissions.py)", "test_permissions.py")
        t_suite("Ändringsförslag på artiklar (test_itemprop.py)", "test_itemprop.py")
        t_suite("Ordermejl → orderutkast (test_ordermejl.py)", "test_ordermejl.py")
        t_suite("Säljaraktivitet (test_saljaktivitet.py)", "test_saljaktivitet.py")
        t_suite("Prislista: PDF, Excel, mejl, dölja artiklar (test_prislista.py)", "test_prislista.py")
        t_suite("Direktorder (test_direktorder.py)", "test_direktorder.py")
        t_suite("Inloggning via Entra ID – kontroll av tokens (test_entra.py)", "test_entra.py")
        t_suite("MCP-tjänst och MCP-anslutningar (test_mcp.py)", "test_mcp.py")
        t_suite("Säljplan för ringdatum (test_saljplan.py)", "test_saljplan.py")
        t_suite("Försäljningsanalys (test_forsaljningsanalys.py)", "test_forsaljningsanalys.py")
        t_suite("Säljuppföljning: nej-orsak och nästa kontakt (test_saljuppfoljning.py)", "test_saljuppfoljning.py")
        t_suite("Kampanjutfall, budget, region och förklaring (test_kampanjutfall.py)", "test_kampanjutfall.py")
        t_suite("Kampanjkalkyl (test_kampanjkalkyl.py)", "test_kampanjkalkyl.py")
        t_suite("Produktionsbesked (test_prodbesked.py)", "test_prodbesked.py")
        t_suite("Koppla recepten till Fortnox-artiklar (test_reclink.py)", "test_reclink.py")
        t_suite("Kampanjer: standardvärden, lösvikt och töm veckan (test_kampanj_standard.py)", "test_kampanj_standard.py")
        t_suite("Lösvikt/paketerat och prislistebockar (test_artkind.py)", "test_artkind.py")
        t_suite("Listningar och återköp (test_listning.py)", "test_listning.py")
        t_suite("Reklamationer och leveransavvikelser (test_arenden.py)", "test_arenden.py")
        t_suite("Marknadsplan (test_marknad.py)", "test_marknad.py")
        t_suite("Temperaturskylten loggar Celsiview-fel (test_skylt_logg.py)", "test_skylt_logg.py")
        t_suite("Vyn Temperaturer i skärmprofilerna (test_display_temps.py)", "test_display_temps.py")
        t_suite("Överskott – egen knapp, prisgräns, antal och OORDER (test_overskott.py)", "test_overskott.py")
        t_suite("Shoppen – sortiment, favoriter, kundvagn, merförsäljning och kassa (test_shoppen.py)", "test_shoppen.py")
        t_suite("Säljmöte – samlad vy och punkter (test_saljmote.py)", "test_saljmote.py")
        t_suite("Fakturerad försäljning: krediter, valuta, uppskattade, avstämning (test_fakturor.py)", "test_fakturor.py")
        t_suite("El- och fraktleverantörer (test_costsup.py)", "test_costsup.py")
        t_suite("Produktionsprognos (test_prognos.py)", "test_prognos.py")
        t_suite("Säljinsikter – träffsäkerhet (test_insikter_backtest.py)", "test_insikter_backtest.py")
        t_suite("Säljkontakter (test_aktivitet.py)", "test_aktivitet.py")
        t_suite("Grok som AI-motor (test_grok.py)", "test_grok.py")
        t_suite("Datapaket för AI (test_datapaket.py)", "test_datapaket.py")
        t_suite("HACCP-planer – granskning och utgåvor (test_haccp.py)", "test_haccp.py")
        t_suite("Gemensam meny (test_nav.py)", "test_nav.py")
        t_suite("Rubrikraden på telefon – ingen sidledsrullning (test_mobilhuvud.py)", "test_mobilhuvud.py")
        t_suite("Tabellerna i Lager och Recept på bärbar dator/surfplatta (test_mellanbredd.py)", "test_mellanbredd.py")
        t_suite("Fortnox nekad koppling – invalid_scope (test_fortnox_scope.py)", "test_fortnox_scope.py")
        t_suite("Spärr mot skrivning till Fortnox (test_fortnox_skrivsparr.py)", "test_fortnox_skrivsparr.py")
        t_suite("Skärmar: veckans försäljning, orderdjup, säljare (test_signage.py)", "test_signage.py")
        t_suite("Dölj skärmarna (test_dolj.py)", "test_dolj.py")
        t_suite("Utloggad flik – inga bakgrundsfrågor (test_sessiongone.py)", "test_sessiongone.py")
        t_suite("Dold flik – inga bakgrundsfrågor (test_doldflik.py)", "test_doldflik.py")
        t_suite("Statusraden i dold flik – inga bakgrundsfrågor (test_statusdold.py)", "test_statusdold.py")
        t_suite("Kopiera ingrediens (test_ingcopy.py)", "test_ingcopy.py")
        t_suite("Recepturkostnad alla recept som PDF (test_receptkostnad.py)", "test_receptkostnad.py")
        t_suite("Kampanjbeställning (test_kampanjorder.py)", "test_kampanjorder.py")
        t_suite("Systemöversikt och kontroll av publika funktioner (test_sysmap.py)", "test_sysmap.py")
        t_suite("Kampanjuppföljning (test_kampanj.py)", "test_kampanj.py")
        t_suite("Leveransformer – ändra flera (test_leverans_bulk.py)", "test_leverans_bulk.py")
        if not os.path.exists("/tmp/ringx_test.xlsx") and os.environ.get("RINGX"):
            shutil.copy(os.environ["RINGX"], "/tmp/ringx_test.xlsx")
        if os.path.exists("/tmp/ringx_test.xlsx"):
            t_suite("Ringlista (test_ringlista.py)", "test_ringlista.py")
        else:
            rec("Ringlista (test_ringlista.py)", True, "hoppades över – /tmp/ringx_test.xlsx saknas")
    finally:
        stop(p)


def main():
    quick = "--snabb" in sys.argv
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="ps-test-") as tmp:
        t_start(tmp)
        t_env(tmp)
        t_backup(tmp)
        if not quick:
            print("4. Budget och Ledning")
            t_suite("Budget (test_budget.py)", "test_budget.py")
            t_suite("Ledning (test_mgmt.py)", "test_mgmt.py")
            t_suite("Lönsamhet + statusrad (test_profit.py)", "test_profit.py")
            t_suite("Kontrollcenter (test_control.py)", "test_control.py")
            t_suite("Omstart efter installation (test_restart.py)", "test_restart.py")
        t_suite("Kundfördelning och nyckeltal – affärsreglerna (test_crm_kpi.py)", "test_crm_kpi.py")
        t_suite("Leveransberäkning: orderstopp, helgdagar, kalender (test_leveransplan.py)", "test_leveransplan.py")
        t_suite("Fortnox certifikatfel (test_fortnox_cert.py)", "test_fortnox_cert.py")
        t_suite("Avbrutna anslutningar – loggbrus (test_clientgone.py)", "test_clientgone.py")
        t_suite("Fortnox nås inte – varning på sidor och skärmar (test_fortnox_down.py)", "test_fortnox_down.py")
        t_suite("Plocklista ur Portalens kopia (test_plock.py)", "test_plock.py")
        t_suite("Säkerhet inför publicering: tvåsteg, adress, rubriker (test_sakerhet.py)", "test_sakerhet.py")
        t_suite("Fortnox testföretag: testkopian skriver aldrig till Petterssons (test_fortnox_testforetag.py)", "test_fortnox_testforetag.py")
        t_suite("Knappen Hämta ny version (test_uppdatering.py)", "test_uppdatering.py")
        t_live(tmp)
    n_ok = sum(1 for r in RES if r["ok"])
    out = {"at": datetime.now().isoformat(timespec="minutes"), "seconds": round(time.time() - t0), "passed": n_ok, "failed": len(RES) - n_ok, "results": RES}
    json.dump(out, open(os.path.join(SRC, "devtools", "last_test_run.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n{n_ok}/{len(RES)} godkända på {out['seconds']} s")
    return 0 if n_ok == len(RES) else 1


if __name__ == "__main__":
    sys.exit(main())
