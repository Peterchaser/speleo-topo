"""Les deux zones graphiques : l'espace de dessin (modèle) et la planche."""
from __future__ import annotations

import cmath
import math
from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QPlainTextEdit, QWidget

from .. import operations as op
from .. import rendu
from ..modele import ECHELLE_TAILLES, PLAN, Element, Vue, a_points, est_plan, nouvel_id, sur_courbe
from ..rendu import Cache, Peintre, Repere

VERT = "#138a4b"


ORANGE = "#ff7a00"


class EditeurTexte(QPlainTextEdit):
    """Saisie directement sur le dessin. Entrée : valider ; Maj + Entrée : nouvelle ligne ; Échap : annuler."""

    def __init__(self, canevas, texte, pos: QPointF, hauteur, valider):
        super().__init__(texte, canevas)
        self.valider, self.origine, self.fini = valider, texte, False
        px = int(min(max(hauteur * 1.39, 15), 60))
        f = QFont(rendu.POLICE)
        f.setPixelSize(px)
        self.setFont(f)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet(f"border: 2px solid {ORANGE}; background: white; color: black;")
        self.coin = QPointF(pos.x() - 7, pos.y() - px * 1.15 - 6)
        self.textChanged.connect(self._ajuster)
        self._ajuster()
        self.show()
        self.raise_()
        self.setFocus()
        self.selectAll()

    def _ajuster(self):
        m = self.fontMetrics()
        lignes = self.toPlainText().split("\n")
        l = max(m.horizontalAdvance(x) for x in lignes) + 34
        h = m.lineSpacing() * len(lignes) + 16
        c = self.parentWidget()
        l = min(max(l, 80), c.width() - 4)
        x = min(max(self.coin.x(), 2), c.width() - l - 2)
        y = min(max(self.coin.y(), 2), max(c.height() - h - 2, 2))
        self.setGeometry(int(x), int(y), int(l), int(h))

    def finir(self, garder):
        if self.fini:
            return
        self.fini = True
        t = self.toPlainText().strip()
        c = self.parentWidget()
        c.editeur = None
        self.hide()
        self.deleteLater()
        c.setFocus()
        if garder and t and t != self.origine:
            self.valider(t)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.finir(False)
        elif ev.key() in (Qt.Key_Return, Qt.Key_Enter) and not ev.modifiers() & Qt.ShiftModifier:
            self.finir(True)
        else:
            super().keyPressEvent(ev)

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        if ev.reason() != Qt.PopupFocusReason:
            self.finir(True)


def poignees(r: QRectF, tourner=True, cotes=False) -> dict:
    """Position écran des poignées d'une boîte de sélection."""
    d = {"no": r.topLeft(), "ne": r.topRight(), "so": r.bottomLeft(), "se": r.bottomRight()}
    if cotes:
        c = r.center()
        d |= {"o": QPointF(r.left(), c.y()), "e": QPointF(r.right(), c.y()), "n": QPointF(c.x(), r.top()),
              "s": QPointF(c.x(), r.bottom())}
    if tourner:
        d["tour"] = QPointF(r.center().x(), r.top() - 24)
    return d


OPPOSE = {"no": "se", "ne": "so", "so": "ne", "se": "no"}


def dessiner_poignees(qp, r: QRectF, d: dict):
    qp.setBrush(Qt.NoBrush)
    qp.setPen(QPen(QColor(ORANGE), 1, Qt.DashLine))
    qp.drawRect(r)
    qp.setPen(QPen(QColor(ORANGE), 1.5))
    if "tour" in d:
        qp.drawLine(d["tour"], QPointF(r.center().x(), r.top()))
    qp.setBrush(QColor("white"))
    for nom, q in d.items():
        if nom == "tour":
            qp.drawEllipse(q, 5, 5)
        else:
            qp.drawRect(QRectF(q.x() - 4.5, q.y() - 4.5, 9, 9))
    qp.setBrush(Qt.NoBrush)


def saisir_poignee(d: dict, pos: QPointF):
    nom = min(d, key=lambda n: (d[n] - pos).manhattanLength())
    return nom if (d[nom] - pos).manhattanLength() <= 12 else ""


class Canevas(QWidget):
    """Navigation : molette = zoom, bouton du milieu (ou Espace) = déplacement."""
    message = Signal(str)
    selection = Signal(object)
    change = Signal()
    fin_outil = Signal()

    def __init__(self, fenetre):
        super().__init__()
        self.f = fenetre
        self.cache = Cache()
        self.z = 1.0  # pixels par unité de papier (mm)
        self.glisse = None
        self.espace = False
        self.editeur = None
        self.outil = "selection"
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    @property
    def projet(self):
        return self.f.projet

    def _naviguer(self, ev) -> bool:
        if ev.button() == Qt.MiddleButton or (self.espace and ev.button() == Qt.LeftButton):
            self.glisse = ev.position()
            self.setCursor(Qt.ClosedHandCursor)
            return True
        return False

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Space and not ev.isAutoRepeat():
            self.espace = True
        elif ev.key() == Qt.Key_Escape:
            self.abandonner()
            self.fin_outil.emit()
        elif ev.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.terminer()
        elif ev.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.supprimer()
        elif ev.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and self.outil == "selection":
            n = 10 if ev.modifiers() & Qt.ShiftModifier else 1
            self.pousser(n * ((ev.key() == Qt.Key_Right) - (ev.key() == Qt.Key_Left)),
                         n * ((ev.key() == Qt.Key_Down) - (ev.key() == Qt.Key_Up)))
        else:
            super().keyPressEvent(ev)

    def keyReleaseEvent(self, ev):
        if ev.key() == Qt.Key_Space and not ev.isAutoRepeat():
            self.espace = False
        super().keyReleaseEvent(ev)

    def abandonner(self):
        pass

    def terminer(self):
        pass

    def supprimer(self):
        pass

    def pousser(self, dx, dy):
        """Flèches du clavier : déplacement en pixels."""

    def fermer_editeur(self):
        if self.editeur:
            self.editeur.finir(True)

    def _curseur(self):
        self.setCursor(Qt.ArrowCursor if self.outil == "selection" else Qt.CrossCursor)

    def _preparer(self):
        qp = QPainter(self)
        qp.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        return qp


class Edition(Canevas):
    """Dessiner et modifier les éléments d'un cadre (plan, coupe...). Sert à
    l'espace de dessin et aux vues actives des planches : chacun fournit
    `cadre`, `echelle`, `monde`, `pixel` et `metres`."""
    zone_choisie = Signal(tuple)
    cheminement = Signal(list, str, str)
    points_scan = Signal(list)
    texte_cree = Signal()  # le panneau de droite s'ouvre sur le nouveau texte


    def __init__(self, fenetre):
        super().__init__(fenetre)
        self.type_outil = ""
        self.sel = set()  # ids sélectionnés
        self.entre = ""  # groupe ouvert par un double-clic
        self.cadre_sel = self.ligne_visee = None
        self.points, self.souris = [], None
        self.trait = None  # tracé à main levée en cours
        self.geste = None  # (nature, données, originaux)
        self.sous_clic = None  # ce que le dernier clic désignait
        self.pts = set()  # points choisis sur la ligne sélectionnée
        self.ici = None  # endroit du dernier clic droit
        self.nb_points = 0  # points attendus par l'outil « points_scan »

    # une sélection d'un seul élément s'appelle « choisi », de plusieurs « lot »
    @property
    def choisi(self):
        return next(iter(self.sel)) if len(self.sel) == 1 else None

    @choisi.setter
    def choisi(self, v):
        self.sel = {v} if v else set()

    @property
    def lot(self):
        return self.sel if len(self.sel) > 1 else set()

    @lot.setter
    def lot(self, v):
        self.sel = set(v)

    def caches(self) -> set:
        """Éléments invisibles ici, donc impossibles à prendre."""
        return set()

    def elements_sel(self):
        return [e for e in self.projet.elements if e.id in self.sel and e.cadre == self.cadre] if self.sel else []

    def elements_lot(self):
        return self.elements_sel() if len(self.sel) > 1 else []

    def _annoncer(self):
        l = self.elements_sel()
        if {e.id for e in l} != self.sel or len(l) != 1 or max(self.pts, default=-1) >= len(l[0].points):
            self.pts = set()
        self.sel = {e.id for e in l}
        self.selection.emit(None if not l else l[0] if len(l) == 1 else tuple(l))
        self.update()

    def choisir(self, ids):
        if set(ids) != self.sel:
            self.pts = set()
        self.sel = set(ids)
        self._annoncer()

    def choisir_bloc(self):
        """Étend la sélection à tout ce qui va avec."""
        ids = set()
        for e in self.elements_sel():
            if e.id not in ids:
                ids |= op.bloc(self.projet, e, self.echelle)
        self.choisir(ids - self.caches())

    # --- boîte de sélection ---
    def _boite_ecran(self):
        l = self.elements_sel()
        if not l or (len(l) == 1 and a_points(l[0])):
            return None  # une ligne seule se modifie par ses points
        b = op.boite(l, self.echelle)
        r = QRectF(self.pixel((b[0], b[3])), self.pixel((b[2], b[1]))).normalized()
        return r.adjusted(-5, -5, 5, 5)

    def _surimpression(self, qp):
        l = self.elements_sel()
        if l:
            o = self.pixel((0.0, 0.0))
            k = 1 / self.metres(1)
            t = QTransform(k, 0, 0, -k, o.x(), o.y())
            qp.setBrush(Qt.NoBrush)
            qp.setPen(QPen(QColor(ORANGE), 2))
            for e in l:
                if len(e.points) > 1:
                    qp.drawPath(t.map(self.cache.element(e)[0]))
            r = self._boite_ecran()
            if r:
                dessiner_poignees(qp, r, poignees(r))
            elif len(l) == 1:
                qp.setPen(QPen(QColor(ORANGE), 1.5))
                visible = QRectF(self.rect())
                for i, a in enumerate(l[0].points):
                    a = self.pixel(a)
                    if visible.contains(a):
                        t = 4.5 if i in self.pts else 3
                        qp.setBrush(QColor("#d11" if i in self.pts else "white"))
                        qp.drawRect(QRectF(a.x() - t, a.y() - t, 2 * t, 2 * t))
                qp.setBrush(Qt.NoBrush)
        if self.cadre_sel:
            qp.setPen(QPen(QColor(ORANGE), 1, Qt.DashLine))
            qp.setBrush(Qt.NoBrush)
            qp.drawRect(QRectF(self.pixel(self.cadre_sel[0]), self.pixel(self.cadre_sel[1])).normalized())
        pts = list(self.trait or self.points)
        if self.souris and not self.trait and pts:
            pts.append(self.souris)
        if pts:
            qp.setPen(QPen(QColor(VERT), 2))
            qp.setBrush(Qt.NoBrush)
            ecran = [self.pixel(a) for a in pts]
            if self.outil == "zone" and len(ecran) > 1:
                qp.drawRect(QRectF(ecran[0], ecran[-1]).normalized())
            elif self.outil == "points_scan":
                for a in ecran:
                    qp.drawLine(a + QPointF(-7, 0), a + QPointF(7, 0))
                    qp.drawLine(a + QPointF(0, -7), a + QPointF(0, 7))
            else:
                qp.drawPolyline(ecran)
                if not self.trait:
                    for a in ecran:
                        qp.drawEllipse(a, 3, 3)

    # --- outils ---
    def choisir_outil(self, outil, type_="", nb_points=0):
        self.abandonner()
        self.outil, self.type_outil, self.nb_points = outil, type_, nb_points
        if outil != "selection":
            self.sel, self.entre = set(), ""
            self.selection.emit(None)
        self._curseur()
        aide = {
            "selection": "Cliquer ou tracer un rectangle pour sélectionner (Ctrl : ajouter). Glisser : déplacer. Coins : agrandir. Rond : tourner. Double-clic : modifier un texte ou entrer dans un groupe.",
            "ligne": "Cliquer point par point, ou dessiner en maintenant le bouton. Entrée ou clic droit : terminer. Échap : quitter.",
            "aire": "Entourer largement la zone, même en débordant : le remplissage s'arrête aux parois. Entrée ou clic droit : fermer.",
            "courbe": "Tracer la courbe que le texte doit suivre, point par point ou à main levée. Entrée ou clic droit : écrire le texte.",
            "point": "Cliquer pour poser le symbole ; glisser pour l'orienter.",
            "texte": "Cliquer à l'endroit du texte.",
            "fleche": "Cliquer ce qu'il faut désigner, puis l'endroit du texte.",
            "cote": "Cliquer les deux points à mesurer.",
            "zone": "Tracer le rectangle de la zone à détailler.",
            "cheminement": "Cliquer les stations le long de la galerie. Partir d'une station existante pour s'y raccorder. Entrée : terminer.",
        }
        self.message.emit(aide.get(outil, ""))
        self.update()

    def element_choisi(self):
        l = self.elements_sel()
        return l[0] if len(l) == 1 else None

    def station_proche(self, p, pixels=10):
        pos = self.projet.reseau.positions(self.cadre)
        k = min(pos, key=lambda k: math.dist(pos[k], p), default=None)
        return k if k and math.dist(pos[k], p) <= self.metres(pixels) else ""

    def accrocher(self, p, ev):
        """Extrémités de lignes et stations ; Alt désactive l'accrochage."""
        if ev.modifiers() & Qt.AltModifier or self.outil in ("points_scan", "point", "zone"):
            return p
        r, mieux = self.metres(8), None
        k = self.station_proche(p, 8)
        candidats = [self.projet.position(k, self.cadre)] if k else []
        if self.outil in ("ligne", "aire", "cote"):
            for e in self.projet.elements:
                if e.cadre == self.cadre and e.genre == "ligne":
                    candidats += (e.points[0], e.points[-1])
            if len(self.points) > 2 and self.outil == "ligne":
                candidats.append(self.points[0])
        for c in candidats:
            d = math.dist(c, p)
            if d < r:
                r, mieux = d, c
        return mieux or p

    def trouver(self, p):
        tol, trouve = self.metres(7), None
        zone = QRectF(p[0] - tol, p[1] - tol, 2 * tol, 2 * tol)
        aire, caches = None, self.caches()
        for e in reversed(self.projet.elements):
            if e.cadre != self.cadre or e.id in caches:
                continue
            path, boite = self.cache.element(e)
            if e.genre in ("point", "texte"):
                larg = 1.5
                m = max(e.taille * ECHELLE_TAILLES, rendu.LISIBLE * self.echelle) / 1000
                a = e.points[0]
                if e.genre == "texte":  # boîte du texte, orientation comprise
                    c = [QPointF(*q) for q in rendu.contour_texte(e)]
                    z = QPainterPath()
                    z.addPolygon(c + [c[0]])
                    if z.contains(QPointF(*p)) or z.intersects(zone):
                        return e
                    continue
                if (a[0] - 1.5 * m - tol <= p[0] <= a[0] + larg * m + tol
                        and abs(p[1] - a[1]) <= 2.5 * m + tol):
                    return e
            elif boite.adjusted(-tol, -tol, tol, tol).intersects(zone):
                pts = e.points + ((e.points[0],) if e.ferme else ())
                d = min((op.distance_segment(p, a, b) for a, b in zip(pts, pts[1:])), default=1e9)
                if d <= tol:
                    tol, trouve = d, e
                elif e.genre == "aire" and aire is None and path.contains(QPointF(*p)):
                    aire = e
        return trouve or aire

    def abandonner(self):
        if self.geste:  # glissement interrompu : on remet les éléments d'origine
            self._poser(self.geste[2])
        elif self.entre:
            self.entre = ""
        self.points, self.trait, self.geste, self.cadre_sel = [], None, None, None
        self.update()

    def _poser(self, elements: dict):
        self.projet.elements = [elements.get(e.id, e) for e in self.projet.elements]

    def _enregistrer_geste(self):
        """L'historique retient l'état d'avant le geste."""
        originaux = self.geste[2]
        self.geste = None
        apres = {e.id: e for e in self.projet.elements if e.id in originaux}
        if all(apres.get(i) is e for i, e in originaux.items()):
            return False
        self._poser(originaux)
        self.projet.memoriser()
        self._poser(apres)
        self.change.emit()
        return True

    def transformer(self, A, B):
        """Applique z -> A z + B à la sélection, en une seule étape annulable."""
        l = self.elements_sel()
        if l:
            self.projet.memoriser()
            self._poser({e.id: op.transformer(e, A, B) for e in l})
            self.change.emit()

    def agrandir(self, k=1.0, tourner=0.0):
        """Autour du centre de la sélection ; `tourner` en degrés, sens horaire."""
        b = op.boite(self.elements_sel(), self.echelle)
        if b and k > 0:
            c = complex((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
            A = cmath.rect(k, -math.radians(tourner))
            self.transformer(A, c - A * c)

    def pousser(self, dx, dy):
        self.transformer(1 + 0j, complex(self.metres(dx), -self.metres(dy)))

    def grouper(self):
        if len(self.sel) > 1:
            self.projet.memoriser()
            g = nouvel_id()
            self._poser({e.id: replace(e, groupe=g) for e in self.elements_sel()})
            self.entre = ""
            self.change.emit()

    def degrouper(self):
        l = self.elements_sel()
        if any(e.groupe for e in l):
            self.projet.memoriser()
            self._poser({e.id: replace(e, groupe="") for e in l})
            self.change.emit()

    def dupliquer(self):
        l = self.elements_sel()
        if not l:
            return
        self.projet.memoriser()
        d, groupes = self.metres(20), {}
        n = [replace(op.transformer(e, 1 + 0j, complex(d, -d)), id=nouvel_id(),
                     groupe=groupes.setdefault(e.groupe, nouvel_id()) if e.groupe else "") for e in l]
        self.projet.elements += n
        op.repartir(self.projet, n, getattr(self, "active", ""))
        self.sel = {e.id for e in n}
        self.change.emit()
        self._annoncer()

    def editer_texte(self, e):
        """Ouvre la saisie sur un texte, une annotation, une cote ou l'étiquette d'un symbole."""
        self.fermer_editeur()
        a = e.points[1] if e.genre == "fleche" else e.points[len(e.points) // 2 if sur_courbe(e) else 0]
        h = rendu.hauteur_monde(e) / self.metres(1)

        def valider(t):
            o = next((x for x in self.projet.elements if x.id == e.id), None)
            if o:
                self.projet.memoriser()
                self.projet.remplacer("elements", o.id, replace(o, texte=t))
                self.change.emit()
        self.editeur = EditeurTexte(self, e.texte, self.pixel(a), h, valider)

    def taille_neuve(self):
        """Taille d'un nouveau texte ou symbole : celle du dessin, mais lisible sur la planche où on le pose."""
        e = self.projet.echelle_dessin(self.cadre)
        if self is self.f.feuille:
            e = max(e, .4 * self.echelle)
        return e / ECHELLE_TAILLES

    def _ajouter(self, genre, type_, points, **k):
        if genre != "ligne":
            k.setdefault("taille", self.taille_neuve())
        e = Element(nouvel_id(), genre, type_, tuple(points), self.cadre,
                    op.releve_proche(self.projet, self.cadre, points[0]), **k)
        self.projet.memoriser()
        self.projet.elements.append(e)
        op.repartir(self.projet, [e], getattr(self, "active", ""))
        self.change.emit()
        return e

    def terminer(self):
        pts, self.points, self.trait = self.points, [], None
        if self.outil == "ligne" and len(pts) > 1:
            ferme = len(pts) > 3 and math.dist(pts[0], pts[-1]) < 1e-6
            self._ajouter("ligne", self.type_outil, pts[:-1] if ferme else pts, ferme=ferme, lisse=True)
        elif self.outil == "aire" and len(pts) > 2:
            self._ajouter("aire", self.type_outil, pts, ferme=True, lisse=True)
        elif self.outil == "courbe" and len(pts) > 1:
            self.ecrire_sur(pts)
        elif self.outil == "cheminement" and len(pts) > 1:
            d = self.station_proche(pts[0], .5)
            a = self.station_proche(pts[-1], .5)
            self.cheminement.emit(pts, d, a if a != d else "")
        self.update()

    def ecrire_sur(self, pts, ligne=None):
        """Texte réparti le long d'une courbe. `ligne` : ligne existante qu'il remplace."""
        s = self.f.demander_texte()
        if not s:
            return
        if ligne:
            self.projet.memoriser()
            n = Element(nouvel_id(), "texte", "texte", ligne.points, ligne.cadre, ligne.releve, texte=s, lisse=True,
                        scan=ligne.scan, taille=self.taille_neuve())
            self.projet.remplacer("elements", ligne.id, n)
            self.change.emit()
        else:
            n = self._ajouter("texte", "texte", pts, texte=s, lisse=True)
        self.texte_cree.emit()
        self.choisir({n.id})

    def texte_sur_ligne(self):
        e = self.element_choisi()
        if e and e.genre == "ligne":
            self.ecrire_sur(e.points, e)

    def _changer_ligne(self, nouvelles):
        """Remplace la ligne sélectionnée par zéro, une ou plusieurs autres."""
        e = self.element_choisi()
        self.projet.memoriser()
        i = self.projet.elements.index(e)
        self.projet.elements[i:i + 1] = nouvelles
        self.pts, self.sel = set(), {nouvelles[0].id} if nouvelles else set()
        self.change.emit()
        self._annoncer()

    def supprimer_points(self, trou=False):
        e = self.element_choisi()
        if e and self.pts:
            self._changer_ligne(op.sans_points(e, self.pts, trou))

    def ajouter_point(self, p=None):
        """Nouveau point sur la ligne sélectionnée, à l'endroit du clic droit."""
        e, p = self.element_choisi(), p or self.ici
        if not e or not a_points(e) or p is None:
            return
        pts = e.points + ((e.points[0],) if e.ferme else ())
        i = min(range(len(pts) - 1), key=lambda i: op.distance_segment(p, pts[i], pts[i + 1]))
        self._changer_ligne([replace(e, points=e.points[:i + 1] + (tuple(p),) + e.points[i + 1:])])

    def alleger(self):
        """Moins de points, sans que la forme change à l'œil."""
        e = self.element_choisi()
        if e and len(e.points) > 2:
            pts = tuple(op.simplifier(e.points, self.metres(1.5)))
            if len(pts) < len(e.points) and len(pts) >= (3 if e.ferme or e.genre == "aire" else 2):
                self._changer_ligne([replace(e, points=pts)])

    def supprimer(self):
        if self.pts and self.element_choisi():
            self.supprimer_points()
        elif self.elements_sel():
            self.projet.memoriser()
            self.projet.elements = [e for e in self.projet.elements
                                    if e.id not in self.sel or e.cadre != self.cadre]
            self.sel = set()
            self.selection.emit(None)
            self.change.emit()

    # --- souris ---
    def mousePressEvent(self, ev):
        self.fermer_editeur()
        self.setFocus()
        if self._naviguer(ev):
            return
        if ev.button() == Qt.RightButton:
            if self.outil == "selection":
                self._menu(ev)
            else:
                self.terminer()
            return
        if ev.button() != Qt.LeftButton:
            return
        p = self.accrocher(self.monde(ev.position()), ev)
        o = self.outil
        if o == "selection":
            self._saisir(self.monde(ev.position()), ev.position(), bool(ev.modifiers() & Qt.ControlModifier))
        elif o in ("ligne", "aire", "courbe"):
            self.points.append(p)
            self.trait = list(self.points)
        elif o == "cheminement":
            self.points.append(p)
        elif o in ("zone", "point"):
            self.points = [p]
        elif o == "texte":
            s = self.f.demander_texte()
            if s:
                n = self._ajouter("texte", "texte", [p], texte=s)
                self.texte_cree.emit()
                self.choisir({n.id})
        elif o in ("fleche", "cote"):
            self.points.append(p)
            if len(self.points) == 2:
                pts, self.points = self.points, []
                s = self.f.demander_texte() if o == "fleche" else ""
                if s or (o == "cote" and math.dist(*pts) > 1e-6):
                    self._ajouter(o, o, pts, texte=s)
                    self.texte_cree.emit()
        elif o == "points_scan":
            self.points.append(p)
            if len(self.points) >= self.nb_points:
                pts, self.points = self.points, []
                self.points_scan.emit(pts)
        self.update()

    def _choisir_lot(self, ids):
        self.choisi, self.lot = None, set(ids)
        if len(self.lot) == 1:
            self.choisi, self.lot = self.lot.pop(), set()
            self.selection.emit(self.element_choisi())
        else:
            self.selection.emit(tuple(self.elements_lot()) or None)

    def _menu(self, ev):
        self.ici = self.monde(ev.position())
        e = self.trouver(self.ici)
        if e and e.id not in self.sel:
            self.choisir(self._avec_groupe(e))
        if self.sel:
            self.f.menu_selection(ev.globalPosition().toPoint())

    def _avec_groupe(self, e):
        if e.groupe and e.groupe != self.entre:
            caches = self.caches()
            return {x.id for x in self.projet.elements
                    if x.groupe == e.groupe and x.cadre == self.cadre and x.id not in caches}
        return {e.id}

    def _commencer(self, nature, donnees):
        self.geste = (nature, donnees, {e.id: e for e in self.elements_sel()})

    def _saisir(self, p, ecran, ajouter=False):
        r = self._boite_ecran()
        if r and not ajouter:
            d = poignees(r)
            nom = saisir_poignee(d, ecran)
            if nom == "tour":
                self._commencer("tour", (complex(*self.monde(r.center())), complex(*p)))
                return
            if nom:
                vrai = poignees(r.adjusted(5, 5, -5, -5))  # sans la marge d'affichage
                self._commencer("echelle", (complex(*self.monde(vrai[OPPOSE[nom]])), complex(*self.monde(vrai[nom])),
                                            complex(*self.monde(r.center())), complex(*p)))
                return
        e = self.element_choisi()
        if e and ajouter and a_points(e):  # Ctrl : choisir plusieurs points
            i = min(range(len(e.points)), key=lambda i: math.dist(e.points[i], p))
            if math.dist(e.points[i], p) <= self.metres(7):
                self.pts ^= {i}
                self._annoncer()
                return
        if e and a_points(e) and not ajouter:
            i = min(range(len(e.points)), key=lambda i: math.dist(e.points[i], p))
            if math.dist(e.points[i], p) <= self.metres(7):
                if i not in self.pts:
                    self.pts = {i}
                self._annoncer()
                self._commencer("sommet", p)
                return
        e = self.trouver(p)
        if e:
            ids = self._avec_groupe(e)
            if ajouter:
                self.choisir(self.sel - ids if ids <= self.sel else self.sel | ids)
                return
            if e.groupe != self.entre:
                self.entre = ""
            self.sous_clic = ids
            if not ids <= self.sel:
                self.choisir(ids)
            self._commencer("deplacer", p)
        elif r and len(self.sel) > 1 and r.contains(ecran) and not ajouter:
            self._commencer("deplacer", p)  # l'intérieur de la boîte déplace tout le lot
        else:
            # avec une ligne sélectionnée, le rectangle choisit ses points
            ligne = e0 if (e0 := self.element_choisi()) and a_points(e0) else None
            self.ligne_visee = (ligne, ajouter) if ligne else None
            if not ligne:
                self.entre = ""
                if not ajouter and self.sel:
                    self.choisir(())
            self.cadre_sel = [p, p]

    def mouseDoubleClickEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            return
        if self.outil != "selection":  # deux points posés vite restent deux points
            self.mousePressEvent(ev)
            return
        self.geste = self.cadre_sel = None
        e = self.trouver(self.monde(ev.position()))
        if e is None:
            return
        self.entre = e.groupe
        self.choisir({e.id})
        if e.genre in ("texte", "fleche", "cote", "point"):
            self.editer_texte(e)

    def _glisser(self, p, ev):
        nature, d, originaux = self.geste
        maj = bool(ev.modifiers() & Qt.ShiftModifier)
        if nature == "sommet":
            (i, o), = originaux.items()
            dx, dy = p[0] - d[0], p[1] - d[1]
            if math.hypot(dx, dy) <= self.metres(3):
                dx = dy = 0.0
            self._poser({i: o if not dx and not dy else replace(o, points=tuple(
                (x + dx, y + dy) if n in self.pts else (x, y) for n, (x, y) in enumerate(o.points)))})
            return
        if nature == "deplacer":
            v = complex(p[0] - d[0], p[1] - d[1])
            if abs(v) <= self.metres(3):
                v = 0
            if maj:  # tout droit
                v = complex(v.real, 0) if abs(v.real) > abs(v.imag) else complex(0, v.imag)
            A, B, info = 1 + 0j, v, f"Déplacement {abs(v):.1f} m"
        elif nature == "echelle":
            ancre, coin, centre, depart = d
            if maj:
                ancre = centre
            u = coin - ancre
            # projection du curseur sur la diagonale : les proportions sont toujours gardées
            k = max(((complex(*p) - depart + u) * u.conjugate()).real / abs(u) ** 2, .02)
            A, B, info = complex(k), ancre * (1 - k), f"Agrandissement × {k:.2f}"
        else:
            centre, depart = d
            a = cmath.phase(complex(*p) - centre) - cmath.phase(depart - centre)
            if maj:
                a = math.radians(round(math.degrees(a) / 15) * 15)
            A = cmath.rect(1, a)
            B, info = centre - A * centre, f"Rotation {(-math.degrees(a) + 180) % 360 - 180:.0f}°"
        immobile = abs(A - 1) < 1e-12 and abs(B) < 1e-12
        self._poser(originaux if immobile else {i: op.transformer(e, A, B) for i, e in originaux.items()})
        self.message.emit(info.replace(".", ","))

    def mouseMoveEvent(self, ev):
        if self.glisse is not None:
            d = ev.position() - self.glisse
            self.glisse = ev.position()
            self._defiler(d)
            self.update()
            return
        brut = self.monde(ev.position())
        if self.trait is not None and ev.buttons() & Qt.LeftButton:
            if math.dist(self.trait[-1], brut) > self.metres(2):
                self.trait.append(brut)
        elif self.cadre_sel and ev.buttons() & Qt.LeftButton:
            self.cadre_sel[1] = brut
            self.update()
        elif self.geste and ev.buttons() & Qt.LeftButton:
            self._glisser(brut, ev)
        else:
            if self.outil == "selection":
                self._survol(ev.position())
            self.souris = self.accrocher(brut, ev) if self.outil != "selection" else brut
        axe = ("E", "N") if est_plan(self.cadre) else ("x", "z")
        self.f.coordonnees(f"{axe[0]} {brut[0]:.1f}   {axe[1]} {brut[1]:.1f} m")
        if self.outil != "selection" or self.geste:
            self.update()

    def mouseReleaseEvent(self, ev):
        if self.glisse is not None:
            self.glisse = None
            self._curseur()
            return
        if ev.button() != Qt.LeftButton:
            return
        p = self.monde(ev.position())
        if self.cadre_sel:
            a, self.cadre_sel = self.cadre_sel[0], None
            visee, self.ligne_visee = self.ligne_visee, None
            if visee:
                ligne, ajouter = visee
                z = QRectF(QPointF(*a), QPointF(*p)).normalized()
                dedans = {i for i, (x, y) in enumerate(ligne.points)
                          if z.left() <= x <= z.right() and z.top() <= y <= z.bottom()}
                if dedans and max(abs(a[0] - p[0]), abs(a[1] - p[1])) > self.metres(4):
                    self.pts = self.pts | dedans if ajouter else dedans
                    self._annoncer()
                    return
                if not ajouter:  # clic ou rectangle dans le vide : on quitte la ligne
                    self.entre = ""
                    self.choisir(())
            if max(abs(a[0] - p[0]), abs(a[1] - p[1])) > self.metres(4):
                z = QRectF(QPointF(*a), QPointF(*p)).normalized()
                caches = self.caches()
                dedans = {e.id for e in self.projet.elements if e.cadre == self.cadre and e.id not in caches
                          and all(z.left() <= x <= z.right() and z.top() <= y <= z.bottom() for x, y in e.points)}
                dedans |= {x for e in self.projet.elements if e.id in dedans for x in self._avec_groupe(e)}
                self.choisir(self.sel | dedans)
        elif self.trait is not None:
            debut = len(self.points) - 1
            libre, self.trait = self.trait[debut:], None
            if len(libre) > 3:  # main levée : on simplifie, puis on accroche la fin
                libre[-1] = self.accrocher(libre[-1], ev)
                self.points = self.points[:debut] + op.simplifier(libre, self.metres(1.2))
                self.terminer()
        elif self.outil == "point" and self.points:
            a, self.points = self.points[0], []
            d = math.dist(a, p)
            ang = math.degrees(math.atan2(p[0] - a[0], p[1] - a[1])) % 360 if d > self.metres(8) else 0.0
            self._ajouter("point", self.type_outil, [a], angle=ang)
        elif self.outil == "zone" and self.points:
            a, self.points = self.points[0], []
            if abs(a[0] - p[0]) > self.metres(8) and abs(a[1] - p[1]) > self.metres(8):
                self.zone_choisie.emit((min(a[0], p[0]), min(a[1], p[1]), max(a[0], p[0]), max(a[1], p[1])))
        elif self.geste:
            bouge = self._enregistrer_geste()
            if not bouge and self.sous_clic and self.sous_clic != self.sel:
                self.choisir(self.sous_clic)  # simple clic dans un lot : ne garder que cet élément
            self.sous_clic = None
        self.update()

    def _survol(self, pos):
        r = self._boite_ecran()
        nom = saisir_poignee(poignees(r), pos) if r else ""
        self.setCursor({"no": Qt.SizeFDiagCursor, "se": Qt.SizeFDiagCursor, "ne": Qt.SizeBDiagCursor,
                        "so": Qt.SizeBDiagCursor, "tour": Qt.CrossCursor}.get(nom, Qt.ArrowCursor))


class CanevasModele(Edition):
    """Dessin en mètres dans un cadre : plan, coupe ou section."""

    def __init__(self, fenetre):
        super().__init__(fenetre)
        self.cadre = PLAN
        self.centre = (0.0, 0.0)
        self.z = 4.0
        self.topodroid = False
        self.affichage = Vue("", PLAN, (0, 0), 200, (0, 0), (0, 0), stations=True, scans=True, grille=True)

    @property
    def echelle(self):
        """Échelle de dessin de l'espace affiché : taille des nouveaux textes et symboles."""
        return self.projet.echelle_dessin(self.cadre)

    # --- vue ---
    def rep(self):
        return Repere(self.centre, self.echelle)

    def monde(self, pos: QPointF):
        return self.rep().monde(((pos.x() - self.width() / 2) / self.z, (pos.y() - self.height() / 2) / self.z))

    def pixel(self, p):
        x, y = self.rep().mm(p)
        return QPointF(x * self.z + self.width() / 2, y * self.z + self.height() / 2)

    def metres(self, pixels):
        return pixels / self.z * self.echelle / 1000

    def choisir_cadre(self, cadre):
        if cadre != self.cadre:
            self.abandonner()
            self.cadre = cadre
            self.ajuster()

    def choisir_echelle(self, e):
        self.z *= e / self.echelle  # même grandeur à l'écran
        self.projet.echelles[self.cadre] = float(e)
        self.update()

    def ajuster(self):
        b = rendu.emprise(self.projet, self.cadre)
        for s in self.projet.scans:
            if s.cadre == self.cadre and s.visible:
                im = self.cache.image(self.projet, s.image)
                c = [op.pixel_vers_monde(s, p) for p in ((0, 0), (im.width(), 0), (0, im.height()),
                                                        (im.width(), im.height()))] + ([b[:2], b[2:]] if b else [])
                b = (min(x for x, _ in c), min(y for _, y in c), max(x for x, _ in c), max(y for _, y in c))
        b = b or (-20, -20, 20, 20)
        l, h = max(b[2] - b[0], 2) * 1.1, max(b[3] - b[1], 2) * 1.1
        self.centre = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        self.z = min(max(self.width(), 50) / l, max(self.height(), 50) / h) * self.echelle / 1000
        self.update()

    def paintEvent(self, _):
        qp = self._preparer()
        qp.fillRect(self.rect(), QColor("black" if self.topodroid else "white"))
        qp.translate(self.width() / 2, self.height() / 2)
        qp.scale(self.z, self.z)
        l, h = self.width() / self.z, self.height() / self.z
        v = replace(self.affichage, cadre=self.cadre, echelle=self.echelle)
        rendu.dessiner_contenu(Peintre(qp, 1 / self.z, self.topodroid), self.projet, v, self.rep(),
                               QRectF(-l / 2, -h / 2, l, h), self.cache)
        qp.resetTransform()
        self._surimpression(qp)

    def cadrer_sur(self, b):
        l, h = max(b[2] - b[0], .1) * 1.15, max(b[3] - b[1], .1) * 1.15
        self.centre = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        self.z = min(max(self.width(), 50) / l, max(self.height(), 50) / h) * self.echelle / 1000
        self.update()

    def _defiler(self, d):
        self.centre = (self.centre[0] - self.metres(d.x()), self.centre[1] + self.metres(d.y()))

    def wheelEvent(self, ev):
        avant = self.monde(ev.position())
        self.z = min(max(self.z * 1.0015 ** ev.angleDelta().y(), 1e-4), 400)
        apres = self.monde(ev.position())
        self.centre = (self.centre[0] + avant[0] - apres[0], self.centre[1] + avant[1] - apres[1])
        self.update()


class CanevasPlanche(Edition):
    """Une feuille, en millimètres. Un clic prend une vue, un texte, le nord, la
    légende... ; un double-clic dans une vue l'active pour modifier son contenu."""
    detail_choisi = Signal(str, tuple)  # vue, zone en mètres
    cartouche = Signal()
    ouvrir_detail = Signal(str)

    def __init__(self, fenetre):
        super().__init__(fenetre)
        self.id = ""
        self.haut = QPointF(0, 0)  # position écran du coin de la feuille
        self.quoi = None  # id de vue ou d'annotation, ou clé d'habillage
        self.active = ""  # vue dont on modifie le contenu
        self.boites = {}
        self.geste_feuille = None  # (nature, point de départ, planches d'origine, données)

    # --- vue active : mêmes outils que l'espace de dessin ---
    def vue_active(self):
        pl = self.planche()
        return next((v for v in pl.vues if v.id == self.active), None) if pl and self.active else None

    @property
    def cadre(self):
        v = self.vue_active()
        return v.cadre if v else PLAN

    @property
    def echelle(self):
        v = self.vue_active()
        return v.echelle if v else 200.0

    def monde(self, pos):
        return rendu.repere_vue(self.vue_active()).monde(self.mm(pos))

    def pixel(self, p):
        return self.ecran(rendu.repere_vue(self.vue_active()).mm(p))

    def metres(self, pixels):
        return pixels / self.z * self.echelle / 1000

    def _defiler(self, d):
        self.haut += d

    def caches(self):
        v = self.vue_active()
        return set(v.caches) if v else set()

    def activer_vue(self, v):
        self.fermer_editeur()
        self.active, self.quoi = v.id, None
        self.sel, self.entre = set(), ""
        self.choisir_outil("selection")
        self.selection.emit(None)
        self.message.emit("Vue active : ce qui est modifié ici l'est aussi dans le plan et les autres feuilles. "
                          "Cliquer hors de la vue, ou Échap, pour en sortir.")

    def desactiver(self):
        if self.active:
            self.abandonner()
            self.active, self.sel, self.entre = "", set(), ""
            self.selection.emit(None)
            self.fin_outil.emit()
            self.update()

    # --- feuille ---
    def planche(self):
        return next((p for p in self.projet.planches if p.id == self.id), None)

    def montrer(self, id_):
        self.fermer_editeur()
        self.id, self.quoi, self.active, self.sel = id_, None, "", set()
        self.ajuster()

    def ajuster(self):
        pl = self.planche()
        if pl:
            L, H = rendu.taille_feuille(pl)
            self.z = min((self.width() - 30) / L, (self.height() - 30) / H)
            self.z = max(self.z, .05)
            self.haut = QPointF((self.width() - L * self.z) / 2, (self.height() - H * self.z) / 2)
        self.update()

    def mm(self, pos):
        return (pos.x() - self.haut.x()) / self.z, (pos.y() - self.haut.y()) / self.z

    def ecran(self, p):
        return QPointF(p[0] * self.z + self.haut.x(), p[1] * self.z + self.haut.y())

    def choisir_outil(self, outil, type_="", nb_points=0):
        if self.active:
            super().choisir_outil(outil, type_, nb_points)
            return
        self.points, self.outil = [], outil
        self._curseur()
        self.message.emit({
            "zone": "Tracer un rectangle dans une vue : il deviendra un détail sur une nouvelle feuille.",
            "texte": "Cliquer à l'endroit du texte.",
            "fleche": "Cliquer ce qu'il faut désigner, puis l'endroit du texte.",
            "cote": "Cliquer deux points dans une même vue : la longueur réelle est calculée.",
            "selection": "Glisser : déplacer. Coin d'une vue : agrandir le dessin. Côté : recadrer. Double-clic : "
                         "modifier un texte, ou entrer dans une vue.",
        }.get(outil, "Double-cliquer d'abord dans une vue pour y dessiner."))
        self.update()

    def objet(self):
        """Vue ou annotation sélectionnée."""
        pl = self.planche()
        return next((o for o in pl.vues + pl.annotations if o.id == self.quoi), None) if pl else None

    def remplacer(self, id_, nouveau):
        pl = self.planche()

        def changer(t):
            return tuple(nouveau if o.id == id_ else o for o in t if o.id != id_ or nouveau is not None)
        self.projet.remplacer("planches", pl.id, replace(pl, vues=changer(pl.vues),
                                                         annotations=changer(pl.annotations)))

    def vue_sous(self, p):
        """La plus petite vue sous ce point : deux vues séparées d'un même dessin se chevauchent souvent."""
        return min((v for v in reversed(self.planche().vues) if rendu.rect_vue(v).contains(QPointF(*p))),
                   key=lambda v: v.dim[0] * v.dim[1], default=None)

    def _boite_annotation(self, a) -> QRectF:
        if a.genre == "texte":
            h = 2.4 * a.taille
            x, y = a.points[0]
            r = math.radians(a.angle)
            n = a.texte.count("\n")
            l = rendu.largeur_texte(a.texte or "?", h, a.gras)
            q = [QPointF(x + s * math.cos(r) - t * math.sin(r), y + s * math.sin(r) + t * math.cos(r))
                 for s, t in ((0, -h), (l, -h), (l, n * h * 1.875 + .25 * h), (0, n * h * 1.875 + .25 * h))]
            z = QPainterPath()
            z.addPolygon(q)
            return z.boundingRect()
        b = QRectF(QPointF(*a.points[0]), QPointF(*a.points[-1])).normalized()
        if a.genre == "fleche":
            h, (x, y) = 2.4 * a.taille, a.points[1]
            l = rendu.largeur_texte(a.texte or "?", h) + 1
            b = b.united(QRectF(x if x >= a.points[0][0] else x - l, y - h / 2, l, h))
        return b.adjusted(-1, -1, 1, 1)

    def _selection_mm(self):
        """(boîte en mm, agrandissable, côtés) de l'objet sélectionné."""
        o = self.objet()
        if isinstance(o, Vue):
            return rendu.rect_vue(o), True, True
        if o:
            return self._boite_annotation(o), o.genre != "cote", False
        if self.quoi in self.boites:
            if self.quoi.startswith("repere:"):
                v = next((v for _, v in self.projet.toutes_vues() if v.id == self.quoi[7:]), None)
                return self.boites[self.quoi], bool(v and v.repere), False
            return self.boites[self.quoi], not self.quoi.startswith("echelle:"), False
        return None

    def _poignees_feuille(self):
        s = self._selection_mm()
        if not s:
            return None, {}
        r = QRectF(self.ecran((s[0].left(), s[0].top())), self.ecran((s[0].right(), s[0].bottom())))
        o = self.objet()
        d = poignees(r, tourner=isinstance(o, Element) and o.genre == "texte", cotes=s[2]) if s[1] else {}
        return r, d

    def paintEvent(self, _):
        qp = self._preparer()
        qp.fillRect(self.rect(), QColor("#8d949c"))
        pl = self.planche()
        if not pl:
            return
        L, H = rendu.taille_feuille(pl)
        qp.translate(self.haut)
        qp.scale(self.z, self.z)
        qp.fillRect(QRectF(0, 0, L, H), QColor("white"))
        self.boites = rendu.dessiner_planche(qp, self.projet, pl, self.cache, 1 / self.z)
        qp.resetTransform()
        v = self.vue_active()
        if v:
            r = rendu.rect_vue(v)
            qp.setBrush(Qt.NoBrush)
            qp.setPen(QPen(QColor("#d11"), 2))  # comme la vue active de CATIA
            qp.drawRect(QRectF(self.ecran((r.left(), r.top())), self.ecran((r.right(), r.bottom()))))
            self._surimpression(qp)
            return
        r, d = self._poignees_feuille()
        if r:
            dessiner_poignees(qp, r, d)
        if self.points and self.souris:
            a, b = self.ecran(self.points[0]), self.ecran(self.souris)
            qp.setBrush(Qt.NoBrush)
            qp.setPen(QPen(QColor(VERT), 2))
            if self.outil == "zone":
                qp.drawRect(QRectF(a, b).normalized())
            else:
                qp.drawLine(a, b)

    def supprimer(self):
        if self.active:
            super().supprimer()
        elif self.quoi:
            self.projet.memoriser()
            if self.objet():
                self.remplacer(self.quoi, None)
            elif self.quoi.startswith("repere:"):
                v = next(v for _, v in self.projet.toutes_vues() if v.id == self.quoi[7:])
                op.remplacer_vue(self.projet, replace(v, parent="", repere=()))
            else:
                self._regler_decor(self.quoi, 0.0, 0.0, 0.0)
            self.quoi = None
            self.selection.emit(None)
            self.change.emit()

    def _regler_decor(self, cle, dx, dy, k):
        pl = self.planche()
        reste = tuple(d for d in pl.decor if d[0] != cle)
        self.projet.remplacer("planches", pl.id, replace(pl, decor=reste + ((cle, dx, dy, k),)))

    def pousser(self, dx, dy):
        if self.active:
            super().pousser(dx, dy)
        elif self.quoi:
            self.projet.memoriser()
            self._deplacer(self.planche(), self.quoi, dx / self.z, dy / self.z)
            self.change.emit()

    def _changer_repere(self, quoi, f):
        """Rectangle qui situe un détail dans sa vue d'ensemble."""
        enfant = next(v for _, v in self.projet.toutes_vues() if v.id == quoi[7:])
        parent = next(v for v in self.planche().vues if v.id == enfant.parent)
        r = rendu.repere_vue(parent)
        z = f(rendu.rect_detail(parent, enfant), r)
        a, b = r.monde((z.left(), z.bottom())), r.monde((z.right(), z.top()))
        if enfant.repere:
            n = replace(enfant, repere=(*a, *b))
        else:  # le détail montre cette zone même : il se recentre
            n = replace(enfant, centre=((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
        op.remplacer_vue(self.projet, n)

    def _deplacer(self, pl, quoi, dx, dy):
        """Déplace par rapport à l'état `pl` de la planche."""
        if quoi.startswith("repere:"):
            self._changer_repere(quoi, lambda z, r: z.translated(dx, dy))
            return
        for o in pl.vues:
            if o.id == quoi:
                self.remplacer(quoi, replace(o, pos=(o.pos[0] + dx, o.pos[1] + dy)))
                return
        for o in pl.annotations:
            if o.id == quoi:
                self.remplacer(quoi, op.transformer(o, 1 + 0j, complex(dx, dy), True))
                return
        x, y, k = next((d[1:] for d in pl.decor if d[0] == quoi), (0.0, 0.0, 1.0))
        self._regler_decor(quoi, x + dx, y + dy, k)

    def _agrandir(self, pl, quoi, ancre: QPointF, k, coin: QRectF):
        """Homothétie autour de `ancre` ; `coin` : boîte de départ, en mm."""
        if quoi.startswith("repere:"):
            self._changer_repere(quoi, lambda z, r: QRectF(ancre + (z.topLeft() - ancre) * k,
                                                           ancre + (z.bottomRight() - ancre) * k))
            return
        for o in pl.vues:
            if o.id == quoi:
                # le dessin et son cadre grandissent ensemble, et l'échelle affichée suit
                e = op.arrondir_echelle(o.echelle / k)
                k = o.echelle / e
                l, h = o.dim[0] * k, o.dim[1] * k
                x = ancre.x() - (ancre.x() - o.pos[0]) * k
                y = ancre.y() - (ancre.y() - o.pos[1]) * k
                self.remplacer(quoi, replace(o, echelle=e, dim=(l, h), pos=(x, y)))
                self.message.emit(f"Échelle 1:{rendu.nombre(e)}")
                return
        for o in pl.annotations:
            if o.id == quoi:
                a = complex(ancre.x(), ancre.y())
                self.remplacer(quoi, op.transformer(o, complex(k), a * (1 - k), True))
                return
        x, y, k0 = next((d[1:] for d in pl.decor if d[0] == quoi), (0.0, 0.0, 1.0))
        k = min(max(k, .2 / k0), 10 / k0)
        self._regler_decor(quoi, x + (ancre.x() - coin.left()) * (1 - k), y + (ancre.y() - coin.top()) * (1 - k),
                           k0 * k)

    def abandonner(self):
        if self.geste_feuille:
            self.projet.planches = self.geste_feuille[2]
            self.geste_feuille = None
        self.points = []
        if self.active:
            super().abandonner()
        self.update()

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape and self.active and self.outil == "selection" and not self.geste:
            if self.sel or self.entre:  # Échap remonte d'un niveau à la fois
                self.entre = ""
                self.choisir(())
            else:
                self.desactiver()
            return
        super().keyPressEvent(ev)

    def wheelEvent(self, ev):
        self.fermer_editeur()
        a = self.mm(ev.position())
        self.z = min(max(self.z * 1.0015 ** ev.angleDelta().y(), .03), 200)
        self.haut = ev.position() - QPointF(*a) * self.z
        self.update()

    def _sous(self, p):
        """Ce qui se trouve sous le curseur, du dessus vers le dessous."""
        q, t = QPointF(*p), 4 / self.z
        for a in reversed(self.planche().annotations):
            if self._boite_annotation(a).adjusted(-t, -t, t, t).contains(q):
                return a.id
        for c, r in self.boites.items():
            if r.adjusted(-t, -t, t, t).contains(q):
                if c.startswith("repere:") and r.adjusted(t, t, -t, -t).contains(q):
                    continue  # un repère se prend par son bord, pour laisser voir ce qu'il entoure
                return c
        v = self.vue_sous(p)
        return v.id if v else None

    def mousePressEvent(self, ev):
        if not self.planche():
            return
        p = self.mm(ev.position())
        v = self.vue_active()
        if v:
            dedans = rendu.rect_vue(v).contains(QPointF(*p))
            r = self._boite_ecran()
            if (dedans or ev.button() == Qt.MiddleButton or self.espace
                    or (r and (r.adjusted(-8, -34, 8, 8)).contains(ev.position()))):
                super().mousePressEvent(ev)
                return
            self.desactiver()
        self.fermer_editeur()
        self.setFocus()
        if ev.button() == Qt.RightButton:
            self.quoi = self._sous(p)
            self.selection.emit(self.objet())
            self.update()
            self.f.menu_planche(ev.globalPosition().toPoint())
            return
        if self._naviguer(ev) or ev.button() != Qt.LeftButton:
            return
        if self.outil == "selection":
            _, d = self._poignees_feuille()
            nom = saisir_poignee(d, ev.position()) if d else ""
            if nom:
                self.geste_feuille = (nom, p, list(self.projet.planches), QRectF(self._selection_mm()[0]))
                return
            self.quoi = self._sous(p)
            self.selection.emit(self.objet())
            if self.quoi:
                self.geste_feuille = ("deplacer", p, list(self.projet.planches), None)
        elif self.outil == "zone":
            if self.vue_sous(p) or self.f.a_separer:  # pour séparer, le rectangle peut partir du bord
                self.points = [p]
        elif self.outil in ("texte", "fleche", "cote"):
            self.points.append(p)
            if self.outil == "texte" or len(self.points) == 2:
                self._annoter()
        else:
            self.message.emit("Double-cliquer d'abord dans une vue pour y dessiner.")
        self.update()

    def mouseDoubleClickEvent(self, ev):
        if not self.planche() or ev.button() != Qt.LeftButton:
            return
        p = self.mm(ev.position())
        v = self.vue_active()
        if v and rendu.rect_vue(v).contains(QPointF(*p)):
            super().mouseDoubleClickEvent(ev)
            return
        if self.outil != "selection":
            self.mousePressEvent(ev)
            return
        self.geste_feuille = None
        pl = self.planche()
        if rendu.rect_cartouche(pl).contains(QPointF(*p)):
            self.cartouche.emit()
            return
        quoi = self._sous(p)
        o = next((x for x in pl.vues + pl.annotations if x.id == quoi), None)
        if isinstance(o, Vue):
            if o.cadre == "projection":
                self.message.emit("Une coupe projetée ne contient que le squelette : rien à modifier dedans.")
            else:
                self.activer_vue(o)
        elif o:
            self._editer_annotation(o)
        elif quoi and quoi.startswith("repere:"):
            self.ouvrir_detail.emit(quoi[7:])
        elif quoi and quoi.startswith("titre:"):
            v = next(x for x in pl.vues if x.id == quoi[6:])
            r = self.boites[quoi]
            self._saisie(self.projet.nom_detail(v) or v.titre, (r.left(), r.bottom() - 1), 3.2,
                         lambda t: self.projet.renommer(v.id, t))

    def _saisie(self, texte, p, h, appliquer):
        self.fermer_editeur()

        def valider(t):
            self.projet.memoriser()
            appliquer(t)
            self.change.emit()
        self.editeur = EditeurTexte(self, texte, self.ecran(p), h * self.z, valider)

    def _editer_annotation(self, a):
        self.quoi = a.id
        self._saisie(a.texte, a.points[1] if a.genre == "fleche" else a.points[0], 2.4 * a.taille,
                     lambda t: self.remplacer(a.id, replace(self.objet(), texte=t)))

    def _annoter(self):
        pts, self.points = self.points, []
        if self.outil == "cote":
            v = self.vue_sous(pts[0])
            if not v or v is not self.vue_sous(pts[1]):
                self.message.emit("Une cote se pose entre deux points d'une même vue.")
                return
            s = f"{math.dist(*pts) * v.echelle / 1000:.1f} m".replace(".", ",")
        else:
            s = self.f.demander_texte()
        if s:
            self.projet.memoriser()
            pl = self.planche()
            a = Element(nouvel_id(), self.outil, self.outil, tuple(pts), "feuille", texte=s)
            self.projet.remplacer("planches", pl.id, replace(pl, annotations=pl.annotations + (a,)))
            self.change.emit()
            if self.outil in ("texte", "fleche"):
                self.texte_cree.emit()
                self.quoi = a.id
                self.selection.emit(a)

    def mouseMoveEvent(self, ev):
        if self.active:
            super().mouseMoveEvent(ev)
            return
        p = self.mm(ev.position())
        if self.glisse is not None:
            self._defiler(ev.position() - self.glisse)
            self.glisse = ev.position()
        elif self.geste_feuille and ev.buttons() & Qt.LeftButton:
            self._glisser_feuille(p, bool(ev.modifiers() & Qt.ShiftModifier))
        else:
            self.souris = p
            if self.outil == "selection" and self.planche():
                _, d = self._poignees_feuille()
                nom = saisir_poignee(d, ev.position()) if d else ""
                self.setCursor({"no": Qt.SizeFDiagCursor, "se": Qt.SizeFDiagCursor, "ne": Qt.SizeBDiagCursor,
                                "so": Qt.SizeBDiagCursor, "n": Qt.SizeVerCursor, "s": Qt.SizeVerCursor,
                                "o": Qt.SizeHorCursor, "e": Qt.SizeHorCursor, "tour": Qt.CrossCursor}.get(
                                    nom, Qt.ArrowCursor))
            if not self.points:
                return
        self.update()

    def _glisser_feuille(self, p, droit):
        nature, a, toutes, r = self.geste_feuille
        dx, dy = p[0] - a[0], p[1] - a[1]
        self.projet.planches = list(toutes)  # toujours à partir de l'état de départ
        pl = self.planche()
        if math.hypot(dx, dy) * self.z <= 3:
            return
        if nature == "deplacer":
            if droit:
                dx, dy = (dx, 0) if abs(dx) > abs(dy) else (0, dy)
            self._deplacer(pl, self.quoi, dx, dy)
            return
        o = self.objet()
        if nature == "tour":
            c = complex(r.center().x(), r.center().y())
            t = cmath.phase(complex(*p) - c) - cmath.phase(complex(*a) - c)
            if droit:
                t = math.radians(round(math.degrees(t) / 15) * 15)
            A = cmath.rect(1, t)
            self.remplacer(self.quoi, op.transformer(o, A, c - A * c, True))
        elif nature in OPPOSE:
            d = poignees(r, tourner=False)
            ancre, coin = d[OPPOSE[nature]], d[nature]
            u = complex(coin.x() - ancre.x(), coin.y() - ancre.y())
            v = complex(p[0] - a[0], p[1] - a[1]) + u
            self._agrandir(pl, self.quoi, ancre, max((v * u.conjugate()).real / abs(u) ** 2, .05), r)
        else:  # côté : recadrage, le dessin ne bouge pas et garde son échelle
            g, h, d, b = r.left(), r.top(), r.right(), r.bottom()
            if nature == "o":
                g = min(g + dx, d - 15)
            elif nature == "e":
                d = max(d + dx, g + 15)
            elif nature == "n":
                h = min(h + dy, b - 15)
            else:
                b = max(b + dy, h + 15)
            c = rendu.repere_vue(o).monde(((g + d) / 2, (h + b) / 2))
            self.remplacer(o.id, replace(o, pos=(g, h), dim=(d - g, b - h), centre=c))

    def mouseReleaseEvent(self, ev):
        if self.active:
            super().mouseReleaseEvent(ev)
            return
        if self.glisse is not None:
            self.glisse = None
            self._curseur()
        elif self.geste_feuille:
            avant, apres = self.geste_feuille[2], self.projet.planches
            self.geste_feuille = None
            if any(x is not y for x, y in zip(avant, apres)):
                self.projet.planches = avant
                self.projet.memoriser()
                self.projet.planches = apres
                self.change.emit()
        elif self.outil == "zone" and self.points:
            a, self.points = self.points[0], []
            b, v = self.mm(ev.position()), self.vue_sous(a)
            if self.f.a_separer:
                v = next((x for x in self.planche().vues if x.id == self.f.a_separer), None)
            if v and abs(a[0] - b[0]) > 3 and abs(a[1] - b[1]) > 3:
                if v.cadre == "projection":
                    self.message.emit("Une coupe projetée ne contient que le squelette : pas de détail possible.")
                    return
                r = rendu.repere_vue(v)
                m, n = r.monde(a), r.monde(b)
                self.detail_choisi.emit(v.id, (min(m[0], n[0]), min(m[1], n[1]), max(m[0], n[0]), max(m[1], n[1])))
        self.update()
