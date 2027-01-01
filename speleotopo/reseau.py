"""Calcul du réseau topographique et déformation des dessins."""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

ORIGINE = "\0origine"
ECART_COMPOSANTES = 50.0  # m entre deux relevés non raccordés


@dataclass
class Boucle:
    longueur: float
    ecart: float
    stations: int

    @property
    def erreur(self) -> float:
        return 100 * self.ecart / self.longueur if self.longueur else 0.0


@dataclass
class Reseau:
    pos: dict = field(default_factory=dict)  # clé -> (x, y, z)
    h: dict = field(default_factory=dict)  # clé -> abscisse de coupe développée
    visees: list = field(default_factory=list)  # (clé de, clé à, visée)
    rayons: list = field(default_factory=list)  # (clé, (dx, dy, dz), dh)
    boucles: list = field(default_factory=list)
    composantes: int = 0
    developpement: float = 0.0
    denivele: float = 0.0
    alertes: list = field(default_factory=list)
    coupures: set = field(default_factory=set)  # indices de visées fermant une boucle
    _cache: dict = field(default_factory=dict)

    def positions(self, cadre: str) -> dict:
        if cadre not in self._cache:
            if cadre == "plan":
                p = {k: (v[0], v[1]) for k, v in self.pos.items()}
            elif cadre == "coupe":
                p = {k: (self.h[k], v[2]) for k, v in self.pos.items()}
            else:
                p = {}
            self._cache[cadre] = p
        return self._cache[cadre]

    def projection(self, azimut: float) -> dict:
        """Coupe projetée, en regardant dans la direction `azimut`."""
        a = math.radians(azimut)
        c, s = math.cos(a), math.sin(a)
        return {k: (v[0] * c - v[1] * s, v[2]) for k, v in self.pos.items()}


def vecteur(v, declinaison=0.0):
    a, p = math.radians(v.azimut + declinaison), math.radians(v.pente)
    plat = v.longueur * math.cos(p)
    return plat * math.sin(a), plat * math.cos(a), v.longueur * math.sin(p)


class _Union:
    def __init__(self):
        self.p = {}

    def racine(self, x):
        self.p.setdefault(x, x)
        r = x
        while self.p[r] != r:
            r = self.p[r]
        while self.p[x] != r:
            self.p[x], x = r, self.p[x]
        return r

    def unir(self, a, b):
        ra, rb = self.racine(a), self.racine(b)
        if ra != rb:
            self.p[rb] = ra


def calculer(releves, liens, fixes) -> Reseau:
    res = Reseau()
    connues, legs = {}, []
    for r in releves:
        for v in r.visees:
            if v.a:
                a, b = f"{r.nom}:{v.de}", f"{r.nom}:{v.a}"
                connues[a] = connues[b] = None
                legs.append((a, b, v, vecteur(v, r.declinaison)))
    for f in fixes:
        connues[f.station] = None
    if not connues:
        return res

    memes, comp = _Union(), _Union()
    for l in liens:
        if l.a in connues and l.b in connues:
            memes.unir(l.a, l.b)
        else:
            res.alertes.append(f"Raccord ignoré, station absente : {l.a} = {l.b}")

    # Arêtes : (u, v, vecteur, variance, dh)
    aretes = []
    for a, b, v, d in legs:
        u, w = memes.racine(a), memes.racine(b)
        comp.unir(u, w)
        aretes.append((u, w, d, max(v.longueur, 0.1), math.hypot(d[0], d[1]) * v.extension))
    nb_legs = len(aretes)
    fermes = {comp.racine(memes.racine(f.station)) for f in fixes if not f.provisoire}
    for f in fixes:
        n = memes.racine(f.station)
        c = comp.racine(n)
        if f.provisoire and c in fermes:
            continue
        fermes.add(c)  # un seul point provisoire par ensemble raccordé
        aretes.append((ORIGINE, n, (f.x, f.y, f.z), 1e-6, 0.0))

    voisins: dict = {}
    for i, (u, w, *_) in enumerate(aretes):
        voisins.setdefault(u, []).append((w, i, 1))
        voisins.setdefault(w, []).append((u, i, -1))

    racines = [ORIGINE] if ORIGINE in voisins else []
    ordre = racines + list(dict.fromkeys(memes.racine(k) for k in connues))
    parent, profondeur, groupes = {}, {}, []
    arbre = set()
    for r0 in ordre:
        if r0 in parent:
            continue
        parent[r0], profondeur[r0] = None, 0
        groupe, file = [r0], deque([r0])
        while file:
            u = file.popleft()
            for w, i, s in voisins.get(u, ()):
                if w not in parent:
                    parent[w], profondeur[w] = (u, i, s), profondeur[u] + 1
                    arbre.add(i)
                    groupe.append(w)
                    file.append(w)
        groupes.append(groupe)

    vec = np.array([a[2] for a in aretes], float).reshape(-1, 3)
    _compenser(aretes, vec, arbre, parent, profondeur, res)

    pos = {}
    limite = None
    for groupe in groupes:
        local = {groupe[0]: np.zeros(3)}
        for n in groupe[1:]:
            u, i, s = parent[n]
            local[n] = local[u] + s * vec[i]
        decal = np.zeros(3)
        if groupe[0] != ORIGINE and limite is not None:
            decal[0] = limite + ECART_COMPOSANTES - min(p[0] for p in local.values())
        for n, p in local.items():
            pos[n] = p + decal
        xs = [pos[n][0] for n in groupe if n != ORIGINE]
        limite = max(xs + ([limite] if limite is not None else []))

    h, coupures = _developper(aretes, nb_legs, voisins, ordre, comp)
    res.coupures = coupures
    res.composantes = len({comp.racine(n) for n in ordre if n != ORIGINE})
    for k in connues:
        n = memes.racine(k)
        res.pos[k] = tuple(float(c) for c in pos[n])
        res.h[k] = h[n]
    res.visees = [(a, b, v) for a, b, v, _ in legs]
    for r in releves:
        for v in r.visees:
            k = f"{r.nom}:{v.de}"
            if not v.a and k in res.pos:
                d = vecteur(v, r.declinaison)
                res.rayons.append((k, d, math.hypot(d[0], d[1]) * v.extension))
    sous_terre = [(a, b, v) for a, b, v in res.visees if not v.surface]
    res.developpement = sum(v.longueur for _, _, v in sous_terre if not v.doublon)
    zs = [res.pos[k][2] for a, b, _ in sous_terre for k in (a, b)]
    res.denivele = max(zs) - min(zs) if zs else 0.0
    if res.composantes > 1:
        res.alertes.append(f"{res.composantes} ensembles non raccordés entre eux.")
    return res


def _developper(aretes, nb_legs, voisins, ordre, comp):
    h, coupures, limite = {}, set(range(nb_legs)), None
    for r0 in ordre:
        if r0 == ORIGINE or r0 in h:
            continue
        local, file = {r0: 0.0}, deque([r0])
        while file:
            u = file.popleft()
            for w, i, s in voisins.get(u, ()):
                if i < nb_legs and w not in local:
                    local[w] = local[u] + s * aretes[i][4]
                    coupures.discard(i)
                    file.append(w)
        decal = 0.0 if limite is None else limite + ECART_COMPOSANTES - min(local.values())
        for n, v in local.items():
            h[n] = v + decal
        limite = max(h[n] for n in local)
    return h, coupures


def _compenser(aretes, vec, arbre, parent, profondeur, res):
    """Moindres carrés par les cycles : corrections minimales, pondérées par
    la longueur, qui annulent l'écart de chaque boucle."""
    cycles = []
    for i, (u, w, *_) in enumerate(aretes):
        if i in arbre:
            continue
        if u == w:
            res.alertes.append("Visée ignorée : ses deux stations sont la même.")
            continue
        cycle, a, b = {i: 1.0}, w, u
        while a != b:  # de w à u en remontant l'arbre
            if profondeur[a] >= profondeur[b]:
                p, e, s = parent[a]
                cycle[e] = cycle.get(e, 0.0) - s
                a = p
            else:
                p, e, s = parent[b]
                cycle[e] = cycle.get(e, 0.0) + s
                b = p
        cycles.append(cycle)
    if not cycles:
        return
    utiles = sorted({e for c in cycles for e in c})
    rang = {e: j for j, e in enumerate(utiles)}
    B = np.zeros((len(cycles), len(utiles)))
    for l, c in enumerate(cycles):
        for e, s in c.items():
            B[l, rang[e]] = s
    var = np.array([aretes[e][3] for e in utiles])
    ecarts = B @ vec[utiles]
    M = (B * var) @ B.T
    M[np.diag_indices_from(M)] += 1e-9
    vec[utiles] -= (var[:, None] * B.T) @ np.linalg.solve(M, ecarts)
    for c, e in zip(cycles, ecarts):
        lon = sum(math.dist((0, 0, 0), aretes[i][2]) for i in c if aretes[i][0] != ORIGINE)
        res.boucles.append(Boucle(lon, float(np.linalg.norm(e)), len(c)))


# --- le dessin suit les stations ------------------------------------------
def paires(avant: dict, apres: dict, releve: str = ""):
    """Stations communes, limitées à un relevé si possible."""
    communes = [k for k in avant if k in apres and (not releve or k.startswith(releve + ":"))]
    return [avant[k] for k in communes], [apres[k] for k in communes]


def similitude(p, q):
    """A, B complexes minimisant |A p + B - q|²."""
    p, q = np.asarray(p, complex), np.asarray(q, complex)
    pm, qm = p.mean(), q.mean()
    d = float((abs(p - pm) ** 2).sum())
    A = ((p - pm).conj() * (q - qm)).sum() / d if d > 1e-9 else 1.0
    return complex(A), complex(qm - A * pm)


def transfo_scan(t, p, q):
    if not p:
        return t
    A, B = similitude([complex(*a) for a in p], [complex(*a) for a in q])
    a, b = complex(t[0], t[1]), complex(t[2], t[3])
    a, b = A * a, A * b + B
    return a.real, a.imag, b.real, b.imag


def deformer(points, p, q, voisins=12):
    """Moindres carrés mobiles : autour de chaque point, similitude locale qui
    envoie les stations p sur q. Une station entraîne exactement le dessin posé
    dessus ; un déplacement d'ensemble ne déforme rien."""
    if not points or not p:
        return list(points)
    v = np.array([complex(*a) for a in points])
    P = np.array([complex(*a) for a in p])
    Q = np.array([complex(*a) for a in q])
    d = Q - P
    if np.ptp(d.real) < 1e-9 and np.ptp(d.imag) < 1e-9:
        r = v + d[0]
    else:
        morceaux = []
        P0, Q0, taille = P, Q, 200
        for k in range(0, len(v), taille):
            x = v[k:k + taille, None]
            P, Q = P0, Q0
            if len(P0) > 4 * voisins:
                # Présélection exacte : les plus proches voisines de tout point du
                # paquet sont à moins de d + 2R de son centre.
                c = x.mean()
                dc = abs(P0 - c)
                pres = dc <= np.partition(dc, voisins)[voisins] + 2 * abs(x - c).max() + 1e-9
                P, Q = P0[pres], Q0[pres]
            dist = abs(x - P[None, :])
            if len(P) > voisins:
                idx = np.argpartition(dist, voisins, axis=1)[:, :voisins + 1]
                dd = np.maximum(np.take_along_axis(dist, idx, 1), 1e-6)
                # poids nul au bord du voisinage : pas de saut entre deux points voisins
                w = (1 / dd - 1 / dd.max(1, keepdims=True)) ** 2
                p_, q_ = P[idx], Q[idx]
            else:
                w = 1 / np.maximum(dist, 1e-6) ** 2
                p_, q_ = np.broadcast_to(P, dist.shape), np.broadcast_to(Q, dist.shape)
            w = w / np.maximum(w.sum(1, keepdims=True), 1e-300)
            pm, qm = (w * p_).sum(1, keepdims=True), (w * q_).sum(1, keepdims=True)
            den = (w * abs(p_ - pm) ** 2).sum(1, keepdims=True)
            num = (w * (p_ - pm).conj() * (q_ - qm)).sum(1, keepdims=True)
            A = np.where(den > 1e-9, num / np.maximum(den, 1e-9), 1.0)
            morceaux.append((A * (x - pm) + qm)[:, 0])
        r = np.concatenate(morceaux)
    return [(float(c.real), float(c.imag)) for c in r]
