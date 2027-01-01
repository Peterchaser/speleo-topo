"""Lecture des archives TopoDroid (.zip : survey.sql + croquis .tdr).

Formats relevés dans le code source de TopoDroid (DataHelper.dumpToFile,
DrawingIO, Drawing*Path.loadDataStream). Les croquis sont en unités de scène,
20 par mètre, origine (100, 120) à la station de départ, nord magnétique.
"""
from __future__ import annotations

import math
import re
import struct
import zipfile
from dataclasses import dataclass, field, replace

from . import reseau
from .modele import COUPE, PLAN, Element, Releve, Visee, cle, nouvel_id
from .symboles import type_connu

ECHELLE, CX, CY = 20.0, 100.0, 120.0
TYPE_PLAN, TYPE_COUPE, TYPE_PROJETEE = 1, 2, 8
TYPES_SECTION = (0, 3, 5, 7, 9)


class ErreurImport(Exception):
    pass


@dataclass
class Resultat:
    releve: Releve
    elements: list = field(default_factory=list)
    reperes: dict = field(default_factory=dict)
    messages: list = field(default_factory=list)


# --- survey.sql -------------------------------------------------------------
_INSERT = re.compile(r"INSERT\s+into\s+(\w+)\s+values\(\s*", re.I)
_VALEUR = re.compile(r'\s*(?:"([^"]*)"|([^,")]+))\s*([,)])')


def lire_sql(texte: str) -> dict[str, list[list]]:
    """Les guillemets internes sont remplacés par \\x1b par TopoDroid ; les
    textes peuvent contenir virgules, parenthèses et retours à la ligne."""
    tables: dict[str, list[list]] = {}
    i = 0
    while m := _INSERT.search(texte, i):
        i, ligne = m.end(), []
        while v := _VALEUR.match(texte, i):
            i = v.end()
            if v[1] is not None:
                ligne.append(v[1].replace("\x1b", '"'))
            else:
                try:
                    ligne.append(float(v[2]))
                except ValueError:
                    ligne.append(v[2].strip())
            if v[3] == ")":
                break
        tables.setdefault(m[1].lower(), []).append(ligne)
    return tables


def _moyenne(mesures):
    x = y = z = 0.0
    for l, a, p in mesures:
        a, p = math.radians(a), math.radians(p)
        x += l * math.sin(a) * math.cos(p)
        y += l * math.cos(a) * math.cos(p)
        z += l * math.sin(p)
    n = len(mesures)
    x, y, z = x / n, y / n, z / n
    plat = math.hypot(x, y)
    return (math.sqrt(plat * plat + z * z), math.degrees(math.atan2(x, y)) % 360,
            math.degrees(math.atan2(z, plat)))


def lire_visees(lignes, messages) -> tuple:
    visees, derniere, mesures, ignorees = [], None, [], 0

    def clore():
        if derniere is not None and len(mesures) > 1:
            l, a, p = _moyenne(mesures)
            visees[derniere] = replace(visees[derniere], longueur=l, azimut=a, pente=p)

    for s in sorted(lignes, key=lambda s: s[1]):
        _, _, de, a, lon, az, pente, *_ = s
        ext, flag, leg, statut, com = int(s[11]), int(s[12]), int(s[13]), int(s[14]), s[15]
        if statut != 0 or flag & 4:
            ignorees += statut != 1
            continue
        if not de and not a:
            if leg == 1 and derniere is not None:  # mesures répétées de la même visée
                mesures.append((lon, az, pente))
            continue
        if leg == 3:
            continue
        if not de:  # rayonnante rattachée à l'arrivée : on la retourne
            de, a, az, pente = a, "", (az + 180) % 360, -pente
        if ext in (-1, 0, 1):
            e = float(ext) + float(s[19])
        elif ext in (2, 3):
            e = 0.0
        else:
            e = 1.0 if az < 180 else -1.0
        v = Visee(de, a, lon, az, pente, e, bool(flag & 1), bool(flag & 2), com)
        if a:
            clore()
            derniere, mesures = len(visees), [(lon, az, pente)]
        visees.append(v)
    clore()
    if ignorees:
        messages.append(f"{ignorees} visées marquées douteuses dans TopoDroid, ignorées.")
    return tuple(visees)


# --- croquis .tdr -------------------------------------------------------------
class _Flux:
    def __init__(self, d: bytes):
        self.d, self.i = d, 0

    def _lire(self, f, n):
        if self.i + n > len(self.d):
            raise EOFError
        v = struct.unpack_from(f, self.d, self.i)[0]
        self.i += n
        return v

    def octet(self):
        return self._lire(">B", 1)

    def entier(self):
        return self._lire(">i", 4)

    def reel(self):
        return self._lire(">f", 4)

    def texte(self):
        n = self._lire(">H", 2)
        if self.i + n > len(self.d):
            raise EOFError
        s = self.d[self.i:self.i + n].decode("utf-8", "replace").replace("\0", "")
        self.i += n
        return s

    def point(self):
        return (self.reel() - CX) / ECHELLE, -(self.reel() - CY) / ECHELLE


def _bezier(p0, c1, c2, p1, n=6):
    for k in range(1, n + 1):
        t = k / n
        u = 1 - t
        yield tuple(u**3 * p0[i] + 3 * u * u * t * c1[i] + 3 * u * t * t * c2[i] + t**3 * p1[i]
                    for i in (0, 1))


def _chemin(f: _Flux):
    n = f.entier()
    pts = []
    for _ in range(n):
        p = f.point()
        if f.octet() == 1:
            c1, c2 = f.point(), f.point()
            if pts:
                pts.extend(_bezier(pts[-1], c1, c2, p))
                continue
        pts.append(p)
    return tuple(pts)


_TAILLES = {-2: 0.5, -1: 0.7, 0: 1.0, 1: 1.4, 2: 2.0}


def _ligne(f: _Flux, v: int, creer):
    nom = f.texte()
    if v >= 401147:
        f.texte()
    ferme, inverse = f.octet() == 1, f.octet() == 1
    f.entier()
    for mini in (602055, 401090, 401160, 604088):
        if v >= mini:
            f.entier()
    f.texte()
    creer("ligne", nom, _chemin(f), ferme=ferme, inverse=inverse)


def _aire(f: _Flux, v: int, creer):
    nom = f.texte()
    if v >= 401147:
        f.texte()
    f.texte(), f.entier(), f.octet()
    angle = f.reel()
    for mini in (401090, 401160, 604096):
        if v >= mini:
            f.entier()
    if v >= 604098:
        f.texte()
    creer("aire", nom, _chemin(f), ferme=True, angle=angle)


def _symbole(f: _Flux, v: int, creer):
    p, nom = f.point(), f.texte()
    if v >= 401147:
        f.texte()
    angle, taille = f.reel(), f.entier()
    for mini in (401090, 401160):
        if v >= mini:
            f.entier()
    texte = f.texte() if v >= 303066 else ""
    f.texte()
    creer("point", nom, (p,), angle=angle, taille=_TAILLES.get(taille, 1.0), texte=texte)


def _entete_texte(f: _Flux, v: int, strict: bool):
    p = f.point()
    angle = f.reel() if v > 207043 else 0.0
    taille = f.entier()
    for mini in (401090, 401160):
        if v > mini or (v == mini and not strict):
            f.entier()
    texte = f.texte()
    f.texte()
    return p, angle, _TAILLES.get(taille, 1.0), texte


def lire_tdr(donnees: bytes, cadre: str, releve: str):
    """Renvoie (éléments en mètres, {station: (x, y)}, type de croquis, complet)."""
    f = _Flux(donnees)
    elements, stations, v, genre, complet = [], {}, 0, None, False

    def creer(g, t, pts, **k):
        if len(pts) >= {"ligne": 2, "aire": 3}.get(g, 1) and all(map(math.isfinite, sum(pts, ()))):
            elements.append(Element(nouvel_id(), g, type_connu(g, t) if g != "texte" else t, pts, cadre, releve,
                                    origine=t.removeprefix("u:") if g != "texte" else "", **k))

    try:
        while True:
            c = chr(f.octet())
            if c == "V":
                v = f.entier()
            elif c == "I":
                f.i += 16
                if f.entier() == 1:
                    f.i += 16
            elif c == "S":
                f.texte()
                genre = f.entier()
                if genre == TYPE_PROJETEE:
                    f.entier()
                f.texte(), f.texte(), f.texte()
            elif c == "N":
                f.entier()
            elif c == "P":
                _symbole(f, v, creer)
            elif c == "L":
                _ligne(f, v, creer)
            elif c == "A":
                _aire(f, v, creer)
            elif c == "T":
                p, angle, taille, texte = _entete_texte(f, v, True)
                creer("texte", "texte", (p,), angle=angle, taille=taille, texte=texte)
            elif c == "Y":
                p, _, _, texte = _entete_texte(f, v, False)
                f.entier()
                if v >= 602067:
                    f.texte()
                    if f.entier() == 1:
                        f.i += 12
                creer("point", "photo", (p,), texte=texte)
            elif c == "Z":
                _entete_texte(f, v, False)
                f.entier()
            elif c == "J":
                f.entier(), f.point()
                for mini in (401090, 401160):
                    if v >= mini:
                        f.entier()
            elif c == "U":
                p = f.point()
                f.entier()
                for mini in (401090, 401160):
                    if v >= mini:
                        f.entier()
                stations.setdefault(f.texte(), p)
            elif c == "X":
                p, nom = f.point(), f.texte()
                for mini in (401090, 401160):
                    if v >= mini:
                        f.entier()
                if v >= 207038 and f.entier() != -1:
                    f.i += 8
                stations[nom] = p
            elif c == "D":
                f.i += 20
                for _ in range(4):
                    f.texte()
            elif c == "F":
                continue
            elif c == "E":
                complet = True
                break
            else:
                break
    except (EOFError, struct.error):
        pass
    return elements, stations, genre, complet


def _repere_croquis(releve: Releve, depart: str, cadre: str) -> dict:
    """Positions des stations telles que TopoDroid les place sous le croquis."""
    r = reseau.calculer([replace(releve, declinaison=0.0)], [], [])
    pos = r.positions(cadre)
    o = pos.get(cle(releve.nom, depart))
    return {} if o is None else {k: (x - o[0], y - o[1]) for k, (x, y) in pos.items()}


def importer(chemin: str, nom_libre=lambda n: n) -> Resultat:
    try:
        with zipfile.ZipFile(chemin) as z:
            contenu = {n.rsplit("/", 1)[-1]: z.read(n) for n in z.namelist()
                       if n.endswith((".sql", ".tdr"))}
    except (zipfile.BadZipFile, OSError) as e:
        raise ErreurImport("Archive illisible. Il faut le .zip exporté par TopoDroid.") from e
    if "survey.sql" not in contenu:
        raise ErreurImport("Pas de survey.sql dans l'archive : ce n'est pas un export TopoDroid.")
    t = lire_sql(contenu["survey.sql"].decode("utf-8", "replace"))
    if not t.get("surveys"):
        raise ErreurImport("L'archive ne contient aucun relevé.")
    s = t["surveys"][0]
    messages: list[str] = []
    if len(s) > 8 and s[8] == 1:
        raise ErreurImport("Relevé en mode plongée (azimut + profondeur) : pas encore pris en charge.")
    nom_origine, nom = s[1], nom_libre(s[1])
    decl = s[4] if abs(s[4]) < 720 else 0.0
    if abs(s[4]) >= 720:
        messages.append("Déclinaison non renseignée dans TopoDroid : 0° utilisé (nord magnétique).")
    rel = Releve(nom, lire_visees(t.get("shots", []), messages), s[2].replace(".", "-"), s[3], decl,
                 "topodroid", s[5])
    if t.get("fixeds"):
        messages.append("Le relevé contient des points GPS : ils ne sont pas encore utilisés.")
    res = Resultat(rel, messages=messages)
    for p in t.get("plots", []):
        _, _, plot, genre, statut, depart = p[:6]
        donnees = contenu.get(f"{nom_origine}-{plot}.tdr")
        if statut != 0 or donnees is None:
            continue
        genre = int(genre)
        if genre == TYPE_PLAN:
            cadre = PLAN
        elif genre == TYPE_COUPE:
            cadre = COUPE
        elif genre in TYPES_SECTION or genre == TYPE_PROJETEE:
            cadre = f"section {nom} {plot}"
        else:
            continue
        els, stations, _, complet = lire_tdr(donnees, cadre, nom)
        if not complet:
            messages.append(f"Croquis {plot} : fin illisible, {len(els)} éléments récupérés.")
        if cadre in (PLAN, COUPE):
            ref = {cle(nom, k): xy for k, xy in stations.items()} if len(stations) > 1 else {}
            calcule = _repere_croquis(rel, depart, cadre)
            ref = {**calcule, **{k: v for k, v in ref.items() if k in calcule}}
            if not ref:
                messages.append(f"Croquis {plot} : station de départ {depart} introuvable, non recalé.")
            # un relevé peut avoir plusieurs plans, chacun avec son origine : on les ramène au premier
            premier = res.reperes.setdefault(cadre, ref)
            if premier is not ref:
                a, b = reseau.paires(ref, premier)
                els = [replace(e, points=tuple(reseau.deformer(e.points, a, b))) for e in els]
        res.elements.extend(els)
    if not res.elements:
        messages.append("Aucun croquis dans l'archive : seul le squelette est importé.")
    return res
