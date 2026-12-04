import json, sys, urllib.request, http.cookiejar, threading

BASE = "http://127.0.0.1:8099"
ADMIN_PW = sys.argv[1]


def client():
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

    def call(method, path, body=None, hdr=True):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(BASE + path, data=data, method=method)
        if data:
            req.add_header("Content-Type", "application/json")
        if hdr:
            req.add_header("X-Requested-With", "lagerapp")
        try:
            r = op.open(req)
            raw = r.read()
            return r.status, (json.loads(raw) if r.headers.get_content_type() == "application/json" else raw)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")
    return call


ok = lambda cond, msg: print(("PASS " if cond else "FAIL ") + msg) or (cond or sys.exit(1))

a = client()
ok(a("GET", "/api/items")[0] == 401, "ej inloggad -> 401")
ok(a("POST", "/api/login", {"username": "admin", "password": "fel"})[0] == 401, "fel lösen -> 401")
s, me = a("POST", "/api/login", {"username": "admin", "password": ADMIN_PW})
ok(s == 200 and me["must_change"], "admin login, måste byta")
ok(a("GET", "/api/items")[0] == 403, "blockerad tills lösen bytt")
ok(a("POST", "/api/me/password", {"old": ADMIN_PW, "new": "kort"})[0] == 400, "för kort lösen")
ok(a("POST", "/api/me/password", {"old": ADMIN_PW, "new": "Admin12345"})[0] == 200, "byte lösen")
ok(a("POST", "/api/me/password", {"old": "x", "new": "y"}, hdr=False)[0] == 403, "csrf-header krävs")
s, cats = a("GET", "/api/categories")
ok(s == 200 and len(cats) == 10 and sum(c["count"] for c in cats) == 560, f"10 kategorier, 560 artiklar")
ok(abs(sum(c["value"] for c in cats) - 4820411.54) < 1, "totalt värde stämmer")
s, items = a("GET", "/api/items?q=gammeldags%20falu")
ok(s == 200 and len(items) >= 3 and "price" in items[0], f"sök gav {len(items)} träffar, admin ser pris")

# användare
ok(a("POST", "/api/users", {"username": "lager1", "display_name": "Lisa Lager", "role": "user", "password": "start1234"})[0] == 201, "skapa användare")
ok(a("POST", "/api/users", {"username": "lager1", "role": "user", "password": "start1234"})[0] == 400, "dubblett nekas")
u = client()
u("POST", "/api/login", {"username": "lager1", "password": "start1234"})
u("POST", "/api/me/password", {"old": "start1234", "new": "Lisa12345"})
s, uitems = u("GET", "/api/items?category=%d" % cats[4]["id"])
ok(s == 200 and "price" not in uitems[0], "användare ser inte pris")
ok("value" not in u("GET", "/api/categories")[1][0], "användare ser inte värde")
ok(u("GET", "/api/users")[0] == 403, "användare nekas adminlista")
s_, r_ = u("POST", "/api/items", {"name": "x", "category_id": 1, "price": 5}); ok(s_ == 201 and "price" not in r_, "användare kan skapa artikel utan pris")

it = uitems[0]
q0 = it["quantity"]
s, r = u("POST", f"/api/items/{it['id']}/adjust", {"mode": "delta", "value": -2, "comment": "till produktion"})
ok(s == 200 and abs(r["quantity"] - (q0 - 2)) < 1e-9, f"uttag 2: {q0} -> {r['quantity']}")
ok(u("POST", f"/api/items/{it['id']}/adjust", {"mode": "delta", "value": -1e9})[0] == 400, "negativt saldo nekas")
s, r = u("POST", f"/api/items/{it['id']}/adjust", {"mode": "set", "value": "12,5"})
ok(s == 200 and r["quantity"] == 12.5, "inventera med decimalkomma")

# samtidiga uttag
errs = []
def take():
    c = client(); c("POST", "/api/login", {"username": "lager1", "password": "Lisa12345"})
    for _ in range(5):
        st, _r = c("POST", f"/api/items/{it['id']}/adjust", {"mode": "delta", "value": -0.5})
        if st != 200: errs.append(st)
ts = [threading.Thread(target=take) for _ in range(4)]
[t.start() for t in ts]; [t.join() for t in ts]
cur = [x for x in u("GET", "/api/items")[1] if x["id"] == it["id"]][0]["quantity"]
ok(cur == 2.5 and not errs, f"20 samtidiga uttag à 0,5 från 12,5 ger 2,5 (fick {cur})")

s, h = u("GET", f"/api/items/{it['id']}/history")
ok(s == 200 and h[0]["who"] == "Lisa Lager", f"historik {len(h)} rader, rätt användare")

# admin artikel-CRUD
s, ni = a("POST", "/api/items", {"name": "Testartikel", "category_id": cats[0]["id"], "unit": "st", "price": "2,5", "quantity": 10, "min_qty": 12})
ok(s == 201 and ni["price"] == 2.5, "skapa artikel")
ok(a("GET", "/api/categories")[1][0]["low"] >= 1, "beställningspunkt flaggas")
s, ni2 = a("PUT", f"/api/items/{ni['id']}", {"supplier": "Caneb", "quantity": 999})
ok(s == 200 and ni2["supplier"] == "Caneb" and ni2["quantity"] == 10, "redigera, saldo kan ej sättas via PUT")
ok(a("DELETE", f"/api/items/{ni['id']}")[0] == 200, "ta bort artikel")
ok(a("DELETE", f"/api/categories/{cats[0]['id']}")[0] == 400, "kan ej ta bort kategori med artiklar")
s, log = a("GET", "/api/log")
ok(s == 200 and len(log) >= 24, f"logg {len(log)} rader")
s, csvb = a("GET", "/api/export.csv")
txt = csvb.decode("utf-8-sig")
ok(s == 200 and txt.count("\n") == 562 and ";" in txt, "CSV-export 561 rader + rubrik")
s, bk = a("GET", "/api/backup")
ok(s == 200 and bk[:15] == b"SQLite format 3", "backup")
# skydd: sista admin
admin_id = [x for x in a("GET", "/api/users")[1] if x["username"] == "admin"][0]["id"]
ok(a("PUT", f"/api/users/{admin_id}", {"role": "user"})[0] == 400, "sista admin kan ej degraderas")
# stänga av användare loggar ut
lid = [x for x in a("GET", "/api/users")[1] if x["username"] == "lager1"][0]["id"]
a("PUT", f"/api/users/{lid}", {"active": False})
ok(u("GET", "/api/items")[0] == 401, "avstängd användare utloggad")
a("PUT", f"/api/users/{lid}", {"active": True})
print("ALLT OK")
