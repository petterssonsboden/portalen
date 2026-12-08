"""Liten egen PDF-skrivare – bara Pythons standardbibliotek (inga installationer).

Räcker för prislistor och liknande: A4-sidor, text i Helvetica/Helvetica-Bold (å, ä, ö via WinAnsi), tunna linjer och en PNG-bild
(loggan). Mått anges i millimeter från sidans övre vänstra hörn. Ingen radbrytning – den som ritar klipper texten med fit().
"""
import struct
import unicodedata
import zlib

MM = 72 / 25.4
A4 = (210.0, 297.0)
_W = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 + [278, 278, 584, 584, 584, 556, 1015,
      667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611,
      278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500,
      334, 260, 334, 584]
_WB = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 + [333, 333, 584, 584, 584, 611, 975,
       722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611,
       333, 278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500,
       389, 280, 389, 584]


def _cw(ch, bold):
    t = _WB if bold else _W
    o = ord(ch)
    if 32 <= o <= 126:
        return t[o - 32]
    base = unicodedata.normalize("NFD", ch)[0]
    if 32 <= ord(base) <= 126:
        return t[ord(base) - 32]
    return {"–": 556, "—": 1000, "·": 278, "•": 350, "’": 222, "”": 333, "€": 556}.get(ch, 556)


def width(s, size, bold=False):
    """Textens bredd i mm."""
    return sum(_cw(ch, bold) for ch in str(s)) * size / 1000 / MM


def fit(s, max_mm, size, bold=False):
    """Klipper texten med … så att den ryms på max_mm."""
    s = str(s)
    if width(s, size, bold) <= max_mm:
        return s
    while s and width(s + "…", size, bold) > max_mm:
        s = s[:-1]
    return s.rstrip() + "…"


def _png(data):
    """PNG (8 bitar, RGB eller RGBA, ej sammanflätad) -> (bredd, höjd, rgb-bytes, alfa-bytes eller None)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("inte en PNG")
    pos, idat, w = 8, b"", None
    while pos < len(data):
        n, typ = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if typ == b"IHDR":
            w, h, depth, ctype, _, _, inter = struct.unpack(">IIBBBBB", body)
            if depth != 8 or ctype not in (2, 6) or inter:
                raise ValueError("PNG-formatet stöds inte")
        elif typ == b"IDAT":
            idat += body
        pos += 12 + n
    bpp = 4 if ctype == 6 else 3
    raw, stride = zlib.decompress(idat), w * bpp
    out, prev, p = bytearray(), bytearray(stride), 0
    for _ in range(h):
        f = raw[p]
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        if f == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                line[i] = (line[i] + (((line[i - bpp] if i >= bpp else 0) + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                a, b, c = (line[i - bpp] if i >= bpp else 0), prev[i], (prev[i - bpp] if i >= bpp else 0)
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        out += line
        prev = line
    if bpp == 3:
        return w, h, bytes(out), None
    rgb = bytearray(w * h * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = out[0::4], out[1::4], out[2::4]
    return w, h, bytes(rgb), bytes(out[3::4])


class Doc:
    def __init__(self, title="", author="Petterssons Charkuteri"):
        self.title, self.author, self.pages, self.cur, self.images = title, author, [], None, {}

    def page(self):
        self.cur = []
        self.pages.append(self.cur)

    def _y(self, y):
        return (A4[1] - y) * MM

    def text(self, x, y, s, size=10, bold=False, align="l", gray=0.0):
        """Text med baslinjen på y. align: l, r (x = högerkant) eller c (x = mitt)."""
        s = str(s)
        if align != "l":
            x -= width(s, size, bold) / (1 if align == "r" else 2)
        e = s.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
        self.cur.append(b"BT /F%d %.2f Tf %.3f g %.2f %.2f Td (" % (2 if bold else 1, size, gray, x * MM, self._y(y)) + e + b") Tj ET")

    def line(self, x1, y1, x2, y2, w=0.2, gray=0.0):
        self.cur.append(b"%.3f G %.2f w %.2f %.2f m %.2f %.2f l S" % (gray, w * MM, x1 * MM, self._y(y1), x2 * MM, self._y(y2)))

    def image(self, png_bytes, x, y, w, h, key="img"):
        """PNG med övre vänstra hörnet i (x, y). Går bilden inte att läsa hoppas den över (False)."""
        try:
            if key not in self.images:
                self.images[key] = _png(png_bytes)
        except Exception:
            return False
        self.cur.append(b"q %.2f 0 0 %.2f %.2f %.2f cm /%s Do Q" % (w * MM, h * MM, x * MM, self._y(y + h), key.encode()))
        return True

    def render(self):
        objs = []

        def add(b):
            objs.append(b)
            return len(objs)
        cat, pgs = add(b""), add(b"")
        f1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        xo = []
        for key, (w, h, rgb, alpha) in self.images.items():
            sm = b""
            if alpha:
                a = zlib.compress(alpha, 9)
                n = add(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n" % (w, h, len(a)) + a + b"\nendstream")
                sm = b" /SMask %d 0 R" % n
            d = zlib.compress(rgb, 9)
            n = add(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB /BitsPerComponent 8%s /Filter /FlateDecode /Length %d >>\nstream\n" % (w, h, sm, len(d)) + d + b"\nendstream")
            xo.append(b"/%s %d 0 R" % (key.encode(), n))
        res = b"<< /Font << /F1 %d 0 R /F2 %d 0 R >> /XObject << %s >> >>" % (f1, f2, b" ".join(xo))
        kids = []
        for pg in self.pages:
            c = zlib.compress(b"\n".join(pg), 9)
            cn = add(b"<< /Filter /FlateDecode /Length %d >>\nstream\n" % len(c) + c + b"\nendstream")
            kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.2f %.2f] /Resources %s /Contents %d 0 R >>" % (pgs, A4[0] * MM, A4[1] * MM, res, cn)))
        objs[cat - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pgs
        objs[pgs - 1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), b" ".join(b"%d 0 R" % k for k in kids))

        def pstr(s):
            return b"(" + str(s).encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"
        info = add(b"<< /Title " + pstr(self.title) + b" /Author " + pstr(self.author) + b" /Producer (Portalen) >>")
        out, offs = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
        for i, o in enumerate(objs):
            offs.append(len(out))
            out += b"%d 0 obj\n" % (i + 1) + o + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
        out += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, cat, info, xref)
        return bytes(out)
