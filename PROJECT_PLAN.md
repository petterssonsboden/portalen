# Petterssons 4.0 – central projektplan

Detta dokument är projektets gemensamma minne. **En ny Claude-session ska först läsa PROJECT_PLAN.md, PROGRESS.md och project-status.json.**

Filer:
- `PROJECT_PLAN.md` – mål, affärsregler, faser (detta dokument)
- `ARCHITECTURE.md` – arkitektur och tekniska beslut
- `PROGRESS.md` + `project-status.json` – status per modul/uppgift (genereras av `devtools/build_status.py`; uppgiftslistan och status ändras där, "just nu"/nästa/hinder i `devtools/session.json`)
- `CHANGELOG.md` – genomförda ändringar, `TEST_REPORT.md` – tester och resultat
- Projektdashboard: `/admin/project-status` (bara admin)

Rutin efter varje arbetsmoment: uppdatera status i build_status.py + session.json → kör `python devtools/build_status.py` → CHANGELOG/TEST_REPORT.

Senast uppdaterad: 2026-12-04 01:10 (Fas 0–1 klara, Fas 2 i stort klar)

---

## 1. Mål

- 50 Mkr omsättning 2028, på sikt >1 000 ton/år.
- Minst 2 Mkr i resultat före skatt varje år (ägardirektiv 2026-12-08; ett minimimål, inte ett tak).
- Kort sikt (störst potential): bredda sortimentet hos befintliga kunder, återintroducera artiklar,
  fånga uteblivna beställningar, öka frekvens och ordervärde, återaktivera kunder – utan onödiga rabatter.
- Systemet ska berätta *vad vi borde sälja härnäst, till vilken kund, genom vilken säljare och med vilka argument*.

## 2. Vad som finns (Fas 0 – granskning 2026-12-04)

### 2.1 Den här appen ("Lagersaldo", intranät)
- **Teknik:** Python 3 stdlib-server (`server.py`, `ThreadingHTTPServer`), SQLite (`lager.db`, WAL, en `RLock`),
  vanilla JS SPA (`static/index.html` + moduler). Inga externa beroenden – lätt att driva på en Windows/Linux-dator.
- **Moduler:** `recipes.py` (recept, kalkyl), `fortnox.py` (integration), `skylt.py` (Celsiview-temperaturskylt),
  `salj.py` (erbjudanden via e-post, beställ-knapp), `insikter.py` (säljanalys, AI), `report.py`.
- **Användare/behörigheter:** grupper med behörighetsnycklar (`PERM_DEFS`), admin = alla + `manage_users`.
  Sälj-gruppen (id 6) har `stock_view` + `sale`. Kontroll sker på serversidan per route.
- **Fortnox (läs):** OAuth service-konto, rate limiter 0,21 s, paginering, fel-/återförsök. Sparar i databasen:
  artiklar, kunder (lista + hela kundkortet `detail` med prislista), leverantörsfakturor (+ bilder), kontoplan,
  **kundordrar** (huvud + rader + hela ordern som JSON `raw`, Vår referens `our_ref`), **prislistor** (`fx_pricelists`, `fx_prices`).
  Inkrementellt (lastmodified), omgångar à 3 000 orderrader som fortsätter automatiskt, hämtning vid start.
- **Fortnox (skriv):** endast förberett (`api_post`), används inte för ordrar ännu.
- **Anthropic:** `insikter._ai_call` (Messages API, nyckel lagras på servern, modell valbar). Används för
  veckans säljplan, kundanalys, säljarcoachning.
- **Säljanalys idag:** slutat köpa, säsong (auto + markerade säsongsartiklar), tappade kunder, trender (90/30 d mot
  perioden innan och mot förra året), dags att beställa, merförsäljning (artikelbaserad CF med sortimentsregler),
  kundersättningar, korder per säljare, rabatt mot kundens prislista, trend per säljare, säljaranalys + ringlista.
- **Skärm:** `/skylt` (Celsiview) – mönster för skrivskyddad helskärmsvy finns.

### 2.2 B2B-systemet (b2b.petterssonscharkuteri.se) – endast utifrån, 2026-12-03
Verifierat genom inloggad genomgång i webbläsaren (ingen kod, ingen databas):
- Next.js-app. Kundsida: direktorder med kategorier, favoriter, kundvagn, önskat leveransdatum; veckokampanjer
  (rabatt, minsta order, antal per leveransdag).
- Admin: ej plockade/packade ordrar, plocklistor, linjetotal per transportör (kolli, vikt), leveranslista/export.
- Artikelregister (VIP-/webbshopsflaggor), prislistor (A, ICA, Coop central, Bodens kommun förskola), kampanjer per vecka.
- Kundregister: IFS-nr, Coop-butiksnr, prislista, leveransdagar, leveranssätt; kundinfo aktiv/inaktiv.
- Rapporter: produktionsplan (kg), restorder (förlust i kr, orsak), försäljning per kund/vecka.
- Skärmar: veckans försäljning, orderdjup, viktiga varor, försäljning per säljare (`/signage/...`).
- Integrationer: Fortnox-synk (order, kunder, artiklar, leveranssätt), IMPEX-export, Slack, websocket, schemalagt jobb.

**Inte verifierat (behöver källkod/databas):** hur ordrar märks i Fortnox (kanal, registrerande användare),
kampanjdatamodell, API, autentisering, hur priser räknas. **Ingen ändring görs i B2B-produktion.**

### 2.3 Data som finns / saknas för kraven
| Behov | Status |
|---|---|
| Kundordrar, rader, pris, Vår referens, hela ordern | Finns |
| Kundens prislista + priser per lista | Finns (kräver behörigheten *Pris*) |
| **Kundfakturor / krediteringar** (fakturerad nettoförsäljning) | **Saknas** – kräver behörigheten *Faktura* och ny synk. Tills dess används orderdata och det märks ut. |
| Artikelvikt (kg) | Delvis (Fortnox `Weight`, recept/förpackning). Kg visas bara där underlag finns. |
| Kalkyl/TB | Delvis (receptkalkyl → lagerpris för färdigvaror). Inköpspris från Fortnox. |
| Orderkanal / registrerande användare | Okänd för ordrar utanför appen. Kan härledas först med B2B-kod eller ett fält i Fortnox. |
| Kundfördelning | Fanns på papper → byggs i Fas 1 |
| Budget/mål | Saknas → Fas 2 |

## 3. Arkitekturbeslut

**Rekommendation: Alternativ D nu, B på sikt.**
- ~~B2B förblir kundportal + kampanjer + plock/pack.~~ **Ändrat genom ägardirektivet 2026-12-08:** Portalen ska ersätta gamla B2B-portalen (kampanjer och kundbeställning är redan byggda här). Gamla portalen avvecklas inte förrän motsvarande funktion i Portalen är verifierad, färdigtestad och godkänd. Vi rör fortfarande inte dess produktion.
- Den här appen blir den interna säljplattformen (CRM, kundansvar, analys, orderregistrering, skärmar).
- Gemensam sanning = **Fortnox** (kunder, artiklar, prislistor, ordrar, fakturor). Båda systemen läser därifrån,
  så vi får inga dubbla kund- eller prisregister. B2B-ordrar syns automatiskt här eftersom de hamnar i Fortnox.
- Dubbelordrar undviks genom att vår orderregistrering skriver till Fortnox med idempotensnyckel och
  avstämning (Fas 4) – B2B gör sitt som idag.
- Kampanjer: läs B2B:s kampanjer om/när vi får API/kod; annars egen kampanjtabell med samma artikel-/prisnycklar.
  Bygg inte två kampanjmotorer innan vi sett B2B-koden.
- Gemensam analysmotor (`insikter.py` → på sikt `analys/`): alla vyer och skärmar använder samma funktioner och
  samma nyckeltalsdefinitioner (avsnitt 5).
- AI: SQL/Python för all räkning, AI för resonemang/text. AI får bara sammanställd data. **Skrivrätt (ändrat genom ägardirektivet 2026-12-08):** utgångsläget är fortfarande att AI analyserar, rekommenderar och förbereder. Självständiga åtgärder får bara införas genom den centrala behörighetsmatrisen (tillåten / inom gränser / godkännande varje gång / förbjuden) efter Mattias godkännande per åtgärdstyp. Ingen skrivrätt är aktiverad.

Varför inte bygga om allt i Next.js som B2B? Den här appen har redan Fortnox-synk, behörigheter och analys,
kör utan byggsteg och kan drivas på en vanlig PC. Att flytta funktionalitet till en gemensam plattform (alternativ C)
blir aktuellt först när vi har B2B-koden och vet vad den gör internt.

## 4. Affärsregler (beslutade)

1. **Kundansvar ≠ registrerare ≠ kanal.** Försäljning tillhör kundens *ansvariga säljare* oavsett vem/vad som
   registrerade ordern. Vår referens i Fortnox = registrerare/kontaktperson, inte nödvändigtvis ansvarig.
2. Saknas digital kundfördelning för en kund används Vår referens som *förslag* och det märks ut.
3. Historisk kundfördelning sparas (historiktabell). Historiska analyser använder dagens fördelning tills historik
   finns – märks ut i vyerna.
4. Okänd kanal/registrerare visas som *okänd*. Ingenting hittas på.
5. Rader med 0 kr, kundersättningar (artikel Kunders), korder-raden, emballage 600–610, dolda artiklar/kunder räknas inte.
6. Rabatt = kundens prislista × antal − radens summa. Saknas artikeln i kundens lista räknas radpriset som ordinarie.
7. Säljare bedöms aldrig negativt för att kunden själv beställer.

## 5. Nyckeltalsdefinitioner (gemensamma)
- **Orderingång (kr):** summa orderrader exkl. moms, ej makulerade, efter orderdatum. Efter regel 5.
- **Försäljning (tills fakturor finns):** samma som orderingång men per leveransdatum. Märks "orderbaserad".
- **Fakturerad nettoförsäljning:** fakturor − krediteringar exkl. moms (när faktura-synk finns). Summeras aldrig ihop med ordrar.
- **Aktiv kund:** minst en order senaste 365 dagarna.
- **Artikelplacering:** kund × produktfamilj (varianter 3+nr räknas som samma) med köp senaste 90 dagarna.
- **Ny artikelplacering:** första köpet av en produktfamilj hos kunden inom tillgänglig historik.

## 6. Kompletteringar (integrerade)
- **Design/visualisering (§68–74):** mörk skärmdesign (#101722/#1C2736/#55DC96/#5E9FE8/#A6B5C8), fem skärmlägen, generell skärmplattform, merförsäljningskalkylator, prioritering: kundfördelning → statistik/budget → TV-dashboard → kundkort → merförsäljning → arbetslistor → order …
- **Extern kundportal, kampanjer, klipp:** kundportal med kundpriser, historik, favoriter, kampanj- och klippförsäljning med reservation; adresser b2b/salj/admin/display/api.*
- **Internt först, extern publicering senare (har företräde):** feature flags på nivå alla/kund/kedja/grupp/användare/testkund, alla externa funktioner AV som standard, huvudbrytare, sidan *Extern åtkomst och publicering*, testkund + förhandsgranska som kund, inga Fortnox-ordrar från test.
- **Drift:** dev/test/prod, konfig per miljö, HTTPS, VPN för fjärråtkomst, autostart, backup + återställning, schemalagda jobb, loggning, Git, kontrollerade releaser och återgång. Ingen flytt/DNS/öppna portar utan godkännande.
- **Projektuppföljning:** filerna ovan + /admin/project-status.

## 6b. Lanseringsfaser (enligt beslut)
L1 intern utveckling → L2 intern användning → L3 intern test av kundfunktioner → L4 extern pilot → L5 kampanj/klipp externt → L6 ordinarie kundbeställningar → L7 självservice + AI-rekommendationer. Du bestämmer när varje funktion går vidare.

## 7. Utvecklingsfaser och status

| Fas | Innehåll | Status |
|---|---|---|
| 0 | Granskning, bedömning, plan (detta dokument) | **Klar** 2026-12-04 |
| 1 | Kundfördelning (primär/sekundär/ersättare, distrikt, team, historik), säljarregister kopplat till Vår referens, massfördelning, CSV-import med matchning + förhandsgranskning, export, otilldelade kunder, kundklassificering (auto-förslag + manuell) | **Klar** 2026-12-04 – se §7 |
| 2 | Nyckeltalsmotor (dag/vecka/månad/år/R12, mot föregående år), budget & mål med säsongsfördelning, **live-dashboard** `/display/...` med enhetsparning, skärmprofiler, rotation | Motor + skärmar testade 2026-12-04; admin-UI för skärmar/budget pågår |
| 2b | Projektuppföljning, feature flags, rollmodell (intern/extern), driftförberedelser (konfig, backup, autostart, Git) | Nästa |
| 3 | Kundprofiler, sortimentsluckor mot jämförbara kunder (median), orderbevakning med förväntat datum, riskvärde 0–100, prioriteringsmodell, daglig arbetslista | |
| 4 | Orderregistrering (snabborder, kundpris, utkast, validering, idempotent överföring till Fortnox, avstämning), merförsäljning i ordern | Kräver beslut om Fortnox-skrivbehörighet + testkonto |
| 5 | CRM-aktiviteter, kundbesök, AI-förberedelse, AI-säljcoach (chatt med kontrollerade funktioner), personlig dashboard | |
| 6 | Ledningsdashboard, merförsäljningskalkylator, mätning av realiserad merförsäljning, rapporter, milstolpar/rekord, veckoutmaningar | |
| 7 | Kampanjer (efter B2B-granskning), säsongskalender, geografi/karta, nykundsbearbetning, säljrutter, prognoser | |

## 8. Genomfört

### Fas 1 – Kundfördelning och klassificering (2026-12-04)
- Modul `crm.py`. Tabeller: `crm_sellers`, `crm_assign`, `crm_assign_hist`, `crm_class`.
- Säljare har namn, koppling till användarkonto (valfritt), **Fortnox-referenser** (alias för Vår referens),
  distrikt, team, aktiv.
- Kundansvar per kund: primär, sekundär, ersättare (med slutdatum), distrikt, team, startdatum. Varje ändring loggas
  i historiken (från/till-datum, vem som ändrade).
- Vy **Sälj → Kunder**: sök, filter (säljare, ort, län, kedja, butikstyp, saknar säljare), markera flera,
  tilldela/flytta med förhandsgranskning, 12 månaders försäljning per kund och per portfölj, otilldelade kunder,
  export CSV, import CSV (kundnummer → org.nr → namn+ort; osäkra matchningar godkänns manuellt).
- Klassificering: auto-förslag från kundnamn (ICA Nära/Supermarket/Kvantum/Maxi, Coop/Stora Coop, Willys, Hemköp,
  Handlar'n, Tempo …) och län från postnummer; manuell ändring vinner alltid och märks "manuell".
- Säljaranalysen, trend per säljare och rabatter använder nu **kundansvaret** när det finns; Vår referens bara som reserv (märkt).
- Behörighet: `crm_assign` (fördela kunder) – admin har den automatiskt.

## 9. Öppna frågor till ledningen
1. **B2B-källkod/databas** – var finns den och vem har byggt den? Behövs för kanal-spårning, kampanjer och återanvändning.
2. **Fortnox-behörigheter:** *Faktura* (kundfakturor/krediteringar) för fakturerad försäljning; *Pris* för prislistor;
   senare *Order (skriv)* för orderregistrering. Finns ett test-/sandlådekonto i Fortnox?
3. **Budget 2026/2027** per månad (och per säljare om ni har det) – Excel/CSV.
4. **Kundfördelningen på papper** – som Excel/CSV med kundnummer + säljare, så importeras den direkt.
5. Ska individuella säljarresultat visas på gemensamma skärmar? (Standard: nej, bara team.)

## 10. Kända begränsningar
- Prislistor och priser är dagens; historiska prisändringar finns inte i Fortnox-API:t.
- Försäljning är orderbaserad tills faktura-synk finns.
- Kg beräknas bara för artiklar med vikt.

## 11. Testresultat
- `tools/apitest.py` (regression hela API:t) – ALLT OK efter Fas 1.
- Fas 1: import med exakt/osäker/ingen matchning, massfördelning, historik, export, analyser mot kundansvar – se README.

## 12. Ägardirektiv 2026-12-08 (införs)

Beslutsunderlag från Mattias, VD och ägare, 2026-12-08: "Portalen – Petterssons 4.0. Övergripande vision, ägardirektiv och permanenta utvecklingskrav" (26 avsnitt), med tilläggen om AI-infrastruktur, kunskapsbank, AI Training Center och permanent bevakning av ägardirektiven samma dag.

**Beslutat 2026-12-08:**
- Prioritering: försäljningssystemet är högsta affärsmässiga prioritet. Kritisk säkerhet, risk för dataförlust och stabil drift har alltid företräde. Övrig arkitektur görs parallellt.
- Kontrollerad driftsättning gäller och ersätter "installera direkt" (se CLAUDE.md). Utvecklingen stannar aldrig, driftsättningen kan vänta.
- Portalen ersätter på sikt gamla B2B-portalen, Excel-ringlistor, Excel-produktionsplanering, receptprogram och manuella kvalitetsdokument. Fortnox behålls som ekonomisystem och huvudkälla för bokföring, fakturering, kunder, artiklar och ordinarie prislistor.
- Arkitekturen förbereds för flera livsmedelsbolag och för framtida licensiering, utan att flerbolagsstöd eller licenssystem byggs nu.

**Motsägelser mot tidigare beslut (redovisade för Mattias 2026-12-08):**
1. B2B-portalens roll (avsnitt 3 ovan) – löst: direktivet gäller.
2. AI och skrivrätt (avsnitt 3 ovan) – löst: behörighetsmatris, inget aktiverat.
3. Prioritetsordning – löst genom beslutet ovan.
4. Direktinstallation – löst genom kontrollerad driftsättning.
5. Privat VD- och ägaryta "endast Mattias" – ÖPPEN: dagens behörighetsmodell ger administratörer allt, och databas och säkerhetskopior är okrypterade. Kräver egen behörighetsmodell och kryptering.
6. Parallella planer och uppgiftssystem – PÅGÅR: plandokumenten från 2026-12-08 (central systemadministration; AI-plattform och kunskapsbank) ska föras in här, och AI-planens uppgiftscentral ska bygga på arbetslistan, notifieringscentret och Min arbetsyta.
7. Hårdkodat som direktivet inte tillåter – ÖPPEN: företagsuppgifter på flera ställen, moms 12 % i kampanjregistret, regler om B2B och namn i kod.

**Återstår (inte påbörjat):** inventering per krav (finns / driftsatt / testas / utvecklas / saknas, återanvändning, beroenden, risk, tid, nytta, acceptanskriterier), kravregister med krav-ID, driftsättningskö i Min arbetsyta, uppdaterad prioriterad plan i Min arbetsyta. Direktivet är inget godkännande att starta alla projekt, ändra produktionsmiljön eller aktivera externa integrationer.
