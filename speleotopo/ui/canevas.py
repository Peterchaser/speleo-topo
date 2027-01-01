"""Les deux zones graphiques : l'espace de dessin (modèle) et la planche."""
from __future__ import annotations

import math
from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .. import operations as op
from .. import rendu
from ..modele import PLAN, Element, Vue, nouvel_id
from ..rendu import Cache, Peintre, Repere

VERT = "#138a4b"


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

    def _curseur(self):
        self.setCursor(Qt.ArrowCursor if self.outil == "selection" else Qt.CrossCursor)

    def _preparer(self):
        qp = QPainter(self)
        qp.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        return qp


class CanevasModele(Canevas):
    """Dessin en mètres dans un cadre : plan, coupe ou section."""
    zone_choisie = Signal(tuple)
    cheminement = Signal(list, str, str)
    points_scan = Signal(list)

    def __init__(self, fenetre):
        super().__init__(fenetre)
        self.cadre = PLAN
        self.centre = (0.0, 0.0)
        self.echelle = 200.0  # échelle de dessin : taille des symboles à l'écran
        self.z = 4.0
        self.type_outil = ""
        self.choisi = None  # id de l'élément sélectionné
        self.lot = set()  # sélection multiple
        self.cadre_sel = None
        self.topodroid = False
        self.points, self.souris = [], None
        self.trait = None  # tracé à main levée en cours
        self.sommet = self.depart = self.original = None
        self.nb_points = 0  # points attendus par l'outil « points_scan »
        self.affichage = Vue("", PLAN, (0, 0), 200, (0, 0), (0, 0), stations=True, scans=True, grille=True)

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
        self.z *= e / self.echelle  # même grandeur à l'écran, symboles redimensionnés
        self.echelle = e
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

    def elements_lot(self):
        return [e for e in self.projet.elements if e.id in self.lot and e.cadre == self.cadre]

    def _surimpression(self, qp):
        if self.lot:
            qp.save()
            qp.translate(self.width() / 2, self.height() / 2)
            k = self.z * self.rep().k
            qp.scale(k, -k)
            qp.translate(-self.centre[0], -self.centre[1])
            pen = QPen(QColor("#ff7a00"), 2)
            pen.setCosmetic(True)
            qp.setPen(pen)
            qp.setBrush(Qt.NoBrush)
            for e in self.elements_lot():
                if len(e.points) > 1:
                    qp.drawPath(self.cache.element(e)[0])
                else:
                    r = 1.6 * self.echelle / 1000
                    qp.drawEllipse(QPointF(*e.points[0]), r, r)
            qp.restore()
        if self.cadre_sel:
            pen = QPen(QColor("#ff7a00"), 1, Qt.DashLine)
            qp.setPen(pen)
            qp.setBrush(Qt.NoBrush)
            qp.drawRect(QRectF(self.pixel(self.cadre_sel[0]), self.pixel(self.cadre_sel[1])).normalized())
        e = self.element_choisi()
        if e:
            qp.setPen(QPen(QColor("#ff7a00"), 2))
            qp.setBrush(Qt.NoBrush)
            p = QPainterPath()
            ecran = [self.pixel(a) for a in e.points]
            if len(ecran) > 1:
                p.addPolygon(ecran)
                qp.drawPath(p)
            qp.setBrush(QColor("white"))
            if len(ecran) <= 400:
                for a in ecran:
                    qp.drawRect(QRectF(a.x() - 3, a.y() - 3, 6, 6))
            qp.setBrush(Qt.NoBrush)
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
            self.choisi = None
            self.lot = set()
            self.selection.emit(None)
        self._curseur()
        aide = {
            "selection": "Cliquer un élément, ou tracer un rectangle pour en prendre plusieurs. Ctrl + clic : ajouter ou retirer. Suppr : effacer.",
            "ligne": "Cliquer point par point, ou dessiner en maintenant le bouton. Entrée ou clic droit : terminer. Échap : quitter.",
            "aire": "Dessiner le contour. Entrée ou clic droit : fermer l'aire.",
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
        if not self.choisi:
            return None
        return next((e for e in self.projet.elements if e.id == self.choisi and e.cadre == self.cadre), None)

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
        aire = None
        for e in reversed(self.projet.elements):
            if e.cadre != self.cadre:
                continue
            path, boite = self.cache.element(e)
            if e.genre in ("point", "texte"):
                larg = 1.5
                m = self.echelle / 1000
                a = e.points[0]
                if e.genre == "texte":  # boîte du texte, orientation comprise
                    h = e.hauteur or 2.4 * e.taille * m
                    r = math.radians(e.angle)
                    dx, dy = p[0] - a[0], p[1] - a[1]
                    s, t = dx * math.cos(r) - dy * math.sin(r), dx * math.sin(r) + dy * math.cos(r)
                    if -tol <= s <= rendu.largeur_texte(e.texte or "?", h) + tol and -.3 * h - tol <= t <= h + tol:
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
        if self.original:  # glissement interrompu : on remet l'élément d'origine
            self.projet.remplacer("elements", self.original.id, self.original)
        self.points, self.trait, self.sommet, self.depart, self.original = [], None, None, None, None
        self.cadre_sel = None
        self.update()

    def _ajouter(self, genre, type_, points, **k):
        e = Element(nouvel_id(), genre, type_, tuple(points), self.cadre,
                    op.releve_proche(self.projet, self.cadre, points[0]), **k)
        self.projet.memoriser()
        self.projet.elements.append(e)
        self.change.emit()
        return e

    def terminer(self):
        pts, self.points, self.trait = self.points, [], None
        if self.outil == "ligne" and len(pts) > 1:
            ferme = len(pts) > 3 and math.dist(pts[0], pts[-1]) < 1e-6
            self._ajouter("ligne", self.type_outil, pts[:-1] if ferme else pts, ferme=ferme, lisse=True)
        elif self.outil == "aire" and len(pts) > 2:
            self._ajouter("aire", self.type_outil, pts, ferme=True, lisse=True)
        elif self.outil == "cheminement" and len(pts) > 1:
            d = self.station_proche(pts[0], .5)
            a = self.station_proche(pts[-1], .5)
            self.cheminement.emit(pts, d, a if a != d else "")
        self.update()

    def supprimer(self):
        if self.lot:
            self.projet.memoriser()
            self.projet.elements = [e for e in self.projet.elements
                                    if e.id not in self.lot or e.cadre != self.cadre]
            self.lot = set()
            self.selection.emit(None)
            self.change.emit()
        elif self.element_choisi():
            self.projet.memoriser()
            self.projet.remplacer("elements", self.choisi, None)
            self.choisi = None
            self.selection.emit(None)
            self.change.emit()

    # --- souris ---
    def wheelEvent(self, ev):
        avant = self.monde(ev.position())
        self.z = min(max(self.z * 1.0015 ** ev.angleDelta().y(), 1e-4), 400)
        apres = self.monde(ev.position())
        self.centre = (self.centre[0] + avant[0] - apres[0], self.centre[1] + avant[1] - apres[1])
        self.update()

    def mousePressEvent(self, ev):
        self.setFocus()
        if self._naviguer(ev):
            return
        if ev.button() == Qt.RightButton:
            self.terminer()
            return
        if ev.button() != Qt.LeftButton:
            return
        p = self.accrocher(self.monde(ev.position()), ev)
        o = self.outil
        if o == "selection":
            self._saisir(p, bool(ev.modifiers() & Qt.ControlModifier))
        elif o in ("ligne", "aire"):
            self.points.append(p)
            self.trait = list(self.points)
        elif o == "cheminement":
            self.points.append(p)
        elif o in ("zone", "point"):
            self.points = [p]
        elif o == "texte":
            s = self.f.demander_texte()
            if s:
                self._ajouter("texte", "texte", [p], texte=s)
        elif o in ("fleche", "cote"):
            self.points.append(p)
            if len(self.points) == 2:
                pts, self.points = self.points, []
                s = self.f.demander_texte() if o == "fleche" else ""
                if s or (o == "cote" and math.dist(*pts) > 1e-6):
                    self._ajouter(o, o, pts, texte=s)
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

    def _saisir(self, p, ajouter=False):
        if ajouter:
            e = self.trouver(p)
            if e:
                self._choisir_lot(self.lot ^ {e.id} if self.lot else {self.choisi, e.id} - {None}
                                  if self.choisi != e.id else set())
                return
        e = self.element_choisi()
        if e:
            i = min(range(len(e.points)), key=lambda i: math.dist(e.points[i], p))
            if math.dist(e.points[i], p) <= self.metres(7):
                self.sommet, self.depart, self.original = i, p, e
                return
        e = self.trouver(p)
        garder = self.lot if ajouter else set()
        self.choisi, self.lot = (e.id if e else None), garder
        if not garder:
            self.selection.emit(e)
        if e:
            self.sommet, self.depart, self.original = None, p, e
        else:
            self.cadre_sel = [p, p]

    def mouseMoveEvent(self, ev):
        if self.glisse is not None:
            d = ev.position() - self.glisse
            self.glisse = ev.position()
            self.centre = (self.centre[0] - self.metres(d.x()), self.centre[1] + self.metres(d.y()))
            self.update()
            return
        brut = self.monde(ev.position())
        if self.trait is not None and ev.buttons() & Qt.LeftButton:
            if math.dist(self.trait[-1], brut) > self.metres(2):
                self.trait.append(brut)
        elif self.cadre_sel and ev.buttons() & Qt.LeftButton:
            self.cadre_sel[1] = brut
            self.update()
        elif self.original and ev.buttons() & Qt.LeftButton:
            o, d = self.original, (brut[0] - self.depart[0], brut[1] - self.depart[1])
            if math.hypot(*d) > self.metres(2):
                if self.sommet is None:
                    pts = tuple((x + d[0], y + d[1]) for x, y in o.points)
                else:
                    pts = o.points[:self.sommet] + (brut,) + o.points[self.sommet + 1:]
                self.projet.remplacer("elements", o.id, replace(o, points=pts))
        else:
            self.souris = self.accrocher(brut, ev) if self.outil != "selection" else brut
        axe = ("E", "N") if self.cadre == PLAN else ("x", "z")
        self.f.coordonnees(f"{axe[0]} {brut[0]:.1f}   {axe[1]} {brut[1]:.1f} m")
        if self.outil != "selection" or self.original:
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
            if max(abs(a[0] - p[0]), abs(a[1] - p[1])) > self.metres(4):
                z = QRectF(QPointF(*a), QPointF(*p)).normalized()
                dedans = {e.id for e in self.projet.elements if e.cadre == self.cadre
                          and all(z.left() <= x <= z.right() and z.top() <= y <= z.bottom() for x, y in e.points)}
                self._choisir_lot(self.lot | dedans)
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
        elif self.original:
            o = self.original
            nouveau = self.element_choisi()
            self.original = None
            if nouveau is not None and nouveau is not o:
                self.projet.remplacer("elements", o.id, o)  # l'historique retient l'état d'avant
                self.projet.memoriser()
                self.projet.remplacer("elements", o.id, nouveau)
                self.change.emit()
        self.update()


class CanevasPlanche(Canevas):
    """Une feuille, en millimètres."""
    detail_choisi = Signal(str, tuple)  # vue, zone en mètres

    def __init__(self, fenetre):
        super().__init__(fenetre)
        self.id = ""
        self.haut = QPointF(0, 0)  # position écran du coin de la feuille
        self.choisi = None  # id de vue ou d'annotation
        self.points, self.souris = [], None
        self.geste = None

    def planche(self):
        return next((p for p in self.projet.planches if p.id == self.id), None)

    def montrer(self, id_):
        self.id, self.choisi = id_, None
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

    def choisir_outil(self, outil, *_):
        self.points, self.outil = [], outil
        self._curseur()
        self.message.emit({
            "zone": "Tracer un rectangle dans une vue : il deviendra un détail sur une nouvelle feuille.",
            "texte": "Cliquer à l'endroit du texte.",
            "fleche": "Cliquer ce qu'il faut désigner, puis l'endroit du texte.",
            "cote": "Cliquer deux points dans une même vue : la longueur réelle est calculée.",
            "selection": "Cliquer une vue pour la déplacer ; tirer son coin bas droit pour la redimensionner.",
        }.get(outil, "Cet outil s'utilise dans le plan ou la coupe."))
        self.update()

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
        rendu.dessiner_planche(qp, self.projet, pl, self.cache, 1 / self.z)
        pt = Peintre(qp, 1 / self.z)
        o = self.objet()
        if isinstance(o, Vue):
            r = rendu.rect_vue(o)
            pt.rect(r, "#ff7a00", 2 / self.z)
            t = 9 / self.z
            pt.rect(QRectF(r.right() - t, r.bottom() - t, t, t), "#ff7a00", 1 / self.z, "#ffd9b8")
        elif o:
            for a in o.points:
                pt.rect(QRectF(a[0] - 3 / self.z, a[1] - 3 / self.z, 6 / self.z, 6 / self.z), "#ff7a00",
                        1.5 / self.z)
        if self.points and self.souris:
            a, b = QPointF(*self.points[0]), QPointF(*self.souris)
            p = QPainterPath(a)
            if self.outil == "zone":
                p.addRect(QRectF(a, b).normalized())
            else:
                p.lineTo(b)
            pt.tracer(p, VERT, 2 / self.z)

    def objet(self):
        pl = self.planche()
        return next((o for o in pl.vues + pl.annotations if o.id == self.choisi), None) if pl else None

    def remplacer(self, id_, nouveau):
        pl = self.planche()

        def changer(t):
            return tuple(nouveau if o.id == id_ else o for o in t if o.id != id_ or nouveau is not None)
        self.projet.remplacer("planches", pl.id, replace(pl, vues=changer(pl.vues),
                                                         annotations=changer(pl.annotations)))

    def vue_sous(self, p):
        return next((v for v in reversed(self.planche().vues)
                     if rendu.rect_vue(v).contains(QPointF(*p))), None)

    def supprimer(self):
        if self.objet():
            self.projet.memoriser()
            self.remplacer(self.choisi, None)
            self.choisi = None
            self.selection.emit(None)
            self.change.emit()

    def abandonner(self):
        if self.geste:
            self.remplacer(self.choisi, self.geste[2])
        self.points, self.geste = [], None
        self.update()

    def wheelEvent(self, ev):
        a = self.mm(ev.position())
        self.z = min(max(self.z * 1.0015 ** ev.angleDelta().y(), .03), 200)
        self.haut = ev.position() - QPointF(*a) * self.z
        self.update()

    def mousePressEvent(self, ev):
        self.setFocus()
        if self._naviguer(ev) or not self.planche() or ev.button() != Qt.LeftButton:
            return
        p = self.mm(ev.position())
        if self.outil == "selection":
            o = self.objet()
            if isinstance(o, Vue):
                r, t = rendu.rect_vue(o), 10 / self.z
                if abs(p[0] - r.right()) < t and abs(p[1] - r.bottom()) < t:
                    self.geste = ("taille", p, o)
                    return
            tol = 6 / self.z
            o = next((a for a in reversed(self.planche().annotations)
                      if min(math.dist(p, q) for q in a.points) < tol + 3
                      or (len(a.points) > 1 and op.distance_segment(p, *a.points[:2]) < tol)), None)
            o = o or self.vue_sous(p)
            self.choisi = o.id if o else None
            self.selection.emit(o)
            if o:
                self.geste = ("deplacer", p, o)
        elif self.outil == "zone":
            if self.vue_sous(p):
                self.points = [p]
        elif self.outil in ("texte", "fleche", "cote"):
            self.points.append(p)
            if self.outil == "texte" or len(self.points) == 2:
                self._annoter()
        self.update()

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

    def mouseMoveEvent(self, ev):
        if self.glisse is not None:
            self.haut += ev.position() - self.glisse
            self.glisse = ev.position()
        elif self.geste and ev.buttons() & Qt.LeftButton:
            nature, a, o = self.geste
            p = self.mm(ev.position())
            d = (p[0] - a[0], p[1] - a[1])
            if nature == "taille":
                l, h = max(15, o.dim[0] + d[0]), max(15, o.dim[1] + d[1])
                # le coin haut gauche garde la même portion de grotte
                c = (o.centre[0] + (l - o.dim[0]) * o.echelle / 2000,
                     o.centre[1] - (h - o.dim[1]) * o.echelle / 2000)
                n = replace(o, dim=(l, h), centre=c)
            elif isinstance(o, Vue):
                n = replace(o, pos=(o.pos[0] + d[0], o.pos[1] + d[1]))
            else:
                n = replace(o, points=tuple((x + d[0], y + d[1]) for x, y in o.points))
            if math.hypot(*d) * self.z > 2:
                self.remplacer(o.id, n)
        else:
            self.souris = self.mm(ev.position())
            if not self.points:
                return
        self.update()

    def mouseReleaseEvent(self, ev):
        if self.glisse is not None:
            self.glisse = None
            self._curseur()
        elif self.geste:
            o, n = self.geste[2], self.objet()
            self.geste = None
            if n is not o:
                self.remplacer(o.id, o)
                self.projet.memoriser()
                self.remplacer(o.id, n)
                self.change.emit()
        elif self.outil == "zone" and self.points:
            a, self.points = self.points[0], []
            b, v = self.mm(ev.position()), self.vue_sous(a)
            if v and abs(a[0] - b[0]) > 3 and abs(a[1] - b[1]) > 3:
                if v.cadre == "projection":
                    self.message.emit("Une coupe projetée ne contient que le squelette : pas de détail possible.")
                    return
                r = rendu.repere_vue(v)
                m, n = r.monde(a), r.monde(b)
                self.detail_choisi.emit(v.id, (min(m[0], n[0]), min(m[1], n[1]), max(m[0], n[0]), max(m[1], n[1])))
        self.update()
