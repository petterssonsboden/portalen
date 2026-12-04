# PROGRESS – Petterssons 4.0

Senast uppdaterad: 2026-12-04 01:27 (genererad av devtools/build_status.py)

- **Implementerat:** 42 % (viktat efter arbetsinsats)
- **Färdigtestat:** 37 %
- **Produktionsklart:** 0 % (ingen funktion är driftsatt i produktionsmiljö än)
- **Uppskattad återstående insats:** ca 131 utvecklingsdagar

| Status | Antal uppgifter |
|---|---|
| Ej påbörjad | 40 |
| Pågående | 3 |
| Implementerad | 4 |
| Under testning | 3 |
| Färdigtestad | 49 |
| Blockerad | 3 |
| Kräver godkännande | 3 |

## Just nu
- Budgetmotor + löpande prognos byggs av parallell agent; huvudagent: integration och test.

## Nästa steg
- V1: driftförberedelser – config per miljö (dev får aldrig skriva till Fortnox), nattlig backup + återställning, autostart (Windows-tjänst), loggfil
- V1: samla alla tester i devtools/tests + en körning
- V2: CRM-aktiviteter (samtal/besök/anteckningar) kopplade till arbetslistan
- V2: orderbevakning med förväntat orderdatum + riskvärde 0–100
- V2: faktura-synk (kräver behörigheten Faktura)

## Problem / hinder
- B2B-källkod finns inte – B2B används som referens; funktioner byggs i nya systemet (beslut 2026-12-04)
- Fakturor och prislistor är inte verifierade mot er Fortnox än – kör Testa behörigheterna + Hämta nu
- Avstämning mot Fortnox: jämför /api/forsaljning (månadsvis) med Fortnox försäljningsrapport

## Beslut som kräver godkännande
- Aktivera budget (budgeten aktiveras aldrig automatiskt)
- Visa individuella säljarresultat på gemensam skärm? (standard: nej)
- Orderskrivning till Fortnox + testkonto (V2)
- Serverflytt/HTTPS/extern publicering – görs inte utan ditt OK

## Befintligt B2B-system – 14 % implementerat, 14 % testat

- [x] Genomgång av b2b.petterssonscharkuteri.se (utifrån, inloggad) — *Färdigtestad* (2026-12-03, bara UI – ingen kod)
- [ ] Granska B2B-källkod, databas, Fortnox-koppling — *Blockerad* (Källkod/åtkomst saknas – fråga till ledningen)
- [ ] Identifiera orderkanal/registrerare för B2B-ordrar — *Blockerad* (Kräver B2B-kod eller märkning i Fortnox)
- [ ] Plan för successiv migrering (kampanjer, kundportal) — *Ej påbörjad*

## Fortnoxintegration – 73 % implementerat, 50 % testat

- [x] OAuth service-konto, token, rate limit, paginering, återförsök — *Färdigtestad*
- [x] Artiklar, kunder, leverantörsfakturor, kontoplan — *Färdigtestad*
- [x] Kundordrar inkl. rader, pris, Vår referens, hela ordern (raw) — *Färdigtestad*
- [x] Hela kundkortet (prislista m.m.) — *Färdigtestad*
- [ ] Prislistor och priser — *Under testning* (Kräver behörigheten Pris i Fortnox)
- [x] Automatisk fortsättning av orderhämtning + hämtning vid start — *Färdigtestad*
- [ ] Kundfakturor + krediteringar (fakturerad nettoförsäljning) — *Under testning* (Synk + analys byggd; behörigheten Faktura tillagd av Mattias – verifieras vid hans nästa hämtning)
- [ ] Skrivning av ordrar till Fortnox (idempotent, avstämning) — *Kräver godkännande* (Kräver testkonto/godkännande – inga riktiga ordrar utan OK)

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
- [ ] Validering + idempotent överföring + avstämning — *Kräver godkännande*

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
- [ ] Kampanjvy — *Blockerad* (Kräver kampanjdata)
- [ ] Dashboardbyggare (block, storlek, tema) — *Ej påbörjad*
- [ ] Dokumentation kiosk-PC (Windows) — *Implementerad*

## Budget och prognoser – 80 % implementerat, 80 % testat

- [x] Budget per månad/säljare, fördelning på arbetsdagar och helgdagar — *Färdigtestad*
- [x] Automatiskt budgetförslag: Försiktig/Realistisk/Offensiv + målscenario 50 Mkr 2028, engångsfakturor exkluderas — *Färdigtestad*
- [x] Budgetversioner utkast→godkänd→aktiv (endast med ditt godkännande), logg, Excel-export — *Färdigtestad*
- [x] Fördelning per säljare, produktgrupp och län (summerar till total) — *Färdigtestad*
- [x] Budgetredigering med säsongsförslag + CSV-import — *Färdigtestad*
- [x] Rullande prognos 12 mån mot beslutad budget — *Färdigtestad*
- [ ] Total tillväxtpotential — *Ej påbörjad*

## Geografisk försäljningsanalys – 25 % implementerat, 25 % testat

- [x] Län från postnummer (ungefärligt) — *Färdigtestad*
- [ ] Försäljning per län/ort/kedja + karta — *Ej påbörjad*

## Nykundsbearbetning – 0 % implementerat, 0 % testat

- [ ] Potentiella kunder, import av externa listor, process — *Ej påbörjad*

## Behörigheter – 50 % implementerat, 50 % testat

- [x] Grupper med behörighetsnycklar, serverkontroll per route — *Färdigtestad*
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

## Framtida produktionsdrift – 4 % implementerat, 0 % testat

- [ ] Konfig per miljö (dev/test/prod), portar, adresser, dev får aldrig skriva till Fortnox — *Ej påbörjad*
- [ ] Automatiska säkerhetskopior + återställningsrutin — *Ej påbörjad*
- [ ] Autostart (Windows-tjänst/systemd), loggning, övervakning — *Ej påbörjad*
- [ ] HTTPS (reverse proxy), fjärråtkomst via VPN — *Kräver godkännande*
- [ ] Git, releaser, återgång till föregående version — *Pågående* (Git-repo skapat lokalt; releaserutin saknas)
- [ ] Utvärdera Docker — *Ej påbörjad*
