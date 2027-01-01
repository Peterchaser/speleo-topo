"""Limite un remplissage à l'intérieur de la galerie.

On trace un remplissage d'un geste large, qui déborde. Les parois découpent ce
contour en morceaux ; il faut garder celui qui est dans la galerie et écarter
les franges extérieures, même quand elles communiquent par le bout ouvert d'une
galerie ou par deux lignes mal jointes.
"""
from __future__ import annotations

import shapely
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.ops import nearest_points, unary_union

PAROIS = {"paroi", "paroi_presumee", "paroi_blocs", "paroi_eboulis", "paroi_argile", "paroi_glace",
          "paroi_concretion"}


def _polygones(g):
    if g.is_empty:
        return []
    if isinstance(g, Polygon):
        return [g]
    return [p for p in getattr(g, "geoms", ()) if isinstance(p, Polygon) and p.area > 0]


def _propre(points):
    p = Polygon(points)
    return p if p.is_valid else shapely.make_valid(p)


def _rayon(p: Polygon) -> float:
    """Rayon du plus grand cercle inscrit : la demi-largeur de la galerie."""
    return shapely.maximum_inscribed_circle(p, tolerance=max(p.length * 1e-3, 1e-9)).length


def _largeur(lignes, zone, defaut):
    """Largeur habituelle de la galerie : distance d'une paroi à celle d'en face."""
    d = []
    for i, l in enumerate(lignes):
        dans = l.intersection(zone)
        if dans.is_empty or len(lignes) < 2:
            continue
        reste = unary_union([m for j, m in enumerate(lignes) if j != i])
        d += [p.distance(reste) for p in (dans.interpolate(k / 24, normalized=True) if dans.geom_type == "LineString"
                                          else l.interpolate(k / 24, normalized=True) for k in range(1, 24))]
    d = sorted(x for x in d if x > 0)
    return d[len(d) // 2] if d else defaut


def _joints(lignes, largeur, taille):
    """Raccords entre deux parois mal jointes, et fermeture du bout ouvert d'une galerie."""
    bouts = [(i, Point(l.coords[k])) for i, l in enumerate(lignes) if not l.is_ring for k in (0, -1)]
    res = []
    for i, b in bouts:
        reste = [m for j, m in enumerate(lignes) if j != i]
        if reste:
            g = unary_union(reste)
            if 1e-9 < b.distance(g) <= .35 * largeur:
                res.append(LineString([b, nearest_points(b, g)[1]]))
                continue
        # bout ouvert : relié au bout de paroi le plus proche, si le choix est réciproque
        proche = lambda i, b: min(((j, c) for j, c in bouts if j != i), key=lambda x: b.distance(x[1]), default=None)
        q = proche(i, b)
        if q and 1e-9 < b.distance(q[1]) <= min(2.5 * largeur, .6 * taille):
            r = proche(*q)
            if r and r[1].equals(b):
                res.append(LineString([b, q[1]]))
    return res


def limiter(contour, parois):
    """`contour` : points du remplissage ; `parois` : polylignes. Renvoie la
    forme (shapely) à remplir."""
    zone = _propre(contour)
    if zone.is_empty or not parois:
        return zone
    x0, y0, x1, y1 = zone.bounds
    taille = max(x1 - x0, y1 - y0)
    boite = zone.buffer(.5 * taille).envelope
    lignes = [l for p in parois if len(p) > 1 and (l := LineString(p)).length > 0 and l.intersects(boite)]
    if not any(l.intersects(zone) for l in lignes):
        return zone
    fin = 2e-4 * taille
    murs = unary_union(lignes)

    def morceaux(m):
        return sorted(_polygones(zone.difference(m.buffer(fin, cap_style="flat"))), key=lambda p: -p.area)
    l = morceaux(murs)
    if not l:
        return zone
    joints = _joints(lignes, _largeur(lignes, zone, 2 * _rayon(l[0])), taille)
    vrais = murs.buffer(4 * fin)
    if joints:
        l = morceaux(unary_union([murs, *joints])) or l
    appui = lambda p: p.exterior.intersection(vrais).length / p.exterior.length  # part du tour posée sur une paroi
    # l'intérieur a des parois des deux côtés, l'extérieur d'un seul ; sans paroi en face, le plus grand morceau
    tenus = [p for p in l if appui(p) > .55]
    if tenus and tenus[0].area > .03 * l[0].area:
        l = tenus + [p for p in l if p not in tenus]
    # un second morceau compte s'il est grand et tenu par deux lignes ; le creux d'un méandre n'en touche qu'une
    touche = lambda p: sum(p.exterior.intersection(m.buffer(4 * fin)).length > .15 * p.exterior.length for m in lignes)
    l = [l[0]] + [p for p in l[1:] if p.area > .25 * l[0].area and appui(p) > .6 and touche(p) > 1]

    gardes = []
    for p in l:
        # une frange extérieure est fine et n'a de paroi que d'un côté ; un couloir étroit en a des deux
        r = _rayon(p)
        coeurs = sorted(_polygones(p.buffer(-.3 * r)), key=lambda q: -q.area)
        if not coeurs:
            continue
        corps = coeurs[0].buffer(.32 * r).intersection(p)
        suite = [q for q in _polygones(p.difference(corps)) if q.area > 1e-4 * p.area]
        change = True
        while change:
            change = False
            for q in list(suite):
                # les coins arrondis par l'opération sont minuscules ; le reste doit être tenu par deux parois
                if q.distance(corps) <= 2 * fin and (q.area < .01 * p.area and _rayon(q) < .12 * r or appui(q) > .6):
                    corps = corps.union(q.buffer(2 * fin)).intersection(p)
                    suite.remove(q)
                    change = True
        corps = max(_polygones(corps), key=lambda q: q.area, default=None)
        if corps is not None:
            gardes.append(corps)
    if not gardes:
        return l[0]
    return MultiPolygon(gardes)
