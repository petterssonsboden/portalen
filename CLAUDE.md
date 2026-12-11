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
5. **Kör `python devtools/run_tests.py` före varje leverans** (`--snabb` hoppar över budget/ledning). **Packa zip med `-x 'lagerapp/backup/*' 'lagerapp/logs/*'` (aldrig `backup*` – det tar bort backup.py) och starta appen ur den uppackade zip-filen innan den skickas.** Starttest före varje leverans: starta appen både med en helt ny databas och med en databas där nyare tabeller saknas (som hos Mattias). En modul som ändrar en annan moduls tabell måste själv se till att tabellen finns (lärdom 2026-12-04: appen startade inte).

## Permanenta instruktioner (från Mattias)
- **Register:** Varje ny funktion, sida, dashboard, informationsskärm eller testvy som utvecklas ska registreras i utvecklingscentret (`features.json`: id, namn, kategori, url eller null om planerad, beskrivning, status planned/dev/ready/tested/blocked, behörighet, kopplade uppgifts-id i build_status.py, data real/test, affects_production, published, known_issues) och i projektplanen. Uppdatera status och testresultat efter varje genomfört utvecklingsmoment. Skapa inga länkar till sidor som inte finns.
- **Design:** Hela plattformen följer informationsskärmarnas design (godkänd av Mattias – ändra inte display.html i onödan). Använd det gemensamma designsystemet `static/ps-ui.css` (tokens `--ps-*`, komponenter `.ps-card`, `.ps-lbl`, `.ps-big`, `.ps-bar`, `.ps-pill grey|blue|yellow|green|red`, `.ps-btn`, `.ps-chip`, `.ps-tbl`, `.ps-dlg`). Mörk bakgrund #101722, kort #1C2736, positivt #55DC96, neutralt/diagram #5E9FE8, sekundärtext #A6B5C8, rundade kort, stora tydliga nyckeltal, progressindikatorer, diskreta animationer. Skärmar = avståndsläsbara; arbetsvyer = tätare och effektiva för mycket information, responsiva (dator/surfplatta/mobil), god kontrast. Nya sidor byggs direkt i designsystemet; befintliga ljusa vyer i appen görs om successivt när de ändå byggs om – stoppa inte viktig funktionsutveckling för en total omdesign.
- **Återkoppling och arbetskö:** Mattias styr utvecklingen från **Min arbetsyta** (`/admin/my-workspace`, `workspace.py`). Hans beställningar, testresultat, återkoppling och beslut sparas i databasen på hans dator och skrivs till `claude-inbox.md`/`.json` i appens mapp. **Läs inkorgen först i varje arbetspass** (ansluten mapp, eller bifogad fil). Åtgärda i hans prioritetsordning.
- **Moduler:** Alla moduler (aktiva och framtida) beskrivs i `modules.py` – se `VISION.md`. Ny modul = uppgifter i build_status + status i modules.py. Känsliga moduler (`sensitive`) exponeras aldrig externt. Notiser skapas via `notify.notify(...)` med dedup-nyckel, aldrig egna notissystem.

## Drift och miljöer
- `env.py`: Mattias installation är **produktion** (standard). Utveckling = `PS_ENV=utveckling` (drift/starta_utveckling.bat, egen databas, port 8090). I utveckling är Fortnox-skrivning och e-post till kunder alltid spärrade – ta aldrig bort spärrarna.
- Säkerhetskopior: `backup.py` (nattlig, kontrollerad, gallrad). Återställning bara från kommandoraden med appen stängd. Loggfil `logs/app.log`. Skript i `drift/`.

## Självständigt utvecklingsläge (permanent arbetsrutin)
- **Arbeta vidare själv** med normala, reversibla beslut (kodstruktur, datamodell i utvecklingsmiljön, design enligt displaydesignen, layout, prestanda, felrättning, tester, dokumentation, refaktorering). Dokumentera viktigare tekniska beslut i ARCHITECTURE.md.
- **Arbetsordning:** 1) kritiska fel och säkerhet 2) Mattias återkoppling/beställningar (inkorgen, i hans ordning) 3) pågående version 4) affärsnytta 5) tester 6) prestanda 7) dokumentation 8) förberedelser för framtida moduler. Starta aldrig en stor framtida modul bara för att något är blockerat.
- **Behövs ett beslut:** lägg det i `devtools/decisions.json` (fråga, bakgrund, prioritet, modul, alternativ med konsekvens och påverkan på tid/kostnad, rekommendation med motivering, vad som blockeras). Fortsätt sedan med nästa oberoende uppgift. Stoppa aldrig hela projektet för en blockerad funktion.
- **Kräver alltid Mattias godkännande** (beslutskön, gör det inte): verkliga Fortnox-ordrar, ändra/radera verkliga affärsdata, destruktiva migreringar, extern publicering, portar, DNS, flytt av produktion, e-post/SMS till verkliga kunder, aktivera budget, priser och kundavtal, inköp/betaltjänster, ändra godkända recept eller kvalitetsrutiner, publicera AI-utbildningar, livsmedelssäkerhetskritiska beslut, försvaga säkerhetskontroller.
- **Efter varje färdig uppgift:** testa → rätta fel → registrera testbar funktion i `features.json` med `test`-block (changed, why, steps, expected, minutes, priority, auto_tests, changed_at) → logga i `devtools/activity.json` (kind new/improved/fixed/test/failed, text på enkel svenska, tests, commit) → uppdatera `devtools/handled.json` för hans beställningar/återkoppling (stage planned/in_progress/fixed/retest – *bara* när det faktiskt är gjort) → build_status + session.json (current, next, queue) → commit → nästa uppgift.
- **Status ska vara sann:** skriv `devtools/heartbeat.json` (`{"at","state":"working|testing|waiting|paused|limit","task","note"}`) när du arbetar i appens mapp, och `paused`/`limit` när passet slutar. Påstå aldrig att utveckling pågår när ingen session arbetar. Arbetsytan visar "Inte aktiv" om livstecknet är äldre än 20 minuter.
- **Återupptagning:** nästa session läser CLAUDE.md → claude-inbox.md → devtools/session.json → decisions.json (+ svar i inkorgen) → PROGRESS.md → `git log -10` och fortsätter därifrån.
- **Parallella agenter:** bara för uppgifter i separata filer; integrera och testa innan något räknas som klart.

## Kodstil
- Svenska i UI, kommentarer och felmeddelanden. Korta funktioner, inga nya beroenden utan skäl.
- Frontend: helpers `$`, `$$`, `api()`, `esc()`, `toast()`, `can()` i index.html. Ny vy = knapp i `#tabs` (data-view, data-mod, data-perm) + `<div id="view-x">` + listan i `showView` + `window.openX`.
- Skärmar/ledning/projektstatus: fristående mörka sidor (#101722, #1C2736, #55DC96, #5E9FE8, #A6B5C8).

## Fortnox-licenser (fast regel, Mattias 2026-12-04)
- Petterssons har **inte** Fortnox lagerhantering. Begär, anropa eller föreslå aldrig behörigheterna/API:erna `warehouse`, `inbound-v1` eller `outbound-v1`. Lagret hanteras i Lagersaldo.
- En ny behörighet måste först läggas till på integrationen i Fortnox Developer Portal, annars svarar Fortnox `invalid_scope` och kopplingen misslyckas. Säg alltid det när en ny behörighet föreslås.

## Ringlistan (fast regel, Mattias 2026-12-04)
- Kund som inte nås en arbetsdag (inte ringd/inget svar) följer med till nästa arbetsdag (märkt "Från <dag>").
- Samma kund kan ha flera rader samma dag i ringlistan: det är **olika ärenden** (t.ex. delidisken, packad chark, lägga in en order). Slå aldrig ihop dem. Visa i stället vad som skiljer dem (etikett, annars anteckning/Excel-rad).

## Nattpass (schemalagda, beslut d-unattended = upp till 3 pass/natt, d-dev-connection = A)
Varje pass startar i en ny molnsession utan minne. Gör så här:
1. **Utvecklingsmappen** `C:\Petterssons-dev\lagerapp` är arbetskopian. Lista den rekursivt (device_list_dir) och hämta in alla filer (device_stage_files, högst 50 per anrop) UTOM `lager*.db*`, `backup\`, `logs\`, `kod-backup\`, `fortnox_filer\`, `__pycache__\`. Kopiera till `/home/claude/lagerapp`, `git init` och committa en baslinje.
2. **Produktionsmappen** `C:\Users\mattias\OneDrive - Pettersons Chark i Boden AB\Skrivbordet\Lagersaldo\lagerapp`: läs `claude-inbox.md`, `logs\app.log` och `..\Aktuell_Ringlista.xlsx` (testfil). Programkod skrivs dit bara i installationssteget (punkt 7). Statusfilerna `devtools\activity.json`, `devtools\heartbeat.json`, `devtools\session.json`, `devtools\handled.json` uppdateras alltid med expectedMtimeMs så att Mattias ser "Sedan sist" i Min arbetsyta.
3. Sätt heartbeat till working med uppgiften. Läs inkorgen: fel med hög prioritet först, sedan besluten, sedan `devtools/session.json` → next. Ta EN avgränsad uppgift per pass.
4. Bygg, och kör sedan `RINGX=/mnt/user-data/uploads/Lagersaldo/Aktuell_Ringlista.xlsx python devtools/run_tests.py`. Allt ska vara grönt; annars rätta eller backa ändringen. Titta på skärmbilder av ändrade sidor.
5. Uppdatera activity.json, session.json, CHANGELOG.md, handled.json, features.json (testblock), build_status, och lägg till ändrade filer i `PENDING_DEPLOY.md` (vad, varför, testat, berörda moduler, risk, återställning). **Installera inte** – se punkt 7. Heartbeat → paused.
6. Skriv tillbaka ändrade filer till utvecklingsmappen (stage först för mtime, expectedMtimeMs vid skrivning). Uppdatera statusfilerna i produktionsmappen enligt punkt 2.
7. **Installation i produktionen – ERSATT 2026-12-08 av avsnittet "Kontrollerad driftsättning (beslut 2026-12-08)" sist i filen.** Obevakade pass installerar ingenting i produktionen: det färdiga läggs i driftsättningskön (`PENDING_DEPLOY.md`) och utvecklingen fortsätter i utvecklingsmappen. Stegen a–e nedan är *tillvägagångssättet* när en installation är godkänd eller uppfyller villkoren för automatisk installation:
   a. Stage produktionens nuvarande versioner av filerna och jämför med passets baslinje. Skiljer sig en fil (någon har ändrat i produktionen) – installera inte den filen, skriv det i PENDING_DEPLOY.md och notisen.
   b. Kopiera de gamla versionerna till `kod-backup\ÅÅÅÅ-MM-DD_HHMM\` (samma relativa sökvägar) innan något skrivs över.
   c. Skriv de nya filerna med expectedMtimeMs. Aldrig `miljo.txt`, `lager*.db*`, `logs\`, `backup\`, `fortnox_filer\`.
   d. Flytta posten i PENDING_DEPLOY.md till "Installerat <datum tid>", logga i activity.json och skicka notis: **"Tryck Starta om nu"** (Utvecklingscentret → Drift → Starta om nu; görs annars automatiskt på natten 00–05). Hänvisa aldrig till Ctrl+C eller att stänga fönstret (Mattias 2026-12-08). Efter omstart: kontrollera i logs\app.log att "Omstart klar" kom och att inga fel följde. Python-ändringar gäller först efter omstart; sidor (static) direkt.
   e. Databasändringar får bara vara additiva och testade med äldre databas (starttestet). Allt i listan "aldrig utan godkännande" gäller fortfarande: inga Fortnox-skrivningar, inga mejl, inga destruktiva databasändringar, ingen extern publicering, inga nya schemalagda pass.
8. Vid användningsgräns: spara det som är klart och testat, skriv vad som återstår i session.json.

## Fortnox-ordrar (fast regel, Mattias 2026-12-04)
- **Leveransformer = leveranssätten i Fortnox** (register `/wayofdeliveries`, scope settings) och kundens form = kundkortets WayOfDelivery. Aldrig från Excel eller ordrarna.
- **Leveransdag i Fortnox = dagen ordern lämnar fabriken** (avgång), inte kundens leveransdag. Egen utkörning: rings på ringdagen, avgår/levereras dagen efter. Tempcon/Mejeriet: kan ringas samma dag och levereras samma dag eller dagen efter (leveransformens inställning fx_match = "0,1"). Matcha ordrar mot planens avgång.
- Automatisk avbockning i ringlistan: bara B2B-order (Vår referens B2B) utan artikeln Korder. Har kunden flera rader samma dag bockas inte raden för lösvikt/LV/artikelnummer av.
- En order som är fakturerad i Fortnox kan inte ändras. Kontroller och förslag som innebär att rätta en order gäller bara ofakturerade ordrar (`fx_orders.invoice_ref` tom). Fel i fakturerade ordrar rättas med kreditfaktura – föreslå aldrig att ändra själva ordern.

## Kunddata och säljare (fasta regler, Mattias 2026-12-04)
- Kundens ort/adress/postnummer = **leveransadressen** på kundkortet i Fortnox (DeliveryCity m.fl.). Fakturaadressen sparas i `invoice_*` och används bara när leveransadress saknas.
- **Ansvarig säljare (förslag) = den som har flest korder hos kunden** (Vår referens på ordrar med artikeln Korder; senaste året väger 3×). Utan korder: flest ordrar. Den digitala kundfördelningen gäller alltid före förslaget.
- **Mattias räknas aldrig som ansvarig säljare.**
- **"B2B" i Vår referens är ordersystemet, inte en säljare.** Systemreferenser (inställningen `crm_system_refs`, standard "B2B, Mattias, Mattias Vestberg, John Mattias Vestberg, Matte, Mattias Westberg") används aldrig som säljare: ordern räknas till kundens ansvariga säljare, och de föreslås aldrig som kundansvarig.

## Omstart efter installation (Mattias 2026-12-08)
- Säg alltid "Tryck Starta om nu" (Utvecklingscentret → Drift) när Python-filer installerats – aldrig Ctrl+C. Sidor (static) gäller direkt efter omladdning av fliken.

## Ändringsförslag och flytt i ringlistan (Mattias 2026-12-04)
- Personalen föreslår ändring av artikelns namn, art.nr, leverantör, plats (itemprop.py). Godkänns med behörigheten `item_approve` (egen behörighet; `manage_stock` och Admin har den). Aldrig eget förslag.
- Onådd kund i ringlistan följer med dag för dag, max 5 arbetsdagar ("max en vecka"), släpps vid nästa ordinarie ringdag.

## Installation från chatten och ordermejl (Mattias 2026-12-04)
- **ERSATT 2026-12-08:** den tidigare regeln att alltid installera direkt från chatten när testerna är gröna gäller inte längre. Se "Kontrollerad driftsättning (beslut 2026-12-08)" sist i filen.
- Ordermejl (ordermejl.py): steg 1 = klistra in mejlet, regler + kundhistorik, ingen AI, inget till Fortnox. Steg 2 (läsa orderbrevlådan direkt) kräver Mattias godkännande av kopplingen.

## Säljaraktivitet (Mattias 2026-12-04)
- Synligt för säljarna. Defektering = ordrar med Korder, övrig försäljning = utan Korder (t.ex. kampanj). Order räknas till Vår referens; systemreferenser (B2B, Mattias) räknas aldrig. saljaktivitet.py, flik i ringlistan, skärmvy "activity" bara där namn är tillåtna.

## Belopp: alltid utan moms och utan emballage (Mattias 2026-12-07)
"Det ska alltid vara utan emballage och moms i hela systemet när vi räknar på något." Använd `signage.doc_values(c, docs)` för ordervärde och `kpi.lines(c)` för orderrader – aldrig `fx_orders.total` direkt (det är inkl. moms och emballage). Emballage/frakt styrs av säljreglerna (insikter: exclude_words, exclude_articles).

## Kampanjer och kunduppgifter (Mattias 2026-12-07)
- Kampanjorder = order med raden KORDER (B2B-portalens egen märkning). Utan KORDER = övrig försäljning (defektering, direktorder). Pris skrivs nedräknat på raden, ingen Fortnox-rabatt; en order per leveransdag. Vår referens = B2B när kunden lägger ordern själv, annars säljaren. Kampanjer läggs upp av säljledaren i portalen, en lista per prislista (ICA, Coop).
- Kampanjen går att beställa från fredagen före (avgång fredag = leverans till butik måndag).
- På kundkortet i Fortnox (Anteckningar) står rader som `DELIVERY_DAYS=Mån, Tis, Ons, Tor, Fre` (kundens leveransdagar – bara dessa ska gå att beställa till), `PERM_SCOPES=customer` (behörighet i portalen), `TERMINAL=TL`, `EMBALLAGE=600` (emballageartikel), `IFS=…`, `COOP_STORE_NR=…`. På artikeln står `CATEGORY=KORV:PARISAREKP` (produktgrupp:undergrupp).
- Kampanjplanering (Mattias 2026-12-07): ICA, Coop och Willys planeras så lika som möjligt, för den egna produktionens skull. Willys har egna artikelnummer med 31 framför (310012 = 10012). Rabatten är normalt 3–5 %. Önskemål till beställningssteget: en inloggad säljare ska kunna ge högre rabatt, upp till 15 %, och det ska flaggas på en informationsskärm att säljaren gett större rabatt. Kampanjer ska synas i produktionsprognosen (byggt: märkning, läggs inte på behovet automatiskt).

## Artikelkortets nycklar och publik drift (Mattias 2026-12-07)
- På artikelkortet i Fortnox står NYCKEL=värde: `CATEGORY=KORV:PARISAREKP` (produktgrupp), `VIP=true` (viktig vara att hålla koll på), `PACK_SIZE=18` (antal per back). Läs dem med `signage.product_groups` / `signage.article_flags`. En pall = 24 stora backar.
- Stafflade priser (t.ex. halvpall) ska ligga i kampanjsystemet, inte i Fortnox.
- Systemet ska kunna nås publikt framöver: bygg allt nytt så att det tål internet – behörighet på varje rutt, ingen känslig data utan inloggning, validera all indata, inga hemligheter i adresser eller loggar. Se säkerhetsgranskningen 2026-12-07 (steg 3 ska vara klart före publicering). Publicera ingenting utan Mattias uttryckliga godkännande.
- Systemet heter Portalen (Mattias 2026-12-07), inte Lagersaldo. Den gamla portalen på b2b.petterssonscharkuteri.se kallas "gamla B2B-portalen".

## Kontrollerad utveckling och driftsättning (Mattias uppdrag 2026-12-07, avsnitt 16–17) – gäller permanent
Reglerna gäller all utveckling, oavsett vilken AI-modell, utvecklare eller konversation, och för både nya och befintliga funktioner.
- Arbeta aldrig direkt i produktionsmiljön. Installation i produktionen följer "Kontrollerad driftsättning (beslut 2026-12-08)" nedan. Använd aldrig verkliga produktionsintegrationer för skrivande tester.
- Gör alltid beroendeanalys innan en gemensam del ändras (inloggning, server.py, Fortnox-kopian, kpi/signage, ps-ui/ps-nav). Skriv i CHANGELOG vilka moduler som påverkas.
- Kör hela testsviten före varje installation. `test_sysmap.py` stoppar installationen om det tillkommit en publik funktion, en funktion för kundinloggning, en Fortnox-skrivning, en extern adress eller en programfil utan modul – lägg bara till sådant i de godkända listorna när Mattias har sagt ja.
- Ny funktion ska ha: beskrivning (docstring på ruttens funktion), modul i `sysmap.MODULES`, behörighet på rutten och test. Bakgrundsjobb ska in i `sysmap.JOBS`, externa adresser i `sysmap.EXTERNAL`.
- Stoppa vid osäkerhet. Verksamhetens driftsäkerhet går före utvecklingshastighet.
- **Driftsättning just nu (Mattias 2026-12-07 kl 22:49):** installera fortsatt direkt när alla tester är gröna, tills han säger att modulerna börjar läggas ut. Då gäller: inget publiceras utan hans uttryckliga godkännande, Claude godkänner aldrig sin egen driftsättning, och produktionslåsta moduler ändras inte.
- Produktionslåsning, versioner per modul, tre separata miljöer (utveckling/test/produktion), underhållsläge och godkännandeflöde är INTE byggda än. Påstå aldrig att systemet uppfyller kraven förrän det är verifierat. Presentera plan före större arkitekturändringar.
- Systemöversikten (/admin/systemoversikt) är den centrala kontrollpanelen. Håll den sann: uppdatera registret i sysmap.py när något manuellt dokumenterat ändras.

## Kontrollerad driftsättning (beslut av Mattias 2026-12-08) – gäller permanent och ersätter äldre instruktioner om att alltid installera direkt
**Grundprincip:** utvecklingen behöver aldrig stanna, men driftsättningen kan vänta. Arbetet fortsätter självständigt i utvecklingsmiljön även när en installation väntar på godkännande, så att personalens arbete aldrig störs.

**Prioritering (beslut 2026-12-08):** försäljningssystemet är högsta affärsmässiga utvecklingsprioritet. Kritiska säkerhetsåtgärder, risk för dataförlust och det som krävs för stabil drift har alltid företräde. Övriga arkitekturförbättringar görs så långt möjligt parallellt – försäljningssystemet stoppas inte i väntan på att framtida arkitektur ska bli klar.

**Tillfälligt undantag (Mattias 2026-12-08 12:50: "Nu när vi inte skriver i Fortnox så kan vi driftsätta direkt"):** så länge Portalen inte skriver till Fortnox får färdigtestade förändringar installeras direkt från chatten med Mattias, utan godkännande per förändring. Fortfarande krav: hela testsviten grön, beroendeanalys, säkerhetskopia i `kod-backup`, mtime-vakt, CHANGELOG och post i PENDING_DEPLOY.md under "Installerat". Undantaget gäller INTE: obevakade schemalagda pass (de installerar aldrig), Fortnox-skrivningar, extern publicering eller nya externa anslutningar, försvagade säkerhetskontroller, destruktiva databasändringar, nya schemalagda pass. **Undantaget upphör den dag orderskrivning till Fortnox slås på** – då gäller reglerna nedan fullt ut. Vid osäkerhet: installera inte.

**Automatisk installation är bara tillåten för mindre, isolerade och reversibla förändringar där ALLA punkter är uppfyllda:**
1. Samtliga obligatoriska tester är godkända (hela testsviten).
2. Beroendeanalys är gjord och skriven i CHANGELOG.
3. Ingen produktionslåst modul påverkas.
4. Ingen kritisk affärslogik ändras.
5. Inga säkerhetskontroller försvagas.
6. Inga databasförändringar i produktionen krävs (inte heller additiva).
7. Säkerhetskopia (`kod-backup\<datum_tid>\`) och återställningsmöjlighet finns.
8. Förändringen är dokumenterad och loggad (CHANGELOG, PENDING_DEPLOY/driftsättningskön, activity.json).

**Kräver alltid Mattias uttryckliga godkännande före installation:** allt som påverkar driftsatta verksamhetsmoduler, gemensamma systemkomponenter (server.py, inloggning, Fortnox-kopian, kpi/signage, ps-ui/ps-nav, sysmap), databasen, Fortnox, behörigheter, säkerhet eller externa funktioner.

**Vid osäkerhet: installera inte.** Lägg förändringen i kön och fortsätt utveckla.

**Särskilt restriktivt tills vidare:** fram till att produktionslåsning, modulberoendekontroll och kontrollerad driftsättning är tekniskt byggda och verifierade ska automatiska installationer i produktionen i praktiken undvikas. Obevakade schemalagda pass installerar aldrig.

**Driftsättningskö:** varje färdigtestad förändring som väntar ska stå i kön med: vad, varför, berörda moduler, testresultat, risker, databaspåverkan och hur den återställs. Kön förs i `PENDING_DEPLOY.md` tills den finns som vy i Min arbetsyta, där Mattias ska kunna godkänna flera förändringar samtidigt. Ett godkännande gäller de förändringar som stod i kön när det gavs, inte senare tillägg.

Samtliga tidigare säkerhetskrav gäller fortsatt (inga Fortnox-skrivningar, inga mejl, inga destruktiva databasändringar, ingen extern publicering, inga nya schemalagda pass utan godkännande).

## Ägardirektiv 2026-12-08 – under införande
Mattias ägardirektiv "Övergripande vision, ägardirektiv och permanenta utvecklingskrav" (2026-12-08) gäller. Sammanfattning och status står i `PROJECT_PLAN.md` avsnitt 12. Skapa inga parallella projektplaner, kunskapsbanker, administrationslösningar eller uppgiftssystem – bygg vidare på PROJECT_PLAN.md, projektregistret, arbetslistan, notifieringscentret och Min arbetsyta. Den AI som utvecklar en funktion får inte ensam godkänna att kraven är uppfyllda.

## Modellval efter uppgiftens svårighet (beslut av Mattias 2026-12-08) – gäller permanent
Alla modeller följer samma ägardirektiv, affärsregler, säkerhetskrav och utvecklingsinstruktioner (den här filen, PROJECT_PLAN.md, ARCHITECTURE.md).
- **Fable** – i första hand: övergripande systemarkitektur, större utvecklingsplaner, komplex problemlösning, säkerhetsgranskning och analys av modulberoenden.
- **Opus** – huvudmodell för kvalificerad systemutveckling: programmering, integrationer och felsökning.
- **Sonnet** – enklare utvecklingsuppgifter, dokumentation, designförbättringar och rutinmässiga tester.
- **Eskalering:** klarar en enklare modell inte uppgiften (testerna blir inte gröna, osäker beroendeanalys, säkerhet eller gemensamma komponenter berörs) lämnas den till en mer avancerad modell i stället för att lösas halvvägs. Skriv i PENDING_DEPLOY/CHANGELOG vilken modell som gjorde arbetet när det avviker från ordningen ovan.
- **Så väljs modellen i praktiken:** modellen väljs per chatt och per schemalagt pass av Mattias – en session kan inte byta modell på sig själv. En session får lämna avgränsade, fristående deluppgifter till en annan modell (delegering); det startar utan sammanhang och kostar extra, så använd det för större deluppgifter, inte småsaker. Den som delegerar ansvarar för att resultatet testas och följer reglerna.
- **Granskning:** den modell som utvecklat en funktion får inte ensam godkänna att kraven är uppfyllda (ägardirektivet).
- **Påminn om modellbyte (Mattias 2026-12-08):** när nästa uppgift passar en annan modell bättre än den som kör chatten, säg det i en mening innan arbetet börjar ("Det här är säkerhetsgranskning – byt gärna till Fable"). Gäller i båda riktningarna, även nedåt till Sonnet för enklare uppgifter. Fortsätt inte tyst med fel modell på en stor uppgift.
- **Portalens egna AI-funktioner** är en annan sak: där väljs leverantör och modell i AI-gatewayen (`aigw.py`) under Systemadministration → AI-inställningar. Modell per funktion, automatiskt val på verifierade testresultat och kostnadsgränser per modell är planerat (AI-planens etapp 1 och 9), inte byggt.

## Samma version på kontoret och på servern (Mattias 2026-12-11)
- "Ändringar vi gör ska både installeras lokalt och på portalen servern så vi har samma versioner." Varje färdigtestad ändring
  installeras på kontorsdatorn OCH läggs på GitHub (petterssonsboden/portalen, gren main) i samma steg – aldrig bara på det
  ena. Testkopian på GleSYS hämtar från GitHub själv (var tionde minut, eller knappen Systemadministration → Hämta ny version).
- Skillnaderna mellan platserna är inställningar, inte kod: svarta randen (LAGER_BANNER), övningsföretaget i Fortnox
  (PS_FORTNOX_TEST) och utvecklingsmiljön finns bara i serverns tjänstfil. "Dock ändrar vi inte svarta randen eller att den
  lokala databasen får skriva förrän vi är i drift" – kontoret skriver inte till Fortnox och servern behåller randen tills dess.
- Pusha till GitHub först när hela testsviten är grön (samma krav som installation på kontoret).

