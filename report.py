"""
Inventeringsrapport: saldo och värde per datum, samt export till Excel (.xlsx).
Excel-filen skrivs med Pythons standardbibliotek, så inga extra paket behövs.
"""
import io
import re
import zipfile
from datetime import datetime
from xml.sax.saxutils import escape

COUNT_KINDS = ("inventering", "import", "ny artikel")


def _end(d):
    return d + " 23:59:59"


def snapshot(conn, date):
    """Saldo, pris och värde för varje artikel vid slutet av dagen `date` (YYYY-MM-DD)."""
    at = _end(date)
    rows = conn.execute(
        """
        SELECT i.id, i.name, i.usage, i.article_no, i.supplier, i.location, i.unit, i.price AS cur_price, i.needs_price,
               c.id AS cat_id, c.name AS cat, c.sort AS cat_sort,
               (SELECT ch.new_qty FROM changes ch WHERE ch.item_id=i.id AND ch.ts<=?
                  ORDER BY ch.ts DESC, ch.id DESC LIMIT 1) AS qty,
               (SELECT ch.kind FROM changes ch WHERE ch.item_id=i.id AND ch.ts<=?
                  ORDER BY ch.ts DESC, ch.id DESC LIMIT 1) AS last_kind,
               (SELECT MAX(ch.ts) FROM changes ch WHERE ch.item_id=i.id AND ch.ts<=?
                  AND ch.kind IN ('inventering','import','ny artikel')) AS counted,
               (SELECT CASE WHEN ch.kind='import' THEN 'Importerad' ELSE
                       COALESCE(NULLIF(u.display_name,''), u.username, '') END
                  FROM changes ch LEFT JOIN users u ON u.id=ch.user_id
                  WHERE ch.item_id=i.id AND ch.ts<=? AND ch.kind IN ('inventering','import','ny artikel')
                  ORDER BY ch.ts DESC, ch.id DESC LIMIT 1) AS counted_by,
               (SELECT p.price FROM price_history p WHERE p.item_id=i.id AND p.ts<=?
                  ORDER BY p.ts DESC, p.id DESC LIMIT 1) AS price
        FROM items i JOIN categories c ON c.id=i.category_id
        ORDER BY c.sort, c.name, i.name COLLATE NOCASE
        """, (at, at, at, at, at)).fetchall()
    cats = {}
    for r in rows:
        if r["last_kind"] is None or r["last_kind"] == "borttagen" or r["qty"] is None:
            continue  # fanns inte (eller var borttagen) vid datumet
        price = r["price"] if r["price"] is not None else r["cur_price"]
        qty = r["qty"]
        cat = cats.setdefault(r["cat_id"], {"id": r["cat_id"], "name": r["cat"], "sort": r["cat_sort"],
                                            "items": [], "value": 0.0})
        val = round(qty * price, 2)
        cat["items"].append({"id": r["id"], "name": r["name"], "usage": r["usage"], "article_no": r["article_no"],
                             "supplier": r["supplier"], "location": r["location"], "unit": r["unit"],
                             "qty": qty, "price": price, "value": val,
                             "counted": (r["counted"] or "")[:10],
                             "counted_by": r["counted_by"] or "",
                             "missing_price": bool(r["needs_price"]) and not price})
        cat["value"] += qty * price
    out = sorted(cats.values(), key=lambda c: (c["sort"], c["name"]))
    for c in out:
        c["value"] = round(c["value"], 2)
        c["count"] = len(c["items"])
    return out


def deviations(conn, day, threshold=25.0):
    """Artiklar som räknats (inventerats) under `day`, jämförda med varje artikels föregående inventering."""
    rows = conn.execute(
        """
        SELECT ch.item_id, ch.new_qty AS cur, ch.old_qty AS book, ch.ts, i.name, i.unit, i.needs_price,
               c.name AS cat, c.sort AS cat_sort, COALESCE(NULLIF(u.display_name,''), u.username, 'System') AS who,
               (SELECT p.price FROM price_history p WHERE p.item_id=i.id AND p.ts<=?
                  ORDER BY p.ts DESC, p.id DESC LIMIT 1) AS price, i.price AS cur_price,
               (SELECT pc.new_qty FROM changes pc WHERE pc.item_id=i.id AND substr(pc.ts,1,10)<?
                  AND pc.kind IN ('inventering','import','ny artikel') ORDER BY pc.ts DESC, pc.id DESC LIMIT 1) AS prev,
               (SELECT pc.ts FROM changes pc WHERE pc.item_id=i.id AND substr(pc.ts,1,10)<?
                  AND pc.kind IN ('inventering','import','ny artikel') ORDER BY pc.ts DESC, pc.id DESC LIMIT 1) AS prev_ts
        FROM changes ch JOIN items i ON i.id=ch.item_id JOIN categories c ON c.id=i.category_id
        LEFT JOIN users u ON u.id=ch.user_id
        WHERE ch.kind='inventering' AND substr(ch.ts,1,10)=? AND i.active=1
          AND ch.id=(SELECT MAX(c2.id) FROM changes c2 WHERE c2.item_id=ch.item_id
                     AND c2.kind='inventering' AND substr(c2.ts,1,10)=?)
        """, (_end(day), day, day, day, day)).fetchall()
    out = []
    for r in rows:
        price = r["price"] if r["price"] is not None else r["cur_price"]
        prev, cur = r["prev"], r["cur"]
        if prev is None:
            pct, flag = None, False  # ingen tidigare inventering att jämföra med
        elif prev == 0:
            pct, flag = None, cur != 0
        else:
            pct = (cur - prev) / prev * 100
            flag = abs(pct) >= threshold
        diff = None if prev is None else cur - prev
        out.append({"id": r["item_id"], "name": r["name"], "cat": r["cat"], "cat_sort": r["cat_sort"], "unit": r["unit"],
                    "prev": prev, "prev_date": (r["prev_ts"] or "")[:10], "cur": cur, "book": r["book"],
                    "diff": None if diff is None else round(diff, 4), "pct": None if pct is None else round(pct, 1),
                    "price": price, "value_diff": None if diff is None else round(diff * price, 2),
                    "flag": flag, "who": r["who"], "ts": r["ts"][:16]})
    out.sort(key=lambda x: (not x["flag"], -abs(x["value_diff"] or 0), x["name"].lower()))
    return {"date": day, "threshold": threshold, "counted": len(out), "flagged": sum(1 for x in out if x["flag"]),
            "items": out}


def period_changes(conn, frm, to):
    rows = conn.execute(
        """
        SELECT ch.ts, ch.kind, ch.old_qty, ch.new_qty, ch.comment, i.name AS item, i.unit, c.name AS cat,
               COALESCE(NULLIF(u.display_name,''), u.username, 'System') AS who,
               (SELECT p.price FROM price_history p WHERE p.item_id=i.id AND p.ts<=ch.ts
                  ORDER BY p.ts DESC, p.id DESC LIMIT 1) AS price
        FROM changes ch JOIN items i ON i.id=ch.item_id JOIN categories c ON c.id=i.category_id
        LEFT JOIN users u ON u.id=ch.user_id
        WHERE ch.ts>? AND ch.ts<=? AND ch.kind<>'import'
        ORDER BY ch.ts, ch.id
        """, (_end(frm), _end(to))).fetchall()
    out = []
    for r in rows:
        d = None
        if r["kind"] == "borttagen":
            d = -(r["old_qty"] or 0)
        elif r["new_qty"] is not None:
            d = r["new_qty"] - (r["old_qty"] or 0)
        out.append({"ts": r["ts"][:16], "who": r["who"], "cat": r["cat"], "item": r["item"], "kind": r["kind"],
                    "old": r["old_qty"], "new": r["new_qty"], "delta": d, "unit": r["unit"],
                    "price": r["price"] or 0, "value": round((d or 0) * (r["price"] or 0), 2),
                    "comment": r["comment"]})
    return out


def build(conn, date, compare=None, hide_zero=False, threshold=25.0):
    cats = snapshot(conn, date)
    if hide_zero:
        for c in cats:
            c["items"] = [i for i in c["items"] if i["qty"]]
            c["count"] = len(c["items"])
    rep = {"date": date, "compare": compare, "categories": cats,
           "total": round(sum(c["value"] for c in cats), 2),
           "items": sum(c["count"] for c in cats),
           "missing_price": [{"cat": c["name"], "name": i["name"], "qty": i["qty"], "unit": i["unit"]}
                             for c in cats for i in c["items"] if i["missing_price"]]}
    dv = deviations(conn, date, threshold)
    rep["deviations"] = {k: dv[k] for k in ("threshold", "counted", "flagged")}
    rep["deviations"]["items"] = [x for x in dv["items"] if x["flag"]]
    if compare:
        prev = {c["id"]: c for c in snapshot(conn, compare)}
        for c in cats:
            c["value_compare"] = prev.pop(c["id"], {}).get("value", 0.0)
        for c in prev.values():  # kategorier som bara fanns vid jämförelsedatumet
            cats.append({"id": c["id"], "name": c["name"], "sort": c["sort"], "items": [], "count": 0,
                         "value": 0.0, "value_compare": c["value"]})
        rep["total_compare"] = round(sum(c.get("value_compare", 0) for c in cats), 2)
        rep["changes"] = period_changes(conn, compare, date) if compare < date else []
    return rep


# =========================================================================== Excel (.xlsx)
# Stilindex i styles.xml nedan
S_TEXT, S_BOLD, S_TITLE, S_HEAD, S_HEAD_R, S_QTY, S_KR, S_KR_BOLD, S_QTY_BOLD, S_MUTED, S_DATE = range(11)

STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="2"><numFmt numFmtId="164" formatCode="#,##0.###"/><numFmt numFmtId="165" formatCode="#,##0.00"/></numFmts>
<fonts count="4">
 <font><sz val="11"/><name val="Calibri"/></font>
 <font><b/><sz val="11"/><name val="Calibri"/></font>
 <font><b/><sz val="15"/><name val="Calibri"/></font>
 <font><sz val="10"/><color rgb="FF6B716C"/><name val="Calibri"/></font>
</fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>
 <fill><patternFill patternType="solid"><fgColor rgb="FFE4EEE9"/></patternFill></fill></fills>
<borders count="3"><border/>
 <border><bottom style="thin"><color rgb="FF234A3C"/></bottom></border>
 <border><top style="thin"><color rgb="FF234A3C"/></top></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="11">
 <xf xfId="0" numFmtId="0" fontId="0" fillId="0" borderId="0"/>
 <xf xfId="0" numFmtId="0" fontId="1" fillId="0" borderId="0" applyFont="1"/>
 <xf xfId="0" numFmtId="0" fontId="2" fillId="0" borderId="0" applyFont="1"/>
 <xf xfId="0" numFmtId="0" fontId="1" fillId="2" borderId="1" applyFont="1" applyFill="1" applyBorder="1"/>
 <xf xfId="0" numFmtId="0" fontId="1" fillId="2" borderId="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="right"/></xf>
 <xf xfId="0" numFmtId="164" fontId="0" fillId="0" borderId="0" applyNumberFormat="1"/>
 <xf xfId="0" numFmtId="165" fontId="0" fillId="0" borderId="0" applyNumberFormat="1"/>
 <xf xfId="0" numFmtId="165" fontId="1" fillId="0" borderId="2" applyNumberFormat="1" applyFont="1" applyBorder="1"/>
 <xf xfId="0" numFmtId="164" fontId="1" fillId="0" borderId="2" applyNumberFormat="1" applyFont="1" applyBorder="1"/>
 <xf xfId="0" numFmtId="0" fontId="3" fillId="0" borderId="0" applyFont="1"/>
 <xf xfId="0" numFmtId="0" fontId="0" fillId="0" borderId="0"/>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def _col(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


class Sheet:
    def __init__(self, name, widths):
        self.name = re.sub(r"[\[\]:*?/\\]", "-", name)[:31]
        self.widths = widths
        self.rows = []  # list of list[(value, style, formula)]
        self.freeze = None

    def add(self, *cells):
        """Cell: värde, eller (värde, stil) eller (värde, stil, formel)."""
        self.rows.append([c if isinstance(c, tuple) else (c, None) for c in cells])
        return len(self.rows)  # 1-baserat radnummer

    def xml(self):
        out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">']
        if self.freeze:
            out.append(f'<sheetViews><sheetView workbookViewId="0"><pane ySplit="{self.freeze}" '
                       f'topLeftCell="A{self.freeze + 1}" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>')
        out.append("<cols>" + "".join(f'<col min="{i+1}" max="{i+1}" width="{w}" customWidth="1"/>'
                                      for i, w in enumerate(self.widths)) + "</cols><sheetData>")
        for ri, row in enumerate(self.rows, 1):
            out.append(f'<row r="{ri}">')
            for ci, cell in enumerate(row):
                val, style = cell[0], cell[1]
                formula = cell[2] if len(cell) > 2 else None
                ref = f"{_col(ci)}{ri}"
                st = f' s="{style}"' if style else ""
                if formula:
                    v = "" if val is None else f"<v>{val}</v>"
                    out.append(f'<c r="{ref}"{st}><f>{escape(formula)}</f>{v}</c>')
                elif val is None or val == "":
                    if style:
                        out.append(f'<c r="{ref}"{st}/>')
                elif isinstance(val, (int, float)) and not isinstance(val, bool):
                    out.append(f'<c r="{ref}"{st}><v>{val}</v></c>')
                else:
                    out.append(f'<c r="{ref}"{st} t="inlineStr"><is><t xml:space="preserve">{escape(str(val))}</t></is></c>')
            out.append("</row>")
        out.append('</sheetData><pageMargins left="0.5" right="0.5" top="0.6" bottom="0.6" header="0.3" footer="0.3"/>'
                   '<pageSetup orientation="landscape" fitToWidth="1" fitToHeight="0"/></worksheet>')
        return "".join(out)


def write_xlsx(sheets):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                             for i in range(1, len(sheets) + 1)) + "</Types>")
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   '</Relationships>')
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   + "".join(f'<sheet name="{escape(s.name)}" sheetId="{i}" r:id="rId{i}"/>' for i, s in enumerate(sheets, 1))
                   + '</sheets><calcPr calcId="0" fullCalcOnLoad="1"/></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
                             for i in range(1, len(sheets) + 1))
                   + f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                   '</Relationships>')
        z.writestr("xl/styles.xml", STYLES)
        for i, s in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", s.xml())
    return buf.getvalue()


def nf_pct(v):
    return f"{v:g}".replace(".", ",")


def _qref(name):
    return "'" + name.replace("'", "''") + "'"


def to_xlsx(rep, company, made_by):
    cmp_ = rep.get("compare")
    title = f"Inventering {rep['date']}"
    made = f"Utskriven {datetime.now():%Y-%m-%d %H:%M} av {made_by}"
    sheets, totals = [], {}

    summary = Sheet("Sammanställning", [34, 12, 18, 18, 18] if cmp_ else [34, 12, 18])
    sheets.append(summary)

    # En flik per kategori, som i den ursprungliga inventeringsfilen
    used = {"Sammanställning"}
    for c in rep["categories"]:
        name = re.sub(r"[\[\]:*?/\\]", "-", c["name"])[:31]
        base, n = name, 2
        while name in used:
            name = f"{base[:28]} {n}"
            n += 1
        used.add(name)
        sh = Sheet(name, [40, 26, 16, 18, 14, 9, 13, 12, 15, 16, 20])
        sh.add((company or "", S_MUTED))
        sh.add((f"{c['name']} – {title}", S_TITLE))
        sh.add()
        hdr = sh.add(("Produktbeskrivning", S_HEAD), ("Användningsområde", S_HEAD), ("Artikelnummer", S_HEAD),
                     ("Leverantör", S_HEAD), ("Lagerplats", S_HEAD), ("Enhet", S_HEAD), ("Antal", S_HEAD_R),
                     ("Lagerpris", S_HEAD_R), ("Summa", S_HEAD_R), ("Senast inventerad", S_HEAD), ("Inventerad av", S_HEAD))
        sh.freeze = hdr
        first = hdr + 1
        for it in c["items"]:
            r = len(sh.rows) + 1
            sh.add(it["name"], it["usage"], it["article_no"], it["supplier"], it["location"], it["unit"],
                   (it["qty"], S_QTY), (it["price"], S_KR), (it["value"], S_KR, f"G{r}*H{r}"), (it["counted"], S_DATE),
                   it["counted_by"])
        last = len(sh.rows)
        tot = sh.add(("SUMMA", S_BOLD), ("", None), ("", None), ("", None), ("", None), ("", None), ("", None),
                     ("", None), (c["value"], S_KR_BOLD, f"SUM(I{first}:I{last})" if last >= first else "0"))
        totals[c["id"]] = (name, tot)
        sheets.append(sh)

    # Sammanställningen hänvisar med formler till summan i varje flik
    summary.add((company or "", S_MUTED))
    summary.add((f"Sammanställning {title}", S_TITLE))
    summary.add((made, S_MUTED))
    summary.add()
    if cmp_:
        h = summary.add(("Kategori", S_HEAD), ("Artiklar", S_HEAD_R), (f"Värde {rep['date']}", S_HEAD_R),
                        (f"Värde {cmp_}", S_HEAD_R), ("Förändring", S_HEAD_R))
    else:
        h = summary.add(("Kategori", S_HEAD), ("Artiklar", S_HEAD_R), (f"Värde {rep['date']}", S_HEAD_R))
    first = h + 1
    for c in rep["categories"]:
        name, tot = totals[c["id"]]
        r = len(summary.rows) + 1
        cells = [c["name"], (c["count"], S_QTY), (c["value"], S_KR, f"{_qref(name)}!I{tot}")]
        if cmp_:
            cells += [(c.get("value_compare", 0), S_KR), (round(c["value"] - c.get("value_compare", 0), 2), S_KR, f"C{r}-D{r}")]
        summary.add(*cells)
    last = len(summary.rows)
    cells = [("SUMMA", S_BOLD), (rep["items"], S_QTY_BOLD, f"SUM(B{first}:B{last})"),
             (rep["total"], S_KR_BOLD, f"SUM(C{first}:C{last})")]
    if cmp_:
        cells += [(rep["total_compare"], S_KR_BOLD, f"SUM(D{first}:D{last})"),
                  (round(rep["total"] - rep["total_compare"], 2), S_KR_BOLD, f"SUM(E{first}:E{last})")]
    summary.add(*cells)
    summary.add()
    summary.add(("Värdering: antal × pris per artikel enligt registrerat pris vid rapportdatumet.", S_MUTED))
    if rep.get("missing_price"):
        summary.add((f"OBS: {len(rep['missing_price'])} artiklar saknar pris och är värderade till 0 kr: " +
                     ", ".join(m["name"] for m in rep["missing_price"][:15]) +
                     (" …" if len(rep["missing_price"]) > 15 else ""), S_BOLD))
    summary.add()
    summary.add()
    summary.add("Inventerat av:", "", "Attesterat av:")
    summary.add()
    summary.add("______________________________", "", "______________________________")
    summary.add(("Namnförtydligande / datum", S_MUTED), "", ("Namnförtydligande / datum", S_MUTED))

    dv = rep.get("deviations") or {}
    if dv.get("counted"):
        sh = Sheet("Avvikelser", [36, 26, 14, 13, 13, 12, 11, 9, 12, 14, 18])
        sh.add((f"Avvikelser mot föregående inventering – räknat {rep['date']}", S_TITLE))
        sh.add((f"{dv['counted']} artiklar räknades, {dv['flagged']} avviker med minst {nf_pct(dv['threshold'])} % "
                f"(eller från 0) jämfört med respektive artikels föregående inventering.", S_MUTED))
        sh.add()
        h = sh.add(("Artikel", S_HEAD), ("Kategori", S_HEAD), ("Föreg. inventering", S_HEAD), ("Föreg. antal", S_HEAD_R),
                   ("Räknat nu", S_HEAD_R), ("Skillnad", S_HEAD_R), ("Procent", S_HEAD_R), ("Enhet", S_HEAD),
                   ("Lagerpris", S_HEAD_R), ("Värde skillnad", S_HEAD_R), ("Räknat av", S_HEAD))
        sh.freeze = h
        for x in dv["items"]:
            r = len(sh.rows) + 1
            sh.add(x["name"], x["cat"], x["prev_date"], (x["prev"], S_QTY), (x["cur"], S_QTY),
                   (x["diff"], S_QTY, f"E{r}-D{r}"), ("" if x["pct"] is None else f"{x['pct']:+.1f} %".replace(".", ",")),
                   x["unit"], (x["price"], S_KR), (x["value_diff"], S_KR, f"F{r}*I{r}"), x["who"])
        if not dv["items"]:
            sh.add(("Inga artiklar avviker mer än gränsen.", S_MUTED))
        sheets.append(sh)

    if cmp_ and rep.get("changes") is not None:
        ch = Sheet("Ändringar under perioden", [17, 18, 26, 36, 13, 11, 11, 11, 9, 14, 40])
        ch.add((f"Saldoändringar {cmp_} – {rep['date']}", S_TITLE))
        ch.add((f"{len(rep['changes'])} ändringar. Värde = ändring × pris vid ändringstillfället.", S_MUTED))
        ch.add()
        h = ch.add(("Tid", S_HEAD), ("Användare", S_HEAD), ("Kategori", S_HEAD), ("Artikel", S_HEAD), ("Typ", S_HEAD),
                   ("Före", S_HEAD_R), ("Efter", S_HEAD_R), ("Ändring", S_HEAD_R), ("Enhet", S_HEAD),
                   ("Värde", S_HEAD_R), ("Kommentar", S_HEAD))
        ch.freeze = h
        for x in rep["changes"]:
            ch.add(x["ts"], x["who"], x["cat"], x["item"], x["kind"], (x["old"], S_QTY), (x["new"], S_QTY),
                   (x["delta"], S_QTY), x["unit"], (x["value"], S_KR), x["comment"])
        sheets.append(ch)
    return write_xlsx(sheets)
