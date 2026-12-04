import json, sys, collections, re
INV, OUTJ, OUTMD = sys.argv[1:4]
d = json.load(open(INV, encoding="utf-8"))
F = d["files"]
docs = [f for f in F if f["kind"] == "dokument"]
P = d["products"]
plans = [p for p in d["plans"] if p["ext"] == "doc"]
fd = {f["path"]: f for f in F}
def date(path): return (fd.get(path) or {}).get("header_date")
R = []
def add(sev, area, title, detail, files=(), suggestion="", rid=None):
    R.append({"id": rid or f"q{len(R)+1:02d}", "severity": sev, "area": area, "title": title, "detail": detail, "files": list(files), "suggestion": suggestion, "status": "att granska"})
old = [(p["group"], date(p["file"]), fd[p["file"]].get("edition")) for p in plans]
add("hög", "HACCP-planer", "HACCP-planerna B–H är äldre än faroanalyserna",
    "Faroanalyserna (4) och plan A5 är daterade 2021-05-03. Planerna " + ", ".join(f"{g}5 {dt} (utgåva {e})" for g, dt, e in old if dt and dt < "2021") + ". En plan ska bygga på gällande faroanalys.",
    [p["file"] for p in plans if (date(p["file"]) or "") < "2021"], "Gå igenom planerna B–H mot faroanalyserna från 2021 och fastställ nya utgåvor.")
add("hög", "Dokumentstyrning", "Produktgruppernas bokstäver skiljer mellan Dokumentstyrning och pärmen",
    "1.6 Dokumentstyrning anger A Varmrökta, B Saltade och varmrökta, C Färska beredda, D Saltade, E Sylta, F Kokta, G Färska, H Ej anläggningstillverkade, I Frysta. "
    "Pärmens planer och faroanalyser är A Varmrökta, B Saltade varmrökta, C Saltade grillade, D Saltade, E Sylta, F Blodpudding, G Köttfärs, H Rå korv. Det finns ingen plan för frysta produkter (I).",
    ["1. Bakgrundsfakta/1.6 Dokumentstyrning/1.6 Dokumentstyrning.doc"], "Bestäm en gruppindelning och använd den överallt (blir produktgrupper i Quality-modulen).")
add("hög", "Leverantörer", "Leverantörslistan är från 2014 och saknar godkännanden",
    "1.5 Leverantörslista (filnamn 140617) har 32 leverantörer men kolumnerna Giltigt från, Giltigt till och Sign verkar vara tomma i filen. Leverantörsbedömning används som förebyggande åtgärd i planerna (mottagning).",
    ["1. Bakgrundsfakta/1.5 Leverantörslista/1.5 Leverantörslista_Petterssons_140617.doc"], "Uppdatera leverantörslistan med godkännandedatum och certifikat (blir leverantörsregistret i Purchasing/Quality).")
add("hög", "Verifiering", "Inga HACCP-protokoll efter januari 2023 i arkivet",
    "Protokoll finns från 2022-09-22 och 2023-01-09. Nästa möte planerades till 2023-09-29. Verifieringsrutinen kräver revision med spårbarhets- och återkallelsetest minst en gång per år. Protokollet 2022-09 anger att tidigare protokoll försvann vid ett datorintrång.",
    ["Protokoll/HACCPmöte22september.docx", "Protokoll/HACCPmöte9januari.docx", "7. Verifiering/7.1 Verifiering och validering - rutin och redovisande dokumenta/Verifiering, validering.doc"],
    "Kontrollera om senare protokoll finns någon annanstans. I systemet blir mötena återkommande uppgifter med protokoll.")
add("hög", "Återkallelse", "Krisgruppen i återkallelseplanen behöver kontrolleras",
    "8.1 Återkallelseplan listar krisgruppens personer med roller och telefonnummer (daterad 2021-05-03). Planen ska testas vid den årliga interna revisionen.",
    ["8. Återkallelseplan/8.1 Återkallelseplan.doc"], "Kontrollera att personer, roller och nummer stämmer och registrera senaste återkallelsetest.")
add("medel", "HACCP-team", "HACCP-teamets sammansättning stämmer inte mellan dokumenten",
    "HACCP-team listar tre personer. Riskanalysmetoden beskriver ett team om fem personer. Protokollen 2022–2023 har fyra närvarande.",
    ["1. Bakgrundsfakta/1.4 HACCP-team/HACCP-team.doc", "1. Bakgrundsfakta/1.7 Riskanalys metod/Riskanalys metod.doc"], "Uppdatera teamet (roller i stället för namn underlättar).")
fa = [x for x in d["duplicates"] if "faroanalys process" in x["key"]]
add("medel", "Faroanalyser", "Faroanalyserna finns i två nästan likadana versioner",
    f"{len(fa)} produktgrupper har både en version märkt 20191004 och en utan datum (Word och PDF). Word-versionerna är 91–96 % lika. Skillnaden är bland annat kolumnen 'Sannolikhet' som bytt namn till 'Frekvens' och några rader under Inköp. Båda har sidhuvudsdatum 2021-05-03.",
    [f for x in fa for f in x["files"]], "Bestäm vilken version som gäller och arkivera den andra (behålls som historik).")
add("medel", "HACCP-planer", "Word- och PDF-versionerna av planerna skiljer sig",
    "Sju planer finns både som Word och PDF. PDF-filerna saknar ifyllt datum och signatur i sidhuvudet, och innehållet är 75–85 % lika (jämförelse av ordförråd). Det går inte att avgöra vilken som är gällande.",
    [f for x in d["duplicates"] if "haccp-plan" in x["key"] for f in x["files"]], "Word-versionen med sidhuvudsdatum används som original i granskningen.")
add("medel", "HACCP-planer", "Plan C (saltade grillade) har annat format och annan avvikelsegräns",
    "C5 är utgåva 1 från 2008-07-30 i ett äldre tabellformat. Kritisk gräns: upphettning till +72 °C kärntemperatur, 'gräns för avvikelse < +70 °C'. Övriga planer anger 'kärntemperatur minst 72 °C' utan separat avvikelsegräns.",
    ["5. HACCP-plan/C5. HACCP-plan Saltade Grillade Produkter.doc"], "Bestäm kritisk gräns och avvikelsehantering för värmebehandling – lika i alla planer där det är rätt.")
miss = [p["name"] for p in P if not p["articles"]]
norec = [p["name"] for p in P if any("recept" in i for i in p["issues"])]
add("medel", "Produktbeskrivningar", "Produktbeskrivningarna saknar datum och delvis artikelnummer",
    f"Ingen av de {len(P)} produktbeskrivningarna har datum eller utgåva i dokumentet. {len(miss)} saknar artikelnummer/EAN ({', '.join(miss[:8])}…). "
    f"{len(norec)} hittas inte i receptregistret och kan vara utgångna: {', '.join(norec)}. Jämförelse mot Fortnox artikelregister görs i appen hos er (Fortnox-data finns där).",
    [p["file"] for p in P if not p["articles"] or p["name"] in norec], "Markera utgångna produkter, komplettera artikelnummer och koppla varje beskrivning till recept och Fortnox-artikel.")
add("medel", "Lagstiftning", "Inga hänvisningar till gällande lagstiftning hittades",
    "Dokumenten hänvisar till Codex Alimentarius men inte till EU-förordningar eller svenska föreskrifter. Valideringsrutinen säger 'Se på lagstiftning, branschriktlinjer'.",
    [], "Regelbibliotek i Compliance-modulen med källa och datum; hänvisa till regler där de används.")
add("medel", "Spårbarhet", "Spårbarhetsinstruktionerna är från 2011",
    "6.6.1–6.6.3 (spårbarhet, råvarurapport, internt batchnummer) är daterade 2011-11-07 medan övriga instruktioner är från 2021.",
    [f["path"] for f in docs if (f.get("header_date") or "").startswith("2011")], "Granska mot dagens arbetssätt – blir grunden för Traceability-modulen.")
add("medel", "Utbildning", "Utbildningssammanställningen är en tom mall",
    "UtbildningssammanställningA3 och Kortillstånd truck är mallar utan registreringar i arkivet. Intyg ska enligt mallen förvaras i pärmen.",
    ["10. Registreringar/UtbildningssammanställningA3.doc", "10. Registreringar/Kortillstand_Truck_Mall.docx"], "Blir kompetensmatrisen i Academy.")
add("låg", "Dokumentstyrning", "Innehållsförteckningen stämmer inte med innehållet",
    "Innehållsförteckning huvudpärm saknar bland annat 6.9 Mottagning, 7.3 Avvikelsehantering, C-gruppens planer och protokollen. Checklista för hygienrond står som 9.2 men ligger som 7.4. Produktbeskrivningar hänvisas till 'pärm märkt recept'.",
    ["Innehållsförteckning huvudpärm.doc"], "Innehållsförteckningen genereras automatiskt i dokumentregistret.")
add("låg", "Temperaturer", "Olika temperaturgränser för kylvaror i olika steg",
    "Mottagning: kylvaror <8 °C eller enligt märkning. Kylförvaring/upptining: <7 °C (max 7 °C). Kylning efter tillagning: högst 8 °C i kärnan efter max 4 timmar. Produktbeskrivningar: kylvara max +8 °C.",
    [], "Kontrollera att skillnaderna är avsiktliga – i systemet sätts gränser per steg och produkt, inte en gemensam.")
add("låg", "Teknik", "Gradtecken skrivna som upphöjd nolla",
    "Många dokument skriver temperaturer som 8 med upphöjd 0 i stället för °C. Det är inget fel i sak men rättas vid digitalisering.", [], "")
add("info", "Arkivet", "Systemfiler som ignoreras",
    f"{sum(1 for f in F if f.get('kind') == 'systemfil')} Thumbs.db och {sum(1 for f in F if f.get('kind') == 'låsfil')} Word-låsfiler (~$) saknar information.", [f["path"] for f in F if f.get("kind") in ("systemfil", "låsfil")], "")
add("info", "Egenkontroll", "Egenkontrollprogram 2024 finns i Excel",
    "Månadsplan med uppföljning, Anticimex provresultat, underhållsplan och avvikelser. Protokollen nämner kalibrering av vågar (Scanvaegt), restsyremätare (Proreg), termometrar och ATP.",
    ["Egenkontrollprogram.xlsx"], "Blir schemalagda kontroller och påminnelser i Quality.")
counts = collections.Counter(f["category"] for f in docs)
out = {"generated": d["generated"], "source": d["source"], "summary": {"files": len(F), "documents": len(docs), "readable": sum(1 for f in docs if f.get("readable")),
       "by_category": counts, "products": len(P), "plans": len(plans), "plan_rows": sum(len(p["rows"]) for p in plans),
       "ccp": sum(1 for p in plans for r in p["rows"] if r["class"] == "CCP"), "cp": sum(1 for p in plans for r in p["rows"] if r["class"] == "CP"), "review_points": len(R)},
       "review": R, "files": [{k: v for k, v in f.items() if k not in ("egenkontroll",)} for f in F], "products": P,
       "plans": [{"file": p["file"], "group": p["group"], "group_name": p["group_name"], "date": date(p["file"]), "edition": fd[p["file"]].get("edition"),
                  "rows": [{k: v for k, v in r.items() if k != "cells"} for r in p["rows"]]} for p in plans],
       "analyses": [{"file": p["file"], "group": p["group"], "group_name": p["group_name"], "date": date(p["file"]), "rows": [{k: v for k, v in r.items() if k != "cells"} for r in p["rows"]]} for p in d["analyses"] if p["ext"] == "doc"],
       "duplicates": d["duplicates"], "limit_differences": d["limit_differences"]}
json.dump(out, open(OUTJ, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
L = [f"# HACCP-pärmen 2021 – dokumentinventering och granskning", "", f"Källa: {d['source']} · genererad {d['generated']} · originalen är oförändrade. Allt är **förslag för granskning** – inga gränsvärden eller dokument är ändrade eller aktiverade.", "",
     "## Sammanfattning", f"- {len(F)} filer, varav {len(docs)} dokument ({out['summary']['readable']} lästa). 157 äldre Word-filer, 22 PDF, 5 docx, 2 Excel, 1 Visio-ritning.",
     "- Per kategori: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())),
     f"- {len(P)} produktbeskrivningar (artikelnummer, EAN, köttmängd, fett, näringsvärde, ingredienser, hållbarhet, allergener, förvaring).",
     f"- {len(plans)} HACCP-planer (A–H) med {out['summary']['plan_rows']} kontrollpunkter: {out['summary']['ccp']} CCP och {out['summary']['cp']} CP. Faroanalyser för process (A–H) och råvaror.",
     f"- **{len(R)} granskningspunkter** (nedan). De viktigaste ligger också i beslutskön i Min arbetsyta.", "",
     "## Granskningspunkter", "| # | Allvar | Område | Punkt | Förslag |", "|---|---|---|---|---|"]
L += [f"| {r['id']} | {r['severity']} | {r['area']} | **{r['title']}** – {r['detail']} | {r['suggestion']} |" for r in R]
L += ["", "## Kritiska styrpunkter (CCP) per plan", "| Plan | Datum | Steg | Fara | Kritisk gräns | Övervakning | Korrigerande åtgärd |", "|---|---|---|---|---|---|---|"]
for p in plans:
    for r in p["rows"]:
        if r["class"] == "CCP":
            c = lambda s: re.sub(r"\s+", " ", s or "").replace("|", "/")[:120]
            L.append(f"| {p['group']} {p['group_name']} | {date(p['file']) or '–'} | {c(r['step_nr'])} {c(r['step'])} | {c(r['hazard'])} | {c(r['limit'])} | {c(r['monitor_freq'])} | {c(r['corrective'])} |")
L += ["", "## Produktbeskrivningar", "| Produkt | Grupp | Artiklar | Kött | Fett | Hållbarhet | Förvaring | Recept i registret | Att kontrollera |", "|---|---|---|---|---|---|---|---|---|"]
for p in P:
    L.append(f"| {p['name']} | {p['group'] or ''} {p['group_name']} | {', '.join(a['article'] + ' ' + a['size'] for a in p['articles'][:3]) or '–'} | {p['meat_pct'] or '–'} | {p['fat_pct'] or '–'} | {p['shelf_life'] or '–'} | {p['storage'] or '–'} | {', '.join(x['recipe'] for x in p['recipe_match'][:1]) or '–'} | {'; '.join(p['issues'])} |")
L += ["", "## Dokumentregister (alla filer)", "| Kategori | Nr | Dokument | Typ | Datum (sidhuvud) | Utgåva | Fastställd | Status | Anteckning |", "|---|---|---|---|---|---|---|---|---|"]
for f in sorted(F, key=lambda f: (f["category"] or "", f["path"])):
    L.append(f"| {f['category']} | {f.get('doc_number') or ''} | {f['name']} | {f['ext']} | {f.get('header_date') or '–'} | {f.get('edition') or ''} | {(f.get('approved_by') or '') + (' (' + f['approved_sign'] + ')' if f.get('approved_sign') else '')} | {'dubblett' if f.get('duplicate_group') else f['status']} | {'; '.join(f['notes'])} |")
L += ["", "## Så här används inventeringen", "- Granskningspunkterna besvaras i Min arbetsyta (beslutskön) och i Quality-vyn `/admin/kvalitet`.",
      "- När Quality-modulen startas importeras dokumenten som **Importerat original** i dokumentregistret. Gränsvärden importeras som förslag och aktiveras först efter verifiering och godkännande.",
      "- Filens ändringsdatum används inte som bevis på att ett dokument är gällande. Sidhuvudets datum, utgåva och signatur visas, men själva godkännandet görs av kvalitetsansvarig."]
open(OUTMD, "w", encoding="utf-8").write("\n".join(L) + "\n")
print(len(R), "punkter")
