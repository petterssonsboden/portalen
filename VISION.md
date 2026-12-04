# Petterssons 4.0 – långsiktig vision och modulär arkitektur

Uppdaterad 2026-12-04. Underlag: Mattias "Framtida verksamhetsmoduler och modulär systemarkitektur" och "Petterssons Academy".

## Visionen i en mening
Petterssons 4.0 ska på sikt bli det centrala digitala styrsystemet för hela Petterssons Charkuteri – försäljning, produkt, recept, kvalitet, produktion, lager, inköp, spårbarhet, underhåll, kalkyl och personal – i en gemensam applikation med ett gemensamt utseende.

**Försäljningssystemet går först.** Framtida moduler får inte försena det. Nu görs bara det som gör framtida moduler billigare att bygga.

## Moduler
Registret finns i `modules.py` och visas i Utvecklingscentret → Moduler, och i projektstatusen.

| Modul | Status | Vad |
|---|---|---|
| Sales | Aktiv (kärna) | Försäljning, CRM, korder, rabatter, erbjudanden, budget |
| Intelligence | Aktiv (kan stängas av) | AI-analys, ledningsdashboard, prognoser |
| Live | Aktiv (kan stängas av) | Informationsskärmar, kiosk-PC |
| Warehouse | Aktiv (kärna) | Lagersaldo/inventering i dag → inleverans, batch, FEFO, spärrar |
| Recipe | Aktiv (kärna) | Receptregister i dag → versioner, näringsvärde, kötthalt, utbyte |
| Notifieringscenter | Aktiv (kärna) | Gemensamma notiser för alla moduler |
| B2B | Framtida | Kundportal (dagens B2B körs parallellt tills nya är godkänd) |
| Product (PIM) | Framtida | Produktinformation, GTIN, allergener, Validoo |
| Quality | Framtida | HACCP, egenkontroll, avvikelser |
| Compliance | Framtida | Regelkontroll av recept/märkning, bevakning av Livsmedelsverket och EU |
| Production | Framtida | Produktionsplanering |
| Purchasing | Framtida | Inköp och leverantörer |
| Traceability | Framtida | Spårbarhet och återkallelse |
| Maintenance | Framtida | Maskiner och underhåll |
| Cost | Framtida | Produktkalkyler och lönsamhet |
| Label *(förslag)* | Framtida | Etiketter direkt från godkänd data + kontroll |
| Academy | Framtida | Personalutbildning och kompetens |
| Documents *(förslag)* | Framtida | Dokument, versioner, godkännande |

Uppskattningar per modul finns i registret. Ordningen bör följa beroendena:
**Documents → Product → Recipe-utbyggnad → Quality → Warehouse/Traceability → Production → Label/Cost → Compliance → Academy**.
Academy-grunden (register, krav, kompetensmatris, intyg) kan tidigareläggas, eftersom den kräver lite och ger revisionsnytta direkt.

## Arkitekturgranskning – stödjer dagens system framtida moduler?
**Ja, med några förstärkningar.** Dagens system är en modulär monolit: en Python-server, en SQLite-databas och moduler som var för sig har `init()` och `ROUTES`. Det är rätt nivå för ett företag av vår storlek. Mikrotjänster skulle bara öka driftkostnaden.

Det som redan fungerar som gemensam grund:
- **Modulmönstret** (en fil per modul, egna tabeller och rutter, registreras i `server.py`).
- **Behörigheter** per sektion i `PERM_DEFS`. Nya moduler lägger till en egen sektion.
- **Designsystemet** `static/ps-ui.css` och displaymotorn (skärmprofiler och vyer). Nya skärmtyper är nya vyer.
- **Utvecklingscentret och projektstatusen**, där nya moduler följs upp automatiskt.

Detta har förberetts nu (2026-12-04):
1. **Moduladministration** (`modules.py`). Modulerna slås av och på i utvecklingscentret, och spärren gäller på servern (API och sidor), inte bara i menyn. Kärnmoduler kan inte stängas av. Planerade moduler kan inte slås på, så det finns inga tomma sidor.
2. **Notifieringscenter** (`notify.py`). Det består av en gemensam kö med prioritet, ansvarig, sista datum, status och historik. Dubbletter slås ihop via en nyckel, och notiser stängs av sig själva när orsaken försvinner. Klockan sitter i sidhuvudet. De första notiserna gäller Fortnox-fel och budget som väntar på aktivering.

Det här bör ändras eller beslutas tidigt, men byggas först när modulen startar:
- **Gemensam ändringslogg (audit).** I dag har varje modul sin egen logg (budget, kundansvar, moduler). Innan Quality, Recipe-godkännande och Academy byggs införs en gemensam `audit_log`: vem, när, vad, före och efter, samt godkännande. Det är ett krav för livsmedelssäkerhet och GDPR.
- **Gemensamt artikelregister.** Artiklar finns i dag i lagret (`items`), i Fortnox (`fx_*`) och som ingredienser i recept. Före PIM ska ett artikel-id knyta ihop dem. Huvudkällor anges nedan.
- **Personalregister.** Användare (inloggning) och personal (kompetens) ska vara skilda saker, eftersom alla anställda inte loggar in. Det införs med Academy eller Quality.
- **Kundportalen** får ett eget API-namnområde (`/api/portal/*`) med en tillåtelselista. Känsliga moduler (recept, kalkyl, kvalitet, personal) är märkta `sensitive` i registret och exponeras aldrig externt.
- **Databasen.** SQLite räcker för internt bruk med tiotals användare. Mobilregistrering i fabriken (HACCP, inleverans) ökar antalet skrivningar. Om det blir trångt flyttas databasen till PostgreSQL; datamodellen är vanlig SQL och kan flyttas. Inget beslut behövs nu.
- **Filer** (intyg, bilder, certifikat) ska lagras som filer med referens i databasen, inte som blob i tabeller. Det införs med Documents.

## Huvudkälla per typ av data
| Data | Huvudkälla | Kommentar |
|---|---|---|
| Kunder, order, fakturor, kundpriser | Fortnox | Läses in, skrivs aldrig utan godkännande |
| Bokföring, leverantörsreskontra | Fortnox | |
| Kundansvar, klassning, budget, mål | Petterssons 4.0 | |
| Artikelnummer, försäljningspris | Fortnox | |
| Produktdata (GTIN, ingredienser, allergener, näring, förpackning) | Petterssons 4.0 (PIM) | Validoo är publiceringskanalen |
| Recept, receptversioner | Petterssons 4.0 | Ersätter Excel-receptassistenten |
| Kvalitet, HACCP, avvikelser, kontroller | Petterssons 4.0 | |
| Lagerplats, batch, spärrar | Petterssons 4.0 | Lagervärdet i bokföringen kommer från Fortnox |
| Personal, kompetens, intyg | Petterssons 4.0 | Personuppgifter, styrs av GDPR |
| Lagregler och gränsvärden | Petterssons 4.0 (regelbibliotek) | Godkänns av kvalitetsansvarig, med källa |

## Validoo och GS1 – vad som krävs
- Validoo drivs av GS1 Sweden. Som leverantör behöver ni avtalet **Validoo Supplier** (eller DataEntry), en GLN och GTIN-nummer från ett GS1-företagsprefix.
- Det finns ett REST-API för att publicera och validera artikelinformation, och för att ta emot sin egen information system-till-system. API-åtkomst kräver att man är kund och godkänner GS1:s API-villkor.
- GS1:s kvalitetssäkringsprocess (mätning och foto av varuprov) görs i Validoos gränssnitt och kan inte göras via API.
- Förslag: börja med att **läsa** er egen information från Validoo och jämföra den med Fortnox och det egna systemet. Publicering via API kommer först när PIM är godkänd. Det kräver Mattias beslut och kontroll av avtalet.

## Regler som gäller alla framtida moduler
- AI hittar aldrig på lagkrav, gränsvärden, doseringar, kemikaliehalter, kontakttider eller maskininstruktioner. Beräkningar görs med dokumenterade regler i kod, med angiven källa.
- Grön kontrollstatus är aldrig en garanti för att alla regler följs. Grått betyder att underlaget inte räcker.
- AI får inte ändra godkända recept, frisläppa spärrade partier, godkänna avvikelser, publicera produktinformation eller utbildningar, eller genomföra affärskritiska transaktioner.
- Nya regler, recept, utbildningar och översatta säkerhetsinstruktioner godkänns av ansvarig person innan de används.
- Personuppgifter skickas inte till AI-tjänsten när de inte behövs.
- Recept, råvarupriser, kalkyler, kvalitet och personal är känsliga uppgifter och visas aldrig i kundportalen.

## Petterssons Academy – sammanfattning av kraven
- Kompetensprofil per medarbetare: anställning, befattning, avdelning, uppgifter, interna och externa utbildningar, intyg med giltighet, maskinbehörigheter och en individuell plan.
- Krav per befattning och arbetsuppgift (produktion, rengöring, lager, kvalitetsansvarig). Nyanställda får automatiskt ett förslag på introduktionsplan.
- Ett utbildningsbibliotek inom livsmedelssäkerhet, rengöring, charkuteriproduktion, lager och arbetsmiljö. Det anpassas till era egna maskiner, kemikalier och rutiner. Doseringar och kontakttider hämtas bara från godkända dokument.
- AI-genererade kurser och prov har källor, version och granskningsdatum. De skiljer på lagkrav, rekommendation och intern rutin, och godkänns innan de publiceras.
- Kunskapsprov:
  - Det finns frågebank, krav för godkänt och ett begränsat antal försök.
  - Vissa säkerhetskritiska frågor är obligatoriska.
  - Fel svar visar en förklaring.
- Internt intyg som PDF, med unikt nummer och utbildningsversion. Det hålls tydligt isär från externa certifikat och formella behörigheter.
- En kompetensmatris med statusar och filter, som kan exporteras till Excel och PDF.
- Kopplingar till andra moduler:
  - Regelbevakning: förslag på utbildningar som påverkas. Kvalitetsansvarig avgör vem som ska utbildas om.
  - Avvikelser: möjligt utbildningsbehov. Systemet antar aldrig automatiskt att utbildningsbrist är orsaken.
  - Maskinregister och produktionsplanering: vem som är behörig.
- Revisionsrapport till PDF och Excel.
- Utbildningsdashboard med aggregerade siffror. Individuella resultat visas bara för behöriga.
- GDPR:
  - Rollbaserad åtkomst och ändringshistorik.
  - Lagringstider och gallring.
  - Export av personuppgifter.
  - Dataminimering mot AI.

## Egna förslag (CTO-bedömning)
1. **Label: etiketter direkt från godkänd data.** Felmärkning med allergener är den vanligaste orsaken till återkallelser av livsmedel. När ingredienser och allergener kommer från godkänt recept och PIM, och etiketten skannas mot produktionsordern, försvinner manuell inskrivning helt.
2. **Simulerad återkallelse med tidtagning.** Den görs varje halvår, och tiden från batchnummer till färdig kundlista mäts. Det ger konkret revisionsnytta och avslöjar luckor i spårbarheten.
3. **Temperaturlarm till notiscentret.** Celsiview finns redan. Ett gränsvärde som överskrids blir en kritisk notis med ansvarig person och en kvittens som loggas.
4. **"Kort datum"-motor.** Den kopplar FEFO-lagret till Erbjudanden och Klipp: varor som riskerar för kort hållbarhet föreslås automatiskt till kunder som brukar köpa dem. Spärrade partier kan aldrig erbjudas.
5. **Råvaruprisvakt.** När ett inköpspris ändras räknas påverkade recept och produkter om, och säljaren ser rekommenderat lägsta pris utan att se kostnaden.
6. **Revisionsläge.** En knapp som tar fram allt en revisor brukar fråga efter: HACCP-plan, senaste kontroller, avvikelser och åtgärder, utbildningsmatris, kalibreringar, leverantörscertifikat och återkallelsetest.
7. **Mobilt fabriksläge.** Stora knappar, inloggning med kort eller PIN, och fungerar med handskar. Det används för kontroller, inleveranser och avvikelser.
8. **Energi per sats** för rök- och kokskåp. Energi blir en växande kostnadspost, och den hör hemma i Cost-modulen.

## Utvecklingsstrategi
Försäljningsutvecklingen (V1–V4) fortsätter enligt `PROJECT_PLAN.md`. Framtida moduler finns i registret, i utvecklingscentret och i projektstatusen, men räknas inte in i färdiggraden. När Mattias säger "starta modul X" gäller följande:
- modulen får uppgifter i `devtools/build_status.py`;
- den gemensamma grunden (audit, personalregister och artikelregister där det behövs) byggs först;
- status ändras till aktiv i `modules.py` när det första testade momentet finns.

## Effektivisering – analys av de 15 förslagen (2026-12-04)
| # | Funktion | Finns redan | Plan | Insats | Nytta |
|---|---|---|---|---|---|
| 2 | Bevakning av uteblivna beställningar före orderstopp | **Ja** – ringlistans fack "Risk", "Redan beställt" och orderkontrollen per leverans | – | – | Hög |
| 3 | Leveranskontroll per transportavgång | **Delvis** – nedräkning per orderstopp och leveransform | Utöka med avgångstid när utleveranser registreras | 1 d | Hög |
| 4 | Semesterersättare, sjukfrånvaro, överlämning | **Delvis** – tillfällig defekteringsansvarig, massändring, överlämning i kön | Frånvarokalender per person | 1–2 d | Medel |
| 8 | Telefonintegration | **Delvis** – klickbara nummer, kontaktregistrering, samtalstid (uppskattad) | Telefonsystemets API när det är känt | 2 d + leverantör | Medel |
| 15 | Central notifieringsmotor | **Ja** – notify.py (dedup, ansvarig, prioritet, åtgärd, status) | Fler källor ansluts | – | Hög |
| 13 | Kontrollcenter | Nej (notiser + arbetsyta finns) | V2 – rollanpassad vy över notiser, risker, uppgifter, möjligheter | 4 d | Hög |
| 1 | Avvikelsekontroll av ordrar | Nej | V2 – regler i kod: saknad standardartikel, kvantitet/värde utanför normalintervall, möjlig dubblett | 3 d | Hög |
| 5 | Kampanjbevakning | Nej (kampanjmodul V3) | V2/V3 | 3 d | Medel |
| 7 | Ordermejl → orderutkast | Nej | V2 efter orderregistrering; kräver mejlkonto + godkännande | 6 d | Mycket hög |
| 11 | Kundkalender | Delvis (paus per profil) | V2 | 2 d | Medel |
| 14 | Nyttodashboard | Delvis (undvikna samtal, uppskattad tid på skärmen) | V2 – uppmätt vs uppskattat | 3 d | Medel |
| 6 | Orderprognoser | Delvis (budgetmotorns prognos per månad) | V4/Planning – per artikel/kund/leveransdag | 5 d | Hög (produktion) |
| 9 | Reklamationsregister | Nej | Med Quality | 3 d | Medel |
| 10 | Lönsamhet per kund/leverans | Nej (kräver fraktkostnad och kalkyl) | Med Cost | 4 d | Hög |
| 12 | Röstanteckningar | Nej | V4 | 3 d | Låg–medel |

**Rekommenderad ordning:** Kontrollcenter + avvikelsekontroll (V2) → ordermejl till orderutkast (efter orderregistrering) → kundkalender → nyttodashboard → prognos/Planning. Beslutet ligger i Min arbetsyta.

**Egna förslag (verksamhetsutveckling):**
- **"Beställer själv"-läge.** Kunder som nästan alltid har beställt innan vi ringer flyttas till bevakning: de ringas bara om ingen order har kommit en viss tid före orderstopp. Mönstret syns redan i ringlistans förslag. Det frigör tid för aktiv försäljning.
- **Fast ordermall med godkännande.** För stående beställningar (t.ex. "Lägg in 2004 20 kg varje vecka") skapas ett orderutkast automatiskt, som en människa godkänner med ett klick när orderregistreringen finns.
- **Orderstoppsmeddelande till kund.** Före helgdagar skickas ett SMS eller mejl med ändrade beställningstider. Det kräver beslut eftersom det är kundkontakt.
- **Defekteringens kvalitetsmått.** Missade orderstopp och kompletteringsordrar följs upp i stället för antal samtal, så att rätt beteende premieras.

## Planning & Purchasing (2026-12-04)
Mattias planerar normalt nästa veckas produktion på torsdag eller fredag. Planning ska förbereda det mötet automatiskt och upptäcka materialbrister innan det är för sent att beställa.
- **Byggs i ordning efter beroenden:**
  1. Försäljningsprognos. Budgetmotorns prognos byggs ut per artikel och vecka, och bekräftade ordrar skiljs från prognos.
  2. Recept med materiallistor (BOM) och enheter.
  3. Leverantörsregister.
  4. Lager och inleveranser.
  5. Preliminär produktionsplan.
  6. MRP.
  7. Inköpsförslag och inköpskalender.
  8. Utfall.
  9. Kapacitet.
  10. AI-förklaringar.
- **Deterministisk kod** används för materialåtgång, lagersaldon, enhetsomräkning och inköpsbehov. AI förklarar beräkningarna men hittar aldrig på saldon, priser eller ledtider.
- **Inga verkliga inköp eller lagertransaktioner** görs utan godkännande. Spärrat eller utgånget material räknas aldrig som tillgängligt.
- **Fortnox.** Leverantörer och leverantörsfakturor hämtas redan; artikelregistret finns. Inköpsordrar i Fortnox kräver behörighet och beslut.


## Petterssons Profit Intelligence (beslutad 2026-12-04)
Mål: öka bruttovinst och täckningsbidrag med verifierad effekt.
- **Princip:** deterministiska beräkningar för alla nyckeltal; AI för analys och förslag. Varje siffra har en källa. Inget ändrar priser, recept eller planer automatiskt.
- **Steg 1 (klart):** kalkylerad bruttovinst per artikel och kund, möjligheter, förbättringslista, simulator, AI-frågor och underlag.
- **Steg 2:** redovisad bruttovinst ur bokföringen, bruttovinstbudget, avvikelseanalys per volym, pris, mix, råvara och rabatt.
- **Steg 3:** kampanjer, full kundlönsamhet och lönsam merförsäljning i ringlistan.
- **Steg 4:** batch, maskin, övervikt och svinn. Kräver Production, Warehouse och vågdata.

Saknat underlag ligger i beslutskön (d-profit-*).
