import math

import cv2
import numpy as np
import pytest

from speleotopo import operations as op
from speleotopo import vectoriser as vec
from speleotopo.modele import PLAN, Projet, Scan


def paroi(dy, n=400):
    x = np.linspace(260, 1500, n)
    return np.stack([x, 560 + 120 * np.sin(x / 190) + 25 * np.sin(x / 47) + dy], 1)


def plan(penche=0.0, bruit=True, ep=3):
    """Plan fictif : galerie, lac hachuré, galets, texte, cadre, cartouche, et
    un rectangle de renvoi posé sur la galerie. Dessiné en 4x puis réduit."""
    k = 4
    im = np.full((1200 * k, 1800 * k), 255, np.uint8)
    lig = lambda p, e=ep, f=False: cv2.polylines(im, [np.round(np.array(p) * k).astype(np.int32).reshape(-1, 1, 2)], f, 0,
                                                 int(e * k), cv2.LINE_AA)
    rec = lambda a, b, c, d, e=ep: lig([(a, b), (c, b), (c, d), (a, d)], e, True)
    murs = [paroi(-30), paroi(30)]
    for m in murs:
        lig(m)
    for x in range(600, 660, 9):  # hachures
        y = np.interp(x, murs[0][:, 0], murs[0][:, 1])
        lig([(x, y), (x, y + 60)], 2)
    for x, y in ((900, 0), (920, 12), (935, -8)):
        cv2.circle(im, (x * k, int((np.interp(x, murs[0][:, 0], murs[0][:, 1]) + 30 + y) * k)), 6 * k, 0, 2 * k, cv2.LINE_AA)
    cv2.putText(im, "P12 CASCADE", (700 * k, 340 * k), cv2.FONT_HERSHEY_SIMPLEX, .8 * k, 0, int(2.5 * k), cv2.LINE_AA)
    rec(40, 40, 1760, 1160, 4)
    rec(1250, 80, 1700, 300)
    cv2.putText(im, "GROTTE FICTIVE", (1290 * k, 200 * k), cv2.FONT_HERSHEY_SIMPLEX, 1.2 * k, 0, 3 * k, cv2.LINE_AA)
    rec(1000, 400, 1150, 760, 2)
    im = cv2.resize(im, (1800, 1200), interpolation=cv2.INTER_AREA)
    M = cv2.getRotationMatrix2D((900, 600), penche, 1)
    if penche:
        im = cv2.warpAffine(im, M, (1800, 1200), flags=cv2.INTER_CUBIC, borderValue=255)
        murs = [m @ M[:, :2].T + M[:, 2] for m in murs]
    if bruit:
        r = np.random.default_rng(1)
        ombre = np.linspace(0, 45, 1800)[None]
        im = cv2.GaussianBlur(im, (3, 3), 0) * .8 + 40 - ombre + r.normal(0, 9, im.shape)
        for x, y in r.integers(60, 1100, (150, 2)):
            im[y, x] = 60  # poussières
    return np.clip(im, 0, 255).astype(np.uint8), murs


def distances(points, ligne):
    fin = np.stack([np.interp(np.linspace(0, 1, 6000), np.linspace(0, 1, len(ligne)), ligne[:, a]) for a in (0, 1)], 1)
    return np.sqrt(((np.asarray(points)[:, None] - fin[None]) ** 2).sum(-1)).min(1)


def densifier(p, pas=3):
    r = []
    for a, b in zip(p, p[1:]):
        n = max(1, int(math.dist(a, b) / pas))
        r += [(a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n) for t in range(n)]
    return np.array(r + [p[-1]])


@pytest.mark.parametrize("penche", [-2, 0, .7, 1.5])
def test_precision_des_parois(penche):
    im, murs = plan(penche)
    r = vec.analyser(im)
    traits = vec.choisir(r)
    parois = [densifier(t.points) for t in traits if t.classe == "paroi"]
    for m in murs:
        d = np.min([distances(m, p) for p in parois], axis=0)
        assert np.median(d) < .4 and np.percentile(d, 95) < 1.2  # pixels : aussi fin que le trait
        assert d.max() < 8  # paroi complète, sans trou
    for p in parois:  # et rien d'inventé, ni cadre ni encadré
        assert np.median(np.minimum(*(distances(p, m) for m in murs))) < 1
    largeurs = [t.largeur for t in traits if t.classe == "paroi"]
    assert all(2.2 < l < 4 for l in largeurs)  # trait de 3 px
    assert len(parois) <= 6 and r.fidelite > .95 and r.justesse > .98


@pytest.mark.parametrize("penche", [-2, 0, .7, 1.5])
def test_cadre_et_encadres(penche):
    im, _ = plan(penche)
    r = vec.analyser(im)
    assert sorted(e.exclu for e in r.encadres) == [False, True]  # renvoi gardé, cartouche ignoré
    traits = vec.choisir(r)
    xy = np.array([p for t in traits for p in t.points])
    assert xy[:, 0].min() > 200 and xy[:, 0].max() < 1560 and xy[:, 1].min() > 300 and xy[:, 1].max() < 900
    # « P12 CASCADE » : des lettres peuvent se toucher, mais tout le mot est là
    ecr = [t for t in traits if t.classe == "ecriture"]
    x = [q[0] for t in ecr for q in t.points]
    assert 6 <= len(ecr) <= 11 and 145 < max(x) - min(x) < 175
    assert not any(t.classe == "ecriture" for t in vec.choisir(r, ecritures=False))
    cartouche = next(e for e in r.encadres if e.exclu)
    cartouche.exclu = False
    assert len(vec.choisir(r)) > len(traits) + 10
    cartouche.exclu = True
    assert len(vec.choisir(r, exclusions=[(0, 0, 1800, 1200)])) == 0


def test_details_gardes():
    im, murs = plan(0)
    traits = [t for t in vec.choisir(vec.analyser(im)) if t.classe in ("trait", "aplat")]
    hach = [t for t in traits if all(595 < x < 665 for x, _ in t.points)]
    assert len(hach) >= 6  # hachures du lac séparées
    assert sum(t.ferme and all(885 < x < 950 for x, _ in t.points) for t in traits) == 3  # galets


def test_image_vide_ou_noire():
    assert not vec.analyser(np.full((300, 400), 255, np.uint8)).traits
    vec.analyser(np.zeros((300, 400), np.uint8))
    vec.analyser(np.random.default_rng(0).integers(0, 255, (200, 200)).astype(np.uint8))


def test_lettre_trouee_reste_trouee():
    m = np.zeros((60, 60), np.uint8)
    cv2.circle(m, (30, 30), 20, 255, 6)
    (c,) = vec._contours(m)
    img = np.zeros((60, 60), np.uint8)
    cv2.fillPoly(img, [np.round(c).astype(np.int32)], 255)
    assert img[30, 30] == 0 and img[30, 50] == 255


def test_recalage_entraine_le_dessin():
    p = Projet()
    s = Scan("s", "s", "s", (1.0, 0.0, 0.0, 0.0))
    p.scans.append(s)
    p.elements += op.elements_du_scan(p, s, [vec.Trait([(0, 0), (100, 0)], "paroi")])
    t = op.caler_par_echelle((0, 0), (100, 0), 50, ((0, 0), (10, 0)))
    p.recaler_scan("s", t)
    (a, b) = p.elements[0].points
    assert math.dist(a, (0, 0)) < 1e-9 and math.dist(b, (0, 50)) < 1e-9
    nom = op.ajouter_cheminement(p, [(0, 0), (0, 50)], scan_id="s")
    assert p.elements[0].releve == nom


def test_planche_sans_squelette():
    p = Projet()
    s = Scan("s", "s", "s", (1.0, 0.0, 0.0, 0.0))
    p.elements += op.elements_du_scan(p, s, [vec.Trait([(0, 0), (100, 40)], "paroi")])
    v = op.planche_squelette(p, cadre=PLAN).vues[0]
    assert v.dessin and abs(v.centre[0] - 50) < 1e-6
