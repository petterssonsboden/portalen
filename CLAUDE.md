# CLAUDE.md – Petterssons 4.0 (Lagersaldo)

Läs först: `PROJECT_PLAN.md` (mål, affärsregler, faser), `PROGRESS.md` / `project-status.json` (status), `ARCHITECTURE.md` (beslut).
Svara användaren (Mattias, VD) på svenska, kort. Han vill fungerande, testade leveranser – inte långa förklaringar.

## Stack
- Python 3 stdlib-server (`server.py`), SQLite `lager.db` (WAL, global `db_lock`), vanilla JS SPA (`static/index.html` + modulfiler). Inga npm/pip-beroenden i drift.
- Moduler: `fortnox.py`, `recipes.py`, `skylt.py`, `salj.py`, `insikter.py` (analys/AI), `crm.py` (kundfördelning), `kpi.py` (nyckeltal/budget – ALLA siffror härifrån), `display.py` (skärmar), `mgmt.py` (ledning).
- Ny modul: `init(server_module, conn)` + `ROUTES = [(metod, regex, fn(h, u, *args), behörighet)]`, registrera i `server.py` (import, init i `init_db`, `+ modul.ROUTES`). Behörighet `None` = publik (bara skärmar/beställlänkar), `"any"` = inloggad.
- Skrivande anrop kräver header `X-Requested-With: lagerapp` (CSRF).

## Regler (får inte brytas)
- **Inga riktiga ordrar till Fortnox** utan uttryckligt godkännande. Ingen serverflytt, DNS, öppna portar eller extern publicering utan godkännande.
- **Inga destruktiva migreringar** (DROP/DELETE av data) utan godkännande – bara additiva `CREATE TABLE IF NOT EXISTS`/`ALTER TABLE ADD COLUMN`.
- Hemligheter (Fortnox, Anthropic, SMTP, Celsiview) skrivs bara in i appen, lagras på servern, returneras aldrig av API:t, aldrig i chatten.
- Siffror räknas i Python/SQL. AI bara för text/resonemang, får sammanställd data, aldrig skrivrätt.
- Kundansvar (crm) ≠ registrerare (Vår referens) ≠ kanal. Okänt visas som okänt – hitta inte på.
- Räknas inte i statistik: 0-kronorsrader, kundersättningar (artikel Kunders), korder-raden, emballage 600–610, dolda artiklar/kunder (`insikter.excluder`).

## Arbetssätt
1. Läs status → välj nästa uppgift i `devtools/build_status.py` (versioner V1–V4).
2. Bygg → testa i en kopia: `cp -r lagerapp /tmp/r && rm -f /tmp/r/lager.db*`, starta `python3 server.py --port 8099`, kör `python3 /home/claude/tools/apitest.py <lösen>` (sätter admin-lösen Admin12345) → egna tester/Playwright-skärmbilder. Kopiera alltid `lager.db*` (inkl. -wal) om en testdatabas återanvänds.
3. Uppdatera status i `devtools/build_status.py` + `devtools/session.json` (+ uppmätt tid), kör `python3 devtools/build_status.py`, skriv CHANGELOG.md + TEST_REPORT.md, commit (med attribution-raderna), zip: `zip -qr Lagersaldo.zip lagerapp -x 'lagerapp/lager.db*' 'lagerapp/__pycache__/*' 'lagerapp/fortnox_filer/*' 'lagerapp/backup*'`.
4. Status får bara bli "Färdigtestad" när ett test faktiskt körts.

## Permanenta instruktioner (från Mattias)
- **Register:** Varje ny funktion, sida, dashboard, informationsskärm eller testvy som utvecklas ska registreras i utvecklingscentret (`features.json`: id, namn, kategori, url eller null om planerad, beskrivning, status planned/dev/ready/tested/blocked, behörighet, kopplade uppgifts-id i build_status.py, data real/test, affects_production, published, known_issues) och i projektplanen. Uppdatera status och testresultat efter varje genomfört utvecklingsmoment. Skapa inga länkar till sidor som inte finns.
- **Design:** Hela plattformen följer informationsskärmarnas design (godkänd av Mattias – ändra inte display.html i onödan). Använd det gemensamma designsystemet `static/ps-ui.css` (tokens `--ps-*`, komponenter `.ps-card`, `.ps-lbl`, `.ps-big`, `.ps-bar`, `.ps-pill grey|blue|yellow|green|red`, `.ps-btn`, `.ps-chip`, `.ps-tbl`, `.ps-dlg`). Mörk bakgrund #101722, kort #1C2736, positivt #55DC96, neutralt/diagram #5E9FE8, sekundärtext #A6B5C8, rundade kort, stora tydliga nyckeltal, progressindikatorer, diskreta animationer. Skärmar = avståndsläsbara; arbetsvyer = tätare och effektiva för mycket information, responsiva (dator/surfplatta/mobil), god kontrast. Nya sidor byggs direkt i designsystemet; befintliga ljusa vyer i appen görs om successivt när de ändå byggs om – stoppa inte viktig funktionsutveckling för en total omdesign.
- **Återkoppling:** Mattias återkoppling ligger i tabellen dev_feedback på hans dator; han exporterar den från /admin/development (.md) och klistrar in – läs den först och åtgärda.

## Kodstil
- Svenska i UI, kommentarer och felmeddelanden. Korta funktioner, inga nya beroenden utan skäl.
- Frontend: helpers `$`, `$$`, `api()`, `esc()`, `toast()`, `can()` i index.html. Ny vy = knapp i `#tabs` (data-view, data-mod, data-perm) + `<div id="view-x">` + listan i `showView` + `window.openX`.
- Skärmar/ledning/projektstatus: fristående mörka sidor (#101722, #1C2736, #55DC96, #5E9FE8, #A6B5C8).
