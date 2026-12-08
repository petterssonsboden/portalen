# PROGRESS – Petterssons 4.0

Senast uppdaterad: 2026-12-08 07:39 (genererad av devtools/build_status.py)

- **Implementerat:** 47 % (viktat efter arbetsinsats)
- **Färdigtestat:** 41 %
- **Produktionsklart:** 0 % (ingen funktion är driftsatt i produktionsmiljö än)
- **Uppskattad återstående insats:** ca 201 utvecklingsdagar

| Status | Antal uppgifter |
|---|---|
| Ej påbörjad | 53 |
| Pågående | 5 |
| Implementerad | 11 |
| Under testning | 3 |
| Färdigtestad | 94 |
| Blockerad | 2 |
| Kräver godkännande | 5 |

## Just nu
- Chatten 2026-12-08 07:30: alla sex väntande ändringar installerade i produktionen (Mattias: 'Uppdatera'). Appen behöver startas om. Ny fråga d-label (etiketter) i beslutskön.

## Nästa steg
- Säsongsregel Marinera* v10–v34 när Mattias svarat på d-seasonal-marinera
- Fördelning av el och frakt (Mattias 2026-12-07: el per produkt, frakt per order – de betalar per kg). VÄNTAR på svar: el per producerat kg lika för alla? frakt = snittpris per kg × orderns vikt? Kontrollera först hur många artiklar som har vikt i Fortnox.
- Ordermejl steg 2 (läsa orderbrevlådan) – väntar på Mattias svar om mejltjänst och gemensam adress.
- Säkerhetsgranskningen 2026-12-07: åtgärdsplan väntar på Mattias beslut – inga ändringar innan dess.
- Om inget svar finns: fd-label väntar på d-label, fd-queue kräver godkännande. Nästa oberoende uppgift: te-modules (flytta kvarvarande modultester in i devtools/tests) eller rk-score – men lägg först fråga om vikterna i riskvärdet i beslutskön, gissa inte gränsvärden.

## Problem / hinder
- Fortnox i produktionen 2026-12-07 14:48–14:51: fem försök att koppla om nekades med invalid_scope (en ikryssad behörighet finns inte på integrationen i Developer Portal). Hämtningen fungerar ändå (15:21 'data hämtad vid start'). Lägg till behörigheten i Developer Portal eller bocka ur den.
- Fakturor och prislistor är inte verifierade mot er Fortnox än – testa Fortnox-kortet i arbetsytan
- AI-förslag på beställningar kräver att Anthropic-nyckeln är inlagd i appen (Säljinsikter → Inställningar)
- Databasen ligger i OneDrive – se beslutet i Min arbetsyta
- Lönsamhetssignalen kräver att målmarginal är satt under Lönsamhet → Inställningar (annars visas bara röd)
- CLAUDE.md (Nattpass punkt 7) säger 'installera alltid', men nattpassets schemalagda instruktion förbjuder programkod i produktionen. Nattpassen installerar inte – säg 'Uppdatera' i chatten som 2026-12-08.

## Beslut som kräver godkännande
- Aktivera budget (budgeten aktiveras aldrig automatiskt)
- Visa individuella säljarresultat på gemensam skärm? (standard: nej)
- Orderskrivning till Fortnox + testkonto (V2)
- Serverflytt/HTTPS/extern publicering – görs inte utan ditt OK

## Befintligt B2B-system – 33 % implementerat, 33 % testat

- [x] Genomgång av b2b.petterssonscharkuteri.se (utifrån, inloggad) — *Färdigtestad* (2026-12-03, bara UI – ingen kod)
- [x] Kartlägg B2B-funktioner från tidigare genomgång (källkod finns inte – används som referens) — *Färdigtestad* (Beslut 2026-12-04: bygg motsvarande funktioner i nya systemet)
- [ ] Identifiera orderkanal/registrerare för B2B-ordrar — *Ej påbörjad* (Läses ur Fortnox-ordrarnas fält (t.ex. Vår referens/kommentar) när V3 startar)
- [ ] Plan för successiv migrering (kampanjer, kundportal) — *Ej påbörjad*

## Fortnoxintegration – 73 % implementerat, 50 % testat

- [x] OAuth service-konto, token, rate limit, paginering, återförsök — *Färdigtestad*
- [x] Artiklar, kunder, leverantörsfakturor, kontoplan — *Färdigtestad*
- [x] Kundordrar inkl. rader, pris, Vår referens, hela ordern (raw) — *Färdigtestad*
- [x] Hela kundkortet (prislista m.m.) — *Färdigtestad*
- [ ] Prislistor och priser — *Under testning* (Kräver behörigheten Pris i Fortnox)
- [x] Automatisk fortsättning av orderhämtning + hämtning vid start — *Färdigtestad*
- [ ] Kundfakturor + krediteringar (fakturerad nettoförsäljning) — *Under testning* (Synk + analys byggd; behörigheten Faktura tillagd av Mattias – verifieras vid hans nästa hämtning)
- [ ] Skrivning av ordrar till Fortnox (idempotent, avstämning) — *Kräver godkännande* (Väntar på ditt beslut om testmetod (beslutskön))

## Arbeta vidare när Fortnox är nere – 40 % implementerat, 40 % testat

- [x] Tydlig varning i Portalen och på skärmarna när Fortnox inte nås (sedan när, hur gamla siffrorna är) — *Färdigtestad* (Nattpass 2026-12-08 – installerat 2026-12-08 07:30. Röd remsa på alla sidor med statusraden, statusrad 1–2 röda, röd remsa på skärmarna)
- [ ] Orderkö: order sparas i Portalen under avbrott och skickas till Fortnox när det svarar igen, utan dubbletter — *Kräver godkännande* (Kräver godkännande att skriva order till Fortnox och test mot Fortnox testbolag. Byggs ihop med kampanjbeställningen)
- [x] Plocklista och följesedel från Portalens egen kopia, utan Fortnox — *Färdigtestad* (Nattpass 2026-12-08 03:40 – installerat 2026-12-08 07:30. /plocklista per avgångsdag och leveranssätt, summa per artikel, utskrift; följesedeln fanns redan (kampanjorder.slip))
- [ ] Etiketter från Portalen (ZT231, 90x65 backetikett), oberoende av Fortnox — *Blockerad* (Väntar på beslut d-label: skrivarens IP-adress och dagens etikett som förlaga)
- [x] Avstämning efter avbrott: vad som skickades i kapp och vad som ska ses över för hand — *Färdigtestad* (Nattpass 2026-12-08 06:45 – installerat 2026-12-08 07:30. Plocklistan som visades under avbrottet jämförs med Fortnox efteråt (ny, ändrad, makulerad, flyttad). 'Skickat i kapp' kommer med orderkön (fd-queue, kräver godkännande))

## Databas och arkitektur – 50 % implementerat, 50 % testat

- [x] SQLite med WAL, migreringar vid start (additiva) — *Färdigtestad*
- [x] Central dokumentation (PROJECT_PLAN, ARCHITECTURE, PROGRESS …) — *Färdigtestad*
- [ ] Versionsnumrerade, reversibla migreringar — *Ej påbörjad*

## Kundregister – 60 % implementerat, 60 % testat

- [x] Kundlista från Fortnox + kunder som bara finns på ordrar — *Färdigtestad*
- [x] Klassificering: auto-förslag (kedja/butikstyp/län) + manuell — *Färdigtestad*
- [ ] Segment (storkund, tillväxt, risk …) automatiskt beräknade — *Ej påbörjad*

## Säljarfördelning – 82 % implementerat, 82 % testat

- [x] Säljarregister med alias för Fortnox Vår referens — *Färdigtestad*
- [x] Primär/sekundär/ersättare, distrikt, team, historik — *Färdigtestad*
- [x] Massfördelning med förhandsgranskning, filter, otilldelade — *Färdigtestad*
- [x] Import Excel/CSV med matchning (kundnr/orgnr/namn) + manuell bekräftelse, export Excel — *Färdigtestad*
- [x] Fritt val av ansvarig säljare per kund + skapa säljare direkt i listan — *Färdigtestad*
- [x] Analyser räknar på ansvarig säljare (Vår referens som reserv) — *Färdigtestad*
- [ ] AI-förslag på kundfördelning — *Ej påbörjad*

## CRM – 18 % implementerat, 0 % testat

- [ ] Intelligent kundkort (säljinsikter-kort finns) — *Implementerad* (Kundkort med köp, slutat köpa, förslag, AI-analys finns; kontakter/anteckningar saknas)
- [ ] Aktiviteter: samtal, besök, anteckningar, uppföljning, påminnelser — *Ej påbörjad*
- [ ] Försäljningsmöjligheter med status och ansvarig — *Ej påbörjad*
- [ ] Kundbesöksplanering och säljrutter — *Ej påbörjad*

## Försäljningsstatistik – 83 % implementerat, 64 % testat

- [x] Säljinsikter: slutat köpa, säsong, tappade, dags att beställa, merförsäljning — *Färdigtestad*
- [x] Trender per kund och säljare (90 d/30 d, mot förra året) — *Färdigtestad*
- [ ] Rabatt mot kundens prislista, per säljare/kund/artikel — *Under testning* (Väntar på prislistor från riktig Fortnox)
- [x] Kundersättningar och korder per säljare — *Färdigtestad*
- [x] Gemensam nyckeltalsmotor (dag/vecka/månad/år/R12 mot förra året) — *Färdigtestad*
- [ ] Kg per artikel (vikter) med täckningsgrad — *Implementerad* (Vikt från Fortnox/lager; mappning för kartong/kolli saknas)
- [ ] Administrerbar enhetsmappning (st/förp/kartong/kg) — *Ej påbörjad*

## Ledningsdashboard – 100 % implementerat, 100 % testat

- [x] Privat ledningsskärm (R12, prognos, tapp, portföljer) — *Färdigtestad*
- [x] Ledningsdashboard i appen (topp 20-listor, kanaler, potential) — *Färdigtestad*
- [x] Merförsäljningskalkylator med scenarier — *Färdigtestad*

## Säljardashboard – 62 % implementerat, 62 % testat

- [x] Säljaranalys: kundstock, tappar, artiklar, ringlista — *Färdigtestad*
- [x] 'Det här bör du göra idag' – prioriterad arbetslista — *Färdigtestad*
- [ ] Personlig dashboard per inloggad säljare — *Ej påbörjad*

## AI-säljcoach – 18 % implementerat, 10 % testat

- [x] Anthropic-integration (nyckel på servern, modellval) — *Färdigtestad*
- [ ] AI: vad kan säljaren göra bättre — *Implementerad* (Ej testad mot riktig AI-nyckel)
- [ ] Chatt med kontrollerade datafunktioner — *Ej påbörjad*
- [ ] Förbered besök/samtal, skapa erbjudande — *Ej påbörjad*
- [ ] Loggning av AI-anrop, tokens, kostnadsgränser, versionerade instruktioner — *Ej påbörjad*

## Merförsäljningsanalys – 18 % implementerat, 18 % testat

- [x] Artikelbaserad likhet med sortimentsregler — *Färdigtestad*
- [ ] Jämförelse med likvärdiga kunder (median/percentiler per butikstyp) — *Ej påbörjad*
- [ ] Interaktiv sortimentsmatris — *Ej påbörjad*
- [ ] Mätning av realiserad merförsäljning mot baslinje — *Ej påbörjad*

## Orderbevakning – 25 % implementerat, 25 % testat

- [x] Dags att beställa (eget intervall) — *Färdigtestad*
- [ ] Förväntad nästa order idag/imorgon/vecka, saknade vanliga artiklar, liten order — *Ej påbörjad*

## Kundriskanalys – 33 % implementerat, 33 % testat

- [x] Slutat beställa / minskar (listor) — *Färdigtestad*
- [ ] Förklarbart riskvärde 0–100 och prioritering — *Ej påbörjad*

## Orderregistrering till Fortnox – 0 % implementerat, 0 % testat

- [ ] Ordergränssnitt, snabborder, kopiera order, utkast — *Ej påbörjad*
- [ ] AI föreslår merförsäljning i ordern — *Ej påbörjad*
- [ ] Validering + idempotent överföring + avstämning — *Kräver godkännande* (Väntar på ditt beslut om testmetod (beslutskön))

## Kampanjhantering – 0 % implementerat, 0 % testat

- [ ] Kampanjer (period, artiklar, priser, berättigade kunder, mål) — *Ej påbörjad* (Vänta på B2B-granskning)
- [ ] Kampanjuppföljning och AI-kampanjplanerare — *Ej påbörjad*

## Klippförsäljning – 29 % implementerat, 29 % testat

- [x] Erbjudanden via e-post med beställknapp (överskott/bäst före) — *Färdigtestad*
- [ ] Klipp med reservation, utgång, ingen överförsäljning — *Ej påbörjad*
- [ ] AI-riktad klippförsäljning (vilka kunder) — *Ej påbörjad*

## Extern kundportal – 0 % implementerat, 0 % testat

- [ ] Kundinloggning, flera användare per kund — *Ej påbörjad*
- [ ] Sortiment, kundpriser, varukorg, beställning, historik — *Ej påbörjad*
- [ ] Förhandsgranska portalen som vald kund — *Ej påbörjad*

## Informationsskärmar och kiosk-PC – 68 % implementerat, 62 % testat

- [x] Skärmprofiler, vyer, rotation, förhandsgranskning — *Färdigtestad*
- [x] Säker koppling med engångskod, HttpOnly-enhetsnyckel, återkallning — *Färdigtestad*
- [x] Vyer: försäljning live, team, tillväxt, rekord, produkter, ledning — *Färdigtestad*
- [x] Milstolpar/rekord, firande en gång — *Färdigtestad*
- [x] Admin: skärmar & profiler i appen — *Färdigtestad*
- [ ] Kampanjvy — *Blockerad* (Kräver kampanjmodulen (V3))
- [ ] Dashboardbyggare (block, storlek, tema) — *Ej påbörjad*
- [ ] Dokumentation kiosk-PC (Windows) — *Implementerad*

## Budget och prognoser – 76 % implementerat, 76 % testat

- [x] Budget per månad/säljare, fördelning på arbetsdagar och helgdagar — *Färdigtestad*
- [x] Automatiskt budgetförslag: Försiktig/Realistisk/Offensiv + målscenario 50 Mkr 2028, engångsfakturor exkluderas — *Färdigtestad*
- [x] Budgetversioner utkast→godkänd→aktiv (endast med ditt godkännande), logg, Excel-export — *Färdigtestad*
- [x] Fördelning per säljare, produktgrupp och län (summerar till total) — *Färdigtestad*
- [x] Budgetredigering med säsongsförslag + CSV-import — *Färdigtestad*
- [x] Rullande prognos 12 mån mot beslutad budget — *Färdigtestad*
- [x] Okategoriserade kunder i budgetanalysen (Okänt län, Övriga Sverige, saknar kedja) + BK/PK/LK = kommun + länkar Budget/Ledning i appen — *Färdigtestad*
- [ ] Säsongsprodukter (Marinera* v10–v34) jämförs bara under säsong — *Kräver godkännande* (Beslut d-seasonal-marinera: var regeln ska gälla)
- [ ] Total tillväxtpotential — *Ej påbörjad*

## Ringlista, defektering och leveransplanering – 96 % implementerat, 82 % testat

- [x] Import av Excel-ringlistan (alla kolumner, färger, överstrykningar, original sparas) + kundmatchning med manuellt val — *Färdigtestad*
- [x] Separata roller: kundansvarig, ordinarie/tillfällig defekteringsansvarig, utförare, registrerare — *Färdigtestad*
- [x] Kundadministration: lägg till från Fortnox, ändra allt, kopiera upplägg, pausa, massändring, ta bort ur listan, historik — *Färdigtestad*
- [x] Dynamisk daglig lista med fack, prioritet med förklaring, gemensam kö, reservation, ta nästa, överlämning — *Färdigtestad*
- [x] Kontaktregistrering, återuppringning med snabbval och varning mot orderstopp, kortkommandon — *Färdigtestad*
- [x] Orderkontroll mot Fortnox per leverans (flera ordrar, makulerade, osäkert datum markeras) + normalt mönster — *Färdigtestad*
- [x] Uppföljningar till kundansvarig (notis) och instruktioner till defekteringen — *Färdigtestad*
- [ ] Ringtidsanalys med underlag och tillförlitlighet (förslag godkänns) — *Implementerad* (behöver verkliga kontakter att analysera)
- [ ] Max 3 förslag i samtalet + AI-förberedelse inför samtal med underlag (inga kontaktuppgifter till AI) — *Implementerad* (testat utan AI-nyckel; AI-svaret verifieras hos er)
- [ ] Veckooptimering: arbetsbelastning, beställer-själv, metod, ordermallskandidater — *Implementerad*
- [x] Excel-färgernas betydelse vid import (blå = annan ringer, gul = inget svar, orange = ring imorgon, röd text = pallista) + filter — *Färdigtestad* (beslut d-rl-colors)
- [x] Register över leveransformer och terminaler (inget hårdkodat) — *Färdigtestad*
- [x] Veckomatris med stopptider per leveransform, utleveransdag och typ + extra stopp — *Färdigtestad*
- [x] Kundspecifika leveransprofiler med undantag och källa per tid — *Färdigtestad*
- [x] Beräkning av nästa leverans, orderstopp, ring-senast och risk (kod, inte AI) — *Färdigtestad*
- [x] Ändra flera leveransformer samtidigt: översikt, utleveransdagar/ledtid/stopptid på valda former, kopiera stopptider, hopfällda kort — *Färdigtestad* (återkoppling [5])
- [x] Leveranskalender: helgdagar, stängt, flyttad/extra utleverans – godkänns innan den gäller — *Färdigtestad*
- [x] Skärm Defektering & orderstopp med nedräkning, meddelanden, ljud (av som standard) — *Färdigtestad*

## Effektivisering (förslag 2026-12-04) – 27 % implementerat, 18 % testat

- [x] Kontrollcenter – ordrar att kontrollera, ringlistan, uppföljningar, viktiga notiser, lönsamhet, systemstatus — *Färdigtestad*
- [ ] Bevakning av uteblivna beställningar före orderstopp — *Implementerad* (finns i ringlistan (risk/redan beställt))
- [x] Avvikelsekontroll av inkommande ordrar (mängd, pris, ny artikel, brukar ingå, dubbel leverans, ordervärde, leveransdag) — *Färdigtestad*
- [ ] Semesterersättare och överlämning — *Implementerad* (tillfällig ansvarig + massändring i ringlistan)
- [ ] Kampanjbevakning → uppgifter till kundansvarig — *Ej påbörjad*
- [ ] Orderprognoser per artikel/kund/leveransdag — *Ej påbörjad*
- [ ] Ordermejl → orderutkast med godkännande — *Ej påbörjad*
- [ ] Telefonintegration (klickbara nummer klara) — *Pågående*
- [ ] Reklamationsregister — *Ej påbörjad*
- [ ] Lönsamhet per kund och leverans — *Pågående* (steg 1 i Lönsamhet; frakt/leverans väntar på underlag)
- [ ] Kundkalender (semestrar, stängt) — *Ej påbörjad*
- [ ] Röstanteckningar → strukturerade anteckningar — *Ej påbörjad*
- [ ] Nyttodashboard (uppmätt vs uppskattat) — *Ej påbörjad*

## Lönsamhet (Profit Intelligence) – 36 % implementerat, 35 % testat

- [x] Kalkylerad bruttovinst per artikel och kund ur fakturor + receptkalkyl/lagerpris/Fortnox inköpspris, täckning, underlagsinventering — *Färdigtestad*
- [x] Möjligheter: prisspridning mellan kunder, under målmarginal, kostnad stigit mer än pris – utan dubbelräkning — *Färdigtestad*
- [x] Förbättringslista med ansvarig, status, uppföljning (notis) och verkligt utfall — *Färdigtestad*
- [x] Simulator: pris, volym, råvara, förpackning, utbyte, svinn, övervikt, mix, omsättningsmål – tre scenarier — *Färdigtestad*
- [ ] AI-frågor på verifierade beräkningar (underlaget visas) — *Implementerad* (AI-svaret verifieras hos er)
- [x] Förklaringar i appen: varifrån bruttomarginalen kommer (Lönsamhet), vad Kontrollcentret är till för, och avstämning av fakturerad försäljning (ny sida /admin/forsaljning) — *Färdigtestad* (återkoppling [11]/[10]/[9])
- [x] Redovisad bruttovinst ur bokföringen (SIE 2) + avstämning mot fakturor och kalkyl + lagersignal — *Färdigtestad*
- [ ] Bruttovinstbudget och avvikelseanalys (volym/pris/mix/råvara/rabatt) — *Ej påbörjad*
- [ ] Kampanjanalys och break-even-volym — *Ej påbörjad*
- [ ] Kundlönsamhet med frakt, orderhantering och reklamationer — *Ej påbörjad* (väntar på d-profit-costdata)
- [x] Lönsam merförsäljning i ringlistan (signal utan belopp) — *Färdigtestad*
- [ ] Batch-, maskin-, övervikts- och svinnanalys — *Ej påbörjad* (kräver Production och vågdata)

## Kvalitet (HACCP) – 14 % implementerat, 14 % testat

- [x] Inventering och granskning av HACCP-pärmen 2021 (dokumentregister, produktbeskrivningar, planer, CCP, dubbletter, granskningspunkter) — *Färdigtestad*
- [ ] Dokumentregister med versioner, status och godkännande — *Ej påbörjad*
- [ ] Digitala HACCP-planer och faroanalyser (förslag → godkännande) — *Ej påbörjad*
- [ ] Kontrolluppgifter från plan + produktion, registrering på mobil — *Ej påbörjad*

## Plattform och utvecklingskontor – 84 % implementerat, 84 % testat

- [x] Statusrad 1–5 på alla sidor (Fortnox, hämtning, fakturor, säkerhetskopia, larm) — *Färdigtestad*
- [x] Moduladministration med serverspärr (modules.py) + framtida moduler i registret — *Färdigtestad*
- [x] Gemensamt notifieringscenter (klocka, dedup, autostängning) — *Färdigtestad*
- [x] Min arbetsyta: nyckeltal, Sedan sist, testlista, moduler, tidslinje, startsida — *Färdigtestad*
- [x] Beställningar till Claude: text, skärmbild, prioritetsordning, AI-kravförslag, inkorgsfil — *Färdigtestad*
- [x] Beslutskö med alternativ, rekommendation och konsekvenser — *Färdigtestad*
- [ ] Gemensam ändringslogg (audit) för alla moduler — *Ej påbörjad*

## Geografisk försäljningsanalys – 25 % implementerat, 25 % testat

- [x] Län från postnummer (ungefärligt) — *Färdigtestad*
- [ ] Försäljning per län/ort/kedja + karta — *Ej påbörjad*

## Nykundsbearbetning – 0 % implementerat, 0 % testat

- [ ] Potentiella kunder, import av externa listor, process — *Ej påbörjad*

## Behörigheter – 57 % implementerat, 57 % testat

- [x] Grupper med behörighetsnycklar, serverkontroll per route — *Färdigtestad*
- [x] Behörighetsöversikt (alla behörigheter × grupper, kryssa direkt), smalare ringlistebehörigheter, fel som säger vilken behörighet som saknas, låst läge i ringlistan — *Färdigtestad*
- [x] Nya nycklar: kundfördelning, ledning, budget, skärmar — *Färdigtestad*
- [ ] Kundroller (kundadmin, kundanvändare), deny-by-default för externa — *Ej påbörjad*

## Säkerhet – 17 % implementerat, 17 % testat

- [x] CSRF-huvud, sessionscookies, inloggningsbroms, lösenordshash — *Färdigtestad*
- [ ] MFA för administratörer — *Ej påbörjad*
- [ ] Säkerhetstester kundportal (andra kunders data, priser, flaggor) — *Ej påbörjad*

## Extern publicering och funktionsstyrning – 0 % implementerat, 0 % testat

- [ ] Feature flags (server) på nivå kund/kedja/grupp/användare — *Ej påbörjad*
- [ ] Sidan Extern åtkomst och publicering + huvudbrytare — *Ej påbörjad*

## Testning – 28 % implementerat, 17 % testat

- [x] Regressionstest hela API:t (apitest) — *Färdigtestad*
- [ ] Modultester (CRM, skärmar, KPI, ledning) inbyggda i repo — *Pågående* (devtools/tests/test_mgmt.py finns; övriga tester ligger utanför repo än)
- [ ] Backtest av analysmodeller mot historik — *Ej påbörjad*

## Dokumentation – 72 % implementerat, 57 % testat

- [x] README per funktion — *Färdigtestad*
- [x] Utvecklingscenter /admin/development (register, testlänkar, skärmar, roller, återkoppling) — *Färdigtestad*
- [ ] Gemensamt designsystem ps-ui.css (från skärmdesignen) – successiv omdesign av appen — *Pågående*
- [x] PROJECT_PLAN/PROGRESS/CHANGELOG/TEST_REPORT/ARCHITECTURE + statusdashboard — *Färdigtestad*

## Framtida produktionsdrift – 70 % implementerat, 56 % testat

- [x] Miljö produktion/utveckling (env.py): Fortnox-skrivning och e-post spärrade i utveckling, egen databas/port, röd list — *Färdigtestad*
- [x] Nattlig säkerhetskopia med kontroll och gallring, notis vid fel, återställning från kommandoraden — *Färdigtestad*
- [ ] Loggfil med rotation, omstart vid krasch, autostart-skript (Windows), Drift-vy — *Implementerad* (autostart-skripten körs av Mattias på servern-PC:n; Drift nås via knappar och hopplänk (2026-12-04, installerat 2026-12-07))
- [x] Omstart efter installation: väntande programfiler syns i Drift, Starta om nu, automatisk omstart (natt/tyst/av), provstart före omstart — *Färdigtestad* (Gäller när appen startats med kor_server.bat (PS_SUPERVISED=1))
- [x] Fortnox certifikatfel: tydligt felmeddelande med åtgärder och Python/OpenSSL-version, andra försök mot certifi/PS_CA_FILE, kontrollen stängs aldrig av — *Färdigtestad* (Felet sågs i produktionen 2026-12-07 12:15 (CERTIFICATE_VERIFY_FAILED) – installerat 2026-12-07 13:20)
- [x] Fortnox nekad koppling (invalid_scope): ruta på Anslutning med nya behörigheter, knapp Återställ till senast godkända, öppnar Anslutning efter nekad koppling — *Färdigtestad* (Sågs i produktionen 2026-12-07 14:48–14:51 (5 försök) – installerat 2026-12-08 07:30)
- [x] Loggbrus: avbruten anslutning (WinError 10053) ger en rad i app.log i stället för tracebacks och falskt 500 — *Färdigtestad* (Sågs i produktionen 2026-12-07 (16:17, 16:18, 17:23) – installerat 2026-12-08 07:30)
- [x] Utloggad flik: när inloggningen gått ut visas inloggningen med förklaring och bakgrundsfrågorna (Fortnox-indikator, notiser, statusrad, skärmförhandsgranskning) slutar — *Färdigtestad* (Sågs i produktionen 2026-12-07 20:57–21:36 (~800 anrop/timme med 401/403) – installerat 2026-12-08 07:30)
- [x] Samlad testkörning devtools/run_tests.py (start, spärrar, backup, budget, ledning, arbetsyta, ringlista) — *Färdigtestad*
- [ ] HTTPS (reverse proxy), fjärråtkomst via VPN — *Kräver godkännande* (Driftbeslut – görs inte utan ditt OK)
- [ ] Git, releaser, återgång till föregående version — *Pågående* (Git-repo skapat lokalt; releaserutin saknas)
- [ ] Utvärdera Docker — *Ej påbörjad*

## Moduler i Petterssons 4.0 (se VISION.md)

| Modul | Status | Uppskattad insats |
|---|---|---|
| Petterssons Sales – Försäljning och CRM | Aktiv | pågår (V1–V2) |
| Petterssons Intelligence – AI och affärsanalys | Aktiv | pågår (V1–V4) |
| Petterssons Live – Informationsskärmar | Aktiv | V1 klar, fler skärmtyper med varje modul |
| Petterssons Warehouse – Lager och inleveranser | Aktiv | utbyggnad ca 15–25 dagar |
| Petterssons Recipe – Recept och produktutveckling | Aktiv | utbyggnad ca 20–30 dagar |
| Notifieringscenter – Gemensamma notiser | Aktiv | grund klar, kanaler senare |
| Petterssons B2B – Kundportal | Framtida | ca 25–35 dagar |
| Petterssons Product (PIM) – Artikel- och produktinformation | Framtida | ca 20–30 dagar + Validoo-integration 5–10 |
| Petterssons Quality – Kvalitet, HACCP och egenkontroll | Framtida | ca 30–40 dagar |
| Petterssons Compliance – Lagstiftning och myndighetskrav | Framtida | regelmotor ca 25–35 dagar + regelinmatning (kvalitetsansvarig) |
| Petterssons Planning – Prognos, produktionsplanering och MRP | Framtida | ca 30–45 dagar |
| Petterssons Purchasing – Inköp och leverantörer | Framtida | ca 15–25 dagar |
| Petterssons Traceability – Spårbarhet och återkallelse | Framtida | ca 15–20 dagar (när batch finns i lager och produktion) |
| Petterssons Maintenance – Maskiner och underhåll | Framtida | ca 10–15 dagar |
| Petterssons Profit Intelligence – Bruttovinst, produktkalkyler och lönsamhet | Aktiv | steg 1 klart; steg 2 ca 8–12 dagar efter beslut om bokföringsbehörighet |
| Petterssons Label – Etiketter och märkningskontroll | Framtida | ca 10–15 dagar |
| Petterssons Academy – Personalutbildning och kompetens | Framtida | grund (register, krav, matris, intyg) ca 15–20 dagar; kursmotor + prov ca 15–20; AI-generering och assistent ca 10–15 |
| Petterssons Documents – Dokument och versioner | Framtida | ca 8–12 dagar (gemensam grund för Quality, Purchasing, Maintenance) |
