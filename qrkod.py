"""Liten QR-kodare utan externa paket (del 116): för att ställa in tvåstegsinloggning genom att skanna med telefonen.
Bytesläge, felkorrigering M, version 1–10 (räcker för upp till 213 byte). Ger en SVG-sträng."""

# version: (ec-kodord per block, [(antal block, datakodord per block), ...])
_EC_M = {1: (10, [(1, 16)]), 2: (16, [(1, 28)]), 3: (26, [(1, 44)]), 4: (18, [(2, 32)]), 5: (24, [(2, 43)]),
         6: (16, [(4, 27)]), 7: (18, [(4, 31)]), 8: (22, [(2, 38), (2, 39)]), 9: (22, [(3, 36), (2, 37)]),
         10: (26, [(4, 43), (1, 44)])}
_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}
_REMAINDER = {1: 0, 2: 7, 3: 7, 4: 7, 5: 7, 6: 7, 7: 0, 8: 0, 9: 0, 10: 0}

# GF(256) med polynom 0x11d
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a, b):
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _rs(data, n):
    gen = [1]
    for i in range(n):
        ng = [0] * (len(gen) + 1)
        for j, g in enumerate(gen):
            ng[j] ^= g
            ng[j + 1] ^= _mul(g, _EXP[i])
        gen = ng
    rem = [0] * n
    for d in data:
        f = d ^ rem[0]
        rem = rem[1:] + [0]
        for j in range(n):
            rem[j] ^= _mul(gen[j + 1], f)
    return rem


def _bch(value, poly, bits):
    v = value << (poly.bit_length() - 1)
    while v.bit_length() >= poly.bit_length():
        v ^= poly << (v.bit_length() - poly.bit_length())
    return (value << (poly.bit_length() - 1)) | v


def _codewords(data, ver):
    ec, groups = _EC_M[ver]
    cap = sum(n * k for n, k in groups)
    bits = [0, 1, 0, 0]
    cc = 8 if ver < 10 else 16
    bits += [(len(data) >> i) & 1 for i in range(cc - 1, -1, -1)]
    for b in data:
        bits += [(b >> i) & 1 for i in range(7, -1, -1)]
    bits += [0] * min(4, cap * 8 - len(bits))
    bits += [0] * (-len(bits) % 8)
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = [0xEC, 0x11]
    while len(words) < cap:
        words.append(pad[(len(words) - len(bits) // 8) % 2])
    blocks, pos = [], 0
    for n, k in groups:
        for _ in range(n):
            blocks.append(words[pos:pos + k])
            pos += k
    eccs = [_rs(b, ec) for b in blocks]
    out = []
    for i in range(max(len(b) for b in blocks)):
        out += [b[i] for b in blocks if i < len(b)]
    for i in range(ec):
        out += [e[i] for e in eccs]
    return out


def _matrix(ver, words, mask):
    size = 17 + 4 * ver
    m = [[None] * size for _ in range(size)]

    def finder(r, c):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                rr, cc = r + dr, c + dc
                if 0 <= rr < size and 0 <= cc < size:
                    on = 0 <= dr <= 6 and 0 <= dc <= 6 and (dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4))
                    m[rr][cc] = on
    finder(0, 0)
    finder(0, size - 7)
    finder(size - 7, 0)
    for i in range(8, size - 8):
        m[6][i] = m[i][6] = i % 2 == 0
    al = _ALIGN[ver]
    last = len(al) - 1
    for i, r in enumerate(al):
        for j, c in enumerate(al):
            if (i, j) in ((0, 0), (0, last), (last, 0)):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    m[r + dr][c + dc] = max(abs(dr), abs(dc)) != 1
    # reservera format- och versionsytor
    for i in range(9):
        if m[8][i] is None:
            m[8][i] = False
        if m[i][8] is None:
            m[i][8] = False
    for i in range(8):
        m[8][size - 1 - i] = False
        m[size - 1 - i][8] = False
    m[size - 8][8] = True   # mörk modul
    if ver >= 7:
        for i in range(6):
            for j in range(3):
                m[i][size - 11 + j] = False
                m[size - 11 + j][i] = False
    func = [[v is not None for v in row] for row in m]
    bits = []
    for w in words:
        bits += [(w >> i) & 1 for i in range(7, -1, -1)]
    bits += [0] * _REMAINDER[ver]
    idx, up, c = 0, True, size - 1
    while c > 0:
        if c == 6:
            c -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for cc in (c, c - 1):
                if not func[r][cc]:
                    b = bits[idx] if idx < len(bits) else 0
                    idx += 1
                    m[r][cc] = bool(b)
        up = not up
        c -= 2
    masks = [lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0, lambda r, c: (r + c) % 3 == 0,
             lambda r, c: (r // 2 + c // 3) % 2 == 0, lambda r, c: (r * c) % 2 + (r * c) % 3 == 0,
             lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0, lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0]
    fn = masks[mask]
    for r in range(size):
        for cc in range(size):
            if not func[r][cc] and fn(r, cc):
                m[r][cc] = not m[r][cc]
    # formatinformation: nivå M = 00
    fmt = _bch((0 << 3) | mask, 0x537, 10) ^ 0x5412
    fb = [(fmt >> i) & 1 for i in range(14, -1, -1)]   # bit 14 först
    pos1 = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8), (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
    pos2 = [(size - 1, 8), (size - 2, 8), (size - 3, 8), (size - 4, 8), (size - 5, 8), (size - 6, 8), (size - 7, 8),
            (8, size - 8), (8, size - 7), (8, size - 6), (8, size - 5), (8, size - 4), (8, size - 3), (8, size - 2), (8, size - 1)]
    for i in range(15):
        for (r, cc) in (pos1[i], pos2[i]):
            m[r][cc] = bool(fb[i])
    if ver >= 7:
        vi = _bch(ver, 0x1F25, 12)
        for i in range(18):
            b = bool((vi >> i) & 1)
            r, cc = i // 3, i % 3 + size - 11
            m[r][cc] = b
            m[cc][r] = b
    return m


def _penalty(m):
    n = len(m)
    p = 0
    for line in m + [list(col) for col in zip(*m)]:
        run, prev = 0, None
        for v in line:
            if v == prev:
                run += 1
            else:
                if run >= 5:
                    p += run - 2
                run, prev = 1, v
        if run >= 5:
            p += run - 2
        s = "".join("1" if v else "0" for v in line)
        p += 40 * (s.count("10111010000") + s.count("00001011101"))
    for r in range(n - 1):
        for c in range(n - 1):
            if m[r][c] == m[r + 1][c] == m[r][c + 1] == m[r + 1][c + 1]:
                p += 3
    dark = sum(v for row in m for v in row)
    p += abs(dark * 20 - n * n * 10) // (n * n) * 10
    return p


def matrix(text):
    data = text.encode("utf-8")
    for ver in range(1, 11):
        ec, groups = _EC_M[ver]
        cap = sum(n * k for n, k in groups)
        if len(data) + (2 if ver < 10 else 3) <= cap:
            break
    else:
        raise ValueError("för lång text för QR-koden")
    words = _codewords(data, ver)
    return min((_matrix(ver, words, k) for k in range(8)), key=_penalty)


def svg(text, scale=6, quiet=4):
    m = matrix(text)
    n = len(m)
    path = "".join(f"M{c + quiet},{r + quiet}h1v1h-1z" for r in range(n) for c in range(n) if m[r][c])
    w = n + 2 * quiet
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {w}" width="{w * scale}" height="{w * scale}" shape-rendering="crispEdges">'
            f'<rect width="{w}" height="{w}" fill="#fff"/><path d="{path}" fill="#000"/></svg>')
