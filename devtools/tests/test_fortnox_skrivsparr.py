"""Spärr mot skrivning till Fortnox (Mattias 2026-12-08: "Knappen för att skriva till fortnox ska inte användas i produktion
förrän vi är i drift"). Kontrollerar att fortnox.api_post vägrar innan något nätverksanrop görs, både i utveckling och i
produktion, så länge inställningen fortnox_order_write inte är 1 – och att överskottsmodulen döljer knappen och hoppar
över den automatiska ordern. Inget går till Fortnox: nätverksfunktionen byts mot en som registrerar anrop."""
import os, sys

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, SRC)
import env, fortnox  # noqa: E402

FAIL = []


def check(name, ok, detail=""):
    print(("OK  " if ok else "FEL ") + name + ("" if ok else f" – {detail}"))
    if not ok:
        FAIL.append(name)


class FakeSrv:
    def __init__(self, v):
        self.v = v

    def get_setting(self, k, d=""):
        return self.v if k == "fortnox_order_write" else d


calls = []
fortnox._http = lambda *a, **k: calls.append(a) or (201, {"Order": {"DocumentNumber": "1"}})
fortnox.access_token = lambda: "x"
fortnox._ratelimit = lambda: None


def attempt():
    try:
        fortnox.api_post("/orders", {"Order": {}})
        return "skickad"
    except fortnox.FortnoxError as e:
        return str(e)


for envname, prod in (("utveckling", False), ("produktion", True)):
    env.fortnox_write_allowed = (lambda p=prod: p)
    for val, label in (("", "inte satt"), ("0", "0")):
        fortnox.srv = FakeSrv(val)
        calls.clear()
        r = attempt()
        check(f"{envname}, inställningen {label}: skrivning vägras utan nätverksanrop", r == fortnox.WRITE_OFF_MSG and not calls, r)
    fortnox.srv = None
    calls.clear()
    check(f"{envname}, ingen server: vägras", attempt() == fortnox.WRITE_OFF_MSG and not calls)

env.fortnox_write_allowed = lambda: False
fortnox.srv = FakeSrv("1")
calls.clear()
check("utveckling vägras även med inställningen 1", attempt() == fortnox.WRITE_OFF_MSG and not calls)

env.fortnox_write_allowed = lambda: True
fortnox.srv = FakeSrv("1")
calls.clear()
check("först när beslutet är taget (produktion + inställning 1) går anropet vidare", attempt() == "skickad" and len(calls) == 1)

s = open(os.path.join(SRC, "salj.py"), encoding="utf-8").read()
check("knappens anrop vägras med 403 innan ordern skapas",
      "if not fortnox.order_write_enabled():\n        raise srv.ApiError(403, fortnox.WRITE_OFF_MSG)" in s)
check("automatisk Fortnox-order hoppas över när spärren gäller", '_get("auto_fortnox") == "1" and fortnox.order_write_enabled()' in s)
check("erbjudandet talar om för sidan om knappen får visas", 'o["fortnox_write"] = fortnox.order_write_enabled()' in s)
js = open(os.path.join(SRC, "static", "salj.js"), encoding="utf-8").read()
check("sidan visar knappen Skapa order i Fortnox bara när skrivning är tillåten", '${o.fortnox_write ? `<button type="button" class="btn sm primary" data-fx' in js)
check("rutan för automatisk Fortnox-order är avstängd när skrivning inte är tillåten", "f.auto_fortnox.disabled = !d.fortnox_write" in js)
check("inställningen går inte att slå på från gränssnittet", "fortnox_order_write" not in js and "fortnox_order_write" not in s)

print("FEL: " + ", ".join(FAIL) if FAIL else "Alla kontroller godkända")
sys.exit(1 if FAIL else 0)
