"""Miljö: produktion eller utveckling.

Befintliga installationer är PRODUKTION (standard) – inget ändras för dem.
Utvecklingsmiljö startas med  PS_ENV=utveckling  (se drift/starta_utveckling.bat) och ska ha en egen databas.

I utvecklingsmiljön gäller alltid:
- Inga skrivningar till Fortnox (ordrar m.m.) – spärrat i fortnox._http, kan inte slås av i appen.
- Inga Fortnox-anrop alls om inte PS_FORTNOX_READ=1 (läsning). Då används samma koppling, men bara GET.
- Ingen e-post till verkliga mottagare. Med PS_DEV_MAIL=adress skickas all e-post dit i stället, märkt [TEST].

Fortnox testföretag (PS_FORTNOX_TEST=1, bara tillsammans med utvecklingsmiljön – testkopian på servern):
- Portalen kopplas till ett ANNAT företag i Fortnox (Mattias övningsföretag) och får både läsa och skriva där,
  så att orderskrivningen kan provas på riktigt.
- Före varje skrivning kontrolleras vilket företag kopplingen gäller. Är det Petterssons Charkuteri i Boden AB
  (org.nr 556508-1428) – eller går det inte att kontrollera – stoppas skrivningen.
"""
import os

BASE = os.path.dirname(os.path.abspath(__file__))


def _read():
    v = (os.environ.get("PS_ENV") or "").strip().lower()
    if not v:
        try:
            with open(os.path.join(BASE, "miljo.txt"), encoding="utf-8") as f:
                v = f.read().strip().lower()
        except OSError:
            v = ""
    return "utveckling" if v in ("utveckling", "dev", "development", "test") else "produktion"


NAME = _read()


def is_dev():
    return NAME == "utveckling"


FORBIDDEN_ORGNR = {"5565081428"}          # Petterssons Charkuteri i Boden AB – testkopian får aldrig skriva dit
FORBIDDEN_NAME = "petterssons charkuteri"
FORBIDDEN_DB = {"1637804"}                # Petterssons riktiga Fortnox-databas (fx_tenant_id i produktionen 2026-12-11) – aldrig, inte ens godkänd


def fortnox_test_company():
    return is_dev() and os.environ.get("PS_FORTNOX_TEST") == "1"


def fortnox_read_allowed():
    return not is_dev() or os.environ.get("PS_FORTNOX_READ") == "1" or fortnox_test_company()


def fortnox_write_allowed():
    return not is_dev() or fortnox_test_company()


def dev_mail_to():
    return (os.environ.get("PS_DEV_MAIL") or "").strip()


def info():
    return {"env": NAME, "label": ("Utvecklingsmiljö – Fortnox testföretag" if fortnox_test_company() else "Utvecklingsmiljö") if is_dev() else "Produktion",
            "fortnox_test_company": fortnox_test_company(), "fortnox_read": fortnox_read_allowed(),
            "fortnox_write": fortnox_write_allowed(), "mail": "omdirigeras till " + dev_mail_to() if is_dev() and dev_mail_to() else ("spärrad" if is_dev() else "normal")}
