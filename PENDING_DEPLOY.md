# Väntar på installation i produktionen

Nattpassen listar här ändringar som är klara och testade i utvecklingsmappen men inte installerade hos Mattias.
Produktionen uppdateras bara när Mattias säger till.

## Väntar på installation

### Lager – ändringsförslag på artiklar (2026-12-04 13:25, Mattias i chatten)
- **Vad:** Personalen föreslår nytt namn, art.nr, leverantör eller plats i artikelns saldoruta. Den som har "Administrera lagret" godkänner (hela eller delar) eller avslår. Filter "Ändringsförslag", notis, logg på artikeln.
- **Filer:** `itemprop.py` (ny), `server.py`, `static/index.html`, `devtools/run_tests.py`, `devtools/tests/test_itemprop.py` (+ `CHANGELOG.md`).
- **Databas:** ny tabell `item_proposals` skapas vid start. Inget befintligt ändras.
- **Test:** `run_tests.py` 19/19 grönt. test_itemprop.py 20 kontroller + skärmbilder.

## Installerat 2026-12-04 13:15 (på Mattias begäran)

### Ringlista – lönsamhetssignal utan belopp (nattpass 2026-12-04 12:10)
- **Vad:** Förslagen i samtalet (ringlistans panel) får grön/gul/röd markering: grön = når målmarginalen, gul = under målet, röd = säljs under kalkylerad kostnad. Bara nivån skickas till webbläsaren – aldrig kostnad, marginal eller belopp. Lönsamma förslag sorteras först. Lönsamhet → Inställningar förklarar att målet styr färgen.
- **Varför:** Mattias beslut d-profit-access = "Säljare får en signal utan belopp i ringlistan".
- **Filer:** `profit.py` (ny `seller_signals`, cache 10 min, töms när målet sparas), `ringlista.py` (`offers`), `static/ringlista.html`, `static/profit.html`, `devtools/tests/test_profit.py` (+ status: `features.json`, `devtools/build_status.py`, `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring.
- **Test:** `run_tests.py` 17/17 grönt med Aktuell_Ringlista.xlsx. test_profit.py: utan mål bara röd, mål 35 % ger grön/gul/röd rätt, inga belopp i ringlistans svar. Skärmbild av samtalspanelen kontrollerad.

### Behörighetsöversikt och smalare ringlistebehörigheter (2026-12-04, Mattias i chatten)
- **Vad:** Tabellen Behörighetsöversikt under Användare (alla behörigheter × grupper, kryssa direkt). Nya behörigheter: `calls_profiles` (ändra kundprofiler), `calls_delivery` (leveransformer, orderstopp, kalender), `calls_import` (Excel-import), `quality_admin` (Kvalitet). `calls_admin` ger automatiskt de tre ringlistebehörigheterna – befintliga grupper fungerar som förut. 403-fel säger vilken behörighet som saknas och var den sätts. Ringlistan visar låst läge och stänger av Spara när behörighet saknas.
- **Varför:** Mattias: "lägg in så allt är enkelt att sätta behörigheter på" (en säljare fick 403 fyra gånger på Spara i Kundadministration 11:47).
- **Filer:** `server.py`, `ringlista.py`, `delivery.py`, `quality.py`, `static/index.html`, `static/ringlista.html`, `devtools/run_tests.py`, `devtools/tests/test_permissions.py` (+ status: `features.json`, `devtools/build_status.py`, `CHANGELOG.md`, `ARCHITECTURE.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring (behörigheterna sparas i befintliga grupper).
- **Efter installation:** ingen grupp får de nya behörigheterna automatiskt utom via *Ringlista: administratör*. Kryssa i *Ringlista: ändra kundprofiler* för Sälj om säljarna ska få ändra profiler.
- **Test:** `run_tests.py` 18/18 grönt. test_permissions.py: 403 med tydligt besked, låst läge i UI, kryss i översikten gäller direkt, administratör ger de smala, Kvalitet kan ges. Skärmbilder av översikten och låst profil kontrollerade.

## Installerat 2026-12-04 11:05 (på Mattias begäran)

### Ringlista – Excel-färgernas betydelse (arbetspass 2026-12-04)
- **Vad:** Färgerna i Excel-ringlistan tolkas: blå = annan person ringer, gul = inget svar, orange = ring imorgon, röd text = pallista (intern order). Märken på kunden, färgfilter under Kundadministration, sammanställning vid import. Röd text med telefonnummer markeras för kontroll i stället för att bli intern.
- **Varför:** Mattias svar på beslutet d-rl-colors.
- **Filer:** `ringlista.py`, `static/ringlista.html` (+ status: `features.json`, `devtools/build_status.py`, `CHANGELOG.md`, `project-status.json`, `PROGRESS.md`).
- **Databas:** ingen ändring. Färgen finns redan sparad på varje profil sedan importen – betydelsen räknas fram vid visning, så befintliga kunder får märkena direkt utan ny import.
- **Test:** `run_tests.py` 17/17 grönt med Aktuell_Ringlista.xlsx (35 blå, 19 gula, 1 orange, 8 röd text varav 7 interna).

### Testverktyg (ingen påverkan på appen)
- **Filer:** `devtools/run_tests.py`, `devtools/tests/test_workspace.py`, `devtools/tests/test_ringlista.py`.
- **Vad:** testerna går att köra i utvecklingsmappen (miljo.txt = utveckling) + nya ringlistetester för färgerna.
