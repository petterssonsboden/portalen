# CHANGELOG – Petterssons 4.0

## 2026-12-04 (V1, del 3)
- **Min arbetsyta `/admin/my-workspace`** – din startsida under utvecklingen (kan väljas bort): nyckeltal, Sedan sist, testlista med instruktioner och resultatknappar (+ kommentar och skärmbild), beslutskort med alternativ/rekommendation/konsekvenser, utvecklingskontor (beställ, fel, förändring, ny testomgång, fråga; prioritetsordning; AI-kravförslag), moduler med progress, tidslinje, verklig utvecklingsstatus.
- **Inkorg till Claude:** allt du skriver i arbetsytan skrivs till `claude-inbox.md` i appens mapp.
- **Budgetverktyg `/admin/budget`:** automatiska förslag (Försiktig/Realistisk/Offensiv/Mål 50 Mkr 2028), versioner, godkänn/aktivera (bara med ditt godkännande), Excel, rullande prognos.
- **Moduladministration** (Utvecklingscentret → Moduler) och **notiser** (🔔 i sidhuvudet).
- **Vision:** 18 moduler inkl. Academy (personalutbildning), Label och Documents – VISION.md.
- Fritt val av säljare per kund, Excel import/export, kund- och kreditfakturor från Fortnox, "Testa behörigheterna".
- CLAUDE.md: självständigt utvecklingsläge, beslutskö, arbetsordning, sann status.

## 2026-12-04 (V1, del 2)
- **Sälj → Idag – "Det här bör du göra idag":** prioriterad arbetslista per säljare (egen lista via användarkoppling), förklarbart prioriteringsvärde 0–100 (värde/brådska/säkerhet), varför, vad som ska erbjudas, argument, uppskattat värde/mån, följ upp-datum, markera kontaktad (med anteckning) / skjut upp.
- **Sälj → Skärmar & mål:** skapa skärm + engångskod, byt profil, återkalla, ändringslogg; redigera skärmprofiler (vyer, ordning, sekunder, rotation, namn, animationer); budget per månad/säljare med fördelning efter säsong eller arbetsdagar och "förra året + %".
- **Ledningsdashboard `/admin/ledning`** (byggd av parallell agent): nyckeltal, prognos, portföljer, topp 20-listor, merförsäljningskalkylator med scenarier.
- **CLAUDE.md**, versionsplan V1–V4 och reviderade tidsuppskattningar i projektdashboarden.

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
