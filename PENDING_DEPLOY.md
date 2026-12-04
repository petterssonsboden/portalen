# Väntar på installation i produktionen

Nattpassen listar här ändringar som är klara och testade i utvecklingsmappen men inte installerade hos Mattias.
Produktionen uppdateras bara när Mattias säger till.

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
