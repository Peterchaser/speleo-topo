"""Opérations de haut niveau, indépendantes de l'interface."""
from __future__ import annotations

import cmath
import math
from dataclasses import replace

from . import rendu, reseau
from .modele import (COUPE, PLAN, Element, Fixe, Lien, Planche, Projet, Releve, Scan, Visee, Vue, cle, nouvel_id, redresser)


# --- scans --------------------------------------------------------------------
def _c(px):
    return complex(px[0], -px[1])


def caler_par_echelle(a, b, metres, nord=None, origine_px=None, origine_monde=(0.0, 0.0)):
    """a, b : extrémités de la barre d'échelle en pixels ; nord : (pied, pointe)
    de la flèche du nord. Sans nord, le haut de l'image est le nord."""
    d = abs(_c(b) - _c(a))
    if d < 1 or metres <= 0:
        raise ValueError("Les deux points de l'échelle sont confondus, ou la longueur est nulle.")
    rot = 1.0
    if nord:
        n = _c(nord[1]) - _c(nord[0])
        if abs(n) < 1:
            raise ValueError("Les deux points du nord sont confondus.")
        rot = cmath.exp(1j * (math.pi / 2 - cmath.phase(n)))
    A = metres / d * rot
    B = complex(*origine_monde) - A * _c(origine_px if origine_px is not None else a)
    return A.real, A.imag, B.real, B.imag


def caler_par_points(pixels, monde):
    """Renvoie (transformation, écart maximal en mètres)."""
    if len(pixels) < 2 or max(math.dist(p, pixels[0]) for p in pixels) < 1:
        raise ValueError("Il faut au moins deux points distincts.")
    p = [_c(x) for x in pixels]
    A, B = reseau.similitude(p, [complex(*m) for m in monde])
    if abs(A) < 1e-9:
        raise ValueError("Les positions réelles sont confondues.")
    ecart = max(abs(A * z + B - complex(*m)) for z, m in zip(p, monde))
    return (A.real, A.imag, B.real, B.imag), ecart


def pixel_vers_monde(scan: Scan, px):
    z = complex(*scan.transfo[:2]) * _c(px) + complex(*scan.transfo[2:])
    return z.real, z.imag


def monde_vers_pixel(scan: Scan, m):
    z = (complex(*m) - complex(*scan.transfo[2:])) / complex(*scan.transfo[:2])
    return z.real, -z.imag


def elements_du_scan(projet: Projet, scan: Scan, traits, lisse=True) -> list:
    """Traits vectorisés (pixels) -> éléments de dessin posés sur le scan."""
    types = {"paroi": ("ligne", "paroi"), "trait": ("ligne", "trait"), "aplat": ("aire", "noir"),
             "ecriture": ("aire", "ecriture"), "tirets": ("ligne", "paroi_presumee"), "masque": ("aire", "masque"),
             "texte": ("texte", "texte")}
    metre = abs(complex(*scan.transfo[:2]))  # mètres par pixel
    tourne = math.degrees(cmath.phase(complex(*scan.transfo[:2])))
    res, groupes = [], {}
    for t in traits:
        genre, type_ = types[t.classe]
        if len(t.points) < {"aire": 3, "ligne": 2, "texte": 1}[genre]:
            continue
        res.append(Element(nouvel_id(), genre, type_, tuple(pixel_vers_monde(scan, p) for p in t.points),
                           scan.cadre, scan.releve, ferme=t.ferme, lisse=genre == "ligne" and lisse and len(t.points) > 4, texte=t.texte,
                           angle=redresser(t.angle - tourne) if genre == "texte" else 0.0,
                           couleur=t.couleur, trait=t.largeur * metre, hauteur=t.hauteur * metre, scan=scan.id,
                           groupe=groupes.setdefault(t.bloc, nouvel_id()) if t.bloc else ""))
    return res


# --- déplacer, agrandir, tourner --------------------------------------------------
def transformer(e: Element, A: complex, B: complex, y_bas=False) -> Element:
    """z -> A z + B. Épaisseurs, textes et symboles suivent l'agrandissement.
    `y_bas` : coordonnées de feuille (y vers le bas)."""
    k, tourne = abs(A), math.degrees(cmath.phase(A))
    z = [A * complex(*p) + B for p in e.points]
    plus = {}
    if abs(tourne) > 1e-9 and e.genre in ("texte", "point"):
        plus["angle"] = (e.angle + (tourne if y_bas else -tourne) + 180) % 360 - 180
    if abs(k - 1) > 1e-12:
        plus |= {"trait": e.trait * k, "hauteur": e.hauteur * k}
        if e.genre != "ligne" and not e.hauteur:
            plus["taille"] = min(max(e.taille * k, .05), 200)
    return replace(e, points=tuple((c.real, c.imag) for c in z), **plus)


def boite(elements, echelle):
    """(xmin, ymin, xmax, ymax) en mètres, textes et symboles compris."""
    xs, ys = [], []
    for e in elements:
        pts = rendu.contour_texte(e, echelle) if e.genre == "texte" else e.points
        if e.genre == "point":
            r = 1.5 * e.taille * echelle / 1000
            (x, y), pts = e.points[0], ()
            xs += (x - r, x + r)
            ys += (y - r, y + r)
        xs.extend(p[0] for p in pts)
        ys.extend(p[1] for p in pts)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def bloc(projet: Projet, e: Element, echelle) -> set:
    """Tout ce qui va avec cet élément : son groupe ; sinon le contenu du plus
    petit rectangle dessiné qui l'entoure ; sinon ce qui le touche de proche en proche."""
    if e.groupe:
        return {x.id for x in projet.elements if x.groupe == e.groupe}
    tous = [x for x in projet.elements if x.cadre == e.cadre]
    boites = {x.id: boite([x], echelle) for x in tous}
    dans = lambda a, b, m: a[0] >= b[0] - m and a[1] >= b[1] - m and a[2] <= b[2] + m and a[3] <= b[3] + m
    rects = []
    for x in tous:
        if x.genre in ("ligne", "aire") and len(x.points) < 12 and (x.ferme or math.dist(x.points[0], x.points[-1]) < 1e-6):
            b = boites[x.id]
            aire = abs(sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(x.points, x.points[1:] + x.points[:1]))) / 2
            if aire > .97 * (b[2] - b[0]) * (b[3] - b[1]) > 0:
                rects.append((aire, b))
    for _, r in sorted(rects):
        m = .01 * max(r[2] - r[0], r[3] - r[1])
        ids = {i for i, b in boites.items() if dans(b, r, m)}
        if e.id in ids and len(ids) > 1:
            return ids
    g = boite(tous, echelle)
    pas = max(.012 * math.hypot(g[2] - g[0], g[3] - g[1]), 1e-6)
    cases, occupe = {}, {}
    for x in tous:
        pts = list(x.points) + ([x.points[0]] if x.ferme else [])
        c = set()
        for p, q in zip(pts, pts[1:] or pts):
            n = int(math.dist(p, q) / pas) + 1
            c |= {(int((p[0] + (q[0] - p[0]) * i / n) // pas), int((p[1] + (q[1] - p[1]) * i / n) // pas))
                  for i in range(n + 1)}
        occupe[x.id] = c
        for k in c:
            cases.setdefault(k, []).append(x.id)
    vus, pile = {e.id}, [e.id]
    while pile:
        for i, j in occupe[pile.pop()]:
            for a in (-1, 0, 1):
                for b in (-1, 0, 1):
                    for y in cases.get((i + a, j + b), ()):
                        if y not in vus:
                            vus.add(y)
                            pile.append(y)
    return vus


def arrondir_echelle(e: float) -> float:
    """Échelle lisible : usuelle si elle est toute proche, sinon deux chiffres significatifs."""
    proche = min(rendu.ECHELLES, key=lambda x: abs(x / e - 1))
    if abs(proche / e - 1) < .025:
        return float(proche)
    p = 10 ** (math.floor(math.log10(e)) - 1)
    return max(1.0, round(e / p) * p)


# --- squelette tracé sur un scan ------------------------------------------------
def interpoler_altitudes(points, connues: dict) -> list:
    """Altitudes connues à certains points (indice -> z), linéaires entre eux."""
    s = [0.0]
    for a, b in zip(points, points[1:]):
        s.append(s[-1] + math.dist(a, b))
    if not connues:
        return [0.0] * len(points)
    ks = sorted(connues)
    zs = []
    for i, d in enumerate(s):
        av, ap = [k for k in ks if k <= i], [k for k in ks if k >= i]
        if not av or not ap:
            zs.append(connues[(av or ap)[-1 if av else 0]])
        elif av[-1] == ap[0]:
            zs.append(connues[i])
        else:
            a, b = av[-1], ap[0]
            t = (d - s[a]) / (s[b] - s[a]) if s[b] > s[a] else 0
            zs.append(connues[a] + t * (connues[b] - connues[a]))
    return zs


def ajouter_cheminement(projet: Projet, points, altitudes=None, nom="", depart="", arrivee="", scan_id=""):
    """Crée un squelette à partir de points cliqués en plan. `depart` et
    `arrivee` : stations existantes auxquelles raccorder les extrémités."""
    points = [p for i, p in enumerate(points) if not i or math.dist(p, points[i - 1]) > 1e-3]
    if len(points) < 2:
        raise ValueError("Un cheminement demande au moins deux points.")
    altitudes = dict(altitudes or {})
    if depart:
        altitudes[0] = projet.reseau.pos[depart][2]
    if arrivee:
        altitudes[len(points) - 1] = projet.reseau.pos[arrivee][2]
    zs = interpoler_altitudes(points, altitudes)
    rel_dep = next((r for r in projet.releves if depart and depart.startswith(r.nom + ":")), None)
    if rel_dep and rel_dep.origine == "scan" and not nom:  # on prolonge le même relevé
        pris = {s for v in rel_dep.visees for s in (v.de, v.a)}
        n = max([int(s) for s in pris if s.isdigit()] + [0])
        noms = [depart.split(":", 1)[1]] + [str(n + i) for i in range(1, len(points))]
    else:
        rel_dep = None
        noms = [str(i) for i in range(len(points))]
    visees = []
    for i, (a, b) in enumerate(zip(points, points[1:])):
        dx, dy, dz = b[0] - a[0], b[1] - a[1], zs[i + 1] - zs[i]
        plat = math.hypot(dx, dy)
        az = math.degrees(math.atan2(dx, dy)) % 360
        visees.append(Visee(noms[i], noms[i + 1], math.hypot(plat, dz), az,
                            math.degrees(math.atan2(dz, plat)), 1.0 if az < 180 else -1.0))
    if rel_dep:
        i = projet.releves.index(rel_dep)
        projet.releves[i] = replace(rel_dep, visees=rel_dep.visees + tuple(visees))
        nom = rel_dep.nom
        if arrivee:
            projet.liens.append(Lien(arrivee, cle(nom, noms[-1])))
        projet.recalculer()
    else:
        nom = projet.nom_libre(nom or "scan")
        if arrivee:
            projet.liens.append(Lien(arrivee, cle(nom, noms[-1])))
        projet.ajouter_releve(
            Releve(nom, tuple(visees), origine="scan"),
            lien=Lien(depart, cle(nom, "0")) if depart else None,
            fixe=None if depart else Fixe(cle(nom, "0"), *points[0], zs[0], provisoire=True))
    if scan_id:
        for i, e in enumerate(projet.elements):  # le dessin tiré du scan suivra ce squelette
            if e.scan == scan_id and not e.releve:
                projet.elements[i] = replace(e, releve=nom)
        for i, s in enumerate(projet.scans):
            if s.id == scan_id and not s.releve:
                projet.scans[i] = replace(s, releve=nom)
    return nom


# --- planches ------------------------------------------------------------------
def planche_squelette(projet: Projet, format_=None, echelle=None, cadre=PLAN, azimut=0.0) -> Planche:
    # cavité connue seulement par un scan : pas encore de squelette, on montre le dessin
    fil = bool(projet.reseau.pos)
    b = rendu.emprise(projet, cadre, azimut, dessin=not fil) or (0, 0, 10, 10)
    marge = .04 * max(b[2] - b[0], b[3] - b[1], 10)
    larg, haut = b[2] - b[0] + 2 * marge, b[3] - b[1] + 2 * marge
    f, paysage, e = rendu.choisir_page(larg, haut, format_, echelle)
    pl = Planche(nouvel_id(), {PLAN: "Vue d'ensemble", COUPE: "Coupe développée d'ensemble"}.get(
        cadre, "Coupe projetée d'ensemble"), f, paysage, legende=False)
    z = rendu.zone_dessin(pl)
    v = Vue(nouvel_id(), cadre, ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), e, (z.x(), z.y()),
            (z.width(), z.height() - 8), {PLAN: "Plan", COUPE: "Coupe développée"}.get(cadre, "Coupe projetée"),
            azimut=azimut, dessin=not fil, textes=not fil)
    return replace(pl, vues=(v,))


def planche_detail(projet: Projet, cadre, zone, titre, parent="", format_=None, echelle=None) -> Planche:
    """zone : (xmin, ymin, xmax, ymax) en mètres."""
    x0, x1 = sorted((zone[0], zone[2]))
    y0, y1 = sorted((zone[1], zone[3]))
    larg, haut = max(x1 - x0, .5), max(y1 - y0, .5)
    f, paysage, e = rendu.choisir_page(larg, haut, format_, echelle)
    pl = Planche(nouvel_id(), titre, f, paysage)
    z = rendu.zone_dessin(pl)
    l, h = larg * 1000 / e, haut * 1000 / e
    v = Vue(nouvel_id(), cadre, ((x0 + x1) / 2, (y0 + y1) / 2), e,
            (z.x() + (z.width() - l) / 2, z.y() + max(0, (z.height() - 14 - h) / 2)), (l, h), titre, parent)
    return replace(pl, vues=(v,))


def parent_par_defaut(projet: Projet, cadre, zone) -> str:
    """Première vue d'ensemble de ce cadre qui contient le centre de la zone."""
    c = ((zone[0] + zone[2]) / 2, (zone[1] + zone[3]) / 2)
    for _, v in projet.toutes_vues():
        l, h = v.dim[0] * v.echelle / 2000, v.dim[1] * v.echelle / 2000
        if (v.cadre == cadre and not v.parent and abs(c[0] - v.centre[0]) <= l
                and abs(c[1] - v.centre[1]) <= h):
            return v.id
    return ""


# --- dessin ----------------------------------------------------------------------
def simplifier(points, tolerance):
    """Douglas-Peucker itératif."""
    if len(points) < 3:
        return list(points)
    garder, pile = {0, len(points) - 1}, [(0, len(points) - 1)]
    while pile:
        a, b = pile.pop()
        pire, k = 0.0, -1
        for i in range(a + 1, b):
            d = distance_segment(points[i], points[a], points[b])
            if d > pire:
                pire, k = d, i
        if pire > tolerance:
            garder.add(k)
            pile += [(a, k), (k, b)]
    return [points[i] for i in sorted(garder)]


def distance_segment(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = 0 if n == 0 else max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def releve_proche(projet: Projet, cadre, p) -> str:
    """Relevé de la station la plus proche : le dessin lui sera attaché."""
    pos = projet.reseau.positions(cadre)
    if not pos:
        return ""
    return min(pos, key=lambda k: math.dist(pos[k], p)).split(":", 1)[0]
