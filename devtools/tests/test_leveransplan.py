"""Modultest för leveransberäkningen i delivery.py (nästa leverans, orderstopp, kalender, helgdagar) – nattpass 2026-12-09 kväll.

delivery.plan räknar ut vilken utleverans en kund i ringlistan hör till, när kundens sista beställningstid är och om den
passerat. Det styr ringlistans "ring senast"/röd–gul–grön och matchningen mot Fortnox-ordrar, men hade inga egna tester
(bara massändringen av formerna). Testet använder påhittade former och tider i en egen tillfällig databas – inga tider hittas
på i appen, den riktiga databasen och Fortnox rörs aldrig. Datumen ligger i 2027 (trettondagen onsdag, påsk 28 mars,
midsommarafton 25 juni) så att testet ger samma svar oavsett när det körs.
Kör: python devtools/tests/test_leveransplan.py"""
import json
import os
import sys
import tempfile
from datetime import date, datetime

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TMP = tempfile.mkdtemp(prefix="ps-leveransplan-")
os.environ["LAGER_DB"] = os.path.join(TMP, "lager.db")   # måste sättas före import av server
os.environ["PS_ENV"] = "utveckling"
sys.path.insert(0, SRC)

import io, contextlib  # noqa: E402
with contextlib.redirect_stdout(io.StringIO()):   # första start skriver ut ett engångslösen – visa det inte
    import server  # noqa: E402
    server.init_db()
import delivery  # noqa: E402

chk = {}
D = date
c = server.db()
for t in ("dl_stops", "dl_calendar", "dl_forms"):
    c.execute(f"DELETE FROM {t}")


def form(name, out_days, lead, stops, fx_match="0"):
    fid = c.execute("INSERT INTO dl_forms(name, out_days, lead_days, fx_match, active, created_at) VALUES(?,?,?,?,1,'2027-01-01')",
                    (name, json.dumps(out_days), lead, fx_match)).lastrowid
    for wd in out_days:
        for kind, t, off in stops:
            c.execute("INSERT INTO dl_stops(form_id, out_weekday, kind, time, day_offset) VALUES(?,?,?,?,?)", (fid, wd, kind, t, off))
    return fid


def cal(kind, a, b=None, form_id=None, data=None, status="approved"):
    c.execute("INSERT INTO dl_calendar(name, kind, date_from, date_to, form_id, data, status, created_at) VALUES(?,?,?,?,?,?,?, '2027-01-01')",
              (f"test {kind}", kind, a, b or a, form_id, json.dumps(data or {}), status))


STD = [("customer_last", "14:00", -1), ("internal", "15:00", -1), ("departure", "06:00", 0), ("eta", "08:00", 1)]
A = form("Egen bil", [1, 2, 3, 4, 5], 1, STD)                           # alla vardagar, leverans dagen efter
B = form("Tempcon", [2, 4], 0, [("customer_last", "12:00", -1)], "0,1")  # tis/tor, samma dag
U = form("Utan stopptider", [1, 2, 3, 4, 5], 1, [])
L = form("Utan ledtid", [4], None, [("customer_last", "12:00", -1)])
c.commit()


def P(now, **p):
    ctx = delivery.Ctx(c, now)
    return delivery.plan(ctx, {"form_id": A, **p})


# ------------------------------------------------------------------ hjälpfunktioner
chk["arbetsdagar: fredag + 1 = måndag"] = delivery.shift_workdays(D(2027, 1, 8), 1) == D(2027, 1, 11)
chk["arbetsdagar: tisdag 5/1 + 1 = torsdag 7/1 (trettondagen hoppas över)"] = delivery.shift_workdays(D(2027, 1, 5), 1) == D(2027, 1, 7)
chk["arbetsdagar: måndag 4/1 − 1 = 30/12 (nyårsdagen och nyårsafton hoppas över)"] = delivery.shift_workdays(D(2027, 1, 4), -1) == D(2026, 12, 30)
chk["arbetsdagar: 0 = samma dag"] = delivery.shift_workdays(D(2027, 1, 9), 0) == D(2027, 1, 9)
chk["helgdagar: långfredag, annandag påsk, Kristi himmelsfärd"] = (delivery.holiday_name(D(2027, 3, 26)) == "Långfredagen"
                                                                and delivery.holiday_name(D(2027, 3, 29)) == "Annandag påsk"
                                                                and delivery.holiday_name(D(2027, 5, 6)) == "Kristi himmelsfärdsdag")
chk["helgdagar: midsommarafton, julafton, vanlig dag = tomt"] = (delivery.holiday_name(D(2027, 6, 25)) == "Midsommarafton"
                                                             and delivery.holiday_name(D(2027, 12, 24)) == "Julafton"
                                                             and delivery.holiday_name(D(2027, 1, 12)) == "")
chk["Fortnox-matchning: '0,1' → [0, 1], tomt/skräp → [0]"] = (delivery.fx_offsets({"fx_match": "0,1"}) == [0, 1]
                                                           and delivery.fx_offsets({"fx_match": ""}) == [0]
                                                           and delivery.fx_offsets({"fx_match": "x,y"}) == [0]
                                                           and delivery.fx_offsets(None) == [0])

# ------------------------------------------------------------------ nästa leverans och status
r = P(datetime(2027, 1, 11, 10, 0))   # måndag 10:00
chk["måndag 10:00: utleverans tisdag, leverans onsdag"] = r["departure"] == "2027-01-12" and r["delivery_date"] == "2027-01-13"
chk["sista beställningstid = arbetsdagen före utleverans 14:00"] = r["deadline"] == "2027-01-11 14:00:00" and r["deadline_kind"] == "customer_last"
chk["ring senast = 60 min säkerhetsmarginal före (13:00)"] = r["contact_by"] == "2027-01-11 13:00:00"
chk["240 min kvar → grön (ok)"] = r["remaining_min"] == 240 and r["status"] == "ok"
chk["inget saknas för en komplett form"] = r["missing"] == [] and r["warnings"] == []
chk["stopptiderna sorterade i tidsordning"] = [s["kind"] for s in r["stops"]] == ["customer_last", "internal", "departure", "eta"]
chk["beräknad leverans (eta) räknas framåt från utleveransen"] = next(s for s in r["stops"] if s["kind"] == "eta")["at"] == "2027-01-13 08:00:00"
chk["60 min kvar → gul (warn)"] = P(datetime(2027, 1, 11, 13, 0))["status"] == "warn"
chk["15 min kvar → bråttom (urgent)"] = P(datetime(2027, 1, 11, 13, 45))["status"] == "urgent"
r = P(datetime(2027, 1, 11, 14, 30))
chk["efter stopptiden samma dag: visas som passerad, inte tyst nästa"] = r["status"] == "passed" and r["remaining_min"] == -30 and r["departure"] == "2027-01-12"
r = P(datetime(2027, 1, 12, 8, 0))
chk["dagen efter: nästa utleverans (onsdag)"] = r["departure"] == "2027-01-13" and r["deadline"] == "2027-01-12 14:00:00"

# ------------------------------------------------------------------ helgdagar
r = P(datetime(2027, 1, 5, 9, 0))   # tisdag före trettondagen
chk["trettondagen: ingen utleverans onsdag, torsdagens stopp är tisdag 14:00"] = r["departure"] == "2027-01-07" and r["deadline"] == "2027-01-05 14:00:00"
r = P(datetime(2027, 3, 24, 9, 0))  # onsdag före påsk
chk["påsk: utleverans torsdag → leverans tisdag efter annandagen"] = r["departure"] == "2027-03-25" and r["delivery_date"] == "2027-03-30"
r = P(datetime(2027, 6, 24, 8, 0))  # torsdag före midsommarafton
chk["midsommar: ingen utleverans på midsommarafton, måndagens stopp är torsdag 14:00"] = r["departure"] == "2027-06-28" and r["deadline"] == "2027-06-24 14:00:00"

# ------------------------------------------------------------------ kundens leveransdagar och egna tider
r = P(datetime(2027, 1, 12, 10, 0), delivery_days=[3])
chk["kund som bara tar emot onsdag: nästa tisdagsutleverans"] = r["departure"] == "2027-01-19" and r["delivery_date"] == "2027-01-20"
r = P(datetime(2027, 1, 11, 10, 0), stop_overrides={"customer_last": "11:00"})
chk["kundundantag: egen sista beställningstid 11:00"] = r["deadline"] == "2027-01-11 11:00:00" and r["stops"][0]["source"] == "kundundantag"
r = P(datetime(2027, 1, 11, 10, 0), call_time="13:30")
chk["önskad ringtid efter 'ring senast' ger en varning"] = any("13:30" in w for w in r["warnings"])
chk["önskad ringtid före 'ring senast' ger ingen varning"] = P(datetime(2027, 1, 11, 10, 0), call_time="09:00")["warnings"] == []
r = P(datetime(2027, 1, 11, 10, 0), out_days=[4])
chk["kundprofilens utleveransdagar går före formens"] = r["departure"] == "2027-01-14" and r["sources"]["out_days"] == "kundprofil"
r = P(datetime(2027, 1, 11, 10, 0), lead_days=2)
chk["kundprofilens ledtid går före formens"] = r["delivery_date"] == "2027-01-14" and r["sources"]["lead"] == "kundprofil"

# ------------------------------------------------------------------ leveranskalendern
cal("closed", "2027-01-12", form_id=A)
c.commit()
r = P(datetime(2027, 1, 11, 10, 0))
chk["kalender: stängd tisdag (godkänd) → onsdagens utleverans"] = r["departure"] == "2027-01-13" and r["deadline"] == "2027-01-12 14:00:00"
c.execute("DELETE FROM dl_calendar")
cal("closed", "2027-01-12", form_id=A, status="draft")
c.commit()
chk["kalender: utkast gäller inte förrän det godkänts"] = P(datetime(2027, 1, 11, 10, 0))["departure"] == "2027-01-12"
c.execute("DELETE FROM dl_calendar")
cal("vacation", "2027-01-12", "2027-01-15")   # gäller alla former
c.commit()
r = P(datetime(2027, 1, 11, 10, 0))
chk["kalender: semesterperiod för alla former → första utleverans efter perioden"] = r["departure"] == "2027-01-18"
c.execute("DELETE FROM dl_calendar")
cal("moved", "2027-01-12", form_id=B, data={"to": "2027-01-13"})
c.commit()
r = delivery.plan(delivery.Ctx(c, datetime(2027, 1, 11, 9, 0)), {"form_id": B})
chk["kalender: flyttad utleverans tis → ons, tisdagens stopptider räknas från nya dagen"] = (
    r["departure"] == "2027-01-13" and r["deadline"] == "2027-01-12 12:00:00" and r["special"].startswith("Flyttad utleverans"))
c.execute("DELETE FROM dl_calendar")
cal("extra", "2027-01-15", form_id=B, data={"like_weekday": 4})
c.commit()
r = delivery.plan(delivery.Ctx(c, datetime(2027, 1, 14, 10, 0)), {"form_id": B})
chk["kalender: extra utleverans fredag med torsdagens tider"] = (
    r["departure"] == "2027-01-15" and r["deadline"] == "2027-01-14 12:00:00" and r["special"].startswith("Extra utleverans") and r["status"] == "ok")
c.execute("DELETE FROM dl_calendar")
c.commit()

# ------------------------------------------------------------------ saknade uppgifter: markeras, gissas aldrig
r = delivery.plan(delivery.Ctx(c, datetime(2027, 1, 11, 10, 0)), {"form_id": None})
chk["utan leveransform: 'leveransform' och 'utleveransdagar' saknas, inget datum hittas på"] = (
    "leveransform" in r["missing"] and "utleveransdagar" in r["missing"] and r["delivery_date"] is None and r["status"] == "unknown")
r = delivery.plan(delivery.Ctx(c, datetime(2027, 1, 11, 10, 0)), {"form_id": None, "delivery_days": [3]})
chk["utan leveransform men med kundens leveransdagar: nästa onsdag, märkt som osäker"] = (
    r["delivery_date"] == "2027-01-13" and r["special"] == "Beräknad enbart från kundens leveransdagar" and r["deadline"] is None)
r = delivery.plan(delivery.Ctx(c, datetime(2027, 1, 11, 10, 0)), {"form_id": U})
chk["form utan stopptider: orderstopp saknas, ingen deadline, status okänd"] = (
    any(m.startswith("orderstopp") for m in r["missing"]) and r["deadline"] is None and r["status"] == "unknown")
r = delivery.plan(delivery.Ctx(c, datetime(2027, 1, 11, 10, 0)), {"form_id": L})
chk["form utan ledtid: transportledtid saknas, leveransdag lämnas tom"] = "transportledtid" in r["missing"] and r["delivery_date"] is None
r = delivery.plan(delivery.Ctx(c, datetime(2027, 1, 11, 10, 0)), {"form_id": L, "delivery_days": [5]})
chk["utan ledtid men med kundens leveransdagar: härledd leveransdag med varning"] = (
    r["delivery_date"] == "2027-01-15" and any("härledd" in w for w in r["warnings"]))
r = delivery.plan(delivery.Ctx(c, datetime(2027, 3, 23, 10, 0)), {"form_id": L, "delivery_days": [2, 5]})
chk["härledd leveransdag hamnar aldrig på en helgdag (inte långfredagen)"] = r["departure"] == "2027-03-25" and r["delivery_date"] == "2027-03-30"

c.close()
import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
bad = [k for k, v in chk.items() if not v]
for k, v in chk.items():
    print(("OK  " if v else "FEL ") + k)
print(f"\n{len(chk) - len(bad)}/{len(chk)} godkända")
sys.exit(1 if bad else 0)
