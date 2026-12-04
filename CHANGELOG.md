# CHANGELOG – Petterssons 4.0

## 2026-12-04
- **Projektuppföljning:** PROJECT_PLAN.md, ARCHITECTURE.md, PROGRESS.md, CHANGELOG.md, TEST_REPORT.md, project-status.json (genereras av devtools/build_status.py), projektdashboard `/admin/project-status` (bara admin).
- **Informationsskärmar (display.py, static/display.html):** skärmprofiler (mallar Säljkontoret, VD-kontoret), vyer försäljning live/säljteam/tillväxt/rekord/produkter/ledning, rotation, fast topprad, offline-läge som visar senast verifierade data, milstolpar med firande en gång, säker kiosk-koppling med engångskod och HttpOnly-cookie, återkallning, förhandsgranskning för admin, logg över ändringar.
- **Nyckeltalsmotor (kpi.py):** gemensamma definitioner för orderingång dag/vecka/månad/år/R12 mot förra året, kg med täckningsgrad, svenska helgdagar och arbetsdagar, budget per månad fördelad på arbetsdagar, prognos i tre scenarier, rekord, nya/återaktiverade kunder, nya artikelplaceringar.
- **Kundfördelning (crm.py, Sälj → Kunder):** säljarregister med alias, ansvarig/sekundär/ersättare med historik, distrikt/team, massfördelning med förhandsgranskning, CSV-import med matchning och manuell bekräftelse, export, klassificering (kedja/butikstyp/län) automatiskt + manuellt.
- Analyser (säljaranalys, trend per säljare) räknar på ansvarig säljare; Vår referens kopplas till säljare via alias (rabatter, korder).
- Nya behörigheter: crm_assign, mgmt_view, budget_admin, display_admin.
- Rabatter: jämförelse mot kundens prislista, aldrig mot lista A; klicka på artikel för orderrader; 🚫 dölj artikel/kund.
- Fortnox: prislistor (behörighet Pris), hela ordrar och kundkort sparas, automatisk fortsättning av orderhämtning, hämtning vid start, indikator för pågående hämtning.

## 2026-12-03
- Säljinsikter, trender, säljare/korder, kundersättningar, säsongsartiklar, dölj kund/artikel, emballage 600–610 undantag, rabatter m.m. (se README).
