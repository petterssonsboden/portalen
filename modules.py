"""Moduler i Petterssons 4.0 – register, av/på och modulspärr.

En modulär gemensam applikation (inte mikrotjänster): alla moduler delar databas, användare, behörigheter,
artikel-/kundregister och designsystem. Varje modul beskrivs här en gång; utvecklingscentret, projektstatusen
och moduladministrationen läser samma lista.

Regler:
- Kärnmoduler (core) kan inte stängas av – resten av systemet bygger på dem.
- Planerade moduler finns bara som beskrivning. De kan inte slås på förrän de är byggda (inga tomma sidor).
- En avstängd modul spärras på servern (API och sidor), inte bara i menyn.
"""
import re

srv = None
_cache = {}

# status: active = byggd och i drift internt, planned = framtida (beskrivning, inga sidor)
MODULES = [
    {"id": "sales", "name": "Petterssons Sales", "short": "Försäljning och CRM", "status": "active", "core": True,
     "purpose": "Säljinsikter, kundfördelning, arbetslistor, korder, rabatter, erbjudanden och budget.",
     "features": ["Säljinsikter och trender", "Kunder & kundansvar", "Idag – arbetslista", "Ringlista & defektering", "Leveransformer, orderstopp, leveranskalender", "Säljare och korder", "Rabatter", "Erbjudanden", "Budget och prognos"],
     "deps": ["Fortnox (order, kund, faktura, pris)"], "estimate": "pågår (V1–V2)", "value": "Mer försäljning per kund, färre tappade kunder, styrning mot 50 Mkr 2028.",
     "integrations": ["Fortnox"], "master": "Fortnox för kunder, order och fakturor; eget system för kundansvar, klassning och budget.", "sensitive": False},
    {"id": "intelligence", "name": "Petterssons Intelligence", "short": "AI och affärsanalys", "status": "active", "core": False,
     "purpose": "AI-analys av kunder och säljare, ledningsdashboard och statistiska prognoser.",
     "features": ["AI-analys per kund och säljare", "Ledningsdashboard", "Fakturerad försäljning och avstämning"],
     "deps": ["Sales", "Anthropic-nyckel (läggs in i appen)"], "estimate": "pågår (V1–V4)", "value": "Snabbare beslut, säljcoachning, prognoser.",
     "integrations": ["Anthropic API"], "master": "Läser bara – äger inga data.", "sensitive": False,
     "api": [r"/api/insikter/ai"], "pages": []},
    {"id": "live", "name": "Petterssons Live", "short": "Informationsskärmar", "status": "active", "core": False,
     "purpose": "Skärmar på kontoret och i fabriken via kiosk-PC: försäljning, mål, rekord, ledning.",
     "features": ["Skärmprofiler och kiosk-PC", "Försäljnings- och ledningsvyer", "Milstolpar"],
     "deps": ["Sales", "Budget"], "estimate": "V1 klar, fler skärmtyper med varje modul", "value": "Gemensam bild av läget, motivation.",
     "integrations": [], "master": "Äger skärmprofiler och enheter.", "sensitive": False,
     "api": [r"/api/display/(data|pair)"], "pages": [r"/display(/.*)?"]},
    {"id": "warehouse", "name": "Petterssons Warehouse", "short": "Lager och inleveranser", "status": "active", "core": True,
     "purpose": "Lagersaldo och inventering finns i dag. Byggs ut med inleveranser, batch, lagerplatser, FEFO och spärrade partier.",
     "features": ["Lagersaldo och inventering (finns)", "Revisorsrapport (finns)", "Digital inleverans med temperatur och batch", "Lagerplatser, FIFO/FEFO", "Spärrade/reserverade partier", "Inköpsförslag från minimilager"],
     "deps": ["Product (artikelregister)", "Traceability (batch)"], "estimate": "utbyggnad ca 15–25 dagar", "value": "Mindre svinn, rätt lager, underlag för klippförsäljning.",
     "integrations": ["Streckkod/QR", "Etikettskrivare"], "master": "Eget system för lagerplats, batch och spärrar; Fortnox för lagervärde i bokföringen.", "sensitive": False},
    {"id": "recipe", "name": "Petterssons Recipe", "short": "Recept och produktutveckling", "status": "active", "core": True,
     "purpose": "Receptregister finns i dag (ersätter Excel-receptassistenten). Byggs ut med versioner, godkännande, näringsvärden, kötthalt och utbyte.",
     "features": ["Recept, ingredienser, rökning (finns)", "Byt namn på ingrediens i alla recept (finns)", "Versioner och godkännande", "Näringsvärde, kötthalt, salt, energi (beräknade)", "Utbyte, viktförlust, svinn", "Ingrediensförteckning och allergener"],
     "deps": ["Product (råvaror och specifikationer)"], "estimate": "utbyggnad ca 20–30 dagar", "value": "Rätt recept, rätt märkning, kostnadskontroll.",
     "integrations": [], "master": "Eget system är huvudkälla för recept.", "sensitive": True},
    {"id": "notify", "name": "Notifieringscenter", "short": "Gemensamma notiser", "status": "active", "core": True,
     "purpose": "En gemensam kö för notiser från alla moduler, med prioritet, ansvarig, sista datum, status och historik.",
     "features": ["Notiser i appen (klocka)", "Dubbletter slås ihop", "E-post/SMS senare"], "deps": [], "estimate": "grund klar, kanaler senare",
     "value": "Inget faller mellan stolarna.", "integrations": ["E-post (finns)", "SMS (senare)"], "master": "Eget system.", "sensitive": False},
    # ---- planerade
    {"id": "b2b", "name": "Petterssons B2B", "short": "Kundportal", "status": "planned", "core": False,
     "purpose": "Extern kundportal för beställning, kampanjer och klipp. Ersätter dagens B2B när den är godkänd – körs parallellt fram till dess.",
     "features": ["Inloggning per kund", "Kundens egen prislista", "Beställning → Fortnox efter godkännande", "Kampanjer och klipp"],
     "deps": ["Sales", "Orderregistrering i Fortnox (V2)", "Extern publicering godkänd (V3)"], "estimate": "ca 25–35 dagar", "value": "Fler och större ordrar, mindre telefonarbete.",
     "integrations": ["Fortnox (skriv)"], "master": "Fortnox för order och priser.", "sensitive": False},
    {"id": "product", "name": "Petterssons Product (PIM)", "short": "Artikel- och produktinformation", "status": "planned", "core": False,
     "purpose": "Ett ställe för all produktinformation: GTIN, ingredienser, allergener, näringsvärden, förpackning, pall, märkning – med versioner och kontroll mot Validoo.",
     "features": ["Artikelkort med alla GS1-fält", "Jämför Fortnox ↔ Validoo ↔ eget system", "Saknade och motstridiga uppgifter", "Publiceringsstatus", "Godkännande före publicering"],
     "deps": ["Recipe (ingredienser, näringsvärde)", "Validoo Supplier-avtal + API-användare hos GS1 Sweden"], "estimate": "ca 20–30 dagar + Validoo-integration 5–10",
     "value": "Färre märkningsfel, snabbare nylansering hos kedjorna.", "integrations": ["Validoo (REST API, kräver avtal)", "Fortnox artiklar"],
     "master": "Eget system för produktdata; Validoo är publiceringskanal; Fortnox för artikelnummer och pris.", "sensitive": False},
    {"id": "quality", "name": "Petterssons Quality", "short": "Kvalitet, HACCP och egenkontroll", "status": "planned", "core": False,
     "purpose": "Digital egenkontroll: HACCP-plan, CCP, checklistor på mobil/surfplatta, avvikelser, åtgärder, verifiering och revisioner.",
     "features": ["Underlag: HACCP-pärm 2021 (bakgrund, produktbeskrivningar, flöden, faroanalyser, planer A–H, instruktioner, verifiering, återkallelse, registreringar) + egenkontrollprogram", "Dokumentinventering och granskningskö", "HACCP-plan och faroanalys", "Schemalagda kontroller med påminnelse", "Mätvärden, foto, signering", "Avvikelse → åtgärd → verifiering", "Varning vid missad kontroll eller gränsvärde", "Spärr av parti enligt rutin"],
     "deps": ["Notifieringscenter", "Traceability (spärr)", "Celsiview-temperaturer (finns delvis)"], "estimate": "ca 30–40 dagar",
     "value": "Säkrare livsmedel, enklare myndighetskontroll, mindre papper.", "integrations": ["Temperaturgivare (Celsiview)"], "master": "Eget system.", "sensitive": True},
    {"id": "compliance", "name": "Petterssons Compliance", "short": "Lagstiftning och myndighetskrav", "status": "planned", "core": False,
     "purpose": "Kontroll av recept och märkning mot dokumenterade regler, och bevakning av Livsmedelsverket och EU. Reglerna godkänns av kvalitetsansvarig innan de används.",
     "features": ["Regelbibliotek med källa, datum och ikraftträdande", "Tillsatser per livsmedelskategori (max, tillsatt vs resthalt)", "Status grön/gul/röd/grå – aldrig en garanti", "Bevakning: EUR-Lex, Livsmedelsverket, Kontrollwiki", "Ändring → berörda recept, artiklar, etiketter → åtgärdsärende"],
     "deps": ["Recipe", "Product", "Notifieringscenter"], "estimate": "regelmotor ca 25–35 dagar + regelinmatning (kvalitetsansvarig)",
     "value": "Lägre risk för felaktiga recept och märkning.", "integrations": ["EUR-Lex", "Livsmedelsverket"], "master": "Eget regelbibliotek (godkänt av kvalitetsansvarig).", "sensitive": True},
    {"id": "production", "name": "Petterssons Planning", "short": "Prognos, produktionsplanering och MRP", "status": "planned", "core": False,
     "purpose": "Rullande försäljningsprognos (1–52 veckor, bekräftade ordrar skilda från prognos), produktionsförslag inför torsdag/fredag-mötet, materialbehov (BOM/MRP) och simulering. Planen godkänns innan den används; versioner sparas.",
     "features": ["Rullande prognos per artikel/grupp/dag/vecka med träffsäkerhet", "Arbetsyta för produktionsmötet (vecka, kvantiteter, dagar, kapacitet)", "Materiallistor (BOM) och enhetsomräkning", "Materialbehov brutto/netto, brister före mötet", "Simulering (t.ex. +500 kg Parisare, Coop-kampanj, +20 %)", "Utfall: verklig förbrukning, utbyte, svinn", "Maskinpark och kapacitet (konfigurerbar)", "Behov från order + prognos", "Satser och råvarubehov", "Ordning som minimerar omställning och rengöring (allergensäkert)", "Produktionskalender och instruktioner", "Produktionsskärm"],
     "deps": ["Recipe", "Warehouse", "Sales (prognos)", "Maintenance (maskinstatus)"], "estimate": "ca 30–45 dagar",
     "value": "Mindre överproduktion och svinn, bättre leveransförmåga.", "integrations": ["Fortnox order"], "master": "Eget system.", "sensitive": True},
    {"id": "purchasing", "name": "Petterssons Purchasing", "short": "Inköp och leverantörer", "status": "planned", "core": False,
     "purpose": "Leverantörsregister, godkännanden, certifikat, priser, ledtider och orderstopp; inköpskalender med sista beställningsdag; inköpsförslag per leverantör som godkänns innan beställning; inköpsdashboard och kapitalbehov.",
     "features": ["Leverantörer och certifikat med utgångsdatum", "Specifikationer", "Prisutveckling", "Leveransprecision och reklamationer", "Inköpsorder"],
     "deps": ["Warehouse", "Production"], "estimate": "ca 15–25 dagar", "value": "Lägre råvarukostnad, färre brister.",
     "integrations": ["Fortnox leverantörer/leverantörsfakturor"], "master": "Fortnox för leverantörsreskontra; eget system för godkännande och certifikat.", "sensitive": True},
    {"id": "traceability", "name": "Petterssons Traceability", "short": "Spårbarhet och återkallelse", "status": "planned", "core": False,
     "purpose": "Leverantör → inleverans → råvarubatch → receptversion → produktionssats → färdigvarubatch → order → kund. Simulerade och verkliga återkallelser.",
     "features": ["Sök batch framåt och bakåt", "Kundlistor och mängder", "Simulerad återkallelse med tidtagning", "Spärr och externa meddelanden med godkännande"],
     "deps": ["Warehouse", "Production", "Recipe"], "estimate": "ca 15–20 dagar (när batch finns i lager och produktion)",
     "value": "Återkallelse på minuter i stället för timmar; krav vid revision.", "integrations": ["Fortnox order"], "master": "Eget system.", "sensitive": True},
    {"id": "maintenance", "name": "Petterssons Maintenance", "short": "Maskiner och underhåll", "status": "planned", "core": False,
     "purpose": "Maskinregister, serviceintervall, felanmälan, reservdelar, kalibrering och driftstopp – kopplat till produktionsplaneringen.",
     "features": ["Maskinregister och dokument", "Förebyggande underhåll med påminnelser", "Felanmälan från mobil", "Driftstopp och kostnad"],
     "deps": ["Notifieringscenter"], "estimate": "ca 10–15 dagar", "value": "Färre oplanerade stopp.", "integrations": [], "master": "Eget system.", "sensitive": False},
    {"id": "profit", "name": "Petterssons Profit Intelligence", "short": "Bruttovinst, produktkalkyler och lönsamhet", "status": "active", "core": False,
     "purpose": "Identifierar, beräknar och prioriterar förbättringar av bruttovinst och täckningsbidrag. Deterministiska beräkningar; AI förklarar och föreslår.",
     "features": ["Steg 1 (byggt): kalkylerad bruttovinst per artikel och kund ur fakturor + receptkalkyl/lagerpris/Fortnox inköpspris, täckning, prisspridning mellan kunder, kostnad som stigit mer än priset, förbättringslista med uppföljning och verkligt utfall, simulator med tre scenarier, AI-frågor på verifierade siffror, underlagsinventering",
                  "Steg 2: bruttovinst ur bokföringen (redovisningsmässig), bruttovinstbudget och avvikelseanalys (volym/pris/mix/råvara/rabatt)",
                  "Steg 3: kampanjanalys, lönsamhet per kund med frakt och orderhantering, lönsam merförsäljning i ringlistan",
                  "Steg 4 (kräver Production/Warehouse/våg): batch, maskin, övervikt, svinn, kassation, produktionsplan för bästa täckningsbidrag"],
     "deps": ["Sales (fakturor)", "Recipe (receptkalkyl)", "Purchasing", "Production", "Kontrollcenter"], "estimate": "steg 1 klart; steg 2 ca 8–12 dagar efter beslut om bokföringsbehörighet",
     "value": "Högre bruttovinst genom rätt priser, mix och kostnader – med verifierad effekt.", "integrations": ["Fortnox (fakturor, artiklar, prislistor, ev. bokföring)", "Anthropic API"],
     "master": "Beräknar – äger bara förbättringslistan. Ändrar aldrig priser, recept eller planer.", "sensitive": True,
     "api": [r"/api/lonsamhet"], "pages": [r"/admin/lonsamhet", r"/admin/profit"]},
    # ---- egna förslag
    {"id": "label", "name": "Petterssons Label", "short": "Etiketter och märkningskontroll", "status": "planned", "core": False,
     "purpose": "Etiketter skrivs ut direkt från godkänd produkt- och receptdata (ingredienser, allergener i fetstil, näringsvärde, bäst före, batch) – med kontroll av att rätt etikett sitter på rätt produkt.",
     "features": ["Etikettmallar", "Data från PIM/recept – ingen manuell inskrivning", "Batch och datum från produktionssats", "Skanna etikett mot produktionsorder"],
     "deps": ["Product", "Recipe", "Production"], "estimate": "ca 10–15 dagar", "value": "Felmärkning (allergener) är den vanligaste orsaken till återkallelser.",
     "integrations": ["Etikettskrivare"], "master": "Eget system.", "sensitive": False},
    {"id": "academy", "name": "Petterssons Academy", "short": "Personalutbildning och kompetens", "status": "planned", "core": False,
     "purpose": "Kompetensprofiler, utbildningskrav per befattning, digitala utbildningar och kunskapsprov på mobil, interna intyg, kompetensmatris, maskinbehörigheter och revisionsunderlag. AI-genererat material granskas och godkänns innan publicering.",
     "features": ["Personal- och kompetensregister med intyg och giltighet", "Krav per befattning/arbetsuppgift → individuell plan", "Introduktionsprogram för nyanställda", "Utbildningsbibliotek (livsmedelssäkerhet, rengöring, charkuteri, lager, arbetsmiljö)", "Kunskapsprov med frågebank och förklaringar", "Internt intyg (PDF) med unikt nummer och version", "Kompetensmatris med filter, Excel/PDF", "Maskinbehörigheter (teori + praktik)", "Revisionsrapport", "Koppling till regelbevakning och avvikelser"],
     "deps": ["Personalregister (gemensamt)", "Documents (godkända rutiner)", "Notifieringscenter", "Maintenance (maskinregister)", "Compliance (regeländringar)", "Anthropic (utan personuppgifter)"],
     "estimate": "grund (register, krav, matris, intyg) ca 15–20 dagar; kursmotor + prov ca 15–20; AI-generering och assistent ca 10–15",
     "value": "Revisionsklar personaldokumentation, snabbare introduktion, färre avvikelser – och underlag för planering av behörig personal.",
     "integrations": ["Anthropic", "Digital utbildningsplattform (eget utbildningsföretag) – möjlig återanvändning"], "master": "Eget system (personuppgifter, GDPR-styrt).", "sensitive": True},
    {"id": "documents", "name": "Petterssons Documents", "short": "Dokument och versioner", "status": "planned", "core": False,
     "purpose": "Gemensam dokumenthantering: rutiner, instruktioner, certifikat, analysrapporter, manualer – versioner, godkännande och vilken version som gällde vid ett visst datum.",
     "features": ["Versionshantering och godkännande", "Koppling till artikel, råvara, maskin, process", "Gällande version vid datum"],
     "deps": [], "estimate": "ca 8–12 dagar (gemensam grund för Quality, Purchasing, Maintenance)", "value": "Ett ställe för allt revisorn frågar efter.",
     "integrations": [], "master": "Eget system.", "sensitive": True},
]
BY_ID = {m["id"]: m for m in MODULES}


def init(server_module, c):
    global srv
    srv = server_module
    c.executescript("""
    CREATE TABLE IF NOT EXISTS module_state (id TEXT PRIMARY KEY, enabled INTEGER NOT NULL, changed_at TEXT, changed_by TEXT);
    CREATE TABLE IF NOT EXISTS module_log (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, module TEXT, enabled INTEGER, username TEXT);
    """)
    _load(c)


def _load(c=None):
    c = c or srv.db()
    _cache.clear()
    _cache.update({r[0]: bool(r[1]) for r in c.execute("SELECT id, enabled FROM module_state")})


def enabled(mid):
    m = BY_ID.get(mid)
    if not m or m["status"] != "active":
        return False
    return True if m["core"] else _cache.get(mid, True)


def guard(path):
    """Spärrar API och sidor för avstängda moduler (anropas tidigt i server.dispatch)."""
    for m in MODULES:
        if m["core"] or m["status"] != "active" or enabled(m["id"]):
            continue
        for p in m.get("api", []) + m.get("pages", []):
            if re.fullmatch(p, path) or (p.startswith(r"/api") and re.match(p, path)):
                raise srv.ApiError(403, f"Modulen {m['name']} är avstängd av administratören.")


def _view(m):
    return {**{k: v for k, v in m.items() if k not in ("api", "pages")}, "enabled": enabled(m["id"]),
            "toggle": m["status"] == "active" and not m["core"]}


def list_modules(h, u):
    c = srv.db()
    log = [dict(r) for r in c.execute("SELECT at, module, enabled, username FROM module_log ORDER BY id DESC LIMIT 30")]
    h.send_json({"modules": [_view(m) for m in MODULES], "log": log})


def active(h, u):
    h.send_json({"enabled": [m["id"] for m in MODULES if enabled(m["id"])]})


def set_module(h, u, mid):
    m = BY_ID.get(mid)
    if not m:
        raise srv.ApiError(404, "Okänd modul")
    if m["status"] != "active":
        raise srv.ApiError(400, "Modulen är planerad och inte byggd än – den kan inte slås på.")
    if m["core"]:
        raise srv.ApiError(400, "Kärnmodul – kan inte stängas av.")
    on = 1 if h.body().get("enabled") else 0
    with srv.db_lock:
        c = srv.db()
        now = srv.now()
        c.execute("INSERT INTO module_state(id, enabled, changed_at, changed_by) VALUES(?,?,?,?) "
                  "ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled, changed_at=excluded.changed_at, changed_by=excluded.changed_by",
                  (mid, on, now, u["username"]))
        c.execute("INSERT INTO module_log(at, module, enabled, username) VALUES(?,?,?,?)", (now, mid, on, u["username"]))
        c.commit()
        _load(c)
    h.send_json({"ok": True, "module": _view(m)})


ROUTES = [
    ("GET", r"/api/moduler", list_modules, "manage_users"),
    ("GET", r"/api/moduler/aktiva", active, "any"),
    ("PUT", r"/api/moduler/([a-z]+)", set_module, "manage_users"),
]
