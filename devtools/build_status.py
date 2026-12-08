"""Bygger project-status.json + PROGRESS.md från uppgiftslistan nedan.
Kör: python devtools/build_status.py   (efter varje arbetsmoment; uppdatera status/tester här först)

Status: not_started, in_progress, implemented, testing, tested, blocked, needs_approval
Vikt = uppskattad arbetsinsats i dagar (1 = ca en arbetsdag). Färdiggrad räknas viktat:
  implementerad-grad: tested=1, testing=.9, implemented=.8, in_progress=.35
  testad-grad: bara tested räknas.
"""
import json, os, subprocess, datetime

T = lambda id, title, w, st, note="", test="": {"id": id, "title": title, "weight": w, "status": st, "note": note, "test": test}
MODULES = [
 ("b2b", "Befintligt B2B-system", [
   T("b2b-scan", "Genomgång av b2b.petterssonscharkuteri.se (utifrån, inloggad)", 1, "tested", "2026-12-03, bara UI – ingen kod", "manuell genomgång dokumenterad i ARCHITECTURE.md"),
   T("b2b-code", "Kartlägg B2B-funktioner från tidigare genomgång (källkod finns inte – används som referens)", 1, "tested", "Beslut 2026-12-04: bygg motsvarande funktioner i nya systemet"),
   T("b2b-channel", "Identifiera orderkanal/registrerare för B2B-ordrar", 2, "not_started", "Läses ur Fortnox-ordrarnas fält (t.ex. Vår referens/kommentar) när V3 startar"),
   T("b2b-migrate", "Plan för successiv migrering (kampanjer, kundportal)", 2, "not_started"),
 ]),
 ("fortnox", "Fortnoxintegration", [
   T("fx-auth", "OAuth service-konto, token, rate limit, paginering, återförsök", 2, "tested", "", "apitest + mock_fortnox"),
   T("fx-articles", "Artiklar, kunder, leverantörsfakturor, kontoplan", 2, "tested", "", "apitest + mock"),
   T("fx-orders", "Kundordrar inkl. rader, pris, Vår referens, hela ordern (raw)", 2, "tested", "", "unit-test fake API 2026-12-04"),
   T("fx-custdetail", "Hela kundkortet (prislista m.m.)", 1, "tested", "", "unit-test fake API"),
   T("fx-prices", "Prislistor och priser", 1, "testing", "Kräver behörigheten Pris i Fortnox", "unit-test fake API; ej mot riktig Fortnox"),
   T("fx-autocontinue", "Automatisk fortsättning av orderhämtning + hämtning vid start", 1, "tested", "", "unit-test continue_orders"),
   T("fx-invoices", "Kundfakturor + krediteringar (fakturerad nettoförsäljning)", 3, "testing", "Synk + analys byggd; behörigheten Faktura tillagd av Mattias – verifieras vid hans nästa hämtning", "unit-test fake API"),
   T("fx-write", "Skrivning av ordrar till Fortnox (idempotent, avstämning)", 4, "needs_approval", "Väntar på ditt beslut om testmetod (beslutskön)"),
 ]),
 ("fxdown", "Arbeta vidare när Fortnox är nere", [
   T("fd-warn", "Tydlig varning i Portalen och på skärmarna när Fortnox inte nås (sedan när, hur gamla siffrorna är)", 1, "tested", "Nattpass 2026-12-08 – installerat 2026-12-08 07:30. Röd remsa på alla sidor med statusraden, statusrad 1–2 röda, röd remsa på skärmarna", "test_fortnox_down.py 35/35, run_tests.py 41/41"),
   T("fd-queue", "Orderkö: order sparas i Portalen under avbrott och skickas till Fortnox när det svarar igen, utan dubbletter", 4, "needs_approval", "Kräver godkännande att skriva order till Fortnox och test mot Fortnox testbolag. Byggs ihop med kampanjbeställningen"),
   T("fd-pick", "Plocklista och följesedel från Portalens egen kopia, utan Fortnox", 2, "tested", "Nattpass 2026-12-08 03:40 – installerat 2026-12-08 07:30. /plocklista per avgångsdag och leveranssätt, summa per artikel, utskrift; följesedeln fanns redan (kampanjorder.slip)", "test_plock.py 29/29, run_tests.py 42/42"),
   T("fd-label", "Etiketter från Portalen (ZT231, 90x65 backetikett), oberoende av Fortnox", 2, "blocked", "Väntar på beslut d-label: skrivarens IP-adress och dagens etikett som förlaga"),
   T("fd-reconcile", "Avstämning efter avbrott: vad som skickades i kapp och vad som ska ses över för hand", 1, "tested", "Nattpass 2026-12-08 06:45 – installerat 2026-12-08 07:30. Plocklistan som visades under avbrottet jämförs med Fortnox efteråt (ny, ändrad, makulerad, flyttad). 'Skickat i kapp' kommer med orderkön (fd-queue, kräver godkännande)", "test_plock.py 49/49, run_tests.py 42/42"),
 ]),
 ("db", "Databas och arkitektur", [
   T("db-sqlite", "SQLite med WAL, migreringar vid start (additiva)", 1, "tested", "", "apitest"),
   T("db-docs", "Central dokumentation (PROJECT_PLAN, ARCHITECTURE, PROGRESS …)", 1, "tested"),
   T("db-migr", "Versionsnumrerade, reversibla migreringar", 2, "not_started"),
 ]),
 ("customers", "Kundregister", [
   T("cu-list", "Kundlista från Fortnox + kunder som bara finns på ordrar", 1, "tested", "", "crmtest 2026-12-04"),
   T("cu-class", "Klassificering: auto-förslag (kedja/butikstyp/län) + manuell", 2, "tested", "", "crmtest: 7 kundtyper rätt"),
   T("cu-segment", "Segment (storkund, tillväxt, risk …) automatiskt beräknade", 2, "not_started"),
 ]),
 ("assign", "Säljarfördelning", [
   T("as-sellers", "Säljarregister med alias för Fortnox Vår referens", 1, "tested", "", "crmtest"),
   T("as-assign", "Primär/sekundär/ersättare, distrikt, team, historik", 2, "tested", "", "crmtest: tilldela, flytta, historik"),
   T("as-bulk", "Massfördelning med förhandsgranskning, filter, otilldelade", 2, "tested", "", "crmtest UI"),
   T("as-import", "Import Excel/CSV med matchning (kundnr/orgnr/namn) + manuell bekräftelse, export Excel", 2, "tested", "", "Excel export→import rundtur 2026-12-04"),
   T("as-free", "Fritt val av ansvarig säljare per kund + skapa säljare direkt i listan", 1, "tested", "", "UI-test: välj Anna, + Ny säljare Lisa"),
   T("as-analysis", "Analyser räknar på ansvarig säljare (Vår referens som reserv)", 1, "tested", "", "crmtest trend owner/ref"),
   T("as-ai", "AI-förslag på kundfördelning", 2, "not_started"),
 ]),
 ("crm", "CRM", [
   T("crm-card", "Intelligent kundkort (säljinsikter-kort finns)", 3, "implemented", "Kundkort med köp, slutat köpa, förslag, AI-analys finns; kontakter/anteckningar saknas"),
   T("crm-activities", "Aktiviteter: samtal, besök, anteckningar, uppföljning, påminnelser", 4, "not_started"),
   T("crm-opps", "Försäljningsmöjligheter med status och ansvarig", 3, "not_started"),
   T("crm-visits", "Kundbesöksplanering och säljrutter", 3, "not_started"),
 ]),
 ("stats", "Försäljningsstatistik", [
   T("st-insights", "Säljinsikter: slutat köpa, säsong, tappade, dags att beställa, merförsäljning", 3, "tested", "", "apitest + skärmbilder"),
   T("st-trends", "Trender per kund och säljare (90 d/30 d, mot förra året)", 2, "tested"),
   T("st-discounts", "Rabatt mot kundens prislista, per säljare/kund/artikel", 2, "testing", "Väntar på prislistor från riktig Fortnox"),
   T("st-comp", "Kundersättningar och korder per säljare", 2, "tested"),
   T("st-kpi", "Gemensam nyckeltalsmotor (dag/vecka/månad/år/R12 mot förra året)", 2, "tested", "", "disptest 2026-12-04"),
   T("st-kg", "Kg per artikel (vikter) med täckningsgrad", 1, "implemented", "Vikt från Fortnox/lager; mappning för kartong/kolli saknas"),
   T("st-unitmap", "Administrerbar enhetsmappning (st/förp/kartong/kg)", 2, "not_started"),
 ]),
 ("mgmt", "Ledningsdashboard", [
   T("mg-screen", "Privat ledningsskärm (R12, prognos, tapp, portföljer)", 2, "tested", "", "disptest preview=2"),
   T("mg-dash", "Ledningsdashboard i appen (topp 20-listor, kanaler, potential)", 4, "tested", "", "test_mgmt.py + skärmbild"),
   T("mg-calc", "Merförsäljningskalkylator med scenarier", 2, "tested", "", "test_mgmt.py: förslag från verklig data"),
 ]),
 ("sellerdash", "Säljardashboard", [
   T("sd-analysis", "Säljaranalys: kundstock, tappar, artiklar, ringlista", 2, "tested"),
   T("sd-today", "'Det här bör du göra idag' – prioriterad arbetslista", 3, "tested", "", "arbetslista: egen säljare via användarkoppling, markera kontaktad döljer"),
   T("sd-personal", "Personlig dashboard per inloggad säljare", 3, "not_started"),
 ]),
 ("ai", "AI-säljcoach", [
   T("ai-calls", "Anthropic-integration (nyckel på servern, modellval)", 1, "tested"),
   T("ai-coach-seller", "AI: vad kan säljaren göra bättre", 1, "implemented", "Ej testad mot riktig AI-nyckel"),
   T("ai-chat", "Chatt med kontrollerade datafunktioner", 4, "not_started"),
   T("ai-prep", "Förbered besök/samtal, skapa erbjudande", 2, "not_started"),
   T("ai-log", "Loggning av AI-anrop, tokens, kostnadsgränser, versionerade instruktioner", 2, "not_started"),
 ]),
 ("upsell", "Merförsäljningsanalys", [
   T("up-cf", "Artikelbaserad likhet med sortimentsregler", 2, "tested"),
   T("up-peer", "Jämförelse med likvärdiga kunder (median/percentiler per butikstyp)", 3, "not_started"),
   T("up-matrix", "Interaktiv sortimentsmatris", 3, "not_started"),
   T("up-measure", "Mätning av realiserad merförsäljning mot baslinje", 3, "not_started"),
 ]),
 ("watch", "Orderbevakning", [
   T("ow-due", "Dags att beställa (eget intervall)", 1, "tested"),
   T("ow-expected", "Förväntad nästa order idag/imorgon/vecka, saknade vanliga artiklar, liten order", 3, "not_started"),
 ]),
 ("risk", "Kundriskanalys", [
   T("rk-lists", "Slutat beställa / minskar (listor)", 1, "tested"),
   T("rk-score", "Förklarbart riskvärde 0–100 och prioritering", 2, "not_started"),
 ]),
 ("order", "Orderregistrering till Fortnox", [
   T("or-ui", "Ordergränssnitt, snabborder, kopiera order, utkast", 5, "not_started"),
   T("or-upsell", "AI föreslår merförsäljning i ordern", 2, "not_started"),
   T("or-transfer", "Validering + idempotent överföring + avstämning", 3, "needs_approval", "Väntar på ditt beslut om testmetod (beslutskön)"),
 ]),
 ("campaign", "Kampanjhantering", [
   T("ca-model", "Kampanjer (period, artiklar, priser, berättigade kunder, mål)", 4, "not_started", "Vänta på B2B-granskning"),
   T("ca-follow", "Kampanjuppföljning och AI-kampanjplanerare", 3, "not_started"),
 ]),
 ("clip", "Klippförsäljning", [
   T("cl-offers", "Erbjudanden via e-post med beställknapp (överskott/bäst före)", 2, "tested"),
   T("cl-reserve", "Klipp med reservation, utgång, ingen överförsäljning", 3, "not_started"),
   T("cl-target", "AI-riktad klippförsäljning (vilka kunder)", 2, "not_started"),
 ]),
 ("portal", "Extern kundportal", [
   T("po-auth", "Kundinloggning, flera användare per kund", 4, "not_started"),
   T("po-shop", "Sortiment, kundpriser, varukorg, beställning, historik", 6, "not_started"),
   T("po-preview", "Förhandsgranska portalen som vald kund", 1, "not_started"),
 ]),
 ("display", "Informationsskärmar och kiosk-PC", [
   T("ds-platform", "Skärmprofiler, vyer, rotation, förhandsgranskning", 2, "tested", "", "disptest 2026-12-04"),
   T("ds-pair", "Säker koppling med engångskod, HttpOnly-enhetsnyckel, återkallning", 2, "tested", "", "disptest: fel kod, återanvänd kod, återkallning, ingen adminåtkomst"),
   T("ds-views", "Vyer: försäljning live, team, tillväxt, rekord, produkter, ledning", 3, "tested", "", "skärmbilder 1366/1920/3840"),
   T("ds-milestones", "Milstolpar/rekord, firande en gång", 1, "tested"),
   T("ds-admin", "Admin: skärmar & profiler i appen", 2, "tested", "", "UI: ny skärm + kod, profiler, återkalla (2026-12-04)"),
   T("ds-campaign", "Kampanjvy", 1, "blocked", "Kräver kampanjmodulen (V3)"),
   T("ds-builder", "Dashboardbyggare (block, storlek, tema)", 4, "not_started"),
   T("ds-kiosk-doc", "Dokumentation kiosk-PC (Windows)", 1, "implemented"),
 ]),
 ("budget", "Budget och prognoser", [
   T("bu-model", "Budget per månad/säljare, fördelning på arbetsdagar och helgdagar", 2, "tested", "", "test_budget: månader summerar exakt, säsongsfördelning"),
   T("bu-auto", "Automatiskt budgetförslag: Försiktig/Realistisk/Offensiv + målscenario 50 Mkr 2028, engångsfakturor exkluderas", 3, "tested", "", "test_budget 43/43"),
   T("bu-versions", "Budgetversioner utkast→godkänd→aktiv (endast med ditt godkännande), logg, Excel-export", 2, "tested", "", "test_budget: utkast kan ej aktiveras, bekräftelse krävs"),
   T("bu-split", "Fördelning per säljare, produktgrupp och län (summerar till total)", 2, "tested", "", "test_budget"),
   T("bu-ui", "Budgetredigering med säsongsförslag + CSV-import", 2, "tested", "", "UI: fördela årsbelopp, spara, 12 månader i DB"),
   T("bu-forecast", "Rullande prognos 12 mån mot beslutad budget", 1, "tested", "", "test_budget"),
   T("bu-uncat", "Okategoriserade kunder i budgetanalysen (Okänt län, Övriga Sverige, saknar kedja) + BK/PK/LK = kommun + länkar Budget/Ledning i appen", 1, "tested", "", "test_budget 53/53 (återkoppling [7]/[8], installerat 2026-12-07 08:55)"),
   T("bu-season", "Säsongsprodukter (Marinera* v10–v34) jämförs bara under säsong", 1, "needs_approval", "Beslut d-seasonal-marinera: var regeln ska gälla"),
   T("bu-growth", "Total tillväxtpotential", 3, "not_started"),
 ]),
 ("ringlista", "Ringlista, defektering och leveransplanering", [
   T("rl-import", "Import av Excel-ringlistan (alla kolumner, färger, överstrykningar, original sparas) + kundmatchning med manuellt val", 3, "tested", "", "riktig fil: 236 rader → 233 profiler, dubblett hoppas över, ingen dubbelimport"),
   T("rl-roles", "Separata roller: kundansvarig, ordinarie/tillfällig defekteringsansvarig, utförare, registrerare", 1, "tested"),
   T("rl-admin", "Kundadministration: lägg till från Fortnox, ändra allt, kopiera upplägg, pausa, massändring, ta bort ur listan, historik", 3, "tested"),
   T("rl-day", "Dynamisk daglig lista med fack, prioritet med förklaring, gemensam kö, reservation, ta nästa, överlämning", 3, "tested"),
   T("rl-contact", "Kontaktregistrering, återuppringning med snabbval och varning mot orderstopp, kortkommandon", 2, "tested"),
   T("rl-fortnox", "Orderkontroll mot Fortnox per leverans (flera ordrar, makulerade, osäkert datum markeras) + normalt mönster", 2, "tested"),
   T("rl-collab", "Uppföljningar till kundansvarig (notis) och instruktioner till defekteringen", 2, "tested"),
   T("rl-time", "Ringtidsanalys med underlag och tillförlitlighet (förslag godkänns)", 2, "implemented", "behöver verkliga kontakter att analysera"),
   T("rl-ai", "Max 3 förslag i samtalet + AI-förberedelse inför samtal med underlag (inga kontaktuppgifter till AI)", 2, "implemented", "testat utan AI-nyckel; AI-svaret verifieras hos er"),
   T("rl-weekopt", "Veckooptimering: arbetsbelastning, beställer-själv, metod, ordermallskandidater", 2, "implemented"),
   T("rl-colors", "Excel-färgernas betydelse vid import (blå = annan ringer, gul = inget svar, orange = ring imorgon, röd text = pallista) + filter", 0.5, "tested", "beslut d-rl-colors", "run_tests 17/17 med er Excel-fil"),
   T("dl-forms", "Register över leveransformer och terminaler (inget hårdkodat)", 1, "tested"),
   T("dl-stops", "Veckomatris med stopptider per leveransform, utleveransdag och typ + extra stopp", 2, "tested"),
   T("dl-profiles", "Kundspecifika leveransprofiler med undantag och källa per tid", 2, "tested"),
   T("dl-next", "Beräkning av nästa leverans, orderstopp, ring-senast och risk (kod, inte AI)", 2, "tested"),
   T("dl-bulk", "Ändra flera leveransformer samtidigt: översikt, utleveransdagar/ledtid/stopptid på valda former, kopiera stopptider, hopfällda kort", 0.5, "tested", "återkoppling [5]", "test_leverans_bulk 21/21, run_tests 22/22"),
   T("dl-calendar", "Leveranskalender: helgdagar, stängt, flyttad/extra utleverans – godkänns innan den gäller", 2, "tested"),
   T("ds-defekt", "Skärm Defektering & orderstopp med nedräkning, meddelanden, ljud (av som standard)", 2, "tested"),
 ]),
 ("efficiency", "Effektivisering (förslag 2026-12-04)", [
   T("ef-control", "Kontrollcenter – ordrar att kontrollera, ringlistan, uppföljningar, viktiga notiser, lönsamhet, systemstatus", 4, "tested", "", "test_control.py 2026-12-04"),
   T("ef-missing", "Bevakning av uteblivna beställningar före orderstopp", 1, "implemented", "finns i ringlistan (risk/redan beställt)"),
   T("ef-anomaly", "Avvikelsekontroll av inkommande ordrar (mängd, pris, ny artikel, brukar ingå, dubbel leverans, ordervärde, leveransdag)", 3, "tested", "", "test_control.py; verifieras mot riktiga ordrar"),
   T("ef-absence", "Semesterersättare och överlämning", 1, "implemented", "tillfällig ansvarig + massändring i ringlistan"),
   T("ef-campaign", "Kampanjbevakning → uppgifter till kundansvarig", 3, "not_started"),
   T("ef-forecast", "Orderprognoser per artikel/kund/leveransdag", 5, "not_started"),
   T("ef-mail", "Ordermejl → orderutkast med godkännande", 6, "not_started"),
   T("ef-phone", "Telefonintegration (klickbara nummer klara)", 2, "in_progress"),
   T("ef-complaints", "Reklamationsregister", 3, "not_started"),
   T("ef-profit", "Lönsamhet per kund och leverans", 4, "in_progress", "steg 1 i Lönsamhet; frakt/leverans väntar på underlag"),
   T("ef-custcal", "Kundkalender (semestrar, stängt)", 2, "not_started"),
   T("ef-voice", "Röstanteckningar → strukturerade anteckningar", 3, "not_started"),
   T("ef-benefit", "Nyttodashboard (uppmätt vs uppskattat)", 3, "not_started"),
 ]),
 ("profit", "Lönsamhet (Profit Intelligence)", [
   T("pf-core", "Kalkylerad bruttovinst per artikel och kund ur fakturor + receptkalkyl/lagerpris/Fortnox inköpspris, täckning, underlagsinventering", 2, "tested", "", "test_profit.py 2026-12-04"),
   T("pf-opps", "Möjligheter: prisspridning mellan kunder, under målmarginal, kostnad stigit mer än pris – utan dubbelräkning", 1, "tested", "", "test_profit.py"),
   T("pf-list", "Förbättringslista med ansvarig, status, uppföljning (notis) och verkligt utfall", 1, "tested", "", "test_profit.py"),
   T("pf-sim", "Simulator: pris, volym, råvara, förpackning, utbyte, svinn, övervikt, mix, omsättningsmål – tre scenarier", 1, "tested", "", "test_profit.py"),
   T("pf-ai", "AI-frågor på verifierade beräkningar (underlaget visas)", 0.5, "implemented", "AI-svaret verifieras hos er"),
   T("pf-explain", "Förklaringar i appen: varifrån bruttomarginalen kommer (Lönsamhet), vad Kontrollcentret är till för, och avstämning av fakturerad försäljning (ny sida /admin/forsaljning)", 0.5, "tested", "återkoppling [11]/[10]/[9]", "test_profit + test_control, run_tests 22/22"),
   T("pf-books", "Redovisad bruttovinst ur bokföringen (SIE 2) + avstämning mot fakturor och kalkyl + lagersignal", 4, "tested", "", "test_profit.py med påhittad SIE; Fortnox-anropet verifieras hos er"),
   T("pf-budget", "Bruttovinstbudget och avvikelseanalys (volym/pris/mix/råvara/rabatt)", 5, "not_started"),
   T("pf-campaign", "Kampanjanalys och break-even-volym", 3, "not_started"),
   T("pf-custfull", "Kundlönsamhet med frakt, orderhantering och reklamationer", 3, "not_started", "väntar på d-profit-costdata"),
   T("pf-upsell", "Lönsam merförsäljning i ringlistan (signal utan belopp)", 1, "tested", "", "test_profit.py (4 kontroller) + skärmbild ringlistan 2026-12-04 nattpass"),
   T("pf-prod", "Batch-, maskin-, övervikts- och svinnanalys", 8, "not_started", "kräver Production och vågdata"),
 ]),
 ("quality", "Kvalitet (HACCP)", [
   T("q-inventory", "Inventering och granskning av HACCP-pärmen 2021 (dokumentregister, produktbeskrivningar, planer, CCP, dubbletter, granskningspunkter)", 3, "tested", "", "180/180 dokument lästa"),
   T("q-docreg", "Dokumentregister med versioner, status och godkännande", 4, "not_started"),
   T("q-plans", "Digitala HACCP-planer och faroanalyser (förslag → godkännande)", 6, "not_started"),
   T("q-controls", "Kontrolluppgifter från plan + produktion, registrering på mobil", 8, "not_started"),
 ]),
 ("platform", "Plattform och utvecklingskontor", [
   T("pl-status", "Statusrad 1–5 på alla sidor (Fortnox, hämtning, fakturor, säkerhetskopia, larm)", 0.5, "tested", "", "test_profit.py 2026-12-04"),
   T("pl-modules", "Moduladministration med serverspärr (modules.py) + framtida moduler i registret", 2, "tested", "", "test_workspace.py 2026-12-04"),
   T("pl-notify", "Gemensamt notifieringscenter (klocka, dedup, autostängning)", 2, "tested", "", "test_workspace.py 2026-12-04"),
   T("ws-core", "Min arbetsyta: nyckeltal, Sedan sist, testlista, moduler, tidslinje, startsida", 3, "tested", "", "test_workspace.py 2026-12-04"),
   T("ws-requests", "Beställningar till Claude: text, skärmbild, prioritetsordning, AI-kravförslag, inkorgsfil", 2, "tested", "", "test_workspace.py 2026-12-04"),
   T("ws-decisions", "Beslutskö med alternativ, rekommendation och konsekvenser", 1, "tested", "", "test_workspace.py 2026-12-04"),
   T("pl-audit", "Gemensam ändringslogg (audit) för alla moduler", 2, "not_started"),
 ]),
 ("geo", "Geografisk försäljningsanalys", [
   T("ge-county", "Län från postnummer (ungefärligt)", 1, "tested"),
   T("ge-analysis", "Försäljning per län/ort/kedja + karta", 3, "not_started"),
 ]),
 ("prospects", "Nykundsbearbetning", [
   T("pr-list", "Potentiella kunder, import av externa listor, process", 4, "not_started"),
 ]),
 ("perms", "Behörigheter", [
   T("pe-groups", "Grupper med behörighetsnycklar, serverkontroll per route", 2, "tested"),
   T("pe-matrix", "Behörighetsöversikt (alla behörigheter × grupper, kryssa direkt), smalare ringlistebehörigheter, fel som säger vilken behörighet som saknas, låst läge i ringlistan", 1, "tested", "", "test_permissions.py (16 kontroller) 2026-12-04"),
   T("pe-new", "Nya nycklar: kundfördelning, ledning, budget, skärmar", 1, "tested"),
   T("pe-customer", "Kundroller (kundadmin, kundanvändare), deny-by-default för externa", 3, "not_started"),
 ]),
 ("security", "Säkerhet", [
   T("se-basics", "CSRF-huvud, sessionscookies, inloggningsbroms, lösenordshash", 1, "tested"),
   T("se-mfa", "MFA för administratörer", 2, "not_started"),
   T("se-tests", "Säkerhetstester kundportal (andra kunders data, priser, flaggor)", 3, "not_started"),
 ]),
 ("flags", "Extern publicering och funktionsstyrning", [
   T("fl-core", "Feature flags (server) på nivå kund/kedja/grupp/användare", 3, "not_started"),
   T("fl-admin", "Sidan Extern åtkomst och publicering + huvudbrytare", 2, "not_started"),
 ]),
 ("testing", "Testning", [
   T("te-api", "Regressionstest hela API:t (apitest)", 1, "tested"),
   T("te-modules", "Modultester (CRM, skärmar, KPI, ledning) inbyggda i repo", 2, "in_progress", "devtools/tests/test_mgmt.py finns; övriga tester ligger utanför repo än"),
   T("te-backtest", "Backtest av analysmodeller mot historik", 3, "not_started"),
 ]),
 ("docs", "Dokumentation", [
   T("do-readme", "README per funktion", 1, "tested"),
   T("do-devcenter", "Utvecklingscenter /admin/development (register, testlänkar, skärmar, roller, återkoppling)", 2, "tested", "", "UI-test: filter, länkkontroll, förhandsgranskning, återkoppling + export, utloggad nekas"),
   T("ds-designsystem", "Gemensamt designsystem ps-ui.css (från skärmdesignen) – successiv omdesign av appen", 3, "in_progress"),
   T("do-plan", "PROJECT_PLAN/PROGRESS/CHANGELOG/TEST_REPORT/ARCHITECTURE + statusdashboard", 1, "tested", "", "dashboard: admin ser allt, utloggad nekas"),
 ]),
 ("ops", "Framtida produktionsdrift", [
   T("op-config", "Miljö produktion/utveckling (env.py): Fortnox-skrivning och e-post spärrade i utveckling, egen databas/port, röd list", 2, "tested", "", "run_tests: miljöspärrar 5/5"),
   T("op-backup", "Nattlig säkerhetskopia med kontroll och gallring, notis vid fel, återställning från kommandoraden", 2, "tested", "", "run_tests: 3/3"),
   T("op-service", "Loggfil med rotation, omstart vid krasch, autostart-skript (Windows), Drift-vy", 2, "implemented", "autostart-skripten körs av Mattias på servern-PC:n; Drift nås via knappar och hopplänk (2026-12-04, installerat 2026-12-07)"),
   T("op-restart", "Omstart efter installation: väntande programfiler syns i Drift, Starta om nu, automatisk omstart (natt/tyst/av), provstart före omstart", 1, "tested", "Gäller när appen startats med kor_server.bat (PS_SUPERVISED=1)", "test_restart.py 30/30, run_tests 24/24"),
   T("op-fx-cert", "Fortnox certifikatfel: tydligt felmeddelande med åtgärder och Python/OpenSSL-version, andra försök mot certifi/PS_CA_FILE, kontrollen stängs aldrig av", 0.5, "tested", "Felet sågs i produktionen 2026-12-07 12:15 (CERTIFICATE_VERIFY_FAILED) – installerat 2026-12-07 13:20", "test_fortnox_cert.py 11/11, run_tests 28/28"),
   T("op-fx-scope", "Fortnox nekad koppling (invalid_scope): ruta på Anslutning med nya behörigheter, knapp Återställ till senast godkända, öppnar Anslutning efter nekad koppling", 0.5, "tested", "Sågs i produktionen 2026-12-07 14:48–14:51 (5 försök) – installerat 2026-12-08 07:30", "test_fortnox_scope.py 23/23, run_tests 32/32"),
   T("op-log-gone", "Loggbrus: avbruten anslutning (WinError 10053) ger en rad i app.log i stället för tracebacks och falskt 500", 0.25, "tested", "Sågs i produktionen 2026-12-07 (16:17, 16:18, 17:23) – installerat 2026-12-08 07:30", "test_clientgone.py 13/13, run_tests.py 36/36"),
   T("op-session-gone", "Utloggad flik: när inloggningen gått ut visas inloggningen med förklaring och bakgrundsfrågorna (Fortnox-indikator, notiser, statusrad, skärmförhandsgranskning) slutar", 0.25, "tested", "Sågs i produktionen 2026-12-07 20:57–21:36 (~800 anrop/timme med 401/403) – installerat 2026-12-08 07:30", "test_sessiongone.py 17/17 (baslinjen 8/17), run_tests.py 39/39"),
   T("op-tests", "Samlad testkörning devtools/run_tests.py (start, spärrar, backup, budget, ledning, arbetsyta, ringlista)", 1, "tested", "", "24/24 (2026-12-07)"),
   T("op-https", "HTTPS (reverse proxy), fjärråtkomst via VPN", 2, "needs_approval", "Driftbeslut – görs inte utan ditt OK"),
   T("op-git", "Git, releaser, återgång till föregående version", 1, "in_progress", "Git-repo skapat lokalt; releaserutin saknas"),
   T("op-docker", "Utvärdera Docker", 1, "not_started"),
 ]),
]
# Version per uppgift (V1 grund + ledning, V2 CRM/order, V3 kampanj/klipp/portal, V4 avancerat)
VERSION = {
 "V1": ["q-inventory", "rl-import", "rl-roles", "rl-admin", "rl-day", "rl-contact", "rl-fortnox", "rl-collab", "rl-time", "rl-ai", "rl-weekopt", "rl-colors", "dl-forms", "dl-stops", "dl-bulk", "dl-profiles", "dl-next", "dl-calendar", "ds-defekt", "ef-missing", "ef-absence", "ef-phone", "pl-modules", "pl-notify", "ws-core", "ws-requests", "ws-decisions", "as-free", "do-devcenter", "ds-designsystem", "fx-invoices", "b2b-scan", "fx-auth", "fx-articles", "fx-orders", "fx-custdetail", "fx-prices", "fx-autocontinue", "db-sqlite", "db-docs",
        "cu-list", "cu-class", "as-sellers", "as-assign", "as-bulk", "as-import", "as-analysis", "st-insights", "st-trends", "st-discounts",
        "st-comp", "st-kpi", "st-kg", "mg-screen", "mg-dash", "mg-calc", "sd-analysis", "sd-today", "ai-calls", "ai-coach-seller", "up-cf",
        "ow-due", "rk-lists", "cl-offers", "ds-platform", "ds-pair", "ds-views", "ds-milestones", "ds-admin", "ds-kiosk-doc", "bu-model", "bu-auto", "bu-versions", "bu-split",
        "bu-ui", "bu-forecast", "ge-county", "pe-groups", "pe-new", "se-basics", "te-api", "te-modules", "do-readme", "do-plan",
        "op-backup", "op-git", "op-config", "op-service", "op-restart", "op-fx-cert", "op-fx-scope", "op-tests"],
 "V2": ["ef-control", "ef-anomaly", "ef-campaign", "ef-mail", "ef-custcal", "ef-benefit", "crm-card", "crm-activities", "crm-opps", "sd-personal", "ai-chat", "ai-prep", "ai-log", "up-peer", "up-measure",
        "ow-expected", "rk-score", "or-ui", "or-upsell", "or-transfer", "fx-write", "st-unitmap", "cu-segment", "db-migr", "se-mfa"],
 "V3": ["b2b-code", "b2b-channel", "b2b-migrate", "ca-model", "ca-follow", "cl-reserve", "cl-target", "po-auth", "po-shop", "po-preview",
        "fl-core", "fl-admin", "pe-customer", "se-tests", "ds-campaign", "op-https"],
 "V4": ["ef-forecast", "ef-complaints", "ef-profit", "ef-voice", "as-ai", "crm-visits", "up-matrix", "ds-builder", "bu-growth", "ge-analysis", "pr-list", "te-backtest", "op-docker"],
}
VNAME = {"V1": "Version 1 – grund, statistik, skärmar, ledning, arbetslistor", "V2": "Version 2 – CRM, orderbevakning, risk, AI-coach, orderregistrering",
         "V3": "Version 3 – kampanjer, klipp, kundportal, extern publicering", "V4": "Version 4 – avancerat"}
FACT = {"tested": 1, "testing": .9, "implemented": .8, "in_progress": .35}
SV = {"not_started": "Ej påbörjad", "in_progress": "Pågående", "implemented": "Implementerad", "testing": "Under testning",
      "tested": "Färdigtestad", "blocked": "Blockerad", "needs_approval": "Kräver godkännande"}


def main():
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cur = json.load(open(os.path.join(base, "devtools", "session.json"), encoding="utf-8")) if os.path.exists(os.path.join(base, "devtools", "session.json")) else {}
    mods, tw, iw, vw = [], 0, 0, 0
    counts = {k: 0 for k in SV}
    for mid, name, tasks in MODULES:
        w = sum(t["weight"] for t in tasks)
        i = sum(t["weight"] * FACT.get(t["status"], 0) for t in tasks)
        v = sum(t["weight"] for t in tasks if t["status"] == "tested")
        for t in tasks:
            counts[t["status"]] += 1
        mods.append({"id": mid, "name": name, "weight": w, "implemented_pct": round(i / w * 100), "tested_pct": round(v / w * 100), "tasks": tasks})
        tw += w; iw += i; vw += v
    vmap = {tid: v for v, ids in VERSION.items() for tid in ids}
    for m in mods:
        for t in m["tasks"]:
            t["version"] = vmap.get(t["id"], "V4")
    vers = []
    for v in VERSION:
        ts = [t for m in mods for t in m["tasks"] if t["version"] == v]
        w = sum(t["weight"] for t in ts) or 1
        vers.append({"id": v, "name": VNAME[v], "tasks": len(ts), "weight": w,
                     "implemented_pct": round(sum(t["weight"] * FACT.get(t["status"], 0) for t in ts) / w * 100),
                     "tested_pct": round(sum(t["weight"] for t in ts if t["status"] == "tested") / w * 100),
                     "remaining_human_days": round(sum(t["weight"] * (1 - FACT.get(t["status"], 0)) for t in ts))})
    remaining = sum(t["weight"] * (1 - FACT.get(t["status"], 0)) for _, _, ts in MODULES for t in ts)
    try:
        git = subprocess.run(["git", "-C", base, "log", "-1", "--format=%h %ci %s"], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        git = ""
    st = {"updated": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), "implemented_pct": round(iw / tw * 100), "tested_pct": round(vw / tw * 100),
          "production_ready_pct": 0, "remaining_days": round(remaining), "counts": counts, "status_names": SV, "modules": mods,
          "git_last_commit": git or "Git är inte initierat än", "versions": vers, **cur}
    try:  # framtida moduler (beskrivningar i modules.py) – räknas inte in i procenten
        import sys
        sys.path.insert(0, base)
        import modules as _m
        st["future_modules"] = [{k: m[k] for k in ("id", "name", "short", "purpose", "estimate", "value", "deps", "status")} for m in _m.MODULES]
    except Exception as e:
        st["future_modules"] = []
        print("Kunde inte läsa modules.py:", e)
    json.dump(st, open(os.path.join(base, "project-status.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    L = [f"# PROGRESS – Petterssons 4.0\n", f"Senast uppdaterad: {st['updated']} (genererad av devtools/build_status.py)\n",
         f"- **Implementerat:** {st['implemented_pct']} % (viktat efter arbetsinsats)", f"- **Färdigtestat:** {st['tested_pct']} %",
         f"- **Produktionsklart:** {st['production_ready_pct']} % (ingen funktion är driftsatt i produktionsmiljö än)",
         f"- **Uppskattad återstående insats:** ca {st['remaining_days']} utvecklingsdagar", "",
         "| Status | Antal uppgifter |", "|---|---|"] + [f"| {SV[k]} | {v} |" for k, v in counts.items()] + [""]
    if cur:
        L += ["## Just nu", f"- {cur.get('current', '–')}", "", "## Nästa steg"] + [f"- {x}" for x in cur.get("next", [])] + ["", "## Problem / hinder"] + \
             [f"- {x}" for x in cur.get("issues", [])] + ["", "## Beslut som kräver godkännande"] + [f"- {x}" for x in cur.get("approvals", [])] + [""]
    for m in mods:
        L += [f"## {m['name']} – {m['implemented_pct']} % implementerat, {m['tested_pct']} % testat", ""]
        L += [f"- [{'x' if t['status'] == 'tested' else ' '}] {t['title']} — *{SV[t['status']]}*" + (f" ({t['note']})" if t["note"] else "") for t in m["tasks"]] + [""]
    if st["future_modules"]:
        L += ["## Moduler i Petterssons 4.0 (se VISION.md)", "", "| Modul | Status | Uppskattad insats |", "|---|---|---|"] + \
             [f"| {m['name']} – {m['short']} | {'Aktiv' if m['status'] == 'active' else 'Framtida'} | {m['estimate']} |" for m in st["future_modules"]] + [""]
    open(os.path.join(base, "PROGRESS.md"), "w", encoding="utf-8").write("\n".join(L))
    print(st["implemented_pct"], st["tested_pct"], st["remaining_days"], counts)


if __name__ == "__main__":
    main()
