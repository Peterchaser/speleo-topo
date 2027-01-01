"""Lecture des textes d'un plan, hors ligne (RapidOCR), zone par zone."""
from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass

import cv2
import numpy as np

ZONE, RECOUVREMENT = 1200, 260  # pixels de travail
LATIN = re.compile(r"^[\x20-\x7e\u00a0-\u017f\u2013\u2014\u2018\u2019\u201c\u201d\u0152\u0153°²³±→←]+$")
_moteur = None


@dataclass
class Mot:
    coins: np.ndarray  # 4 x 2, pixels de l'image d'origine ; haut gauche, haut droite, bas droite, bas gauche
    texte: str
    score: float
    lettres: np.ndarray = None  # boîtes x0 y0 x1 y1 des caractères détachés du dessin
    niveaux: tuple = ()  # haut et bas habituels des lettres, depuis le coin haut gauche
    cotes: tuple = ()  # début et fin du texte, de même


def moteur():
    global _moteur
    if _moteur is None:
        from rapidocr import RapidOCR
        logging.getLogger("RapidOCR").setLevel(logging.ERROR)
        _moteur = RapidOCR(params={"Global.log_level": "error"})
    return _moteur


def plausible(s: str, score: float) -> bool:
    """Écarte galets, hachures et flèches pris pour des caractères."""
    s = s.strip()
    if not s or not LATIN.match(s) or score < .85:  # mieux vaut un dessin juste qu'un mot faux
        return False
    utiles = re.sub(r"[^0-9A-Za-z\u00c0-\u017f?]", "", s)
    if not utiles:
        return False
    if len(utiles) == 1:
        return len(s) == 1 and score > .88 and s in "?ABCDEFGHJKLMNPRSTUVWXYZ"
    if re.fullmatch(r"[oO0QDCcIl1iuvwnmrLJUVv\W_]+", s) and not re.search(r"\d{2}|[1-9]", s):
        return score > .93 and len(utiles) > 3  # « ooo », « Il »... : des dessins
    return True


def lire(image, trait: float, avancer=lambda i, n: True) -> list[Mot]:
    """`image` : gris ou BGR. `trait` : épaisseur du trait en pixels, qui fixe
    l'agrandissement. `avancer(i, n)` renvoie False pour arrêter."""
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    H, L = image.shape[:2]
    f = float(np.clip(3.2 / max(trait, .3), .2, 3.0))
    pas = (ZONE - RECOUVREMENT) / f
    nx, ny = max(1, math.ceil((L - RECOUVREMENT / f) / pas)), max(1, math.ceil((H - RECOUVREMENT / f) / pas))
    zones = [(int(i * pas), int(j * pas)) for j in range(ny) for i in range(nx)]
    trouves = []
    for n, (x, y) in enumerate(zones):
        if not avancer(n, len(zones)):
            return []
        z = image[y:y + math.ceil(ZONE / f), x:x + math.ceil(ZONE / f)]
        if min(z.shape[:2]) < 4 or np.ptp(z[::3, ::3]) < 40:
            continue  # zone blanche
        g = cv2.resize(z, None, fx=f, fy=f, interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_CUBIC)
        h, l = g.shape[:2]
        g = cv2.copyMakeBorder(g, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=(255, 255, 255))
        r = moteur()(g, use_cls=False)
        for q, s, score in zip(r.boxes if r.boxes is not None else (), r.txts or (), r.scores or ()):
            q = np.asarray(q, float) - 30
            if not plausible(s, float(score)):
                continue
            # coupé par le bord de la zone : la zone voisine le voit en entier
            a, b = q.min(0), q.max(0)
            if ((a[0] < 3 and x > 0) or (a[1] < 3 and y > 0) or (b[0] > l - 3 and x + z.shape[1] < L)
                    or (b[1] > h - 3 and y + z.shape[0] < H)):
                continue
            trouves.append(Mot(q / f + (x, y), s.strip(), float(score)))
    avancer(len(zones), len(zones))
    return [m for m in _uniques(trouves) if _isoler(m, image, trait)]


def _isoler(m: Mot, image, trait) -> bool:
    """Repère les lettres sous le mot. Un trait qui déborde de la boîte n'en est
    pas une : s'il ne reste rien, le « mot » était un morceau de dessin."""
    q = m.coins
    haut = float(np.hypot(*(q[3] - q[0])))
    larg = float(np.hypot(*(q[1] - q[0])))
    if haut < 2 or larg < 2:
        return False
    marge = int(.5 * haut + 3)
    a = np.maximum(q.min(0).astype(int) - marge, 0)
    b = np.minimum(q.max(0).astype(int) + marge + 1, (image.shape[1], image.shape[0]))
    z = image[a[1]:b[1], a[0]:b[0]].min(axis=2)
    if z.size < 9 or np.ptp(z) < 30:
        return False
    f = float(np.clip(50 / haut, 1, 4))  # agrandir sépare les lettres presque collées à une paroi
    if f > 1:
        z = cv2.resize(z, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
    seuil, _ = cv2.threshold(z, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    u = (q[1] - q[0]) / larg
    v = np.array([-u[1], u[0]])
    for niveau in (1.0, .75):  # encre franche seulement, si les lettres touchent le dessin
        encre = ((z < seuil * niveau) * 255).astype(np.uint8)
        if _lettres(m, encre, f, a, q[0], u, v, haut, larg, trait):
            return True
    return False


def _lettres(m, encre, f, a, o, u, v, haut, larg, trait) -> bool:
    n, et, st, _ = cv2.connectedComponentsWithStats(encre, connectivity=8)
    ys, xs = np.nonzero(encre)
    if n < 2:
        return False
    p = np.stack([xs, ys], 1) / f + a + .5 / f - o
    s, t = p @ u, p @ v
    num = et[ys, xs]
    dans = (s > -.15 * haut) & (s < larg + .15 * haut) & (t > -.15 * haut) & (t < 1.15 * haut)
    total, dedans = np.bincount(num, minlength=n), np.bincount(num[dans], minlength=n)

    def bornes(x):
        lo, hi = np.full(n, 1e9), np.full(n, -1e9)
        np.minimum.at(lo, num, x)
        np.maximum.at(hi, num, x)
        return lo, hi
    (t0, t1), (s0, s1) = bornes(t), bornes(s)
    taille = t1 - t0
    lettre = (dedans >= .97 * total) & (total >= max(2, trait * trait * .5 * f * f)) & (taille < 1.25 * haut)
    lettre[0] = False
    if not (lettre & (taille > .3 * haut)).any():
        return False
    ref = np.median(taille[lettre & (taille > .3 * haut)])
    grand = lettre & (taille > .6 * ref) & (taille < 1.6 * ref)
    h0, h1 = float(np.median(t0[grand])), float(np.median(t1[grand]))
    h = h1 - h0
    # accents, points, traits d'union : petits, mais au niveau du mot ; un tiret ou un galet voisin, non
    bas = .5 if "?" in m.texte or "!" in m.texte else .3
    # l'accent d'une majuscule est au-dessus de la plus haute lettre, pas de la lettre ordinaire
    signe = (t0 > float(t0[grand].min()) - .5 * h) & (t1 < h1 + bas * h) & (taille < .5 * h) & ((t0 + t1) / 2 < h1 + (bas - .15) * h)
    signe &= (s1 > s0[grand].min() - .3 * h) & (s0 < s1[grand].max() + .15 * h)
    lettre &= grand | signe
    if total[lettre].sum() < (.9 if len(m.texte) < 2 else .5) * max(dedans.sum(), 1):
        return False
    b = st[lettre]
    m.lettres = np.stack([b[:, 0], b[:, 1], b[:, 0] + b[:, 2], b[:, 1] + b[:, 3]], 1) / f + np.tile(a, 2)
    m.niveaux = (h0, h1)
    m.cotes = (float(s0[lettre].min()), float(s1[lettre].max()))
    return h > .25 * haut


def _uniques(mots):
    res = []
    for m in sorted(mots, key=lambda m: -len(m.texte) * m.score):
        c = m.coins.mean(0)
        if not any(cv2.pointPolygonTest(r.coins.astype(np.float32), tuple(map(float, c)), False) >= 0
                   or cv2.pointPolygonTest(m.coins.astype(np.float32), tuple(map(float, r.coins.mean(0))), False) >= 0
                   for r in res):
            res.append(m)
    return res
