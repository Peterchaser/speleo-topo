"""Fabrique d'archives TopoDroid FICTIVES, dans l'ordre d'écriture de TopoDroid 6.4."""
import math
import struct
import zipfile

V = 604098


def f(x): return struct.pack(">f", x)
def i(x): return struct.pack(">i", x)
def b(x): return struct.pack(">B", x)


def u(s):
    d = s.encode()
    return struct.pack(">H", len(d)) + d


def scene(p): return f(100 + 20 * p[0]) + f(120 - 20 * p[1])


def ligne(nom, pts, ferme=0):
    s = b"L" + u(nom) + u("") + b(ferme) + b(0) + i(1) + i(0) + i(1) + i(0) + i(0) + u("") + i(len(pts))
    for p in pts:
        s += scene(p[:2])
        s += b(1) + scene(p[2]) + scene(p[3]) if len(p) > 2 else b(0)
    return s


def aire(nom, pts):
    s = b"A" + u(nom) + u("") + u("a") + i(1) + b(1) + f(0) + i(1) + i(0) + i(0) + u("") + i(len(pts))
    return s + b"".join(scene(p) + b(0) for p in pts)


def point(nom, p, angle=0, texte=""):
    return b"P" + scene(p) + u(nom) + u("") + f(angle) + i(0) + i(1) + i(0) + u(texte) + u("")


def texte(p, s): return b"T" + scene(p) + f(0) + i(0) + i(1) + i(0) + u(s) + u("")


def photo(p): return b"Y" + scene(p) + f(0) + i(0) + i(1) + i(0) + u("vue") + u("") + i(1) + u("") + i(0)


def station(nom, p): return b"X" + scene(p) + u(nom) + i(1) + i(0) + i(-1)


def tdr(genre, objets, stations=()):
    s = b"V" + i(V) + b"S" + u("croquis") + i(genre) + u("") * 3
    s += b"I" + f(0) * 4 + i(0) + b"N" + i(0) + b"".join(objets) + b"F"
    s += b"D" + f(0) * 5 + u("0") + u("") * 3
    return s + b"".join(station(*x) for x in stations) + b"E"


def archive(chemin, nom, visees, plots, decl=0.0, equipe="Équipe test"):
    """visees : (de, a, longueur, azimut, pente, extension, flag, leg, statut, commentaire)"""
    sql = [f'INSERT into surveys values( 1, "{nom}", "2026.12.28", "{equipe}", {decl:.4f}, "essai, (fictif)", '
           '"0", 0, 0, 90, 0, 0, 604098 );']
    for n, (de, a, l, az, p, ext, flag, leg, st, com) in enumerate(visees):
        sql.append(f'INSERT into shots values( 1, {n + 1}, "{de}", "{a}", {l:.3f}, {az:.2f}, {p:.2f}, 0.00, 0.00, '
                   f'0.00, 0.00, {ext}, {flag}, {leg}, {st}, "{com}", 0, 0, 0, 0.00, "", 0, 0, 0, 0, 0, 0, 0, 0 );')
    for n, (plot, genre, depart, _) in enumerate(plots):
        sql.append(f'INSERT into plots values( 1, {n + 1}, "{plot}", {genre}, 0, "{depart}", "", 0.00, 0.00, 1.00, '
                   '0.00, 0.00, "", "", 0, 0, -1.00, 0.00, 0.00, 0.00 );')
    with zipfile.ZipFile(chemin, "w") as z:
        z.writestr("manifest", "6.4.98\n62\n" + nom + "\n2026.12.28\n")
        z.writestr("survey.sql", "\n".join(sql) + "\n")
        for plot, *_, donnees in plots:
            z.writestr(f"{nom}-{plot}.tdr", donnees)
    return str(chemin)


def grotte(chemin, nom="Demo", depart="0", n=8, decl=0.0, cap=60, auto_stations=True):
    """Galerie sinueuse fictive avec parois, remplissages, annotations et coupe."""
    visees, pos, h, x, y, z, hh = [], [(0, 0, 0)], [0], 0, 0, 0, 0
    for k in range(n):
        az, l, p = (cap + 35 * math.sin(k * 1.3)) % 360, 9 + 3 * math.cos(k), -12 - 8 * math.sin(k * .9)
        visees.append((str(k), str(k + 1), l, az, p, 1, 0, 0, 0, ""))
        visees += [(str(k), "", 2.5, (az + 90) % 360, 0, 1, 0, 0, 0, ""), ("", str(k), 2, (az + 90) % 360, 0, 1, 0, 0, 0, "")]
        q = l * math.cos(math.radians(p))
        x, y, z, hh = (x + q * math.sin(math.radians(az)), y + q * math.cos(math.radians(az)),
                       z + l * math.sin(math.radians(p)), hh + q)
        pos.append((x, y, z))
        h.append(hh)
    g, d = [], []
    for k, (a, c, _) in enumerate(pos):
        p0, p1 = pos[max(0, k - 1)], pos[min(n, k + 1)]
        t = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        nx, ny = -(p1[1] - p0[1]) / t, (p1[0] - p0[0]) / t
        w = 2.2 + math.sin(k * 2)
        g.append((a + nx * w, c + ny * w))
        d.append((a - nx * w, c - ny * w))
    m = lambda k, t=.5: (pos[k][0] + t * (pos[k + 1][0] - pos[k][0]), pos[k][1] + t * (pos[k + 1][1] - pos[k][1]))
    rond = lambda c, r: [(c[0] + r * math.cos(t), c[1] + r * .7 * math.sin(t)) for t in [j * math.pi / 4 for j in range(8)]]
    plan = [ligne("wall", g), ligne("wall", d), ligne("pit", [g[3], d[3]]), ligne("floor-step", [g[6], d[6]]),
            aire("water", rond(m(4), 1.9)), aire("blocks", [g[1], g[2], d[2], d[1]]),
            point("stalagmite", m(0)), point("stalactite", m(0, .7)), point("water-flow", m(5), 75),
            point("air-draught", m(6), 240), point("continuation", (pos[n][0] + 2, pos[n][1])),
            texte((g[3][0] + .6, g[3][1] + .6), "P8"), photo(m(2)), point("u:bidule", m(6, .2))]
    sol = [(a, p[2] - 1.5) for a, p in zip(h, pos)]
    plaf = [(a, p[2] + 2 + math.sin(k * 1.7)) for k, (a, p) in enumerate(zip(h, pos))]
    coupe = [ligne("wall", sol), ligne("wall", plaf), point("stalactite", (h[1], plaf[1][1] - .8))]
    sec = [ligne("wall", rond((0, 0), 2) + [rond((0, 0), 2)[0]], 1), point("debris", (0, -1))]
    st = [(str(k), p[:2]) for k, p in enumerate(pos)] if auto_stations else []
    return archive(chemin, nom, visees, [("1p", 1, depart, tdr(1, plan, st)), ("1s", 2, depart, tdr(2, coupe)),
                                         ("x1", 3, "3", tdr(3, sec))], decl)
