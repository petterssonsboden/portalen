# Petterssons – Lagersaldo & Recept (intranätsapp)

En webbapp i två delar, med gemensam inloggning:

- **Lager:** lagersaldo, inventering, priser och revisorsrapport. Förifylld med alla 560 artiklar från *Inventering 2026-10-31*.
- **Recept:** ersätter den gamla Receptassistenten. Den innehåller alla 548 recept och 423 ingredienser med näringsvärden och priser.

Appen körs på en dator i ert lokala nätverk, och alla andra öppnar den i webbläsaren på dator, surfplatta eller mobil. Du byter mellan delarna med knapparna **Lager / Recept** uppe till vänster.

## Vad behövs?

Bara **Python 3.9 eller senare**. Inga andra program eller paket behövs.

- **Windows:** ladda ner från python.org. Kryssa i *"Add python.exe to PATH"* vid installationen.
- **Mac/Linux:** Python finns oftast redan.

## Starta

1. Packa upp mappen `lagerapp` på den dator som ska fungera som server (en dator som står på hela tiden).
2. Dubbelklicka på **`start.bat`** (Windows) eller kör `./start.sh` (Mac/Linux).
3. Första gången skrivs ett **adminlösenord** ut i fönstret. Skriv upp det.
4. Fönstret visar också adressen, till exempel `http://192.168.1.20:8080`. Den adressen öppnar alla i webbläsaren.

Låt fönstret vara öppet. Stänger du det, stängs appen.

> **Brandvägg:** Windows frågar troligen om Python får ta emot anslutningar. Välj **Privata nätverk**.
> Vill du ha en adress utan `:8080`? Starta med `python server.py --port 80`.

## Behörighetsgrupper

Varje användare tillhör en **behörighetsgrupp**. Vad grupperna får göra ställer du in under **Användare → Behörighetsgrupper**. Klicka på en grupp och kryssa i. Ändringen gäller direkt för alla i gruppen. Du kan också skapa nya grupper.

Grupperna från början, som du fritt kan ändra:

| Grupp | Från början |
|---|---|
| **Admin** | Allt, inklusive användare och behörigheter. Kan inte begränsas, så att ingen kan låsa ute sig själv. |
| **Produktionschef** | Allt i lager och recept (priser, rapport, ändra recept, ingredienser), men inte användare |
| **Tillverkning** | Ta ut/lägga in, inventera, lägga upp artiklar, se recept och satsningslistor |
| **Paketeringsansvarig** | Som Tillverkning, plus ändringsloggen |
| **Paketering** | Ta ut/lägga in, inventera på inventeringsdagen |
| **Sälj** | Se lager med priser, se recept med kostnadskalkyl. Kan inte ändra något. |
| **Inventerare** | Inventera och lägga upp artiklar, bara på inventeringsdagen |

Behörigheter som går att välja:
- **Lager:** se lagret, ta ut/lägga in, inventera (nej / bara inventeringsdagen / alltid), lägga upp artiklar (nej / bara inventeringsdagen / alltid), se priser och värde, se ändringsloggen, administrera lagret, inventering och revisorsrapport.
- **Recept:** se recept och satsningslistor, se kostnadskalkyl och priser, skapa och ändra recept, hantera ingredienser.

Användare från tidigare versioner flyttas automatiskt: *Användare* hamnar i Tillverkning och *Inventerare* i Inventerare.

Alla saldoändringar loggas med vem, när, före/efter och en kommentar. Saldot kan inte bli negativt. Om två personer tar ut samtidigt räknas båda uttagen rätt.

**Ändra saldo** har tre lägen:
- **Ta ut**: drar av ett antal (till exempel till produktion)
- **Lägg in**: lägger till (till exempel vid leverans)
- **Inventera**: skriver in det räknade saldot direkt

**Beställningspunkt** (admin sätter den per artikel): artikeln får en orange "Beställ"-markering när saldot når nivån. Du kan också filtrera på dem.

## Nya artiklar och pris

Personalen lägger upp nya artiklar med **+ Ny artikel**. De fyller i namn, kategori, enhet och antal. Resten är valfritt, och de anger aldrig något pris. Medan de skriver namnet visas liknande artiklar som redan finns, så att det inte blir dubbletter.

Med behörigheten *Administrera lagret* ser du knappen **Saknar pris** (med antal) ovanför artikellistan. Den visar artiklar utan pris och vem som lade upp dem. Tryck **Sätt pris**, skriv in priset och spara, så försvinner artikeln ur listan. Ska en artikel inte ha något värde skriver du 0.

Rapporten till revisorn varnar om det finns artiklar utan pris, eftersom de annars värderas till 0 kr.

## Ändra många priser på en gång

Fliken **Priser** (kräver behörigheten *Administrera lagret*):

1. Välj en **grupp**: en kategori, en leverantör, eller båda. Du kan också välja *⚠ Saknar pris* eller söka.
2. Skriv in nya priser direkt i kolumnen *Nytt pris*. **Enter** hoppar till nästa rad. Ändrade rader markeras gula och visar förändringen i procent. Ändringar på 50 % eller mer får en varning.
3. Vill du höja allt från en leverantör? Välj leverantören, skriv till exempel **4** i *med procent* och tryck **Tillämpa**. Bocka för enskilda rader om bara de ska ändras. Du kan också sätta samma pris på alla markerade.
4. Tryck **Spara priser**. Alla priser sparas på en gång. Innan dess har inget ändrats, och *Ångra* tar bort allt du skrivit.

Prisändringar sparas med datum, så att rapporter bakåt i tiden använder det pris som gällde då.

## Inventering

1. Under fliken *Inventering* väljer du en **inventeringsdag** och **vad som ska inventeras**: hela lagret eller valda kategorier, till exempel bara *Färdiga produkter*. Stapeln räknar då bara det som ingår, och kategorierna som ingår markeras med en grön prick. De som bara får inventera på inventeringsdagen kan bara räkna och lägga upp artiklar i de valda kategorierna. De som får inventera *alltid* påverkas inte.
2. Den dagen ser alla en stapel som visar hur många artiklar som är räknade (till exempel 214 av 560). Med *Visa bara ej räknade* syns bara det som återstår. När någon trycker *Spara* får artikeln en **grön bock** och raden blir ljusgrön. Bocken visar att artikeln är kontrollerad i dag, och den syns för alla. Med *Visa bara ej räknade* stannar artikeln kvar med sin bock tills man byter vy, så att man ser att sparandet gick igenom.
3. Inventerare kan bara registrera räknat saldo på inventeringsdagen. Andra dagar kan de se saldon men inte ändra dem.

### Kontroll mot förra inventeringen

- **När någon räknar** visas artikelns förra inventerade antal. Skiljer det nya antalet sig mer än gränsen (25 % som standard), eller om förra antalet var 0, visas en varning med uppmaning att kontrollräkna. Man måste trycka **Spara ändå** för att gå vidare.
- **Admin** ser under fliken *Inventering* listan *Avvikelser mot föregående inventering* för valt datum, med de största avvikelserna i kronor överst. Tryck på en rad för att rätta saldot.
- Gränsen ändrar du i rutan *Inventeringsdag*.
- Avvikelserna kommer också med i revisorsrapporten (egen flik i Excel och eget avsnitt i utskriften).

## Rapport till revisorn

Under fliken *Inventering* väljer du **rapportdatum** (till exempel bokslutsdagen) och, om du vill, ett **jämförelsedatum** (till exempel förra inventeringen, 2026-10-31).

- **Ladda ner Excel**: samma upplägg som er inventeringsfil. Den har en flik *Sammanställning* med formler som hänvisar till en flik per kategori (antal × pris = summa), plus en flik med alla saldoändringar under perioden.
- **Skriv ut / PDF**: en utskriftsvänlig rapport med sammanställning, rader för signatur (inventerat av / attesterat av) och detaljlistor per kategori.
- Varje artikel i rapporten visar **senast inventerad** och **inventerad av** (personens namn, eller *Importerad* för saldon från den ursprungliga Excel-filen).

Saldon och priser beräknas så som de var **vid slutet av det valda datumet**. Därför kan du ta fram rapporten för bokslutsdagen i efterhand. Prisändringar sparas med datum. En rapport per 2026-10-31 stämmer med den ursprungliga Excel-filen.

## Mobil

Appen fungerar i mobilens webbläsare. Du kan lägga den på hemskärmen via *Dela → Lägg till på hemskärmen* (iPhone) eller menyn *Lägg till på startskärmen* (Android).

## Glömt lösenord

Personalen har ingen e-post i appen, så det går till så här:

1. På inloggningssidan trycker personen på **Glömt lösenordet?** och skriver sitt användarnamn.
2. Admin ser en röd siffra på fliken **Användare** och en ruta med begäran, med namn, tid och vilken enhet den kom från. Tryck **Godkänn** (eller **Avslå**).
3. På personens egen telefon eller dator visas då ett tillfälligt lösenord, till exempel `cwhv-3349`. Det visas bara en gång. Personen trycker **Logga in** och väljer ett eget lösenord.

Godkänn bara om du vet att det är personen själv som frågar. Annars kan någon logga in och räkna i någon annans namn. En obesvarad begäran gäller i 24 timmar. Ett godkänt lösenord måste hämtas inom en timme.

**Står personen bredvid dig?** Öppna personen under *Användare* och tryck **Skapa nytt tillfälligt lösenord**. Lösenordet visas för dig, och du kan säga det till personen.

Har **admin** glömt sitt lösenord kan en annan admin godkänna begäran. Finns bara en admin kör du `python server.py --reset-admin` på servern.

## Ta bort användare

Under *Användare* trycker du på en person och sedan på **Ta bort användare**. Kontot kan inte logga in längre och försvinner ur listan, och användarnamnet kan användas igen. Personens namn står kvar i ändringsloggen och rapporterna, så att det fortfarande går att se vem som räknade vad. Administratörer kan inte tas bort. Byt deras roll först om det behövs. Vill du bara spärra någon tillfälligt kan du sätta *Status* till *Avstängd*.

## Recept

**Recept** (knappen *Recept* uppe till vänster):

- Listan visar *Aktuella recept* från början. Byt grupp i rullistan. Sökningen letar i alla grupper.
- I ett recept ser du ingredienserna med vikt, andel, pris och kostnad. Bredvid räknas allt ut direkt, med samma formler som i Receptassistenten:
  - **Satsning:** skriv in satsvikten (som färdig vara eller som råvaror före lättnad), så räknas varje ingrediens om. **Satsningslista** skriver ut en lista för produktionen med råvaror och torra ingredienser var för sig, kryssrutor och rader för datum, satsnummer och signatur.
  - **Receptdata:** summa, tillverkningslättnad och färdig vara.
  - **Näringsvärde per 100 g:** energi, fett, mättat fett, kolhydrat, socker, protein, salt med mera.
  - **Kött- och salthalt:** köttråvaror, **kötthalt enligt EU** (fett och bindväv över EU:s gränser för respektive djurslag räknas bort, se *Så räknas kötthalten*) och teknologisk salthalt.
  - **Kostnadskalkyl per kg:** råvaror, tarm, arbete, förpackning, marginal och pris. Visas bara för grupper som får se kostnader. Varnar om någon ingrediens saknar pris.
  - **Ingrediensförteckning:** förslag i fallande ordning. Vattnet minskas med lättnaden.
- **Ändra recept** (kräver behörighet): ändra vikter direkt i tabellen (Enter hoppar till nästa rad). Lägg till ingredienser genom att skriva namnet, och ändra ordning med ↑↓. Tryck **Spara**. Samma ingrediens kan inte förekomma två gånger, precis som i Receptassistenten.
- **Kopiera** skapar ett nytt recept med dagens datum, till exempel för en ny version av ett recept.
- **Historik:** varje gång ett recept sparas sparas den tidigare versionen. Där ser du vem som ändrade och när, och du kan återställa en gammal version.
- Om två personer ändrar samma recept samtidigt varnar appen i stället för att skriva över.
- **Ta bort** flyttar receptet till *Borttagna*, där det kan återställas.

**Ingredienser** (fliken under Recept): näringsvärden i gram per 100 g och pris per kg. En ingrediens kan **kopplas till en lagerartikel**, och då hämtas priset från lagret. Räknar lagret i påsar eller styck anger du hur många kg en enhet väger, så räknas kr/kg ut. Appen föreslår liknande artiklar. Filtret *Saknar pris (används)* visar de 50 ingredienser som används i recept men saknar pris.

Kontrollen mot Excel: näringsvärden, kostnad, lättnad och salthalt har jämförts med Receptassistentens egna formler för riktiga recept och blir identiska.

## Säkerhetskopia

All data finns i filen **`lager.db`** i samma mapp. Som admin finns två knappar:
- **Säkerhetskopia** (under *Kategorier*): laddar ner hela databasen. Den kan läggas tillbaka som `lager.db` om något går fel.
- **Exportera** (ovanför artikellistan): alla saldon, priser och värden som en CSV-fil som öppnas i Excel.

## Glömt adminlösenordet?

Stäng appen och kör:

```
python server.py --reset-admin
```

Då skrivs ett nytt lösenord ut för kontot `admin`.

## Börja om med en ny inventeringsfil

Radera `lager.db` och starta igen. Då läses `seed_data.json` (lager) och `seed_recipes.json` (recept) in på nytt, och all historik försvinner.

## Fortnox (läsning)

Appen kan **läsa** från Fortnox: artiklar med inköps- och försäljningspris, kunder, leverantörsfakturor med rader och kundordrar. **Appen skriver ingenting till Fortnox.**

### Koppla (görs en gång, av en systemadministratör i Fortnox)

1. **I Fortnox utvecklarportal**, i din integration:
   - Välj att integrationen får aktiveras av **endast administratör** (servicekonto).
   - Kryssa i behörigheterna **Artikel**, **Kund**, **Leverantörsfaktura**, **Filkoppling** och **Arkivplats** (fakturabilder), **Order** (om försäljningen ska dras av) och **Företagsinformation**.
   - **Returadress (Redirect URI):** Fortnox kräver https, utom för `localhost`. Två sätt:
     1. *Rekommenderat:* ange en https-adress ni har, t.ex. `https://www.ert-foretag.se/`, både i Fortnox och i appen (*Fortnox → Anslutning → En https-adress ni har*). Efter godkännandet hamnar du på den sidan. Kopiera hela adressen i adressfältet (med `?code=…`) och klistra in den i appen inom 10 minuter.
     2. Öppna appen på själva servern via `http://localhost:8080` och registrera `http://localhost:8080/api/fortnox/callback` i Fortnox.
     Flera adresser kan anges i Fortnox, åtskilda med kommatecken.
2. **I appen**, under *Fortnox → Anslutning*: välj vad appen ska läsa. Bocka bara i det som också är ikryssat i integrationen, annars svarar Fortnox **unexpected scope**. Fyll sedan i **Client ID** och **Client Secret** och tryck **Spara**. Client Secret visas aldrig igen efter att den sparats.
3. Tryck **Koppla till Fortnox**, logga in i Fortnox och godkänn. Du kommer tillbaka till appen, och hämtningen startar.

Krav: servern måste kunna nå internet (`apps.fortnox.se` och `api.fortnox.se`). Leverantörsfakturor kräver licensen Bokföring i Fortnox. Artiklar och kunder kräver Kundfaktura eller Order. Saknas en licens hämtas resten ändå, och ett felmeddelande visar vad som saknas.

### Hämtning

- Sker automatiskt varje natt (kan stängas av) och när man trycker **Hämta nu**.
- Leverantörsfakturor hämtas första gången ett år bakåt, och sedan bara nya och ändrade. Första gången kan ta några minuter, eftersom Fortnox begränsar antalet anrop. Det sker i bakgrunden.

### Använda datan

- **Artiklar:** lista med inköpspris, **senaste fakturerade inköpspris** (från leverantörsfakturorna), försäljningspris, samt vad varje artikel är kopplad till.
- **Koppla lagret:** koppla varje lagerartikel till en Fortnox-artikel. **Koppla alla med samma artikelnummer** gör de säkra kopplingarna på en gång, och för övriga visas förslag via namnet. Filtret *Prisskillnad* visar var lagrets pris skiljer sig från Fortnox. Du kan jämföra med inköpspriset i artikelregistret eller med senaste fakturan. Markera rader och tryck **Uppdatera markerade priser**. Lagrets priser ändras **aldrig automatiskt**, eftersom lagervärdet går till revisorn. Olika enheter (till exempel kg i lagret och st i Fortnox) varnas för.
- **Recept:** en ingrediens kan kopplas till en Fortnox-artikel (i ingrediensdialogen). Receptkalkylen använder då Fortnox inköpspris direkt, eller senaste fakturapris om artikelregistret saknar pris. Ange *kg per lagerenhet* om Fortnox räknar i påsar eller styck.
- **Leverantörsfakturor:** sök och filtrera på leverantör och datum. Tryck på en faktura för att se raderna (med kontonummer och **kontobenämning**, som kräver behörigheten **Bokföring**) och **fakturabilden** (bild eller PDF) med knappar för att öppna och ladda ner. Bilderna kräver behörigheterna **Filkoppling** och **Arkivplats** (kryssa i båda i Fortnox och i appen). De hämtas vid varje hämtning och sparas i mappen `fortnox_filer` bredvid `lager.db`. Mappen kan tas bort när som helst, då hämtas bilderna igen från Fortnox.
- **Kunder:** kundregistret. Kundnamnen föreslås också i fältet *Kund* i recepten.
- **Försäljning (kundordrar):** kräver behörigheten **Order** (licensen Order i Fortnox). Slå på *Dra av sålda artiklar automatiskt* under *Fortnox → Försäljning*. När en kundorder är klar minskas saldot på lagerartiklar som är kopplade till Fortnox-artikeln, med levererat antal. Du väljer vad "klar" betyder: klarmarkerad (inte *Ej klar*) eller fakturerad. Lagret förs bara i appen, inte i Fortnox. Bara ordrar med leveransdatum från startdatumet räknas (förvalt: dagen efter senaste inventeringen). Ordrarna hämtas var 10:e minut. Ändras eller makuleras en order efteråt rättas saldot automatiskt. Varje avdrag syns i ändringsloggen som *försäljning* med ordernummer och kund. Har Fortnox en annan enhet än lagret anger du omräkningen under *Koppla lagret* (t.ex. 1 kartong i Fortnox = 10 st i lagret). Sålda artiklar som inte är kopplade listas så att du kan koppla dem. En lagerartikel kan säljas som **flera Fortnox-artiklar** (t.ex. 10012 till ICA/Coop och 310012 som B-pack till Willys). Lägg till dem under *Försäljning → Försäljningsartiklar* och ange hur mycket som dras från lagret per såld enhet (t.ex. 9 st). Sålda men okopplade artiklar har en knapp **Koppla** som fyller i formuläret.

Behörigheter (under *Användare → Behörighetsgrupper*): **Se leverantörsfakturor** och **Se kunder** styr de delarna. Artiklar och koppling kräver *Administrera lagret* eller *Hantera ingredienser*. Själva anslutningen kan bara Admin göra.

## Logotyper och färger

Appen använder Petterssons Charkuteris logotyp och röda färg. Mathantverk från Norrbotten visas på inloggningssidan, längst ner i appen och på utskrifterna. Filerna ligger i `static/brand/`.

## Bra att veta

- Appen använder vanlig `http` och är gjord för ett internt nätverk. Den ska **inte** göras nåbar från internet.
- Lösenord lagras krypterat (PBKDF2). Inloggningen gäller i 12 timmar.
- Efter 10 felaktiga inloggningar från samma dator spärras inloggningen i 15 minuter.

## Lagerpris och receptpris

Varje lagerartikel har två priser:

- **Lagerpris:** används för lagervärdet, inventeringen och revisorsrapporten. Ändringar sparas med datum.
- **Receptpris:** används i receptkalkylen när en ingrediens är kopplad till lagerartikeln. Lämnas det tomt används lagerpriset. Påverkar inte lagervärdet.

Båda kan ändras i artikeln (*Redigera artikel*), i *Priser* (välj *Lagerpris* eller *Receptpris* högst upp) och under *Fortnox → Koppla lagret* (välj vilket pris som ska jämföras och uppdateras).

## Lagerplatser och sammanslagning

Samma produkt kan ligga på flera lagerplatser med **eget saldo per plats** (t.ex. pallplatser i Frysen Luleå). Artikelns saldo är summan.

- **Slå ihop:** öppna artikeln som ska behållas → *Redigera artikel* → **Slå ihop…**. Välj artiklarna som är samma produkt (liknande namn föreslås). Varje artikels saldo blir en lagerplats. Är lagerpriserna olika väljer du viktat snitt (lagervärdet blir oförändrat) eller att behålla priset. Kopplingar till Fortnox och recept flyttas med. De andra artiklarna tas bort, men historiken finns kvar i loggen.
- **Inventera/ta ut/lägg in:** välj lagerplats överst i rutan. Artikeln får sin bock först när alla platser är räknade, och varje plats får en egen bock.
- **Flytta mellan platser** ändrar inte totalen och loggas som *flytt*.
- **Lägg till, byt namn på eller ta bort platser** under *Redigera artikel*. En plats måste vara tom innan den kan tas bort. En vanlig artikel kan också få fler platser där.
- Försäljning från Fortnox dras från den första platsen.

## Inloggningar

Under *Användare* syns när varje person senast loggade in och var aktiv, och misslyckade försök senaste veckan. Öppna en användare för att se de senaste inloggningarna med tid, enhet och IP-adress. Historiken sparas i 400 dagar.

## Koppla receptens ingredienser mot lagret

*Recept → Ingredienser → Koppla mot lagret* visar alla ingredienser som används i recepten (flest recept först) med en lagerartikel per rad. Välj lagerartikel i fältet eller tryck på ett förslag. **Koppla alla med exakt samma namn** gör de säkra kopplingarna på en gång. Räknar lagret i annat än kg anger du *kg per lagerenhet* (t.ex. 25 för en säck à 25 kg). Kolumnen *Pris i recept* visar vad receptkalkylen räknar med (receptpris, annars lagerpris). Rader där priset ändras mycket mot ingrediensens tidigare pris markeras. **Exportera lista** ger en CSV-fil för Excel. **Snabbuppdatera priser:** välj t.ex. gruppen *Kryddor/Aromer*, skriv nya priser i kolumnen *Nytt pris kr/kg* (Enter går till nästa rad) eller ändra alla visade med procent eller till ett fast pris, och tryck **Spara priser**. Okopplade ingredienser får nytt eget pris. Kopplade uppdaterar lagerartikelns receptpris (eller lagerpris, du väljer), omräknat med kg per lagerenhet. Välj *Alla aktiva ingredienser* för att även se de som inte används i något recept.

## Recepten är låsta – och kan alltid återställas till originalet

- Recepten öppnas **låsta**. Satsvikt, satsningslista och utskrift fungerar ändå. För att ändra trycker man **✎ Redigera recept**, och **Klar** eller **Avbryt ändringar** låser igen.
- Varje recept har ett **original**. Vid uppdateringen blir alla recept som de ser ut då original. Nya recept får sitt original när de skapas.
- Ett recept som skiljer sig från originalet märks **ändrad** i listan och får en gul rad med **Visa original** och **Återställ till original**. Det nuvarande innehållet sparas alltid i historiken innan det återställs.
- I listan finns valet *Ändrade mot original*. Där kan Admin trycka **Återställ alla … till original**.
- Bara Admin kan **Göra till nytt original** när en ändring ska gälla framåt.
- Prisändringar på ingredienser och i lagret räknas in direkt i kalkylerna – recepten behöver inte sparas om för det.

## Satsning utifrån en ingrediens

I rutan *Satsning* kan man välja **Utgå från: En ingrediens**, välja ingrediensen (t.ex. Lamm I) och skriva hur många kg som finns (t.ex. 15). Hela satsen räknas om så att den ingrediensen blir exakt 15 kg, och raden markeras i receptet. Satsningslistan som skrivs ut visar *Satsen utgår från 15,000 kg Lamm I* överst. Inget sparas i receptet.

## Receptuppgifter, kopiera och att komplettera

- **Ändra uppgifter** (i ett låst recept): namn, kund, datum och signatur. Innehållet ändras inte, och en återställning till originalet behåller de nya uppgifterna.
- **Kopiera till nytt**: skapar direkt ett nytt, sparat recept med samma innehåll (även kostnader). Du anger namn, kund, datum, signatur och receptgrupper.
- **Saknar näringsvärde**: insatsvaror där alla näringsvärden är 0 färgas orange i receptet, med en rad under tabellen som säger hur många det gäller.
- **Att komplettera** (egen flik i Recept): alla insatsvaror som saknar pris och/eller näringsvärde, de mest använda först. Siffran på fliken visar hur många som återstår. Tryck på en rad för att fylla i.

## Ingrediensförteckning per insatsvara

I ingrediensrutan finns *Heter i förteckningen* (t.ex. Nitritsalt → **salt**, Lamm I och Lamm II → **lammkött**, slås då ihop) och *Tillsatser som hamnar sist* (t.ex. **konserveringsmedel (E250)**). Skriv **-** om varan inte ska synas själv. Tillsatser placeras alltid sist, och samma funktion slås ihop: *konserveringsmedel (E250, E252)*. Förslaget i receptet har knappen **Kopiera text** (utan procent). Kontrollera alltid förslaget mot gällande regler.

## Priser i ingrediensrutan

Rutan visar alltid både **receptpris** och **lagerpris** och vilket som används i recepten. Okopplad ingrediens: receptpriset är ingrediensens eget pris. Kopplad: lagerartikelns receptpris, annars dess lagerpris (båda kan skrivas in direkt).

## Dolda recept

Admin kan trycka **🔒 Dölj** på ett recept. Då ser bara Admin det: det syns inte i listor, sökning eller antal för andra, och går inte att öppna, kopiera eller skriva ut för dem. Dolda recept märks *dold* och samlas under *Dolda* i listans meny. **Visa för alla** tar bort döljningen.

## Kostnader och Fortnox-produkter i receptet

- **Kostnadskalkyl → Ändra**: tarm, arbete, förpackning och marginal (kr per kg färdig vara) ändras direkt utan att låsa upp receptet. Kostnaderna räknas inte som ändring av receptet och behålls vid återställning till originalet.
- **Produkter i Fortnox**: koppla receptet till de Fortnox-artiklar som tillverkas av det (t.ex. 10012 och 310012). Ange kg per såld enhet för styckvaror. Panelen visar självkostnad per enhet, försäljningspriset i Fortnox och marginalen i kr och %.

## Tarmkostnad per kg

I kostnadskalkylen finns **räkna ut** vid Tarm. Ange tarmpris (per meter, per härva med meter per härva, eller per styck med längd), fyllnadsdiameter i mm, densitet (förvalt 1,05 kg/liter) och ev. svinn %. Appen räknar kg korv per meter (π × r² × densitet), meter tarm per kg och kostnad per kg – per kg färdig vara räknas tillverkningslättnaden in. **Använd som tarmkostnad** fyller i värdet, och uppgifterna sparas på receptet så att de finns kvar nästa gång. Tarmen kan kopplas till en **lagerartikel** (fältet *Tarm i lagret*). Då hämtas priset från lagret (receptpris, annars lagerpris), och tarmkostnaden i receptet räknas om automatiskt när priset i lagret ändras.

## Flera behörighetsgrupper per användare

En användare kan tillhöra flera grupper (t.ex. Paketering + Sälj) och får då alla gruppernas behörigheter tillsammans. Välj grupperna i användarens ruta. Ingår Admin har personen alltid all behörighet. Det måste alltid finnas minst en aktiv administratör. Ordningen kan flyttas med ↑ ↓ (gäller bara det receptet). Då visas **Ändrad ordning** överst i förteckningen, och **Återställ till beräknad** tar tillbaka fallande vikt. Egen ordning används också i Kopiera text och på utskriften.

## Byt råvara i ett recept (admin)

Vid varje ingrediens i receptet finns **⇄ byt** (bara admin). Välj en annan råvara – liknande namn föreslås, eller sök. Bytet gäller **bara det receptet**, vikten behålls, och andra recept påverkas inte. Receptet låses upp; tryck **Spara**. Receptet märks då som ändrat mot originalet och kan återställas.

## Skriv ut flera satsningslistor

Kryssa i **Välj flera för utskrift** överst i receptlistan, markera recepten (även från olika grupper/sökningar) och tryck **Skriv ut N satsningslistor**. Varje recept skrivs ut med en full sats på en egen sida. Välj om full sats är **receptets vikter** (som de står i receptet) eller **standardsatsvikt** (recept utan standardsatsvikt använder sina vikter).

### Flytta tillsatser fritt i ingrediensförteckningen
Tillsatser från "Sist i deklarationen" (t.ex. konserveringsmedel (E250)) hamnar sist som standard, men kan nu flyttas med ↑↓ var som helst bland ingredienserna. Ordningen sparas per recept, markeras som "Ändrad ordning" och kan återställas med "Återställ till beräknad". Samma ordning används i Kopiera text och utskrift.

### Övrigt material (i Kostnadskalkylen)
Övrigt material läggs in i receptets Kostnadskalkyl på två sätt:
- Per kg färdig vara (material som följer vikten, t.ex. nät och clips). Kostnaden visas som raden "Övrigt material" och ingår i självkostnaden per kg.
- Per förpackning för varje kopplad Fortnox-artikel (film, etikett, tråg). Kostnaden läggs på självkostnaden per såld enhet under Produkter i Fortnox.
Priset är receptpriset, annars lagerpriset. Med "dra från lager" ikryssat dras materialet av när ordern är klar. Material per kg räknas om med produktens vikt (t.ex. 0,4 kg för 1021).
Obs: står förpackningen redan som "Förpackning" kr/kg i kostnadskalkylen räknas den två gånger. Sätt den då till 0.

### Vad en lagerartikel används till
Klicka på en lagerartikel (saldo- eller redigeringsrutan) och öppna "Används till". Där visas recept som har den som ingrediens (med vikt), recept där den är kopplad som tarm, Fortnox-artiklar den säljs som och produkter där den är material. Klicka på ett receptnamn för att öppna receptet.

### Rökprogram
Rökprogram (nummer, namn, steg med typ, temp, kärntemp, LFH, till tid/kärna och tid, samt anteckning) hanteras från receptet: "Rökprogram"-rutan → Hantera/Ändra programmet, eller "+ Nytt rökprogram…" i listan. Välj program för receptet i fältet Rökprogram. Det skrivs ut på satsningslistan.
Vid första start läses programmen från rökklistan in (data/rokprogram.json). Programmen var handskrivna – kontrollera dem, särskilt de med anteckning.

### Gör till nytt original – det gamla sparas
När admin trycker "Gör till nytt original" sparas det gamla originalet först som säkerhetskopia, t.ex. "Julkorv 2026 (gamla)". Finns det namnet redan läggs datumet till, t.ex. "Julkorv 2026 (gamla 2026-12-03)". Kopiorna ligger i en egen kategori, "Gamla original", i receptlistan (bara för admin). De kommer inte med i sökningar, under Dolda, under "Sök även bland dolda" eller under "Används till".

### Satsvikt = råvaror före tillverkningslättnad
Satsvikten på recepten och satsningslistan avser nu råvarorna som vägs upp, före tillverkningslättnaden. Exempel: 100 kg och 6 % lättnad betyder att du väger upp 100 kg och får 94 kg färdig vara. Vill du räkna från färdig vara väljer du "Färdig vara (efter lättnad)" under Utgå från. Standardsatsvikten och "Standardsatsvikt" vid utskrift av flera recept räknas också som råvaror.

### Allergener
I ingrediensdialogen (Ingredienser, eller klicka på ingrediensnamnet i ett recept) kryssar du i vilka av de 14 EU-allergenerna en insatsvara innehåller, t.ex. senap och selleri i en krydda. Receptet visar då en röd ruta "Innehåller allergener" med vilka ingredienser det gäller, ingrediensraden får en röd markering och namnet står i fetstil i ingrediensförteckningen. Satsningslistan och receptutskriften har samma ruta överst och markerade rader. Text kopierad med "Kopiera text" har ingen fetstil, så markera allergenerna själv på etiketten.

### Priser i recepten – bara admin
Priser, kostnadskalkyl, råvarukostnad, Fortnox-priser och marginaler i recepten (och på receptutskriften) visas bara för admin. Behörigheten "Se kostnadskalkyl och priser i recept" är borttagen. De som har "Hantera ingredienser" ser fortfarande priserna under Ingredienser och Att komplettera, men inte i recepten.

### Sök lagerartikel i ingrediensdialogen
Ovanför "Koppla till lagerartikel" finns ett sökfält. Skriv delar av namnet, kategorin, leverantören eller artikelnumret (t.ex. "krydd peppar"). Listan visar då bara träffarna. Klicka på en träff, eller tryck Enter för att välja den första.

### Varning: lagerpris högre än receptpris
När ett nytt lagerpris blir högre än artikelns receptpris visas en varning, eftersom recepten då räknar med ett för lågt pris. Varningen syns direkt medan du skriver, och du får bekräfta innan det sparas. Det gäller i artikeldialogen, under Priser (raden markeras "⚠ över receptpris"), när du uppdaterar priser från en leverantörsfaktura och i ingrediensdialogen. Har artikeln inget eget receptpris används lagerpriset, och då blir det ingen varning.

### Kategori och pris i listorna för lagerartiklar
Överallt där du väljer en lagerartikel visas kategorin, enheten och lagerpriset bredvid namnet, t.ex. "Småfläsk — Köttråvara · Kg · 20,75 kr/Kg". Det gäller kopplingslistan under Ingredienser och dess förslag, ingrediensdialogen, övrigt material, tarmkalkylen, försäljningskopplingar och leverantörsfakturor. Det gör det lättare att se att du kopplar rätt artikel, t.ex. inte en etikett eller en artikel i Frysen Luleå.

### Vikt per enhet på lagerartikeln (kg-pris i recepten)
Lagerartiklar som inte räknas i kg (st, säck, påse …) har fältet "Vikt per enhet (kg)", t.ex. 5 för en 5 kg-säck. Recepten räknar kg-priset som lagerpris (eller receptpris) delat med vikten. Ändrar du vikten i lagret ändras alltså kg-priset i alla recept som använder artikeln. "Kg per lagerenhet" i ingrediensdialogen och kopplingslistan sparas på samma ställe. Står vikten i namnet, t.ex. "(0,96kg)", föreslås den. Vid uppgraderingen hämtas vikterna från befintliga ingredienskopplingar.

### Filtrera och sortera på gamla priser
I lagerlistan finns val för den som ser priser:
- Hur länge sedan priset uppdaterades: 1 mån, 3 mån, 6 mån, 1 år, 2 år, "Aldrig uppdaterat sedan import" eller ett eget datum.
- Vilket pris: lagerpris eller receptpris.
- Sortering: äldst pris först eller senast uppdaterat först.
Vid lagerpriset visas när det senast sparades och hur länge sedan det var. Filtret fungerar ihop med kategori, sökning och de andra filtren.
Ett pris räknas som uppdaterat när det sparas: i artikeldialogen (om det ändras), under Priser, från en leverantörsfaktura eller via ingrediensdialogen. Från en faktura räknas det även när priset är oförändrat, eftersom det då är kontrollerat. Receptpriset får ett datum från och med den här versionen. Äldre receptpriser saknar datum och räknas som äldst.

### Lagerpris på färdigvaror räknas från receptet
En färdigvara i lagret får lagerpriset räknat från receptet automatiskt om den är huvudkopplad till en Fortnox-artikel (t.ex. Parisare 400g → 1021) som ett recept är kopplat till under Produkter i Fortnox.
- Priset är receptets självkostnad räknad med LAGERPRISER (inte receptpriser): råvaror + tarm + arbete + förpackning + övrigt material per kg. Det multipliceras med vikten per såld enhet, och förpackningsmaterialet för artikeln läggs på. Räknar lagret i kg blir det priset per kg. Annars delas det med antalet lagerenheter per såld enhet.
- Priset räknas om efter varje ändring, t.ex. nytt lagerpris på en råvara, ändrat recept eller ny Fortnox-hämtning. Ändringen loggas i prishistoriken som "Recept: <namn>".
- Saknar någon ingrediens pris, eller saknas vikten per såld enhet, ändras inte lagerpriset. Orsaken visas i artikeldialogen.
- Uträkningen visas i artikeldialogen. Där kan du också stänga av det för en artikel ("Räkna lagerpriset från receptet") och sätta priset själv. Under Priser står "från recept" och de raderna kan inte ändras där.

### Temperaturskylt (Celsiview)
Under Användare → "🌡 Temperaturskylt" får du en länk, /skylt.html?k=…, som visar aktuella temperaturer från Celsiview i helskärm på en tv eller skärm, utan inloggning. Länken ger bara åtkomst till temperaturerna och kan bytas ut ("Skapa ny länk").
- Mätplatser utanför larmgränserna blir röda med texten "FÖR VARMT"/"FÖR KALLT". En givare som inte rapporterat inom vald tid (standard 120 min) visas grå med "INGEN KONTAKT".
- Du väljer vilka mätplatser som visas och i vilken ordning, rubrik, antal kolumner och hur ofta servern hämtar från Celsiview (standard 60 s). Servern hämtar bara när skylten är öppen någonstans.
- Kräver API-åtkomst i Celsiview (Application Key och Client Key). Celsicom aktiverar den. Nycklarna klistras in i dialogen och sparas bara på servern. Med Testläge visas exempelvärden så att du kan prova skärmen innan nycklarna finns.
- Hämtar från https://api.celsiview.se/api/v2/locations (fälten name, last_value, last_unit, last_value_time, min, max, f_min, f_max, f_lost), enligt Celsiviews API-hjälp (Hjälp → API). Application Key skickas i X-Application-Key. Finns en Client Key skickas en ny slumpsträng i X-Request-Nonce och sha256(Client Key + slumpsträng) i X-Request-Key.
- Nycklarna skapas i Celsiview så här: en tjänsteanvändare med rollen API och rollen INVENTORY (för att läsa platserna), och sedan en API-nyckel som kopplas till tjänsteanvändaren. Det kräver rättigheten API_DEVELOPER, som Celsicom kan behöva ge kontot.
- Färger: rött = larm i Celsiview (f_min/f_max = 2). Orange "bevakas" = utanför gränsen men larmfördröjningen har inte gått ut. Grått = ingen kontakt.

## Sälj (admin)
Sälj är en ny del bredvid Lager och Recept. Den syns bara för admin.

### Erbjudanden, t.ex. överskott
1. **+ Nytt erbjudande**: välj Fortnox-artikel (t.ex. 10011 Mager falukorv 450g) och fyll i antal, bäst före, pris (tomt = kundens vanliga pris), minsta beställning, sista beställningsdag och ett meddelande.
2. **Skicka till kunder…**: välj kunder från Fortnox. De som har köpt artikeln står överst, med senaste köpdatum. Du kan också lägga till e-postadresser. Varje kund får ett eget mejl (ingen ser de andra) med en röd **Beställ**-knapp.
3. Kunden klickar och kommer till en enkel beställningssida med sin personliga länk. Där fyller kunden i antal, önskad leveransdag, referens och meddelande. Antalet kvar räknas ned direkt, så två kunder kan inte köpa samma varor.
4. Du får ett mejl om den nya beställningen och kunden en orderbekräftelse. Beställningen syns under erbjudandet. Där väljer du **Skapa order i Fortnox**, Hanterad eller Avböj (antalet går då tillbaka).
5. **Automatiskt till Fortnox**: kryssa i det under E-postinställningar. Då skapas ordern i Fortnox direkt när kunden beställer, med kundnummer, artikel, antal, pris, leveransdag, referens och en anmärkning om erbjudandet.

### E-post
Erbjudandena skickas via ert e-postkonto (SMTP), t.ex. Microsoft 365 (smtp.office365.com, 587, STARTTLS) eller Gmail (smtp.gmail.com, 587, applösenord). Lösenordet sparas bara på servern. Det finns en knapp för testmejl.

### Publik adress
För att kunder ska kunna öppna beställningssidan måste den nås från internet, t.ex. https://bestall.petterssonscharkuteri.se via en omvänd proxy eller en Cloudflare Tunnel till appen. Ange adressen under E-postinställningar. Via den adressen visas bara beställningssidan och dess API, allt annat i appen ger 404.
Utan publik adress blir Beställ-knappen ett färdigskrivet beställningsmejl till er (Svar till / avsändaren). Kunden fyller i antal och skickar.

### Säljinsikter (Sälj → Säljinsikter)
Analyserar kundordrarna från Fortnox för att hitta merförsäljning:
- **Slutat köpa**: kunden köpte en produkt regelbundet men har inte gjort det på länge, jämfört med sitt eget köpintervall. Kunden handlar fortfarande annat. Värdet per månad visas.
- **Säsong**: kunden köpte en säsongsprodukt (t.ex. julskinka) förra året vid den här tiden men inte i år än.
- **Merförsäljning**: produkter som liknande kunder köper men inte den här kunden (likhet mellan vilka kunder som köper vilka produkter).
- **Dags att beställa**: kunden borde beställa nu enligt sitt eget mönster.
- **Minskar**: senaste 90 dagarna jämfört med 90 dagarna innan, och samma period förra året.
- **Har slutat beställa**: regelbundna kunder som inte beställt på länge.
Klicka på en kund för kundkortet: försäljning per månad (24 mån), alla produkter, förslag och "Erbjud". "Erbjud" skapar ett erbjudande med produkten ifylld och kunden förvald.

**Orderhistorik**: under Inställningar väljer du hur långt bakåt ordrar ska hämtas från Fortnox (minst 12 månader rekommenderas, gärna 2 år för säsong). De äldre ordrarna hämtas en gång i bakgrunden och påverkar inte lagersaldot. Orderradernas pris sparas nu, och försäljningspriset används för äldre rader.

**AI (Claude)**: med en Anthropic API-nyckel (console.anthropic.com, sparas bara på servern) finns två knappar:
- "AI: veckans säljplan" ger en prioriterad lista över samtal och mejl.
- "AI-analys av kunden" ger insikter, säljförslag, vad du kan säga och ett mejlutkast.
Sammanställd försäljningsdata (kundnamn, produkter, belopp) skickas då till Anthropic. AI:n får bara den sammanställda datan och ska inte hitta på produkter. Kontrollera alltid förslagen.

### Hämtning av ordrar
Fortnox orderlista innehåller inte orderraderna, så varje order måste hämtas för sig. Fortnox tillåter ungefär 25 anrop per 5 sekunder. Appen hämtar nu fyra ordrar samtidigt, så att den ligger nära gränsen, i stället för en i taget där Fortnox svarstid styrde. Makulerade ordrar hoppas över. Högst 3 000 ordrar hämtas per körning, och resten tas vid nästa hämtning (automatiskt var tionde minut). Förloppet visar ungefär hur lång tid som är kvar. Efter första gången hämtas bara nya och ändrade ordrar.

### Leverans av erbjudandemejl (skräppost)
- Varje mejl går till en mottagare. Mejlet har både textdel och HTML och en enda länk/knapp. Det innehåller en avregistreringsrad och huvudena List-Unsubscribe / List-Unsubscribe-Post, så att "avregistrera med ett klick" fungerar i Gmail och Outlook.
- Kunder som avregistrerat sig (via länken, eller markerade av admin i skicka-dialogen) får inga fler erbjudanden. Orderbekräftelser skickas som vanligt.
- Mejlen skickas i bakgrunden, ett varannan sekund. Microsoft 365 tillåter högst 30 mejl per minut via SMTP. Förloppet syns under erbjudandet.
- DNS för petterssonscharkuteri.se (kontrollerat 2026-12-03): SPF tillåter Microsoft 365 (OK). DMARC finns med p=none. DKIM för Microsoft 365 är inte påslaget och bör slås på i Microsoft Defender (två CNAME-poster).

### Behörighet Sälj
Den nya behörigheten "Sälj" (sektionen Sälj under Användare → Behörighetsgrupper) ger tillgång till Sälj-delen, alltså Säljinsikter och Erbjudanden. Det omfattar att skapa och skicka erbjudanden, hantera beställningar och skapa order i Fortnox. Inställningarna för e-post, orderhistorik och AI-nyckel är bara för admin.
Gruppen Sälj har ändrats till: Se lagret (utan priser) + Sälj. Vid uppgraderingen tas Se priser, Recept och Fortnox-kunder bort från gruppen en gång. Därefter kan admin ändra gruppen som vanligt.

### Sortimentsregler och vad som räknas i säljanalysen
Under Säljinsikter → Inställningar (admin):
- **Varianter (prefix)**: standard är 3, så att 310012 räknas som samma produkt som 10012. Köp av varianterna räknas ihop. Byter en kund från 10012 till 310012 tolkas det inte som att kunden slutat köpa.
- **Regler per kund**: standard är "willys får bara köpa 31…" och "ica, coop får inte köpa 31…". Kunden matchas på delar av namnet eller på kundnummer. Säljinsikter, AI och Erbjudanden föreslår bara tillåtna artiklar, och för Willys väljs B-pack-varianten automatiskt. I Erbjudanden visas inte kunder som inte får köpa artikeln, och servern skickar inte till dem.
- **Räknas inte**: artiklar vars namn innehåller "emballage", artikelnummer "T" och rader med 0 kr. Allt kan ändras.

Avbruten orderhämtning: redan hämtade orderrader behålls. När appen startas igen fortsätter hämtningen med de ordrar som är kvar. Bara ordrar som ändrats i Fortnox (summa, makulering, leveransdag) hämtas om.

### Säljinsikter – trender per butik
- **Trendar nedåt / uppåt – topp 20**: välj jämförelse med knapparna – 90 dagar mot 90 dagarna innan, 90 dagar mot samma period förra året, senaste 30 dagarna mot 30 dagarna innan, eller mot samma 30 dagar förra året. Jämförelser mot förra året kräver orderhistorik minst 13–15 månader bakåt (varning visas annars). Listorna sorteras efter förändring i kronor (inte procent), så att små butiker inte hamnar överst bara för att de har små tal. Bredvid visas procent och samma period förra året. Butiker under 1 000 kr i båda perioderna räknas inte med.
- Slutat köpa, Säsong och Merförsäljning visar en rad per butik med produkterna samlade.

### Säljinsikter – dölja, säsong och priser
- **Dölj kund/artikel** (admin): i kundkortet finns "🚫 Dölj kunden i insikter" och 🚫 per artikel. Dolda kunder och artiklar listas under ⚙ Inställningar och kan visas igen där. En artikel döljs med alla sina varianter (10011 döljer även 310011).
- **Säsongsartiklar** (⚙ Inställningar): artikelnummer + säljmånader, t.ex. 220 Grillskivor mar–aug. De räknas bort i trenderna mot perioden innan (men är med mot förra året), larmas inte som "slutat köpa" och föreslås inte utanför säsongen. De visas i Säsong-kortet när det är dags igen.
- **Priser**: värdet tas alltid från orderraden i Fortnox (kundens egen prislista). En rad med 0 kr räknas som 0 kr – aldrig standardpriset. Rader som hämtades innan priset började sparas hämtas om automatiskt vid nästa Fortnox-hämtning (lagersaldot påverkas inte).

### Kundersättningar
- Bara ordrar där själva artikeln **Kunders** finns (artikelnummer KUNDERS eller artikelnamnet Kundersättning i artikelregistret) – fritext på andra rader räknas inte. Admin kan ange exakt artikelnummer i dialogen; då gäller bara det. Samma sak för Korder (fliken Säljare). Övriga rader på ordern är det som skickades ut. Värdet uppskattas med vad kunden senast betalade för produkten (annars standardpriset). Textrader på ordern visas som anteckning.
- Kort på Säljinsikter (denna månad, förra månaden, i år, förra året samma tid) och "Visa och filtrera": period, kund och produkt, per månad/år/kund/produkt och lista över ordrarna. Allt räknas från databasen; filtren ändrar bara urvalet.

### Säljare (korder)
- Fliken **Säljare** i Sälj: ordrar med artikeln **Korder**, per säljare = **Vår referens** på ordern i Fortnox.
- Filter: period (idag, vecka, månad, år, eget datum …) och säljare. Antal korder, per arbetsdag, per aktiv dag, försäljningsvärde (orderns rader exkl. moms), snitt per order, antal kunder, jämfört med samma period förra året. Diagram och tabell per dag (perioder upp till ~2 mån) eller per månad.
- Vår referens sparas när orderraderna hämtas. Korder som hämtades innan dess hämtas om automatiskt vid nästa Fortnox-hämtning (lagersaldot påverkas inte).

### Allt om ordrar och kunder sparas
- **Ordrar**: hela ordern från Fortnox sparas som JSON i `fx_orders.raw` (Vår/Er referens, adresser, villkor, rabatter, alla rader …) när raderna hämtas. Ordrar som hämtades tidigare hämtas om automatiskt, nyast först, 3 000 per hämtning. Lagersaldot påverkas inte.
- **Kunder**: hela kundkortet sparas i `fx_customers.detail` (prislista i `price_list`, referenser, leveransadress, villkor …). Nya kunder hämtas direkt, övriga uppdateras en gång i veckan (högst 400 per hämtning). Prislistan visas i kundkortet i Säljinsikter.
- Korder hittas på artiklar vars namn **eller** artikelnummer innehåller "korder". Hittas inga visar fliken Säljare en ruta där admin kan ange artikelnumret.

### Döp om ingrediens i receptet (admin)
- Knappen **✎ döp om** bredvid ingrediensnamnet i receptet. Namnet ändras i alla recept som använder ingrediensen. Finns redan en ingrediens med samma namn varnas du (använd då ⇄ byt i stället).

### Emballage 600–610
- Artikelnummer 600–610 räknas aldrig i statistiken (Säljinsikter, trender, kundersättningar, korder-värde). Under ⚙ Inställningar → "Dolda artikelnummer" går det att skriva intervall, t.ex. `600-610`.

### Rabatter
- Fliken **Rabatter** i Sälj: rabatt mot **kundens ordinarie pris** = priset i kundens egen prislista i Fortnox (med kvantitetspriser) × antal, minus vad orderraden faktiskt blev (radrabatt, manuellt ändrat pris), exkl. moms.
- Prislistorna hämtas från Fortnox (tabellerna `fx_pricelists` och `fx_prices`). Kräver behörigheten **Pris** – kryssa i den under Fortnox → Anslutning och i integrationen i utvecklarportalen, och koppla om. Utan prislistor räknas mot artikelns grundpris (varning visas).
- Finns artikeln inte i kundens prislista (eller är prislistorna inte hämtade) räknas orderradens pris som ordinarie – då syns bara radrabatter, aldrig påhittad rabatt mot lista A.
- Klicka på en artikel i Rabatter för att se varje orderrad: kund, säljare, prislista, ordinarie pris, radpris, vad raden blev och rabatten.
- Filter: period, säljare (Vår referens) och kund. Totalt, per månad, per säljare, per artikel och per kund (med prislista).
- Räknas inte: rader med 0 kr, kundersättningsordrar, korder-raden, dolda artiklar/kunder och emballage.
- Prislistorna är dagens – har en prislista ändrats under perioden jämförs äldre ordrar med dagens pris.

### Hämtning av många ordrar
- Appen hämtar från Fortnox automatiskt ca 15 sekunder efter att den startats (om automatisk hämtning är på), och fortsätter sedan med det som återstår.
- Orderrader hämtas i omgångar om 3 000 (så att övriga delar inte blir stående). Finns fler kvar fortsätter appen automatiskt med nästa omgång direkt efter, tills allt är hämtat – även efter omstart (kontrolleras var 10:e minut).

### Trend per säljare
- Överst i fliken **Säljare**: försäljningsvärde (exkl. moms) per Vår referens med samma jämförelser som kundtrenderna – 90 dagar mot 90 dagarna innan, 90 dagar mot samma period förra året, månad mot förra månaden, månad mot samma månad förra året. Välj **Alla ordrar** eller **Bara korder**. Kundersättningar, dolda kunder/artiklar och emballage räknas inte.
- När appen hämtar från Fortnox (även automatiskt vid start) visas en liten ruta nere till vänster på alla sidor med vad som hämtas och hur långt det kommit. Klicka på den för att gå till Fortnox-fliken. Rutan försvinner när hämtningen är klar.
- I fliken Rabatter har admin en 🚫-knapp på varje artikel och kund: artikeln/kunden tas bort ur all statistik (visas igen under Säljinsikter → Inställningar). Artikellistan visar alla artiklar (rulla).

### Säljaranalys (fliken Säljare)
- **Säljarnas kundstock**: varje kund hör till den säljare som står som Vår referens på flest av kundens ordrar senaste året. Per säljare: kunder, försäljning 12 mån, 90 d mot 90 d innan och mot förra året, antal kunder som minskar, kunder som slutat beställa, artiklar kunderna slutat köpa och merförsäljningsmöjligheter.
- Klicka på en säljare: kunder som tappar (mot perioden innan och mot förra året), har slutat beställa, artiklar kunderna slutat köpa (med vilka kunder), merförsäljning i kundstocken, kunder som ökar och en **ringlista** – en rad per kund med ↩ produkter att vinna tillbaka och ＋ produkter att erbjuda.
- **✨ AI: vad kan säljaren göra bättre?** – Claude går igenom säljarens kundstock jämfört med de andra säljarna och ger prioriterade åtgärder och vilka kunder som ska ringas först (kräver AI-nyckel).

### Petterssons 4.0 (2026-12-04)
- **Sälj → Kunder:** kundfördelning (se PROJECT_PLAN.md §8).
- **Informationsskärmar:** `/display` på kiosk-PC (koppla med engångskod), förhandsgranska `/display?preview=<profil-id>`; en vy fast: `/display/sales`.
  Kiosk-PC (Windows): skapa genväg i Autostart till `"C:\Program Files\Google\Chrome\Application\chrome.exe" --kiosk --noerrdialogs --disable-session-crashed-bubble http://<server>:<port>/display`. Koppla en gång med koden; enhetsnyckeln ligger kvar i webbläsarens cookie efter omstart. Sidan laddar om sig själv var 6:e timme och återansluter efter nätverksavbrott.
- **Projektstatus:** `/admin/project-status` (bara admin). Status uppdateras med `python devtools/build_status.py`.
