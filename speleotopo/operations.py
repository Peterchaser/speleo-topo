"""Opérations de haut niveau, indépendantes de l'interface."""
from __future__ import annotations

import cmath
import math
from dataclasses import replace

import shapely

from . import rendu, reseau
from .modele import (COUPE, ECHELLE_TAILLES, PLAN, Element, Fixe, Lien, Planche, Projet, Releve, Scan, Visee, Vue, cle, est_plan, nom_cadre,
                     nouvel_id, redresser)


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
            plus["taille"] = e.taille * k
    return replace(e, points=tuple((c.real, c.imag) for c in z), **plus)


def boite(elements, echelle):
    """(xmin, ymin, xmax, ymax) en mètres, textes et symboles compris."""
    xs, ys = [], []
    for e in elements:
        pts = rendu.contour_texte(e) if e.genre == "texte" else e.points
        if e.genre == "point":
            r = 1.5 * max(e.taille * ECHELLE_TAILLES, rendu.LISIBLE * echelle) / 1000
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
        cadre, "Coupe projetée d'ensemble"), f, paysage, legende=not projet.reseau.pos)
    z = rendu.zone_dessin(pl)
    nom = "Plan" if est_plan(cadre) else "Coupe projetée" if cadre == "projection" else nom_cadre(cadre)
    v = Vue(nouvel_id(), cadre, ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), e, (z.x(), z.y()),
            (z.width(), z.height() - 8), nom,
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


def visibles(projet: Projet, v: Vue) -> list:
    """Éléments qu'une vue montre, même en partie."""
    l, h = v.dim[0] * v.echelle / 2000, v.dim[1] * v.echelle / 2000
    x0, y0, x1, y1 = v.centre[0] - l, v.centre[1] - h, v.centre[0] + l, v.centre[1] + h
    caches, res = set(v.caches), []
    for e in projet.elements:
        if e.cadre == v.cadre and e.id not in caches:
            xs, ys = [p[0] for p in e.points], [p[1] for p in e.points]
            if min(xs) <= x1 and max(xs) >= x0 and min(ys) <= y1 and max(ys) >= y0:
                res.append(e)
    return res


def dans_zone(projet: Projet, v: Vue, zone) -> set:
    """Éléments visibles dont l'essentiel est dans ce rectangle (en mètres)."""
    x0, y0, x1, y1 = zone
    res = set()
    for e in visibles(projet, v):
        n = sum(x0 <= x <= x1 and y0 <= y <= y1 for x, y in e.points)
        if n >= .8 * len(e.points):
            res.add(e.id)
    return res


def _traverse(e: Element, zone) -> bool:
    """Vrai si le tracé passe vraiment dans le rectangle, et pas seulement son encombrement."""
    pts = e.points + ((e.points[0],) if e.ferme else ())
    g = shapely.LineString(pts) if len(pts) > 1 else shapely.Point(pts[0])
    return g.intersects(shapely.box(*zone))


def _recadrer(projet: Projet, pl: Planche, v: Vue, elements) -> tuple:
    """(vue, decor) : cadre resserré sur ces éléments, sans que rien ne bouge sur la feuille."""
    b, r = boite(elements, v.echelle), rendu.repere_vue(v)
    avant = rendu.rect_vue(v)
    a, c = r.mm((b[0], b[3])), r.mm((b[2], b[1]))
    m = 3.0  # mm de blanc autour
    x0, y0 = max(a[0] - m, avant.left()), max(a[1] - m, avant.top())
    x1, y1 = min(c[0] + m, avant.right()), min(c[1] + m, avant.bottom())
    if x1 - x0 < 15:
        x0, x1 = (x0 + x1) / 2 - 7.5, (x0 + x1) / 2 + 7.5
    if y1 - y0 < 15:
        y0, y1 = (y0 + y1) / 2 - 7.5, (y0 + y1) / 2 + 7.5
    n = replace(v, centre=r.monde(((x0 + x1) / 2, (y0 + y1) / 2)), pos=(x0, y0), dim=(x1 - x0, y1 - y0))
    # titre, barre et rose déplacés à la main restent où ils sont
    glisse = {"titre": (avant.left() - x0, avant.bottom() - y1), "echelle": (avant.right() - x1, avant.bottom() - y1),
              "nord": (avant.right() - x1, avant.top() - y0)}
    decor = []
    for nom_decor, dx, dy, grandeur in pl.decor:
        nom, _, vue = nom_decor.partition(":")
        g = glisse.get(nom, (0, 0)) if vue == v.id else (0, 0)
        decor.append((nom_decor, dx + g[0], dy + g[1], grandeur))
    return n, tuple(decor)


def isoler(projet: Projet, vue_id: str, ids) -> str:
    """Sort des éléments d'une vue pour les mettre dans la leur, au même endroit de
    la feuille. Le dessin lui-même ne change pas. Renvoie l'id de la nouvelle vue."""
    pl, v = next((p, v) for p, v in projet.toutes_vues() if v.id == vue_id)
    vus = visibles(projet, v)
    partent = [e for e in vus if e.id in set(ids)]
    restent = [e for e in vus if e.id not in set(ids)]
    if not partent:
        raise ValueError("Aucun dessin entier dans ce rectangle. L'entourer plus largement.")
    if not restent:
        raise ValueError("Ce rectangle prend tout le contenu de la vue : il n'y a rien à séparer.")
    if v.parent and not v.repere:  # le repère du détail garde sa taille sur la vue d'ensemble
        l, h = v.dim[0] * v.echelle / 2000, v.dim[1] * v.echelle / 2000
        v = replace(v, repere=(v.centre[0] - l, v.centre[1] - h, v.centre[0] + l, v.centre[1] + h))
    partis = {e.id for e in partent}
    nouvelle = replace(v, id=nouvel_id(), titre="", parent="", repere=(), isolee=True,
                       squelette=v.squelette and not projet.reseau.pos,
                       caches=v.caches + tuple(e.id for e in projet.elements if e.cadre == v.cadre
                                               and e.id not in partis and e.id not in v.caches))
    nouvelle, _ = _recadrer(projet, pl, nouvelle, partent)
    reste, decor = replace(v, isolee=True, caches=v.caches + tuple(partis)), pl.decor
    if not (v.scans or (v.squelette and projet.reseau.pos)):
        reste, decor = _recadrer(projet, pl, reste, restent)
    # une rose par feuille suffit, et le dessin isolé est souvent une coupe
    decor += (("nord:" + nouvelle.id, 0.0, 0.0, 0.0),)
    projet.remplacer("planches", pl.id, replace(
        pl, decor=decor, vues=tuple(reste if w.id == v.id else w for w in pl.vues) + (nouvelle,)))
    for _, w in projet.toutes_vues():  # un détail suit le dessin qu'il agrandit
        if w.parent == v.id and (w.repere or w.cadre == v.cadre):
            l, h = w.dim[0] * w.echelle / 2000, w.dim[1] * w.echelle / 2000
            z = w.repere or (w.centre[0] - l, w.centre[1] - h, w.centre[0] + l, w.centre[1] + h)
            m = visibles(projet, replace(v, centre=((z[0] + z[2]) / 2, (z[1] + z[3]) / 2),
                                         dim=((z[2] - z[0]) * 1000 / v.echelle, (z[3] - z[1]) * 1000 / v.echelle)))
            m = [e for e in m if _traverse(e, z)]
            if m and all(e.id in partis for e in m):
                remplacer_vue(projet, replace(w, parent=nouvelle.id))
    return nouvelle.id


def repartir(projet: Projet, nouveaux, sauf=""):
    """Entre vues séparées d'un même dessin, un élément neuf n'apparaît que dans
    celles qui montrent son plus proche voisin. `sauf` : vue où l'on dessine."""
    if not nouveaux:
        return
    vues = [v for _, v in projet.toutes_vues() if v.isolee and v.id != sauf and v.cadre == nouveaux[0].cadre]
    if not vues:
        return
    ids = {e.id for e in nouveaux}
    x, y = nouveaux[0].points[0]
    voisin = min((e for e in projet.elements if e.cadre == nouveaux[0].cadre and e.id not in ids), default=None,
                 key=lambda e: min((p[0] - x) ** 2 + (p[1] - y) ** 2 for p in e.points))
    for v in vues:
        if voisin and voisin.id in v.caches:
            remplacer_vue(projet, replace(v, caches=v.caches + tuple(ids)))


def vue_des_elements(projet: Projet, ids, pl: Planche, titre="", echelle=None) -> Vue:
    """Vue qui ne montre que ces éléments, à la plus grande échelle usuelle qui
    tient sur la feuille. Elle leur reste liée : modifier le dessin la met à jour."""
    ids = set(ids)
    l = [e for e in projet.elements if e.id in ids]
    if not l:
        raise ValueError("Rien à montrer : ce dessin est vide.")
    if len({e.cadre for e in l}) > 1:
        raise ValueError("Ces éléments viennent de plusieurs espaces de dessin.")
    b = boite(l, echelle or 200)
    m = .02 * max(b[2] - b[0], b[3] - b[1], .5)
    larg, haut = b[2] - b[0] + 2 * m, b[3] - b[1] + 2 * m
    z = rendu.zone_dessin(pl)
    place = .6 if pl.vues else 1.0  # laisser de la place aux vues déjà posées
    if not echelle:
        mini = max(larg * 1000 / (z.width() * place), haut * 1000 / ((z.height() - 8) * place))
        echelle = next((float(e) for e in rendu.ECHELLES if e >= mini), arrondir_echelle(mini * 1.05))
    dim = (max(larg * 1000 / echelle, 15.0), max(haut * 1000 / echelle, 15.0))
    c = z.center()
    v = Vue(nouvel_id(), l[0].cadre, ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), echelle,
            (c.x() - dim[0] / 2, max(z.top(), c.y() - 4 - dim[1] / 2)), dim, titre)
    return replace(v, caches=tuple(e.id for e in visibles(projet, v) if e.id not in ids))


def planche_des_elements(projet: Projet, ids, titre, format_=None, echelle=None) -> Planche:
    ids = set(ids)
    b = boite([e for e in projet.elements if e.id in ids], echelle or 200)
    if not b:
        raise ValueError("Rien à montrer : ce dessin est vide.")
    f, paysage, e = rendu.choisir_page((b[2] - b[0]) * 1.05 + .5, (b[3] - b[1]) * 1.05 + .5, format_, echelle)
    pl = Planche(nouvel_id(), titre, f, paysage)
    return replace(pl, vues=(vue_des_elements(projet, ids, pl, titre, float(e)),))


def dessins(projet: Projet) -> list:
    """Ce qu'on peut montrer sur une planche : [(nom, ids)], du plus utile au plus large."""
    res, noms = [], {s.id: s.nom for s in projet.scans}
    for c in projet.cadres():
        l = [e for e in projet.elements if e.cadre == c]
        if not l:
            continue
        ou = "" if c == PLAN else f" ({nom_cadre(c)})"
        groupes = {}
        for e in l:
            if e.groupe:
                groupes.setdefault(e.groupe, []).append(e)
        grands = {g: m for g, m in groupes.items() if len(m) > 2}
        dans = {e.id for m in grands.values() for e in m}
        sources = {e.scan for e in l if e.scan in noms}
        for s in sorted(sources, key=lambda s: noms[s]):
            ids = [e.id for e in l if e.scan == s and e.id not in dans]
            if ids and len(ids) < len(l):
                res.append((f"Dessin du scan « {noms[s]} »" + (", sans les blocs groupés" if grands else "") + ou, ids))
        for m in grands.values():
            t = max((e for e in m if e.genre == "texte"), key=lambda e: e.hauteur or e.taille, default=None)
            nom = f"« {t.texte.splitlines()[0][:40]} »" if t and t.texte else f"de {len(m)} éléments"
            res.append((f"Bloc {nom}{ou}", [e.id for e in m]))
        res.append((f"Tout l'espace « {nom_cadre(c)} »", [e.id for e in l]))
    return res


def coller_elements(projet: Projet, elements, cadre, decalage=(0.0, 0.0), centre=None) -> list:
    """Copies indépendantes, avec leurs propres identifiants et groupes."""
    d = complex(*decalage)
    if centre:
        b = boite(elements, 200)
        d = complex(centre[0] - (b[0] + b[2]) / 2, centre[1] - (b[1] + b[3]) / 2)
    connus, groupes = {r.nom for r in projet.releves}, {}
    return [replace(transformer(e, 1 + 0j, d), id=nouvel_id(), cadre=cadre,
                    releve=e.releve if e.cadre == cadre and e.releve in connus else "",
                    scan=e.scan if e.cadre == cadre else "",
                    groupe=groupes.setdefault(e.groupe, nouvel_id()) if e.groupe else "") for e in elements]


def separer(projet: Projet, ids, nom) -> str:
    """Déplace des éléments dans leur propre espace de dessin. Les vues qui ne
    montraient qu'eux les suivent ; les planches ne changent pas d'aspect."""
    ids = set(ids)
    source = {e.cadre for e in projet.elements if e.id in ids}
    if len(source) != 1:
        raise ValueError("Sélectionner d'abord des éléments d'un même espace de dessin.")
    source = source.pop()
    cadre = projet.cadre_libre(nom, source)
    suivent = set()
    for _, v in projet.toutes_vues():
        if v.cadre == source:
            vus = {e.id for e in visibles(projet, v)}
            if vus and vus <= ids:
                suivent.add(v.id)
    changees = {v.id for _, v in projet.toutes_vues() if v.id in suivent}
    # un détail repéré par sa propre zone garde son rectangle si seul l'un des deux change d'espace
    for p, v in projet.toutes_vues():
        parent = next((w for _, w in projet.toutes_vues() if w.id == v.parent), None)
        if parent and not v.repere and parent.cadre == v.cadre and (parent.id in changees) != (v.id in changees):
            l, h = v.dim[0] * v.echelle / 2000, v.dim[1] * v.echelle / 2000
            remplacer_vue(projet, replace(v, repere=(v.centre[0] - l, v.centre[1] - h, v.centre[0] + l,
                                                      v.centre[1] + h)))
    # un scan dont tout le dessin part le suit ; sinon le dessin s'en détache
    restent = {e.scan for e in projet.elements if e.id not in ids}
    partent = {e.scan for e in projet.elements if e.id in ids} - restent - {""}
    projet.scans = [replace(s, cadre=cadre, releve="") if s.id in partent and s.cadre == source else s
                    for s in projet.scans]
    projet.elements = [replace(e, cadre=cadre, releve="", scan=e.scan if e.scan in partent else "")
                       if e.id in ids else e for e in projet.elements]
    if source in projet.echelles:
        projet.echelles[cadre] = projet.echelles[source]
    for _, v in projet.toutes_vues():
        if v.id in changees:
            remplacer_vue(projet, replace(v, cadre=cadre, caches=()))
    return cadre


def vue_calee(projet: Projet, v: Vue) -> bool:
    """Faux si la vue montre un scan dont la vraie taille est inconnue : son
    échelle serait inventée."""
    flous = {s.id for s in projet.scans if s.cale is False}
    if not flous:
        return True
    l, h = v.dim[0] * v.echelle / 2000, v.dim[1] * v.echelle / 2000
    caches = set(v.caches)
    return not any(e.scan in flous and e.cadre == v.cadre and e.id not in caches
                   and any(abs(x - v.centre[0]) <= l and abs(y - v.centre[1]) <= h for x, y in e.points[:1])
                   for e in projet.elements)


def recaler(projet: Projet, scan_id: str, transfo):
    """Cale un scan. Les vues qui ne montrent que lui gardent leur aspect sur
    les planches ; c'est l'échelle annoncée qui devient juste."""
    s = next(s for s in projet.scans if s.id == scan_id)
    A, B = complex(*s.transfo[:2]), complex(*s.transfo[2:])
    C, D = complex(*transfo[:2]), complex(*transfo[2:])
    k = C / A
    f = lambda x, y: (k * (complex(x, y) - B) + D)
    suivent = {v.id for _, v in projet.toutes_vues() if v.cadre == s.cadre
               and (m := visibles(projet, v)) and all(e.scan == scan_id for e in m)}
    if all(e.scan == scan_id for e in projet.elements if e.cadre == s.cadre):  # les textes à venir suivent aussi
        projet.echelles[s.cadre] = projet.echelle_dessin(s.cadre) * abs(k)
    projet.recaler_scan(scan_id, transfo)
    _suivre(projet, suivent, f, abs(k))


def _suivre(projet, suivent, f, k):
    """Applique aux vues, et aux repères posés dessus, le changement de taille de leur dessin."""
    for _, v in projet.toutes_vues():
        n = v
        if v.id in suivent:
            c = f(*v.centre)
            n = replace(n, centre=(c.real, c.imag), echelle=v.echelle * k)
        if v.repere and v.parent in suivent:
            a, b = f(*v.repere[:2]), f(*v.repere[2:])
            n = replace(n, repere=(min(a.real, b.real), min(a.imag, b.imag), max(a.real, b.real), max(a.imag, b.imag)))
        if n is not v:
            remplacer_vue(projet, n)


def remplacer_vue(projet: Projet, n: Vue):
    projet.planches = [replace(p, vues=tuple(n if v.id == n.id else v for v in p.vues))
                       if any(v.id == n.id for v in p.vues) else p for p in projet.planches]


def donner_taille_reelle(projet: Projet, ids, k: float, nom: str) -> str:
    """Agrandit un dessin d'un facteur k pour que ses mètres soient vrais. S'il
    partage son espace avec d'autres, il en est d'abord séparé. Sur les
    planches, rien ne bouge : c'est l'échelle annoncée qui devient juste."""
    ids = set(ids)
    cadre = next(e.cadre for e in projet.elements if e.id in ids)
    if any(e.cadre == cadre and e.id not in ids for e in projet.elements) or cadre in (PLAN, COUPE):
        cadre = separer(projet, ids, nom)
    b = boite([e for e in projet.elements if e.cadre == cadre], 200)
    c = complex((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    A, B = complex(k), c * (1 - k)
    projet.echelles[cadre] = projet.echelle_dessin(cadre) * k
    projet.elements = [transformer(e, A, B) if e.cadre == cadre else e for e in projet.elements]
    for i, s in enumerate(projet.scans):
        if s.cadre == cadre:
            a, d = A * complex(*s.transfo[:2]), A * complex(*s.transfo[2:]) + B
            projet.scans[i] = replace(s, transfo=(a.real, a.imag, d.real, d.imag), cale=True)
    _suivre(projet, {v.id for _, v in projet.toutes_vues() if v.cadre == cadre}, lambda x, y: A * complex(x, y) + B, k)
    return cadre


def sans_points(e: Element, indices, trou=False) -> list:
    """Retire des points d'une ligne. Les voisins se rejoignent ; avec `trou`,
    le morceau effacé laisse un vide et la ligne est coupée."""
    indices = set(indices)
    mini = 3 if e.genre == "aire" else 2
    if not trou or e.genre == "aire":
        pts = tuple(p for i, p in enumerate(e.points) if i not in indices)
        if len(pts) < mini:
            return []
        return [replace(e, points=pts, ferme=e.ferme and len(pts) > 2)]
    pts = list(enumerate(e.points))
    if e.ferme:  # commencer juste après un trou, pour ne pas couper à l'ancien point de départ
        d = min(indices)
        pts = pts[d:] + pts[:d]
    morceaux, suite = [], []
    for i, p in pts:
        if i in indices:
            morceaux.append(suite)
            suite = []
        else:
            suite.append(p)
    morceaux.append(suite)
    res = [replace(e, points=tuple(m), ferme=False) for m in morceaux if len(m) >= 2]
    return [res[0]] + [replace(x, id=nouvel_id()) for x in res[1:]] if res else []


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
