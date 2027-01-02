"""Modèle de données du projet.

Tous les objets sont immuables (frozen) : modifier = remplacer. Un instantané
pour « Annuler » n'est donc qu'une copie de listes, même sur 30 km de galeries.

Repères : plan = (est, nord) en mètres ; coupe = (distance développée, altitude).
Une station est désignée par la clé « relevé:nom ».
"""
from __future__ import annotations

import cmath
import json
import math
import os
import re
import tempfile
import uuid
import zipfile
from dataclasses import asdict, dataclass, fields, replace

from . import reseau

VERSION_FICHIER = 1
ECHELLE_TAILLES = 200.0  # dans un dessin, une taille de 1 est celle du papier au 1:200 ; elle suit ensuite le dessin
PLAN, COUPE = "plan", "coupe"


def est_plan(cadre: str) -> bool:
    """Le plan, ou un espace de dessin séparé vu en plan (« plan:Vue générale »)."""
    return cadre == PLAN or cadre.startswith(PLAN + ":")


def nom_cadre(cadre: str) -> str:
    if cadre in (PLAN, COUPE):
        return {PLAN: "Plan", COUPE: "Coupe développée"}[cadre]
    nom = cadre.split(":", 1)[1] if cadre.startswith((PLAN + ":", COUPE + ":")) else cadre
    return nom[:1].upper() + nom[1:]


def nouvel_id() -> str:
    return uuid.uuid4().hex[:12]


def cle(releve: str, station: str) -> str:
    return f"{releve}:{station}"


@dataclass(frozen=True)
class Visee:
    de: str
    a: str  # vide = visée rayonnante (habillage)
    longueur: float
    azimut: float
    pente: float
    extension: float = 1.0  # coupe développée : +1 droite, -1 gauche, 0 vertical
    surface: bool = False
    doublon: bool = False
    commentaire: str = ""


@dataclass(frozen=True)
class Releve:
    nom: str
    visees: tuple = ()
    date: str = ""
    equipe: str = ""
    declinaison: float = 0.0
    origine: str = "manuel"
    commentaire: str = ""


@dataclass(frozen=True)
class Lien:
    """Deux noms pour la même station physique : c'est le raccord entre relevés."""
    a: str
    b: str


@dataclass(frozen=True)
class Fixe:
    station: str
    x: float
    y: float
    z: float = 0.0
    provisoire: bool = False  # ignoré dès que le relevé est raccordé à un autre


@dataclass(frozen=True)
class Element:
    id: str
    genre: str  # ligne, aire, point, texte, fleche, cote
    type: str
    points: tuple  # ((x, y), ...)
    cadre: str = PLAN
    releve: str = ""
    texte: str = ""
    angle: float = 0.0  # degrés, sens horaire depuis le haut
    taille: float = 1.0
    ferme: bool = False
    inverse: bool = False
    lisse: bool = False
    origine: str = ""  # nom du symbole dans TopoDroid
    couleur: str = ""  # vide = celle du type
    epaisseur: float = 0.0  # mm sur le papier, choisie pour cette ligne ; 0 = celle de son type
    trait: float = 0.0  # épaisseur en mètres sur le terrain ; 0 = celle du type
    gras: bool = False
    serre: bool = False  # texte sur une courbe : espacement normal au lieu de s'étaler sur toute la courbe
    libre: bool = False  # remplissage qui ne s'arrête pas aux parois
    hauteur: float = 0.0  # texte : hauteur des majuscules en mètres ; 0 = d'après `taille`
    groupe: str = ""  # éléments sélectionnés et déplacés ensemble
    scan: str = ""  # scan dont l'élément a été tiré : il suit son calage


@dataclass(frozen=True)
class Scan:
    """monde = A * (px - i*py) + B, avec A et B complexes."""
    id: str
    nom: str
    image: str
    transfo: tuple = (0.1, 0.0, 0.0, 0.0)  # Re A, Im A, Re B, Im B
    cadre: str = PLAN
    releve: str = ""
    opacite: float = 0.5
    visible: bool = True
    source: str = ""  # PDF d'origine, pour relire ses tracés exacts
    page: int = 0
    cale: bool | None = None  # à sa vraie échelle ? None : projet d'avant la 0.7, à déterminer


@dataclass(frozen=True)
class Vue:
    id: str
    cadre: str
    centre: tuple
    echelle: float
    pos: tuple  # mm, coin haut gauche
    dim: tuple  # mm
    titre: str = ""
    parent: str = ""  # vue où ce détail est repéré
    repere: tuple = ()  # zone repérée dans le parent (xmin, ymin, xmax, ymax) ; vide = la zone même du détail
    caches: tuple = ()  # éléments masqués dans cette vue seulement
    isolee: bool = False  # séparée d'une autre vue du même espace : ce qu'on dessine va à la plus proche
    azimut: float = 0.0  # pour cadre « projection »
    squelette: bool = True
    stations: bool = False
    dessin: bool = True
    textes: bool = True
    scans: bool = False
    grille: bool = False


@dataclass(frozen=True)
class Planche:
    id: str
    nom: str
    format: str = "A3"
    paysage: bool = True
    vues: tuple = ()
    annotations: tuple = ()  # Element, points en mm sur la feuille
    legende: bool = True
    decor: tuple = ()  # (clé, dx, dy, grandeur) : titres, nord, barre, légende déplacés ; grandeur 0 = masqué


@dataclass(frozen=True)
class Infos:
    titre: str = "Nouvelle cavité"
    lieu: str = ""
    equipe: str = ""
    dessin: str = ""
    dates: str = ""
    societe: str = ""
    notes: str = ""
    developpement: str = ""  # saisis à la main, à défaut de squelette
    denivele: str = ""


LISTES = {"releves": Releve, "liens": Lien, "fixes": Fixe, "elements": Element,
          "scans": Scan, "planches": Planche}


def _depuis(classe, d: dict):
    connus = {f.name for f in fields(classe)}
    d = {k: v for k, v in d.items() if k in connus}
    for k, v in d.items():
        if isinstance(v, list):
            d[k] = tuple(tuple(x) if isinstance(x, list) else x for x in v)
    if classe is Releve:
        d["visees"] = tuple(_depuis(Visee, v) for v in d.get("visees", ()))
    if classe is Planche:
        d["vues"] = tuple(_depuis(Vue, v) for v in d.get("vues", ()))
        d["annotations"] = tuple(_depuis(Element, v) for v in d.get("annotations", ()))
    if classe is Element and d.get("genre") == "aire" and d.get("type") == "galets":
        d["type"] = "blocs"  # ce remplissage n'existe plus depuis la 0.8
    return classe(**d)


def sur_courbe(e: Element) -> bool:
    """Texte écrit le long d'une courbe : ses points sont ceux de la courbe."""
    return e.genre == "texte" and len(e.points) > 1


def a_points(e: Element) -> bool:
    """Élément qui se modifie point par point, et non par une boîte."""
    return e.genre not in ("texte", "point") or sur_courbe(e)


def redresser(angle: float) -> float:
    """Un texte penché de quelques degrés l'est à cause du scan."""
    a = (angle + 180) % 360 - 180
    return 0.0 if abs(a) < 4 else a


class ErreurFichier(Exception):
    pass


class Projet:
    def __init__(self):
        self.infos = Infos()
        self.releves: list[Releve] = []
        self.liens: list[Lien] = []
        self.fixes: list[Fixe] = []
        self.elements: list[Element] = []
        self.scans: list[Scan] = []
        self.planches: list[Planche] = []
        self.images: dict[str, bytes] = {}
        self.chemin = ""
        self.modifie = False
        self._annuler: list = []
        self._refaire: list = []
        self.reseau = reseau.calculer([], [], [])
        self.echelles: dict[str, float] = {}  # échelle de dessin de chaque espace : taille des nouveaux textes
        self.styles: dict[str, float] = {}  # épaisseur (mm) choisie pour toutes les lignes d'un type

    # --- historique -------------------------------------------------------
    def _etat(self):
        return (self.infos, {n: list(getattr(self, n)) for n in LISTES}, self.reseau, dict(self.styles), dict(self.echelles))

    def _appliquer(self, etat):
        self.infos = etat[0]
        for n, v in etat[1].items():
            setattr(self, n, list(v))
        self.reseau = etat[2]
        self.styles = dict(etat[3])
        self.echelles = dict(etat[4])
        self.modifie = True

    def memoriser(self):
        """À appeler avant chaque modification."""
        self._annuler.append(self._etat())
        del self._annuler[:-200]
        self._refaire.clear()
        self.modifie = True

    def annuler(self) -> bool:
        if not self._annuler:
            return False
        self._refaire.append(self._etat())
        self._appliquer(self._annuler.pop())
        return True

    def refaire(self) -> bool:
        if not self._refaire:
            return False
        self._annuler.append(self._etat())
        self._appliquer(self._refaire.pop())
        return True

    # --- accès ------------------------------------------------------------
    def position(self, station: str, cadre: str = PLAN):
        return self.reseau.positions(cadre).get(station)

    def cadres(self) -> list[str]:
        """Plan, coupe, puis les sections rencontrées."""
        autres = sorted({e.cadre for e in self.elements} | {s.cadre for s in self.scans})
        return [PLAN, COUPE] + [c for c in autres if c not in (PLAN, COUPE)]

    def echelle_dessin(self, cadre: str) -> float:
        return self.echelles.get(cadre, ECHELLE_TAILLES)

    def _deduire_echelles(self):
        """Projets d'avant la 0.9 : un dessin déjà mis à sa vraie échelle a des textes agrandis d'autant."""
        tailles: dict[str, list] = {}
        for e in self.elements:
            if e.genre in ("texte", "fleche", "aire", "point") and not e.hauteur and not e.scan:
                tailles.setdefault(e.cadre, []).append(e.taille)
        for cadre, l in tailles.items():
            m = sorted(l)[len(l) // 2]
            if not .5 < m < 2:
                self.echelles[cadre] = ECHELLE_TAILLES * m

    def cadre_libre(self, nom: str, modele: str = PLAN) -> str:
        """Nom d'un nouvel espace de dessin, du même genre (plan ou coupe) que `modele`."""
        genre = PLAN if est_plan(modele) else COUPE
        nom = nom.replace(":", " ").strip() or "Dessin"
        pris, base, n = {nom_cadre(c).lower() for c in self.cadres()}, nom, 2
        while nom.lower() in pris:
            nom, n = f"{base} {n}", n + 1
        return f"{genre}:{nom}"

    def nom_libre(self, nom: str) -> str:
        nom = nom.replace(":", "_").strip() or "releve"
        pris = {r.nom for r in self.releves}
        base, n = nom, 2
        while nom in pris:
            nom, n = f"{base} ({n})", n + 1
        return nom

    def remplacer(self, liste: str, ancien_id: str, nouveau):
        contenu = getattr(self, liste)
        for i, o in enumerate(contenu):
            if o.id == ancien_id:
                if nouveau is None:
                    del contenu[i]
                else:
                    contenu[i] = nouveau
                return

    def toutes_vues(self):
        return [(p, v) for p in self.planches for v in p.vues]

    def reperes_details(self) -> dict[str, str]:
        """Lettre (A, B, ... Z, AA...) de chaque vue de détail."""
        reperes = {}
        existantes = {v.id for _, v in self.toutes_vues()}
        for _, v in self.toutes_vues():
            if v.parent in existantes:
                n, lettre = len(reperes), ""
                while True:
                    lettre = chr(65 + n % 26) + lettre
                    n = n // 26 - 1
                    if n < 0:
                        break
                reperes[v.id] = lettre
        return reperes

    # --- noms : un détail et sa planche n'en ont qu'un, commun ---
    def detail_de(self, pl: Planche):
        """(lettre, vue) si cette planche est la feuille d'un détail, sinon None."""
        reperes = self.reperes_details()
        l = [v for v in pl.vues if v.id in reperes]
        return (reperes[l[0].id], l[0]) if len(l) == 1 else None

    def nom_planche(self, pl: Planche) -> str:
        """« Détail A : Les amonts des Galérics » pour la feuille d'un détail."""
        d = self.detail_de(pl)
        if not d:
            return pl.nom
        nom = d[1].titre or pl.nom
        return f"Détail {d[0]} : {nom}" if nom else f"Détail {d[0]}"

    def nom_detail(self, v: Vue) -> str:
        if v.titre:
            return v.titre
        pl = next((p for p in self.planches if any(x.id == v.id for x in p.vues)), None)
        return pl.nom if pl and self.detail_de(pl) else ""

    def renommer(self, id_: str, nom: str):
        """Renomme une planche ou une vue ; un détail et sa feuille changent ensemble."""
        nom = re.sub(r"^\s*détail\s+[A-Z]{1,2}\s*:\s*", "", nom, flags=re.I).strip()
        for i, pl in enumerate(self.planches):
            vue = next((v for v in pl.vues if v.id == id_), None)
            if pl.id != id_ and vue is None:
                continue
            d = self.detail_de(pl)
            if d and (vue is None or vue.id == d[1].id):
                vue, n = d[1], replace(pl, nom=nom)
            else:
                n = pl if vue else replace(pl, nom=nom)
            if vue:
                n = replace(n, vues=tuple(replace(v, titre=nom) if v.id == vue.id else v for v in n.vues))
            self.planches[i] = n
            return

    # --- topographie --------------------------------------------------------
    def recalculer(self):
        """Recalcule le réseau ; dessins et scans suivent leurs stations."""
        avant = self.reseau
        self.reseau = reseau.calculer(self.releves, self.liens, self.fixes)
        for cadre in (PLAN, COUPE):
            a, b = avant.positions(cadre), self.reseau.positions(cadre)
            if all(a[k] == b[k] for k in a.keys() & b.keys()):
                continue
            self._suivre(cadre, a, b, range(len(self.elements)))
            for i, s in enumerate(self.scans):
                if s.cadre == cadre and s.releve:
                    self.scans[i] = replace(s, transfo=reseau.transfo_scan(
                        s.transfo, *reseau.paires(a, b, s.releve)))

    def _suivre(self, cadre, avant, apres, indices):
        groupes: dict[str, list[int]] = {}
        for i in indices:
            if self.elements[i].cadre == cadre:
                groupes.setdefault(self.elements[i].releve, []).append(i)
        for nom, idx in groupes.items():
            p, q = reseau.paires(avant, apres, nom)
            pts = [pt for i in idx for pt in self.elements[i].points]
            nouveaux = reseau.deformer(pts, p, q)
            k = 0
            for i in idx:
                n = len(self.elements[i].points)
                self.elements[i] = replace(self.elements[i], points=tuple(nouveaux[k:k + n]))
                k += n

    def ajouter_releve(self, releve: Releve, elements=(), reperes=None, lien: Lien | None = None,
                       fixe: Fixe | None = None):
        """Ajoute un relevé et son dessin.

        `reperes` donne, par cadre, la position des stations dans le repère
        d'origine du croquis : {cadre: {clé: (x, y)}}. Le croquis est recalé
        sur la position définitive de ces stations.
        """
        self.releves.append(releve)
        if lien:
            self.liens.append(lien)
        if fixe:
            self.fixes.append(fixe)
        self.recalculer()
        debut = len(self.elements)
        self.elements.extend(elements)
        for cadre, avant in (reperes or {}).items():
            self._suivre(cadre, avant, self.reseau.positions(cadre),
                         range(debut, len(self.elements)))

    def recaler_scan(self, id_: str, transfo):
        """Change le calage d'un scan ; le dessin qui en est tiré suit."""
        s = next(s for s in self.scans if s.id == id_)
        A, B = complex(*s.transfo[:2]), complex(*s.transfo[2:])
        C, D = complex(*transfo[:2]), complex(*transfo[2:])
        k = C / A
        self.remplacer("scans", id_, replace(s, transfo=tuple(transfo), cale=True))
        for i, e in enumerate(self.elements):
            if e.scan == id_:
                z = [k * (complex(*p) - B) + D for p in e.points]
                angle = e.angle
                if e.genre == "texte":
                    angle = redresser(angle - math.degrees(cmath.phase(k)))
                self.elements[i] = replace(e, points=tuple((c.real, c.imag) for c in z), angle=angle,
                                           trait=e.trait * abs(k), hauteur=e.hauteur * abs(k))

    def raccorder(self, a: str, b: str):
        self.liens.append(Lien(a, b))
        self.recalculer()

    def supprimer_releve(self, nom: str):
        prefixe = nom + ":"
        self.releves = [r for r in self.releves if r.nom != nom]
        self.elements = [e for e in self.elements if e.releve != nom]
        self.liens = [l for l in self.liens
                      if not (l.a.startswith(prefixe) or l.b.startswith(prefixe))]
        self.fixes = [f for f in self.fixes if not f.station.startswith(prefixe)]
        self.recalculer()

    # --- fichier ------------------------------------------------------------
    def enregistrer(self, chemin: str, copie: bool = False):
        d = {"format": "speleotopo", "version": VERSION_FICHIER, "infos": asdict(self.infos),
             "styles": self.styles, "echelles": self.echelles}
        for n in LISTES:
            d[n] = [asdict(o) for o in getattr(self, n)]
        utiles = {n for s in self.scans for n in (s.image, s.source) if n}
        # Écriture à côté puis remplacement : une panne ne détruit pas l'ancien fichier.
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(chemin)), suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f, zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("projet.json", json.dumps(d, ensure_ascii=False))
                for nom in utiles:
                    z.writestr("images/" + nom, self.images[nom], zipfile.ZIP_STORED)
            os.replace(tmp, chemin)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        if not copie:
            self.chemin, self.modifie = chemin, False

    @classmethod
    def ouvrir(cls, chemin: str) -> "Projet":
        try:
            with zipfile.ZipFile(chemin) as z:
                d = json.loads(z.read("projet.json"))
                images = {n[7:]: z.read(n) for n in z.namelist() if n.startswith("images/")}
        except (zipfile.BadZipFile, KeyError, ValueError) as e:
            raise ErreurFichier("Ce fichier n'est pas un projet SpéléoTopo lisible.") from e
        if d.get("version", 0) > VERSION_FICHIER:
            raise ErreurFichier("Ce projet vient d'une version plus récente du logiciel.")
        p = cls()
        p.infos = _depuis(Infos, d.get("infos", {}))
        for n, c in LISTES.items():
            setattr(p, n, [_depuis(c, o) for o in d.get(n, [])])
        p.images = images
        p.styles = {str(k): float(v) for k, v in d.get("styles", {}).items()}
        if "echelles" in d:
            p.echelles = {str(k): float(v) for k, v in d["echelles"].items()}
        else:
            p._deduire_echelles()
        p.reseau = reseau.calculer(p.releves, p.liens, p.fixes)
        p.chemin = chemin
        return p
