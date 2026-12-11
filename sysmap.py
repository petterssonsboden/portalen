"""Systemöversikt – levande kartläggning av hela Portalen (Mattias uppdrag 2026-12-07).

Kartläggningen läses ur systemet självt varje gång den byggs: rutterna ur serverns ruttlista, sidorna ur static/ och serverns
sidadresser, tabellerna ur databasen, Fortnox-anrop, externa adresser, bakgrundsjobb och AI-anrop ur källkoden. Det som inte går att
läsa automatiskt (vad en funktion är till för, vilka risker som är kända, vad som är planerat) ligger i registret REGISTER nedan och
är märkt som manuellt dokumenterat. Allt som saknar beskrivning märks "ej dokumenterat" – inget gissas.

Regler:
 * Bara läsning. Kartläggningen ändrar ingen affärslogik, anropar aldrig Fortnox och visar aldrig lösenord, nycklar eller tokens
   (inställningar läses bara som "finns/finns inte" eller som tidpunkter).
 * Bara administratörer (manage_users) når sidan och dess API.
 * Varje post bär en källa: "auto" (läst ur kod/databas), "manuell" (registret) eller "ej verifierad".
 * "Uppdatera kartläggningen" sparar en ögonblicksbild och loggar vad som ändrats sedan förra – nya publika rutter, nya funktioner
   som skriver till Fortnox och nya externa mottagare lyfts fram som viktiga.
"""
import glob
import hashlib
import inspect
import json
import os
import re

srv = None
ADMIN = "manage_users"
BASE = os.path.dirname(os.path.abspath(__file__))

SCHEMA = """
CREATE TABLE IF NOT EXISTS sys_snapshots (id INTEGER PRIMARY KEY, at TEXT NOT NULL, by_user TEXT NOT NULL DEFAULT '', digest TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sys_changes (id INTEGER PRIMARY KEY, at TEXT NOT NULL, kind TEXT NOT NULL, important INTEGER NOT NULL DEFAULT 0, text TEXT NOT NULL);
"""

# ---------------------------------------------------------------------------------------------------------------- registret (manuellt)
# Modulerna: fil -> (modul, vad den gör, status i verklig drift). Status är Mattias/utvecklingens bedömning, inte automatiskt verifierad.
MODULES = {
    "server": ("Kärna och lager", "Inloggning, användare, behörighetsgrupper, lagerartiklar, saldon, inventering, export", "Driftsatt"),
    "recipes": ("Recept", "Recept, ingredienser, kostnadskalkyl, satsningslistor, rökprogram", "Driftsatt"),
    "recipecost": ("Recept", "Recepturkostnad", "Driftsatt"),
    "fortnox": ("Fortnoxintegration", "Koppling (OAuth), hämtning av artiklar, kunder, order, fakturor, prislistor, kontoplan", "Driftsatt"),
    "books": ("Ekonomi", "Bokföringsunderlag (SIE) från Fortnox för budget och ledning", "Under testning"),
    "budget": ("Ekonomi", "Budget och försäljningsmål", "Under testning"),
    "profit": ("Lönsamhet", "Marginaler, produktkalkyler, kostnader, förbättringslista, AI-fråga", "Under testning"),
    "costsup": ("Lönsamhet", "El och frakt från leverantörsfakturor", "Under testning"),
    "salj": ("Överskottserbjudanden", "Erbjudanden per e-post, publik beställningslänk, e-postinställningar, order till Fortnox", "Delvis använd"),
    "mcp": ("Säljinsikter och AI", "MCP-anslutningar: en anslutning per AI-tjänst (ChatGPT, Grok, Claude) med egen nyckel, egna verktyg och områden, logg och avstängning", "Under testning"),
    "entra": ("Säljinsikter och AI", "Kontroll av inloggningstokens från Microsoft Entra ID (OAuth) för MCP-tjänsten: signatur, katalog, mottagare, giltighetstid", "Under testning"),
    "mcpserver": ("Säljinsikter och AI", "Portalens MCP-tjänst: egen process, bara 127.0.0.1, bara läsverktyg, skrivskyddad databasanslutning", "Under testning"),
    "aigw": ("Säljinsikter och AI", "AI-gateway: alla utgående AI-anrop (Anthropic, xAI, OpenAI), logg per anrop, avstängning och dygnsgräns", "Under testning"),
    "saljplan": ("Säljinsikter och AI", "Säljplan för ett ringdatum (MCP-verktyget saljplan_for_datum): ringlista, orderstopp, leverans enligt kundkortet, kampanj, köphistorik och öppna ordrar – bara läsning, lagersaldot används inte", "Under testning"),
    "saljmote": ("Försäljning", "Säljmöte (sidan /saljmote): förra veckans försäljning per säljare, kampanjveckor framåt, produktionsbesked, listningar att följa upp, öppna ärenden, marknadsplan och överskott – plus beslut och att göra med ansvarig som följer med tills de bockas av", "Under testning"),
    "shoppen": ("Försäljning", "Shoppen (sidan /shoppen, knappen Shoppen bredvid Beställ kampanjer/Orderhistorik/Direktorder/Överskott): hela sortimentet med kundens priser, favoriter, kundvagn och merförsäljning (andra köper också, ni brukar köpa, överskott); kassan är direktordern – skriver inte till Fortnox", "Under testning"),
    "overskott": ("Försäljning", "Överskott (sidan /overskott, knappen Överskott bredvid Beställ kampanjer/Orderhistorik/Direktorder): begränsat antal med lägsta pris eller högsta rabatt; beställs som direktorder med märkningsraden OORDER – skriver inte till Fortnox", "Under testning"),
    "marknad": ("Säljinsikter och AI", "Marknadsplan (sidan /marknad, MCP-verktyget marknadsplan): kampanjer ur registret, egna aktiviteter, tester med test- och jämförelsebutiker och godkända produkttexter; med kanal, kedja, län, ansvarig och kostnad; uppföljning mot försäljningen före, nya listningar och kostnad per extra kg – publicerar inget", "Under testning"),
    "arenden": ("Säljinsikter och AI", "Reklamationer och leveransavvikelser (sidan /arenden, märkning i ringlistan, MCP-verktyget arenden): ägare och uppföljningsdatum obligatoriska, påminnelse när uppföljningen passerat, notis om livsmedelssäkerhet till Kvalitet och VD", "Under testning"),
    "listning": ("Säljinsikter och AI", "Listningar och återköp (sidan /listningar, bocken i Registrera säljkontakt, MCP-verktyget listningar): prospekt, erbjuden, bekräftad listning, avlistad; första order, återköp och sena butiker räknas ur ordrarna", "Under testning"),
    "artkind": ("Kampanjförsäljning", "Lösvikt eller paketerat per artikel (Fortnox → Lösvikt/paketerat): val för hand går före TYP= i Fortnox och regeln ur benämningen; förs över till Fortnox-anteckningen när ni är i drift", "Under testning"),
    "reclink": ("Recept", "Koppla recept till Fortnox-artiklar i en lista (Fortnox → Koppla recepten): säljande artiklar med försäljning, förslag ur benämningen, säkra förslag på en gång, kg per såld enhet", "Under testning"),
    "prodbesked": ("Produktionsplanering", "Produktionsbesked (sidan /prodbesked och MCP-verktyget produktionsbesked): produktionen bekräftar mängd per artikel och leveransvecka – preliminärt/bekräftat, sista dag för extra volym, hinder – bredvid bokat, Portalens ordrar och prognos; påminnelse på vald veckodag. Ersätter inte lagersaldot", "Under testning"),
    "kampanjkalk": ("Kampanjförsäljning", "Kampanjkalkyl (sidan /kampanjkalkyl och MCP-verktyget kampanjkalkyl): ordinarie pris och normal volym mot kampanjpris och volymer, produktkostnad ur receptkalkyl med valbart råvarupris plus antagande om arbete per kg, nollpunkt och bidrag per extra kg – bara beräkning, kräver behörigheten Lönsamhet", "Under testning"),
    "salesq": ("Säljinsikter och AI", "Försäljningsanalys (MCP-verktyget forsaljningsanalys): filter, uppdelning och jämförelse mot fjolåret, fakturerat eller ordervärde – bara läsning", "Under testning"),
    "insikter": ("Säljinsikter och AI", "Köpmönster per kund, förslag, AI-analys, regler för emballage och Korder", "Driftsatt"),
    "sales": ("Säljanalys", "Försäljningsstatistik", "Driftsatt"),
    "kpi": ("Säljanalys", "Gemensamma nyckeltal (orderrader, vikter)", "Driftsatt"),
    "crm": ("Kundregister", "Säljarfördelning, kundklassificering, säljare", "Driftsatt"),
    "ringlista": ("Säljplanering och ringlistor", "Ringlista, kundprofiler, leveransformer, säljaraktivitet", "Driftsatt"),
    "saljaktivitet": ("Säljplanering och ringlistor", "Säljaraktivitet per säljare", "Driftsatt"),
    "delivery": ("Säljplanering och ringlistor", "Leveransformer, orderstopp, terminaler", "Driftsatt"),
    "ordermejl": ("Orderregistrering", "Orderförslag ur kundens mejl", "Under utveckling"),
    "worklist": ("Säljplanering och ringlistor", "Arbetslista", "Driftsatt"),
    "kampanj": ("Kampanjförsäljning", "Kampanjregister per prislista och vecka, kampanjuppföljning", "Under testning"),
    "kampanjorder": ("Kundportal och kampanjorder", "Kampanjbeställning, kundinloggning, orderhistorik, följesedel, merförsäljning", "Under testning – inte publicerad"),
    "prognos": ("Produktionsplanering", "Orderprognos, satser per recept, veckans behov", "Under testning"),
    "control": ("Orderregistrering", "Kontrollcenter: granskning av order före plock", "Under testning"),
    "direktorder": ("Kundportal och kampanjorder", "Direktorder: personalen skriver in en order på en kund; sparas i Portalen och mejlas till orderkontoret (skriver inte till Fortnox)", "Under testning – inte publicerad"),
    "prislista": ("Prislista", "Prislista för personalen per prislista i Fortnox: sida, PDF, Excel, mejl till kund; dölja artiklar", "Under testning"),
    "minipdf": ("Prislista", "Egen PDF-skrivare (standardbiblioteket): text, linjer, logga", "Under testning"),
    "plock": ("Orderregistrering", "Plocklista per avgångsdag ur Portalens kopia av ordrarna – fungerar när Fortnox är nere; avstämning efter avbrott (nya, ändrade, makulerade och flyttade order)", "Under testning"),
    "display": ("Kioskskärmar", "Informationsskärmar med parkopplade kiosk-PC, dölj alla skärmar", "Driftsatt"),
    "skylt": ("Kioskskärmar", "Skylt med temperaturer (Celsiview)", "Driftsatt"),
    "signage": ("Kioskskärmar", "Räknesätt för veckans försäljning, orderdjup, säljare, viktiga varor", "Driftsatt"),
    "haccp": ("HACCP", "HACCP-planer och pärm", "Under utveckling"),
    "quality": ("Kvalitetssäkring", "Kvalitetsinventering och granskningspunkter", "Under utveckling"),
    "itemprop": ("Kärna och lager", "Personalens ändringsförslag på artiklar", "Driftsatt"),
    "uppdatering": ("Systemadministration", "Knappen Hämta ny version (bara på servern, LAGER_UPDATE_TRIGGER): lämnar en signalfil som servern reagerar på – Portalen hämtar eller startar aldrig om sig själv", "Under testning"),
    "sakerhet": ("Systemadministration", "Säkerhet (sidan /admin/sakerhet): tvåstegsinloggning med reservkoder, Publikt läge (obligatoriskt för admin/ledning, 12 tecken), spärr per personalkonto, riktig besökaradress bakom betrodd webbserver, Secure-kaka och skyddsrubriker", "Under testning"),
    "qrkod": ("Systemadministration", "QR-kod utan externa paket, för inställning av tvåstegsinloggning", "Under testning"),
    "notify": ("Systemadministration", "Notiser och larm", "Driftsatt"),
    "systatus": ("Systemadministration", "Statuslampor 1–5", "Driftsatt"),
    "modules": ("Systemadministration", "Modulregister: slå av och på moduler", "Driftsatt"),
    "workspace": ("Systemadministration", "Utvecklingscentret: arbetsyta, beslut, tester", "Driftsatt"),
    "restart": ("Systemadministration", "Drift: omstart efter installation", "Driftsatt"),
    "backup": ("Systemadministration", "Automatisk säkerhetskopiering", "Driftsatt"),
    "datapaket": ("Säljinsikter och AI", "Datapaket: sammanställd fil att ladda upp i en AI-tjänst", "Under testning"),
    "report": ("Kärna och lager", "Revisorsrapport och utskrifter", "Driftsatt"),
    "xlsxio": ("Kärna och lager", "Läsa och skriva Excel", "Driftsatt"),
    "env": ("Systemadministration", "Miljö: produktion eller utveckling, spärrar", "Driftsatt"),
    "sysmap": ("Systemadministration", "Systemöversikt (den här kartläggningen)", "Under testning"),
    "devcenter": ("Systemadministration", "Utvecklingscentret: drift, tester och loggar", "Driftsatt"),
    "mgmt": ("Ledningsdashboard", "Ledningsvyn: försäljning, mål och lönsamhet för ledningen", "Under testning"),
}
# Bakgrundsjobb: "fil:funktion" -> (namn, vad, när, läser, ändrar, externt, kan stoppas, inställning med senaste körning)
JOBS = {
    "mcp:_autostart": ("Start av MCP-tjänsten", "Startar Portalens MCP-tjänst (mcpserver.py, bara 127.0.0.1, bara läsning) och vid behov OpenAI:s tunnelprogram (tools/tunnel-client, kopplar upp sig utåt) när Portalen startar, om det är påslaget",
                       "En gång vid varje start, bara om mcp_autostart = 1", "Inget", "Startar en egen process", "Inget", "Ja – stäng av Starta automatiskt eller tryck Stoppa", ""),
    "fortnox:_scheduler": ("Schemalagd Fortnox-hämtning", "Hämtar allt från Fortnox en gång per dygn och fortsätter hämta order och fakturor som inte hunnits med",
                           "Varje dygn efter inställd timme, kontroll varje minut", "Fortnox (läsning)", "Portalens kopia av artiklar, kunder, order, fakturor, prislistor", "Fortnox – bara läsning",
                           "Ja – stängs med appen, eller genom att koppla från Fortnox", "fx_last_sync"),
    "fortnox:_sync_at_start": ("Fortnox-hämtning vid start", "Hämtar från Fortnox när appen startat om dagens hämtning inte är gjord", "En gång vid varje start", "Fortnox (läsning)",
                               "Portalens kopia", "Fortnox – bara läsning", "Ja", "fx_last_sync"),
    "fortnox:run": ("Fortnox-hämtning 'Hämta nu'", "Startas av knappen Hämta nu eller efter en ny koppling", "Manuellt", "Fortnox (läsning)", "Portalens kopia", "Fortnox – bara läsning", "Ja", "fx_last_sync"),
    "backup:_loop": ("Automatisk säkerhetskopia", "Kopierar databasen till mappen backup/ och gallrar gamla kopior", "Varje dygn", "Databasen", "Filer i backup/", "Inget", "Ja", "bk_last_ok"),
    "skylt:_poller": ("Temperaturer till skylten", "Hämtar mätvärden från Celsiview till skylten", "Enligt inställt intervall", "Celsiview (läsning)", "Senaste mätvärden i minnet", "Celsiview – bara läsning", "Ja", ""),
    "restart:_loop": ("Automatisk omstart efter installation", "Startar om appen när nya programfiler ligger på plats och ingen sparat något på en stund", "Kontroll löpande, omstart nattetid eller direkt enligt inställning",
                      "Programfilernas ändringstid", "Startar om processen", "Inget", "Ja – inställningen kan stängas av", ""),
    "restart:_shutdown": ("Omstart 'Starta om nu'", "Stänger processen så att den startas om av kor_server.bat", "Manuellt", "–", "Startar om processen", "Inget", "–", ""),
    "salj:_send_batch": ("Utskick av överskottserbjudande", "Skickar ett erbjudande per e-post till valda mottagare", "Manuellt – knappen Skicka", "Erbjudande och mottagare", "Markerar mottagare som skickade",
                         "E-postserver (SMTP) – kundens namn och e-post", "Nej, ett påbörjat utskick går klart", ""),
    "salj:_after_order": ("Efter beställning på publik länk", "Mejlar orderbekräftelse och notis, och skapar order i Fortnox om inställningen är på", "När en kund beställer på länken",
                          "Beställningen", "Beställningens status", "E-post (SMTP) och – om påslaget – Fortnox (skapar order)", "Inställningen auto_fortnox kan stängas av", ""),
}
# Externa system. Verifierade = adressen finns i koden. Planerade är inte byggda.
EXTERNAL = {
    "api.fortnox.se": ("Fortnox", "Affärssystem – huvudkälla för kunder, artiklar, priser, order och fakturor", "Kund- och orderuppgifter hämtas; i en funktion kan order skapas", "Fortnox AB"),
    "apps.fortnox.se": ("Fortnox inloggning (OAuth)", "Kopplingen till Fortnox – hämtar och förnyar åtkomst", "Client ID, Client Secret och åtkomstkod skickas till Fortnox", "Fortnox AB"),
    "api.anthropic.com": ("Anthropic (Claude)", "AI-analys av sammanställda siffror", "Sammanställda köp- och försäljningssiffror, kundnamn i vissa analyser; inga kontaktuppgifter", "Anthropic"),
    "api.x.ai": ("xAI (Grok)", "Valbar AI-motor för samma analyser", "Samma underlag som till Claude", "xAI"),
    "login.microsoftonline.com": ("Microsoft Entra ID", "Hämtar Microsofts publika signeringsnycklar för att kontrollera inloggningen till MCP-tjänsten", "Inget – bara hämtning av publika nycklar", "Microsoft"),
    "api.openai.com": ("OpenAI", "Valbar AI-motor för samma analyser (Responses API)", "Samma underlag som till Claude", "OpenAI"),
    "api.celsiview.se": ("Celsiview", "Temperaturmätning till skylten", "Bara en applikationsnyckel skickas; mätvärden hämtas", "Celsiview"),
    "bestall.petterssonscharkuteri.se": ("Publik beställningsadress", "Förvald adress för beställningslänkar i erbjudandemejl – inte publicerad", "–", "Petterssons (egen adress)"),
}
PLANNED = [("SMS-utskick (t.ex. 46elks)", "Kampanjutskick per SMS till butikernas inloggningar"), ("Etikettskrivare ZT231", "Backetiketter över nätverket"),
           ("Fortnox testbolag", "Andra koppling som kampanjorder får skriva till, för test"), ("Stockfiller", "Fråga ställd – inget byggt"),
           ("Publik server (t.ex. Hetzner) med VPN till Boden", "Publicering av kundportalen – kräver säkerhetsplanens steg 1–3"), ("E-postutskick till butikernas inloggningar", "Adresserna samlas in – utskicket är inte byggt")]
# Kända säkerhetsbrister ur granskningen 2026-12-07 (ingen är åtgärdad). (id, nivå, rubrik, berör)
FINDINGS = [("H1", "Hög", "Okrypterad trafik (HTTP) och kaka utan Secure", "Hela systemet"), ("H2", "Hög", "Hemligheter och sessioner i klartext i databasen, som ligger i OneDrive", "Databasen, säkerhetskopior"),
            ("H3", "Hög", "Spärren för publik adress bygger på Host-huvudet och går att kringgå", "Publik beställningslänk"), ("H4", "Hög", "Svagt skydd för inloggningen (spärr per IP, 8 tecken, ingen tvåstegsinloggning)", "Inloggning"),
            ("M1", "Medelhög", "Säkerhetshuvuden saknas", "Alla svar"), ("M2", "Medelhög", "Felmeddelanden läcker interna detaljer", "Alla API-rutter"), ("M3", "Medelhög", "Lösenordsbyte loggar inte ut andra sessioner", "Inloggning"),
            ("M4", "Medelhög", "Återställning avslöjar vilka användarnamn som finns", "Inloggning"), ("M5", "Medelhög", "Loggen sparar hemliga värden ur adressen", "Loggning"), ("M6", "Medelhög", "Servern lyssnar på alla nätverkskort", "Drift"),
            ("L1", "Låg", "Okänd HTTP-metod kraschar loggningen", "Drift"), ("L2", "Låg", "Spärräknare bara i minnet", "Inloggning"), ("L3", "Låg", "Tillfällig databaskopia skrivs i OneDrive-mappen", "Säkerhetskopia"),
            ("L4", "Låg", "All klientkod (sidornas skal) lämnas ut utan inloggning", "Alla sidor"), ("I1", "Låg", "Okända adresser svarar 200 med startsidan", "Drift")]
# Vad som händer om något faller bort. Text är manuell; listan över berörda moduler räknas fram automatiskt där det går.
SCENARIOS = [
    ("Fortnox ligger nere", "fortnox", "Portalen arbetar vidare på sin senaste kopia: prognos, skärmar, kampanjer, ringlista, orderhistorik, plocklista och följesedel fungerar men visar siffror från senaste hämtningen. Nya order syns inte förrän Fortnox svarar. Röd varning på sidor och skärmar; plocklistan som visades under avbrottet stäms av mot Fortnox när det svarar igen (Plocklista → Avstämning efter avbrott).", "Delvis – kopia, varning och avstämning finns, orderkö saknas"),
    ("Internetanslutningen försvinner", "internet", "Allt internt fungerar på det lokala nätet. Fortnox-hämtning, AI-analys, e-post och temperaturer från Celsiview stannar tills anslutningen är tillbaka.", "Ja för det interna, nej för utskick och AI"),
    ("AI-tjänsten svarar inte", "ai", "AI-analyserna ger ett felmeddelande. Alla siffror, listor och förslag som räknas i Portalen fungerar som vanligt – AI ändrar aldrig något.", "Ja – AI är ett tillägg"),
    ("Databasen slutar fungera", "db", "Hela Portalen stannar. Återställning sker från senaste säkerhetskopia (backup/); det som sparats efter kopian går förlorat.", "Säkerhetskopia varje dygn; återläsning testas i testkörningen"),
    ("En API-nyckel eller Fortnox-kopplingen blir ogiltig", "key", "Berörd tjänst slutar svara och felet visas på statuslampan och under respektive inställning. Fortnox kopplas om under Fortnox → Anslutning.", "Manuell åtgärd"),
    ("E-postservern svarar inte", "mail", "Erbjudanden och ordermejl går inte iväg. Kampanjorder sparas ändå, märks 'Mejlet gick inte iväg' och kan skickas igen.", "Ja för kampanjorder"),
]
CHECKPOINTS = ["Funktionalitet", "Dokumentation", "Säkerhet", "Behörigheter", "Dataintegritet", "Fortnoxintegration", "Externa integrationer", "Modulär isolering", "Versionshantering",
               "Automatiska tester", "Produktionslåsning", "Säkerhetskopiering", "Återställningsmöjlighet", "Driftsättningsberedskap"]
PERSONAL = {"users": "Personuppgifter (personal, kundinloggningar)", "login_log": "Personuppgifter (inloggningar, IP-adresser)", "sessions": "Inloggningsnycklar", "settings": "Inställningar och integrationsnycklar",
            "fx_customers": "Kunduppgifter", "fx_orders": "Kundorder, priser", "fx_order_rows": "Kundorder, priser", "fx_prices": "Priser", "fx_cinvoices": "Kundfakturor", "fx_cinvoice_rows": "Kundfakturor",
            "fx_sinvoices": "Leverantörsfakturor", "r_recipes": "Recept (affärskritiskt)", "r_lines": "Recept (affärskritiskt)", "r_ingredients": "Recept, råvarupriser", "camp_orders": "Kundorder", "camp_order_rows": "Kundorder, priser",
            "crm_sellers": "Personuppgifter (säljare)", "rl_profiles": "Kunduppgifter, kontaktpersoner", "s_recipients": "Kunduppgifter, e-post", "s_orders": "Kundorder"}


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript(SCHEMA)
    c.commit()


# ---------------------------------------------------------------------------------------------------------------- automatisk läsning
def _src(name):
    try:
        return open(os.path.join(BASE, name + ".py"), encoding="utf-8").read()
    except OSError:
        return ""


def _modname(fn):
    m = getattr(fn, "__module__", "") or ""
    return "server" if m in ("__main__", "server") else m


def _fn_source(fn):
    try:
        return inspect.getsource(fn)
    except (OSError, TypeError):
        return ""


def _pretty(pattern):
    p = pattern.replace("\\\\", "\\")
    p = re.sub(r"\(\\d\+\)", "<id>", p)
    p = re.sub(r"\(\[A-Za-z0-9_\\-\]\{10,60\}\)", "<länk>", p)
    p = re.sub(r"\([^)]*\)", "<x>", p)
    return p.replace("\\", "")


def _customer_ok():
    try:
        import kampanjorder
        return set(kampanjorder.CUSTOMER_OK)
    except Exception:
        return set()


def _access(fn, perm, cust):
    """(åtkomstnivå, lista av behörigheter). Läses ur ruttlistan – samma uppgift som servern kontrollerar vid varje anrop."""
    if perm is None:
        return "Publik", []
    perms = ["manage_users" if perm == "admin" else perm] if isinstance(perm, str) else ["manage_users" if p == "admin" else p for p in perm]
    if perm == "any":
        lvl = "Intern"
        perms = ["alla inloggade"]
    elif set(perms) <= {"manage_users"}:
        lvl = "Administration"
    elif set(perms) <= {"manage_users", "mgmt_view", "budget_admin", "profit"}:
        lvl = "Ledning"
    else:
        lvl = "Intern"
    if fn in cust:
        lvl = "Extern + " + lvl
    return lvl, perms


def _groups(c):
    out = []
    try:
        for r in c.execute("SELECT id, name, perms FROM perm_groups ORDER BY sort, id"):
            try:
                ps = set(json.loads(r["perms"] or "[]"))
            except ValueError:
                ps = set()
            n = c.execute("SELECT COUNT(*) FROM user_groups ug JOIN users u ON u.id=ug.user_id WHERE ug.group_id=? AND u.active=1", (r["id"],)).fetchone()[0]
            out.append({"id": r["id"], "name": r["name"], "perms": ps, "users": n})
    except Exception:
        pass
    return out


def routes(c):
    cust = _customer_ok()
    groups = _groups(c)
    try:
        implies = srv.PERM_IMPLIES
    except AttributeError:
        implies = {}
    out = []
    for method, pattern, fn, perm in srv.ROUTES:
        mod = _modname(fn)
        src = _fn_source(fn)
        lvl, perms = _access(fn, perm, cust)
        fx_w = bool(re.search(r"api_post\(|_create_fortnox_order\(", src))
        fx_r = bool(re.search(r"api_get\(|api_get_raw\(|_pages\(|sync_all\(|start_sync|handle_callback|auth_url\(", src))
        ai = "_ai_call" in src or "ai_call(" in src
        mail = "send_mail(" in src or "_send(" in src and mod == "kampanjorder" or "_send_batch" in src
        doc = (inspect.getdoc(fn) or "").strip().split("\n\n")[0].replace("\n", " ")
        roles = []
        if perm is None:
            roles = ["Alla – ingen inloggning"]
        elif perm == "any":
            roles = ["Alla inloggade"]
        else:
            want = set(perms)
            for g in groups:
                have = set(g["perms"])
                for k, more in implies.items():
                    if k in have:
                        have |= set(more)
                if g["name"].lower().startswith("admin") or want & have or any(p + "_day" in have or p + "_always" in have for p in want):
                    roles.append(g["name"])
            if "Administratör" not in roles and not any(r.lower().startswith("admin") for r in roles):
                roles.insert(0, "Administratör")
        write = method != "GET"
        # risk – regler, alltid med motivering
        if fx_w:
            risk, why = "Hög", "Kan skapa information i Fortnox"
        elif perm is None and write:
            risk, why = "Hög", "Nås utan inloggning och ändrar information"
        elif perm is None:
            risk, why = "Medelhög", "Nås utan inloggning"
        elif "Extern" in lvl:
            risk, why = "Medelhög", "Nås av kundinloggning"
        elif method == "DELETE":
            risk, why = "Medelhög", "Tar bort eller makulerar information"
        elif mail or ai:
            risk, why = "Medelhög", "Skickar information utanför servern (" + ("e-post" if mail else "AI") + ")"
        elif write and lvl == "Administration":
            risk, why = "Medelhög", "Ändrar systeminställningar eller användare"
        else:
            risk, why = "Låg", "Läser" if not write else "Ändrar intern information, kräver behörighet"
        out.append({"method": method, "url": _pretty(pattern), "fn": getattr(fn, "__name__", "?"), "file": mod, "module": MODULES.get(mod, (mod, "", ""))[0],
                    "access": lvl, "perms": perms, "roles": roles, "desc": doc, "documented": bool(doc), "writes_db": write, "reads_db": True,
                    "fortnox": "skriver" if fx_w else ("läser" if fx_r else ""), "ai": ai, "mail": mail, "auto": False, "risk": risk, "risk_why": why,
                    "server_check": True, "status": MODULES.get(mod, ("", "", "ej dokumenterad"))[2]})
    return out


def pages(c):
    """Sidor: filerna i static/ och de adresser servern översätter till dem. Sidans skal lämnas ut utan inloggning (brist L4);
    uppgifterna på sidan kommer från API:et, som alltid kräver behörighet."""
    s = _src("server")
    alias = {}
    for m in re.finditer(r'if path (?:==|in) ([^:]+):[^\n]*\n\s+path = "(/[a-z\-]+\.html)"', s):
        for u in re.findall(r'"(/[^"]*)"', m.group(1)):
            alias.setdefault(m.group(2), []).append(u or "/")
    try:
        nav = open(os.path.join(BASE, "static", "ps-nav.js"), encoding="utf-8").read()
    except OSError:
        nav = ""
    rts = routes(c)
    out = []
    for f in sorted(glob.glob(os.path.join(BASE, "static", "*.html"))):
        name = "/" + os.path.basename(f)
        try:
            html = open(f, encoding="utf-8").read()
        except OSError:
            continue
        t = re.search(r"<title>([^<]*)</title>", html)
        urls = alias.get(name, []) + [name]
        apis = sorted(set(re.findall(r'["\'`](/api/[a-z0-9\-/]+)', html)))
        if name == "/index.html":  # appens skal: skripten ligger i egna filer
            for js in glob.glob(os.path.join(BASE, "static", "*.js")):
                try:
                    apis = sorted(set(apis) | set(re.findall(r'["\'`](/api/[a-z0-9\-/]+)', open(js, encoding="utf-8").read())))
                except OSError:
                    pass
        lv = set()
        for a in apis:
            for r in rts:
                if r["url"].startswith(a.rstrip("/")):
                    lv.add(r["access"])
        if name in ("/kund.html", "/bestall.html"):
            intended = "Publik" if name == "/bestall.html" else "Extern (inloggningssida för kunder)"
        elif name in ("/display.html", "/skylt.html"):
            intended = "Systemintern (kioskskärm med enhetsnyckel)"
        elif name in ("/kampanjorder.html", "/foljesedel.html"):
            intended = "Extern + Intern"
        elif not lv:
            intended = "ej verifierad"
        elif lv <= {"Administration"}:
            intended = "Administration"
        elif lv <= {"Administration", "Ledning"}:
            intended = "Ledning"
        else:
            intended = "Intern"
        in_menu = any(('"' + u + '"') in nav or (u + "#") in nav for u in urls) or name == "/index.html"
        out.append({"file": name, "urls": urls, "title": (t.group(1).strip() if t else ""), "intended": intended,
                    "technical": "Sidans skal lämnas ut utan inloggning; alla uppgifter hämtas via API som kräver behörighet",
                    "in_menu": in_menu, "apis": len(apis)})
    return out


def fortnox_calls():
    """Alla ställen i koden som anropar Fortnox, med metod och adress. Läses ur källkoden."""
    how = {"_sync_articles": ("Artiklar och artikelkort", "Automatiskt (dygnshämtning) och Hämta nu", "article"), "_sync_customers": ("Kunder och kundkort", "Automatiskt och Hämta nu", "customer"),
           "_sync_cust_invoices": ("Kundfakturor", "Automatiskt och Hämta nu", "invoice"), "_sync_prices": ("Prislistor och priser", "Automatiskt och Hämta nu", "price"),
           "_sync_supplier_invoices": ("Leverantörsfakturor", "Automatiskt och Hämta nu", "supplierinvoice"), "_sync_orders": ("Kundorder med rader", "Automatiskt och Hämta nu", "order"),
           "_sync_accounts": ("Kontoplan", "Automatiskt och Hämta nu", "bookkeeping"), "_sync_wod": ("Leveranssätt", "Automatiskt och Hämta nu", "settings"),
           "_create_fortnox_order": ("SKAPAR kundorder (överskottserbjudande)", "Manuellt: knappen 'Till Fortnox' på en beställning, eller automatiskt om inställningen 'skapa order automatiskt' är på", "order"),
           "fetch": ("Bokföring (SIE-fil och räkenskapsår)", "Manuellt: Hämta bokföring under Budget", "bookkeeping")}
    out = []
    for f in sorted(glob.glob(os.path.join(BASE, "*.py"))):
        name = os.path.basename(f)[:-3]
        if name in ("sysmap",):
            continue
        cur = ""
        for i, line in enumerate(_src(name).split("\n"), 1):
            d = re.match(r"\s*def (\w+)\(", line)
            if d:
                cur = d.group(1)
                continue
            if line.lstrip().startswith(('"""', "#")):
                continue
            m = re.search(r'(api_post|api_get_raw|api_get|_pages)\(\s*f?"(/[^"]*)"', line)
            if not m or cur in ("api_post", "api_get", "api_get_raw", "_pages"):
                continue
            ep = re.sub(r"\{[^}]*\}", "<nr>", m.group(2))
            what, trig, scope = how.get(cur, ("ej dokumenterad", "ej dokumenterad", ""))
            if cur in ("_invoice_files", "invoice_file", "file", "_sync_invoice_files") or "archive" in ep or "fileconnections" in ep:
                what, trig, scope = "Fakturabilder ur arkivet", "Automatiskt och när en fakturabild öppnas", "connectfile"
            out.append({"file": name, "line": i, "fn": cur, "method": "POST" if m.group(1) == "api_post" else "GET", "endpoint": ep, "kind": "skapar" if m.group(1) == "api_post" else "läser",
                        "what": what, "trigger": trig, "scope": scope, "cached": m.group(1) != "api_post", "documented": what != "ej dokumenterad",
                        "economic": m.group(1) == "api_post", "dup_risk": "Ja – ingen spärr mot att samma beställning skickas två gånger utöver statusen på beställningen" if m.group(1) == "api_post" else "Nej (läsning)"})
    return out


def fortnox_status():
    g = lambda k: srv.get_setting("fx_" + k, "")
    try:
        import fortnox
        conn, forbidden = bool(fortnox.connected()), sorted(getattr(fortnox, "FORBIDDEN_SCOPES", []))
    except Exception:
        conn, forbidden = False, []
    try:
        import env
        envn, dev = env.NAME, env.is_dev()
    except Exception:
        envn, dev = "", False
    return {"connected": conn, "company": g("company"), "last_ok": g("last_sync"), "last_error_at": g("last_error_at"), "last_error": (g("last_error") or "")[:200],
            "scopes": (g("scopes") or "").split(), "forbidden_scopes": forbidden, "env": envn, "writes_blocked_here": dev,
            "auto_order": srv.get_setting("s_auto_fortnox", srv.get_setting("salj_auto_fortnox", "")) == "1"}


def external():
    found = {}
    for f in sorted(glob.glob(os.path.join(BASE, "*.py"))):
        name = os.path.basename(f)[:-3]
        if name == "sysmap":
            continue
        for h in re.findall(r"https?://([A-Za-z0-9.\-]+\.[a-z]{2,})", _src(name)):
            if h in ("example.com", "schemas.openxmlformats.org", "www.w3.org", "schemas.microsoft.com") or h.startswith(("127.", "localhost")):  # XML-namnrymder är inga mottagare
                continue
            found.setdefault(h, set()).add(name)
    out = []
    for h, files in sorted(found.items()):
        nm, what, sends, who = EXTERNAL.get(h, (h, "ej dokumenterad", "ej dokumenterad", "ej dokumenterad"))
        out.append({"host": h, "name": nm, "what": what, "sends": sends, "recipient": who, "files": sorted(files), "documented": h in EXTERNAL, "status": "Verifierad i koden"})
    smtp = srv.get_setting("s_smtp_host", "") or srv.get_setting("salj_smtp_host", "")
    out.append({"host": "(e-postserver enligt inställning)", "name": "E-post (SMTP)", "what": "Erbjudanden, orderbekräftelser, kampanjorder till orderkontoret", "sends": "Kundnamn, e-postadresser, orderrader och priser",
                "recipient": "Er e-postleverantör och mottagarna", "files": ["salj", "kampanjorder"], "documented": True, "status": "Uppsatt" if smtp else "Inte uppsatt"})
    return out, [{"name": n, "what": w, "status": "Planerad – inte byggd"} for n, w in PLANNED]


def tables(c):
    owner = {}
    for f in sorted(glob.glob(os.path.join(BASE, "*.py"))):
        name = os.path.basename(f)[:-3]
        for t in re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", _src(name)):
            owner.setdefault(t, name)
    out = []
    for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
        try:
            n = c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            cols = [r[1] for r in c.execute(f'PRAGMA table_info("{t}")')]
        except Exception:
            n, cols = None, []
        src = "Fortnox (kopia)" if t.startswith("fx_") else "Portalen (huvudkälla)"
        out.append({"table": t, "rows": n, "columns": len(cols), "file": owner.get(t, ""), "module": MODULES.get(owner.get(t, ""), ("ej dokumenterad",))[0], "source": src,
                    "contains": PERSONAL.get(t, ""), "sensitive": t in PERSONAL})
    return out


def storage():
    out = []
    for name, what in (("lager.db", "Databasen (SQLite) – all information"), ("backup", "Säkerhetskopior av databasen"), ("logs", "Loggfiler (app.log)"), ("fortnox_filer", "Fakturabilder hämtade från Fortnox"),
                       ("kod-backup", "Tidigare versioner av programfiler, sparade vid varje installation")):
        p = os.path.join(BASE, name)
        ex = os.path.exists(p)
        size = None
        try:
            size = os.path.getsize(p) if os.path.isfile(p) else sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(p) for f in fs) if ex else None
        except OSError:
            pass
        out.append({"name": name, "what": what, "exists": ex, "mb": None if size is None else round(size / 1e6, 1), "onedrive": "onedrive" in BASE.lower()})
    return out


def jobs():
    out, seen = [], set()
    for f in sorted(glob.glob(os.path.join(BASE, "*.py"))):
        name = os.path.basename(f)[:-3]
        for m in re.finditer(r"threading\.Thread\(target=(\w+)", _src(name)):
            key = f"{name}:{m.group(1)}"
            if key in seen:
                continue
            seen.add(key)
            j = JOBS.get(key)
            last = srv.get_setting(j[7], "") if j and j[7] else ""
            out.append({"key": key, "file": name, "module": MODULES.get(name, (name,))[0], "name": j[0] if j else m.group(1), "what": j[1] if j else "ej dokumenterad", "when": j[2] if j else "ej dokumenterad",
                        "reads": j[3] if j else "", "changes": j[4] if j else "", "external": j[5] if j else "", "stop": j[6] if j else "", "last": last, "documented": bool(j)})
    return out


def ai(rts):
    g = lambda k, d="": srv.get_setting("ins_" + k, srv.get_setting("insikter_" + k, d))
    uses = []
    for f in sorted(glob.glob(os.path.join(BASE, "*.py"))):
        name = os.path.basename(f)[:-3]
        if name == "sysmap":
            continue
        cur = ""
        for i, line in enumerate(_src(name).split("\n"), 1):
            d = re.match(r"\s*def (\w+)\(", line)
            if d:
                cur = d.group(1)
            elif "_ai_call(" in line and cur not in ("_ai_call", "_ai_call_xai"):
                uses.append({"file": name, "module": MODULES.get(name, (name,))[0], "fn": cur, "line": i})
    return {"uses": uses, "routes": [r for r in rts if r["ai"]], "can_change": "Nej – AI returnerar bara text som visas. Ingen funktion låter AI ändra data, order eller Fortnox.",
            "approval": "Krävs inte, eftersom AI inte utför ändringar. Förslag som ska bli ändringar godkänns av en människa.",
            "calls_logged": False, "note": "Antal anrop och kostnad loggas inte i dag – det är en brist. Modell och nyckel ställs in under Säljinsikter → Inställningar; nyckeln visas aldrig här."}


def audit(rts, tbl):
    """Granskningsmatrisen (krav 17.4). Bara det som faktiskt kontrollerats får en annan status än 'Ej granskad'."""
    tests = {os.path.basename(f) for f in glob.glob(os.path.join(BASE, "devtools", "tests", "*.py"))}
    tmap = {"Kärna och lager": ["apitest.py", "test_permissions.py", "test_itemprop.py"], "Recept": ["test_ingcopy.py", "test_receptkostnad.py"], "Fortnoxintegration": ["test_fortnox_cert.py"],
            "Ekonomi": ["test_budget.py"], "Lönsamhet": ["test_profit.py", "test_costsup.py"], "Säljinsikter och AI": ["test_grok.py", "test_datapaket.py"], "Säljplanering och ringlistor": ["test_ringlista.py", "test_saljaktivitet.py", "test_leverans_bulk.py"],
            "Orderregistrering": ["test_control.py", "test_ordermejl.py"], "Kampanjförsäljning": ["test_kampanj.py"], "Kundportal och kampanjorder": ["test_kampanjorder.py"], "Produktionsplanering": ["test_prognos.py"],
            "Kioskskärmar": ["test_signage.py", "test_dolj.py"], "HACCP": ["test_haccp.py"], "Systemadministration": ["test_workspace.py", "test_restart.py", "test_nav.py", "test_sysmap.py"], "Ledningsdashboard": ["test_mgmt.py"]}
    mods = {}
    for f, (m, what, st) in MODULES.items():
        x = mods.setdefault(m, {"module": m, "files": [], "status": st, "what": []})
        x["files"].append(f)
        if what not in x["what"]:
            x["what"].append(what)
    out = []
    for m, x in sorted(mods.items()):
        rs = [r for r in rts if r["module"] == m]
        have = [t for t in tmap.get(m, []) if t in tests]
        undocumented = sum(1 for r in rs if not r["documented"])
        fx = any(r["fortnox"] for r in rs) or m == "Fortnoxintegration"
        ext = any(r["ai"] or r["mail"] for r in rs)
        ck = {k: "Ej granskad" for k in CHECKPOINTS}
        ck["Dokumentation"] = "Delvis godkänd" if rs and undocumented < len(rs) else ("Åtgärd krävs" if rs else "Ej tillämplig")
        if rs and not undocumented:
            ck["Dokumentation"] = "Delvis godkänd"   # funktionerna är beskrivna i koden; användardokumentation är inte granskad
        ck["Behörigheter"] = "Verifierad och godkänd" if rs else "Ej tillämplig"   # alla rutter testade utan inloggning och med lågbehörig användare 2026-12-07
        ck["Säkerhet"] = "Åtgärd krävs"                                           # säkerhetsgranskningens höga brister gäller hela systemet
        ck["Automatiska tester"] = "Delvis godkänd" if have else "Åtgärd krävs"
        ck["Fortnoxintegration"] = ("Delvis godkänd" if fx else "Ej tillämplig")
        ck["Externa integrationer"] = ("Ej granskad" if ext else "Ej tillämplig")
        ck["Versionshantering"] = "Åtgärd krävs"      # ingen version per modul finns
        ck["Produktionslåsning"] = "Åtgärd krävs"     # inte infört
        ck["Modulär isolering"] = "Åtgärd krävs"      # alla moduler delar process, databas och installation
        ck["Säkerhetskopiering"] = "Delvis godkänd"   # daglig kopia finns; ligger i OneDrive (brist H2)
        ck["Återställningsmöjlighet"] = "Delvis godkänd"  # återläsning testas i testkörningen, inte övad i produktion
        ck["Driftsättningsberedskap"] = "Åtgärd krävs"
        out.append({"module": m, "status": x["status"], "what": "; ".join(x["what"]), "files": sorted(x["files"]), "routes": len(rs), "tests": have, "checks": ck,
                    "version": "saknas", "locked": False})
    return out


def build(c):
    rts = routes(c)
    pgs = pages(c)
    fx = fortnox_calls()
    ext, planned = external()
    tbl = tables(c)
    jb = jobs()
    grp = [{"name": g["name"], "users": g["users"], "perms": sorted(g["perms"])} for g in _groups(c)]
    try:
        catalog = [{"key": p["key"], "label": p["label"]} for sec in srv.PERM_DEFS for p in sec.get("perms", [])]
    except Exception:
        catalog = []
    mods = audit(rts, tbl)
    public = [r for r in rts if r["access"] == "Publik"]
    undocumented = [r for r in rts if not r["documented"]]
    summary = {"routes": len(rts), "pages": len(pgs), "functions": len(rts) + len(pgs), "public_routes": len(public), "public_pages": sum(1 for p in pgs if p["intended"].startswith("Publik")),
               "extern_routes": sum(1 for r in rts if "Extern" in r["access"]), "fortnox_read_calls": sum(1 for x in fx if x["kind"] == "läser"), "fortnox_write_calls": sum(1 for x in fx if x["kind"] != "läser"),
               "routes_fortnox_read": sum(1 for r in rts if r["fortnox"] == "läser"), "routes_fortnox_write": sum(1 for r in rts if r["fortnox"] == "skriver"),
               "external": len(ext), "planned": len(planned), "jobs": len(jb), "tables": len(tbl), "findings": len(FINDINGS), "high": sum(1 for f in FINDINGS if f[1] == "Hög"),
               "undocumented": len(undocumented), "ai_routes": sum(1 for r in rts if r["ai"]), "modules": len(mods), "modules_not_live": sum(1 for m in mods if not m["status"].startswith("Driftsatt")),
               "high_risk_routes": sum(1 for r in rts if r["risk"] in ("Hög", "Kritisk"))}
    return {"at": srv.now(), "summary": summary, "routes": rts, "pages": pgs, "fortnox": {"calls": fx, "status": fortnox_status()}, "external": ext, "planned": planned,
            "tables": tbl, "storage": storage(), "jobs": jb, "groups": grp, "catalog": catalog, "ai": ai(rts), "findings": [{"id": a, "level": b, "title": t, "area": w} for a, b, t, w in FINDINGS],
            "scenarios": [{"title": a, "key": b, "text": t, "fallback": f} for a, b, t, f in SCENARIOS], "modules": mods, "checkpoints": CHECKPOINTS,
            "limits": ["Indirekta anrop spåras inte: en funktion märks som Fortnox/AI/e-post bara när anropet står i funktionens egen kod.",
                       "Vad en användare kan se och ändra på en sida är härlett ur ruttens metod (GET läser, övriga ändrar), inte granskat fält för fält.",
                       "Sidornas avsedda åtkomst är härledd ur vilka API:er sidan anropar.",
                       "Modulstatus, riskerna ur säkerhetsgranskningen och scenarierna är manuellt dokumenterade.",
                       "Kartläggningen körs i den miljö du tittar i. Tidpunkter för Fortnox gäller den här installationen."]}


# ---------------------------------------------------------------------------------------------------------------- ögonblicksbild och ändringslogg
def _fingerprint(d):
    return {"routes": sorted(f"{r['method']} {r['url']} [{r['access']}]" for r in d["routes"]), "public": sorted(f"{r['method']} {r['url']}" for r in d["routes"] if r["access"] == "Publik"),
            "extern": sorted(f"{r['method']} {r['url']}" for r in d["routes"] if "Extern" in r["access"]), "fx_write": sorted(f"{x['file']}.{x['fn']} {x['method']} {x['endpoint']}" for x in d["fortnox"]["calls"] if x["kind"] != "läser"),
            "fx_read": sorted({f"{x['method']} {x['endpoint']}" for x in d["fortnox"]["calls"] if x["kind"] == "läser"}), "hosts": sorted(x["host"] for x in d["external"]),
            "tables": sorted(t["table"] for t in d["tables"]), "pages": sorted(p["file"] for p in d["pages"]), "jobs": sorted(j["key"] for j in d["jobs"]),
            "groups": sorted(f"{g['name']}: {', '.join(g['perms'])}" for g in d["groups"])}


LABEL = {"routes": ("API-funktion", 0), "public": ("PUBLIK funktion (utan inloggning)", 1), "extern": ("funktion som kundinloggningar når", 1), "fx_write": ("funktion som SKRIVER till Fortnox", 1),
         "fx_read": ("läsning från Fortnox", 0), "hosts": ("extern mottagare", 1), "tables": ("databastabell", 0), "pages": ("sida", 0), "jobs": ("bakgrundsjobb", 0), "groups": ("behörighetsgrupp", 0)}


def refresh(c, user):
    d = build(c)
    fp = _fingerprint(d)
    digest = hashlib.sha256(json.dumps(fp, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
    prev = c.execute("SELECT digest, data FROM sys_snapshots ORDER BY id DESC LIMIT 1").fetchone()
    changes = []
    if prev and prev["digest"] != digest:
        try:
            old = json.loads(prev["data"])
        except ValueError:
            old = {}
        for k, (label, imp) in LABEL.items():
            a, b = set(old.get(k, [])), set(fp.get(k, []))
            if k == "routes" and (a or b):   # samma rutt med ny åtkomstnivå räknas som ändrad behörighet
                strip = lambda s: s.rsplit(" [", 1)[0]
                oa, ob = {strip(x): x for x in a}, {strip(x): x for x in b}
                for key in sorted(set(oa) & set(ob)):
                    if oa[key] != ob[key]:
                        wider = "Publik" in ob[key] or ("Extern" in ob[key] and "Extern" not in oa[key])
                        changes.append(("behörighet", 1 if wider else 0, f"Ändrad åtkomst: {oa[key]} → {ob[key]}" + (" – intern information blir externt åtkomlig" if wider else "")))
                a, b = set(oa) - set(ob), set(ob) - set(oa)
                a, b = {oa[x] for x in a}, {ob[x] for x in b}
            for x in sorted(b - a):
                changes.append((k, imp, f"Ny {label}: {x}"))
            for x in sorted(a - b):
                changes.append((k, 0, f"Borttagen {label}: {x}"))
    if not prev or prev["digest"] != digest:
        c.execute("INSERT INTO sys_snapshots(at, by_user, digest, data) VALUES(?,?,?,?)", (srv.now(), user, digest, json.dumps(fp, ensure_ascii=False)))
        if not prev:
            c.execute("INSERT INTO sys_changes(at, kind, important, text) VALUES(?,?,0,?)", (srv.now(), "start", f"Första kartläggningen sparad: {len(fp['routes'])} API-funktioner, {len(fp['pages'])} sidor, {len(fp['tables'])} tabeller."))
        for kind, imp, text in changes:
            c.execute("INSERT INTO sys_changes(at, kind, important, text) VALUES(?,?,?,?)", (srv.now(), kind, imp, text))
        c.commit()
    return d, len(changes)


def _history(c):
    ch = [dict(r) for r in c.execute("SELECT at, kind, important, text FROM sys_changes ORDER BY id DESC LIMIT 300")]
    last = c.execute("SELECT at, by_user FROM sys_snapshots ORDER BY id DESC LIMIT 1").fetchone()
    log = ""
    try:
        log = open(os.path.join(BASE, "CHANGELOG.md"), encoding="utf-8").read()[:60000]
    except OSError:
        pass
    status = None
    try:
        status = json.load(open(os.path.join(BASE, "project-status.json"), encoding="utf-8"))
    except (OSError, ValueError):
        pass
    return {"changes": ch, "verified_at": last["at"] if last else "", "verified_by": last["by_user"] if last else "", "changelog": log, "project": status}


# ---------------------------------------------------------------------------------------------------------------- API
def overview(h, u):
    with srv.db_lock:
        c = srv.db()
        d = build(c)
        d["history"] = _history(c)
    h.send_json(d)


def update(h, u):
    with srv.db_lock:
        c = srv.db()
        d, n = refresh(c, u["display_name"] or u["username"])
        d["history"] = _history(c)
    d["new_changes"] = n
    h.send_json(d)


def export(h, u):
    """Funktionsregistret som CSV (öppnas i Excel). Semikolon som avgränsare, UTF-8 med BOM."""
    with srv.db_lock:
        rts = routes(srv.db())
    cols = [("Funktion", lambda r: r["fn"]), ("Beskrivning", lambda r: r["desc"] or "ej dokumenterad"), ("Modul", lambda r: r["module"]), ("Metod", lambda r: r["method"]), ("URL", lambda r: r["url"]),
            ("Åtkomstnivå", lambda r: r["access"]), ("Behörigheter", lambda r: ", ".join(r["perms"])), ("Användarroller", lambda r: ", ".join(r["roles"])), ("Läser från Fortnox", lambda r: "ja" if r["fortnox"] == "läser" else ""),
            ("Skriver till Fortnox", lambda r: "ja" if r["fortnox"] == "skriver" else ""), ("Läser intern databas", lambda r: "ja"), ("Skriver intern databas", lambda r: "ja" if r["writes_db"] else ""),
            ("Skickar e-post", lambda r: "ja" if r["mail"] else ""), ("Skickar till AI", lambda r: "ja" if r["ai"] else ""), ("Behörighet kontrolleras på servern", lambda r: "ja"), ("Risk", lambda r: r["risk"]),
            ("Motivering", lambda r: r["risk_why"]), ("Modulens status", lambda r: r["status"])]
    safe = lambda v: ("'" + v if str(v)[:1] in "=+-@" else str(v)).replace('"', '""')   # skydd mot formler i Excel
    lines = [";".join(f'"{n}"' for n, _ in cols)] + [";".join(f'"{safe(fn(r))}"' for _, fn in cols) for r in rts]
    h.send_bytes(("﻿" + "\r\n".join(lines)).encode("utf-8"), "text/csv; charset=utf-8", f"systemoversikt_funktioner_{srv.now()[:10]}.csv")


ROUTES = [("GET", r"/api/systemoversikt", overview, ADMIN),
          ("POST", r"/api/systemoversikt/uppdatera", update, ADMIN),
          ("GET", r"/api/systemoversikt/export", export, ADMIN)]
