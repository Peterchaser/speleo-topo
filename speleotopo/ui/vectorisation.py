"""Fenêtre de vectorisation : aperçu du résultat sur le scan, et réglages."""
from __future__ import annotations

import copy
import threading
import traceback

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QSlider, QVBoxLayout, QWidget)

from .. import pdfvec, texte
from .. import vectoriser as vec
from ..rendu import Peintre

COULEURS = {"paroi": "#111111", "trait": "#666666", "tirets": "#666666", "aplat": "#333333", "masque": "#ffffff",
            "ecriture": "#e07b00", "texte": "#138a4b"}


class Apercu(QWidget):
    def __init__(self, dialogue, image):
        super().__init__()
        self.d, self.image = dialogue, image
        self.z, self.haut = 0.0, QPointF(0, 0)
        self.glisse = self.rect_ = None
        self.gomme = False
        self.setMinimumSize(700, 560)
        self.setMouseTracking(True)

    def cadrer(self):
        self.z = min(self.width() / self.image.width(), self.height() / self.image.height())
        self.haut = QPointF((self.width() - self.image.width() * self.z) / 2,
                            (self.height() - self.image.height() * self.z) / 2)
        self.update()

    def resizeEvent(self, _):
        self.cadrer()

    def px(self, pos):
        return (pos.x() - self.haut.x()) / self.z, (pos.y() - self.haut.y()) / self.z

    def paintEvent(self, _):
        qp = QPainter(self)
        qp.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        qp.fillRect(self.rect(), QColor("white"))
        qp.translate(self.haut)
        qp.scale(self.z, self.z)
        if self.d.voir_scan.isChecked():
            qp.setOpacity(.3)
            qp.drawImage(0, 0, self.image)
            qp.setOpacity(1)
        for (classe, teinte), (chemin, plein) in self.d.chemins.items():
            couleur = QColor(teinte or COULEURS[classe])
            pen = QPen(couleur, 2 if classe == "paroi" else 1.2)
            pen.setCosmetic(True)
            qp.setPen(Qt.NoPen if plein else pen)
            qp.setBrush(couleur if plein else Qt.NoBrush)
            qp.drawPath(chemin)
        pt = Peintre(qp)
        for t in self.d.retenus:
            if t.classe == "texte" and t.hauteur * self.z > 2:
                pt.texte(*t.points[0], t.texte, t.hauteur, COULEURS["texte"], angle=t.angle)
        for e in self.d.encadres():
            pen = QPen(QColor("#d11" if e.exclu else "#e8a200"), 2)
            pen.setCosmetic(True)
            qp.setPen(pen)
            qp.setBrush(QColor(220, 20, 20, 35) if e.exclu else Qt.NoBrush)
            qp.drawRect(QRectF(QPointF(*e.rect[:2]), QPointF(*e.rect[2:])))
        qp.setBrush(QColor(90, 90, 90, 60))
        qp.setPen(Qt.NoPen)
        for z in self.d.gommes + ([self.rect_] if self.rect_ else []):
            qp.drawRect(QRectF(QPointF(*z[:2]), QPointF(*z[2:])).normalized())

    def wheelEvent(self, ev):
        a = self.px(ev.position())
        self.z = min(max(self.z * 1.0015 ** ev.angleDelta().y(), .02), 40)
        self.haut = ev.position() - QPointF(*a) * self.z
        self.update()

    def mousePressEvent(self, ev):
        if self.gomme and ev.button() == Qt.LeftButton:
            p = self.px(ev.position())
            self.rect_ = (*p, *p)
        else:
            self.glisse = (ev.position(), ev.position())

    def mouseMoveEvent(self, ev):
        if self.rect_:
            self.rect_ = (*self.rect_[:2], *self.px(ev.position()))
        elif self.glisse:
            self.haut += ev.position() - self.glisse[1]
            self.glisse = (self.glisse[0], ev.position())
        else:
            return
        self.update()

    def mouseReleaseEvent(self, ev):
        if self.rect_:
            x0, y0, x1, y1 = self.rect_
            self.rect_ = None
            if abs(x1 - x0) * self.z > 4 and abs(y1 - y0) * self.z > 4:
                self.d.gommes.append((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
                self.d.filtrer()
        elif self.glisse:
            d = ev.position() - self.glisse[0]
            self.glisse = None
            if abs(d.x()) + abs(d.y()) < 4 and ev.button() == Qt.LeftButton:
                self.d.basculer(self.px(ev.position()))


class DialogueVectorisation(QDialog):
    def __init__(self, parent, image, pdf=b"", page=0):
        super().__init__(parent)
        self.setWindowTitle("Transformer le scan en dessin")
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.image, self.pdf, self.page = image, pdf, page
        self.fin = self.dessin_pdf = self.mots = None  # préparés par le calcul
        self.avancement, self.stop, self.exact = ("Préparation…", 0, 0), False, False
        self.analyse, self.gommes, self.chemins, self.retenus = vec.Analyse(), [], {}, []
        self.erreur, self.travail, self.a_refaire = "", None, False
        h = QHBoxLayout(self)
        self.voir_scan = QCheckBox("Montrer le scan dessous")
        self.voir_scan.setChecked(True)
        self.apercu = Apercu(self, image)
        h.addWidget(self.apercu, 1)
        v = QVBoxLayout()
        h.addLayout(v)
        aide = QLabel(
            "<b>Noir</b> : parois. <b>Gris</b> : détails. <b>Vert</b> : textes reconnus. <b>Orange</b> : écritures non "
            "reconnues, gardées en dessin.<br><br>Le cadre de la feuille est retiré. Un encadré <b>rouge</b> est ignoré ; <b>cliquer "
            "dedans</b> pour le garder, et inversement.<br><br>Molette : zoom. Glisser : déplacer.")
        aide.setWordWrap(True)
        aide.setFixedWidth(270)
        v.addWidget(aide)
        self.sens = self._reglette(v, "Sensibilité aux traits pâles", 10, 90, 50)
        self.mini = self._reglette(v, "Ignorer les petites taches", 10, 60, 10)
        self.pdf_exact = QCheckBox("Reprendre les tracés exacts du PDF")
        self.pdf_exact.setChecked(True)
        self.pdf_exact.setVisible(False)
        self.pdf_exact.toggled.connect(lambda _: self.attente.start())
        v.addWidget(self.pdf_exact)
        self.ecr = QCheckBox("Garder les textes")
        self.ecr.setChecked(True)
        self.ecr.toggled.connect(self.filtrer)
        self.voir_scan.toggled.connect(self.apercu.update)
        self.gomme = QPushButton("Effacer une zone (tracer un rectangle)")
        self.gomme.setCheckable(True)
        self.gomme.toggled.connect(lambda x: setattr(self.apercu, "gomme", x))
        retour = QPushButton("Rétablir la dernière zone effacée")
        retour.clicked.connect(self._retablir)
        self.bilan = QLabel()
        self.bilan.setWordWrap(True)
        self.barre = QProgressBar()
        self.barre.setRange(0, 0)
        for w in (self.ecr, self.voir_scan, self.gomme, retour, self.barre, self.bilan):
            v.addWidget(w)
        v.addStretch()
        self.boutons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.boutons.button(QDialogButtonBox.Ok).setText("Créer le dessin")
        self.boutons.button(QDialogButtonBox.Cancel).setText("Garder l'image seule")
        self.boutons.accepted.connect(self.accept)
        self.boutons.rejected.connect(self.reject)
        self.finished.connect(lambda _: setattr(self, "stop", True))
        v.addWidget(self.boutons)
        self.attente = QTimer(self, interval=500, singleShot=True)
        self.attente.timeout.connect(self.lancer)
        self.guet = QTimer(self, interval=80)
        self.guet.timeout.connect(self._surveiller)
        self.resize(1180, 760)
        self.lancer()

    def _reglette(self, v, nom, a, b, valeur):
        v.addWidget(QLabel(nom))
        s = QSlider(Qt.Horizontal)
        s.setRange(a, b)
        s.setValue(valeur)
        s.valueChanged.connect(lambda _: self.attente.start())
        v.addWidget(s)
        return s

    # --- calcul hors du fil de l'interface ---
    def lancer(self):
        if self.travail and self.travail.is_alive():
            self.a_refaire = True
            return
        self.a_refaire = False
        self.boutons.button(QDialogButtonBox.Ok).setEnabled(False)
        self.barre.setRange(0, 0)
        self.barre.show()
        args = (self.sens.value() / 100, self.mini.value() / 10, self.pdf_exact.isChecked())
        self.sortie = None

        def faire():
            try:
                self.sortie = self._calculer(*args)
            except Exception:
                self.sortie = traceback.format_exc()
        self.travail = threading.Thread(target=faire, daemon=True)
        self.travail.start()
        self.guet.start()

    def _calculer(self, sens, mini, exact):
        """Hors du fil de l'interface : ne touche à aucun composant graphique."""
        if self.fin is None:
            if self.pdf:
                page = pdfvec.lire(self.pdf, self.page)
                if page.dessinee:
                    self.dessin_pdf = page
                bgr = pdfvec.rendre(self.pdf, self.page, 400, 60e6)
                self.fin = bgr.min(axis=2), bgr
            else:
                self.fin = vec.pixels_depuis_qimage(self.image)
        gris, bgr = self.fin
        self.avancement = ("Recherche des traits…", 0, 0)
        self.exact = bool(self.dessin_pdf and exact)
        if self.exact:
            a = vec.depuis_pdf(copy.deepcopy(self.dessin_pdf), gris)
        else:
            a = vec.analyser(gris, sens, mini, bgr)
        if self.mots is None:
            def avancer(i, n):
                self.avancement = ("Lecture des textes, zone par zone…", i, n)
                return not self.stop
            mots = texte.lire(bgr, a.epaisseur, avancer)
            if self.stop:
                return a
            self.mots = mots
        vec.poser_textes(a, self.mots)
        return vec.changer_echelle(a, self.image.width() / gris.shape[1])

    def _surveiller(self):
        if self.travail.is_alive():
            nom, i, n = self.avancement
            self.bilan.setText(nom)
            self.barre.setRange(0, n)
            self.barre.setValue(i)
            return
        self.guet.stop()
        if self.a_refaire:
            self.lancer()
            return
        self._recevoir()

    def _recevoir(self):
        self.barre.hide()
        if isinstance(self.sortie, str):
            self.erreur = self.sortie
            self.bilan.setText("L'analyse a échoué. Détail :\n" + self.sortie[-400:])
            return
        # les choix faits sur les encadrés survivent à un changement de réglage
        for e in self.sortie.encadres:
            for a in self.analyse.encadres:
                if all(abs(x - y) < 8 for x, y in zip(e.rect, a.rect)):
                    e.exclu = a.exclu
        self.analyse = self.sortie
        self.pdf_exact.setVisible(self.dessin_pdf is not None)
        for s in (self.sens, self.mini):
            s.setEnabled(not self.exact)
        self.filtrer()

    def attendre(self):
        """Termine l'analyse en cours (utilisé par les essais)."""
        while self.guet.isActive():
            self.travail.join()
            self._surveiller()

    def arreter(self):
        self.attente.stop()
        self.guet.stop()

    # --- choix ---
    def encadres(self):
        return self.analyse.encadres

    def basculer(self, p):
        dedans = [e for e in self.encadres() if e.rect[0] <= p[0] <= e.rect[2] and e.rect[1] <= p[1] <= e.rect[3]]
        if dedans:
            e = min(dedans, key=lambda e: (e.rect[2] - e.rect[0]) * (e.rect[3] - e.rect[1]))
            e.exclu = not e.exclu
            self.filtrer()

    def _retablir(self):
        if self.gommes:
            self.gommes.pop()
            self.filtrer()

    def filtrer(self, *_):
        self.retenus = vec.choisir(self.analyse, self.ecr.isChecked(), self.gommes)
        self.chemins = {}
        for t in self.retenus:
            if t.classe in ("texte", "masque"):
                continue
            plein = t.classe in ("aplat", "ecriture")
            c = self.chemins.setdefault((t.classe, t.couleur), (QPainterPath(), plein))[0]
            c.addPolygon(QPolygonF([QPointF(*p) for p in np.asarray(t.points).tolist()]))
            if t.ferme:
                c.closeSubpath()
        if self.analyse.traits:
            n = sum(t.classe == "texte" for t in self.retenus)
            self.bilan.setText(f"{len(self.retenus)} éléments, dont {n} textes.\n"
                               + ("Tracés exacts du PDF." if self.exact else
                                  f"{100 * self.analyse.fidelite:.0f} % de l'encre est reprise par le dessin."))
        elif self.sortie is not None:
            self.bilan.setText("Aucun trait trouvé : augmenter la sensibilité.")
        self.boutons.button(QDialogButtonBox.Ok).setEnabled(bool(self.retenus))
        self.apercu.update()

    def ok(self) -> bool:
        return self.exec() == QDialog.Accepted

    def traits(self):
        return self.retenus
