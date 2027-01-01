"""Transformation d'un plan scanné en lignes vectorielles.

Étapes : encre -> cadres et encadrés -> aplats -> squelette des traits ->
polylignes prolongées aux croisements -> lissage -> tri (paroi, trait, écriture).
Toutes les coordonnées rendues sont en pixels de l'image d'origine.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import cv2
import numpy as np

CIBLE_TRAIT = 4.0  # épaisseur de trait visée, en pixels de travail
MAX_PIXELS = 90e6


@dataclass
class Trait:
    points: list  # pixels de l'image d'origine
    classe: str  # paroi, trait, tirets, ecriture, aplat, masque, texte
    ferme: bool = False
    couleur: str = ""  # vide = noir
    largeur: float = 0.0  # épaisseur du trait
    texte: str = ""  # pour un texte : points = début de la ligne de base
    angle: float = 0.0  # degrés, sens horaire
    hauteur: float = 0.0  # d'une majuscule
    etendue: float = 0.0  # longueur du texte
    bloc: int = 0  # numéro de l'encadré gardé d'où il vient


@dataclass
class Encadre:
    rect: tuple  # x0, y0, x1, y1
    exclu: bool = True  # contenu ignoré (cartouche, vue annexe)
    annexe: bool = True  # indépendant du dessin ; faux pour un rectangle de renvoi posé sur la galerie


@dataclass
class Analyse:
    traits: list = field(default_factory=list)
    encadres: list = field(default_factory=list)
    epaisseur: float = 0.0  # trait médian, pixels d'origine
    fidelite: float = 0.0  # part de l'encre retenue recouverte par les lignes
    justesse: float = 0.0  # part des lignes posées sur de l'encre


def epaisseur_trait(encre) -> float:
    """Largeur moyenne des traits fins : surface d'encre / longueur du squelette,
    sans les grandes surfaces noires."""
    d = cv2.distanceTransform(encre, cv2.DIST_L2, 5)
    sk = cv2.ximgproc.thinning(encre) > 0
    if not sk.any():
        return 1.0
    gros = cv2.dilate(((d > 3 * np.median(d[sk]) + 1) * 255).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    fin = sk & ~gros
    return float(np.count_nonzero((encre > 0) & ~gros) / max(np.count_nonzero(fin), 1)) if fin.any() else 1.0


def binariser(gris, sensibilite=0.5, trait=None):
    """Encre = nettement plus sombre que le papier alentour (255 / 0). Avec
    `trait` (épaisseur connue), un pixel doit aussi être plus sombre que son
    voisinage immédiat : les boucles des lettres et les hachures restent ouvertes."""
    h, l = gris.shape
    k = max(15, min(h, l) // 40) | 1
    petit = cv2.resize(gris, None, fx=.25, fy=.25, interpolation=cv2.INTER_AREA)
    kp = max(5, k // 4) | 1
    papier = cv2.medianBlur(cv2.dilate(petit, np.ones((kp, kp), np.uint8)), min(kp, 255) | 1)
    papier = cv2.resize(papier, (l, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    rel = np.clip(gris.astype(np.float32) / np.maximum(papier, 30), 0, 1)
    seuil = 0.55 + 0.5 * float(np.clip(sensibilite, 0, 1))
    encre = rel < seuil
    if trait:
        w = int(round(4 * trait)) | 1
        encre &= (rel < cv2.blur(rel, (w, w)) - .015) | (rel < .4)
    return (encre * 255).astype(np.uint8)


def analyser(gris, sensibilite=0.5, mini=1.0, couleurs=None) -> Analyse:
    """`gris` : image 8 bits ; `couleurs` : la même en BGR. `mini` : taille des plus petits détails gardés,
    en multiples de l'épaisseur du trait."""
    res = Analyse()
    brut = binariser(gris, sensibilite)
    if not brut.any():
        return res
    f = float(np.clip(CIBLE_TRAIT / max(epaisseur_trait(brut), .5), .25, 3.0))
    f = min(f, math.sqrt(MAX_PIXELS / gris.size))
    g = gris
    if abs(f - 1) > .15:
        g = cv2.resize(gris, None, fx=f, fy=f, interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_CUBIC)
    else:
        f = 1.0
    encre = binariser(g, sensibilite, CIBLE_TRAIT)
    if not encre.any():
        return res
    e = float(np.clip(epaisseur_trait(encre), 2.0, 12.0))
    res.epaisseur = e / f

    encre = _nettoyer(encre, e, mini)
    lignes_cadre, encadres, dehors, bord = _cadres(encre, e)
    travail = encre.copy()
    travail[(lignes_cadre > 0) | dehors] = 0
    _retirer_ombres(travail, e)
    if bord:
        _vider_marge(travail, dehors, e)
    couches = [(travail, e)]
    if couleurs is not None:  # chaque encre à part : une flèche bleue posée sur une paroi reste entière
        chroma = np.ptp(couleurs, axis=2)
        if f != 1:
            chroma = cv2.resize(chroma, (travail.shape[1], travail.shape[0]), interpolation=cv2.INTER_LINEAR)
        teinte = np.where((travail > 0) & (chroma > 70), 255, 0).astype(np.uint8)
        teinte = _sans_poussiere(teinte, 2 * e * e)
        if teinte.any():
            noir = np.where(teinte > 0, 0, travail).astype(np.uint8)
            noir = _recoudre(noir, teinte, e)
            couches = [(_sans_poussiere(noir, e * e), e),
                       (teinte, float(np.clip(epaisseur_trait(teinte), 1.5, e)))]
    for encre_c, ec in couches:
        _vectoriser_couche(res, encre_c, ec, f, lignes_cadre, bord, encre_c is not travail)
    res.encadres = [Encadre(tuple(float(v / f) for v in r), x, x) for r, x in encadres]
    _mesurer(res, travail, f, e)
    if couleurs is not None:
        for t in res.traits:
            t.couleur = _teinte(couleurs, t)
            if t.couleur and t.classe == "paroi":
                t.classe = "trait"
    return res


def _sans_poussiere(masque, aire):
    n, et, st, _ = cv2.connectedComponentsWithStats(masque, connectivity=8)
    garde = st[:, cv2.CC_STAT_AREA] >= aire
    garde[0] = False
    return (garde[et] * 255).astype(np.uint8)


def _recoudre(noir, teinte, e):
    """Rebouche les traits noirs coupés par une encre de couleur qui les croise."""
    d = int(3 * e) | 1
    pont = cv2.morphologyEx(noir, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d)))
    n, et = cv2.connectedComponents(pont & teinte, connectivity=8)
    touche = cv2.dilate(noir, np.ones((3, 3), np.uint8)) > 0
    _, en = cv2.connectedComponents(noir, connectivity=8)
    large = cv2.dilate(en.astype(np.float32), np.ones((3, 3), np.uint8))
    res = noir.copy()
    for i in range(1, n):
        m = et == i
        if (m & touche).any() and len(np.unique(large[m & touche])) > 1:
            res[m] = 255
    return res


def _vectoriser_couche(res, travail, e, f, lignes_cadre, bord, fleches):
    ecriture = _ecritures(travail, e)
    dessin = travail.copy()
    dessin[ecriture > 0] = 0
    aplats, traits_bin = _aplats(dessin, e)
    points, traits_bin = _petites_formes(traits_bin, e)
    aplats |= points
    if fleches:
        pleines = _fleches(dessin, e)
        aplats |= pleines
        traits_bin = np.where(pleines > 0, 0, traits_bin).astype(np.uint8)
    chemins, composantes = _tracer(traits_bin, e, lignes_cadre)
    demi = cv2.distanceTransform(traits_bin, cv2.DIST_L2, 5)
    for pts, ferme, long_, comp in chemins:
        if bord and _bord_de_feuille(pts, long_, travail.shape):
            continue
        paroi = (long_ > 12 * e and composantes[comp] > 45 * e) or long_ > 32 * e
        res.traits.append(Trait([tuple(p) for p in _lisser(pts, e, ferme, f) / f],
                                "paroi" if paroi else "trait", ferme, largeur=_largeur(demi, pts, e) / f))
    for masque, classe in ((ecriture, "ecriture"), (aplats, "aplat")):
        for c in _contours(masque):
            res.traits.append(Trait([tuple(p) for p in c / f], classe, True))


def _fleches(encre, e):
    """Petits signes à pointe pleine : on garde leur forme exacte."""
    n, et, st, _ = cv2.connectedComponentsWithStats(encre, connectivity=8)
    d = cv2.distanceTransform(encre, cv2.DIST_L2, 5)
    gros = np.zeros(n)
    np.maximum.at(gros, et.ravel(), d.ravel())
    garde = (np.maximum(st[:, 2], st[:, 3]) < 45 * e) & (np.maximum(st[:, 2], st[:, 3]) > 3.4 * e) & (gros > .85 * e)
    garde[0] = False
    return (garde[et] * 255).astype(np.uint8)


def _largeur(demi, pts, e):
    i = np.clip(pts.astype(int), 0, (demi.shape[1] - 1, demi.shape[0] - 1))
    v = demi[i[:, 1], i[:, 0]]
    v = v[v > 0]
    return float(np.clip(2 * np.median(v) - 1.3, .4 * e, 6 * e)) if len(v) else e


def _teinte(image, t) -> str:
    """Couleur franche du trait, vide s'il est noir ou gris."""
    p = np.array(t.points)
    if len(p) > 400:
        p = p[::len(p) // 400]
    if t.classe in ("aplat", "ecriture"):  # le contour est au bord de l'encre : viser l'intérieur
        p = np.concatenate([p, p + (p.mean(0) - p) * .3, p + (p.mean(0) - p) * .6])
    else:
        p = np.concatenate([p, (p[1:] + p[:-1]) / 2])
    i = np.clip(p.astype(int), 0, (image.shape[1] - 1, image.shape[0] - 1))
    v = image[i[:, 1], i[:, 0]].astype(float)
    v = v[v.min(1) < 200]  # pas le papier
    if not len(v):
        return ""
    chroma = np.ptp(v, axis=1)
    if np.median(chroma) < 60:
        return ""
    b, g, r = np.median(v[chroma >= np.median(chroma)], axis=0)
    return "#%02x%02x%02x" % (int(r), int(g), int(b))


def relier(ext, trous):
    """Un seul contour pour une forme trouée : chaque trou est rattaché par une
    coupure d'épaisseur nulle."""
    ext = np.asarray(ext, float)
    for trou in trous:
        trou = np.asarray(trou, float)
        d = ((ext[:, None] - trou[None]) ** 2).sum(-1)
        a, b = np.unravel_index(np.argmin(d), d.shape)
        ext = np.concatenate([ext[:a + 1], np.roll(trou, -b, axis=0), trou[b:b + 1], ext[a:]])
    return [tuple(p) for p in ext.tolist()]


def _contours(masque):
    """Formes pleines, trous compris : chaque trou est relié au contour par une
    coupure d'épaisseur nulle, pour que la forme reste un seul élément."""
    cs, hi = cv2.findContours(masque, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    lisse = lambda c: _contour_lisse(c[:, 0, :].astype(float))
    for i, c in enumerate(cs):
        if hi[0][i][3] >= 0 or len(c) < 6:
            continue
        trous, k = [], hi[0][i][2]
        while k >= 0:
            if len(cs[k]) >= 6:
                trous.append(lisse(cs[k]))
            k = hi[0][k][0]
        yield np.array(relier(lisse(c), trous)) + .5


def _contour_lisse(p):
    k = np.array([.06, .24, .4, .24, .06])
    ext = np.concatenate([p[-2:], p, p[:2]])
    p = np.stack([np.convolve(ext[:, a], k, "valid") for a in (0, 1)], 1)
    return cv2.approxPolyDP(p.astype(np.float32).reshape(-1, 1, 2), .4, True)[:, 0, :].astype(float)


def _nettoyer(encre, e, mini):
    """Retire poussières de photocopie et bouche les micro-trous."""
    vide = cv2.filter2D((encre == 0).astype(np.uint8), cv2.CV_8U, np.ones((3, 3), np.uint8))
    encre = encre | ((vide <= 2) * 255).astype(np.uint8)  # trous d'un ou deux pixels seulement
    n, et, st, _ = cv2.connectedComponentsWithStats(encre, connectivity=8)
    taille = np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT])
    garde = (taille >= max(1.0, mini) * 1.6 * e) & (st[:, cv2.CC_STAT_AREA] >= e * e)
    garde[0] = False
    return (garde[et] * 255).astype(np.uint8)


# --- cadres -------------------------------------------------------------------
def _segments_droits(encre, e):
    """Longs segments presque horizontaux ou verticaux : (horizontaux, verticaux),
    chacun (position, début, fin, pente). Le scan peut être penché de quelques degrés."""
    H, L = encre.shape
    sorties = []
    for axe in (0, 1):
        img = encre if axe == 0 else encre.T
        h, l = img.shape
        k = max(int(8 * e), min(H, L) // 55)
        # une droite penchée change de ligne : épaissir d'un pixel en travers avant l'ouverture
        gros = cv2.dilate(img.copy(), np.ones((3, 1), np.uint8))
        long_ = cv2.morphologyEx(gros, cv2.MORPH_OPEN, np.ones((1, k), np.uint8))
        long_ = cv2.morphologyEx(long_, cv2.MORPH_CLOSE, np.ones((3, int(3 * e) | 1), np.uint8))
        n, et, st, _ = cv2.connectedComponentsWithStats(long_, connectivity=8)
        segs = []
        for i in range(1, n):
            x, y, w, t, aire = st[i]
            if t > .06 * w + 6 * e:
                continue
            ys, xs = np.nonzero(et[y:y + t, x:x + w] == i)
            a, b = np.polyfit(xs, ys, 1) if w > 3 else (0, t / 2)
            if abs(a) > .06 or np.abs(ys - (a * xs + b)).mean() > 1.5 * e:
                continue
            segs.append((y + b + a * w / 2, float(x), float(x + w), a))
        sorties.append([s for s in _fusionner(segs, e) if s[2] - s[1] > min(H, L) / 18])
    return sorties


def _fusionner(segs, e):
    """Réunit les morceaux alignés (cadre coupé par des graduations ou un défaut)."""
    segs = sorted(segs, key=lambda s: -(s[2] - s[1]))
    res = []
    for s in segs:
        for i, r in enumerate(res):
            ecart = max(s[1] - r[2], r[1] - s[2])
            xm = (s[1] + s[2]) / 2
            attendu = r[0] + r[3] * (xm - (r[1] + r[2]) / 2)
            if ecart < 25 * e and abs(attendu - s[0]) < 1.5 * e + .01 * max(0, ecart):
                a, b = min(r[1], s[1]), max(r[2], s[2])
                res[i] = (r[0] + r[3] * ((a + b) / 2 - (r[1] + r[2]) / 2), a, b, r[3])
                break
        else:
            res.append(s)
    return res


def _cadres(encre, e):
    H, L = encre.shape
    hor, ver = _segments_droits(encre, e)
    masque = np.zeros_like(encre)
    tol = 6 * e + .012 * max(H, L)
    en = lambda s, x: s[0] + s[3] * (x - (s[1] + s[2]) / 2)  # position de la droite en x
    hor, ver = (sorted(x, key=lambda s: s[1] - s[2])[:40] for x in (hor, ver))
    hor.sort()
    ver.sort()
    rects, utiles_h, utiles_v = [], set(), set()
    for i, h1 in enumerate(hor):
        for j, h2 in enumerate(hor):
            if h2[0] - h1[0] < 20 * e:
                continue
            for a, v1 in enumerate(ver):
                if not (h1[1] - tol <= v1[0] <= h1[2] + tol and h2[1] - tol <= v1[0] <= h2[2] + tol
                        and v1[1] <= h1[0] + tol and v1[2] >= h2[0] - tol):
                    continue
                for b, v2 in enumerate(ver):
                    if v2[0] - v1[0] < 20 * e:
                        continue
                    if (h1[1] - tol <= v2[0] <= h1[2] + tol and h2[1] - tol <= v2[0] <= h2[2] + tol
                            and v2[1] <= h1[0] + tol and v2[2] >= h2[0] - tol):
                        r = (v1[0], h1[0], v2[0], h2[0])
                        if (r[2] - r[0]) * (r[3] - r[1]) > .004 * H * L:
                            rects.append((r, (i, j), (a, b)))
    # bord de feuille : droites près du bord, même si le rectangle est incomplet
    dehors = np.zeros((H, L), bool)
    bande, bord = .1, False
    for segs, utiles, taille, trans in ((hor, utiles_h, L, H), (ver, utiles_v, H, L)):
        for cote in (-1, 1):
            pres = [(i, s) for i, s in enumerate(segs)
                    if (s[0] < bande * trans if cote < 0 else s[0] > (1 - bande) * trans)]
            # alignées entre elles et couvrant assez de la feuille, trous compris
            mieux = None
            for _, ref in pres:
                if ref[2] - ref[1] < .1 * taille:
                    continue
                memes = [(i, s) for i, s in pres if abs(en(ref, (s[1] + s[2]) / 2) - s[0]) < 2 * e + .004 * taille]
                # le bas d'une rangée d'encadrés ne va pas d'un bout à l'autre de la feuille
                if (sum(s[2] - s[1] for _, s in memes) < .35 * taille
                        or max(s[2] for _, s in memes) - min(s[1] for _, s in memes) < .7 * taille):
                    continue
                interieur = -cote * ref[0]
                if mieux is None or interieur > mieux[0]:
                    x = np.concatenate([np.linspace(s[1], s[2], 20) for _, s in memes])
                    y = np.concatenate([en(s, np.linspace(s[1], s[2], 20)) for _, s in memes])
                    mieux = (interieur, np.polyfit(x, y, 1), memes)
            if mieux is None:
                continue
            bord = True
            utiles.update(i for i, _ in mieux[2])
            u = np.polyval(mieux[1], np.arange(taille)) - cote * 1.8 * e
            v = np.arange(trans)[:, None]
            z = v < u if cote < 0 else v > u
            dehors |= z if segs is hor else z.T
    grand = [r for r in rects if (r[0][2] - r[0][0]) * (r[0][3] - r[0][1]) > .55 * H * L]
    petits = []
    for r, hs, vs in sorted(rects, key=lambda x: (x[0][2] - x[0][0]) * (x[0][3] - x[0][1])):
        if (r, hs, vs) in grand:
            utiles_h.update(hs)
            utiles_v.update(vs)
            continue
        aire = (r[2] - r[0]) * (r[3] - r[1])
        # deux rectangles imbriqués n'en font qu'un (double trait) ; une case d'un tableau est absorbée
        for k, (q, _, _) in enumerate(petits):
            inter = max(0, min(r[2], q[2]) - max(r[0], q[0])) * max(0, min(r[3], q[3]) - max(r[1], q[1]))
            if inter > .8 * (q[2] - q[0]) * (q[3] - q[1]):
                if _cotes_pleins(encre, r, e) and aire > 1.0:
                    petits[k] = (r, set(hs), set(vs))
                break
        else:
            if _cotes_pleins(encre, r, e):
                petits.append((r, set(hs), set(vs)))
    encadres = []
    ep = int(round(2.4 * e))

    def effacer(seg, a, b, vertical):
        """Seulement entre les coins : au-delà, l'alignement est fortuit."""
        p, q = (a - e, en(seg, a)), (b + e, en(seg, b))
        p, q = ((v[1], v[0]) if vertical else v for v in (p, q))
        cv2.line(masque, tuple(int(round(v)) for v in p), tuple(int(round(v)) for v in q), 255, ep)
    for r, hs, vs in _sans_doublons(petits):
        encadres.append((r, _traversees(encre, r, e) < 3))
        for i in hs:
            effacer(hor[i], r[0] - .01 * (r[3] - r[1]), r[2] + .01 * (r[3] - r[1]), False)
        for i in vs:
            effacer(ver[i], r[1] - .01 * (r[2] - r[0]), r[3] + .01 * (r[2] - r[0]), True)
    for i in utiles_h:
        effacer(hor[i], hor[i][1], hor[i][2], False)
    for i in utiles_v:
        effacer(ver[i], ver[i][1], ver[i][2], True)
    return masque, encadres, dehors, bord


def _sans_doublons(petits):
    """Un rectangle contenu dans un autre disparaît. Ses côtés ne sont pas
    effacés : ce peut être un bout de paroi droit, à l'intérieur d'un renvoi."""
    res = []
    for r, hs, vs in sorted(petits, key=lambda x: -(x[0][2] - x[0][0]) * (x[0][3] - x[0][1])):
        if not any(r[0] >= q[0] - 2 and r[1] >= q[1] - 2 and r[2] <= q[2] + 2 and r[3] <= q[3] + 2
                   for q, _, _ in res):
            res.append((r, hs, vs))
    return res


def _cotes_pleins(encre, r, e):
    """Chaque côté du rectangle est bien tracé (au moins 80 %)."""
    x0, y0, x1, y1 = (int(round(v)) for v in r)
    t = int(4 * e + .008 * max(encre.shape))
    H, L = encre.shape
    for bande, axe in ((encre[max(0, y0 - t):y0 + t, x0:x1], 0), (encre[max(0, y1 - t):min(H, y1 + t), x0:x1], 0),
                       (encre[y0:y1, max(0, x0 - t):x0 + t], 1), (encre[y0:y1, max(0, x1 - t):min(L, x1 + t)], 1)):
        if not bande.size or (bande.max(axis=axe) > 0).mean() < .8:
            return False
    return True


def _traversees(encre, r, e):
    """Nombre de traits qui franchissent le bord : un rectangle posé sur la
    galerie (« voir agrandissement ») n'est pas un encadré à ignorer. On
    compare l'encre vue juste dehors et juste dedans, le long de chaque côté."""
    x0, y0, x1, y1 = (int(round(v)) for v in r)
    H, L = encre.shape
    total = 0
    for img, a, b, bords in ((encre, x0, x1, (y0, y1)), (encre.T, y0, y1, (x0, x1))):
        ecart = int(2 * e + .015 * (b - a))  # marge pour un cadre un peu penché
        ep = max(2, int(e))
        for bord, sens in zip(bords, (1, -1)):
            centres = []
            for s in (-sens, sens):  # dehors, dedans
                c = bord + s * ecart
                h, d = min(c, c + s * ep), max(c, c + s * ep)
                if h < 0 or d >= img.shape[0]:
                    break
                plein = np.concatenate([[0], (img[h:d + 1, a + 2 * ecart:b - 2 * ecart].max(axis=0) > 0).astype(int), [0]]) \
                    if b - a > 5 * ecart else np.zeros(2, int)
                sauts = np.flatnonzero(np.diff(plein))
                # une longue trace est parallèle au bord (cadre voisin), pas un passage
                centres.append([(u + v) / 2 for u, v in zip(sauts[::2], sauts[1::2]) if v - u < 10 * e])
            if len(centres) == 2:
                total += sum(any(abs(u - v) < 2.5 * ecart for v in centres[1]) for u in centres[0])
    return total


def _bord_de_feuille(pts, long_, forme):
    """Longue droite horizontale ou verticale tout contre le bord du papier."""
    H, L = forme
    m = .032 * max(H, L)
    etendue = np.ptp(pts, axis=0)
    if long_ < .03 * min(H, L) or etendue.min() > .03 * etendue.max() + 6:
        return False
    x, y = pts[:, 0], pts[:, 1]
    return bool(y.max() < m or y.min() > H - m) if etendue[0] > etendue[1] else bool(x.max() < m or x.min() > L - m)


def _vider_marge(travail, dehors, e):
    """Graduations, coordonnées et double trait collés au cadre de la feuille :
    tout ce qui tient entièrement dans une étroite marge."""
    H, L = travail.shape
    m = int(.032 * max(H, L))
    lim = (~dehors * 255).astype(np.uint8)
    lim = cv2.copyMakeBorder(lim, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=255)
    d = cv2.distanceTransform(lim, cv2.DIST_L2, 5)[1:-1, 1:-1]
    marge = d < m
    # par mots entiers : une étiquette qui commence dans le dessin n'est pas rognée
    mots = cv2.dilate(travail, np.ones((1, int(6 * e) | 1), np.uint8))
    n, et = cv2.connectedComponents(mots, connectivity=8)
    et[travail == 0] = 0
    total = np.bincount(et.ravel(), minlength=n)
    dans = np.bincount(et[marge], minlength=n)
    vide = dans >= .999 * total
    vide[0] = False
    travail[vide[et]] = 0


# --- écritures, aplats -----------------------------------------------------------
def _retirer_ombres(encre, e):
    """Bande noire au bord de la photocopie."""
    H, L = encre.shape
    d = int(4 * e) | 1
    gros = cv2.morphologyEx(cv2.copyMakeBorder(encre, d, d, d, d, cv2.BORDER_REPLICATE), cv2.MORPH_OPEN,
                            np.ones((int(2.5 * e), int(2.5 * e)), np.uint8))[d:-d, d:-d]
    n, et, st, _ = cv2.connectedComponentsWithStats(gros, connectivity=8)
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if (x <= 1 or y <= 1 or x + w >= L - 1 or y + h >= H - 1) and max(w, h) > 25 * e and min(w, h) < .08 * max(H, L):
            m = cv2.dilate(((et[y:y + h, x:x + w] == i) * 255).astype(np.uint8), np.ones((5, 5), np.uint8))
            encre[y:y + h, x:x + w][m > 0] = 0


def _petites_formes(encre, e):
    """Points, tirets courts et petits cailloux pleins : leur squelette se
    réduirait à rien, on garde leur forme. Renvoie (formes, reste)."""
    n, et, st, _ = cv2.connectedComponentsWithStats(encre, connectivity=8)
    petit = np.maximum(st[:, 2], st[:, 3]) < 3.4 * e
    petit[0] = False
    # un anneau (caillou évidé) garde son trait
    _, etf, stf, _ = cv2.connectedComponentsWithStats(255 - encre, connectivity=4)
    trous = (stf[:, 4] < 12 * e * e)
    trous[0] = False
    bord = cv2.dilate((trous[etf] * 255).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    petit[np.unique(et[bord])] = False
    m = petit[et]
    return (m * 255).astype(np.uint8), np.where(m, 0, encre).astype(np.uint8)


def _ecritures(encre, e):
    """Masque des caractères : petites formes de même hauteur alignées par 3 ou plus."""
    n, et, st, ce = cv2.connectedComponentsWithStats(encre, connectivity=8)
    cand = [i for i in range(1, n) if 3 * e <= st[i][3] <= 16 * e and st[i][2] <= 16 * e]
    ok = np.zeros(n, bool)
    if len(cand) > 2:
        c = np.array([ce[i] for i in cand])
        h = np.array([st[i][3] for i in cand], float)
        w = np.array([st[i][2] for i in cand], float)
        x0 = np.array([st[i][0] for i in cand], float)
        base = np.array([st[i][1] + st[i][3] for i in cand], float)
        suivant = {}
        for k in range(len(cand)):
            dx = x0 - (x0[k] + w[k])
            m = ((dx > -.3 * h[k]) & (dx < 1.1 * h[k]) & (np.abs(base - base[k]) < .3 * h[k])
                 & (np.abs(h - h[k]) < .35 * np.maximum(h, h[k])) & (c[:, 0] > c[k, 0]))
            if m.any():
                suivant[k] = int(np.where(m)[0][np.argmin(dx[m])])
        cibles = set(suivant.values())
        chaines = []
        for k in range(len(cand)):
            if k in cibles:
                continue
            chaine = [k]
            while chaine[-1] in suivant:
                chaine.append(suivant[chaine[-1]])
            chaines.append(chaine)
        sures = [h[j] for ch in chaines if len(ch) >= 3 for j in ch]
        usuelle = np.median(sures) if sures else 0
        for ch in chaines:  # deux caractères (P8, R3) suffisent s'ils ont la hauteur usuelle
            if len(ch) >= 3 or (len(ch) == 2 and usuelle > 4.5 * e
                                and all(.72 * usuelle < h[j] < 1.6 * usuelle for j in ch)):
                for j in ch:
                    ok[cand[j]] = True
    masque = (ok[et] * 255).astype(np.uint8)
    if masque.any():  # accents, points, lettres isolées voisines
        zone = cv2.dilate(masque, np.ones((int(3 * e), int(7 * e)), np.uint8))
        for i in range(1, n):
            x, y, w_, h_, _ = st[i]
            if not ok[i] and max(w_, h_) <= 16 * e and (zone[y:y + h_, x:x + w_][et[y:y + h_, x:x + w_] == i] > 0).mean() > .6:
                ok[i] = True
        masque = (ok[et] * 255).astype(np.uint8)
    return masque


def _aplats(encre, e):
    """Sépare les surfaces noires pleines, dont le squelette n'a pas de sens."""
    d = int(round(2.4 * e)) | 1
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d))
    coeur = cv2.morphologyEx(encre, cv2.MORPH_OPEN, k)
    n, et, st, _ = cv2.connectedComponentsWithStats(coeur, connectivity=8)
    garde = st[:, cv2.CC_STAT_AREA] > 7 * e * e
    garde[0] = False
    coeur = (garde[et] * 255).astype(np.uint8)
    aplats = cv2.dilate(coeur, np.ones((3, 3), np.uint8)) & encre
    reste = encre.copy()
    reste[cv2.erode(aplats, np.ones((3, 3), np.uint8)) > 0] = 0
    reste[coeur > 0] = 0
    return aplats, reste


# --- squelette -> polylignes ---------------------------------------------------------
_V8 = ((1, 0), (0, 1), (-1, 0), (0, -1), (1, 1), (-1, 1), (-1, -1), (1, -1))


def _tracer(encre, e, cadre):
    sk = cv2.ximgproc.thinning(encre, thinningType=cv2.ximgproc.THINNING_GUOHALL)
    sk[[0, -1], :] = 0
    sk[:, [0, -1]] = 0
    b = (sk > 0).astype(np.uint8)
    nb = cv2.filter2D(b, cv2.CV_8U, np.array([[1, 1, 1], [1, 0, 1], [1, 1, 1]], np.uint8),
                      borderType=cv2.BORDER_CONSTANT)
    noeud = ((b > 0) & (nb >= 3)).astype(np.uint8)
    nn, etn, _, cen = cv2.connectedComponentsWithStats(noeud, connectivity=8)
    _, etc_ = cv2.connectedComponents(b, connectivity=8)
    simple = (b > 0) & (noeud == 0)
    ys, xs = np.nonzero(simple)
    reste = set(zip(xs.tolist(), ys.tolist()))
    tous = frozenset(reste)
    arcs = []  # [points, noeud début ou 0, noeud fin ou 0, fermé, composante]

    def voisins(p):
        return [q for d in _V8 if (q := (p[0] + d[0], p[1] + d[1])) in reste]

    def noeud_de(p, autre=None):
        vus = [int(etn[p[1] + d[1], p[0] + d[0]]) for d in _V8 if etn[p[1] + d[1], p[0] + d[0]]]
        if autre and len(vus) > 1 and autre in vus:
            vus = [v for v in vus if v != autre] or vus
        return vus[0] if vus else 0

    def suivre(p):
        ch = [p]
        reste.discard(p)
        while v := voisins(ch[-1]):
            ch.append(v[0])
            reste.discard(v[0])
        return ch

    def degre(p):
        return sum((p[0] + d[0], p[1] + d[1]) in tous for d in _V8)
    bouts = [p for p in tous if degre(p) <= 1]
    for p in bouts + list(tous):
        if p not in reste:
            continue
        ch = suivre(p)
        n1 = noeud_de(ch[0])
        n2 = noeud_de(ch[-1], n1 if len(ch) == 1 else None)
        if len(ch) == 1 and n1 == n2:
            n2 = 0
        ferme = (not n1 and not n2 and len(ch) > 6
                 and max(abs(ch[0][0] - ch[-1][0]), abs(ch[0][1] - ch[-1][1])) <= 1)
        arcs.append([np.array(ch, float), n1, n2, ferme, int(etc_[ch[0][1], ch[0][0]])])
    arcs = _ebarber(arcs, e)
    etendue = _etendues(etc_)
    return _prolonger(arcs, cen, e, cadre), etendue


def _etendues(et):
    n = int(et.max()) + 1
    r = np.zeros(n)
    ys, xs = np.nonzero(et)
    v = et[ys, xs]
    for c, a in ((xs, 1), (ys, 1)):
        mn, mx = np.full(n, 1 << 30), np.zeros(n, int)
        np.minimum.at(mn, v, c)
        np.maximum.at(mx, v, c)
        r += np.maximum(mx - mn, 0).astype(float) ** 2
    r[0] = 0
    return np.sqrt(r)


def _ebarber(arcs, e):
    """Retire les petites barbes que le squelette ajoute sur un trait épais."""
    deg = {}
    for a in arcs:
        for n in a[1:3]:
            if n:
                deg[n] = deg.get(n, 0) + 1
    res = []
    for a in arcs:
        libre = (a[1] == 0) != (a[2] == 0)
        n = a[1] or a[2]
        if libre and len(a[0]) < .7 * e and deg[n] >= 3:
            deg[n] -= 1
            continue
        res.append(a)
    return res


def _direction(pts, fin, recul):
    p = pts if fin else pts[::-1]
    a, b = p[-1], p[max(0, len(p) - 1 - recul)]
    v = a - b
    n = np.hypot(*v)
    return v / n if n else v


def _prolonger(arcs, centres, e, cadre):
    """Relie deux à deux les traits qui se continuent à travers un croisement."""
    bouts = {}
    for i, a in enumerate(arcs):
        for c in (0, 1):
            if a[1 + c]:
                bouts.setdefault(a[1 + c], []).append((i, c))
    recul = int(4 * e)
    lien = {}
    for n, l in bouts.items():
        dirs = {b: _direction(arcs[b[0]][0], b[1] == 1, recul) for b in l}
        paires = sorted(((float(dirs[p] @ dirs[q]), p, q) for k, p in enumerate(l) for q in l[k + 1:]
                         if p[0] != q[0] or len(arcs[p[0]][0]) > 6 * e), key=lambda t: t[0])
        for cos, p, q in paires:  # -1 : parfaitement dans le prolongement
            if p in lien or q in lien:
                continue
            if cos < -.64 or len(l) == 2:
                lien[p], lien[q] = q, p
    _combler(arcs, lien, e, cadre)
    vus, res = set(), []

    def chaine(i, c):
        """Remonte depuis l'arc i, abordé par son bout c, jusqu'au dernier maillon."""
        depart, morceaux = i, []
        while True:
            vus.add(i)
            pts = arcs[i][0] if c == 0 else arcs[i][0][::-1]
            morceaux.append(pts)
            s = lien.get((i, 1 - c))
            if s is None:
                return morceaux, arcs[i][2 - c], False
            i, c = s
            if i == depart or i in vus:
                return morceaux, 0, i == depart
    departs = [(i, c) for i in range(len(arcs)) for c in (0, 1) if (i, c) not in lien]
    for i, c in departs + [(i, 0) for i in range(len(arcs))]:
        if i in vus:
            continue
        debut = arcs[i][1 + c] if (i, c) not in lien else 0
        mor, fin, boucle = chaine(i, c)
        ferme = boucle or (arcs[i][3] and len(mor) == 1)
        pts = np.concatenate(([centres[debut][None]] if debut else []) + mor
                             + ([centres[fin][None]] if fin else []))
        if not ferme and len(pts) > 2:  # l'amincissement raccourcit les bouts libres
            r_ = int(2 * e)
            av = [] if debut else [pts[0] + _direction(pts, False, r_) * .4 * e]
            ap = [] if fin else [pts[-1] + _direction(pts, True, r_) * .4 * e]
            pts = np.concatenate([np.array(av).reshape(-1, 2), pts, np.array(ap).reshape(-1, 2)])
        long_ = float(np.hypot(*np.diff(pts, axis=0).T).sum())
        if len(pts) < 2 or long_ < e:
            continue
        res.append((pts + .5, ferme, long_, arcs[i][4]))
    return res


def _combler(arcs, lien, e, cadre):
    """Rejoint deux bouts libres presque en contact et bien alignés, et les
    traits coupés par le retrait d'un cadre."""
    libres = [(i, c) for i, a in enumerate(arcs) for c in (0, 1) if not a[1 + c] and not a[3] and len(a[0]) > 3 * e]
    court, portee = 2.5 * e, 7 * e
    pt = {b: arcs[b[0]][0][-1 if b[1] else 0] for b in libres}
    recul = int(4 * e)
    dirs = {b: _direction(arcs[b[0]][0], b[1] == 1, recul) for b in libres}
    cases = {}
    for b, p in pt.items():
        cases.setdefault((int(p[0] // portee), int(p[1] // portee)), []).append(b)
    paires = []
    for b, p in pt.items():
        x, y = int(p[0] // portee), int(p[1] // portee)
        for q in (q for i in (-1, 0, 1) for j in (-1, 0, 1) for q in cases.get((x + i, y + j), ())):
            if q <= b or q[0] == b[0]:
                continue
            v = pt[q] - p
            d = float(np.hypot(*v))
            if d > portee or dirs[b] @ dirs[q] > -.85:
                continue
            m = ((pt[q] + p) / 2).astype(int)
            if d > court:  # plus loin : seulement à travers un cadre, et droit devant
                a, c = np.maximum(m - 2, 0), m + 3
                if not cadre[a[1]:c[1], a[0]:c[0]].any() or dirs[b] @ v / d < .8:
                    continue
            paires.append((d, b, q))
    for _, b, q in sorted(paires):
        if b not in lien and q not in lien:
            lien[b], lien[q] = q, b


def _lisser(pts, e, ferme, f):
    """Efface l'escalier des pixels, sans déplacer les extrémités, puis allège."""
    pts = np.asarray(pts, float)
    n = len(pts)
    s = min(.55 * e, n / 8)
    if s > .5:
        r = int(3 * s)
        k = np.exp(-.5 * (np.arange(-r, r + 1) / s) ** 2)
        k /= k.sum()
        if ferme:
            ext = np.concatenate([pts[np.arange(-r, 0) % n], pts, pts[np.arange(r) % n]])
        else:  # symétrie centrale : les bouts restent en place
            i = np.minimum(np.arange(1, r + 1), n - 1)
            ext = np.concatenate([2 * pts[0] - pts[i][::-1], pts, 2 * pts[-1] - pts[n - 1 - i]])
        pts = np.stack([np.convolve(ext[:, a], k, "valid") for a in (0, 1)], 1)
    tol = max(.25, .22 * f)
    q = cv2.approxPolyDP(pts.astype(np.float32).reshape(-1, 1, 2), tol, bool(ferme))
    return q[:, 0, :].astype(float)


def _mesurer(res, encre, f, e):
    """Contrôle de fidélité, hors des encadrés ignorés."""
    image = np.zeros_like(encre)
    for t in res.traits:
        p = np.round(np.array(t.points) * f * 8 - 4).astype(np.int32).reshape(-1, 1, 2)
        if t.classe in ("aplat", "ecriture"):
            cv2.fillPoly(image, [p], 255, shift=3)
        cv2.polylines(image, [p], t.ferme, 255, 1, shift=3)
    if not image.any() or not encre.any():
        return
    rayon = e * .5 + 1.5
    pres = cv2.distanceTransform(255 - image, cv2.DIST_L2, 5)
    res.fidelite = float((pres[encre > 0] <= rayon).mean())
    autour = cv2.distanceTransform(255 - encre, cv2.DIST_L2, 5)
    res.justesse = float((autour[image > 0] <= 1.5).mean())


def poser_textes(res: Analyse, mots) -> int:
    """Remplace le dessin des lettres par de vrais textes. Ne retire que ce qui
    tient dans les boîtes des lettres : une paroi qui traverse le mot reste."""
    centres = [np.array(t.points) for t in res.traits]
    retires, nouveaux = set(), []
    for m in mots:
        q = np.asarray(m.coins, float)
        u = q[1] - q[0]
        larg, haut = float(np.hypot(*u)), float(np.hypot(*(q[3] - q[0])))
        if larg < 1 or haut < 1 or m.lettres is None:
            continue
        u = u / larg
        v = np.array([-u[1], u[0]])
        if any(t.classe == "texte" and _recouvre(t, q[0], u, v, larg, haut) for t in res.traits):
            continue  # déjà connu exactement par le PDF
        (h, base), (g, d) = m.niveaux, m.cotes
        # la lettre ordinaire du mot est haute (majuscule, chiffre, b, d...) ou basse (a, e, n...)
        lettres = [x for x in m.texte if x.isalnum() or x in "?!"]
        hautes = sum(x.isupper() or x.isdigit() or x in "bdfhklt?!" for x in lettres)
        cap = (base - h) * (1 if 2 * hautes >= len(lettres) else .72 / .52)
        o = q[0] + u * g + v * base
        couleurs, marge = [], .6 * max(res.epaisseur, 1)
        for i, p in enumerate(centres):
            t = res.traits[i]
            if i in retires or t.classe in ("texte", "masque"):
                continue
            a = p[:, None]
            dans = ((a >= m.lettres[None, :, :2] - marge) & (a <= m.lettres[None, :, 2:] + marge)).all(2).any(1)
            if dans.mean() > .9:
                retires.add(i)
                couleurs.append(t.couleur)
        if not couleurs:
            continue  # dessin déjà écarté : cadre, graduations de la marge
        teinte = max(set(couleurs), key=couleurs.count)
        nouveaux.append(Trait([tuple(o.tolist())], "texte", texte=m.texte, couleur=teinte,
                              angle=math.degrees(math.atan2(u[1], u[0])), hauteur=float(cap), etendue=float(d - g)))
    res.traits = [t for i, t in enumerate(res.traits) if i not in retires] + nouveaux
    return len(nouveaux)


def _recouvre(t, o, u, v, larg, haut):
    r = math.radians(t.angle)
    milieu = np.array(t.points[0]) + np.array([math.cos(r), math.sin(r)]) * t.etendue / 2 \
        + np.array([math.sin(r), -math.cos(r)]) * t.hauteur / 2
    a, b = (milieu - o) @ u, (milieu - o) @ v
    return -.1 * larg < a < 1.1 * larg and -.3 * haut < b < 1.3 * haut


def trouver_barre(traits):
    """Barre d'échelle dessinée sur le plan : ((x0, y0), (x1, y1), mètres), ou None.
    On part d'un texte comme « 200m » et on cherche à côté des formes plates mises bout à bout."""
    plats = []
    for t in traits:
        if t.classe in ("texte", "masque") or len(t.points) < 2:
            continue
        p = np.array(t.points, float)
        a, b = p.min(0), p.max(0)
        l, h = b - a
        if l > 2 * max(h, 1e-6):
            plats.append((a[0], a[1], b[0], b[1]))
    mieux = None
    for t in traits:
        m = re.fullmatch(r"(?:0\s*)?(\d[\d ]*(?:[.,]\d+)?)\s*(k?m)[.]?", t.texte.strip(), re.I) if t.classe == "texte" else None
        if not m or abs(t.angle) > 10 or not t.hauteur:
            continue
        metres = float(m[1].replace(" ", "").replace(",", ".")) * (1000 if m[2].lower() == "km" else 1)
        if not 1 <= metres <= 20000:
            continue
        h, (x, y) = t.hauteur, t.points[0]
        fin = x + t.etendue
        pres = [q for q in plats if q[1] < y + 3 * h and q[3] > y - 4 * h and q[3] - q[1] < 2.5 * h and q[0] < fin]
        for graine in pres:
            # la barre finit sous le texte, ou juste avant lui
            if not x - 3 * h < graine[2] < fin + 1.5 * h:
                continue
            g, d, haut, bas = graine[0], graine[2], graine[1], graine[3]
            change = True
            while change:
                change = False
                for q in pres:
                    if q[0] < g - 1e-9 and q[2] > g - 1.2 * h and q[1] < bas + .5 * h and q[3] > haut - .5 * h:
                        g, haut, bas, change = q[0], min(haut, q[1]), max(bas, q[3]), True
            if d - g > 5 * h and bas - haut < 2.5 * h and (mieux is None or d - g > mieux[0]):
                mieux = (d - g, (float(g), float((haut + bas) / 2)), (float(d), float((haut + bas) / 2)), metres)
    return mieux[1:] if mieux else None


def depuis_pdf(page, gris) -> Analyse:
    """Tracés exacts d'un PDF, débarrassés du cadre ; `gris` est le rendu de la
    page, qui sert à trouver les encadrés. Coordonnées : pixels de `gris`."""
    k = gris.shape[1] / page.largeur
    res = Analyse(fidelite=1.0, justesse=1.0)
    brut = binariser(gris)
    res.epaisseur = epaisseur_trait(brut) if brut.any() else 1.0
    e = float(np.clip(res.epaisseur, 2, 12))
    masque, encadres, dehors, _ = _cadres(_nettoyer(brut, e, 1.0), e)
    hors = (cv2.dilate(masque, np.ones((5, 5), np.uint8)) > 0) | dehors
    H, L = gris.shape
    diag = math.hypot(H, L)
    for t in page.traits:
        p = np.array(t.points, float) * k
        if t.classe != "texte":
            fin = np.concatenate([a + (b - a) * np.linspace(0, 1, max(2, int(np.hypot(*(b - a)) / 6)))[:, None]
                                  for a, b in zip(p, np.roll(p, -1, 0) if t.ferme else p[1:])]) if len(p) > 1 else p
            i = np.clip(fin.astype(int), 0, (L - 1, H - 1))
            if hors[i[:, 1], i[:, 0]].mean() > .9:
                continue
            if t.classe == "trait" and not t.couleur:
                long_ = np.hypot(*np.diff(p, axis=0).T).sum()
                if long_ > .035 * diag and long_ > 1.02 * np.hypot(*(p[-1] - p[0])):
                    t.classe = "paroi"
        t.points = [tuple(q) for q in p.tolist()]
        t.largeur, t.hauteur, t.etendue = t.largeur * k, t.hauteur * k, t.etendue * k
        res.traits.append(t)
    res.encadres = [Encadre(tuple(float(v) for v in r), x, x) for r, x in encadres]
    return res


def changer_echelle(res: Analyse, k: float) -> Analyse:
    for t in res.traits:
        t.points = [(x * k, y * k) for x, y in t.points]
        t.largeur, t.hauteur, t.etendue = t.largeur * k, t.hauteur * k, t.etendue * k
    for e in res.encadres:
        e.rect = tuple(v * k for v in e.rect)
    res.epaisseur *= k
    return res


def choisir(res: Analyse, ecritures=True, exclusions=()):
    """Traits à garder, une fois ôtés encadrés exclus et zones effacées."""
    zones = [x.rect for x in res.encadres if x.exclu] + list(exclusions)
    garde = []
    for t in res.traits:
        if t.classe in ("ecriture", "texte") and not ecritures:
            continue
        p = np.array(t.points)
        c = p[len(p) // 2]
        dedans = lambda z: z[0] <= c[0] <= z[2] and z[1] <= c[1] <= z[3]
        if not any(dedans(z) for z in zones):
            garde.append(t)
    # un encadré gardé forme un bloc : il se sélectionne et se déplace d'une pièce
    for t in garde:
        t.bloc = 0
    for n, x in enumerate(res.encadres, 1):
        if x.exclu or not x.annexe:
            continue
        m = .01 * max(x.rect[2] - x.rect[0], x.rect[3] - x.rect[1]) + 2 * res.epaisseur
        cadre = False
        for t in garde:
            p = np.array(t.points)
            a, b = p.min(0), p.max(0)
            if a[0] > x.rect[0] - m and a[1] > x.rect[1] - m and b[0] < x.rect[2] + m and b[1] < x.rect[3] + m:
                t.bloc = n
                cadre |= bool(t.classe != "texte" and (b - a >= np.subtract(x.rect[2:], x.rect[:2]) - 2 * m).all())
        if not cadre:  # le trait de l'encadré avait été retiré avec les cadres
            g, h, d, b = x.rect
            garde.append(Trait([(g, h), (d, h), (d, b), (g, b)], "trait", True, largeur=res.epaisseur, bloc=n))
    return garde


# --- entre Qt et OpenCV ------------------------------------------------------------
def pixels_depuis_qimage(im):
    """(gris, BGR)"""
    from PySide6.QtGui import QColor, QImage, QPainter
    if im.hasAlphaChannel():
        fond = QImage(im.size(), QImage.Format_RGB32)
        fond.fill(QColor("white"))
        qp = QPainter(fond)
        qp.drawImage(0, 0, im)
        qp.end()
        im = fond
    c = im.convertToFormat(QImage.Format_BGR888)
    a = np.frombuffer(c.constBits(), np.uint8).reshape(c.height(), c.bytesPerLine())
    bgr = a[:, :3 * c.width()].reshape(c.height(), c.width(), 3).copy()
    # le plus sombre des trois canaux : un trait bleu clair compte autant qu'un trait noir
    return bgr.min(axis=2), bgr
