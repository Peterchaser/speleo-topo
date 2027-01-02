"""Un remplissage reste dans la galerie."""
import math
from dataclasses import replace

import pytest
import shapely
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter

from speleotopo import operations as op
from speleotopo import rendu
from speleotopo.modele import PLAN, Projet
from speleotopo.remplissage import limiter
from test_edition import el
from test_interface import clic, f  # noqa: F401

HAUT = [(x, 4 + 2 * math.sin(x / 6)) for x in range(0, 61, 2)]
BAS = [(x, y - 6) for x, y in HAUT]
LARGE = [(10, -9), (40, -9), (40, 12), (10, 12)]  # geste qui déborde des deux côtés


def galerie(x0, x1):
    return shapely.Polygon([p for p in HAUT if x0 <= p[0] <= x1] + [p for p in BAS if x0 <= p[0] <= x1][::-1])


def conforme(g, attendu, tol=.03):
    return g.symmetric_difference(attendu).area < tol * attendu.area


def test_entre_deux_parois():
    assert conforme(limiter(LARGE, [HAUT, BAS]), galerie(10, 40))


def test_paroi_trouee_ou_mal_jointe():
    """Une paroi en deux morceaux, avec un jour d'1 m : rien ne fuit dehors."""
    a = HAUT[:12]
    b = [(HAUT[12][0] - 1, HAUT[12][1])] + HAUT[12:]
    assert conforme(limiter(LARGE, [a, b, BAS]), galerie(10, 40))


def test_bout_de_galerie_ouvert():
    """Le contour dépasse au-delà de la fin des parois : les franges extérieures ne reviennent pas par là."""
    g = limiter([(-3, -9), (30, -9), (30, 12), (-3, 12)], [HAUT, BAS])
    dehors = g.difference(shapely.Polygon([(-4, -3.5), (-4, 5.5), (0, 4), *HAUT, *BAS[::-1], (0, -2)]))
    assert dehors.area < .06 * g.area and g.intersection(galerie(0, 30)).area > .97 * galerie(0, 30).area


def test_pilier_et_contour_deja_dedans():
    pilier = [(24, 1), (27, 1), (27, 3), (24, 3), (24, 1)]
    g = limiter(LARGE, [HAUT, BAS, pilier])
    assert not g.contains(shapely.Point(25.5, 2)) and abs(g.area - galerie(10, 40).area + 6) < 2
    petit = [(20, 1), (23, 1), (23, 2), (20, 2)]
    assert limiter(petit, [HAUT, BAS]).equals(shapely.Polygon(petit))
    assert limiter(LARGE, []).equals(shapely.Polygon(LARGE))


def test_retrecissement_garde():
    """Une étroiture entre deux salles n'est pas prise pour une frange."""
    h = [(0, 4), (15, 4), (18, .6), (24, .6), (27, 4), (45, 4)]
    b = [(x, -y) for x, y in h]
    g = limiter([(2, -8), (43, -8), (43, 8), (2, 8)], [h, b])
    for p in ((5, 0), (21, 0), (40, 0)):
        assert g.contains(shapely.Point(p))
    assert not g.contains(shapely.Point(21, 3))


def image(projet, cote=900):
    """Dessin au 1:200, 10 pixels par mm, sans les parois."""
    im = QImage(3200, 1200, QImage.Format_RGB32)
    im.fill(Qt.white)
    q = QPainter(im)
    q.scale(10, 10)
    from speleotopo.modele import Vue
    v = Vue("v", PLAN, (30, 1), 200.0, (0, 0), (320, 120))
    rep = rendu.Repere(v.centre, 200, (160, 60))
    rendu.dessiner_contenu(rendu.Peintre(q), projet, v, rep, QRectF(0, 0, 320, 120), rendu.Cache())
    q.end()
    return im, rep


@pytest.mark.parametrize("type_", ["blocs", "sable", "eboulis", "argile", "eau", "neige"])
def test_aucun_symbole_ne_touche_dehors(app, type_):
    """Contrôle sur l'image : pas un pixel de remplissage hors de la galerie."""
    p = Projet()
    p.elements = [el("ligne", HAUT, epaisseur=.05), el("ligne", BAS, epaisseur=.05), el("aire", LARGE, type=type_, ferme=True)]
    im, rep = image(p)
    zone = galerie(0, 60).buffer(.06)
    dedans = dehors = 0
    for y in range(0, 1200, 2):
        for x in range(0, 3200, 2):
            if im.pixelColor(x, y).lightness() < 200:
                if zone.contains(shapely.Point(rep.monde((x / 10, y / 10)))):
                    dedans += 1
                else:
                    dehors += 1
    assert dedans > 100 and dehors == 0
    p.elements[2] = replace(p.elements[2], libre=True)  # case « Ignorer les parois »
    im, rep = image(p)
    a = rep.mm((25, 9.5))
    assert any(im.pixelColor(int(a[0] * 10) + i, int(a[1] * 10) + j).lightness() < 200
               for i in range(-60, 60) for j in range(-60, 60, 2))


def test_suit_la_paroi_et_cache(app):
    p, c = Projet(), rendu.Cache()
    p.elements = [el("ligne", HAUT), el("ligne", BAS), el("aire", LARGE, type="blocs", ferme=True)]
    _, a = c.remplissage(p, p.elements[2])
    assert c.remplissage(p, p.elements[2])[1] is a  # pas recalculé à chaque affichage
    p.elements[0] = replace(p.elements[0], points=tuple((x, y + 2) for x, y in HAUT))
    _, b = c.remplissage(p, p.elements[2])
    assert b.area > a.area + 50


def test_geste_dans_la_fenetre(f):  # noqa: F811
    f.projet.elements += [el("ligne", HAUT), el("ligne", BAS)]
    f.actualiser()
    f.modele.ajuster()
    m = f.modele
    f.activer("aire", "blocs")
    for q in LARGE:
        clic(m, m.pixel(q))
    clic(m, m.pixel(LARGE[-1]), Qt.RightButton)
    e = f.projet.elements[-1]
    m.grab()
    g = m.cache.remplissage(f.projet, e)[1]
    assert e.type == "blocs" and not e.libre and g.difference(galerie(0, 60)).area < .5
    b = rendu.emprise(f.projet, PLAN)
    f._ajouter_planche(op.planche_detail(f.projet, PLAN, b, "x"))
    f.feuille.grab()


# galerie relevée sur une capture d'écran (pixels) : méandre, bout ouvert, embranchement
MUR_A = [(155, 57), (195, 90), (207, 107), (230, 97), (257, 96), (260, 115), (248, 155), (258, 200), (310, 265),
    (400, 338), (460, 375), (474, 405), (474, 453), (420, 458), (406, 480), (435, 536), (486, 552), (518, 518),
    (552, 510), (577, 494), (560, 466), (530, 425), (530, 378), (555, 371), (625, 371), (700, 380), (775, 392),
    (745, 417), (702, 413), (692, 427), (710, 438), (757, 438), (772, 454), (838, 454), (930, 502), (985, 525),
    (1018, 605), (1105, 735), (1122, 780), (1195, 843), (1230, 830), (1295, 826), (1330, 798), (1432, 770), (1475,
    800), (1540, 830), (1560, 850), (1660, 900), (1690, 940), (1790, 992), (1889, 1043)]
MUR_B = [(98, 90), (200, 260), (330, 450), (437, 580), (480, 586), (630, 531), (680, 535), (720, 517), (750, 520),
    (800, 575), (960, 740), (975, 770), (975, 800), (1040, 895), (1110, 955), (1238, 992), (1178, 1050), (1242,
    1032), (1275, 1075), (1335, 1130), (1380, 1195), (1437, 1265), (1445, 1308), (1540, 1340)]
MUR_C = [(1889, 1180), (1855, 1125), (1710, 1030), (1640, 1010), (1560, 975), (1480, 905), (1432, 880), (1385, 895),
    (1320, 930), (1293, 990), (1310, 1017), (1370, 1108), (1425, 1155), (1480, 1260), (1525, 1303), (1605, 1235),
    (1740, 1340)]
SABLE = [(90, 60), (240, 40), (290, 160), (330, 300), (500, 370), (790, 370), (800, 420), (740, 470), (740, 520),
    (600, 590), (440, 600), (250, 360), (110, 190)]
BLOCS = [(750, 460), (930, 460), (1060, 540), (1130, 760), (1120, 900), (1000, 890), (960, 780), (760, 560)]
BLOCS2 = [(1320, 930), (1330, 760), (1440, 760), (1700, 880), (1889, 1010), (1889, 1150), (1700, 1050), (1480, 940)]


@pytest.mark.parametrize("geste,dedans,dehors", [
    (SABLE, [(150, 120), (300, 360), (420, 420), (480, 570), (640, 450), (740, 400)],
     [(507, 390), (507, 480), (790, 400), (555, 580), (128, 190), (230, 70), (280, 170)]),
    (BLOCS, [(860, 560), (940, 660), (1040, 780)], [(940, 480), (1060, 560), (830, 640)]),
    (BLOCS2, [(1430, 830), (1600, 930), (1760, 1020)], [(1345, 780), (1700, 905), (1500, 950), (1600, 1040)])])
def test_galerie_reelle(geste, dedans, dehors):
    g = limiter(geste, [MUR_A, MUR_B, MUR_C])
    assert all(g.contains(shapely.Point(q)) for q in dedans)
    assert not any(g.contains(shapely.Point(q)) for q in dehors)
    # un geste deux fois plus large, ou tourné, donne le même résultat
    large = shapely.Polygon(geste).buffer(40).exterior.coords
    a = limiter(large, [MUR_A, MUR_B, MUR_C])
    assert not any(a.contains(shapely.Point(q)) for q in dehors) and all(a.contains(shapely.Point(q)) for q in dedans)


def test_taille_des_symboles(app):
    from speleotopo.remplissage import PAROIS
    assert "paroi" in PAROIS
    contours = []
    for t in (.5, 1.0, 2.0):
        p = Projet()
        p.elements = [el("aire", [(5, -12), (55, -12), (55, 14), (5, 14)], type="blocs", ferme=True, taille=t)]
        im, _ = image(p)
        n = 0
        for y in range(0, 1200, 12):  # contours traversés le long de lignes horizontales
            noir = [im.pixelColor(x, y).lightness() < 160 for x in range(3200)]
            n += sum(v and not u for u, v in zip(noir, noir[1:]))
        contours.append(n)
    assert contours[0] > 1.4 * contours[1] > 1.4 * 1.4 * contours[2] > 0  # plus gros, donc moins nombreux
