"""Testkopian mot Mattias övningsföretag i Fortnox (PS_FORTNOX_TEST=1): får skriva till övningsföretaget, men aldrig till
Petterssons Charkuteri i Boden AB (org.nr 556508-1428), och aldrig om företaget inte går att kontrollera.
Inga riktiga anrop: Fortnox svar fejkas. Körs utan server."""
import io, json, os, sys

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, SRC)
chk = {}


def load(env_vars):
    for k in ("PS_ENV", "PS_FORTNOX_TEST", "PS_FORTNOX_READ"):
        os.environ.pop(k, None)
    os.environ.update(env_vars)
    for m in ("env", "fortnox"):
        sys.modules.pop(m, None)
    import fortnox
    fortnox.srv = None
    store = {}
    fortnox._get = lambda k, d="": store.get(k, d)
    fortnox._set = lambda **kv: store.update({k: ("" if v is None else str(v)) for k, v in kv.items()})
    fortnox._store = store
    return fortnox


class Resp(io.BytesIO):
    def __init__(self, status, obj):
        super().__init__(json.dumps(obj).encode()); self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake(fx, company):
    calls = []

    def _urlopen(req, timeout):
        calls.append((req.get_method(), req.full_url))
        if req.full_url.endswith("/companyinformation"):
            return Resp(200, {"CompanyInformation": company}) if company is not None else Resp(200, {})
        return Resp(201, {"Order": {"DocumentNumber": "1"}})
    fx._urlopen = _urlopen
    return calls


def post(fx, tok="Bearer A"):
    try:
        st, _ = fx._http("POST", fx.API_BASE + "/orders", headers={"Authorization": tok}, data=b"{}")
        return st
    except fx.FortnoxError as e:
        return str(e)


# 1. Testkopian mot övningsföretaget: skrivning går igenom, företaget kontrolleras en gång per nyckel
fx = load({"PS_ENV": "utveckling", "PS_FORTNOX_TEST": "1"})
calls = fake(fx, {"CompanyName": "Mattias Övningsföretag AB", "OrganizationNumber": "559999-0001"})
r1, r2 = post(fx), post(fx)
chk["övningsföretaget: order kan skrivas"] = r1 == 201 and r2 == 201
chk["företaget kontrolleras före första skrivningen, sedan sparat per nyckel"] = [c[1].rsplit("/", 1)[-1] for c in calls] == ["companyinformation", "orders", "orders"]
import env
chk["orderskrivningen räknas som påslagen i testkopian"] = fx.order_write_enabled() and env.info()["label"].endswith("Fortnox testföretag")

# 2. Kopplad till Petterssons riktiga Fortnox: stoppas
fx = load({"PS_ENV": "utveckling", "PS_FORTNOX_TEST": "1"})
calls = fake(fx, {"CompanyName": "Petterssons Charkuteri i Boden AB", "OrganizationNumber": "556508-1428"})
r = post(fx)
chk["Petterssons org.nr: skrivningen stoppas och ingen order skickas"] = isinstance(r, str) and "stoppades" in r and not any(c[1].endswith("/orders") for c in calls)
fx = load({"PS_ENV": "utveckling", "PS_FORTNOX_TEST": "1"})
calls = fake(fx, {"CompanyName": "Petterssons Charkuteri i Boden AB", "OrganizationNumber": "5565081428"})
chk["Petterssons org.nr utan bindestreck: stoppas också"] = isinstance(post(fx), str)
fx = load({"PS_ENV": "utveckling", "PS_FORTNOX_TEST": "1"})
calls = fake(fx, {"CompanyName": "PETTERSSONS CHARKUTERI i Boden", "OrganizationNumber": "111111-1111"})
chk["Petterssons namn med annat org.nr: stoppas"] = isinstance(post(fx), str)

# 3. Går inte att kontrollera: stoppas
fx = load({"PS_ENV": "utveckling", "PS_FORTNOX_TEST": "1"})
calls = fake(fx, None)
r = post(fx)
chk["företaget går inte att kontrollera: skrivningen stoppas"] = isinstance(r, str) and "kunde inte kontrolleras" in r and not any(c[1].endswith("/orders") for c in calls)

# 4. Ny nyckel kontrolleras på nytt
fx = load({"PS_ENV": "utveckling", "PS_FORTNOX_TEST": "1"})
calls = fake(fx, {"CompanyName": "Övning AB", "OrganizationNumber": "559999-0001"})
post(fx, "Bearer A")
fake_company = {"CompanyName": "Petterssons Charkuteri i Boden AB", "OrganizationNumber": "556508-1428"}
calls2 = fake(fx, fake_company)
chk["en ny åtkomstnyckel kontrolleras på nytt (byte till fel företag stoppas)"] = isinstance(post(fx, "Bearer B"), str)

# 5. Vanlig utvecklingsmiljö utan testföretag: oförändrat spärrad
fx = load({"PS_ENV": "utveckling"})
calls = fake(fx, {"CompanyName": "Övning AB", "OrganizationNumber": "559999-0001"})
r = post(fx)
chk["utvecklingsmiljö utan testföretag: inga Fortnox-anrop alls (som förut)"] = isinstance(r, str) and not calls and not fx.order_write_enabled()
fx = load({"PS_ENV": "utveckling", "PS_FORTNOX_READ": "1"})
calls = fake(fx, {})
chk["utvecklingsmiljö med bara läsning: skrivning fortsatt spärrad"] = "spärrad" in str(post(fx)) and not calls

# 5b. Mattias övningsföretag heter "ORDER - PETTERSSONS CHARKUTERI I BODEN AB": nekas tills just den databasen godkänts
fx = load({"PS_ENV": "utveckling", "PS_FORTNOX_TEST": "1"})
calls = fake(fx, {"CompanyName": "ORDER - PETTERSSONS CHARKUTERI I BODEN AB", "OrganizationNumber": "556508-1428", "DatabaseNumber": 2468013})
r = post(fx)
chk["övningsföretag med Petterssons namn: nekas först, sparas som förslag"] = isinstance(r, str) and "Godkänn som övningsföretag" in r and fx._store.get("test_db_candidate") == "2468013"
fx._store["test_db"] = fx._store.pop("test_db_candidate")
fx._guard["auth"] = None
chk["när just den databasen är godkänd går skrivningen igenom"] = post(fx) == 201
fx = load({"PS_ENV": "utveckling", "PS_FORTNOX_TEST": "1"})
fx._store["test_db"] = "1637804"
calls = fake(fx, {"CompanyName": "Petterssons Charkuteri i Boden AB", "OrganizationNumber": "556508-1428", "DatabaseNumber": 1637804})
r = post(fx)
chk["Petterssons riktiga databas (1637804) stoppas alltid – även om någon försökt godkänna den"] = isinstance(r, str) and "riktiga Fortnox" in r and not any(c[1].endswith("/orders") for c in calls)
fx = load({"PS_ENV": "utveckling", "PS_FORTNOX_TEST": "1"})
calls = fake(fx, {"CompanyName": "Annat AB", "OrganizationNumber": "559999-0001", "DatabaseNumber": 1637804})
chk["databas 1637804 stoppas oavsett namn och org.nr"] = isinstance(post(fx), str)

# 6. Produktion: testföretagsflaggan har ingen verkan
fx = load({"PS_ENV": "produktion", "PS_FORTNOX_TEST": "1"})
import env as env2
chk["produktion: PS_FORTNOX_TEST verkar inte (orderskrivningen styrs som förut av beslutet)"] = not env2.fortnox_test_company() and not fx.order_write_enabled()

# 7. Kopplingen: testkopian vägrar kopplas till Petterssons riktiga Fortnox
class Srv:
    store = {}
    def get_setting(self, k, d=""):
        return self.store.get(k, d)
    def now(self):
        return "2026-12-10 17:00:00"


def try_connect(company):
    fx = load({"PS_ENV": "utveckling", "PS_FORTNOX_TEST": "1"})
    fx.srv = Srv()
    saved = fx._store
    saved.update({"client_id": "cid", "client_secret": "sec", "scopes": "article companyinformation order"})
    def _urlopen(req, timeout):
        if req.full_url.endswith("/token"):
            return Resp(200, {"access_token": "x.e30.y", "refresh_token": "R", "expires_in": 3600})
        return Resp(200, {"CompanyInformation": company})
    fx._urlopen = _urlopen
    fx._states["S"] = (1, "http://localhost:9090/api/fortnox/callback", 9e18)
    ok, msg = fx.handle_callback({"code": "C", "state": "S"})
    return ok, msg, saved

ok1, msg1, saved1 = try_connect({"CompanyName": "Petterssons Charkuteri i Boden AB", "OrganizationNumber": "556508-1428"})
ok2, msg2, saved2 = try_connect({"CompanyName": "Mattias Övningsföretag AB", "OrganizationNumber": "559999-0001"})
chk["koppla testkopian till Petterssons riktiga Fortnox: nekas, ingen nyckel sparas"] = not ok1 and "övningsföretaget" in msg1 and "refresh_token" not in saved1
chk["koppla testkopian till övningsföretaget: går bra"] = ok2 and saved2.get("refresh_token") == "R"

ok = all(chk.values())
for k, v in chk.items():
    print(("✓ " if v else "✗ ") + k)
print(f"{sum(chk.values())}/{len(chk)} kontroller godkända")
sys.exit(0 if ok else 1)
