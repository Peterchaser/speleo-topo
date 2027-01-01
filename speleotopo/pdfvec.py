"""Lecture directe d'un PDF dessiné (Illustrator, AutoCAD...) : tracés, couleurs,
épaisseurs et textes exacts, sans passer par une image.

Repère rendu : points PDF (1/72 pouce), origine en haut à gauche, y vers le bas.
"""
from __future__ import annotations

import ctypes
import math
from dataclasses import dataclass, field

import pypdfium2 as pdfium
import pypdfium2.raw as c

from .vectoriser import Trait, relier

TOLERANCE = .04  # écart maximal des courbes, en points


@dataclass
class Page:
    largeur: float
    hauteur: float
    traits: list = field(default_factory=list)
    segments: int = 0
    images: float = 0.0  # part de la page couverte par des images

    @property
    def dessinee(self) -> bool:
        """Vrai si la page est un dessin, et pas la photo d'un dessin."""
        return self.segments > 150 and self.images < .6


def _produit(a, b):
    """Applique a puis b (matrices PDF a b c d e f)."""
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2],
            a[2] * b[1] + a[3] * b[3], a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


def _point(m, x, y):
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def _matrice(obj):
    m = c.FS_MATRIX()
    return (m.a, m.b, m.c, m.d, m.e, m.f) if c.FPDFPageObj_GetMatrix(obj, m) else (1, 0, 0, 1, 0, 0)


def _couleur(f, obj):
    v = [ctypes.c_uint() for _ in range(4)]
    if not f(obj, *v):
        return (0, 0, 0), 255
    return tuple(x.value for x in v[:3]), v[3].value


def nom_couleur(rvb) -> str:
    """Vide pour les noirs et gris foncés : le style du logiciel s'applique."""
    if max(rvb) - min(rvb) < 40 and max(rvb) < 110:
        return ""
    return "#%02x%02x%02x" % tuple(int(x) for x in rvb)


def _sous_chemins(obj, m):
    """[(points, fermé), ...] ; les courbes deviennent des lignes très fines."""
    res, pts, attente = [], [], []
    x, y = ctypes.c_float(), ctypes.c_float()
    n = c.FPDFPath_CountSegments(obj)

    def clore(ferme):
        nonlocal pts
        if len(pts) > 1:
            if ferme and math.dist(pts[0], pts[-1]) < 1e-3:
                pts.pop()
            res.append((pts, ferme))
        pts = []
    for i in range(n):
        s = c.FPDFPath_GetPathSegment(obj, i)
        c.FPDFPathSegment_GetPoint(s, x, y)
        p, genre = _point(m, x.value, y.value), c.FPDFPathSegment_GetType(s)
        if genre == c.FPDF_SEGMENT_MOVETO:
            clore(False)
            pts = [p]
        elif genre == c.FPDF_SEGMENT_LINETO:
            pts.append(p)
        elif genre == c.FPDF_SEGMENT_BEZIERTO:
            attente.append(p)
            if len(attente) < 3:
                continue
            a, (b, d, e), attente = pts[-1] if pts else attente[0], attente, []
            courbure = max(math.hypot(a[0] - 2 * b[0] + d[0], a[1] - 2 * b[1] + d[1]),
                           math.hypot(b[0] - 2 * d[0] + e[0], b[1] - 2 * d[1] + e[1]))
            k = min(60, max(1, math.ceil(math.sqrt(.75 * courbure / TOLERANCE))))
            for j in range(1, k + 1):
                t = j / k
                u = 1 - t
                pts.append(tuple(u**3 * a[q] + 3 * u * u * t * b[q] + 3 * u * t * t * d[q] + t**3 * e[q]
                                 for q in (0, 1)))
        if c.FPDFPathSegment_GetClose(s):
            depart = pts[0] if pts else None
            clore(True)
            if depart:
                pts = [depart]
    clore(False)
    return res, n


def _dans(p, poly):
    r = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < (x2 - x1) * (p[1] - y1) / (y2 - y1) + x1:
            r = not r
    return r


def _aire(p):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1]))) / 2


def _formes(chemins):
    """Regroupe contours et trous (règle pair-impair)."""
    cs = sorted((p for p, _ in chemins if len(p) > 2), key=_aire, reverse=True)
    niveaux = [sum(_dans(p[0], q) for q in cs[:i]) if len(cs) < 400 else 0 for i, p in enumerate(cs)]
    for i, p in enumerate(cs):
        if niveaux[i] % 2 == 0:
            yield relier(p, [q for j, q in enumerate(cs) if j > i and niveaux[j] == niveaux[i] + 1 and _dans(q[0], p)])


def _parcourir(nombre, prendre, m, page, W, H):
    for i in range(nombre):
        obj = prendre(i)
        if not obj:
            continue
        genre = c.FPDFPageObj_GetType(obj)
        if genre == c.FPDF_PAGEOBJ_FORM:
            m2 = _produit(_matrice(obj), m)
            _parcourir(c.FPDFFormObj_CountObjects(obj), lambda j, o=obj: c.FPDFFormObj_GetObject(o, j), m2, page, W, H)
        elif genre == c.FPDF_PAGEOBJ_IMAGE:
            a = _produit(_matrice(obj), m)
            page.images += abs(a[0] * a[3] - a[1] * a[2]) / (W * H)
        elif genre == c.FPDF_PAGEOBJ_PATH:
            _chemin(obj, _produit(_matrice(obj), m), page, W, H)


def _chemin(obj, m, page, W, H):
    plein, trace = ctypes.c_int(), ctypes.c_int()
    c.FPDFPath_GetDrawMode(obj, plein, trace)
    if not plein.value and not trace.value:
        return  # simple masque de découpe
    chemins, n = _sous_chemins(obj, m)
    chemins = [(p, f) for p, f in chemins if max(x for x, _ in p) >= 0 and min(x for x, _ in p) <= W
               and max(y for _, y in p) >= 0 and min(y for _, y in p) <= H]
    if not chemins:
        return
    page.segments += n
    if plein.value:
        rvb, alpha = _couleur(c.FPDFPageObj_GetFillColor, obj)
        blanc = min(rvb) > 245
        for forme in _formes(chemins) if alpha > 20 else ():
            a = _aire(forme)
            if a > .5 * W * H or (blanc and a > .08 * W * H):
                continue  # fond de page
            page.traits.append(Trait(forme, "masque" if blanc else "aplat", True,
                                     couleur="" if blanc else nom_couleur(rvb)))
    if trace.value:
        rvb, alpha = _couleur(c.FPDFPageObj_GetStrokeColor, obj)
        if alpha <= 20 or min(rvb) > 245:
            return
        w = ctypes.c_float()
        c.FPDFPageObj_GetStrokeWidth(obj, w)
        ep = max(w.value, .1) * math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
        tirets = c.FPDFPageObj_GetDashCount(obj) > 0
        for p, f in chemins:
            page.traits.append(Trait(p, "tirets" if tirets else "trait", f, couleur=nom_couleur(rvb), largeur=ep))


def _chasse(ch) -> float:
    """Largeur ordinaire d'un caractère, pour une taille de 1 : la boîte d'un
    caractère penché ne la donne pas."""
    if ch in "iljtfrI.,:;'|!()[]-1":
        return .5 if ch in "1" else .3
    if ch in "mwMW@%":
        return .85
    return .68 if ch.isupper() else .55


def _textes(page_, vers, W, H):
    """Regroupe les caractères en lignes de texte."""
    tp = page_.get_textpage()
    res, mot = [], None
    o1, o2 = ctypes.c_double(), ctypes.c_double()
    r, v, b, a = (ctypes.c_uint() for _ in range(4))
    bord = [ctypes.c_double() for _ in range(4)]

    def clore():
        nonlocal mot
        if mot and mot["s"].strip():
            s = mot["s"].rstrip()
            s = s[len(s) - len(s.lstrip()):]
            x, y = mot["p"]
            if 0 <= x <= W and 0 <= y <= H:
                h = mot["cap"] or mot["t"] * .7
                res.append(Trait([(x, y)], "texte", texte=s, angle=mot["ang"], hauteur=h, couleur=mot["c"],
                                 etendue=max(mot["fin"], len(s) * h * .5)))
        mot = None
    for i in range(tp.count_chars()):
        u = c.FPDFText_GetUnicode(tp, i)
        ch = chr(u) if u else ""
        if not ch or ch in "\r\n" or not ch.isprintable():
            clore()
            continue
        if ch.isspace():  # une espace devinée par le lecteur n'est pas fiable, surtout en texte penché
            if mot and not c.FPDFText_IsGenerated(tp, i) and not mot["s"].endswith(" "):
                mot["s"] += " "
            continue
        if not c.FPDFText_GetCharOrigin(tp, i, o1, o2):
            continue
        p = vers(o1.value, o2.value)
        m = c.FS_MATRIX()
        c.FPDFText_GetMatrix(tp, i, m)
        q0, q1 = vers(0, 0), vers(m.a, m.b)
        ang = math.degrees(math.atan2(q1[1] - q0[1], q1[0] - q0[0])) if (m.a or m.b) else 0.0
        t = c.FPDFText_GetFontSize(tp, i) * (math.hypot(m.c, m.d) or 1)
        c.FPDFText_GetCharBox(tp, i, *bord)
        larg, haut = bord[1].value - bord[0].value, bord[3].value - bord[2].value
        ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        if mot:
            dx, dy = p[0] - mot["p"][0], p[1] - mot["p"][1]
            le_long, travers = dx * ca + dy * sa, -dx * sa + dy * ca
            if (abs(ang - mot["ang"]) > 2 or abs(t - mot["t"]) > .15 * t or abs(travers) > .3 * t
                    or not -.3 * t < le_long - mot["fin"] < 1.2 * t):
                clore()
        if mot is None:
            c.FPDFText_GetFillColor(tp, i, r, v, b, a)
            mot = {"s": "", "p": p, "ang": ang, "t": t, "cap": 0, "fin": 0.0,
                   "c": nom_couleur((r.value, v.value, b.value))}
            le_long = 0.0
        elif not mot["s"].endswith(" ") and le_long - mot["fin"] > .17 * t:
            mot["s"] += " "
        mot["s"] += ch
        mot["fin"] = le_long + max(larg + .04 * t if abs(ang) < 1 else 0, .95 * _chasse(ch) * t)
        if (ch.isupper() and ch.isascii()) or ch.isdigit():  # pas l'accent de « É »
            mot["cap"] = max(mot["cap"], haut if abs(ang) < 1 else .7 * t)
    clore()
    return res


def _joindre(traits):
    """Recolle les segments livrés un par un mais dessinés bout à bout."""
    cle = lambda p: (round(p[0], 2), round(p[1], 2))
    bouts, sortie = {}, []
    for i, t in enumerate(traits):
        if t.classe in ("trait", "tirets") and not t.ferme:
            for k in (0, -1):
                bouts.setdefault((cle(t.points[k]), t.classe, t.couleur, round(t.largeur, 3)), []).append(i)
    pris = set()
    for i, t in enumerate(traits):
        if i in pris:
            continue
        pris.add(i)
        if t.classe in ("trait", "tirets") and not t.ferme:
            pts = list(t.points)
            for sens in (-1, 0):
                while True:
                    k = (cle(pts[sens]), t.classe, t.couleur, round(t.largeur, 3))
                    l = bouts.get(k, ())
                    suite = [j for j in l if j not in pris]
                    if len(l) != 2 or len(suite) != 1:
                        break
                    q = list(traits[suite[0]].points)
                    pris.add(suite[0])
                    if cle(q[0]) != k[0]:
                        q.reverse()
                    pts = pts + q[1:] if sens else q[:0:-1] + pts
            t.points = pts
            if len(pts) > 3 and cle(pts[0]) == cle(pts[-1]):
                t.points, t.ferme = pts[:-1], True
        sortie.append(t)
    return sortie


def _ouvrir(donnees):
    try:
        return pdfium.PdfDocument(donnees)
    except pdfium.PdfiumError as e:
        raise ValueError("PDF illisible ou protégé par un mot de passe.") from e


def nombre_pages(donnees: bytes) -> int:
    doc = _ouvrir(donnees)
    try:
        return len(doc)
    finally:
        doc.close()


def rendre(donnees: bytes, numero: int, dpi: float, pixels_max: float):
    """Image BGR de la page, à la finesse demandée dans la limite de mémoire."""
    doc = _ouvrir(donnees)
    try:
        pg = doc[numero]
        l, h = pg.get_size()
        k = min(dpi / 72, math.sqrt(pixels_max / max(l * h, 1)))
        return pg.render(scale=k, rev_byteorder=False, prefer_bgrx=False).to_numpy()[:, :, :3].copy(order="C")
    finally:
        doc.close()


def lire(donnees: bytes, numero: int = 0) -> Page:
    doc = _ouvrir(donnees)
    try:
        pg = doc[numero]
        g, b, d, h = pg.get_cropbox()
        rot = pg.get_rotation() % 360
        m = {0: (1, 0, 0, -1, -g, h), 90: (0, 1, 1, 0, -b, -g), 180: (-1, 0, 0, 1, d, -b),
             270: (0, -1, -1, 0, h, d)}[rot]
        W, H = (d - g, h - b) if rot in (0, 180) else (h - b, d - g)
        page = Page(W, H)
        _parcourir(c.FPDFPage_CountObjects(pg), lambda i: c.FPDFPage_GetObject(pg, i), m, page, W, H)
        page.traits = _joindre(page.traits) + _textes(pg, lambda x, y: _point(m, x, y), W, H)
        return page
    finally:
        doc.close()
