"""Minimal Excel-läsare/skrivare (.xlsx) med bara standardbiblioteket – för export/import utan externa beroenden.

write_xlsx(sheets) -> bytes      sheets = [("Bladnamn", [[cell, ...], ...]), ...]  (första raden = rubriker, fetstil)
read_xlsx(data) -> [[str, ...]]  läser första bladet som text (tal, text, delade strängar, datum som tal)
"""
import io
import re
import zipfile
from xml.sax.saxutils import escape


def _col(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(ref, v, style=0):
    if v is None or v == "":
        return ""
    st = f' s="{style}"' if style else ""
    if isinstance(v, bool):
        return f'<c r="{ref}" t="b"{st}><v>{int(v)}</v></c>'
    if isinstance(v, (int, float)):
        return f'<c r="{ref}"{st}><v>{v}</v></c>'
    txt = escape(str(v)).replace("\n", "&#10;")
    return f'<c r="{ref}" t="inlineStr"{st}><is><t xml:space="preserve">{txt}</t></is></c>'


def write_xlsx(sheets):
    buf = io.BytesIO()
    z = zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED)
    n = len(sheets)
    z.writestr("[Content_Types].xml",
               '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
               '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
               '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
               + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(n))
               + "</Types>")
    z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    z.writestr("xl/workbook.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
               'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
               + "".join(f'<sheet name="{escape(str(name)[:31])}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, (name, _) in enumerate(sheets)) + "</sheets></workbook>")
    z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               + "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>' for i in range(n))
               + f'<Relationship Id="rId{n + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
    z.writestr("xl/styles.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
               '<numFmts count="1"><numFmt numFmtId="164" formatCode="# ##0"/></numFmts>'
               '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
               '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFEEF2F7"/></patternFill></fill></fills>'
               '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
               '<cellXfs count="3"><xf/><xf fontId="1" fillId="2" applyFont="1" applyFill="1"/><xf numFmtId="164" applyNumberFormat="1"/></cellXfs></styleSheet>')
    for i, (name, rows) in enumerate(sheets):
        widths = {}
        for r in rows:
            for j, v in enumerate(r):
                widths[j] = min(60, max(widths.get(j, 8), len(str(v if v is not None else "")) + 2))
        cols = "<cols>" + "".join(f'<col min="{j + 1}" max="{j + 1}" width="{w}" customWidth="1"/>' for j, w in sorted(widths.items())) + "</cols>" if widths else ""
        body = []
        for ri, r in enumerate(rows):
            cells = "".join(_cell(f"{_col(j)}{ri + 1}", v, 1 if ri == 0 else (2 if isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) >= 1000 else 0))
                            for j, v in enumerate(r))
            body.append(f'<row r="{ri + 1}">{cells}</row>')
        z.writestr(f"xl/worksheets/sheet{i + 1}.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
                   + cols + "<sheetData>" + "".join(body) + "</sheetData>"
                   + (f'<autoFilter ref="A1:{_col(max(len(rows[0]) - 1, 0))}{len(rows)}"/>' if rows and rows[0] else "") + "</worksheet>")
    z.close()
    return buf.getvalue()


def read_xlsx(data):
    """Första bladet som lista av rader (text). Klarar delade strängar och inline-strängar."""
    z = zipfile.ZipFile(io.BytesIO(data))
    names = z.namelist()
    shared = []
    if "xl/sharedStrings.xml" in names:
        x = z.read("xl/sharedStrings.xml").decode("utf-8")
        for si in re.findall(r"<si>(.*?)</si>", x, re.S):
            shared.append("".join(re.findall(r"<t[^>]*>(.*?)</t>", si, re.S)))
    sheet = next((n for n in sorted(names) if n.startswith("xl/worksheets/sheet")), None)
    if not sheet:
        return []
    x = z.read(sheet).decode("utf-8")
    unesc = lambda s: s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")
    rows = []
    for rm in re.finditer(r"<row[^>]*>(.*?)</row>", x, re.S):
        row = {}
        for cm in re.finditer(r'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', rm.group(1), re.S):
            col, attrs, inner = cm.group(1), cm.group(2), cm.group(3) or ""
            t = re.search(r't="(\w+)"', attrs)
            t = t.group(1) if t else "n"
            if t == "s":
                v = re.search(r"<v>(.*?)</v>", inner)
                val = shared[int(v.group(1))] if v else ""
            elif t == "inlineStr":
                val = "".join(re.findall(r"<t[^>]*>(.*?)</t>", inner, re.S))
            else:
                v = re.search(r"<v>(.*?)</v>", inner)
                val = v.group(1) if v else ""
                if re.fullmatch(r"-?\d+\.0+", val):
                    val = val.split(".")[0]
            idx = 0
            for ch in col:
                idx = idx * 26 + ord(ch) - 64
            row[idx - 1] = unesc(val)
        if row:
            rows.append([row.get(i, "") for i in range(max(row) + 1)])
    return rows


def read_xlsx_rich(data):
    """Första bladet med formatering: lista av rader, varje cell {"v": text, "fill": färg|None, "font": färg|None,
    "strike": bool, "bold": bool}. Färger anges som 'FFRRGGBB' eller 'theme:N:tint'. Bara standardbiblioteket."""
    z = zipfile.ZipFile(io.BytesIO(data))
    names = z.namelist()
    unesc = lambda s: s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")
    shared = []
    if "xl/sharedStrings.xml" in names:
        x = z.read("xl/sharedStrings.xml").decode("utf-8")
        for si in re.findall(r"<si>(.*?)</si>", x, re.S):
            shared.append(unesc("".join(re.findall(r"<t[^>]*>(.*?)</t>", si, re.S))))

    def color(tag):
        if not tag:
            return None
        m = re.search(r'rgb="([0-9A-Fa-f]{8})"', tag)
        if m:
            return m.group(1).upper()
        m = re.search(r'theme="(\d+)"', tag)
        if m:
            t = re.search(r'tint="([-\d.E]+)"', tag)
            return f"theme:{m.group(1)}:{round(float(t.group(1)), 1) if t else 0}"
        return None
    fonts, fills, xfs = [], [], []
    if "xl/styles.xml" in names:
        st = z.read("xl/styles.xml").decode("utf-8")
        fb = re.search(r"<fonts[^>]*>(.*?)</fonts>", st, re.S)
        for f in re.findall(r"<font>(.*?)</font>|<font/>", fb.group(1) if fb else "", re.S):
            fonts.append({"strike": bool(re.search(r"<strike(?![^>]*val=\"0\")", f)), "bold": bool(re.search(r"<b(?:\s|/|>)", f)),
                          "color": color((re.search(r"<color[^>]*/?>", f) or [None])[0] if re.search(r"<color[^>]*/?>", f) else None)})
        fl = re.search(r"<fills[^>]*>(.*?)</fills>", st, re.S)
        for f in re.findall(r"<fill>(.*?)</fill>|<fill/>", fl.group(1) if fl else "", re.S):
            pt = re.search(r'patternType="(\w+)"', f)
            fg = re.search(r"<fgColor[^>]*/?>", f)
            fills.append(color(fg.group(0)) if pt and pt.group(1) != "none" and fg else None)
        cx = re.search(r"<cellXfs[^>]*>(.*?)</cellXfs>", st, re.S)
        for xf in re.findall(r"<xf\b[^>]*", cx.group(1) if cx else ""):
            fo = re.search(r'fontId="(\d+)"', xf)
            fi = re.search(r'fillId="(\d+)"', xf)
            xfs.append((int(fo.group(1)) if fo else 0, int(fi.group(1)) if fi else 0))
    sheet = next((n for n in sorted(names) if n.startswith("xl/worksheets/sheet")), None)
    if not sheet:
        return []
    x = z.read(sheet).decode("utf-8")
    rows = []
    for rm in re.finditer(r"<row[^>]*?(?:/>|>(.*?)</row>)", x, re.S):
        row = {}
        for cm in re.finditer(r'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', rm.group(1) or "", re.S):
            col, attrs, inner = cm.group(1), cm.group(2), cm.group(3) or ""
            t = re.search(r't="(\w+)"', attrs)
            t = t.group(1) if t else "n"
            if t == "s":
                v = re.search(r"<v>(.*?)</v>", inner)
                val = shared[int(v.group(1))] if v else ""
            elif t == "inlineStr":
                val = unesc("".join(re.findall(r"<t[^>]*>(.*?)</t>", inner, re.S)))
            else:
                v = re.search(r"<v>(.*?)</v>", inner)
                val = unesc(v.group(1)) if v else ""
                if re.fullmatch(r"-?\d+\.0+", val):
                    val = val.split(".")[0]
            s = re.search(r's="(\d+)"', attrs)
            fo, fi = xfs[int(s.group(1))] if s and int(s.group(1)) < len(xfs) else (0, 0)
            font = fonts[fo] if fo < len(fonts) else {}
            idx = 0
            for ch in col:
                idx = idx * 26 + ord(ch) - 64
            row[idx - 1] = {"v": val, "fill": fills[fi] if fi < len(fills) else None, "font": font.get("color"),
                            "strike": font.get("strike", False), "bold": font.get("bold", False)}
        rows.append([row.get(i, {"v": "", "fill": None, "font": None, "strike": False, "bold": False}) for i in range(max(row) + 1)] if row else [])
    return rows
