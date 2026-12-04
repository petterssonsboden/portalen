"""Inventering av HACCP-pärmen. Läser bara – ändrar inga dokument."""
import sys, os, re, json, zipfile, difflib, csv, datetime, collections
import docx, openpyxl
ZIP, DOCX, TXT, OUT, RECIPES = sys.argv[1:6]
z = zipfile.ZipFile(ZIP)
CAT = {"1": "1. Bakgrundsfakta", "2": "2. Produktbeskrivningar", "3": "3. Flödesscheman", "4": "4. Faroanalyser", "5": "5. HACCP-planer",
       "6": "6. Instruktioner", "7": "7. Verifiering", "8": "8. Återkallelseplan", "9": "9. Övrigt", "10": "10. Registreringar"}
GROUP = {"A": "Varmrökta produkter", "B": "Saltade varmrökta produkter", "C": "Saltade grillade produkter", "D": "Saltade produkter", "E": "Sylta",
         "F": "Blodpudding (leverpastej, pölsa)", "G": "Köttfärs / färska produkter", "H": "Rå korv / ekologisk köttfärs"}
recipes = [r["name"] for r in json.load(open(RECIPES, encoding="utf-8"))["recipes"]]

def norm(s): return re.sub(r"[^a-zåäö0-9 ]", " ", s.lower()).split()

def ptext(par):
    return "".join("°" if r.font.superscript and r.text in ("0", "o", "O") else r.text for r in par.runs) or par.text

def raw_headers(p):
    zz = zipfile.ZipFile(p)
    out = []
    for n in sorted(zz.namelist()):
        if re.match(r"word/header\d*\.xml$", n):
            x = zz.read(n).decode("utf-8", "replace")
            x = re.sub(r"<w:instrText[^>]*>.*?</w:instrText>", " ", x, flags=re.S)
            out.append(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x)).strip())
    return " || ".join(o for o in out if o)

def read_docx(p):
    d = docx.Document(p)
    paras = [ptext(x) for x in d.paragraphs]
    tables = []
    for t in d.tables:
        rows = []
        for r in t.rows:
            cells = []
            for c in r.cells:
                tx = "\n".join(ptext(pp) for pp in c.paragraphs).strip()
                if not cells or cells[-1] != tx:  # sammanslagna celler upprepas av python-docx
                    cells.append(tx)
            rows.append(cells)
        tables.append(rows)
    head = [raw_headers(p)]
    for s in []:
        for part in (s.header, s.first_page_header):
            try:
                head += [x.text for x in part.paragraphs if x.text.strip()]
                for t in part.tables:
                    for r in t.rows:
                        for c in r.cells:
                            if c.text.strip() and c.text.strip() not in head:
                                head.append(c.text.strip())
            except Exception:
                pass
    body = "\n".join(paras) + "\n" + "\n".join(" | ".join(r) for t in tables for r in t)
    return body, tables, head

DATE = re.compile(r"\b(19\d\d|20\d\d)[-./](0?[1-9]|1[0-2])[-./](0?[1-9]|[12]\d|3[01])\b|\b(0?[1-9]|[12]\d|3[01])[-./](0?[1-9]|1[0-2])[-./](\d{2,4})\b|\b(20[0-2]\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\b")
LAW = re.compile(r"(SLVFS\s*\d{4}:\d+|LIVSFS\s*\d{4}:\d+|\(?E[GU]\)?\s*(?:nr\s*)?\d{3,4}/\d{4}|förordning(?:en)?\s*\(?E[GU]\)?[^.\n]{0,40}|livsmedelslag(?:en)?\s*\(?\d{4}:\d+\)?|livsmedelsförordning(?:en)?\s*\(?\d{4}:\d+\)?|Codex Alimentarius|SFS\s*\d{4}:\d+)", re.I)
TEMP = re.compile(r"([<>≤≥]=?|max\.?|min\.?|minst|högst|under|över)?\s*([+-]?\d{1,3}(?:[.,]\d)?)\s*(?:°|º|grader|0C\b|ºC|°C|C\b)", re.I)
FREQ = re.compile(r"(varje (?:leverans|sats|batch|dag|vecka|månad|år|tillfälle|parti|körning|omgång)|dagligen|veckovis|månadsvis|årligen|\d+\s*ggr?/(?:dag|vecka|v|månad|mån|år)|efter (?:dagsanvändning|användning|varje användning)|alltid vid avvikelse|vid behov|en gång per \w+|1 ?gg?r per \w+)", re.I)
MACH = ["Dixie", "Fuji", "Hajek", "Supervac", "Ilpra", "Speedy Pack", "Saltspruta", "Hacken", "Hack", "Rökskåp", "Rökning", "Kokgryta", "Kvarn", "Blandare", "Korvspruta", "Fyller", "Weber", "Krymp", "Vaccen", "Variovac", "Kottlett", "Tumlare", "Sänkvagn", "Hamburgerpress", "Cutter", "Kokskåp", "Slicer", "Etikett", "Våg", "Termometer", "Truck"]

files, texts = [], {}
for info in z.infolist():
    n = info.filename
    if n.endswith("/"):
        continue
    rel = n.split("/", 1)[1] if "/" in n else n
    base = os.path.basename(n)
    stem, ext = os.path.splitext(base)
    ext = ext.lower().lstrip(".")
    top = rel.split("/")[0]
    m = re.match(r"(\d+)\.", top)
    cat = CAT.get(m.group(1)) if m else ({"Protokoll": "Protokoll HACCP-möten", "Pärmsidor": "Pärmsidor"}.get(top) or ("Huvudnivå" if "/" not in rel else top))
    f = {"path": rel, "name": stem, "ext": ext, "size": info.file_size, "zip_date": "%04d-%02d-%02d" % info.date_time[:3], "category": cat,
         "status": "importerat original", "readable": None, "notes": []}
    if base.startswith("~$"):
        f.update(readable=False, kind="låsfil", notes=["Word-låsfil (skräpfil från öppet dokument) – ingen information"])
    elif base.lower() == "thumbs.db":
        f.update(readable=False, kind="systemfil", notes=["Windows miniatyrbildsfil – ingen information"])
    else:
        f["kind"] = "dokument"
    num = re.match(r"^((?:[A-H]\d)|(?:\d+(?:\.\d+){0,3}))[.\s_]", stem + " ")
    if num:
        f["doc_number"] = num.group(1)
    else:
        pm = re.search(r"/([A-H]\d)\.", "/" + rel)
        f["doc_number"] = pm.group(1) if pm else None
    gl = re.search(r"(?:^|/)([A-H])[2-5]\.", "/" + rel)
    f["group"] = gl.group(1) if gl else None
    files.append(f)

def load_text(f):
    stem, ext = f["name"], f["ext"]
    if ext in ("doc", "docx"):
        p = os.path.join(DOCX, stem + ".docx")
        if os.path.exists(p):
            try:
                return read_docx(p)
            except Exception as e:
                return None, None, [f"fel: {e}"]
    if ext == "pdf":
        p = os.path.join(TXT, stem + ".pdf.txt")
        if os.path.exists(p):
            return open(p, encoding="utf-8", errors="replace").read(), None, []
    if ext == "xls":
        p = os.path.join(TXT, stem + ".csv")
        if os.path.exists(p):
            return open(p, encoding="latin-1").read(), None, []
    if ext == "vsd":
        p = os.path.join(TXT, "vsd.txt")
        if os.path.exists(p):
            return open(p, encoding="utf-8", errors="replace").read(), None, []
    if ext == "xlsx":
        wb = openpyxl.load_workbook(z.open([n for n in z.namelist() if n.endswith(f["path"])][0]), data_only=True)
        tabs = []
        out = []
        for ws in wb.worksheets:
            rows = [[("" if c is None else str(c)).strip() for c in r] for r in ws.iter_rows(values_only=True)]
            rows = [r for r in rows if any(r)]
            tabs.append({"sheet": ws.title, "rows": rows})
            out.append(f"## {ws.title}\n" + "\n".join(" | ".join(x for x in r if x) for r in rows))
        return "\n".join(out), tabs, []
    return None, None, []

products, plans, analyses = [], [], []
for f in files:
    if f["kind"] != "dokument":
        continue
    body, tables, head = load_text(f)
    if not body or len(body.strip()) < 15:
        f["readable"] = False
        f["notes"].append("Kunde inte läsas eller är tomt" + (" (Visio-ritning konverterad till PDF – bara text i rutorna)" if f["ext"] == "vsd" else ""))
        if f["ext"] == "vsd" and body:
            f["readable"] = True
        if not body:
            continue
    f["readable"] = True
    texts[f["path"]] = body
    f["chars"] = len(body)
    f["header"] = head[:20] if head else []
    hj = " ".join(head) if head else ""
    allt = hj + "\n" + body
    dates = sorted({m.group(0) for m in DATE.finditer(allt)})
    f["dates_in_text"] = dates[:15]
    for k, pat in (("edition", r"Utg[åa]va\s*(?:nr)?\s*[:\-]?\s*(\d+)"), ("prepared_by", r"Utarbetad av\s*[:\-]?\s*([^\n|]{2,40})"), ("approved_by", r"Fastst[äa]lld av\s*[:\-]?\s*([^\n|]{2,40})"),
                   ("revision", r"Rev(?:ision|iderad)?\.?\s*(?:nr|datum)?\s*[:\-]?\s*([\w\-./ ]{1,20})")):
        m = re.search(pat, allt, re.I)
        if m and m.group(1).strip() and not re.fullmatch(r"(Sign|Datum|Sida.*)", m.group(1).strip(), re.I):
            f[k] = m.group(1).strip()
    hj = " ".join(head) if head else ""
    hm = lambda pat: (re.search(pat, hj, re.I) or [None, None])[1]
    if hj:
        f["header_text"] = hj[:400]
        f["section"] = hm(r"Avsnitt:?\s*([A-Z]?\d+(?:\.\d+)*)")
        f["edition"] = hm(r"Utg[åa]va nr\s*(\d+)") or f.get("edition")
        f["prepared_by"] = (hm(r"Utarbetad av\s*(.+?)\s+Sign") or "").strip() or None
        ap = hm(r"Fastst[äa]lld av\s*(.+?)\s+Sign")
        f["approved_by"] = ap.strip() if ap and not ap.strip().lower().startswith("sign") else None
        sg = hm(r"Sign\s+([A-ZÅÄÖ]{2,3})\s+Datum")
        f["approved_sign"] = sg
        dd = hm(r"Datum\s*((?:19|20)\d\d-\d\d-\d\d)")
        if dd:
            f["header_date"] = dd
    hl = []
    for i, x in enumerate(hl):  # sidhuvudets tabellfält: etikett följs av värdet i nästa cell
        lx = x.lower().strip(": ")
        nxt = hl[i + 1] if i + 1 < len(hl) else ""
        if lx in ("utgåva nr", "utgåva") and nxt[:3].strip().isdigit():
            f["edition"] = nxt.strip()
        if lx == "datum" and DATE.search(nxt):
            f["header_date"] = DATE.search(nxt).group(0)
        if lx == "avsnitt" and nxt:
            f["section"] = nxt
        if lx == "utarbetad av" and nxt and nxt.lower() != "sign":
            f["prepared_by"] = nxt
        if lx == "fastställd av" and nxt and nxt.lower() != "sign":
            f["approved_by"] = nxt
    f["laws"] = sorted({re.sub(r"\s+", " ", m.group(0)).strip() for m in LAW.finditer(allt)})[:20]
    f["temperatures"] = sorted({re.sub(r"\s+", " ", m.group(0)).strip() for m in TEMP.finditer(body) if -40 <= float(m.group(2).replace(",", ".")) <= 125})[:25]
    f["frequencies"] = sorted({m.group(0).lower() for m in FREQ.finditer(body)})[:15]
    f["machines"] = sorted({mm for mm in MACH if re.search(r"\b" + mm.lower(), body.lower())})
    refs = sorted({m.group(0) for m in re.finditer(r"\b(?:[1-9]|10)\.\d{1,2}(?:\.\d{1,2})?\b", body) if m.group(0) != f.get("doc_number")})
    f["refs"] = [r for r in refs if not re.match(r"^\d+\.\d$", r) or r.split(".")[0] in CAT][:20]
    f["corrective"] = [ln.strip()[:200] for ln in body.split("\n") if re.search(r"korrigerande|åtgärd", ln, re.I)][:8]
    # ---- produktbeskrivningar
    if f["category"] == "2. Produktbeskrivningar":
        p = {"file": f["path"], "group": f["group"], "group_name": GROUP.get(f["group"] or "", "Halvfabrikat" if "Halvfabrikat" in f["path"] else ""), "name": f["name"]}
        g = lambda pat: (re.search(pat, body, re.I | re.S) or [None, None])[1]
        p["articles"] = [{"article": a, "size": s.strip(), "ean": e} for a, s, e in re.findall(r"\b(\d{3,6})\s+([\d,.]+ ?(?:g|kg)|lösvikt|hel|halv[^\t\n]*)\s+(\d{13})", body, re.I)]
        p["meat_pct"] = g(r"KÖTTMÄNGD\s*%?\s*:?\s*([\d,.]+\s*%)")
        p["fat_pct"] = g(r"FETTHALT\s*%?\s*:?\s*([\d,.]+\s*%)")
        p["kj"] = g(r"KJ\s*:?\s*(\d+)")
        p["kcal"] = g(r"KCAL\s*:?\s*(\d+)")
        ing = g(r"INGREDIENSER\s*:?\s*(.+?)(?:HÅLLBARHET|ALLERGENER|FÖRVARING|\n\s*\n\s*\n)")
        p["ingredients"] = re.sub(r"\s+", " ", ing).strip(" ,") if ing else None
        p["shelf_life"] = (g(r"HÅLLBARHET[^:]*:\s*([^\n]+)") or "").strip() or None
        p["allergens"] = (g(r"ALLERGENER\s*:?\s*([^\n]+)") or "").strip() or None
        st = (g(r"FÖRVARING\s*:?\s*([^\n]+)") or "").strip()
        p["storage"] = st or None
        p["issues"] = []
        if st and re.search(r"\+?\d0C", st):
            p["issues"].append(f"Förvaringstemperaturen \"{st}\" ser ut att ha tappat gradtecknet (t.ex. +8°C skrivet som +80C) – kontrollera")
        if p["allergens"] in ("-", "", None) and p["ingredients"] and re.search(r"mjölk|\bost\b|ostar|grädde|smör|senap|selleri|vete|råg|korn\b|havre|gluten|ägg|soja|laktos|hasselnöt|valnöt|jordnöt|cashew|pistage|mandel|sesam|lupin|fisk|kräft|räk|blötdjur|sulfit|svaveldioxid|E22[0-8]", p["ingredients"], re.I):
            p["issues"].append("Allergener anges som saknas men ingredienslistan innehåller ett möjligt allergen – kontrollera (allergener ska framhävas)")
        if not p["articles"]:
            p["issues"].append("Inga artikelnummer/EAN hittades i beskrivningen")
        nm = set(norm(p["name"]))
        best = sorted(((difflib.SequenceMatcher(None, p["name"].lower(), r.lower()).ratio() + (0.2 if nm and nm <= set(norm(r)) else 0), r) for r in recipes), reverse=True)[:3]
        p["recipe_match"] = [{"recipe": r, "score": round(s, 2)} for s, r in best if s >= .55]
        if not p["recipe_match"]:
            p["issues"].append("Hittar inget recept med liknande namn i receptregistret – produkten kan vara utgången eller heta annorlunda")
        p["doc_date"] = f.get("header_date")
        p["edition"] = f.get("edition")
        products.append(p)
    # ---- HACCP-planer och faroanalyser (tabeller)
    if f["category"] in ("5. HACCP-planer", "4. Faroanalyser") and tables:
        rows = []
        for t in tables:
            hdr = None
            for r in t:
                low = [c.lower() for c in r]
                if any(("processteg" in c or c.strip() == "steg") for c in low) and any("fara" in c for c in low):
                    hdr = low
                    continue
                if not hdr or len(r) < 4 or not any(r):
                    continue
                def col(*keys):
                    for k in keys:
                        for i, h in enumerate(hdr):
                            if k in h and i < len(r):
                                return r[i]
                    return ""
                rec = {"step_nr": r[0], "step": col("processteg") or r[0], "old_format": not any("processteg" in h for h in hdr), "hazard_nr": col("fara nr"), "hazard": col("hälsofara", "fara(or)", "fara"), "prevent": col("förebygg"),
                       "limit": col("kritiska gräns", "gräns"), "monitor_freq": col("övervakning"), "doc_freq": col("dokumentation"), "corrective": col("korrigerande"),
                       "severity": col("allvarlig"), "freq_score": "", "total": col("total"), "decision": col("besluts"), "ccp": col("ccp/cp", "ccp"), "ansvarig": col("ansvarig")}
                if len([h for h in hdr if h.startswith("frekvens")]) >= 1:
                    idx = [i for i, h in enumerate(hdr) if h.startswith("frekvens")]
                    rec["freq_score"] = r[idx[-1]] if idx and idx[-1] < len(r) else ""
                joined = [c.strip().upper() for c in r]
                first = [c.split()[0] if c.split() else "" for c in joined]
                rec["class"] = "CCP" if any(x in ("CCP", "(CCP)") or c.endswith("(CCP)") for x, c in zip(first, joined)) else ("CP" if any(x in ("CP", "(CP)") or c.endswith("(CP)") for x, c in zip(first, joined)) else ("GF" if "GF" in first else ""))
                rec["cells"] = r
                if rec["hazard"] and rec["hazard"] != rec["step"]:
                    rows.append(rec)
        target = plans if f["category"] == "5. HACCP-planer" else analyses
        target.append({"file": f["path"], "ext": f["ext"], "group": f["group"], "group_name": GROUP.get(f["group"] or "", "Råvaror" if "råvara" in f["name"].lower() else ""), "rows": rows})
    if f["ext"] == "xlsx" and tables:
        f["sheets"] = [{"sheet": t["sheet"], "rows": len(t["rows"]), "first_rows": t["rows"][:6]} for t in tables]
        f["egenkontroll"] = tables

# ---- dubbletter: samma namn som doc och pdf, daterad/odaterad version
by = collections.defaultdict(list)
for f in files:
    if f["kind"] == "dokument":
        by[re.sub(r"\s*\d{8}$", "", f["name"]).strip().lower()].append(f)
dups = []
for k, fs in by.items():
    if len(fs) < 2:
        continue
    pairs = []
    for i in range(len(fs)):
        for j in range(i + 1, len(fs)):
            a, b = texts.get(fs[i]["path"], ""), texts.get(fs[j]["path"], "")
            wa, wb = re.sub(r"\s+", " ", a).split(" "), re.sub(r"\s+", " ", b).split(" ")
            same = fs[i]["ext"] == fs[j]["ext"]
            if a and b and same:
                ratio = difflib.SequenceMatcher(None, wa, wb, autojunk=False).ratio()
            elif a and b:
                sa, sb = set(w.lower() for w in wa if len(w) > 2), set(w.lower() for w in wb if len(w) > 2)
                ratio = len(sa & sb) / max(1, len(sa | sb))
            else:
                ratio = None
            diff = []
            if a and b and same and ratio and ratio < 1:
                la, lb = [x.strip() for x in a.split("\n") if x.strip()], [x.strip() for x in b.split("\n") if x.strip()]
                for op in difflib.unified_diff(la, lb, lineterm="", n=0):
                    if op[:1] in "+-" and not op.startswith(("+++", "---")):
                        diff.append(op[:160])
            pairs.append({"a": fs[i]["path"], "b": fs[j]["path"], "method": "text" if same else "ordmängd (Word mot PDF)", "similarity": round(ratio, 3) if ratio is not None else None,
                          "a_date": fs[i].get("header_date"), "b_date": fs[j].get("header_date"), "diff": diff[:30]})
    dups.append({"key": k, "files": [x["path"] for x in fs], "pairs": pairs})
for d in dups:
    for f in files:
        if f["path"] in d["files"]:
            f["duplicate_group"] = d["key"]

# ---- jämför HACCP-planernas gränser mellan grupper (samma processteg)
lim = collections.defaultdict(dict)
for p in plans:
    if p["ext"] != "doc":
        continue
    for r in p["rows"]:
        key = re.sub(r"\s+", " ", r["step"].lower()).strip()[:40] or r["step_nr"]
        if r["limit"]:
            lim[(key, re.sub(r"\s+", " ", r["hazard"].lower())[:60])][p["group"]] = re.sub(r"\s+", " ", r["limit"])
conflicts = []
for (step, hz), g in lim.items():
    vals = set(g.values())
    if len(vals) > 1 and len(g) > 1:
        conflicts.append({"step": step, "hazard": hz, "limits": g})

json.dump({"generated": datetime.datetime.now().isoformat(timespec="minutes"), "source": os.path.basename(ZIP), "files": files, "products": products,
           "plans": plans, "analyses": analyses, "duplicates": dups, "limit_differences": conflicts}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("filer", len(files), "läsbara", sum(1 for f in files if f.get("readable")), "produkter", len(products), "planrader", sum(len(p["rows"]) for p in plans),
      "faroanalysrader", sum(len(p["rows"]) for p in analyses), "dubblettgrupper", len(dups), "gränsskillnader", len(conflicts))
