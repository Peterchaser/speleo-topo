"""Rendu vectoriel, commun à l'écran et au PDF. Unité du peintre : le mm papier."""
from __future__ import annotations

import math
import random
import re
from dataclasses import replace
from functools import lru_cache

import numpy as np
import shapely
import shapely.affinity
from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QImage, QPageLayout, QPageSize, QPainter,
                           QPainterPath, QPdfWriter, QPen, QPolygonF, QTransform)

from . import __version__
from .modele import COUPE, ECHELLE_TAILLES, Element, Planche, Projet, Vue, est_plan, sur_courbe
from .remplissage import PAROIS, limiter
from .symboles import AIRES, BLEU, COULEURS_TD, INVERSES, LIGNES, NOIR, POINTS, ROUGE, SANS_LEGENDE, TABLES

FORMATS = {"A4": (210, 297), "A3": (297, 420), "A2": (420, 594), "A1": (594, 841), "A0": (841, 1189)}
ECHELLES = (50, 100, 200, 250, 500, 750, 1000, 1500, 2000, 2500, 3000, 4000, 5000, 7500, 10000, 15000,
            20000, 25000, 50000)
MARGE, LARGE_CARTOUCHE, HAUT_CARTOUCHE = 10.0, 130.0, 24.0
POLICE = "Arial"


# --- mise en page -----------------------------------------------------------
def taille_feuille(pl: Planche):
    l, h = FORMATS[pl.format]
    return (h, l) if pl.paysage else (l, h)


def zone_dessin(pl: Planche) -> QRectF:
    l, h = taille_feuille(pl)
    return QRectF(MARGE + 8, MARGE + 8, l - 2 * MARGE - 16, h - 2 * MARGE - 16 - HAUT_CARTOUCHE)


def choisir_page(largeur_m, hauteur_m, format_=None, echelle=None, reserve=14.0):
    """Le plus petit format pour une échelle donnée, ou la plus grande échelle
    pour un format donné. Renvoie (format, paysage, échelle)."""
    paysages = (True, False) if largeur_m >= hauteur_m else (False, True)
    if not format_ and not echelle:
        format_ = "A3"
    echelles = [e for e in ECHELLES + (100000, 200000, 500000) if not echelle or e > echelle]
    for e in ([echelle] if echelle else []) + echelles:
        for f in [format_] if format_ else FORMATS:
            for paysage in paysages:
                z = zone_dessin(Planche("", "", f, paysage))
                if largeur_m * 1000 / e <= z.width() and hauteur_m * 1000 / e <= z.height() - reserve:
                    return f, paysage, e
    return format_ or "A0", paysages[0], 1000000


def emprise(projet: Projet, cadre: str, azimut=0.0, dessin=True):
    """(xmin, ymin, xmax, ymax) en mètres, ou None."""
    pos = projet.reseau.projection(azimut) if cadre == "projection" else projet.reseau.positions(cadre)
    xs, ys = [p[0] for p in pos.values()], [p[1] for p in pos.values()]
    if dessin:
        for e in projet.elements:
            if e.cadre == cadre:
                xs.extend(p[0] for p in e.points)
                ys.extend(p[1] for p in e.points)
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


# --- outils de tracé ----------------------------------------------------------
_JETON = re.compile(r"([MLCZO])([^MLCZO]*)")


@lru_cache(maxsize=None)
def trace(s: str) -> QPainterPath:
    p = QPainterPath()
    for c, args in _JETON.findall(s):
        n = [float(x) for x in args.replace(",", " ").split()]
        if c == "M":
            p.moveTo(*n)
        elif c == "L":
            p.lineTo(*n)
        elif c == "C":
            p.cubicTo(*n)
        elif c == "O":
            p.addEllipse(QPointF(n[0], n[1]), n[2], n[2])
        else:
            p.closeSubpath()
    return p


def chemin(points, ferme=False, lisse=False) -> QPainterPath:
    p = QPainterPath()
    if not points:
        return p
    if lisse and len(points) > 2:  # Catmull-Rom
        n = len(points)
        p.moveTo(*points[0])
        for i in range(n if ferme else n - 1):
            p0 = points[i - 1] if i or ferme else points[0]
            p1, p2 = points[i], points[(i + 1) % n]
            p3 = points[(i + 2) % n] if ferme or i + 2 < n else p2
            d = math.dist(p1, p2)
            a, b = math.dist(p0, p1) + d, math.dist(p2, p3) + d
            a, b = (d / (3 * a) if a else 0), (d / (3 * b) if b else 0)
            p.cubicTo(p1[0] + (p2[0] - p0[0]) * a, p1[1] + (p2[1] - p0[1]) * a,
                      p2[0] - (p3[0] - p1[0]) * b, p2[1] - (p3[1] - p1[1]) * b, *p2)
    else:
        p.addPolygon(QPolygonF([QPointF(*a) for a in points]))
    if ferme:
        p.closeSubpath()
    return p


class Repere:
    """Conversion monde (m, y vers le haut) -> papier (mm, y vers le bas)."""

    def __init__(self, centre, echelle, milieu=(0.0, 0.0)):
        self.k = 1000.0 / echelle
        self.cx, self.cy = centre
        self.mx, self.my = milieu

    def mm(self, p):
        return self.mx + (p[0] - self.cx) * self.k, self.my - (p[1] - self.cy) * self.k

    def monde(self, p):
        return self.cx + (p[0] - self.mx) / self.k, self.cy - (p[1] - self.my) / self.k


class Peintre:
    """Enveloppe QPainter : épaisseurs et textes en mm, minimum lisible à l'écran."""

    def __init__(self, qp: QPainter, mini=0.0, topodroid=False):
        self.qp, self.mini, self.topodroid = qp, mini, topodroid
        self.force = None
        self.styles = {}
        self.finesse = 1.0  # traits amincis aux petites échelles

    def couleur(self, c):
        if not self.topodroid:
            return QColor(c)
        if c in ("white", "#e8f1f9", "#c9c9c9"):
            return QColor(INVERSES[c])
        return QColor(self.force or INVERSES.get(c, c))

    def stylo(self, couleur=NOIR, ep=0.2, style="plein"):
        ep = max(ep * self.finesse, self.mini)
        pen = QPen(self.couleur(couleur), ep, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        if style != "plein":
            pen.setCapStyle(Qt.FlatCap)
            m = {"tirets": (1.6, .9), "tirets courts": (1.0, .6)}.get(style, (.35, .6))
            pen.setDashPattern([m[0] / ep, m[1] / ep])
        return pen

    def tracer(self, path, couleur=NOIR, ep=0.2, style="plein", fond=None):
        self.qp.setPen(self.stylo(couleur, ep, style) if ep else Qt.NoPen)
        self.qp.setBrush(QBrush(self.couleur(fond)) if fond else Qt.NoBrush)
        self.qp.drawPath(path)

    def rect(self, r, couleur=NOIR, ep=0.2, fond=None, style="plein"):
        p = QPainterPath()
        p.addRect(r)
        self.tracer(p, couleur, ep, style, fond)

    def texte(self, x, y, s, h=2.5, couleur=NOIR, gras=False, angle=0.0, ancre="g", halo=False):
        """Texte en contours vectoriels ; (x, y) = ligne de base. Renvoie la largeur en mm."""
        lignes = s.split("\n")
        f = _police(gras)
        fm = QFontMetricsF(f)
        k = h / 72.0  # police de référence : capitales ~72 unités
        larg = max(fm.horizontalAdvance(l) for l in lignes) * k
        self.qp.save()
        self.qp.translate(x, y)
        self.qp.rotate(angle)
        self.qp.scale(k, k)
        p = QPainterPath()
        for i, l in enumerate(lignes):
            w = fm.horizontalAdvance(l)
            p.addText(QPointF({"g": 0, "c": -w / 2, "d": -w}[ancre], i * 135), f, l)
        if halo:
            self.qp.strokePath(p, QPen(self.couleur("white"), 30, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        self.qp.fillPath(p, self.couleur(couleur))
        self.qp.restore()
        return larg

    def symbole(self, x, y, code, angle=0.0, taille=1.0):
        t = QTransform().translate(x, y).rotate(angle).scale(taille, taille)
        for s, couleur, rempli in POINTS.get(code, POINTS["autre"])[1]:
            self.tracer(t.map(trace(s)), couleur, 0 if rempli else .18, fond=couleur if rempli else None)

    def fleche(self, a, b, couleur=NOIR, ep=.18, long=2.2):
        ang = math.atan2(b[1] - a[1], b[0] - a[0])
        p = QPainterPath(QPointF(*a))
        p.lineTo(*b)
        self.tracer(p, couleur, ep)
        t = QPainterPath(QPointF(*b))
        for s in (.3, -.3):
            t.lineTo(b[0] - long * math.cos(ang + s), b[1] - long * math.sin(ang + s))
        t.closeSubpath()
        self.tracer(t, couleur, 0, fond=couleur)


@lru_cache(maxsize=2)
def _police(gras):
    f = QFont(POLICE)
    f.setStyleHint(QFont.SansSerif)
    f.setPixelSize(100)
    f.setBold(gras)
    return f


def _points_sur(pts, pas, ferme=False):
    """(x, y, angle) tous les `pas` mm le long d'une polyligne."""
    if ferme:
        pts = list(pts) + [pts[0]]
    reste = pas / 2
    for a, b in zip(pts, pts[1:]):
        d = math.dist(a, b)
        if d < 1e-9:
            continue
        ang = math.atan2(b[1] - a[1], b[0] - a[0])
        while reste <= d:
            yield a[0] + (b[0] - a[0]) * reste / d, a[1] + (b[1] - a[1]) * reste / d, ang
            reste += pas
        reste -= d


def epaisseur_ligne(e: Element, styles, k=0.0) -> float:
    """mm sur le papier : réglage de la ligne, puis de son type, puis épaisseur
    relevée sur le plan d'origine. 0 : épaisseur ordinaire du type."""
    return e.epaisseur or styles.get(e.type, 0.0) or (min(max(e.trait * k, .09), 2.0) if e.trait and k else 0.0)


def _ligne(pt: Peintre, e: Element, path, mm, k=0.0):
    """`k` : mm par mètre, pour les traits dont l'épaisseur vient d'un plan."""
    _, couleur, ep, style, ornement = LIGNES.get(e.type, LIGNES["autre"])
    couleur = e.couleur or couleur
    ep = epaisseur_ligne(e, pt.styles, k) or ep * pt.finesse
    ep /= pt.finesse
    pt.tracer(path, couleur, ep, style)
    if not ornement:
        return
    sens = -1 if e.inverse else 1
    if ornement.startswith("s:"):  # symbole répété le long de la paroi
        for x, y, a in _points_sur(mm, 4.5, e.ferme):
            pt.symbole(x, y, ornement[2:], math.degrees(a), .5)
        return
    if ornement == "bout":
        a, b = (mm[1], mm[0]) if e.inverse else (mm[-2], mm[-1])
        pt.fleche(a, b, couleur, ep)
        return
    p = QPainterPath()
    if ornement == "fleche":
        for x, y, a in _points_sur(mm, 14, e.ferme):
            a += math.pi if e.inverse else 0
            p.moveTo(x + 1.1 * math.cos(a), y + 1.1 * math.sin(a))
            for s in (2.5, -2.5):
                p.lineTo(x + 1.1 * math.cos(a + s), y + 1.1 * math.sin(a + s))
            p.closeSubpath()
        pt.tracer(p, couleur, 0, fond=couleur)
        return
    # y vers le bas : la gauche du tracé est à angle - 90°
    pas, h = {"dents": (1.1, .9), "triangles": (3, 2), "festons": (1.6, .8)}[ornement]
    for x, y, a in _points_sur(mm, pas, e.ferme):
        n = a - sens * math.pi / 2
        bout = (x + h * math.cos(n), y + h * math.sin(n))
        if ornement == "dents":
            p.moveTo(x, y)
            p.lineTo(*bout)
        else:
            dx, dy = pas / 2.4 * math.cos(a), pas / 2.4 * math.sin(a)
            p.moveTo(x - dx, y - dy)
            if ornement == "festons":
                p.quadTo(QPointF(*bout), QPointF(x + dx, y + dy))
            else:
                p.lineTo(*bout)
                p.lineTo(x + dx, y + dy)
    pt.tracer(p, couleur, .15)


def _aire(pt: Peintre, e: Element, path, clip: QRectF, geo=None, f=1.0):
    """`f` : agrandissement des motifs, qui suivent le dessin. `geo` : la même forme que `path`, en shapely, quand elle est déjà connue."""
    _, couleur, motif = AIRES.get(e.type, AIRES["autre"])
    couleur = e.couleur or couleur
    b = path.boundingRect()
    vis = b.intersected(clip)
    if vis.isEmpty():
        return
    if motif == "noir":
        pt.tracer(path, couleur, 0, fond=couleur)
        return
    if motif == "plein":
        pt.tracer(path, NOIR, .2, fond="#c9c9c9")
        return
    qp = pt.qp
    if motif in ("hachures", "croise"):
        qp.save()
        qp.setClipPath(path, Qt.IntersectClip)
        pt.tracer(path, couleur, 0, fond="#e8f1f9")
        p = QPainterPath()
        pas = 1.2 * max(e.taille * f, .5)
        # grille absolue (par rapport à l'aire) : stable quand on se déplace
        y = b.top() + math.floor((vis.top() - b.top()) / pas) * pas
        while y < vis.bottom():
            p.moveTo(vis.left(), y)
            p.lineTo(vis.right(), y)
            y += pas
        if motif == "croise":
            x = b.left() + math.floor((vis.left() - b.left()) / pas) * pas
            while x < vis.right():
                p.moveTo(x, vis.top())
                p.lineTo(x, vis.bottom())
                x += pas
        pt.tracer(p, couleur, .1 * min(1.0, pas / 1.2))
        qp.restore()
        pt.tracer(path, couleur, .15)
        return
    _semer(pt, e, geo if geo is not None else _forme(path), motif, couleur, b, vis, f)


LISIBLE = .35  # un symbole n'est jamais réduit davantage sur le papier

# motif : (pas de la grille, rayon du symbole, tailles essayées du plus grand au plus petit), en mm
_SEMIS = {"eboulis": (3.2, 1.75, (.9, .65, .45)), "galets": (2.0, .62, (1.25, .9, .6, .4)),
          "sable": (1.35, .13, (1.0,)), "argile": (3.2, 1.4, (1.0, .65)), "coulee": (3.2, 1.6, (1.0, .65)),
          "neige": (3.0, 1.15, (1.0, .6)), "glace": (3.0, 1.2, (1.0, .6))}


def _semer(pt: Peintre, e: Element, geo, motif, couleur, b: QRectF, vis: QRectF, f=1.0):
    """Répand les symboles d'un remplissage. Chacun tient en entier dans la
    forme : près d'une paroi il est plus petit, ou absent."""
    if geo.is_empty:
        return
    pas, rayon, tailles = _SEMIS[motif]
    # jamais plus fin que lisible, ni plus de grains que le regard n'en distingue
    g = max(e.taille * f, LISIBLE, math.sqrt(vis.width() * vis.height() / 25000) / pas)
    trait = min(1.0, g)
    pas, rayon = pas * g, rayon * g
    i0, i1 = int((vis.left() - b.left()) // pas), int((vis.right() - b.left()) // pas)
    j0, j1 = int((vis.top() - b.top()) // pas), int((vis.bottom() - b.top()) // pas)
    fixe = motif in ("argile", "coulee", "neige", "glace")
    gigue = .35 if motif in ("sable", "galets") else .14
    points = []
    for j in range(j0, j1 + 1):
        for i in range(i0, i1 + 1):
            rnd = random.Random(f"{e.id}/{i}/{j}")
            x = b.left() + (i + .5 + gigue * rnd.uniform(-1, 1)) * pas
            y = b.top() + (j + .5 + gigue * rnd.uniform(-1, 1)) * pas
            points.append((x, y, 0 if fixe else rnd.uniform(0, 360), rnd.uniform(.8, 1.0)))
    xs, ys = [q[0] for q in points], [q[1] for q in points]
    place = [0.0] * len(points)
    for t in reversed(tailles):  # du plus petit au plus grand : la dernière taille qui tient l'emporte
        # demi-épaisseur de la paroi, et un filet de blanc
        dedans = geo.buffer(-(rayon * t + .3 * trait))
        if dedans.is_empty:
            continue
        for n, ok in enumerate(shapely.contains_xy(dedans, xs, ys)):
            if ok:
                place[n] = t
    if motif in ("sable", "galets"):  # grains isolés
        p = QPainterPath()
        for (x, y, _, v), t in zip(points, place):
            if t:
                r = rayon * t * v
                p.addEllipse(QPointF(x, y), r, r)
        pt.tracer(p, couleur, 0 if motif == "sable" else .18 * trait, fond=couleur if motif == "sable" else None)
        return
    for (x, y, a, v), t in zip(points, place):
        if t:
            pt.symbole(x, y, motif, a, t * v * g)


def _forme(path: QPainterPath):
    """Chemin Qt -> forme shapely, trous compris (règle pair-impair)."""
    g = shapely.Polygon()
    for p in path.toSubpathPolygons():
        pts = [(q.x(), q.y()) for q in p]
        if len(pts) > 3:
            g = g.symmetric_difference(shapely.make_valid(shapely.Polygon(pts)))
    return g


def _chemin_forme(geo) -> QPainterPath:
    p = QPainterPath()
    for g in getattr(geo, "geoms", [geo]):
        if g.geom_type == "Polygon" and not g.is_empty:
            for anneau in (g.exterior, *g.interiors):
                p.addPolygon(QPolygonF([QPointF(x, y) for x, y in anneau.coords]))
                p.closeSubpath()
    return p


def largeur_texte(s, h, gras=False):
    fm = QFontMetricsF(_police(gras))
    return max(fm.horizontalAdvance(l) for l in s.split("\n")) * h / 72


def lettres_sur_courbe(points, lisse, texte, h, gras=False, inverse=False, serre=False):
    """[(lettre, x, y, angle en degrés, largeur)] : milieu de chaque lettre sur la ligne de base.
    L'espace libre est partagé également entre les lettres, d'un bout à l'autre de la
    courbe. Repère : y vers le bas."""
    q = [(p.x(), p.y()) for s in chemin(points, lisse=lisse).toSubpathPolygons() for p in s]
    q = [p for i, p in enumerate(q) if not i or math.dist(p, q[i - 1]) > 1e-9]
    texte = " ".join(texte.split())
    if len(q) < 2 or not texte:
        return []
    # lisible de gauche à droite, quel que soit le sens du tracé
    if (q[-1][0] < q[0][0]) != inverse:
        q.reverse()
    xs, ys = np.array([p[0] for p in q]), np.array([p[1] for p in q])
    s = np.concatenate([[0], np.cumsum(np.hypot(np.diff(xs), np.diff(ys)))])
    larg = [largeur_texte(c, h, gras) for c in texte]
    libre = float(s[-1]) - sum(larg)
    normal = .06 * h
    jeu = normal if serre else libre / max(len(texte) - 1, 1)
    if serre:
        depart = (float(s[-1]) - sum(larg) - jeu * (len(texte) - 1)) / 2
    else:
        depart = libre / 2 if len(texte) == 1 else 0.0
    res = []
    for c, l in zip(texte, larg):
        m = depart + l / 2
        d = max(l / 2, .35 * h)  # inclinaison moyenne sous la lettre : pas de tremblement
        a, b = (np.interp([max(m - d, 0), min(m + d, s[-1])], s, v) for v in (xs, ys))
        x, y = np.interp(m, s, xs), np.interp(m, s, ys)
        if 0 <= m <= s[-1]:
            res.append((c, float(x), float(y), math.degrees(math.atan2(b[1] - b[0], a[1] - a[0])), l))
        depart += l + jeu
    return res


def hauteur_monde(e: Element):
    """Hauteur des majuscules en mètres : un texte fait partie du dessin et garde ses proportions partout."""
    return e.hauteur or 2.4 * e.taille * ECHELLE_TAILLES / 1000


def contour_texte(e: Element):
    """Contour d'un texte, en mètres : ses quatre coins, ou une bande le long de sa courbe."""
    h = hauteur_monde(e)
    if sur_courbe(e):
        haut, bas = [], []
        for _, x, y, a, l in lettres_sur_courbe([(x, -y) for x, y in e.points], e.lisse, e.texte or "?", h, e.gras,
                                                e.inverse, e.serre):
            c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
            for d in (-l / 2, l / 2):
                haut.append((x + d * c + h * s, -(y + d * s - h * c)))
                bas.append((x + d * c - .25 * h * s, -(y + d * s + .25 * h * c)))
        return haut + bas[::-1] or list(e.points)
    lignes = (e.texte or "?").split("\n")
    l, bas = largeur_texte(e.texte or "?", h, e.gras), -(len(lignes) - 1) * h * 135 / 72 - .25 * h
    a = math.radians(e.angle)
    u, v = (math.cos(a), -math.sin(a)), (math.sin(a), math.cos(a))
    x, y = e.points[0]
    return [(x + s * u[0] + t * v[0], y + s * u[1] + t * v[1]) for s, t in ((0, h), (l, h), (l, bas), (0, bas))]


def _claire(couleur) -> bool:
    """Un texte blanc est écrit sur un fond noir : un halo blanc l'effacerait."""
    return bool(couleur) and QColor(couleur).lightness() > 200


def _annotation(pt: Peintre, e: Element, mm, metres=None, bord: QRectF | None = None, k=0.0):
    """`bord` : sur une planche, les textes sont ramenés à l'intérieur de la vue."""
    h = hauteur_monde(e) * k if k else 2.4 * e.taille
    if h * 2 < pt.mini:
        return  # illisible à l'écran

    def rentrer(x, ancre="g"):
        if bord is None or not bord.contains(QPointF(*mm[0])):
            return x
        w = largeur_texte(e.texte or "?", h)
        g = x if ancre == "g" else x - w
        g = max(min(g, bord.right() - w - 1), bord.left() + 1)
        return g if ancre == "g" else g + w
    if sur_courbe(e):
        for c, x, y, a, _ in lettres_sur_courbe(mm, e.lisse, e.texte or "?", h, e.gras, e.inverse, e.serre):
            if c != " ":
                pt.texte(x, y, c, h, e.couleur or NOIR, gras=e.gras, angle=a, ancre="c", halo=not _claire(e.couleur))
    elif e.genre == "texte":
        x, y = mm[0]
        pt.texte(rentrer(x) if not e.angle else x, y, e.texte or "?", h, e.couleur or NOIR, gras=e.gras, angle=e.angle, halo=not _claire(e.couleur))
    elif e.genre == "fleche" and len(mm) > 1:  # points : bout de la flèche, puis texte
        bout, pied = mm[0], mm[1]
        pt.fleche(pied, bout)
        droite = pied[0] >= bout[0]
        x = rentrer(pied[0] + (1 if droite else -1), "g" if droite else "d")
        pt.texte(x, pied[1] + h * .5, e.texte or "?", h, ancre="g" if droite else "d", halo=True)
    elif e.genre == "cote" and len(mm) > 1:
        a, b = mm[0], mm[1]
        d = math.dist(a, b)
        if d < .5:
            return
        ang = math.atan2(b[1] - a[1], b[0] - a[0])
        nx, ny = math.sin(ang), -math.cos(ang)
        c = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        long = min(2.2, d / 3, h)
        pt.fleche(c, a, long=long)
        pt.fleche(c, b, long=long)
        p = QPainterPath()
        for q in (a, b):
            p.moveTo(q[0] - 1.5 * nx, q[1] - 1.5 * ny)
            p.lineTo(q[0] + 1.5 * nx, q[1] + 1.5 * ny)
        pt.tracer(p, NOIR, .18)
        deg = math.degrees(ang)
        if not -90 < deg <= 90:
            deg, nx, ny = deg + 180, -nx, -ny
        txt = e.texte or (f"{metres:.1f} m".replace(".", ",") if metres is not None else "?")
        pt.texte(c[0] + nx, c[1] + ny, txt, h, angle=deg, ancre="c", halo=True)


# --- contenu d'une vue --------------------------------------------------------
class Cache:
    """Chemins et emprises en mètres, recalculés seulement si l'élément change."""

    def __init__(self):
        self._e, self._img, self._murs = {}, {}, {}

    def element(self, e: Element):
        c = self._e.get(e.id)
        if c is None or c[0] is not e:
            path = chemin(e.points, e.ferme or e.genre == "aire", e.lisse)
            c = self._e[e.id] = (e, path, path.controlPointRect())
        return c[1], c[2]

    def parois(self, projet, cadre):
        """[(élément, polyligne)] des parois d'un cadre, recalculées seulement si l'une d'elles change."""
        l = [e for e in projet.elements if e.genre == "ligne" and e.type in PAROIS and e.cadre == cadre]
        c = self._murs.get(cadre)
        if c is None or len(c[0]) != len(l) or any(x is not y for x, y in zip(c[0], l)):
            lignes = [[(q.x(), q.y()) for p in self.element(e)[0].toSubpathPolygons() for q in p] for e in l]
            boites = [self.element(e)[1] for e in l]
            c = self._murs[cadre] = (l, list(zip(lignes, boites)), {})
        return c

    def remplissage(self, projet, e: Element):
        """(chemin, forme) d'un remplissage arrêté aux parois, en mètres. Il suit les parois si elles bougent."""
        _, murs, connus = self.parois(projet, e.cadre)
        c = connus.get(e.id)
        if c is None or c[0] is not e:
            path, b = self.element(e)
            m = .5 * max(b.width(), b.height())
            proches = [l for l, z in murs if z.adjusted(-m, -m, m, m).intersects(b)]
            contour = max(([(q.x(), q.y()) for q in p] for p in path.toSubpathPolygons()), key=len, default=[])
            if e.libre or not proches or len(contour) < 4:
                c = (e, path, None)
            else:
                geo = limiter(contour, proches)
                c = (e, _chemin_forme(geo), geo)
            connus[e.id] = c
        return c[1], c[2]

    def image(self, projet, nom):
        if nom not in self._img:
            self._img[nom] = QImage.fromData(projet.images[nom])
        return self._img[nom]


def dessiner_contenu(pt: Peintre, projet: Projet, v: Vue, rep: Repere, clip: QRectF, cache: Cache,
                     planche=False):
    """`clip` : rectangle visible, en mm."""
    qp, pt.styles = pt.qp, projet.styles
    a, b = rep.monde((clip.left(), clip.bottom())), rep.monde((clip.right(), clip.top()))
    marge = 8 / rep.k
    visible = QRectF(a[0] - marge, a[1] - marge, b[0] - a[0] + 2 * marge, b[1] - a[1] + 2 * marge)
    vers_mm = QTransform(rep.k, 0, 0, -rep.k, rep.mx - rep.cx * rep.k, rep.my + rep.cy * rep.k)

    if v.scans:
        for s in projet.scans:
            if s.cadre == v.cadre and s.visible and s.image in projet.images:
                A, B = complex(*s.transfo[:2]), complex(*s.transfo[2:])
                qp.save()
                qp.setOpacity(s.opacite)
                qp.setRenderHint(QPainter.SmoothPixmapTransform)
                # monde = A (px - i py) + B
                qp.setTransform(QTransform(A.real, A.imag, A.imag, -A.real, B.real, B.imag) * vers_mm
                                * qp.transform())
                qp.drawImage(QPointF(0, 0), cache.image(projet, s.image))
                qp.restore()
    if v.grille:
        _grille(pt, rep, clip)

    fin = pt.mini < 2.5  # vu de très loin à l'écran, motifs et symboles sont illisibles
    elements = []
    if v.cadre != "projection":
        caches = set(v.caches)
        for e in projet.elements:
            if e.cadre == v.cadre and e.id not in caches:
                path, boite = cache.element(e)
                if boite.adjusted(-1e-3, -1e-3, 1e-3, 1e-3).intersects(visible):
                    elements.append((e, path))
    if v.dessin:
        # au 1:5000 une galerie fait moins d'un millimètre : des parois épaisses la boucheraient
        pt.finesse = max(.3, min(1.0, math.sqrt(1000 / v.echelle)))
        f = ECHELLE_TAILLES / v.echelle
        ordre = {"aire": 0, "ligne": 1, "point": 2}
        # un dessin tiré d'un plan garde son ordre : ses masques blancs cachent ce qui est dessous
        for e, path in sorted((x for x in elements if x[0].genre in ordre),
                              key=lambda x: -1 if x[0].scan else ordre[x[0].genre]):
            if e.genre in ("point", "aire") and not fin and e.type not in ("noir", "ecriture", "masque"):
                continue
            pt.force = e.couleur or COULEURS_TD.get((e.genre, e.type))
            if e.genre == "point":
                x, y = rep.mm(e.points[0])
                g = max(e.taille * f, LISIBLE)
                pt.symbole(x, y, e.type, e.angle, g)
                if e.texte:
                    pt.texte(x + 1.8 * g, y + .9 * g, e.texte, 2.2 * g, halo=True)
            elif e.genre == "aire":
                if AIRES.get(e.type, AIRES["autre"])[2] == "noir":
                    _aire(pt, e, vers_mm.map(path), clip)
                    continue
                path, geo = cache.remplissage(projet, e)
                if geo is not None:
                    geo = shapely.affinity.affine_transform(geo, [rep.k, 0, 0, -rep.k, vers_mm.dx(), vers_mm.dy()])
                _aire(pt, e, vers_mm.map(path), clip, geo, f)
            else:
                _ligne(pt, e, vers_mm.map(path), [rep.mm(p) for p in e.points], rep.k)

    pt.force, pt.finesse = None, 1.0
    res = projet.reseau
    pos = res.projection(v.azimut) if v.cadre == "projection" else res.positions(v.cadre)
    if v.squelette and pos:
        seul = not v.dessin
        plein, leger = QPainterPath(), QPainterPath()
        for i, (s1, s2, vis) in enumerate(res.visees):
            if v.cadre == COUPE and i in res.coupures:
                continue  # visée qui referme une boucle : discontinue en développé
            p, q = pos[s1], pos[s2]
            if (max(p[0], q[0]) < visible.left() or min(p[0], q[0]) > visible.right()
                    or max(p[1], q[1]) < visible.top() or min(p[1], q[1]) > visible.bottom()):
                continue
            c = leger if vis.surface else plein
            c.moveTo(*rep.mm(p))
            c.lineTo(*rep.mm(q))
        pt.tracer(plein, NOIR if seul else ROUGE, .35 if seul else .13)
        pt.tracer(leger, "#888888", .15, "tirets")
    if v.stations and pos and fin:
        for k, p in pos.items():
            if visible.contains(QPointF(*p)):
                x, y = rep.mm(p)
                c = QPainterPath()
                c.addEllipse(QPointF(x, y), .4, .4)
                pt.tracer(c, ROUGE, .15, fond="white")
                pt.texte(x + .8, y - .6, k.split(":", 1)[1], 1.5, ROUGE)
    if v.textes and fin:
        for e, _ in elements:
            if e.genre in ("texte", "fleche", "cote"):
                m = math.dist(*e.points[:2]) if e.genre == "cote" and len(e.points) > 1 else None
                _annotation(pt, e, [rep.mm(p) for p in e.points], m, clip if planche else None, rep.k)


def pas_rond(metres):
    """Plus grand 1, 2 ou 5 × 10^n inférieur ou égal à `metres`."""
    b = 10 ** math.floor(math.log10(metres))
    return max(m * b for m in (1, 2, 5) if m * b <= metres * (1 + 1e-9))


def nombre_echelle(e):
    """Trois chiffres significatifs suffisent à une échelle affichée."""
    return nombre(float(f"{e:.3g}"))


def nombre(x):
    return f"{x:,.10g}".replace(",", " ").replace(".", ",")


def _grille(pt, rep, clip):
    pas = pas_rond(50 / rep.k)
    a, b = rep.monde((clip.left(), clip.bottom())), rep.monde((clip.right(), clip.top()))
    p = QPainterPath()
    for axe in (0, 1):
        n = math.ceil(a[axe] / pas)
        while n * pas <= b[axe]:
            c = n * pas
            m = rep.mm((c, c))[axe]
            if axe == 0:
                p.moveTo(m, clip.top())
                p.lineTo(m, clip.bottom())
                pt.texte(m + .5, clip.top() + 2.2, nombre(c), 1.6, "#888888")
            else:
                p.moveTo(clip.left(), m)
                p.lineTo(clip.right(), m)
                pt.texte(clip.left() + .5, m - .5, nombre(c), 1.6, "#888888")
            n += 1
    pt.tracer(p, "#b5b5b5", .08)


# --- planche complète ---------------------------------------------------------
def rect_vue(v: Vue) -> QRectF:
    return QRectF(v.pos[0], v.pos[1], v.dim[0], v.dim[1])


def repere_vue(v: Vue) -> Repere:
    c = rect_vue(v).center()
    return Repere(v.centre, v.echelle, (c.x(), c.y()))


def rect_detail(parent: Vue, enfant: Vue) -> QRectF:
    """Zone couverte par le détail, en mm dans la vue parente."""
    r = repere_vue(parent)
    if enfant.repere:
        x0, y0, x1, y1 = enfant.repere
        a = r.mm((x0, y1))
        return QRectF(a[0], a[1], (x1 - x0) * r.k, (y1 - y0) * r.k)
    l, h = enfant.dim[0] * enfant.echelle / 1000, enfant.dim[1] * enfant.echelle / 1000
    a = r.mm((enfant.centre[0] - l / 2, enfant.centre[1] + h / 2))
    return QRectF(a[0], a[1], l * r.k, h * r.k)


def dessiner_planche(qp: QPainter, projet: Projet, pl: Planche, cache: Cache, mini=0.0) -> dict:
    """Renvoie la boîte (mm) de chaque élément d'habillage déplaçable."""
    pt = Peintre(qp, mini)
    boites, reglages = {}, {c: (dx, dy, k) for c, dx, dy, k in pl.decor}

    def deco(cle, r: QRectF, tracer):
        dx, dy, k = reglages.get(cle, (0.0, 0.0, 1.0))
        if k <= 0:
            return
        boites[cle] = QRectF(r.x() + dx, r.y() + dy, r.width() * k, r.height() * k)
        qp.save()
        qp.translate(r.x() + dx, r.y() + dy)
        qp.scale(k, k)
        qp.translate(-r.x(), -r.y())
        tracer()
        qp.restore()
    L, H = taille_feuille(pl)
    numeros = {v.id: i + 1 for i, p in enumerate(projet.planches) for v in p.vues}
    reperes = projet.reperes_details()
    from .operations import vue_calee
    floues = {v.id for v in pl.vues if not vue_calee(projet, v)}
    for v in pl.vues:
        r = rect_vue(v)
        qp.save()
        qp.setClipRect(r, Qt.IntersectClip)
        dessiner_contenu(pt, projet, v, repere_vue(v), r, cache, planche=True)
        for p2, enfant in projet.toutes_vues():
            if enfant.parent == v.id and (enfant.repere or enfant.cadre == v.cadre):
                boites["repere:" + enfant.id] = rect_detail(v, enfant)
                _renvoi(pt, rect_detail(v, enfant), reperes[enfant.id], numeros[enfant.id], r,
                        projet.nom_detail(enfant))
        qp.restore()
        if v.id in reperes:
            v = replace(v, titre=projet.nom_detail(v))
        _habillage_vue(pt, v, r, reperes.get(v.id), numeros.get(v.parent), deco, v.id not in floues)
    for e in pl.annotations:
        _annotation(pt, e, e.points)
    if pl.legende:
        _legende(pt, projet, pl, deco)
    _cadre_feuille(pt, L, H)
    _cartouche(pt, projet, pl, floues)
    return boites


def _renvoi(pt, z: QRectF, lettre, feuille, limite, nom=""):
    pt.rect(z, BLEU, .3, style="tirets")
    vis = z.intersected(limite)
    y = vis.top() - 1 if vis.top() - 4 > limite.top() else vis.top() + 3.5
    s = f"{lettre} : {nom}  (feuille {feuille})" if nom else f"{lettre}  (feuille {feuille})"
    x = max(min(vis.left() + .5, limite.right() - largeur_texte(s, 2.4, True) - 1), limite.left() + .5)
    pt.texte(x, y, s, 2.4, BLEU, gras=True, halo=True)


def _habillage_vue(pt, v: Vue, r: QRectF, lettre, feuille_parent, deco, calee=True):
    if lettre:
        pt.rect(r, BLEU, .35)
    y = r.bottom() + 4.5
    titre = f"DÉTAIL {lettre}" + (f" : {v.titre}" if v.titre else "") if lettre else v.titre
    x0 = r.left()
    saut = largeur_texte(titre, 3.2, True) + 3 if titre else 0
    info = f"Éch. 1:{nombre_echelle(v.echelle)}" if calee else "Échelle à définir"
    if feuille_parent:
        info += f"  (repéré feuille {feuille_parent})"
    elif v.cadre == "projection":
        info += f"  (vue vers {v.azimut:.0f}°)"

    def bandeau():
        if titre:
            pt.texte(x0, y, titre, 3.2, gras=True)
        pt.texte(x0 + saut, y, info, 2.4)
    deco("titre:" + v.id, QRectF(x0, y - 3.4, saut + largeur_texte(info, 2.4), 4.4), bandeau)
    fin = x0 + saut + largeur_texte(info, 2.4)
    if calee:
        _deco_barre(pt, v, r, y, fin, deco)
    if est_plan(v.cadre):
        g = max(.5, min(1.0, min(r.width(), r.height()) / 100))  # plus petite dans une petite vue
        d = 2 * RAYON_ROSE * g
        rose = QRectF(r.right() - 2 - d, r.top() + 2, d, d)
        deco("nord:" + v.id, rose, lambda: _nord(pt, rose.center().x(), rose.center().y(), g))


def _deco_barre(pt, v, r, y, fin, deco):
    # la barre se déplace mais ne s'agrandit pas : elle deviendrait fausse
    m, l = _longueur_barre(v.echelle, r.width())
    lb = l + largeur_texte(f"{nombre(m)} m", 2.2) + largeur_texte("0", 2.2) + 2.5
    yb = y if r.right() - lb > fin + 3 else y + 4.5  # sous le titre s'il n'y a pas la place à côté
    deco("echelle:" + v.id, QRectF(r.right() - lb, yb - 2.6, lb, 3.4),
         lambda: _barre_echelle(pt, r.right(), yb, v.echelle, r.width()))


def _longueur_barre(echelle, largeur):
    m = pas_rond(min(50, largeur / 3) * echelle / 1000)
    return m, m * 1000 / echelle


def _barre_echelle(pt, droite, y, echelle, largeur):
    m, l = _longueur_barre(echelle, largeur)
    w = pt.texte(droite, y, f"{nombre(m)} m", 2.2, ancre="d")
    x = droite - w - 1.5 - l
    for i in range(4):
        pt.rect(QRectF(x + i * l / 4, y - 1.5, l / 4, 1.5), NOIR, .12, NOIR if i % 2 == 0 else "white")
    pt.texte(x - 1, y, "0", 2.2, ancre="d")


RAYON_ROSE = 11.6  # mm, degrés compris


def _nord(pt, x, y, g=1.0):
    """Rose des vents graduée, centrée en (x, y) : azimuts dans le sens horaire depuis le nord."""
    def pos(a, r):
        t = math.radians(a)
        return QPointF(x + g * r * math.sin(t), y - g * r * math.cos(t))

    def disque(r, ep, fond=None):
        p = QPainterPath()
        p.addEllipse(QPointF(x, y), g * r, g * r)
        pt.tracer(p, NOIR, ep * g, fond=fond)

    def ecrire(a, r, s, h, droit=False, gras=False):
        """Texte centré à l'azimut a, couché sur le cercle et jamais à l'envers."""
        tourne = 0 if droit else a if a <= 90 or a >= 270 else a - 180
        t, c = math.radians(tourne), pos(a, r)
        h *= g
        pt.texte(c.x() - h / 2 * math.sin(t), c.y() + h / 2 * math.cos(t), s, h, gras=gras, angle=tourne, ancre="c")

    p = QPainterPath()
    p.addEllipse(QPointF(x, y), g * RAYON_ROSE, g * RAYON_ROSE)
    pt.tracer(p, NOIR, 0, fond="white")
    disque(9.3, .3)
    disque(8.5, .12)
    p = QPainterPath()  # couronne : une case noire sur deux, tous les 15°
    for a in range(0, 360, 30):
        p.moveTo(pos(a, 8.5))
        for b in range(0, 16, 3):
            p.lineTo(pos(a + b, 9.3))
        for b in range(15, -1, -3):
            p.lineTo(pos(a + b, 8.5))
        p.closeSubpath()
    pt.tracer(p, NOIR, 0, fond=NOIR)
    for a in range(0, 360, 45):
        ecrire(a, 10.6, f"{a}°", 1.35)
    # étoile : chaque branche a une face noire et une face blanche
    for decalage, long in ((45, 3.7), (0, 5.4)):
        for a in range(decalage, 360, 90):
            for cote, fond in ((-45, NOIR), (45, "white")):
                p = QPainterPath(QPointF(x, y))
                p.lineTo(pos(a, long))
                p.lineTo(pos(a + cote, 1.45))
                p.closeSubpath()
                pt.tracer(p, NOIR, .12 * g, fond=fond)
    for a, s in ((0, "N"), (90, "E"), (180, "S"), (270, "O")):
        ecrire(a, 7.0, s, 2.3 if s == "N" else 1.7, droit=True, gras=True)
    for a, s in ((45, "NE"), (135, "SE"), (225, "SO"), (315, "NO")):
        ecrire(a, 6.5, s, 1.15)


def _legende(pt, projet, pl, deco):
    utilises = {"point": set(), "ligne": set(), "aire": set()}
    for v in pl.vues:
        if v.dessin:
            r = repere_vue(v)
            z = rect_vue(v)
            a, b = r.monde((z.left(), z.bottom())), r.monde((z.right(), z.top()))
            caches = set(v.caches)
            for e in projet.elements:
                if e.cadre == v.cadre and e.genre in utilises and e.id not in caches and any(
                        a[0] <= x <= b[0] and a[1] <= y <= b[1] for x, y in e.points):
                    if (e.genre, e.type) not in SANS_LEGENDE:
                        # un symbole personnel de TopoDroid garde son nom
                        utilises[e.genre].add((e.type, e.origine if e.type == "autre" else ""))
    entrees = [(g, t, nom) for g in utilises for t in TABLES[g] for nom in sorted(
        n for u, n in utilises[g] if u == t)]
    if not entrees:
        return
    L, H = taille_feuille(pl)
    col = 46
    largeur = L - 2 * MARGE - _largeur_cartouche(L) - 4
    base = H - MARGE - 4
    if largeur < 2 * col:  # feuille étroite : au-dessus du cartouche
        largeur, base = L - 2 * MARGE - 6, base - HAUT_CARTOUCHE - 1
    lignes = math.ceil(len(entrees) / max(1, int(largeur // col)))
    # en bas à gauche ; si la liste est longue, elle monte sur la zone de dessin, sur fond blanc
    x0, y0 = MARGE + 3, min(H - MARGE - HAUT_CARTOUCHE + 5, base - 5 - (lignes - 1) * 4.8)
    if largeur >= L - 2 * MARGE - 6:
        y0 = base - 5 - (lignes - 1) * 4.8
    cadre = QRectF(x0, y0 - 3, math.ceil(len(entrees) / lignes) * col, 6 + lignes * 4.8)

    def tracer():
        if y0 < H - MARGE - HAUT_CARTOUCHE + 3:
            pt.rect(cadre.adjusted(-2, -1.5, 1, 0), NOIR, .15, "white")
        pt.texte(x0, y0, "LÉGENDE", 2.6, gras=True)
        for n, (g, t, nom) in enumerate(entrees):
            x, y = x0 + n // lignes * col, y0 + 5 + n % lignes * 4.8
            if g == "point":
                pt.symbole(x + 4, y - .8, t, taille=.95)
            else:
                e = Element("legende", g, t, ((x, y + .8), (x + 8, y + .8), (x + 8, y - 2.4), (x, y - 2.4)),
                            ferme=True)
                if g == "aire":
                    _aire(pt, e, chemin(e.points, True), QRectF(x - 1, y - 4, 12, 8))
                else:
                    l = Element("legende", g, t, ((x, y - .8), (x + 8, y - .8)))
                    _ligne(pt, l, chemin(l.points), l.points)
            _ajuste(pt, x + 10, y, f"{nom} (TopoDroid)" if nom else TABLES[g][t][0], 1.9, col - 11)
    deco("legende", cadre, tracer)


def _cadre_feuille(pt, L, H):
    ext, inte = QRectF(MARGE - 5, MARGE - 5, L - 2 * MARGE + 10, H - 2 * MARGE + 10), \
        QRectF(MARGE, MARGE, L - 2 * MARGE, H - 2 * MARGE)
    pt.rect(ext, NOIR, .15)
    pt.rect(inte, NOIR, .6)
    nx, ny = max(2, round(inte.width() / 50)), max(2, round(inte.height() / 50))
    p = QPainterPath()
    for i in range(nx):
        x = inte.left() + (i + .5) * inte.width() / nx
        for y in (MARGE - 1.5, H - MARGE + 3.5):
            pt.texte(x, y, str(i + 1), 2, ancre="c")
        if i:
            x = inte.left() + i * inte.width() / nx
            for y in (MARGE - 5, H - MARGE):
                p.moveTo(x, y)
                p.lineTo(x, y + 5)
    for j in range(ny):
        y = inte.top() + (j + .5) * inte.height() / ny
        for x in (MARGE - 2.5, L - MARGE + 2.5):
            pt.texte(x, y + 1, chr(65 + j), 2, ancre="c")
        if j:
            y = inte.top() + j * inte.height() / ny
            for x in (MARGE - 5, L - MARGE):
                p.moveTo(x, y)
                p.lineTo(x + 5, y)
    pt.tracer(p, NOIR, .15)


def _largeur_cartouche(L):
    return min(LARGE_CARTOUCHE, L - 2 * MARGE)


def rect_cartouche(pl: Planche) -> QRectF:
    L, H = taille_feuille(pl)
    l = _largeur_cartouche(L)
    return QRectF(L - MARGE - l, H - MARGE - HAUT_CARTOUCHE, l, HAUT_CARTOUCHE)


def _ajuste(pt, x, y, s, h, larg, **k):
    """Texte réduit si nécessaire pour tenir dans `larg` mm."""
    w = largeur_texte(s, h, k.get("gras", False))
    pt.texte(x, y, s, h * min(1, larg / w) if w else h, **k)


def _cartouche(pt, projet, pl, floues=()):
    i, res = projet.infos, projet.reseau
    r = rect_cartouche(pl)
    x, y, l, h = r.x(), r.y(), r.width(), r.height()
    pt.rect(r, NOIR, .5, "white")
    c = [l * .45, l * .635, l * .82, l]
    p = QPainterPath()
    for a, b in (((c[0], 0), (c[0], h)), ((c[1], 0), (c[1], h)), ((c[2], 0), (c[2], h)), ((c[0], h / 2), (l, h / 2))):
        p.moveTo(x + a[0], y + a[1])
        p.lineTo(x + b[0], y + b[1])
    pt.tracer(p, NOIR, .2)
    # à gauche : les deux noms, puis seulement les renseignements remplis
    signatures = "  ·  ".join(f"{n} : {v}" for n, v in (("Topo", i.equipe), ("Dessin", i.dessin)) if v)
    petits = [s for s in ("  ·  ".join(filter(None, (i.lieu, i.societe))), signatures, i.notes) if s]
    haut = y + (h - 11.2 - 2.9 * len(petits)) / 2
    _ajuste(pt, x + 2.5, haut + 4.2, i.titre, 4.2, c[0] - 5, gras=True)
    _ajuste(pt, x + 2.5, haut + 9.8, projet.nom_planche(pl), 2.9, c[0] - 5, gras=True)
    for n, s in enumerate(petits):
        _ajuste(pt, x + 2.5, haut + 13.6 + 2.9 * n, s, 1.7, c[0] - 5)
    ech = {v.echelle for v in pl.vues}
    libelle = ("à définir" if floues else f"1:{nombre_echelle(ech.pop())}" if len(ech) == 1 else "voir les vues")
    num = next((n + 1 for n, q in enumerate(projet.planches) if q.id == pl.id), 1)
    cases = [("Développement", i.developpement or (f"{nombre(round(res.developpement))} m" if res.pos else "non mesuré")),
             ("Dénivelé", i.denivele or (f"{nombre(round(res.denivele))} m" if res.pos else "non mesuré")),
             ("Date", i.dates), ("Échelle", libelle), ("Format", pl.format),
             ("Feuille", f"{num} / {max(1, len(projet.planches))}")]
    for n, (nom, val) in enumerate(cases):
        a, dy = x + c[n % 3] + 1.8, y + n // 3 * h / 2
        pt.texte(a, dy + 3.3, nom, 1.5, "#666666")
        _ajuste(pt, a, dy + 8.8, val, 2.6, c[n % 3 + 1] - c[n % 3] - 3.6)


def exporter_pdf(projet: Projet, chemin_pdf: str, planches=None):
    planches = list(planches or projet.planches)
    if not planches:
        raise ValueError("Aucune planche à exporter.")
    w = QPdfWriter(chemin_pdf)
    w.setResolution(1200)
    w.setTitle(projet.infos.titre)
    w.setCreator(f"SpéléoTopo {__version__}")
    cache, qp = Cache(), None
    for pl in planches:
        L, H = taille_feuille(pl)
        w.setPageLayout(QPageLayout(QPageSize(QSizeF(L, H), QPageSize.Millimeter, pl.format,
                                              QPageSize.ExactMatch),
                                    QPageLayout.Portrait, QMarginsF(0, 0, 0, 0)))
        if qp is None:
            qp = QPainter()
            if not qp.begin(w):
                raise OSError("Impossible d'écrire ce PDF. Est-il ouvert dans un autre logiciel ?")
        else:
            w.newPage()
        qp.resetTransform()
        k = w.resolution() / 25.4
        qp.scale(k, k)
        dessiner_planche(qp, projet, pl, cache)
    if not qp.end():
        raise OSError("L'écriture du PDF a échoué (disque plein ?).")
