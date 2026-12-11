# CHANGELOG – Petterssons 4.0

## 2026-12-11 – del 120: Övningsföretaget godkänns per databasnummer

- Mattias övningsföretag i Fortnox heter "ORDER - PETTERSSONS CHARKUTERI I BODEN AB" och nekades av namnskyddet.
  Nu: Petterssons riktiga Fortnox-databas **1637804** (fx_tenant_id i produktionen) stoppas alltid på testkopian. Ett företag
  som liknar Petterssons släpps igenom först när en administratör har godkänt just den databasen (Fortnox → Anslutning →
  Godkänn som övningsföretag; loggas i säkerhetsloggen). Databas 1637804 kan aldrig godkännas.
- **Beslut av Mattias 2026-12-11 07:37:** "Till övningsföretaget Order - Pettersson godkänner jag skrivning." Gäller bara
  testkopian på servern och bara övningsföretaget. Orderskrivning till Petterssons riktiga Fortnox är fortsatt avstängd
  (beslutet 2026-12-08 gäller).
- Test: test_fortnox_testforetag.py (17 kontroller).

## 2026-12-11 – del 119: Knappen Hämta ny version, svart rand på testkopian, felet vid Fortnox-koppling står kvar

- **Hämta ny version** (Systemadministration → Hämta ny version, `/admin/uppdatering`, uppdatering.py): bara för administratörer
  och bara på servern (LAGER_UPDATE_TRIGGER). Knappen lämnar en signalfil; servern (systemd portalen-uppdatera.path) hämtar
  från GitHub med sin läsnyckel och startar om om något är nytt. Portalen får inga rättigheter att hämta kod eller starta om
  sig själv. På kontoret står att knappen inte är tillgänglig.
- Testkopian hämtar dessutom själv från GitHub var tionde minut (portalen-uppdatera.timer). Gäller bara testkopian.
- **Svart rand** överst på alla sidor när LAGER_BANNER är satt (testkopian på GleSYS). Kontoret: ingen rand.
- När kopplingen till Fortnox misslyckas står felet kvar i en röd ruta under Fortnox tills man stänger den (förut en
  toast som försvann innan man hann läsa).
- test_saljplan fryser "i dag" till testdatans ringdag (testet hade börjat fallera av sig självt när datumet passerat).
- Berörda moduler: server.py (sidservering, ny modul), systemadmin, sysmap, index.html (Fortnox-felet), drift/glesys.
- Test: test_uppdatering.py (9 kontroller). Hela sviten 76/76.

## 2026-12-10 – del 118: Testkopian på servern kan kopplas till övningsföretaget i Fortnox

- Ny inställning för testkopian på GleSYS-servern: `PS_FORTNOX_TEST=1` (bara tillsammans med utvecklingsmiljön). Då får
  Portalen läsa från och skriva till **Mattias övningsföretag** i Fortnox, så att orderskrivningen kan provas på riktigt.
- Skydd: före varje skrivning kontrolleras företaget i Fortnox. Är det Petterssons Charkuteri i Boden AB (org.nr
  556508-1428, eller namnet) – eller går det inte att kontrollera – stoppas skrivningen. Kopplingen till Petterssons riktiga
  Fortnox nekas redan när den görs. Produktionen på kontoret påverkas inte: där verkar inställningen inte.
- Startmeddelandet visar 127.0.0.1 när Portalen bara lyssnar lokalt (bakom webbserver eller tunnel).
- Installationsskriptet för servern (drift/glesys/installera_test.sh) hämtar programmet från GitHub med en nyckel som
  bara kan läsa, och slår på övningsföretaget.
- Test: test_fortnox_testforetag.py (13 kontroller).

## 2026-12-10 – del 117: Rättningar efter den oberoende säkerhetsgranskningen

Granskningen (en separat session, 2026-12-10) hittade 3 allvarliga och 11 mindre brister. Alla nedan är rättade och har tester i
test_sakerhet.py (62 kontroller). Inget är publicerat.
- **F1 Inställningarna läckte nycklar:** `/api/settings` gav hela inställningstabellen (Fortnox, e-post, AI, Celsiview) till alla
  med lagrets admin-behörighet. Nu bara lagrets fyra egna inställningar – till alla, även admin.
- **F2 Glömt lösenordet kunde kapas:** en ny begäran avbröt den som väntade, och administratören kunde inte se vilken som var äkta.
  Nu visas en kontrollkod på skärmen där begäran skickades; administratören måste skriva in den för att godkänna. Begäranden
  avbryter inte varandra, och okända användarnamn ger samma svar som riktiga. **I Publikt läge är Glömt lösenordet avstängt**
  (administratören återställer i stället) – kan slås på igen med inställningen `reset_self_service`.
- **F3 Skärmkopplingen kunde frysa Portalen:** väntetiden efter fel kod låg inne i databaslåset. Nu utanför, högst 10 fel per
  adress, och efter 20 fel totalt måste en ny kod skapas.
- **F4 Konton kunde låsas ute med flit:** spärren gäller nu konto+adress (kund 5, personal 10 fel). Gissas det från många adresser
  (kund 20, personal 30) släpps bara adresser in som kontot använt förut, eller den som har rätt kod från appen.
- **F5:** Publikt läge går bara att slå på över HTTPS via webbservern. Varning vid start om LAGER_TRUSTED_PROXY saknas. Med
  LAGER_TRUSTED_PROXY lyssnar Portalen bara på 127.0.0.1 (kontoret: oförändrat).
- **F6:** Tvåsteg obligatoriskt för admin och ledning (Mattias 2026-12-10: "bara för ledning och admin"). Publikt läge går inte
  att slå på medan någon av dem saknar det. Efteråt behöver en ny administratör en **inställningskod** från en annan administratör
  för att koppla sin telefon – lösenordet räcker inte. `--reset-admin` nollställer också tvåsteget och skriver ut en kod.
- **F7:** Byte av lösenord eller tvåsteg loggar ut kontots andra inloggningar. Kodfälten för inloggade spärras efter 10 fel.
  Byte till ny telefon kräver koden från den gamla.
- **F8:** Försök räknas innan lösenordet prövas (samtidiga gissningar får inte fler försök), och samma appkod kan inte användas i
  två samtidiga inloggningar.
- **F9:** Order- och makuleringsmejl skickas utanför databaslåset (en långsam e-postserver fryser inte Portalen).
- **F10:** Serverfel visar inga detaljer, negativ längd avvisas, anslutningar som slutar skicka stängs efter 2 minuter.
- **F11:** Räknarna för spärrar rensas och växer inte utan gräns.
- **F12:** Inloggningsnycklar sparas bara som hash (**alla loggas ut en gång vid installationen**). Lösenord från första start och
  `--reset-admin` skrivs bara till konsolen, inte till loggen. Servermallen: `UMask=0077`.
- **F13:** Bilagor från leverantörsfakturor visas i webbläsaren bara som png/jpeg/gif/webp/pdf; allt annat (t.ex. svg) laddas ned.
- **F14:** Tillfälliga lösenord längre (5 bokstäver + 4 siffror); nytt lösenord får inte vara samma som det gamla.
- Kund kan inte få se en annan kunds kampanjorder genom att återanvända en ordernyckel.
- Kvar, inte rättat: krav på färsk appkod för att ladda ned säkerhetskopian, egen skrivskyddad programmapp på servern (står i
  drift/glesys/README.md), och de delar granskningen inte hann gå igenom (affärslogiken i de flesta moduler, filimporter, last).

## 2026-12-10 – del 116: Säkerhet inför publicering (GleSYS-planen, steg 1)

- Inget är publicerat och inget ändras på kontoret: allt nedan som bara gäller servern är avstängt tills en administratör slår på
  **Publikt läge** (Systemadministration → Säkerhet och tvåstegsinloggning, `/admin/sakerhet`), på flyttdagen.
- **Tvåstegsinloggning** (kod från Microsoft/Google Authenticator, med QR-kod att skanna) och tio reservkoder som visas en gång och
  sparas som hash. Alla i personalen kan slå på det själva redan nu. I Publikt läge är det obligatoriskt för administratörer och
  ledning (Mattias: "två steg admin och ledning"): den som saknar det skickas till inställningen och når inget annat. En kod kan inte
  användas två gånger. Admin kan återställa för någon som tappat telefonen (personen loggas ut). Publikt läge går inte att slå på
  utan egen tvåstegsinloggning.
- I Publikt läge måste personalens egna lösenord ha minst 12 tecken (kunder 10 som förut).
- **Spärr per personalkonto**: 10 fel på 15 minuter, även från olika adresser (kundkonton hade redan 5).
- **Riktig besökaradress** bakom webbservern: X-Forwarded-For litas bara på från adressen i `LAGER_TRUSTED_PROXY` (på servern
  127.0.0.1). Utan den går det inte att förfalska sin adress. Gäller inloggning, glömt lösenord, skärmkoppling och säljerbjudanden.
- **Inloggningskakan blir Secure och HSTS skickas** bara när webbservern säger HTTPS; över vanlig HTTP på kontoret som förut.
- **Skyddsrubriker** på alla svar: innehållspolicy (bara Portalens egna filer), ingen inbäddning på andra sajter, ingen MIME-gissning,
  inga hänvisningsadresser ut. Testet går igenom Portalens sidor och kontrollerar att policyn inte stoppar något.
- Säkerhetssidan visar också misslyckade inloggningar och en säkerhetslogg. Lösenord, nycklar och koder skrivs aldrig i loggen.
- Mallar för servern i `drift/glesys/` (Caddyfile, systemd-tjänst som bara lyssnar på 127.0.0.1, ordning för flyttdagen).
  Inga DNS-ändringar, inga portar.
- Ny modul sakerhet.py och qrkod.py (QR-kod utan externa paket). Test: test_sakerhet.py (44 kontroller).

## 2026-12-10 – del 115: Överskott läggs upp som kampanjlistorna

- Mattias: "Hur man lägger upp överskott vill jag ska vara lite mer som när man gör kampanjlistorna." Sälj → Överskott är nu en tabell:
  skriv artikelnumret på sista raden, fyll i de gula rutorna (antal, bäst före, sista dag, lägsta pris eller högsta rabatt, kundpris,
  kedjor, meddelande) – varje ruta sparas när du lämnar den, Enter går till nästa rad i samma kolumn.
- En ny rad är ett **utkast** (förifyllt: en back, sista dag om en vecka, lägsta pris 80 % och kundpris 90 % av artikelkortets pris)
  och syns för kunderna först när **Aktiv** bockas i. Sålt och kvar visas på raden. "Mer" öppnar order, logg, enskilda kunder och
  avsluta. Rad utan order kan tas bort; rad med order avslutas i stället. Formuläret finns kvar som "+ Med formulär".
- Regler som förut: kundpris aldrig under gränsen, servern stoppar fel och rutan markeras röd.
- Test: test_overskott.py (32 kontroller, bl.a. att ett artikelnummer ger en rad även om webbläsaren skickar ändringen två gånger).

## 2026-12-10 – del 114: Säljmöte – veckans möte på en sida

- Ny sida **Sälj → Säljmöte** (/saljmote) per vecka (bläddra bakåt/framåt, skriv ut):
  - **Förra veckans försäljning** per säljare (totalt, kampanj/KORDER, övrigt, antal order, öppnade kunder, kontakter) – ur säljaktiviteten.
  - **Kampanjveckor** de kommande tre veckorna med varor och kampanjorder i Portalen (varnar för utkast och veckor utan varor).
  - **Produktionsbesked** för mötesveckan och nästa: varor med prognos eller kampanj som saknar besked, och bokat över besked.
  - **Listningar att följa upp**, **öppna ärenden** (livsmedelssäkerhet och försenade först), **marknadsplanen** två veckor fram och **aktiva överskott**.
  - **Beslut och att göra**: punkter med ansvarig och klart-datum. Öppna punkter från tidigare möten följer med tills de bockas av; vem och när sparas.
- Inget räknas på nytt – sidan hämtar ur modulerna som redan finns. Lagersaldot används inte. Inget skrivs till Fortnox.
- Ny tabell sm_points. Behörighet: sälj, ringlista och ledning. Test: test_saljmote.py (12 kontroller).

## 2026-12-09 – del 113: Överskottsfliken ser inte längre ut som Direktorder

- Mattias: "förstod inte riktigt överskottet, såg precis ut som direktorder". Fliken Överskott visar nu först överskotten som tydliga
  kort (namn, pris med överstruket ordinarie pris, kvar, bäst före, sista dag, för personalen lägsta pris) med en Beställ-knapp.
  Orderbilden visas först när man valt ett överskott. Finns inga överskott står det så, och personalen får en länk för att lägga upp ett.
  Sidrubriken heter Överskott på den fliken.
- Test: test_overskott.py (24 kontroller).

## 2026-12-09 – del 112: rättat – Shoppen kraschade för kunder med eget emballage

- **Fel:** sortimentet och förslagen gav fel 500 för kunder som har EMBALLAGE på kundkortet (kundens emballage kom tillbaka som en
  databasrad, och koden läste den som en ordbok). Testkunderna saknade emballage, så testet fångade det inte. Rättat i shoppen.py (en rad).
- **Test:** test_shoppen.py har nu en kund med EMBALLAGE på kundkortet och kontrollerar att emballaget inte visas i sortimentet
  (testet fallerar mot den gamla koden). 18 kontroller.

## 2026-12-09 – del 111: kunderna ser Manuell order, säljarna Direktorder

- Mattias: "De som benämns direktorder ska endast säljarna se – manuell och kampanj ska kunderna se." En kundinloggning ser nu knappen och
  sidan som **Manuell order** (sök artikel och lägg till rader), personalen ser **Direktorder** som förut. Samma sida och samma regler;
  bara namnet skiljer. Gäller knapparna på Beställ kampanjer, Direktorder/Manuell order, Överskott och Shoppen.
- Test: test_shoppen.py (18 kontroller).

## 2026-12-09 – del 110: Shoppen – hela sortimentet som en webbshop

- Ny sida **Shoppen** (/shoppen) med egen knapp bredvid Beställ kampanjer, Orderhistorik, Direktorder och Överskott – för personal och
  kundinloggning. Hela sortimentet med kundens priser (prislistan, annars artikelkortet), grupperat på produktgrupp och undergrupp ur
  CATEGORY, antal i back, LÖSVIKT/Viktig-märkning, överskott på varan och hur ofta kunden köpt den senaste halvåret.
- **+ och −** ändrar en back i taget (antal i back), antalet går också att skriva. **Favoriter** (hjärtat) sparas per kund. Filter: Alla,
  Favoriter, Tidigare köpt, Kundvagn och varje produktgrupp, plus sök.
- **Kundvagnen** med merförsäljning som i en webbshop: "Andra köper också" (varor som oftast ligger på samma order som det i vagnen),
  "Ni brukar köpa" (beställt minst två gånger senaste halvåret) och aktuella överskott – räknat ur Fortnox-ordrarna, ingen AI gissar.
- **Kassan är direktordern**: raderna förs över dit och ordern följer samma regler (leveransdagar, emballage, referenser, mejl till
  orderkontoret). Inget skrivs till Fortnox. Lagersaldot används inte.
- Kundinloggningen får tre nya rutter (sortiment, favorit, förslag) – alltid den egna butiken; godkända i test_sysmap.
- Ny tabell shop_fav. Test: test_shoppen.py (16 kontroller).

## 2026-12-09 – del 109: Överskott – egen ordertyp med egen knapp

- Ny sida **Sälj → Överskott** (/overskott): lägg upp ett överskott med artikel, antal, bäst före, sista beställningsdag, vilka kedjor
  (prislistor) eller kunder som får se det och en **prisgräns** – antingen **lägsta pris** i kr eller **högsta rabatt** i % på kundens
  vanliga pris – samt kundens pris när kunden beställer själv (aldrig under gränsen). Listan visar sålt, kvar, order och logg.
- **Egen knapp "Överskott"** bredvid Beställ kampanjer, Orderhistorik och Direktorder (för personal och kundinloggning), med antalet
  aktiva överskott. Fliken visar överskotten och bygger en order med bara överskottsrader (plus kundens emballage).
- Beställningen sparas som **direktorder**: kundens leveransdagar, emballaget först, Vår/Er referens, mejl till orderkontoret. Säljaren sätter
  priset per rad men **aldrig under gränsen** – servern stoppar det. Kunden får alltid kundpriset. Antalet räknas ned med order som inte är
  makulerade; det går inte att sälja mer än som finns. En makulerad order lämnar tillbaka antalet.
- Ordern får märkningsraden **OORDER (Överskottsorder)**, pris 0, som KORDER för kampanjer. Sidan varnar så länge artikeln saknas i Fortnox.
- Ingenting skrivs till Fortnox. Lagersaldot används inte. Nya tabeller ovs_offers och ovs_log, ny kolumn do_rows.offer_id (additivt).
- Rättat på direktordern: en rad kunde ritas om två gånger samtidigt (blur och change) och ge ett JavaScript-fel.
- Kundinloggningen får en ny rutt, GET /api/overskott/kund (bara den egna butikens överskott, utan prisgränser) – godkänd i test_sysmap.
- Test: test_overskott.py (24 kontroller); test_direktorder och test_kampanjorder oförändrat gröna.

## 2026-12-09 – del 108: temperaturvyn får skyltens färger

- Vyn Temperaturer i skärmprofilerna har nu samma färger som temperaturskylten: **grön** kant när allt är OK, **orange** bakgrund och
  siffra när värdet bevakas, **röd** pulserande ruta vid larm, grå vid ingen kontakt. Statusorden visas som färgade märken.
- Källraden längst ned säger "Källa: Celsiview" på temperaturvyn. Test: test_display_temps.py (11 kontroller).

## 2026-12-09 – del 107: Modultest av leveransberäkningen + helgdagsfel rättat (nattpass kväll, installerat 2026-12-09 19:40)

- **Varför:** `delivery.plan` räknar ut nästa utleverans, kundens sista beställningstid, "ring senast" och grön/gul/röd i ringlistan, men hade
  inga egna tester (bara massändringen av formerna, test_leverans_bulk). Passet tog en uppgift som inte rör filerna som skiljer sig mellan
  utvecklingsmappen och produktionen (server.py, sysmap.py, ringlista.py, display.py, skylt.py, static m.fl. – synk väntar, se del 100).
- **Nytt:** `devtools/tests/test_leveransplan.py` (38 kontroller, egna påhittade former i en tillfällig databas, datum i 2027): arbetsdagar och
  helgdagar (trettondagen, påsk, midsommar, jul), Fortnox-matchning fx_match, nästa utleverans, sista beställningstid dagen före, säkerhetsmarginal,
  ok/warn/urgent/passed, kundundantag och önskad ringtid, kundprofilens utleveransdagar/ledtid före formens, leveranskalendern (stängt, utkast
  gäller inte, semester för alla former, flyttad och extra utleverans) och saknade uppgifter (markeras, gissas aldrig). Inlagt i `run_tests.py`.
- **Fel rättat (delivery.py, en rad):** när formen saknar ledtid härleds leveransdagen från kundens leveransdagar – den kunde då hamna på en
  helgdag (utleverans torsdag före påsk + kund som tar emot fredagar → långfredagen). Nu krävs en arbetsdag, som i fallet med ledtid.
- **Beroendeanalys:** `delivery.plan` används av ringlista.py (ringlistan, dagens plan, säljplan), saljplan.py, display.py, fortnox.py och server.py.
  Ändringen påverkar bara fältet `delivery_date` i fallet "ledtid saknas + kundens leveransdagar finns" (märkt med varning). Matchningen mot
  Fortnox-ordrar använder `departure` och påverkas inte. Ingen databasändring, inga Fortnox-anrop, inga nya rutter.
- **Test:** test_leveransplan.py 38/38 (37/38 mot gamla delivery.py – helgdagsfelet); run_tests.py 65/65 (före ändringen 64/64).
- Modell: Opus (nattpass).

## 2026-12-09 – del 106: temperaturer – larm större och batterivarning

- Vyn Temperaturer: mätplatser i **larm visas först och dubbelt så breda** (med större siffror), sedan "bevakas", sedan övriga i skyltens ordning.
- **Lågt batteri** (Celsiviews flagga f_lb på mätplatsen) visas som "🔋 BYT BATTERI" på givaren, i vyn och på temperaturskylten, och antalet
  i vyns rubrik. Firmware-status finns inte i Celsiviews dokumenterade API och visas inte.
- Test: test_display_temps.py (8 kontroller).

## 2026-12-09 – del 105: vyn Temperaturer i skärmprofilerna

- Ny vy **Temperaturer (Celsiview)** att välja i skärmprofilerna, även i vanliga (inte privata) profiler. Den roterar med de andra vyerna.
- Samma mätplatser, ordning, dolda platser och hämtning som temperaturskylten. Rött "FÖR VARMT/FÖR KALLT" vid larm, orange "BEVAKAS" när
  larmfördröjningen inte gått ut, grått "INGEN KONTAKT". Antal larm visas i rubriken. Testläge märks tydligt.
- Temperaturskylten (/skylt.html) finns kvar som förut. Test: test_display_temps.py (6 kontroller, testläge utan nätverk).

## 2026-12-09 – del 104: Celsiview i Systemadministrationen och felloggning

- Ny rad **Integrationer → Celsiview (temperatur)** i Systemadministrationen. Sökbar på celsiview, celsicom, temperatur, kyl, frys, givare och
  api-nyckel. Länken (?open=celsiview) öppnar dialogen med Application Key och Client Key direkt. Inget annat ändras.
- **Temperaturskylten loggar fel från Celsiview** i logs/app.log ("Temperaturskylt: …"), en gång per nytt fel, och när Celsiview svarar igen.
  Celsiviews egen förklaring ur felsvaret visas i dialogen och loggen; nycklarna skrivs aldrig ut. Loggen säger om Client Key skickades.
- Test: test_nav.py (två nya kontroller), test_skylt_logg.py (nytt, utan nätverk).

## 2026-12-09 – del 103: etapp 7b – tester och godkänd produkttext

- **Marknadsplan → Tester**: rubrik, hypotes, period, artiklar eller produktgrupp, testbutiker och jämförelsebutiker (en butik kan inte vara
  i båda), ansvarig, status och slutsats (krävs för att avsluta). Resultat: testbutikernas och jämförelsebutikernas förändring mot lika lång
  period före, effekt i procentenheter, uppskattat extra kg (eller kr) och tabell per butik. Varning vid färre än tre butiker per grupp och
  när testet pågår. Ändringar loggas.
- **Marknadsplan → Produkttexter**: godkänd text och sakuppgifter per artikel. Spara som utkast eller godkänn; vem och när sparas. En ändrad
  text blir utkast igen tills den godkänns. Telefonnummer och e-post nekas.
- MCP-verktyget **marknadsplan** visar också tester med resultat och **bara godkända** produkttexter; regeln säger att produktpåståenden bara
  får bygga på dem. Fortfarande bara läsning.
- Behörighet: Marknadsplan ändrar och godkänner; sälj och ledning läser. Nya tabeller mkt_test, mkt_text och mkt_text_log.
  Test: test_marknad.py (27 kontroller).

## 2026-12-09 – del 102: etapp 7a – marknadsplan

- Ny sida **Sälj → Marknadsplan** (/marknad): veckokalender med kampanjerna ur kampanjregistret (publicerade, bara läsning härifrån) och egna
  aktiviteter – demo, lansering, inlägg/publicering, utskick, annat. Fält: period, artiklar eller produktgrupp, kedja, län, kanal (butik,
  sociala medier, nyhetsbrev, B2B-portalen, annat), ansvarig, kostnad, status (planerad/genomförd/inställd), anteckning. Ändringar loggas.
- **Uppföljning** per aktivitet och kampanj: ordervärde och kg (exkl. moms och emballage) för artiklarna/produktgruppen i kedjan och länet
  under perioden mot lika många dagar närmast före, nya listningar under och fyra veckor efter, och kostnad per extra kg. Pågående perioder
  märks preliminära. Visar samband, inte orsak.
- Ny behörighet **Marknadsplan** (mkt_plan) för att lägga in och ändra; sälj, ringlista och ledning kan läsa.
- MCP-verktyget **marknadsplan** (område kampanjer, bara läsning): planen med utfall som underlag för utkast till utskick, inlägg och demomanus.
  Portalen skickar eller publicerar ingenting. Kontaktuppgifter i anteckningar tas bort.
- Nya tabeller mkt_activity och mkt_log; inga befintliga tabeller ändras. Test: test_marknad.py (17 kontroller).

## 2026-12-09 – del 101: etapp 6 – reklamationer och leveransavvikelser

- Ny sida **Sälj → Ärenden**: den som tar emot ärendet registrerar. Obligatoriskt: kund, typ (reklamation/leveransavvikelse), orsak (kvalitet,
  fel vara, saknad vara, skadad vara, försenad leverans, hållbarhet/datum, pris/faktura, annat), beskrivning, vad kunden väntar på
  (kreditering, ersättningsleverans, besked, inget), ägare och uppföljningsdatum. Valfritt: artikel, order-/fakturanummer, bäst före/batch.
  Status öppet → väntar på kund → åtgärdat; stängning kräver åtgärd. Allt loggas. Filter: öppna, försenade, väntar på kund,
  livsmedelssäkerhet, åtgärdade, bara mina.
- **Påminnelse** till ägaren när uppföljningsdatumet passerat; stängs när ärendet uppdateras eller åtgärdas.
- **Livsmedelssäkerhet** (bocken föreslås vid kvalitet och hållbarhet): notis med hög prioritet direkt till dem med behörigheten Kvalitet och
  till personerna i inställningen case_food_notify (standard MattiasW). Stängs när ärendet åtgärdas.
- **Kreditfakturor** till kunden från Fortnox efter ärendets datum visas på ärendet (bara läsning; ärendet stängs aldrig automatiskt).
- **Ringlistan** märker kunder med öppna ärenden (*Öppet ärende*, röd när uppföljningen passerat) – ordningen ändras inte. Kundrutan
  (ringlistan och kundsidan) visar öppna ärenden och länken *Nytt ärende*. **Säljplanen** lägger uppföljningen före nya erbjudanden.
- **arenden** (MCP, område Försäljning, bara läsning): säljaren ser sina kunders och sina egna ärenden; kontaktuppgifter tas bort.
- Två nya tabeller (crm_case, crm_case_log). Inga befintliga tabeller ändras, inget skrivs till Fortnox.
- Nytt test test_arenden.py.

## 2026-12-09 – del 100: etapp 5 – listningar och återköp

- Ny sida **Sälj → Listningar**: listning per butik och artikel med status *prospekt, erbjuden, bekräftad listning, avlistad*, listningsdatum,
  anteckning och vem som registrerade (allt loggas). Ur ordrarna (Fortnox, ej makulerade, och Portalens direkt- och kampanjorder) räknas
  första order efter listningen, antal återköp, senaste order, köpintervall och läget: *väntar på första order*, *ingen första order – sen*
  (mer än 14 dagar), *aktiv* eller *sen med återköp* (längre än 1,5 × köpintervallet, utan två ordrar 21 dagar). Köp före listningen visas för
  sig och räknas inte som första order. Filtret *Behöver uppföljning* visar de sena.
- **Registrera säljkontakt** har fått bocken *Kunden har listat artikeln*: registrerar en bekräftad listning av artikelnumret i *Erbjöd du
  något?*, kopplad till kontakten. Dialogen visar kundens listningar.
- **Säljplanen** föreslår bekräftade listningar utan första order först och sena återköp därefter, före vanlig påfyllnad, och lyfter
  butiken till prioritet 2.
- **listningar** (MCP, område Försäljning, bara läsning): säljaren ser sina listningar, med Ringlista: administratör hela teamet;
  telefonnummer och e-post tas bort ur anteckningen.
- Två nya tabeller (crm_listing, crm_listing_log). Inga befintliga tabeller ändras.
- Nytt test test_listning.py.


## 2026-12-09 – del 99: Statusraden 1–5 frågar inte servern i dold flik (nattpass 13:10, installerat 13:25)

- **Uppgift (session.json → next):** statusraden (`static/ps-status.js`, lamporna 1–5 nere till vänster) var den sista bakgrundsfrågan
  från dolda flikar – `/api/systemstatus` varje minut. Fortnox-indikatorn och notiserna åtgärdades i del 94.
- **Nu:** dold flik (`document.hidden`) frågar inte; när fliken visas igen frågas direkt om senaste svaret är äldre än 30 s (snabba växlingar
  ger inga extra frågor). Spärren `busy` + `clearTimeout` före varje ny timer gör att det aldrig blir två parallella frågeslingor (förut kunde
  fokus-händelsen under en pågående fråga starta en andra slinga). Sida som öppnas i en dold flik frågar först när den visas.
- **Rättat på vägen:** i appen frågade statusraden före inloggningen (401) och väntade sedan 5 minuter – lamporna syntes alltså först 5 minuter
  efter inloggning (fokus-händelsen kommer inte när fönstret redan har fokus). Nu frågar en utloggad statusrad 2 s efter senaste klick/Enter
  (klick i följd skjuter upp frågan). Utan klick frågar den som förut högst var 5:e minut.
- **Beroendeanalys:** bara `static/ps-status.js` (gemensam komponent: appen + budget, control, development, forsaljning, haccp, kampanj, ledning,
  ordermejl, plocklista, profit, prognos, quality, ringlista, workspace). Informationsskärmarna (display.html, skylt.html) använder den inte.
  `/api/systemstatus` och Python är oförändrade. Ingen databas, inga Fortnox-anrop. Den röda Fortnox-remsan och detaljrutan är oförändrade.
- **Test:** ny `devtools/tests/test_statusdold.py` (inlagd i run_tests.py, styr webbläsarens klocka) på appen och plocklistan: synlig flik 2 frågor
  på 125 s, dold 0 på 5 minuter, visas igen → 1 fråga, snabba växlingar → 0 extra och fortfarande en slinga, dold 10 s → ingen extra fråga,
  öppnad i dold flik → 0 tills den visas, utloggad 0 frågor på 4 minuter utan klick och 1 fråga efter tre klick i följd, klick visar detaljerna,
  inga JS-fel. 21/21; mot gamla versionen 8 fel. run_tests.py 61/61. Skärmbilder (appen efter inloggning, plocklistan med detaljerna) granskade.
- **Installerat 2026-12-09 13:25** (Mattias i chatten: "Ja du kan installera"). Före installationen kördes hela sviten mot produktionens kod
  (chattens del 97–98 inräknade) med ändringen: run_tests.py 63/63. Gamla filer i `kod-backup\2026-12-09_1325\`. Ladda om flikarna – ingen omstart.
- Utfört av Opus (nattpass).

## 2026-12-09 – del 98: Lösvikt/paketerat per artikel och prislistebockar på kampanjraden

- Ny flik **Fortnox → Lösvikt/paketerat** (administratör, lageradministratör, ringlistans administratör): en rad per säljande artikel med
  valet *Automatiskt / Lösvikt / Paketerat*. Ordning: valet i listan → **TYP=LÖSVIKT / TYP=PAKETERAT** i artikelns anteckning i Fortnox →
  regeln ur benämningen. Listan visar vilken anteckning som ska föras över till Fortnox när ni är i drift – inget skrivs till Fortnox nu.
  Ny tabell art_kind (bara tillägg).
- **Prislistor på varje kampanjrad:** en bock per prislista (de med minst tre aktiva kunder). Bocka i → samma artikel med samma rabatt,
  min order, antal i back och meddelande läggs på den prislistans kampanj samma vecka; förslag brutto räknas mot den prislistans pris
  (ca 22 % butiksmarginal). Bocka ur → artikeln tas bort därifrån. Saknar artikeln pris i prislistan nekas det.
- Nytt test test_artkind.py.

## 2026-12-09 – del 97: kampanjförslag – standardvillkor, 3–4 veckor mellan samma artikel, lösvikt ur benämningen, Töm veckan

- **Standardvillkor** på ny kampanjrad och i förslagen när tidigare villkor saknas: rabatt **3 %** (inställningen camp_default_discount),
  **min order = antal i back**, **förslag brutto** = utpris inkl. 12 % moms som ger butiken ca **22 %** marginal, avrundat till hel krona
  (camp_default_store_margin). Finns villkor från förra gången i samma kedja används de som förut. Förslagen visar vad som är standard.
- **Mellanrum:** samma artikel föreslås inte inom 4 veckor, vid högtid inom 3 (förut fick högtidsvaror komma hur tätt som helst). Förslag
  som redan visas för andra veckor på sidan räknas som upptagna, så två veckor får inte samma förslag.
- **Lösvikt eller konsumentpackat** avgörs av benämningen först (LÖSVIKT/LV → lösvikt; KP, PLB, "x 8 ST", "4P" → paketerat), sedan
  enheten. 37 artiklar som säljs per kg men är konsumentpackade räknas nu rätt.
- **LÖSVIKT** märks på raderna i kampanjlistan och i förslagen. Regeln: LÖSVIKT/LV → lösvikt; KP, K.P, PLB, "x 8 ST", "4P", PACK,
  BITPACK, FÖRP → konsumentpackat; annars vikten i benämningen (under 1,5 kg konsumentpackat, från 1,5 kg lösvikt); sist enheten.
- **Töm veckan** (bara administratör): tar bort alla artiklar i en kampanjvecka för prislistan – inte om kampanjorder har lagts på veckan.
- Nytt test test_kampanj_standard.py (58 testgrupper).

## 2026-12-09 – del 96: Koppla recepten – recept till Fortnox-artiklar i en lista

- Ny flik **Fortnox → Koppla recepten** (behörigheten Recept: skapa och ändra), samma arbetssätt som Koppla lagret: en rad per Fortnox-artikel
  som sålts senaste 12 månaderna (eller redan är kopplad), sorterad på fakturerat belopp, med kopplat recept och kg per såld enhet.
- **Förslag** ur benämningen: receptet vars namn innehåller artikelns ord; finns flera versioner väljs den med årtalet, annars den senast
  ändrade. Är en annan artikel med samma benämning redan kopplad föreslås samma recept. **Säkra förslag** (alla ord stämmer och inget annat
  recept konkurrerar) kopplas på en gång med *Koppla alla säkra förslag* – listan visas först.
- En artikel kopplas till ett recept; en ny koppling ersätter den gamla. Kg per såld enhet tas ur Fortnox vikt eller benämningen och kan
  skrivas in. Kopplingen är densamma som på receptet (Fortnox-koppling) och ger kostnad i lönsamheten, kampanjkalkylen och färdigvarornas
  lagerpris. Sammanfattningen visar hur stor del av försäljningen som har recept.
- Fortnox-sidan syns nu även för den som har behörigheten Recept: skapa och ändra (bara fliken Koppla recepten om inget annat är ikryssat).
- **Koppla lagret** kan nu också jämföra med Portalens egna priser: *Jämför med Receptpris* mot *Lagerpris* (eller tvärtom). Markera raderna
  och *Uppdatera markerade priser* sätter lagerpriset till receptpriset – så att lagret har rätt priser (prisändringen sparas med datum som
  vanligt). Filtret *Prisskillnad* visar alla artiklar där priserna skiljer sig, även utan Fortnox-koppling.
- Fortnox-status kan läsas med behörigheten Recept: skapa och ändra (behövs för fliken).
- I dag: 40 av 245 säljande artiklar har recept (42 % av försäljningen); 64 har säkra förslag. Inget skrivs till Fortnox, inga nya tabeller.
- Nytt test test_reclink.py (57 testgrupper).

## 2026-12-09 – del 95: etapp 4 – produktionsbesked (sidan /prodbesked och MCP-verktyget produktionsbesked)

- **Produktionsbesked** (ny sida under Lager → Produktionsbesked): produktionen lämnar besked per artikel och leveransvecka – mängd i
  artikelns enhet, preliminärt eller bekräftat, sista dag för extra volym, hinder (råvara, kapacitet, förpackning, annat) och anteckning.
  Vem och när sparas, och varje ändring loggas. Bredvid: produktionsprognosen, bokat i Fortnox-ordrar, ordrar sparade i Portalen och kvar
  efter bokat (rött när bokat är större än beskedet). Kampanjartiklarna för veckan ligger överst. *Kopiera förra veckan* lägger in förra
  veckans besked som preliminära.
- Saknat besked visas som "inget besked", aldrig som noll. Besked som inte ändrats på sju dagar märks inaktuella.
- **Beskedsdag** är en inställning på sidan (start torsdag). Från den dagen påminner Portalen om kampanjartiklar utan aktuellt besked för de
  två kommande veckorna; påminnelsen stängs när beskedet lämnas.
- Ny behörighet **Produktionsbesked** (prod_commit) för att lämna besked; administratör kan också. Säljare, ringlista, prognos och ledning
  kan läsa.
- **Säljplanen** visar beskedet för leveransveckan på varje artikelförslag (texten "Kontrollera tillgång före orderbekräftelse" finns kvar).
  **Kampanjkalkylen** visar beskedet för kampanjveckan, märker volymer över beskedet och varnar när beskedet inte räcker till nollpunkten.
- **produktionsbesked** (MCP, nytt område Produktion – kryssas i per anslutning): besked, bokat, prognos och kvar per artikel. Inga priser.
- Databasen: två nya tabeller (prod_commit, prod_commit_log) och inställningen prodbesked_day – inga befintliga tabeller ändras. Inget
  skrivs till Fortnox. Lagersaldot används inte.
- Nytt test test_prodbesked.py (56 testgrupper).

## 2026-12-09 – del 94: etapp 3 – kampanjkalkyl (sidan /kampanjkalkyl och MCP-verktyget kampanjkalkyl)

- **Kampanjkalkyl** (ny sida under Sälj → Kampanjkalkyl, länk från Kampanjer; kräver behörigheten Lönsamhet): ordinarie pris och normal volym
  mot kampanjpris och flera volymer för en artikel. Kampanj ur registret fyller i prislista, period och rabatt. Normal volym = snittet av de åtta
  senaste hela fakturerade veckorna för kunderna på prislistan (pågående vecka räknas inte).
- Produktkostnad: receptkalkylens material (råvara, tarm, förpackning, övrigt material) med **valbart råvarupris – receptpris eller lagerpris** –
  plus **antagande om arbete och indirekta kostnader, 26,27 kr/kg**, som ändras per kalkyl och ersätter receptets arbetsschablon. Sidan visar
  också resultatet med den andra råvarukällan. Artikel utan kopplat recept: välj recept eller skriv in kostnaden (märks och varnas). Saknas allt
  hittas ingen kostnad på.
- Resultat: bruttovinst i kr och per kg, bidrag efter kundersättning, demo och övriga kostnader, skillnad mot normalfallet, **nollpunkt** (volym,
  gånger normal volym och extra kg för samma bidrag som utan kampanj) och **varning när bidraget per extra kg är noll eller negativt** eller
  när kampanjpriset ger förlust per enhet.
- **kampanjkalkyl** (MCP, område Kampanjer): samma kalkyl. Kostnad, bruttovinst och bidrag bara för den som har Lönsamhet i Portalen; andra ser
  pris och volym.
- Ingenting sparas, inga tabeller läggs till, inget ändras i recept, priser eller Fortnox. Lagersaldot används inte.
- Iakttagelse i riktiga data: 36 av de 60 mest sålda artiklarna saknar kopplat recept och lagerpris (t.ex. rökt skinka 110 g, hästinnanlår).
- Nytt test test_kampanjkalkyl.py (55 testgrupper).

## 2026-12-08 – del 93: etapp 2 – försäljningsanalys mot budget, per län, vad som förklarar förändringen, kampanjutfall

- **forsaljningsanalys**: ny uppdelning *region* (län – manuellt satt i kundregistret, annars ur postnumret), `jamfor=budget` (bara den aktiva
  budgeten; saknas den sägs det, och budgeten jämförs inte med urval den inte gäller för), `forklaring=true` (de kunder, kedjor och artiklar som
  ökat och minskat mest, med andel av den totala förändringen).
- **kampanjutfall** (nytt, bara läsning): villkor, deltagande butiker (och hur många med KORDER), volym, kr, kg och snittpris per artikel, rabatt
  enligt villkor och enligt faktiska orderpriser, kundersättningar, lyft mot referensperioden före kampanjen och återköp efteråt. Kampanjfönster
  enligt kampanjreglerna. Pågående kampanj märks preliminär. Konsumentförsäljning och direkta kampanjkostnader anges som saknade.
- **kampanjlista** (nytt): kampanjerna i registret med id.
- Exempel på riktiga uppgifter: ICA vecka 50, Falukorv 18 % 450 g: 96 st hos 10 butiker mot 126 st/vecka i referensperioden – ordrarna har
  ordinarie pris, kampanjpriset är inte lagt på dem än.
- Nytt test test_kampanjutfall.py.

## 2026-12-08 – del 92: etapp 1 – nej-orsak och nästa kontakt (säljkontakter + MCP-verktyget saljuppfoljning)

- **Registrera säljkontakt** har fått fälten *Erbjöd du något?* (artikel eller kampanj), *Orsak till nej eller uppskjutet* (pris, platsbrist,
  central listning, leveransvillkor, fel tidpunkt, annat – visas bara när utfallet är nej eller uppskjutet), *Nästa steg* och *Ansvarig för
  uppföljningen* (aktiva säljare; Mattias och B2B kan inte väljas). Dagens utfall och datum för nästa kontakt finns kvar. Historiken visar fälten.
- Databasen: fyra nya kolumner i crm_activity (offered, reason, next_step, owner) – bara tillägg, befintliga kontakter oförändrade.
- **saljuppfoljning** (MCP, bara läsning): vilka butiker som tackat nej eller skjutit upp, orsak, vad som erbjöds, nästa steg, nästa kontakt,
  ansvarig och om kunden beställde efteråt; sammanställning per orsak. Telefonnummer och e-post tas bort ur anteckningen. Säljaren ser sina
  kunder, Ringlista: administratör hela teamet.
- **saljplan_for_datum** visar senaste kontaktens orsak, erbjudet, nästa steg och ansvarig.
- Nytt test test_saljuppfoljning.py (20 kontroller). test_aktivitet.py oförändrat godkänt.

## 2026-12-08 – del 91: MCP-verktygen saljplan_for_datum och forsaljningsanalys (bara läsning)

- **saljplan_for_datum** (saljplan.py): "Vilka kunder ska jag ringa i morgon och vad ska jag sälja till dem?". Utgår från ringlistan
  (ringlista.build_day), bokade uppföljningar (säljkontakter) och aktiva kunder vars orderstopp infaller på ringdagen. Leveransdagar och
  leveransform från kundkortet; orderstopp: kundens regel → leveransformens → standard kl. 11.00 kalenderdagen före leverans, källan anges,
  standardstopp på helg/röd dag flaggas, passerat stopp → nästa leverans där ordern hinner in, saknade leveransdagar → "Leveransdag saknas på
  kundkortet". Per butik: säljare/ersättare, skäl, öppna ordrar (Fortnox, direktorder, kampanjorder), kampanj för leveransen enligt
  kampanjreglerna (bara kundens prislista), huvudartikel + upp till två merförsäljningar med antal (kartonger där antal per kartong finns),
  pris från prislistan eller kampanjen, senaste köp, köpintervall, motivering och öppningsreplik. **Lagersaldot används inte** – varje förslag
  märks "Kontrollera tillgång före orderbekräftelse". Behörighet: Microsoft-kontot kopplas till en Portal-användare (ny väljare på sidan
  MCP-anslutningar); säljare ser sina kunder, Ringlista: administratör ser hela teamet; nyckelanslutningar nekas. Mattias/B2B är aldrig säljare.
- **forsaljningsanalys** (salesq.py): fria försäljningsfrågor – period, jämförelse mot samma datum i fjol (eller hela veckor mot samma
  veckonummer), fakturerat (med krediteringar) eller ordervärde, filter på artikel, artikelnamn (visar varianterna), produktgrupp (CATEGORY,
  t.ex. JUL), kund, kedja, säljare, kampanj; uppdelning per artikel/kund/kedja/säljare/vecka/månad/dag/produktgrupp; kr, antal, kg, kr/kg och
  förändring; köpt i fjol men inte i år; öppna ordrar separat; sidindelning; saknat underlag skiljs från noll. Butiksnamn bara med behörighet.
  Avstämt: artikel 1007 1/11–7/12 = 126 174 kr (fjol 140 395 kr), samma som Portalens försäljningsvy.
- Båda i området Försäljning. De syns i ChatGPT först när området och verktygen bockas i på anslutningen. Nya tester test_saljplan.py och
  test_forsaljningsanalys.py. Inget skrivs till Fortnox; inga ordrar, samtal eller ändringar.

## 2026-12-08 – del 90: spärr mot skrivning till Fortnox i produktion

- Mattias 2026-12-08 19:28: "Knappen för att skriva till fortnox ska inte användas i produktion förrän vi är i drift".
- `fortnox.api_post` (Portalens enda väg att skriva till Fortnox) vägrar nu innan något anrop görs, så länge inställningen
  `fortnox_order_write` inte är 1. Inställningen finns inte i gränssnittet och slås på först när orderskrivningen beslutas.
- Överskottserbjudanden: knappen "Skapa order i Fortnox" visas inte, anropet nekas med 403, den automatiska Fortnox-ordern
  efter en beställning hoppas över och rutan för den är avstängd. Beställningar hanteras med "Hanterad" som tidigare.
- Nytt test test_fortnox_skrivsparr.py. run_tests.py 49/49.

## 2026-12-08 – del 89: säljkontakter kopplade till varningarna (crm-activities)

- Mattias: "bygga någon aktivitet för säljarna". Hans val: registrering i **både arbetslistan och ringlistan**, **fast lista över utfall +
  anteckning**, **alla säljare ser alla kontakter**.
- **Registrera säljkontakt** (gemensam dialog, `static/aktivitet.js`): typ (Samtal, Besök, Mejl/sms, Annat), utfall (Beställer igen, Lade
  order direkt, Tillfälligt uppehåll, Inget behov just nu, Bytt leverantör, Priset, Kvalitet/sortiment, Inget svar, Annat), anteckning och
  valfritt "hör av dig igen"-datum. Varningarna som gällde sparas med kontakten.
- Nås från **Sälj → Idag** (knappen ✓ Registrera kontakt ersätter ✓ Kontaktad; kunden döljs till uppföljningsdagen, annars 7 dagar,
  Inget svar = imorgon), **kundsidan i Säljinsikter** (rutan Säljkontakter) och **ringlistans kundpanel** (rutan Säljvarningar och säljkontakter).
  Dagens lista visar senaste säljkontakten per kund.
- **Uppföljning ur ordrarna:** beställde kunden (order som inte är makulerad, registreringsdag) inom 14 dagar efter kontakten visas
  "✓ Beställde <datum>", annars "Ingen order inom 14 dagar" eller "Följs upp till <datum>". Antalet dagar = inställningen `act_followup_days`.
- **Idag → 📞 Säljkontakter – översikt:** 7/30/90/365 dagar, per person antal kontakter, beställde efteråt och vanligaste utfall, lista över kontakterna.
- Felregistrering tas bort av den som registrerade (samma dag) eller administratör.
- Rutter i `worklist.py` (modulen Arbetslista, ingen ny programfil): `GET/POST /api/aktiviteter`, `GET /api/aktiviteter/kund/<nr>`,
  `DELETE /api/aktiviteter/<id>` – behörighet calls/calls_admin/sale. Ny tabell `crm_activity` (additiv, CREATE TABLE IF NOT EXISTS).
- **Beroendeanalys:** `worklist.py` (arbetslistan får `last_act` och en intern parameter i `build`), `static/worklist.js`, `static/insikter.js`
  (kundsidan), `static/ringlista.html` (kundpanelen), `static/index.html` (laddar aktivitet.js). Ingen ändring i server.py, inloggning,
  Fortnox-kopian, kpi/signage, ps-ui/ps-nav eller sysmap. Inga Fortnox-anrop, ingen AI, inga mejl.
- Test: `test_aktivitet.py` (ny, 20 kontroller: behörighet, indata, uppföljning, arbetslistan, översikt, borttagning, dialogen, kundsidan, ringlistan).
- Installerad 2026-12-08 19:19 (Mattias i chatten: "installera"). Backup `kod-backup\2026-12-08_1919\`. run_tests.py 49/49 (med del 87 sammanfogad).

## 2026-12-08 – del 88: MCP-verktyg för driftstatus och utvecklingsuppgifter, nekade försök syns på MCP-sidan

- Två nya skrivskyddade MCP-verktyg (område System): `driftstatus` (backup, Fortnox-synk, omstart, schemalagda jobb, öppna aviseringar,
  nycklarnas utgångsdatum, tunnelns status) och `utvecklingsuppgifter` (moduler, uppgifter, nästa steg, kända problem, väntande
  godkännanden och driftsättningar, obesvarade beslut). PROGRESS.md och PENDING_DEPLOY.md går att läsa via dokumentverktygen.
- MCP-sidan: knappen "Visa nekade försök" visar anrop som inte godtogs (fel token, konto som inte är tillåtet, okänt klient-id, fel adress)
  med orsak och konto. Befintliga verktyg och funktioner är oförändrade.
- Bocka i de nya verktygen på anslutningen och tryck Starta om på MCP-tjänsten. run_tests.py 48/48.

## 2026-12-08 – del 87: OAuth-resursen = api://<app-id> (Entra AADSTS9010010)

- Inloggningen från ChatGPT stoppades av Microsoft med *AADSTS9010010: The resource parameter provided in the request doesn't match
  with the requested scopes*. ChatGPT skickar resursen ur MCP-tjänstens metadata (RFC 8707), och Entra kräver att den är samma som
  scopets resurs. `/.well-known/oauth-protected-resource` anger nu `api://<app-id>` som resurs (tokenens mottagare var redan godkänd).
- Ingen ändring i Entra eller ChatGPT behövs. MCP-tjänsten måste startas om (Starta om på sidan MCP-anslutningar). run_tests.py 48/48.

## 2026-12-08 – del 86: tunneln blir redo (OAuth-upptäckt via Microsoft), MCP-tjänsten tål samtidiga anrop, nycklarnas utgångsdatum

- **Fel som stoppade ChatGPT ("Det gick inte att hitta OAuth-inställningarna")**, hittat i logs/tunnel.log och logs/mcp.log:
  1. MCP-tjänsten kraschade när tunneln gjorde flera anrop samtidigt (en delad databasanslutning utan lås; Python 3.15 är strängare).
     Inställningsläsningen sker nu under lås.
  2. Tunnelprogrammet fick inte hämta inloggningsserverns metadata från Microsoft och inte skicka OAuth-upptäckten till 127.0.0.1 över
     http. Portalen startar nu tunneln med `--harpoon.allow-plaintext-http` (bara den lokala MCP-tjänsten) och, när Entra är inställt,
     `--mcp.oauth-trusted-origin=https://login.microsoftonline.com`.
  3. Tunnelns inloggningskontroll anropar roten (`/`) – den behandlas nu som MCP-adressen.
- **MCP-tjänsten startas inte om med Portalen.** Sidan visar nu *Kör en äldre version* när de installerade filerna är nyare än den
  version som kör, med knappen **Starta om** (startar även om tunneln). Vid Portalens start görs det automatiskt om automatisk start är på.
- **Nycklarnas utgångsdatum** (Mattias: "Portalen får varna"): datum för tunnelns API-nyckel (rutan OpenAI-tunnel) och för Anthropic-,
  xAI- och OpenAI-nycklarna (AI-inställningarna). Notis i notiscentret 14 dagar före (hög de sista 3 dagarna, kritisk när den gått ut),
  varning i rutorna, och notisen stängs när ett nytt datum anges. Själva nycklarna läses aldrig av kontrollen.
- Sammanslaget med nattpassets del 85 i `insikter.py`/`insikter.js`. run_tests.py 48/48.

## 2026-12-08 – del 85 (nattpass 15:37): träffsäkerhet för Säljinsikternas flaggor (te-backtest del 2)

- **Säljinsikter → kortet "🎯 Stämmer flaggorna?"** (knappen *Visa träffsäkerhet*, räknas bara när man trycker): Säljinsikterna körs
  som de hade sett ut på fyra mätdagar (90, 120, 150 och 180 dagar sedan – samma regler som i dag, bara ordrar med leveransdag fram
  till mätdagen) och jämförs med vad kunderna gjorde de följande 90 dagarna:
  - *Slutat köpa* stämde = kunden köpte inte produkten igen. Jämförelse = andra regelbundna köp hos kunder som fortfarande handlade.
  - *Har slutat beställa* stämde = ingen order alls. Jämförelse = andra aktiva kunder (minst 3 orderdagar, order senaste 90 dagarna).
  - *Minskar* stämde = försäljningen låg kvar under 70 % av jämförelseperioden (flaggans egen gräns). Jämförelse = andra kunder med minst 2 000 kr.
  Visar flaggade, stämde, andel, andel i jämförelsegruppen och hur många gånger så ofta flaggan stämde jämfört med jämförelsen
  (inga påhittade bedömningsgränser), per mätdag, och senaste mätdagens flaggade kunder med utfall. Mätdagar med under 180 dagars historik räknas inte.
- `insikter.backtest`, ny rutt `GET /api/insikter/traffsakerhet?matdagar=N` (behörighet `sale`, 1–12 mätdagar, felaktigt värde → 400).
  `insikter.analyse` har fått en intern parameter `_rows` (analys på givna rader, utan cache); standardanropet är oförändrat.
- **Beroendeanalys:** `insikter.analyse` används av crm, worklist, display, mgmt och budget – deras anrop är oförändrade (ingen ny
  parameter skickas, cachen används som förut; testat i test_crm_kpi, test_signage m.fl.). Ändrade filer: `insikter.py`, `static/insikter.js`.
  Ingen gemensam komponent (server.py, inloggning, Fortnox-kopian, kpi/signage, ps-ui/ps-nav, sysmap) ändrad. Ingen databasändring,
  inga Fortnox-anrop, ingen AI, inga skrivningar.
- Test: `test_insikter_backtest.py` (ny: räknad exempeldata med kända utfall, jämförelsegrupper, mätdagar, kort historik, tom databas,
  cachen orörd, bara läsning, behörighet 401/400, kortet i Säljinsikter). run_tests.py 48/48 grönt. Skärmbilder dator + mobil kontrollerade.
- Gjort av Opus (schemalagt nattpass), enligt modellordningen.
- Installerad 2026-12-08 16:40 (Mattias i chatten: "Installera alla tre") tillsammans med del 79 (prognosens träffsäkerhet) och modultestet test_crm_kpi. Backup `kod-backup\2026-12-08_1640\`.

## 2026-12-08 – del 84: OpenAI-tunneln (Secure MCP Tunnel) styrs från Portalen

- Mattias godkände installation och konfiguration av OpenAI:s tunnelprogram 2026-12-08 15:55 (inga inkommande portar, ingen DNS).
  Claude kan inte köra program på servern, så tunneln sköts från sidan **MCP-anslutningar** – rutan *OpenAI-tunnel*.
- Programmet hämtas från OpenAI (Platform → Settings → Tunnels) och sparas som `tools\tunnel-client.exe` i Portalens mapp. Portalen
  startar bara den filen (sökvägen går inte att ändra) med `run`, och med tunnel-id, MCP-adress (`http://127.0.0.1:8765/mcp`) och
  API-nyckeln som miljövariabler – nyckeln aldrig på kommandoraden eller i loggar. Statusporten flyttas till 127.0.0.1:8769
  (programmets standard 8080 krockar med Portalen).
- **Verklig status** ur programmets egna adresser (/healthz, /readyz, /health?details=true): Programmet saknas / Kör inte / Kör – inte
  redo / Ansluten till OpenAI, plus programmets statusdetaljer med nycklar bortplockade.
- Starta, Stoppa och **Starta automatiskt när Portalen startar** (slår även på MCP-tjänstens automatiska start; tunneln startas efter
  den). Knappen **Kontrollera OAuth-upptäckt** kontrollerar metadatan och 401-svaret i den lokala MCP-tjänsten.
- MCP-tjänsten godtar nu Origin från ChatGPT (tunneln kan skicka den vidare) och loggar nekade Host/Origin-värden, så att det syns
  om tunneln skickar andra värden än väntat.
- API-nyckeln (OpenAI, Restricted: Tunnels Read + Use) skrivs in i Portalen och visas aldrig igen. Test: test_mcp.py med ett
  låtsastunnelprogram. run_tests.py 46/46.

## 2026-12-08 – del 83: inloggning via Microsoft Entra ID (OAuth) till MCP-tjänsten (installerad 15:20 efter Mattias godkännande)

- **Entra ID är inloggningsservern** (Mattias godkände upplägget 2026-12-08 14:33). Användaren loggar in med sitt Microsoft-konto;
  MCP-tjänsten kontrollerar bara Microsofts signerade åtkomsttoken (`entra.py`, ny): RS256-signatur mot Microsofts publika nycklar,
  er katalog (utfärdare + tid), mottagare = Portalens MCP-app, giltighetstid, behörigheten `mcp.read`. alg none/HS256, utgångna,
  förfalskade och främmande tokens nekas. Signaturkontrollen är skriven med standardbiblioteket; inget signeras och inga lösenord hanteras.
- **Tillåtna konton** sätts i Portalen (från start: inga). Klient-id:t i token avgör vilken anslutning – och därmed vilka verktyg – anropet får.
- **OAuth-upptäckt** i MCP-tjänsten: `/.well-known/oauth-protected-resource` och `/.well-known/oauth-authorization-server` pekar mot Entra;
  401-svaret anger `resource_metadata`.
- **Sidan MCP-anslutningar:** rutan *Inloggning via Microsoft Entra ID* (katalog-id, app-id, tillåtna konton, guide för appregistreringen),
  val av inloggningssätt per anslutning (nyckel eller Entra + klient-id), och en ChatGPT-guide med de uppgifter som ska kopieras.
  Klienthemligheten skrivs bara in i ChatGPT – aldrig i Portalen.
- Loggen visar vilket konto som anropade (aldrig token). Nekade inloggningar loggas med orsak.
- Ny extern adress: `login.microsoftonline.com` (Microsofts publika nycklar; ingen data skickas). Godkänd för utvecklingsmiljön 2026-12-08.
- Databas: additiva kolumner `mcp_connections.auth_mode`, `mcp_connections.oauth_client_id`, `mcp_log.subject`.
- Test: `test_entra.py` (ny, 19 kontroller med egen RSA-nyckel), `test_mcp.py` utökad med Entra mot en lokal låtsas-nyckelserver. run_tests.py 46/46.
- **Säkerhetsgranskning (Fable, 2026-12-08 15:05)** före installation – sju åtgärder: anspråken måste ha rätt typ (listor, NaN m.m. nekas
  utan krasch); kontot läses bara ur preferred_username/upn (aldrig email/unique_name); kontot låses vid sitt oföränderliga id (oid) vid
  första inloggningen (tabellen `mcp_entra_subjects`, additiv – glöms när kontot tas bort ur listan); ett klient-id får bara finnas på en
  anslutning; testernas nyckeladress godtas bara lokalt; nekade försök loggas högst 60 gånger per minut; oväntat fel i en token = nekad.
- Installerad 2026-12-08 15:20 (Mattias: "jag godkänner installationen"), inklusive den nya externa adressen login.microsoftonline.com.

## 2026-12-08 – del 82: starta och stoppa MCP-tjänsten från Portalen

- Sidan MCP-anslutningar har knapparna **Starta** och **Stoppa** och valet **Starta automatiskt när Portalen startar** (inställningen
  `mcp_autostart`, av som standard). Tjänsten startas som en fristående process med samma Python som Portalen och ett fast kommando;
  den lever vidare när Portalen startas om. Utskrifter hamnar i `logs/mcp.log`. Fortfarande bara 127.0.0.1 och bara läsning.
- `mcpserver.py` visar sitt process-id på /health så att Stoppa avslutar rätt process. Nytt bakgrundsjobb i systemkartan: `mcp:_autostart`.
- POST `/api/mcp/tjanst` (admin). Test: test_mcp.py utökad. run_tests.py 45/45.

## 2026-12-08 – del 81: MCP-tjänst och MCP-anslutningar, steg 1 (installerad 14:05 efter Mattias godkännande)

- **Portalens MCP-tjänst** (`mcpserver.py`, egen process): leverantörsoberoende, MCP över HTTP (JSON-RPC: initialize, ping, tools/list,
  tools/call). Lyssnar bara på 127.0.0.1. Bara läsverktyg: `portalen_status`, `dokument_lista`, `dokument_las` (sökvägar, adresser,
  testlösenord och nycklar bortplockade), `forsaljning_per_period`, `forsaljning_per_kedja`, `toppartiklar`, `kampanjvecka`. Siffror
  räknas med `kpi.lines` (exkl. moms, utan emballage). Affärsdata läses skrivskyddat (SQLite mode=ro); bara loggen skrivs. Skydd mot
  DNS-rebinding (Host/Origin), högst 60 anrop per minut och anslutning, inga kundnamn eller kontaktuppgifter i svaren.
- **MCP-anslutningar** (`mcp.py`, `/admin/mcp`, Systemadministration → AI): en anslutning per AI-tjänst (ChatGPT, Grok, Claude, Claude Code)
  med egen nyckel (visas en gång, sparas som sha256), egna kunskapsområden och verktyg (affärsdata kryssas i aktivt), logg, antal anrop,
  senaste fel, Testa anslutning (riktigt anrop med 60 sekunders testnyckel), stäng av, ny nyckel, återkalla, installationsguide.
- Installerad 2026-12-08 14:05 (Mattias: "Installera i produktionen"). Tjänsten startas inte automatiskt. Inte gjort: OAuth (krävs för ChatGPT), tunnel-client. Ingen publik exponering.
- Test: `test_mcp.py` (ny). run_tests.py 45/45.

## 2026-12-08 – del 80: Systemadministration – samlad ingång, Fortnox/Användare/Skärmar ur flikraden

- **Ny sida Systemadministration** (`/admin/system`, bara administratörer): alla inställningssidor som finns, grupperade och sökbara –
  användare, behörigheter, kundinloggningar, Fortnox, e-post, AI, regler, testläge, kampanjer, prislistor, skärmar, drift.
  Första versionen är en samlad ingång: länkarna öppnar de befintliga sidorna, ingenting är ändrat i hur inställningar sparas.
- **Flikarna Fortnox, Användare och Skärmar & mål visas inte längre i flikraden** under Lager, Recept och Sälj, och knappen
  Behörigheter i sidhuvudet är ersatt av **⚙ Systemadministration** (Mattias 2026-12-08). Sidorna finns kvar och öppnas därifrån
  eller från menyn (gruppen heter nu Systemadministration).
- **E-postinställningarna** (låg bakom en knapp under Sälj → Erbjudanden) och **AI-inställningarna** nås nu direkt: menyn och
  Systemadministrationen öppnar rutan (`?open=epost`, `?open=ai`).
- Beroendeanalys: `server.py` (en sidadress), `devcenter.py` (sidregistret), `static/index.html` (flikraden, sidhuvudet, djuplänkar),
  `static/ps-nav.js` (menyn). Inga rutter, behörigheter eller databastabeller ändrade.

## 2026-12-08 – del 79 (nattpass 12:47): träffsäkerhet för produktionsprognosen (te-backtest)

- **Produktionsprognos → Träffsäkerhet:** prognosen räknas om i efterhand för de senaste 4/8/13/26 hela veckorna, så som den hade
  sett ut veckan före (samma regler som "Nästa vecka", bara historik före den veckan), och jämförs med det som levererades
  (ordrar som inte är makulerade, leveransdag, Korder räknas inte). Per artikel: prognos, utfall, avvikelse (summan av dagliga
  skillnader / utfallet), för högt/för lågt, och om prognosen träffade bättre än att ta samma dag senaste hela veckan rakt av.
  Per vecka: median­avvikelse och andel artiklar där prognosen var bättre. Enheter blandas aldrig – allt räknas per artikel.
  `prognos.backtest`, ny rutt `GET /api/prognos/backtest?veckor=N` (samma behörigheter som prognosen, 2–26 veckor, felaktigt värde → 400).
- Bara prognosdelen jämförs: det som var bokat när prognosen gjordes går inte att återskapa. Ordrarna räknas som de ser ut i dag.
- **Beroendeanalys:** påverkar bara modulen Produktionsplanering (`prognos.py`, `static/prognos.html`). Ingen databasändring, inga Fortnox-anrop, ingen AI, inga skrivningar.
- **Beslutskön:** ny fråga `d-rk-weights` – signaler och vikter för riskvärdet 0–100 (rk-score byggs efter svaret).
- Test: `test_prognos.py` +10 kontroller (räknad exempeldata, makulerat/Korder, gränser för antal veckor, tom databas, vyn, sortering, behörighet, ogiltigt värde). run_tests.py 45/45 grönt.

## 2026-12-08 – del 78: AI-gateway med OpenAI, logg, avstängning och dygnsgräns

- **AI-gateway (`aigw.py`, ny):** alla AI-anrop i Portalen går nu en väg. `insikter._ai_call` anropar gatewayen, så säljanalysen,
  lönsamhetsfrågan, samtalsförberedelsen och arbetsytans kravhjälp är oförändrade för användaren.
- **OpenAI som tredje leverantör** (Responses API, `POST /v1/responses`) bredvid Claude och Grok. Nyckel och modellnamn läggs in under
  AI-inställningarna (Säljinsikter → Inställningar). Modellnamnet gissas aldrig. Ny extern adress i systemkartan: `api.openai.com`
  (godkänd av Mattias 2026-12-08).
- **Logg per anrop** (tabellen `ai_calls`, additiv): tid, leverantör, modell, funktion, tokens in/ut, svarstid, fel. Aldrig frågan,
  svaret eller nyckeln. GET `/api/insikter/ai-logg` (admin).
- **Avstängning och gräns:** AI-funktionerna kan stängas av direkt (`ai_enabled`), och antal anrop per dygn begränsas
  (`ai_daily_max_calls`, standard 500; 0 = ingen gräns). Dagens förbrukning visas i inställningsrutan.
- Beroendeanalys: `insikter.py` (AI-anropet), `profit.py`, `ringlista.py`, `workspace.py` (anropar som förut), `sysmap.py`,
  `index.html`/`insikter.js` (inställningsrutan). Testat mot låtsasservrar – inget anrop har gått till någon riktig AI-tjänst.

## 2026-12-08 – del 77: förslag på artiklar till kampanjveckor

- **Kampanjer – Lägg upp och ändra: knappen "Föreslå artiklar" på varje vecka.** Förslagen räknas ur kampanjordrarna (order med
  raden KORDER) hos kedjans kunder: det som sålt mest de senaste 26 veckorna, exkl. moms och utan emballage. Ingenting skickas till
  någon AI-tjänst och ingenting sparas förrän man trycker "Lägg till markerade".
- **Mellanrum:** samma artikel föreslås inte om den ligger på kampanj i prislistan inom 4 veckor (`camp_ai_min_gap`).
- **Högtid:** sålde artikeln minst 1,5 gånger sitt veckosnitt samma vecka förra året, ±1 vecka (`camp_ai_season_factor`), får den
  komma tätare och står först, märkt Högtid.
- **Antal:** 7 konsumentpackade och 2 lösvikt (enhet kg) per vecka (`camp_ai_kp`, `camp_ai_bulk`).
- **Villkor:** det som läggs till får rabatt (under 11 %), utpris, min order och meddelande från förra gången – inga priser hittas på.
- Har kedjan inga egna kampanjordrar används alla kedjors, och det står i rutan. `kampanj.week_suggestions`,
  GET `/api/kampanjer/forslag`.

## 2026-12-08 – del 76: emballage först på ordern, referenser ifyllda, kalender med leveransdagar

- **Emballage först på varje order:** kundens förvalda emballage (`EMBALLAGE=<art.nr>` på kundkortet) läggs som första rad på
  direktorder och på varje kampanjorder. Saknas det används standardemballaget: inställningen `default_packaging_article`, annars
  den aktiva artikel som heter brun papperspåse. Raden märks `is_packaging`, får ingen rabatt och räknas aldrig in i ordervärdet
  (summan är alltid utan emballage). På kampanjorder blir antalet antal backar varorna fyller (antal / antal i back, uppåt), minst 1;
  på direktorder föreslås 1 och går att ändra. `kampanjorder.packaging_article`.
- **Direktorder – Vår referens** är förifylld med den inloggade (säljarregistrets namn om användaren är kopplad till en säljare).
- **Direktorder – Er referens** hämtas ur kundkortet i Fortnox (Er referens) när det står något där; går att ändra.
- **Direktorder – kalender:** två månader visas med kundens leveransdagar markerade. Kunden kan bara välja sina leveransdagar,
  personalen alla dagar.
- **Text:** "Meddelande till orderkontoret" heter nu "Kommentar till ordern" (kunden ser "Meddelande till Petterssons").
- Additivt i databasen: kolumnen `is_packaging` på `camp_order_rows` och `do_rows`. Inget skrivs till Fortnox.

## 2026-12-08 – del 75: kampanjförslag från förra gången, direktorder för kund, vår referens, leveransdagar

- **Kampanjer – förslag när en artikel läggs på en kampanjvecka igen:** minsta beställning, förslag till utpris, meddelande och antal
  i back fylls i med det artikeln hade senast. Rabatten föreslås bara om den var lägre än 11 % (`camp_suggest_max_discount`); var den
  senaste högre används den senaste tidigare rabatten under 11 %. Rabatten hämtas bara från samma prislista (kedjor har olika rabatt).
  Allt går att ändra som vanligt. `kampanj.suggest`.
- **Direktorder nås från Beställ kampanjer** (fliken Direktorder bredvid Orderhistorik), och direktordern har flikar tillbaka.
  `?flik=historik` öppnar orderhistoriken direkt.
- **Direktorder – Vår referens** väljs i en lista: säljarna i säljarregistret och den inloggade. Namn utanför listan godtas inte.
- **Direktorder – leveransdagar:** kundens närmaste tio leveransdagar visas som knappar. Personalen kan också välja valfritt datum
  (avvikande dag påpekas). **En inloggad kund kan nu lägga direktorder på sin egen butik:** bara egna leveransdagar går att välja,
  ingen rabatt, Vår referens B2B, er referens = personens namn. Kunden når underlag, artikelsök, spara, lista och makulera – inget annat
  (kontrollistan i test_sysmap.py är utökad med just de fem funktionerna). Inga säljarnamn, mejladresser eller mejlfel visas för kunden.
- Test: test_kampanj.py, test_direktorder.py och test_sysmap.py utökade; 44/44 grupper godkända.

## 2026-12-08 – del 74: direktorder, kampanjen beställs fredag–fredag, "Produktionsplanerad"

- **Ny sida Direktorder** (/direktorder, Meny → Sälj): personalen skriver in en order på en kund, uppställd som orderbilden i Fortnox –
  kund, orderdatum, leveransdatum, referenser, rader med artikelsök (nummer eller namn), antal, enhet, à-pris, radrabatt, summa, moms.
  Än så länge finns ordern bara i Portalen: den sparas och mejlas till orderkontoret. **Inget skrivs till Fortnox.**
  À-pris räknas på servern ur kundens prislista (prissteget för antalet), annars artikelkortets pris (märks). Radrabatt högst 15 %
  (`do_max_discount`), rabatterade order märks. Kopiera, makulera, skicka mejlet igen; i testläge kan administratören ta bort testorder,
  och rensningen inför driftstart tar även direktorder. Nya filer `direktorder.py`, `static/direktorder.html`; tabeller `do_orders`,
  `do_rows`, `do_orders_removed` (additiva). Rutter under /api/direktorder (säljbehörigheter; kundinloggningar nekas).
- **Beställ kampanjer – ny regel för leveransdagar** (Mattias: "du ska kunna beställa till fredagen före och fredagen i kampanjveckan,
  alla öppna dagar"): en kampanj går att beställa till alla kundens leveransdagar från fredagen före kampanjveckan till och med fredagen
  i veckan. En tabell per kampanj igen, alla rutor går att fylla i. Samma fredag kan därför stå på två kampanjer (två order, var sin
  kampanjs pris). Innevarande veckas kampanj är öppen till och med fredag. Uppföljningen i Kampanjer är inte ändrad.
- **Orderhistorik:** läget "Under arbete" heter nu "Produktionsplanerad".
- Test: ny test_direktorder.py, test_kampanjorder.py uppdaterad; 44/44 grupper godkända.

## 2026-12-08 – del 73: säljaraktiviteten framhäver kampanjordrar

- Mattias: "Säljaktiviteten ska framhäva kampanjordrar". **Fliken Säljaraktivitet (ringlistan):** stort grönt kort överst med
  kampanjordrar (raden KORDER) i kronor, antal och andel av ordervärdet (+ veckan när Idag är vald). Kolumnen *Kampanjordrar* står direkt
  efter säljaren, grön, med jämförelse mot eget snitt; dag för dag har kampanjkolumnen först. Övrig försäljning visas diskret.
- **Ordning:** säljarna sorteras på veckans kampanjordrar (kronor, sedan antal) i stället för totalt ordervärde.
- **Skärmvyn Säljaraktivitet** (display.html, `activity`): kampanjkortet först och dubbelt så brett, listan heter *Kampanjordrar idag per
  säljare* och stapeln visar kampanjordrar. Säljare utan kampanjorder idag visas gråa.
- `saljaktivitet.py`: nytt fält `korder_pct` (kampanjens andel av ordervärdet), skärmdatat får det också. Inaktuell rad i förklaringen
  ("orderns summa i Fortnox") rättad till exkl. moms och utan emballage/frakt. Påverkar bara säljaraktiviteten (flik + skärmvy).
- Test: test_saljaktivitet.py utökad (andel, ordning, skärmvyn, kolumnordning). run_tests.py 44/44.

## 2026-12-08 – del 72: kundordrar hämtas från Fortnox varje minut

- Den automatiska orderhämtningen går nu varje minut i stället för var tionde (`fortnox.ORDER_EVERY_S = 60`). Bara ordrar som ändrats
  sedan förra hämtningen frågas efter (lastmodified), så det blir ett till några få anrop per minut. Kunder, artiklar, prislistor och
  fakturor hämtas som förut (vid start och en gång per dygn). Gäller när automatisk hämtning är på och försäljningen (Order) är påslagen.
- Följd att känna till: varningen "Fortnox nås inte" kommer efter två misslyckade försök i rad, alltså nu efter ungefär två minuter.
- Filer: `fortnox.py` (en konstant), `static/fortnox.js` (hjälptexten). Test: 43/43 godkända.

## 2026-12-08 – del 71: ta bort testorder och rensa inför driftstart

- **Testläge** (på tills ni går i drift, inställningen `ko_test_mode`): administratören kan ta bort enstaka kampanjorder med knappen
  "Ta bort testorder" under Beställ kampanjer, och rensa alla på en gång under System → Kundinloggningar → Testorder (kräver ordet RENSA,
  valfritt "bara order lagda före datum"). Varje borttagen order sparas hel i arkivtabellen `camp_orders_removed`.
  Rör bara Portalens egna order – ingenting i Fortnox, inga kampanjer, inga kundinloggningar, inget mejl.
- **I drift:** knappen "Vi är i drift – stäng av testläget" spärrar all borttagning (order går då bara att makulera). Kan slås på igen.
- Nya funktioner (bara administratör): GET /api/kampanjorder/testorder, POST /api/kampanjorder/testorder/rensa,
  POST /api/kampanjorder/<id>/tabort, PUT /api/kampanjorder/testlage. Kundinloggningar nekas. Test: 43/43 godkända.

## 2026-12-08 – del 70: Beställ kampanjer – fredagen med, tydliga rutor, antal i back, butikens marginal, lagda order under veckan

- **Fredagen är med:** tabellerna är nu per kalendervecka (mån–sön) med alla kundens leveransdagar. Priset följer fortfarande
  kampanjveckan (fredag–torsdag): fredagens kolumn är märkt med sin kampanjvecka, har den kampanjens varor, och avvikande pris står
  under rutan. Vara som inte är med på fredagens kampanj går inte att fylla i. Sändningen delas per kampanj som förut.
- **Antalsrutorna syns:** vit ruta med ram och "0" som platshållare i det gula fältet.
- **Antal i back** har en egen kolumn med tydlig siffra.
- **Butikens marginal** (kunden ser "Er marginal"): rek. utpris är inkl. moms och räknas om till exkl. moms med artikelns momssats,
  sedan jämförs det med kampanjpriset. Momssatsen tas ur Fortnox (artikelkortets VAT, annars artikelns senaste kundfakturarad) –
  finns ingen momssats visas ingen marginal, den gissas aldrig. Exempel: 99 kr inkl. 12 % moms mot 33,73 = 61,8 %.
- **Lagda kampanjorder** visas under veckan som i orderhistorikens sök: en orderrad och varorna i en markerad ruta (antal, à-pris, summa).
- Filer: `kampanjorder.py` (weeks per kalendervecka, margin, vat_map), `static/kampanjorder.html`, test_kampanjorder.py.

## 2026-12-08 – del 69: knappen "Till toppen"

- Alla sidor med menyn har fått en knapp "↑ Till toppen" nere till höger. Den syns när man har rullat ned en bit (t.ex. på
  Drift och omstart) och tar en till sidans topp. Syns inte i utskrifter, och inte på skärmvyer eller kundens sidor.
- Fil: `static/ps-nav.js`. Test: test_nav.py utökad; 43 grupper (42 godkända i helkörningen, den 43:e var testets egen förväntan – rättad och godkänd).

## 2026-12-08 – del 68: modultest för kundfördelning och nyckeltal (te-modules, nattpass)

- Nytt test `devtools/tests/test_crm_kpi.py`, inlagt i `run_tests.py` (körs även med `--snabb`). Egen tillfällig databas, påhittade data,
  inga Fortnox-anrop. Kontrollerar affärsreglerna i CLAUDE.md: BK/PK/LK = kommun (inte LKAB), manuell klassificering vinner per fält,
  B2B/Mattias är systemreferenser (B2B-order → kundens ansvariga säljare, utan ansvarig = okänd), förslag på ansvarig säljare = flest korder
  (senaste året 3×) annars flest ordrar, och vilka rader `kpi.lines` räknar (inte 0 kr, emballage 600–610 och ordet emballage, frakt T,
  Korder-raden, kundersättningsordrar, makulerade, dolda kunder; levererat före beställt; vikt gram → kg).
- Ingen programkod i appen ändrad. Påverkar inga moduler. Uppgift te-modules → tested.
- Test: test_crm_kpi.py 26/26, run_tests.py 43/43.

## 2026-12-08 – del 67: prislista (PDF, Excel, mejl), skärmarna fyller hela skärmen, säljarskärmen mot eget 8-veckorssnitt

- **Ny sida Prislista** (/prislista, Meny → Sälj → Prislista) för personalen: välj prislista (ICA, Coop …) eller sök upp en kund och få
  kundens prislista. På listan står bara prislistans namn, aldrig kundens. Ordinarie pris ur Fortnox prislista (exkl. moms), inga
  kampanjer. Bara aktiva artiklar med pris i prislistan; emballage, frakt och KORDER visas inte. Grupperad på produktgrupp (CATEGORY),
  med EAN, antal per back och prissteg. Sök i listan.
  - **PDF** med logga, sidfot och sidnummer (egen PDF-skrivare `minipdf.py`, inget installerat), **Excel**, och **Mejla till kund**
    med PDF och/eller Excel som bilaga (kundens e-post föreslås när kunden är vald; varje försök loggas i `pl_mail`).
  - Säljledning/admin: **dölj artiklar** (gäller alla prislistor) och ge en prislista ett eget visningsnamn.
  - Nya filer `prislista.py`, `minipdf.py`, `static/prislista.html`; nya tabeller `pl_hidden`, `pl_mail` (additiva). Rutter under
    /api/prislista (läsa: säljbehörigheter, dölja/byta namn: säljledning/admin; kundinloggningar nekas). `salj.send_mail` har fått
    den valfria parametern `attachments` (inget annat ändrat – befintliga utskick påverkas inte).
- **Informationsskärmarna använde bara halva skärmen** på Raspberry Pi: äldre Chromium förstår inte CSS-förkortningen `inset`.
  Bytt till top/right/bottom/left i `display.html`, `skylt.html` och menyn (`ps-nav.js`).
- **Skärmen Säljarna – kampanjorder:** jämförelsen är nu veckan mot säljarens **snitt de senaste åtta veckorna**. B2B och Mattias står
  med som egna rader märkta "ej säljare" (räknas inte i laget). Bara den som har kampanjorder i perioden står med (inte den som bara
  öppnat kunder – därför kom "Administratör" med).
- **Orderhistorik, sök på produkt:** orderraderna är tillbaka som förut, med de träffade varorna i en markerad ruta under ordern
  (art.nr, vara, antal, à-pris, summa). Sammanställningen per vara överst är kvar.
- Test: ny test_prislista.py; 43/43 grupper godkända.

## 2026-12-08 – del 66: produktgrupper – tom CATEGORY= gav påhittade grupper på skärmen

- Skärmen "Veckans försäljning" visade grupperna "\\NPACK_SIZE=\\NVIP=TRUE" och "\\NVIP=TRUE": artiklar där raden CATEGORY= står tom
  fick nästa rad i anteckningen som gruppnamn. `signage.product_groups` läser nu anteckningen rad för rad (samma läsning som VIP och
  PACK_SIZE) och tar bara värdet på CATEGORY-raden. Tom CATEGORY = Okategoriserad. Gäller också prognosen, som använder samma grupper.
- Test: test_signage.py utökad. 42/42 godkända.

## 2026-12-08 – del 65: skärm "Säljarna – kampanjorder", tydligare produktsök i orderhistoriken, flera följesedlar på en gång

- **Ny skärmvy "Säljarna – kampanjorder (med namn)"** och skärmmallen *Säljkontoret – kampanjorder per säljare* (Skärmar → koppla en skärm
  till mallen). Räknar bara order med raden KORDER där säljaren är Vår referens, på orderdatum, exkl. moms och utan emballage/frakt.
  Överst laget: i dag, veckan, mot förra veckan vid samma tid, mot bästa veckan av de åtta senaste. Per säljare: aktivitet i dag
  (öppnade kunder, kontakter), kampanjorder i dag och i veckan, prickar mån–fre, **eget tempo** (veckan mot säljarens eget snitt så här
  långt in i veckan), "bästa dag" och "n dagar i rad". Nederst upp till tre uppmuntrande rader som räknas fram ur siffrorna, och
  kundernas egna B2B-order för sig. Inga påhittade mål, inga kundnamn. Visas bara på skärmprofiler där namn är tillåtna.
  Ny funktion GET /api/saljaktivitet/kampanj (samma behörighet som säljaraktiviteten). Tabellen krymper så att alla säljare får plats.
- **Orderhistorik – sök på produkt** visas nu som en produktvy: en ruta per vara (köpt n gånger, totalt antal, senast, senaste pris)
  och en rad per träffad orderrad med leveransdag, order, antal, pris, summa och läge.
- **Flera följesedlar/orderbekräftelser på en gång:** bocka för order i orderhistoriken (eller alla på sidan) och tryck
  "Skriv ut markerade". /foljesedel?order=A,B,C – varje order börjar på nytt ark med egen sidnumrering; order kunden inte får se
  ger bara en felrad. Högst 40 åt gången.
- Test: 42/42 grupper godkända (test_saljaktivitet.py och test_kampanjorder.py utökade).

## 2026-12-08 – del 64: sök på produkt i orderhistoriken

- Orderhistoriken (Beställ kampanjer → Orderhistorik, både för personal och inloggad kund) har ett sökfält. Skriv produktnamn eller
  artikelnummer – listan visar bara order som innehåller varan, och den träffade raden visas direkt under ordern (fet när ordern öppnas).
  Flera ord måste finnas i samma orderrad. Går att kombinera med filtret Kampanjorder. En kund söker bara i sina egna order.
- GET /api/kampanjorder/historik har fått parametern q. Test: 37/37 godkända.

## 2026-12-08 07:30 – installation i produktionen (Mattias i chatten: "Uppdatera")

- Del 58–63 som väntade installerade: plocklista + avstämning efter avbrott, varning när Fortnox inte nås, utloggad flik, loggbrus, invalid_scope. Produktionens filer jämfördes först med utvecklingskopian (inga direktändringar), gamla versioner i `kod-backup\2026-12-08_0730\`, testsviten 42/42 före installation. Ny tabell `fd_pick_snap` skapas vid start (additiv). Kräver omstart.

## 2026-12-08 – del 63 (nattpass 06:45): avstämning efter Fortnox-avbrott på plocklistan

- **Ny ruta "Avstämning efter avbrott"** överst på Plocklistan (`/plocklista`, syns bara när det finns något att stämma av, kommer inte med på utskriften). Uppgift fd-reconcile.
- **Så fungerar det:** när plocklistan visas medan Fortnox inte nås (avbrottsläget från del 61) sparas vad listan innehöll – en bild per avgångsdag och avbrott, bara för dagar från 3 dagar bakåt till 14 dagar framåt. Kopian ändras inte under avbrottet, så bilden är det som plockades. Så länge Fortnox inte nås står "Väntar på Fortnox". När Fortnox svarar och orderhämtningen gått klart efter bilden (`fx_ord_last_sync`) jämförs bilden med kopian: **Ny order** (plocka den), **Ändrad** (rad före → nu), **Makulerad** (ta ur det plockade), **Flyttad** (till annan avgång), **Plocka nu** (raderna saknades i kopian under avbrottet), **Borta**. "Markera som genomgången" sparar namn och tid.
- **Inget skickat i kapp:** orderkön (fd-queue) finns inte – den kräver Mattias godkännande att skriva order till Fortnox. Det står under rutan.
- **Påverkade moduler (beroendeanalys):** `plock.py` (ny tabell `fd_pick_snap` – additiv `CREATE TABLE IF NOT EXISTS`, skapas också vid behov i äldre databas; nya rutter GET `/api/plocklista/avstamning` och POST `/api/plocklista/avstamning/<id>/klar`, samma behörigheter som plocklistan, kundkonton nekas; GET `/api/plocklista` sparar bilden under avbrott), `static/plocklista.html`, `sysmap.py` (modultext + scenariot "Fortnox ligger nere"). Läser `fortnox.health()` och inställningen `fx_ord_last_sync` utan att ändra dem. Inga Fortnox-anrop, ingen order ändras.
- Beslutskön: ny fråga **d-label** (etiketter ZT231: skrivarens IP-adress och dagens etikett som förlaga) – fd-label blockerad tills svar.
- Test: `test_plock.py` 49/49 (avbrott simuleras med omstart av testservern: bild sparas, väntar, ny/ändrad/makulerad/flyttad/plocka nu, genomgången, 404, 401, utskrift), `run_tests.py` 42/42 inkl. starttest med äldre databas. Inte installerat i produktionen.

## 2026-12-08 – del 62 (nattpass 03:40): plocklista ur Portalens kopia (fungerar när Fortnox är nere)

- **Ny sida Plocklista** (`/plocklista`, ☰ Meny → Lager → Plocklista, knapp i Kontrollcenter): vad som ska plockas en avgångsdag (Fortnox leveransdag = avgång från fabriken), grupperat per leveranssätt (ordern, annars kundkortets). Allt läses ur Portalens kopia – inget anrop till Fortnox och ingenting skrivs.
- **Per order:** kund, ordernummer, Vår/Er ref, vikt där den är känd, bockruta per rad. KORDER plockas inte, textrader ("Kunden hämtar …") visas som meddelande, emballage märks och räknas inte. Fakturerade order märks; avvikande levererat antal visas. Makulerade order är inte med. Order vars rader inte hämtats listas för sig ("kan inte plockas härifrån"). Länken **Följesedel ↗** öppnar den befintliga följesedeln (som redan byggs ur kopian).
- **Summa per artikel** per leveranssätt och för hela dagen (antal order, känd vikt). **Utskrift** A4 utan fyllda ytor, valfritt nytt papper per leveranssätt. Inga priser på listan.
- **Källan syns alltid:** "Ur Portalens kopia – senast hämtat från Fortnox … (x tim sedan)". När Fortnox inte nås visas samma röda text som statusraden (bygger på den väntande ändringen från del 61).
- **Påverkade moduler (beroendeanalys):** ny fil `plock.py` (ny rutt GET /api/plocklista, behörighet calls/calls_admin/sale/manage_stock/manage_users, kundkonton nekas), `server.py` (import, init, rutt, sidadressen /plocklista – inget annat ändrat), `sysmap.py` (modul i registret + texten "Fortnox ligger nere"), `static/ps-nav.js` (en menyrad), `static/control.html` (en knapp). Läser `kpi._weights`, `insikter`-reglerna och `fortnox.health()` utan att ändra dem. Ingen databasändring.
- Test: ny `devtools/tests/test_plock.py` 29/29 (påhittade order: leveranssätt, KORDER, emballage, makulerad, saknade rader, summa och vikt, inga priser, felaktigt datum, mobil utan sidledsrullning, utloggad, Fortnox nere). Inte installerat i produktionen.

## 2026-12-08 – del 61 (nattpass 01:00): varning när Fortnox inte nås

- **Röd remsa överst på alla sidor med statusraden** när Fortnox inte går att nå: "Fortnox nås inte sedan kl 12:15 – siffrorna är från 2026-12-07 10:38 (2 tim gamla). Portalen visar det som senast hämtades." Under: orsakstyp (ingen kontakt / certifikat / driftstörning hos Fortnox) och "kontrollera i Fortnox innan du lovar något". Sidan flyttas ned så att menyn inte döljs; "Dölj" gäller fliken tills läget ändras.
- **Statusraden:** lampa 1 (Fortnox) och 2 (Hämtning) blir röda med samma uppgifter. Förut visade lampa 2 "Senast …" även när hämtningen misslyckats (tiden sätts vid varje försök).
- **Informationsskärmarna:** röd remsa överst ("Fortnox nås inte sedan 12:15 – siffrorna är från 10:38 (2 tim gamla)"), skärmen flyttas ned så att loggan och klockan syns, och statusraden nere säger "Fortnox nås inte – siffror från …". "Fortnox hämtat" visar nu datum när det inte är i dag.
- **Hur det mäts (fortnox.py):** varje anrop som redan görs registreras i `_http` – svarar Fortnox (även 4xx) nås Fortnox; nätverksfel, certifikatfel och 5xx räknas som "nås inte". Varningen kommer efter två misslyckade försök i rad eller 10 minuter och försvinner vid första svaret. "Siffrorna är från" = senaste lyckade hämtning (200 på GET). Läget sparas i settings (`fx_down_since`, `fx_down_count`, `fx_down_reason`, `fx_data_ok`) och överlever omstart. Inga extra anrop till Fortnox, utvecklingsmiljöns spärrar räknas inte.
- **Påverkade moduler (beroendeanalys):** `fortnox.py` (gemensam Fortnox-kopia – bara registrering i `_http`, inga ändrade anrop eller data), `systatus.py` (statusraden, också i Kontrollcenter via `lights()` – samma returformat), `display.py` (skärmdata får `fortnox_down`), `static/ps-status.js` (alla sidor med statusraden), `static/display.html`. Ingen ny rutt, ingen ny behörighet, ingen databasändring utöver nya nycklar i befintliga tabellen settings.
- Test: ny `devtools/tests/test_fortnox_down.py` 35/35 (låtsas-Fortnox på 127.0.0.1 + egen testserver med skärmbilder dator/mobil/skärm). Inte installerat i produktionen.

## 2026-12-08 – del 60: Beställ kampanjer – alla kampanjveckor på samma sida

- Kortet "Kommande kampanjer" (del 59) är borttaget. I stället visas **alla kommande kampanjveckor under varandra**, var och en med sin
  vanliga tabell med gula antalsrutor per leveransdag och "Redan lagt". Man fyller i alla veckor och skickar allt med ett tryck;
  summan räknas över alla veckor. Servern får en sändning per vecka (egen kontrollnyckel per vecka, pris räknas per vecka).
- Varje vecka har rubriken "Kampanjvecka N · leverans fre d/m – tor d/m", så att det syns att kampanjveckan går fredag–torsdag.
- Vecka bakåt (bara personal) nås med "← Visa veckan före". Adressen innehåller vecka bara när en vecka är uttryckligen vald.
- Test: två kampanjveckor fylls i och skickas på en gång, en order per vecka/leveransdag med rätt veckopris. 37/37 godkända.

## 2026-12-07 – del 59: följesedel på riktiga A4-sidor, Beställ kampanjer, kundinloggningar på egen sida

- **Följesedel och orderbekräftelse** (samma sida, samma sidfot): dokumentet byggs nu som riktiga A4-ark, både på skärmen och i utskriften.
  En lång order delas på flera sidor med rubrikrad överst och en likadan sidfot längst ned på varje sida: företag · org.nr · certifiering,
  telefon · order-mejl, och "Sida x av y" till höger. Summan står en gång, på sista sidan. Knappraden visar antal sidor.
- **Beställ kampanjer** (f.d. Kampanjbeställning): "Byt kund" öppnar ett sökfält på plats med förslag medan man skriver
  (pil upp/ned, Enter, Esc) – ingen ny sida, och vald vecka behålls. Nytt kort **Kommande kampanjer** visar alla publicerade
  kampanjveckor för kundens prislista (nio veckor framåt) med varor, kampanjpris, rabatt och om order redan är lagd.
  Utan vald vecka öppnas närmaste vecka som har en kampanj.
- **Kundinloggningar** har flyttat till en egen sida, /admin/kundinloggningar (System → Kundinloggningar), som bara säljledning och
  administratörer når: översikt över alla kunder med inloggning, skapa, nytt lösenord, stäng av, e-post. Ny funktion
  GET /api/kampanjorder/kundkonton (samma behörighet). En inloggad kund når varken sidan eller funktionerna (testat).
- Tester: lång order (80 rader) delas på ark utan att något skrivs över sidfoten och PDF:en får lika många sidor; byt kund på plats;
  kommande kampanjer; kundinloggningssidan och spärren för kunder. 37/37 grupper godkända.

## 2026-12-07 (V1, del 58)
- **Systemöversikt (Administration → Systemöversikt, /admin/systemoversikt) – första versionen.** En levande kartläggning som läses ur systemet självt varje gång sidan öppnas: alla API-funktioner ur serverns ruttlista, alla sidor, alla databastabeller, alla Fortnox-anrop, externa adresser, bakgrundsjobb och AI-anrop ur källkoden. 16 undersidor: Översikt, Alla sidor och funktioner (sökbart register med filter och export till Excel/CSV), Systemkarta (klickbar, zoom och filter), Dataflöden, Fortnoxintegration (egen ruta för det som kan ändra i Fortnox), Externa integrationer, Databaser och lagring, Behörigheter och åtkomst (matris), Automatiseringar, AI-användning, Säkerhet och risker, Systemberoenden, Moduler och driftsättning, Granskningsmatris, Ändringshistorik och Utvecklingsstatus.
- Varje uppgift är märkt **auto** (läst ur kod/databas), **manuell** (registret i sysmap.py) eller **ej verifierad**. Inget gissas, och inga lösenord, nycklar eller tokens visas. Bara administratörer når sidan.
- **Uppdatera kartläggningen** sparar en ögonblicksbild och loggar vad som ändrats: nya publika funktioner, nya skrivningar till Fortnox, nya externa mottagare och vidgad åtkomst märks som viktiga.
- **Kontroller i testkörningen** (stoppar installation): ny publik funktion, ny funktion för kundinloggning, ny Fortnox-skrivning, ny extern adress eller ny programfil utan modul i registret gör testet rött tills den godkänts medvetet.
- Kartläggningen ändrar ingen affärslogik och anropar aldrig Fortnox. Produktionslåsning, versioner per modul, tre miljöer och godkännande före driftsättning (krav 16–17) är INTE införda – granskningsmatrisen visar det som "Åtgärd krävs". Plan presenteras för Mattias först.
- **Följesedeln:** tonersnål utskrift (inga fyllda ytor), sidnumrering, ingen kvittensrad; moms och summa inkl. moms tas ur Fortnox-ordern; beställt antal skrivs aldrig ut på en klar order; mottagaren är bara leveransadressen (namn från leveransadressen, annars kundens namn); telefon och order@petterssonschark.se i sidfoten.
- **Orderbekräftelse:** en order under arbete visas som Orderbekräftelse i stället för Följesedel.
- Test: ny testgrupp test_sysmap.py. 37/37 testgrupper gröna.

## 2026-12-07 (V1, del 57)
- **Egen följesedel med pris** (/foljesedel?order=nr, knappen "Följesedel" i orderhistoriken). Byggd efter exemplet från Fortnox-mallen "Följesedel med pris" men mer lättläst: leveransdatum med veckodag, total vikt, antal emballage och leveransform överst; mottagare med kundnummer och er referens; leverantör med vår referens och orderdatum; rader med levererat antal, enhet, pris och radsumma.
- **Tillagt jämfört med Fortnox-mallen:** radsumma och summor (varor, emballage, summa exkl. moms), avvikelse mot beställt ("beställt 10" under raden), textrader på ordern som ett tydligt meddelande, etiketten Kampanjorder, kvittensrad (mottaget av, datum och signatur) och sidfot med org.nr och certifiering.
- Hämtas ur Portalens kopia av ordern – inget anrop till Fortnox, så den fungerar även när Fortnox är nere. Den tidigare hämtningen av PDF från Fortnox är borttagen. En kund når bara sina egna order. Order som inte är klara visar beställt antal och säger det.
- Totalvikt = kg-rader + styck × artikelns vikt; emballage räknas inte. Raden KORDER skrivs inte ut.
- Test: test_kampanjorder.py utökad. 36/36 testgrupper gröna.

## 2026-12-07 (V1, del 56)
- **Orderhistoriken:** läget heter nu "Klar för fakturering" i stället för "Levererad". Kolumnen "Vår referens" är tillagd.
- **Kampanjorder i historiken:** order med raden KORDER märks med etiketten "Kampanj", och knapparna "Alla order" / "Kampanjorder" filtrerar listan. KORDER-raden visas inte som orderrad för kunden.
- **Följesedel:** knappen "Följesedel" på varje order öppnar orderns utskrift som PDF direkt från Fortnox. Bara läsning (Fortnox förhandsvisning, som inte markerar ordern som utskriven). Fortnox använder den utskriftsmall som är satt på ordern – "Följesedel med pris" ska alltså vara orderns mall i Fortnox; Portalen ändrar aldrig mallen. En kund når bara sina egna order.
- Test: test_kampanjorder.py utökad. 36/36 testgrupper gröna. Följesedeln är inte provad mot riktiga Fortnox (spärrat i testmiljön).

## 2026-12-07 (V1, del 56 – nattpass 21:55)
- **Utloggad flik:** när inloggningen går ut (efter 12 timmar) medan en flik står öppen visar appen inloggningen med texten "Inloggningen har gått ut – logga in igen." Förut såg sidan ut som vanligt medan bakgrundsfrågorna fick 401/403 – i produktionen 2026-12-07 från 20:57 ca 800 anrop i timmen från servern-PC:n.
- Fortnox-indikatorn och notiserna frågar inte servern förrän någon loggat in igen; Fortnox-hämtningens förlopp slutar fråga. Statusraden (alla sidor) frågar var 5:e minut när den inte är inloggad, och direkt när fönstret får fokus.
- Skärmförhandsgranskning: servern svarar 401 (inte 403 "kräver behörigheten Skärmar") när inloggningen saknas, och den gula etiketten säger "inloggningen har gått ut, logga in i Portalen igen". Den frågar då var 5:e minut. Kioskskärmarna påverkas inte.
- Filer: `static/index.html`, `static/ps-status.js`, `static/fortnox.js`, `static/display.html`, `display.py`. Ny test: `devtools/tests/test_sessiongone.py` 17/17 (baslinjen 8/17). run_tests.py 39/39.
- Inte installerat i produktionen.

## 2026-12-07 (V1, del 55)
- **Orderhistorik för kunden:** ny flik "Orderhistorik" bredvid "Beställ kampanj" på beställningssidan. Kundens order ur Fortnox (Portalens kopia), nyast först, med leveransdag, er referens, läge och rader. Varuvärdet är exkl. moms och utan emballage. Kunden ser bara sina egna order; inga interna anteckningar lämnas ut. Säljare ser samma flik för vald kund.
- **Merförsäljning:** när man trycker "Lägg kampanjorder" visas först högst tre förslag på kampanjvaror som inte ligger i ordern – "1 back …" till kampanjpris. Förslagen räknas ur kundens egen orderhistorik (det ni brukar köpa, sedan nyheter med viktiga varor först). Inget läggs till utan en bock, och ingen AI gissar priser.
- **E-post per inloggning:** varje kundinloggning kan ha en e-postadress för utskick. Säljledaren fyller i den under "Kundens inloggningar", och kunden kan själv ändra den och tacka nej till utskick. Själva utskicket är inte byggt än.
- **Kunden kan inte titta bakåt:** en kundinloggning ser bara innevarande kampanjvecka och högst åtta veckor framåt.
- **Rättat: antal i back** i kampanjregistret hämtas nu från `PACK_SIZE` på artikelkortet i Fortnox, i stället för det som skrevs in senast.
- Test: test_kampanjorder.py utökad. 36/36 testgrupper gröna.

## 2026-12-07 (V1, del 54)
- **Kundinloggning (intern, inte publicerad):** kunden loggar in på /kund med sitt kundnummer från Fortnox och ett lösenord. Lösenordet sparas som hash i Portalens databas, aldrig i klartext och aldrig i Fortnox. Kunden ser bara sin egen butik, sin kampanjlista och sina egna order; vår referens blir "B2B" och er referens personens namn.
- **Flera inloggningar per butik:** den första heter kundnumret (t.ex. 30016), nästa 30016-2, 30016-3 … med eget namn och lösenord. Säljledaren skapar dem på Kampanjbeställning (rutan "Kundens inloggningar"), får ett engångslösenord som visas en gång, och kan ge nytt lösenord eller stänga av. Personal som byter butik får en ny inloggning i den nya butiken.
- **Skydd:** ett kundkonto har inga behörigheter – servern släpper bara fram beställningssidan och dess tre rutter, alla andra sidor och API:er nekas. Kontot spärras i 15 minuter efter 5 felaktiga lösenord (kundnummer går att gissa). Eget lösenord måste väljas vid första inloggningen, minst 10 tecken, inte bara siffror. Nytt lösenord eller avstängning avslutar pågående inloggningar.
- Inget är publicerat mot internet. Publicering kräver Mattias godkännande och säkerhetsplanens steg 1–3.
- Test: test_kampanjorder.py utökad med 17 fall för kundinloggningen. 36/36 testgrupper gröna.

## 2026-12-07 (V1, del 53)
- **Kampanjbeställning i Portalen** (Sälj → Kampanjbeställning, /bestallning): välj kund, se veckans kampanj för kundens prislista och fyll i antal per leveransdag i de gula rutorna – som i gamla B2B-portalen. En order sparas per leveransdag, med vår referens = inloggad säljare, er referens och meddelande.
- **Mejl till orderkontoret:** varje order mejlas till order@petterssonschark.se med artiklar, antal, kampanjpris och raden KORDER. Går mejlet inte iväg ligger ordern kvar, felet visas på ordern och mejlet kan skickas igen. **Ingenting skrivs till Fortnox.**
- **Regler:** priset räknas alltid på servern (ordinarie pris i prislistan × (1 − rabatt)); bara kundens leveransdagar (DELIVERY_DAYS i kundens anteckning, annars mån–fre) i kampanjveckan fredag före–torsdag; minsta order respekteras; dubbelklick ger inte dubbla ordrar; order makuleras, raderas aldrig.
- Anteckningar på kund- och artikelkort läses nu rad för rad ur hela kortet (gemensam funktion).
- Test: ny testgrupp test_kampanjorder.py. 36/36 testgrupper gröna.

## 2026-12-07 (V1, del 52)
- **Recepturkostnad för alla recept som PDF:** ny knapp "Recepturkostnad (PDF)" under Recept (bara för administratörer). Sidan listar alla recept med råvaror, tarm, arbete, förpackning, övrigt material, självkostnad, marginal och pris per kg färdig vara – räknat av samma kalkyl som i receptet. Välj grupp, sortering och om råvarorna ska visas under varje recept, och tryck "Skriv ut / spara som PDF". Recept med råvaror utan pris markeras rött. Dolda recept och gamla original är inte med.
- **Att göra-listan:** ny rubrik "Arbeta vidare när Fortnox är nere" med fem uppgifter (varning, orderkö, plocklista, etiketter, avstämning).
- Test: ny testgrupp test_receptkostnad.py. 35/35 testgrupper gröna.

## 2026-12-07 (V1, del 52 – nattpass 18:50)
- **Renare logg:** när webbläsaren eller en skärm stänger anslutningen innan svaret skickats (WinError 10053 på Windows) skrivs nu en rad i `logs\app.log` – "webbläsaren stängde anslutningen innan svaret skickats (ingen åtgärd behövs)" – i stället för två–tre tracebacks och ett falskt "500". Riktiga fel i appen syns precis som förut.
- Fil: `server.py` (Handler.handle_one_request, dispatch). Ny test: `devtools/tests/test_clientgone.py` 13/13 (återskapar felet: baslinjen gav 6/13). run_tests.py 36/36.
- Inte installerat i produktionen.

## 2026-12-07 (V1, del 51)
- **Rättat: viktiga varor hittades inte.** `VIP` och `PACK_SIZE` lästes bara när de stod först i artikelns anteckning. Anteckningarna har en nyckel per rad, och radbrytningen tolkades fel. Nu hittas nycklarna på vilken rad som helst. Påverkar skärmen Veckans viktiga varor, märkningen i prognosen och backar.
- Test: nytt fall med flera rader i anteckningen. 34/34 testgrupper gröna.

## 2026-12-07 (V1, del 50)
- **Viktiga varor i prognosen:** artiklar med `VIP=true` på artikelkortet märks "Viktig", och knappen "Bara viktiga varor" filtrerar både satsvyn och artikelvyn.
- **Backar:** för styckvaror med `PACK_SIZE` på artikelkortet visas veckans behov även i backar i prognosen, och orderdjupsskärmen får kolumnen Backar och en stjärna på viktiga varor.
- Test: test_prognos.py och test_signage.py utökade. 34/34 testgrupper gröna.

## 2026-12-07 (V1, del 49)
- **Appen heter Portalen** i stället för Lagersaldo (Mattias beslut): sidtitel, rubrik, mejltexter, datapaketets rubrik och skärmarnas sidfot. Lagermodulen heter "Lager" i rubriken. Mappnamn på servern och CSV-filen "Lagersaldo_datum.csv" är oförändrade.
- Test: 34/34 testgrupper gröna.

## 2026-12-07 (V1, del 48)
- **Ny skärm: Veckans viktiga varor.** Artiklar med `VIP=true` på artikelkortet i Fortnox listas per leveransdag med antal, backar och vikt – samma uppställning som skärmen i gamla B2B-portalen. Med är allt som ligger på order och inte är klart (hänglåset kvar), även försenade leveransdagar, som markeras röda. Backar räknas som antal / `PACK_SIZE` för styckvaror. Färdig skärmmall "Produktionen – veckans viktiga varor" läggs upp vid omstart; vyn går också att lägga in i andra skärmprofiler.
- Läser bara från Fortnox. Inga priser eller belopp visas på skärmen.
- Test: test_signage.py utökad (VIP/PACK_SIZE på artikelkortet, per leveransdag, klara/makulerade/fakturerade räknas inte). 34/34 testgrupper gröna.
- **Säkerhetsgranskning genomförd** (ingen kod ändrad): 15 verifierade brister, 0 kritiska, 4 höga. Rapport och åtgärdsplan väntar på Mattias beslut.

## 2026-12-07 (V1, del 47)
- **Kampanjer syns i produktionsprognosen:** artiklar som ligger på en aktiv kampanj i Lagersaldo den veckan märks med kedja och rabatt, både i vyn per artikel och under receptet i satsvyn. Bredvid står vad som brukar säljas på kampanjorder per kampanjvecka (ur ordrar med raden KORDER, de åtta senaste kampanjveckorna). Volymen läggs inte på behovet automatiskt – ni tar ställning på mötet.
- Artiklar som ligger på kampanj men saknar prognos listas för sig.
- Gäller kampanjer som är upplagda och aktiva i Lagersaldo – kampanjer som bara finns i B2B-portalen syns inte.
- **Tester:** test_prognos.py utökad, run_tests.py 34/34.

## 2026-12-07 (V1, del 46)
- **Enklare kampanjadministration – veckovy som i B2B-portalen:** välj prislista och veckor (Från/Till ÅÅÅÅ-VV). Alla veckor ligger under varandra som ett kalkylblad. Skriv direkt i de gula rutorna – varje ruta sparas när du lämnar den. Ange *Pris* eller *Rab %*, den andra räknas ut. Ny artikel: skriv artikelnumret på sista raden i veckan. Veckan behöver inte skapas först, och *Aktiv* slås av och på med en bock.
- *Antal i back* och *Min order* följer med artikeln från förra gången den var på kampanj. *Vikt* och *Ord pris* hämtas från Fortnox. *Kopiera förra veckan hit* fyller en tom vecka. Enter går till nästa rad.
- Det tidigare gränssnittet (välj kampanj, öppna, spara) är borttaget.
- **Tester:** test_kampanj.py 44 kontroller, run_tests.py 34/34.

## 2026-12-07 (V1, del 45)
- **Lägg upp kampanjer i Lagersaldo (Sälj → Kampanjer → fliken *Kampanjer – lägg upp och ändra*):** en kampanj per vecka och prislista. Lägg till artiklar, ange rabatt i procent, rekommenderat utpris, minsta order, antal i back och meddelande. Ordinarie pris hämtas från prislistan i Fortnox och ändras aldrig härifrån; kampanjnetto och butikens marginal räknas ut direkt. *Kopiera till ny vecka* tar med artiklar och rabatter. Status utkast, publicerad eller avslutad; bara utkast går att ta bort.
- **Det här är steg 1:** kampanjerna sparas i Lagersaldo men skapar inga ordrar och skickar ingenting till Fortnox. Beställning och order kommer i nästa steg, mot ett testbolag först.
- Behörighet att lägga upp: Ringlista administratör, Ledning eller Admin. Säljare kan se kampanjerna.
- **Tester:** test_kampanj.py utökad till 34 kontroller, run_tests.py 34/34.

## 2026-12-07 (V1, del 44)
- **Kampanjuppföljning (ny sida /kampanj, i menyn under Sälj):** kampanjförsäljning per kampanjvecka – kronor, kg, ordrar och kunder. Per kedja (prislista), vem som lade ordern (kunden själv via B2B eller vilken säljare), vilka kunder som köpt, vilka som brukar köpa men inte gjort det den här veckan, och artiklarna mot snittet de åtta veckorna före. Tryck på en vecka för att se den.
- **Så räknas det:** kampanjorder = order med raden KORDER. Avgång måndag–torsdag hör till veckans kampanj, fredag–söndag till nästa veckas (levereras till butik på måndagen). Exkl. moms och utan emballage. Bara läsning.
- **Tester:** ny test_kampanj.py (19 kontroller), run_tests.py 34/34.

## 2026-12-07 (V1, del 43)
- **Rättat: ordrar med raden KORDER är kampanjordrar, inte defektering.** B2B-portalens kampanjsystem lägger till orderraden KORDER som egen märkning (Mattias 2026-12-07). Säljaraktivitet (sidan och skärmen) och skärmen Säljare försäljning visar nu *Kampanj (Korder)* och *Övrig försäljning* (defektering, direktorder m.m.). Siffrorna är desamma – bara rubrikerna var omvända.
- Kundens egna ordrar i portalen har Vår referens B2B, säljarens har säljarens referens.

## 2026-12-07 (V1, del 42)
- **Kopiera ingrediens:** ny knapp *Kopiera* i ingrediensdialogen (Recept → Ingredienser → öppna en ingrediens). Dialogen fylls med samma uppgifter som en ny ingrediens – namn med "(kopia)", näringsvärden, allergener, pris och kopplingar. Inget sparas förrän du trycker Spara, och originalet ändras inte.
- **Tester:** ny test_ingcopy.py (9 kontroller), run_tests.py 33/33.

## 2026-12-07 (V1, del 41)
- **Dölj skärmarna (ny mobilsida /dolj):** öppnar du länken döljs alla informationsskärmar och temperaturskylten direkt – de visar bara loggan tills du trycker *Visa skärmarna igen*. Skärmarna reagerar inom cirka 5 sekunder, och inga siffror skickas från servern medan de är dolda. Kräver inloggning och behörigheten Skärmar, Ledning eller Admin. Finns även i menyn (System → Dölj skärmarna), där inget döljs förrän du trycker.
- **Tester:** ny test_dolj.py (15 kontroller), run_tests.py 32/32.

## 2026-12-07 (V1, del 40)
- **Samma regel i hela systemet: belopp räknas utan moms och utan emballage** (Mattias 2026-12-07). En gemensam funktion (`signage.doc_values`) räknar ordervärdet ur orderraderna enligt säljreglerna. Den används nu även i Kontrollcentrets orderkontroll (ordervärde mot kundens vanliga) och i ringlistans orderhistorik, som tidigare visade orderns totalbelopp inkl. moms och emballage. Säljarskärmen och Säljaraktivitet använder samma funktion.
- **Tester:** test_signage.py utökad, run_tests.py 31/31.

## 2026-12-07 (V1, del 39)
- **Veckans försäljning räknas på leveransdag:** allt som är sålt med leveransdag i veckan (mån–sön) är med, även det som inte är levererat än. Månadstotalen gäller hela kalendermånaden på samma sätt. Exkl. moms och utan emballage. *Dagens orderingång* uppe till höger är kvar och visar det som faktiskt sålts i dag.
- **Produktgrupp = CATEGORY på artikeln i Fortnox** (t.ex. `CATEGORY=KORV:PARISAREKP` ger gruppen KORV). Hela artikelkortet hämtas nu från Fortnox (bara läsning, högst 800 kort per hämtning), så första gången kan det ta ett par hämtningar innan alla grupper finns. Skärmen visar hur många artikelkort som är hämtade.
- **Säljare försäljning och Säljaraktivitet: ordervärde exkl. moms och utan emballage/frakt.** Tidigare användes orderns totalbelopp (inkl. moms och emballage). Nu summeras orderns räknade rader enligt säljreglerna.
- **Artikelvikt:** vikten läses även från artikelkortet när den saknas i artikellistan.
- **Tester:** test_signage.py utökad, run_tests.py 31/31.

## 2026-12-07 (V1, del 38)
- **Skärmen Veckans försäljning – produktgrupp ur Fortnox-artikeln:** gruppen (KORV, FÄRDIGMAT, SÄSONG …) läses från artikeln i Fortnox. Vilket fält det är letas upp automatiskt bland de hämtade artikeluppgifterna och står utskrivet på skärmen; hittas inget används lagerkategorin och det står också utskrivet.
- **Beställd vikt, packad vikt och viktskillnad** för månaden räknas ur orderraderna (beställt och levererat antal × artikelns vikt). Packat och skillnad räknas bara på klara ordrar.
- **Orderdjup = allt som ligger på order och inte är klart**, oavsett leveransdag (även gårdagens). Klara, fakturerade och makulerade ordrar är inte med.
- **Tester:** test_signage.py utökad, run_tests.py 31/31.

## 2026-12-07 (V1, del 37 – nattpass 15:50, ej installerat)
- **Fortnox – nekad koppling syns tills den är löst:** när Fortnox svarar `invalid_scope` (en ikryssad behörighet finns inte på integrationen i Developer Portal) sparas det och fliken *Anslutning* öppnas med en röd ruta: när det hände, vilka behörigheter som kryssats i sedan senaste lyckade kopplingen (märkta *ej godkänd av Fortnox*), att nuvarande koppling fungerar som förut, och två vägar vidare. Knappen *Återställ till senast godkända behörigheter*. Raden överst på Fortnox-sidan visar varningen. Rutan försvinner när behörigheterna återställs/bockas ur eller nästa koppling lyckas.
- **Varför:** produktionens logg 14:48–14:51 – fem försök i rad nekades; felet syntes bara som ett kort meddelande och sidan öppnade fliken Artiklar.
- Efter Fortnox omdirigering hoppas startsidan Min arbetsyta över, så att Fortnox-sidan och meddelandet alltid visas.
- **Tester:** ny test_fortnox_scope.py (23 kontroller), run_tests.py 32/32.

## 2026-12-07 (V1, del 36)
- **Tre nya skärmvyer (Skärmar & mål):** *Veckans försäljning* (orderingång per produktgrupp, vikt, månaden hittills), *Orderdjup* (kommande ordrar per artikel med antal och kg) och *Säljare försäljning* (i dag/vecka/månad delat i K = Korder, Ö = övrigt, T = totalt; visas bara där namn är tillåtna). Två färdiga skärmprofiler läggs upp vid nästa start. B2B och Mattias visas för sig, märkta "ej säljare".
- **Prognos – satser per artikelnummer:** när receptet fälls ut visas hur stor del av en sats varje artikel motsvarar (artiklarna sprutas var för sig).
- **Prognos – På order före Veckans behov:** ny kolumn som visar vad som redan ligger på order, både per recept och per artikel.
- **Prognos – klara ordrar räknas inte som bokat:** en order som är klar för fakturering (inte *Ej klar*, hänglåset borta) räknas inte längre, den är redan plockad. Samma regel som lageravdraget (Fortnox → Försäljning).
- **Tester:** ny test_signage.py, test_prognos.py utökad, run_tests.py 31/31.

## 2026-12-07 (V1, del 35)
- **Prognos – en sats är receptet som det är inskrivet:** satsens storlek är nu summan av receptets ingredienser (minus tillverkningslättnaden). Fältet *standardsatsvikt* behöver inte fyllas i; det används bara om receptet saknar rader. Raden under receptet visar hur satsen räknats.
- **Lagret dras bara av när lagret är live:** färdigvarulagret räknas av från behovet först när *Dra av sålda artiklar automatiskt* är ikryssad under Fortnox → Försäljning. Innan dess dras inget av och kolumnerna för lager visas inte.
- **Tester:** test_prognos.py utökad, run_tests.py 30/30.

## 2026-12-07 (V1, del 34)
- **Ljust och mörkt läge:** alla sidor har nu samma utseende, och ljust är standard. Byt under ☰ Meny → *Mörkt läge* / *Ljust läge* (uppe till höger i menyn). Valet sparas i webbläsaren och gäller alla sidor. Informationsskärmarna påverkas inte.
- **Produktionsprognos – färdigvarulagret dras av:** per artikel räknas lagret i dag minus det som väntas gå ut före veckan, och bara resten räknas om till satser. För innevarande vecka räknas bara det som är kvar att leverera. Artiklar utan lagerartikel visas som "finns inte i lagret".
- **Inget avrundas i beräkningen:** behovet i satser visas med två decimaler, kg med en. Kolumnen *Förslag* (närmaste halva sats uppåt) finns kvar bredvid.
- **Menyknappen** ligger nu i sidhuvudet även på Ledning och Budget (låg ovanpå loggan).
- **Tester:** test_prognos.py (lager, decimaler) och test_nav.py (tema) utökade, run_tests.py 30/30.

## 2026-12-07 (V1, del 33)
- **Produktionsprognos i satser per recept:** prognosen räknas om till kg per recept (antal × artikelns vikt) och delas med vad en sats ger (satsvikt minus svinn). "Tillverka" är behovet avrundat uppåt till närmaste halva sats, och sidan visar hur mycket som blir över. Tryck på ett recept för att se artiklarna bakom. Vyn *Antal per artikel* finns kvar som eget val.
- **Inget gissas:** artiklar utan receptkoppling, artiklar utan vikt och recept utan satsvikt listas för sig och räknas inte in. Kopplingen artikel → recept är den som redan finns på receptet (Fortnox-artiklar).
- **Tester:** test_prognos.py utökad med 7 kontroller för satser, run_tests.py 30/30.

## 2026-12-07 (V1, del 32)
- **Gemensam meny på alla sidor:** knappen "☰ Meny" längst till vänster i sidhuvudet öppnar en panel med allt du har behörighet till, grupperat (Start, Lager, Recept, Sälj, Ekonomi och ledning, Kvalitet, System), sökbart och med "Senast använda". Ctrl+K öppnar menyn. Sidan man står på är markerad. Flikar i en annan del av appen öppnas direkt. Fakturerad försäljning har fått statusraden.

## 2026-12-07 (V1, del 30 – installerad 2026-12-07 i chatten)
- **Kvalitet → HACCP-planer (ny sida /admin/kvalitet/planer, knapp från Kvalitet):** planerna A–H ur pärmen ligger som förslag, 107 kontrollpunkter. Granska punkt för punkt (oförändrad / ändra / stryk), jämförelse mot faroanalysen 2021 där den finns, lägg till punkter ur faroanalysen eller egna. När allt är granskat fastställs planen som ny utgåva – låst kopia med namn, datum och anteckning, med utskriftsvy. All text kommer ur pärmen eller skrivs av er; inga gränsvärden hittas på och inga kontroller aktiveras. Nya tabeller `hp_points`, `hp_log`, `hp_editions`. Beslut d-haccp-plans.

## 2026-12-07 (V1, del 29 – pass 12:40, installerad 13:20)
- **Fortnox – certifikatfel förklaras:** produktionens logg visar att hämtningen misslyckas sedan omstarten 12:15 med `CERTIFICATE_VERIFY_FAILED` (datorn kan inte kontrollera Fortnox certifikat). Förut stod det bara "Kontrollera att servern har internetåtkomst". Nu: vad som hänt, att inget hämtats eller skickats, stegen (öppna api.fortnox.se i Edge på servern så att Windows hämtar saknade rotcertifikat, kontrollera datum/tid, undanta Fortnox i antivirusets HTTPS-kontroll) samt Python-, OpenSSL-version och sökväg för felsökning. Felet visas en gång, inte en gång per del.
- **Säkert andra försök:** vid certifikatfel provas certifikatlistan i paketet `certifi` (om det finns installerat) eller filen i miljövariabeln `PS_CA_FILE`. Lyckas det används listan därefter. Certifikatkontrollen stängs aldrig av.
- **Tester:** ny test_fortnox_cert.py (11 kontroller, låtsas-HTTPS-server med eget testcertifikat – inget mot Fortnox), run_tests.py 28/28.

## 2026-12-07 (V1, del 28)
- **Lönsamhet → Datapaket (ny flik):** skapar en fil (.md) med sammanställda siffror – nyckeltal, fakturerat per månad, bokförd bruttovinst, artiklar, kunder, möjligheter, produktionsprognos, säljaraktivitet, el och frakt – som laddas upp i Grok eller en annan AI. Kundnamn och säljarnamn bara om det kryssas i. Kontaktuppgifter, recept, nycklar och kundanteckningar finns aldrig med. Varje export loggas. Inget öppnas mot internet. Ny tabell `dp_log`.

## 2026-12-07 (V1, del 27)
- **Grok (xAI) som valbar AI-motor:** under AI-inställningarna (Sälj → Insikter → Inställningar) väljer du om AI-knapparna ska besvaras av Claude eller Grok. Egen xAI-nyckel och modellnamn. Samma underlag och samma regler oavsett motor. Lagersaldo anropar xAI – ingenting öppnas mot internet, och AI:n kan inte ändra något. Standard är fortfarande Claude.

## 2026-12-07 (V1, del 26 – arbetspass, installerad 2026-12-07 10:40)
- **Drift – omstart efter installation:** ny ruta *Programfiler och omstart* under Utvecklingscentret → Drift. Visar när appen startades, om nya programfiler (.py) väntar på omstart och vilka, knappen *Starta om nu* och valet *Automatisk omstart efter installation*: *På natten (00–05)* (standard), *När ingen sparat något på 10 min* eller *Bara med knappen*. Notis *Nya programfiler väntar på omstart* när något installerats; den stängs efter omstarten.
- **Säker omstart:** de nya filerna provstartas i en separat process först. Startar de inte görs ingen omstart, appen kör vidare med de gamla filerna och en notis (hög) skapas. Ingen omstart medan en säkerhetskopia tas eller en skrivning pågår. Loggen visar vem/vad som begärde omstarten och vilka filer som var nya.
- **kor_server.bat** sätter `PS_SUPERVISED=1` (appen vet då att den startas igen). Raderna före python-raden har samma längd som förut, så filen kan bytas medan appen kör. Startad med start.bat kan appen inte starta om sig själv – Drift säger det.
- **Tester:** ny test_restart.py (30 kontroller), run_tests.py 24/24.

- **Backkonton:** 3512 och 3598 ligger nu under *Räknas inte* i kontoindelningen (Mattias 2026-12-07) och räknas inte in i bokförd bruttovinst.

## 2026-12-07 (V1, del 24)
- **Produktionsprognos (ny sida /admin/prognos, länk under Lager och Sälj):** förväntad utleverans per artikel och dag för denna vecka till fyra veckor fram. Bas = median av samma veckodag de 8 senaste veckorna, säsongsjusterad mot samma kalendervecka förra året (0,3–4×) när historik finns, jämförd med det som redan är bokat. Säkerhet per artikel, utskrift. Ny behörighet "Se orderprognosen för produktionen" (inga priser). Ingen AI, inget skrivs.

## 2026-12-07 (V1, del 23)
- **Lönsamhet → El och frakt (ny flik):** lista över leverantörerna ur leverantörsfakturorna där du trycker El eller Frakt. Förslag utifrån konteringen (53xx energi, 57xx frakt) räknas inte förrän du tryckt. Kostnad per månad exkl. moms, andel av fakturerad försäljning och fakturerad frakt till kund bredvid. Inte fördelad på artiklar (kräver fördelningsnyckel). Ny tabell `cost_suppliers`. Beslut d-profit-costdata.

## 2026-12-07 (V1, del 22 – arbetspass, installerad 2026-12-07)
- **Lönsamhet – varifrån kommer bruttomarginalen?** (återkoppling [11] "känns låg utifrån den jag inventerat fram"): ny ruta under Översikt med formeln, kostnaden uppdelad på receptkalkyl / lagerpris / Fortnox inköpspris (försäljning, kostnad, bruttovinst och marginal för var och en), receptkalkylens delar (råvara inkl. kryddor och tarm, förpackning, arbete, övrigt material) och marginalen *utan arbetskostnad* – den är närmare jämförbar med en marginal ur inventering eller bokföring, där arbetet ligger på personalkontona. Artiklar som säljs under kalkylerad kostnad listas med pris, kostnad per enhet och varifrån kostnaden kommer, och marginalen utan dem visas. Bara summor av siffror som redan räknas – inga nya antaganden.
- **Kontrollcenter – vad är det till för?** (återkoppling [10]): förklaring överst: rutorna för dagens åtgärder, avvikelsekontrollen av ordrar innan plock, vad varje flagga betyder (samma gränser som koden använder) och vad man gör (*Stämmer* / *Rättad i Fortnox*). Öppen tills man fäller ihop den.
- **Fakturerad försäljning – går att stämma av** (återkoppling [9] "ser ju bara en massa siffror"): ny sida `/admin/forsaljning` (länk från Ledning) i stället för rå JSON. Per månad: antal fakturor, varav krediter, varor netto, frakt och avgifter, krediter och totalt exkl. moms. Klick på en månad listar varje faktura (nummer, datum, kund, belopp). Steg för steg hur man jämför mot Fortnox och vanliga förklaringar till skillnader. Nytt API `GET /api/forsaljning/manad?m=ÅÅÅÅ-MM` (behörighet Ledningsvyer).
- **Tester:** test_profit.py (+10 kontroller), test_control.py (+2), run_tests.py 22/22.

## 2026-12-04 (V1, del 21 – arbetspass, installerad 2026-12-07)
- **Leveransformer – ändra flera samtidigt** (återkoppling [5] "svårt att ändra flera samtidigt"): ny ruta överst under *Leveransformer & orderstopp* med alla aktiva former i en tabell (utleverans, ledtid, sista beställningstid per veckodag, status).
  - Kryssa i formerna och fyll bara i det som ska ändras: utleveransdagar, transportledtid, Fortnox-matchning och/eller en stopptid för valda utleveransdagar. Resten lämnas som det är.
  - En stopptid ersätter bara just den tiden på de valda dagarna – andra tider och extra stopptider (terminal/destination) lämnas kvar. *Ta bort tiden* tömmer den.
  - *Kopiera alla stopptider från* en annan form till de valda.
  - Allt loggas med värdena före. Inga tider förifylls – du skriver in dem.
- **Mindre att fylla i:** formkorten är hopfällda (klicka på namnet). I kortet visas *Kundens sista beställningstid* och *Vår interna stopptid*; plock, transportör, avgång och leverans ligger under *Fler tider (frivilliga)*.
- **Tester:** ny test_leverans_bulk.py (21 kontroller), run_tests.py 22/22.

## 2026-12-04 (V1, del 20 – arbetspass, installerad 2026-12-07)
- **Budget nås från appen** (återkoppling [7]/[8]): knappen *Budget och prognos ↗* under Idag och Skärmar & mål. Ledning och Budget länkar till varandra, Budget även till Kunder.
- **Okategoriserade kunder i budgetanalysen:** tre listor – *Okänt län* (saknar postnummer), *Övriga Sverige* (postnummer utanför Norrbotten–Gävleborg) och *Saknar kedja och butikstyp* – största kund först, med knappen *Kategorisera under Kunder ↗* som öppnar Kunder filtrerat på just de kunderna.
- **Kunder:** nya filterval *⚠ Okänt län* och *⚠ Saknar kedja och butikstyp*.
- **BK/PK/LK** i början av kundnamnet = Bodens, Piteå respektive Luleå kommun (kedja) och län Norrbotten om postnummer saknas. LKAB och liknande räknas inte. Det du sätter för hand vinner alltid.
- **Säsongsprodukter (Marinera* v10–v34):** fråga i beslutskön (d-seasonal-marinera) om var regeln ska gälla – inte byggt än.
- **Tester:** test_budget.py 53/53 (10 nya kontroller), run_tests.py 21/21.

## 2026-12-04 (V1, del 19 – arbetspass, installerad 2026-12-07)
- **Drift går att hitta** (återkoppling [4] "Hittar inte funktionen"): knappen *Drift ↗* under Lager → Kategorier (bredvid Säkerhetskopia) och *Drift och säkerhetskopior ↗* bredvid Utvecklingscenter öppnar Drift direkt.
- **Utvecklingscentret:** raden *Hoppa till* (Funktioner, Moduler, Drift, Informationsskärmar, Roller, Återkoppling) och knappen 🛠 Drift i sidhuvudet. Länken `/admin/development#drift` hoppar nu verkligen till Drift – förut ritades rubriken först efter att sidan laddats, så man hamnade överst bland ~50 funktionskort.
- **Tester:** run_tests.py 20/20, skärmbilder på dator och mobil.

## 2026-12-04 (V1, del 21)
- **Säljaraktivitet (ny flik i ringlistan, syns för alla säljare):** per säljare och dag – öppnade kunder, kontakter, svarade, inskrivna ordrar och ordervärde. Ordrarna delas i **Defektering (med Korder)** och **Övrig försäljning (utan Korder, t.ex. kampanj)**. En order räknas till den som står som Vår referens; B2B och Mattias räknas inte. Jämförelse mot eget snitt samma veckodag (8 veckor). Idag / veckan / månaden och dag för dag.
- **Öppnade kunder loggas** från och med nu (tabellen `sa_opens`, en rad per säljare, kund och dag).
- **Ny skärmvy "Säljaraktivitet (med namn)"** för informationsskärmar – visas bara på skärmprofiler där namn är tillåtna.

## 2026-12-04 (V1, del 20)
- **Ordermejl → orderutkast (ny sida /ordermejl, länk under Sälj):** säljaren klistrar in kundens mejl och får ett orderförslag med kund, artiklar och antal. Tolkas med regler och kundens orderhistorik – ingen AI. Osäkra rader måste väljas, okända varor gissas aldrig, ovanliga antal varnas. Utkastet sparas och markeras "Registrerad i Fortnox" när säljaren lagt in ordern för hand. Inget skickas till Fortnox. Ny tabell `om_drafts`.

## 2026-12-04 (V1, del 19)
- **Egen behörighet "Godkänna ändringsförslag på artiklar"** (item_approve): kan ges t.ex. produktionschefen utan att den personen ser priser. "Administrera lagret" och Admin har den automatiskt. Man kan inte godkänna sitt eget förslag.
- **Ringlista:** en onådd kund följer med dag för dag (max 5 arbetsdagar) och släpps vid kundens nästa ordinarie ringdag. Märket visar ursprungsdagen ("Från måndag").
- **Genväg "👥 Behörigheter"** uppe till höger för admin, och knappen "Fler ›" när flikar är dolda till höger (flikraden rullar i sidled – Användare och Fortnox låg utanför skärmen).

## 2026-12-04 (V1, del 18)
- **Lager → ändringsförslag på artiklar:** den som inventerar eller tar ut/lägger in kan föreslå nytt namn, art.nr, leverantör eller plats på en artikel. Inget ändras förrän någon med "Administrera lagret" godkänner (hela eller delar av förslaget) eller avslår med anledning. Filtret "Ändringsförslag" och en notis visar vad som väntar. Godkänd ändring loggas på artikeln med vem som föreslog. Ny tabell `item_proposals` (skapas automatiskt, inget befintligt ändras). Förslag om borttag fanns redan.

## 2026-12-04 (V1, del 18 – installerad 2026-12-04 13:05)
- **Behörighetsöversikt** under Användare: alla behörigheter och alla grupper i en tabell. Kryssa direkt – det sparas och gäller på en gång. Det som bara Admin får göra listas längst ner.
- **Ringlistans administration uppdelad:** *ändra kundprofiler*, *leveransformer/orderstopp/kalender* och *import* kan ges var för sig. *Ringlista: administratör* ger alla tre, så befintliga grupper fungerar som förut.
- **Kvalitet** (HACCP-inventering och granskning) kan nu ges till en grupp, inte bara Admin.
- **Tydliga besked:** saknas en behörighet säger appen vilken och var den sätts. I ringlistan visas ett lås och Spara är avstängt i stället för att man sparar och får fel.
- **Tester:** ny test_permissions.py (16 kontroller).

## 2026-12-04 (V1, del 17 – installerad 2026-12-04 13:05)
- **Ringlista – lönsamhetssignal för säljare** (beslut d-profit-access): förslagen i samtalet får en färg.
  - Grön = når målmarginalen, gul = under målmarginalen, röd = säljs under kalkylerad kostnad.
  - Säljaren ser bara färgen, aldrig kostnad, marginal eller belopp. Lönsamma förslag visas först.
  - Målet är det du satt under Lönsamhet → Inställningar. Utan mål visas bara röd – appen hittar aldrig på ett mål.
- **Tester:** test_profit.py kontrollerar signalen (utan mål, med mål, inga belopp i ringlistan).

## 2026-12-04 (V1, del 12 – nattpass, ej installerad)
- **Ringlista – Excel-färgerna** (beslut d-rl-colors): blå = annan person ringer, gul = har inte svarat, orange = ring imorgon, röd text = pallista (intern order).
  - Importen visar betydelsen per rad och en sammanställning per färg.
  - Blå och röd text visas som märken på kunden (dagens lista, kundadministration, profilen) och går att filtrera på under Kundadministration.
  - Gul och orange var dagsmarkeringar i Excel – de visas bara vid importen och blir ingen ringstatus.
  - Röd text på en rad med telefonnummer blir inte intern uppgift automatiskt utan markeras för kontroll.
- **Tester:** testkörningen fungerar i utvecklingsmappen (standardmiljön testas i en kopia utan miljo.txt, arbetsytetestet läser testkopians inkorg).

## 2026-12-04 (V1, del 16)
- **Lönsamhet → Toppprodukter:** rangordning på bruttovinst, omsättning eller volym, med andel, ackumulerad andel och hur många artiklar som står för 80 %.
- **Lönsamhet → Bokföring:** kontogruppen "Räknas inte", för backar och momsfri försäljning av backar. Jämförelse med er egen siffra (45,26 % vid inventeringen 2026-10-31, går att ändra) för räkenskapsåret fram till inventeringen.

## 2026-12-04 (V1, del 15)
- **Leveransformer från Fortnox:** ringlistans leveransformer byggs från leveranssätten i Fortnox register, vilket kräver behörigheten Inställningar. Varje kundprofil får sin form från kundkortets leveranssätt.
  - Ändringar loggas i profilens historik.
  - Tider och stopp som fyllts i här behålls.
  - Former från Excel som inte finns i Fortnox märks "Inte i Fortnox".
  - Formerna uppdateras vid varje Fortnox-hämtning och med knappen *Hämta leveranssätt från Fortnox*.

## 2026-12-04 (V1, del 14)
- **Ringlista, automatisk avbockning:** bara en B2B-order *utan* artikeln Korder bockar av kunden. Ordrar med Korder eller registrerade av en person visas, men bockas av manuellt. Har kunden flera rader bockas raden för lösvikt, LV eller artikelnummer inte av automatiskt.
- **Leveransdag i Fortnox = avgång från fabriken.** Ordrar matchas mot planens avgång. Varje leveransform har en ny inställning för vilka Fortnox-dagar som räknas: Mejeri 1, Mejeri 2 och Tempcon räknar samma dag eller dagen efter. Saknas avgång i planen räknas ordrar som registrerats i dag.
- **Kontrollcenter:** kontrollen av leveransdag görs bara för egen utkörning.

## 2026-12-04 (V1, del 13)
- **Ringlista:** kunder som inte nåddes en arbetsdag följer med till nästa arbetsdag, märkta "Från torsdag" osv. Det gäller kunder som inte ringdes, som inte svarade eller vars återuppringning samma dag inte blev av. Kunder som är klara, har beställt, väntar eller har en återuppringning bokad en annan dag flyttas inte, och inte heller kunder som inte fanns i appen den dagen.

## 2026-12-04 (V1, del 12)
- **Kunder:** ort, adress och postnummer tas från *leveransadressen* på kundkortet. Fakturaadressen sparas separat.
- **Sälj:** förslaget på ansvarig säljare bygger nu på vem som har flest *korder* hos kunden, med vanliga ordrar som reserv. Mattias räknas aldrig som ansvarig säljare.
- **Sälj:** "B2B" (ordersystemet) räknas inte som säljare. B2B-ordrar räknas till kundens ansvariga säljare, och B2B föreslås aldrig som kundansvarig eller som ny säljare.

## 2026-12-04 (V1, del 11)
- **Kontrollcenter** på /admin/kontrollcenter samlar allt som kräver åtgärd idag:
  - ordrar att kontrollera
  - ringlistan och nästa orderstopp
  - öppna uppföljningar och viktiga notiser
  - lönsamhetsuppföljningar och systemstatus

  **Avvikelsekontrollen** jämför kommande ordrar med kundens egen historik, visar underlaget och markeras som kontrollerad eller rättad. Den visas igen om ordern ändras. Ordrar med hög prioritet ger en notis.

## 2026-12-04 (V1, del 10)
- **Ringlista:**
  - "Genomförda importer" med **Ångra import**: profilerna avaktiveras och raderas inte, och importens öppna uppföljningar stängs.
  - En spärr (409) stoppar import av rader som redan finns, och "Ersätt tidigare import" är nu ikryssat från början.
  - En tom ringlista förklarar varför den är tom.
- **Statusraden:** larmen listas under lampa 5.

## 2026-12-04 (V1, del 9)
- **Lönsamhet → Bokföring:** redovisad bruttovinst per månad och år ur Fortnox bokföring. Appen läser periodsaldon (SIE typ 2) och skriver aldrig något. Fliken innehåller:
  - en kontroll mot årets saldo;
  - modellen steg för steg, med en kontoindelning enligt BAS som går att ändra;
  - klick från ett belopp ner till kontona bakom;
  - avstämning mot fakturerat och mot den kalkylerade marginalen, och lagrets bokförda värde per månad;
  - en varning när lagret bara bokförs vid bokslut.

  SIE-filen kan också laddas upp manuellt.

## 2026-12-04 (V1, del 8)
- **Lönsamhet (Profit Intelligence) steg 1** på /admin/lonsamhet med ny behörighet *Lönsamhet*. Sidan räknar fram:
  - kalkylerad bruttovinst och marginal per artikel och kund, med kostnad i ordningen receptkalkyl → lagerpris → Fortnox inköpspris (täckningen visas);
  - möjligheter: kunder med låga priser, artiklar under målmarginal och kostnad som stigit mer än priset, utan dubbelräkning;
  - förbättringslista med ansvarig, status, uppföljning och verkligt utfall;
  - simulator med tre scenarier, AI-frågor på verifierade siffror och en inventering av underlaget.

  Inget ändrar priser, recept eller planer.
- **Statusrad 1–5** på alla sidor: Fortnox, hämtning, fakturor, säkerhetskopia, larm (grön/gul/röd).
- **Fortnox:** begriplig förklaring när Fortnox nekar en behörighet (invalid_scope).

## 2026-12-04 (V1, del 7)
- **Ringlista:**
  - "🤖 Förbered med AI" ger de tre bästa förslagen inför samtalet, med underlaget ur Fortnox-ordrarna (brukar köpa, inte köpt på länge, slutat köpa, säsong, köps av liknande butiker). Kontaktuppgifter skickas aldrig till AI:n.
  - Ny guide för stopptider.
- **Ledning:** fakturerad försäljning (netto exkl. moms, krediter avdragna) visas i en egen sektion skild från orderingången, och på VD-skärmen.

## 2026-12-04 (V1, del 6 – nattpass)
- **Miljöer:** er installation är produktion och fungerar som förut. En utvecklingsmiljö (drift/starta_utveckling.bat) har egen databas och port. Där är skrivning till Fortnox och e-post till kunder spärrade, och en röd list visas nederst.
- **Säkerhetskopior:**
  - Varje natt kl 02:30 (inställbart) tas en kopia som kontrolleras och gallras: 14 dagliga, 8 veckovisa och 12 månadsvisa.
  - Om kopieringen misslyckas skickas en notis.
  - Kopia och kontroll görs under Utvecklingscentret → Drift. Återställning görs med drift\aterstall_sakerhetskopia.bat.
- **Logg och autostart:** loggfil i logs\app.log med rotation och visning i appen. drift\kor_server.bat startar om appen om den stannar, och installera_autostart.bat startar den vid inloggning.
- **Tester:** devtools/run_tests.py kör alla tester i en körning (15 tester).

## 2026-12-04 (V1, del 5)
- **Kvalitet – inventering av HACCP-pärmen 2021 (`/admin/kvalitet`):** alla 197 filer genomgångna (Word, PDF, Excel, Visio). Resultatet:
  - dokumentregister med sidhuvudets datum, utgåva och fastställare;
  - 55 produktbeskrivningar strukturerade (artikel, EAN, kött, fett, näring, ingredienser, hållbarhet, förvaring) och jämförda med receptregistret;
  - HACCP-planer A–H med 107 kontrollpunkter, varav 24 CCP, som förslag;
  - dubbletter och versioner med skillnader;
  - 18 granskningspunkter som kan markeras med status och kommentar.
- Originalen är oförändrade. Rapport: QUALITY_INVENTORY.md.

## 2026-12-04 (V1, del 4)
- **Rättning:** appen startade inte på en databas utan återkopplingstabellen – nu skapas den först.
- **Ringlista & defektering (`/ringlista`, Sälj → Ringlista):**
  - Import av Excel-ringlistan med kundmatchning. Alla kolumner läses, även färger och överstrykningar, och originalet sparas.
  - Dagens dynamiska lista, gemensam kö med reservation, kontaktregistrering med kortkommandon och återuppringning.
  - Orderkontroll mot Fortnox per leverans, uppföljningar till kundansvarig och instruktioner till defekteringen.
  - Veckoplanering med dra-och-släpp, kundadministration med massändring och historik, förbättringsförslag och statistik.
- **Leveransplanering:**
  - Leveransformer och terminaler, veckomatris med stopptider (sex typer, dagsförskjutning, extra stopp) och kundundantag.
  - Beräkning av nästa leverans, orderstopp och ring-senast.
  - Leveranskalender med helgdagar och avvikelser som godkänns innan de börjar gälla.
- **Skärm Defektering & orderstopp** (`/display/defektering`, profilen "Orderkontoret – defektering"): nedräkning per orderstopp, progress, orderingång, meddelanden, svar vid första försöket och undvikna samtal. Ljud är avstängt som standard.
- Nya behörigheter: `calls` och `calls_admin`.
- Plan: 15 effektiviseringsfunktioner analyserade (VISION.md), Planning & Purchasing och Quality i modulregistret.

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
