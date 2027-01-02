"""Fenêtre principale : arbre à gauche, zone graphique au centre, propriétés à droite."""
from __future__ import annotations

import math
import os
import sys
import traceback
from dataclasses import replace

from PySide6.QtCore import QBuffer, QByteArray, QEvent, QIODevice, QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QIcon, QImage, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QHBoxLayout, QDockWidget, QFileDialog, QFormLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QMessageBox, QProgressDialog, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QTabWidget, QToolBar, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import __version__, maj, pdfvec, rendu, therion, topodroid
from .. import operations as op
from ..modele import COUPE, PLAN, Element, ErreurFichier, Infos, Planche, Projet, Scan, Vue, a_points, est_plan, nom_cadre, nouvel_id, sur_courbe
from ..symboles import AIRES, LIGNES, POINTS, TABLES
from . import dialogues as dlg
from .canevas import CanevasModele, CanevasPlanche
from .vectorisation import DialogueVectorisation

CAPITALE = .716 * 25.4 / 72  # mm de hauteur d'une majuscule, par point de taille
FILTRE = "Projet SpéléoTopo (*.speleo)"


def icone(genre, code) -> QIcon:
    pm = QPixmap(56, 56)
    pm.fill(Qt.white)
    qp = QPainter(pm)
    qp.setRenderHint(QPainter.Antialiasing)
    qp.translate(28, 28)
    qp.scale(13, 13)
    pt = rendu.Peintre(qp)
    if genre == "point":
        pt.symbole(0, 0, code)
    elif genre == "ligne":
        e = Element("i", genre, code, ((-2, .5), (2, .5)))
        rendu._ligne(pt, e, rendu.chemin(e.points), e.points)
    else:
        e = Element("i", genre, code, ((-2, -2), (2, -2), (2, 2), (-2, 2)))
        rendu._aire(pt, e, rendu.chemin(e.points, True), QRectF(-3, -3, 6, 6))
    qp.end()
    return QIcon(pm)


class Fenetre(QMainWindow):
    def __init__(self):
        super().__init__()
        self.projet = Projet()
        self.selection = None
        self.presse = None  # presse-papiers : ("elements", liste, coupé) ou ("vue", vue, coupé) ou ("note", élément)
        self.garder = False  # outil gardé par un double-clic sur son bouton
        self.a_separer = ""  # vue dont on trace la partie à isoler
        self.detail_attente = None  # détail dont il reste à tracer la zone
        self.pos_texte = QLabel()
        self.modele = CanevasModele(self)
        self.feuille = CanevasPlanche(self)
        self.pile = QStackedWidget()
        self.pile.addWidget(self.modele)
        self.pile.addWidget(self.feuille)
        self.setCentralWidget(self.pile)
        self.statusBar().addPermanentWidget(self.pos_texte)
        for c in (self.modele, self.feuille):
            c.message.connect(self.statusBar().showMessage)
            c.selection.connect(self.montrer_proprietes)
            c.change.connect(self.actualiser)
            c.fin_outil.connect(lambda: self.activer("selection"))
        for c in (self.modele, self.feuille):
            c.texte_cree.connect(lambda: self.garder or self.activer("selection"))
        self.feuille.points_scan.connect(self.fin_points_scan)
        self.modele.zone_choisie.connect(self.detail_depuis_modele)
        self.modele.cheminement.connect(self.fin_cheminement)
        self.modele.points_scan.connect(self.fin_points_scan)
        self.feuille.detail_choisi.connect(self.creer_detail)
        self.feuille.zone_choisie.connect(lambda z: self.creer_detail(self.feuille.active, z))
        self.feuille.ouvrir_detail.connect(self._ouvrir_detail)
        self.feuille.cartouche.connect(lambda: self.proteger(self.editer_infos))
        self._docks()
        self._menus()
        self.secours = QTimer(self, interval=180_000)
        self.secours.timeout.connect(self._copie_secours)
        self.secours.start()
        self.resize(1400, 880)
        self.actualiser()
        self.activer("selection")

    # --- construction ---
    def _docks(self):
        self.arbre = QTreeWidget()
        self.arbre.setHeaderHidden(True)
        self.arbre.itemClicked.connect(self._clic_arbre)
        self.arbre.itemDoubleClicked.connect(self._double_clic_arbre)
        self.arbre.setContextMenuPolicy(Qt.CustomContextMenu)
        self.arbre.customContextMenuRequested.connect(self._menu_arbre)
        d = QDockWidget("Arbre")
        d.setObjectName("arbre")
        d.setWidget(self.arbre)
        self.addDockWidget(Qt.LeftDockWidgetArea, d)
        self.palette_ = QTabWidget()
        self.listes = {}
        for genre, titre, table in (("ligne", "Lignes", LIGNES), ("aire", "Remplissages", AIRES),
                                    ("point", "Symboles", POINTS)):
            l = QListWidget()
            l.setIconSize(QSize(28, 28))
            for code, x in table.items():
                if code != "autre":
                    it = QListWidgetItem(icone(genre, code), x[0])
                    it.setData(Qt.UserRole, code)
                    l.addItem(it)
            l.itemClicked.connect(lambda it, g=genre: self.activer(g, it.data(Qt.UserRole)))
            self.listes[genre] = l
            self.palette_.addTab(l, titre)
        self.reglage_ep = dlg.nombre_champ(0, 0, 5, 2, " mm")
        self.reglage_ep.setSingleStep(.05)
        self.reglage_ep.setSpecialValueText("d'origine")
        self.reglage_ep.editingFinished.connect(self._epaisseur_du_type)
        self.titre_ep = QLabel()
        self.titre_ep.setWordWrap(True)
        self.boite_ep = QWidget()
        h = QHBoxLayout(self.boite_ep)
        h.setContentsMargins(4, 2, 4, 2)
        h.addWidget(self.titre_ep, 1)
        h.addWidget(self.reglage_ep)
        bas = QWidget()
        v = QVBoxLayout(bas)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.palette_)
        v.addWidget(self.boite_ep)
        self.palette_.currentChanged.connect(lambda i: self.boite_ep.setVisible(i == 0))
        self.listes["ligne"].currentItemChanged.connect(lambda *_: self._montrer_epaisseur())
        self.listes["ligne"].setCurrentRow(0)
        d2 = QDockWidget("Dessin")
        d2.setObjectName("dessin")
        d2.setWidget(bas)
        self.addDockWidget(Qt.LeftDockWidgetArea, d2)
        self.props = QDockWidget("Propriétés")
        self.props.setObjectName("proprietes")
        # largeur indépendante du contenu : sinon chaque sélection décalerait le dessin sous le curseur
        self.defile = QScrollArea()
        self.defile.setWidgetResizable(True)
        self.defile.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.defile.setMinimumWidth(310)
        self.defile.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.props.setWidget(self.defile)
        self.addDockWidget(Qt.RightDockWidgetArea, self.props)

    def _type_ligne(self):
        it = self.listes["ligne"].currentItem()
        return it.data(Qt.UserRole) if it else "paroi"

    def _montrer_epaisseur(self):
        t = self._type_ligne()
        self.titre_ep.setText(f"Épaisseur de toutes les lignes « {LIGNES[t][0]} »")
        self.reglage_ep.blockSignals(True)
        self.reglage_ep.setValue(self.projet.styles.get(t, 0.0))
        self.reglage_ep.blockSignals(False)

    def _epaisseur_du_type(self):
        """S'applique aux lignes déjà dessinées comme aux suivantes."""
        t, v = self._type_ligne(), round(self.reglage_ep.value(), 2)
        if v == self.projet.styles.get(t, 0.0):
            return
        self.projet.memoriser()
        self.projet.styles.pop(t, None)
        if v:
            self.projet.styles[t] = max(v, .05)
        self.actualiser()

    def _epaisseur(self, f, lignes):
        """Épaisseur propre à ces lignes, en mm sur le papier."""
        e = lignes[0]
        mm = (rendu.epaisseur_ligne(e, self.projet.styles, 1000 / self.canevas().echelle)
              or LIGNES.get(e.type, LIGNES["autre"])[2])
        s = dlg.nombre_champ(round(mm, 2), .05, 5, 2, " mm")
        s.setSingleStep(.05)

        def appliquer(v):
            ids = {x.id for x in lignes}
            self.projet.memoriser()
            self.projet.elements = [replace(x, epaisseur=v) if x.id in ids else x for x in self.projet.elements]
            QTimer.singleShot(0, self.actualiser)
        s.editingFinished.connect(lambda: abs(s.value() - mm) > .006 and appliquer(round(s.value(), 2)))
        f.addRow("Épaisseur", s)
        if any(x.epaisseur for x in lignes):
            b = QPushButton("Épaisseur normale")
            b.clicked.connect(lambda: appliquer(0.0))
            f.addRow(b)

    def _action(self, menu, texte, f, touche=None, aide=""):
        a = QAction(texte, self)
        a.triggered.connect(lambda *_: self.proteger(f))
        if touche:
            a.setShortcut(QKeySequence(touche))
        a.setStatusTip(aide)
        menu.addAction(a)
        return a

    def _menus(self):
        b = self.menuBar()
        m = b.addMenu("&Fichier")
        self._action(m, "Nouveau", self.nouveau, "Ctrl+N")
        self._action(m, "Ouvrir…", self.ouvrir, "Ctrl+O")
        self._action(m, "Enregistrer", self.enregistrer, "Ctrl+S")
        self._action(m, "Enregistrer sous…", self.enregistrer_sous, "Ctrl+Shift+S")
        m.addSeparator()
        self._action(m, "Importer un relevé TopoDroid (.zip)…", self.importer_topodroid, "Ctrl+I")
        self._action(m, "Importer un squelette Therion (.th)…", self.importer_therion)
        self._action(m, "Importer un scan (image ou PDF)…", self.importer_scan, "Ctrl+Shift+I")
        m.addSeparator()
        self._action(m, "Exporter le PDF…", self.exporter_pdf, "Ctrl+E")
        m.addSeparator()
        self._action(m, "Quitter", self.close, "Ctrl+Q")
        m = b.addMenu("&Édition")
        self._action(m, "Annuler", self.annuler, "Ctrl+Z")
        self._action(m, "Refaire", self.refaire, "Ctrl+Y")
        m.addSeparator()
        self._action(m, "Couper", self.couper, "Ctrl+X")
        self._action(m, "Copier", self.copier, "Ctrl+C")
        self._action(m, "Coller", self.coller, "Ctrl+V")
        m.addSeparator()
        for nom, methode, touche in (("Grouper", "grouper", "Ctrl+G"), ("Dégrouper", "degrouper", "Ctrl+Shift+G"),
                                     ("Sélectionner tout le bloc", "choisir_bloc", "B"),
                                     ("Dupliquer", "dupliquer", "Ctrl+D")):
            self._action(m, nom, lambda x=methode: getattr(self.canevas(), x)(), touche)
        self._action(m, "Tout sélectionner", self.tout_selectionner, "Ctrl+A")
        m.addSeparator()
        self._action(m, "Informations du projet…", self.editer_infos)
        m = b.addMenu("&Topographie")
        self._action(m, "Raccorder deux relevés…", self.raccorder)
        self._action(m, "Modifier les visées…", self.editer_releve)
        self._action(m, "État du réseau", self.etat_reseau)
        m = b.addMenu("&Scan")
        self._action(m, "Transformer en dessin vectoriel…", self.vectoriser, "V")
        m.addSeparator()
        self._action(m, "Caler par la barre d'échelle…", self.caler_echelle)
        self._action(m, "Caler sur des points connus…", self.caler_points)
        m.addSeparator()
        self._action(m, "Donner sa vraie échelle à la sélection…", self.vraie_echelle)
        self._action(m, "Mettre la sélection dans son propre espace…", self.separer_selection)
        m.addSeparator()
        self._action(m, "Tracer le squelette sur le scan", lambda: self.activer("cheminement"))
        m = b.addMenu("&Planches")
        self._action(m, "Nouvelle vue d'ensemble (plan)…", lambda: self.nouvelle_planche(PLAN))
        self._action(m, "Nouvelle vue d'ensemble (coupe développée)…", lambda: self.nouvelle_planche(COUPE))
        self._action(m, "Nouvelle vue d'ensemble (coupe projetée)…", lambda: self.nouvelle_planche("projection"))
        self._action(m, "Insérer un dessin dans cette planche…", self.inserer_dessin)
        self._action(m, "Mettre la sélection sur une planche…", self.selection_sur_planche)
        self._action(m, "Créer un détail (tracer un rectangle)", lambda: self.activer("zone"), "D")
        m.addSeparator()
        self._action(m, "Renommer la planche ou le détail…", lambda: self.renommer(
            self.feuille.id if self.canevas() is self.feuille else ""), "F2")
        self._action(m, "Monter la planche", lambda: self.deplacer_planche(-1))
        self._action(m, "Descendre la planche", lambda: self.deplacer_planche(1))
        m = b.addMenu("&Affichage")
        self._action(m, "Tout cadrer", self.cadrer, "F")
        for nom, champ in (("Squelette", "squelette"), ("Stations", "stations"), ("Dessin", "dessin"),
                           ("Annotations", "textes"), ("Scans", "scans"), ("Grille", "grille")):
            a = QAction(nom, self, checkable=True, checked=getattr(self.modele.affichage, champ))
            a.toggled.connect(lambda v, c=champ: self._afficher(c, v))
            m.addAction(a)
        m.addSeparator()
        a = QAction("Couleurs TopoDroid (écran seulement)", self, checkable=True)
        a.setStatusTip("Mêmes couleurs que sur le téléphone, sur fond noir. Le PDF garde le style imprimé.")
        a.toggled.connect(self._couleurs_topodroid)
        m.addAction(a)
        m = b.addMenu("&?")
        self._action(m, "Rechercher une mise à jour…", lambda: self.chercher_maj(True))
        self._action(m, "À propos", lambda: QMessageBox.about(
            self, "SpéléoTopo", f"SpéléoTopo {__version__}\nMise au propre de topographies de grottes."))

        t = QToolBar("Outils")
        t.setObjectName("outils")
        self.addToolBar(t)
        g = QActionGroup(self)
        self.boutons = {}
        for outil, texte, touche in (("selection", "Sélection", "Escape"), ("ligne", "Ligne", "L"),
                                     ("aire", "Remplissage", "R"), ("point", "Symbole", "S"),
                                     ("texte", "Texte", "T"), ("courbe", "Texte sur courbe", ""), ("fleche", "Annotation fléchée", "A"),
                                     ("cote", "Cote", "C"), ("zone", "Détail", ""),
                                     ("cheminement", "Squelette sur scan", "")):
            a = QAction(texte, self, checkable=True)
            a.setToolTip((f"{texte} ({touche})" if touche and touche != "Escape" else texte)
                         + ("\nDouble-clic : garder l'outil (Échap pour arrêter)" if outil in ("texte", "courbe", "fleche") else ""))
            if touche and touche != "Escape":
                a.setShortcut(touche)
            a.triggered.connect(lambda _, o=outil: self.activer(o))
            g.addAction(a)
            t.addAction(a)
            self.boutons[outil] = a
            b_ = t.widgetForAction(a)
            b_.setProperty("outil", outil)
            b_.installEventFilter(self)
        t.addSeparator()
        t.addWidget(QLabel(" Échelle de dessin "))
        self.ech = QComboBox()
        for e in rendu.ECHELLES[:13]:
            self.ech.addItem(f"1:{rendu.nombre(e)}", float(e))
        self.ech.setCurrentIndex(2)
        self.ech.setToolTip("Taille des prochains textes et symboles de cet espace de dessin. Ceux déjà posés ne changent pas.")
        self.ech.currentIndexChanged.connect(lambda _: self.modele.choisir_echelle(self.ech.currentData()))
        t.addWidget(self.ech)

    def _montrer_echelle(self):
        e, l = self.modele.echelle, self.ech
        l.blockSignals(True)
        while l.count() > 13:
            l.removeItem(13)
        i = next((i for i in range(13) if abs(l.itemData(i) / e - 1) < 1e-6), 13)
        if i == 13:  # espace mis à sa vraie échelle
            l.addItem(f"1:{rendu.nombre_echelle(e)}", e)
        l.setCurrentIndex(i)
        l.blockSignals(False)

    # --- outils généraux ---
    def proteger(self, f, *a):
        """Une erreur d'une action s'affiche ; elle ne ferme pas le logiciel."""
        try:
            return f(*a)
        except (ValueError, ErreurFichier, topodroid.ErreurImport, OSError) as e:
            QMessageBox.warning(self, "SpéléoTopo", str(e))
        except Exception:
            self.erreur_inattendue(traceback.format_exc())

    def erreur_inattendue(self, detail):
        if sys.stderr:  # absent dans l'exécutable Windows sans console
            sys.stderr.write(detail)
        QMessageBox.critical(self, "Erreur inattendue",
                             "Le projet reste ouvert. Détail à transmettre :\n\n" + detail[-1500:])

    # --- mise à jour ---
    def chercher_maj(self, demande=False):
        """Au démarrage (demande=False), se tait sauf si une version est prête."""
        m = self.maj = maj.MiseAJour(self)
        m.disponible.connect(self.proposer_maj)
        if demande:
            m.a_jour.connect(lambda: self.informer("Mise à jour", [f"Tu as la dernière version ({__version__})."]))
            m.echec.connect(lambda s: QMessageBox.warning(self, "Mise à jour", s))
        m.verifier()

    def proposer_maj(self, annonce):
        b = QMessageBox(QMessageBox.Information, "Mise à jour disponible",
                        f"La version {annonce['version']} de SpéléoTopo est disponible (tu as la {__version__}).",
                        QMessageBox.NoButton, self)
        b.setTextFormat(Qt.PlainText)
        b.setInformativeText(annonce["nouveautes"])
        oui = b.addButton("Installer maintenant", QMessageBox.AcceptRole)
        b.addButton("Plus tard", QMessageBox.RejectRole)
        b.exec()
        if b.clickedButton() is oui:
            self.proteger(self.installer_maj, annonce)

    def _maj_a_la_main(self, raison):
        QMessageBox.warning(self, "Mise à jour", raison + "\n\nLa page de téléchargement va s'ouvrir.")
        QDesktopServices.openUrl(QUrl(maj.DEPOT))

    def installer_maj(self, annonce):
        exe = maj.executable()
        if not exe:
            self._maj_a_la_main("Ce SpéléoTopo ne tourne pas depuis le fichier .exe.")
            return
        d = QProgressDialog("Téléchargement de la mise à jour…", "Annuler", 0, 100, self)
        d.setWindowTitle("Mise à jour")
        d.setWindowModality(Qt.WindowModal)
        d.setMinimumDuration(0)
        d.setAutoClose(False)
        d.setAutoReset(False)
        d.setValue(0)
        m = self.maj = maj.MiseAJour(self)
        d.canceled.connect(m.annuler)
        m.progression.connect(lambda a, b: d.setValue(a * 100 // b))

        def fermer():
            d.canceled.disconnect()
            d.close()
            d.deleteLater()
        m.echec.connect(lambda s: (fermer(), self._maj_a_la_main(s)))
        m.pret.connect(lambda f: (fermer(), self.proteger(self._basculer_maj, exe, f)))
        m.telecharger(annonce, exe + ".nouveau")

    def _basculer_maj(self, exe, fichier):
        if not self._abandon_permis():  # enregistrer d'abord ; « Annuler » garde la version actuelle
            os.unlink(fichier)
            self.statusBar().showMessage("Mise à jour remise à plus tard.")
            return
        try:
            maj.remplacer(exe, fichier)
        except OSError as e:
            self._maj_a_la_main("Windows refuse de remplacer le logiciel." if e.errno else str(e))
            return
        maj.relancer(exe, [self.projet.chemin] if self.projet.chemin else [])
        self.projet.modifie = False
        self.close()
        QApplication.quit()

    def coordonnees(self, s):
        self.pos_texte.setText(s)

    def demander_texte(self, defaut=""):
        d = dlg.DialogueTexte(self, defaut)
        return d.texte() if d.ok() else ""

    def canevas(self):
        return self.pile.currentWidget()

    def eventFilter(self, o, ev):
        if ev.type() == QEvent.MouseButtonDblClick and ev.button() == Qt.LeftButton and o.property("outil"):
            self.activer(o.property("outil"), garder=True)
            return True  # sinon le bouton rappellerait activer() sans garder l'outil
        return super().eventFilter(o, ev)

    def activer(self, outil, type_="", garder=False):
        self.garder = garder and outil != "selection"
        self.a_separer = ""
        if outil != "zone":
            self.detail_attente = None
        if outil in self.listes:
            l = self.listes[outil]
            self.palette_.setCurrentWidget(l)
            if not type_:
                it = l.currentItem() or l.item(0)
                type_ = it.data(Qt.UserRole)
                l.setCurrentItem(it)
        sur_feuille = self.canevas() is self.feuille
        if sur_feuille and (outil == "cheminement" or (outil in ("ligne", "aire", "point", "courbe") and not self.feuille.active)):
            self.montrer_modele(self.modele.cadre)
        if outil == "cheminement" and self.modele.cadre != PLAN:  # le réseau ne vit que dans le plan
            self.montrer_modele(PLAN)
        self.boutons[outil].setChecked(True)
        self.canevas().choisir_outil(outil, type_)
        self.canevas().setFocus()
        if self.garder:
            self.statusBar().showMessage("Outil gardé : il reste actif après chaque pose. Échap pour arrêter.")

    def montrer_modele(self, cadre):
        self.pile.setCurrentWidget(self.modele)
        self.modele.choisir_cadre(cadre)
        self._montrer_echelle()

    def montrer_planche(self, id_):
        self.pile.setCurrentWidget(self.feuille)
        self.feuille.montrer(id_)
        self.activer("selection")

    def tout_selectionner(self):
        c = self.canevas()
        if c is self.modele or c.active:
            self.activer("selection")
            v = c.vue_active() if c is self.feuille else None
            c.choisir({e.id for e in (op.visibles(self.projet, v) if v else self.projet.elements)
                       if e.cadre == c.cadre})

    def cadrer(self):
        self.canevas().ajuster()

    def _afficher(self, champ, v):
        self.modele.affichage = replace(self.modele.affichage, **{champ: v})
        self.modele.update()

    def _rafraichir_selection(self):
        l = self.canevas().elements_sel()
        self.montrer_proprietes(None if not l else l[0] if len(l) == 1 else tuple(l))

    def menu_selection(self, pos):
        """Menu du clic droit sur une sélection."""
        c, m = self.canevas(), QMenu(self)
        l = c.elements_sel()
        if len(l) == 1 and l[0].genre in ("texte", "fleche", "cote", "point"):
            m.addAction("Modifier le texte", lambda: c.editer_texte(l[0]))
        if len(l) == 1 and l[0].genre == "ligne":
            m.addAction("Écrire un texte le long de cette ligne…", lambda: self.proteger(c.texte_sur_ligne))
        if len(l) == 1 and a_points(l[0]) and l[0].genre in ("ligne", "aire", "texte"):
            if c.pts:
                m.addAction("Supprimer les points choisis", c.supprimer_points)
                if l[0].genre == "ligne":
                    m.addAction("Effacer ce morceau et couper la ligne", lambda: c.supprimer_points(True))
            m.addAction("Ajouter un point ici", c.ajouter_point)
        m.addAction("Sélectionner tout le bloc", lambda: self.proteger(c.choisir_bloc))
        if len(l) > 1:
            m.addAction("Grouper", c.grouper)
        if any(e.groupe for e in l):
            m.addAction("Dégrouper", c.degrouper)
        m.addAction("Dupliquer", c.dupliquer)
        m.addSeparator()
        m.addAction("Couper", lambda: self.proteger(self.couper))
        m.addAction("Copier", lambda: self.proteger(self.copier))
        if self.presse:
            m.addAction("Coller", lambda: self.proteger(self.coller))
        m.addAction("Mettre sur une planche…", lambda: self.proteger(self.selection_sur_planche))
        if c is self.feuille:
            m.addAction("Mettre dans sa propre vue", lambda: self.proteger(self.isoler_selection))
            m.addAction("Masquer dans cette vue", lambda: self.proteger(self.masquer_dans_vue))
        m.addAction("Donner sa vraie échelle…", lambda: self.proteger(self.vraie_echelle))
        m.addAction("Mettre dans son propre espace…", lambda: self.proteger(self.separer_selection))
        m.addSeparator()
        m.addAction("Supprimer", c.supprimer)
        m.exec(pos)

    def menu_planche(self, pos):
        """Menu du clic droit sur une feuille."""
        c, m = self.feuille, QMenu(self)
        o = c.objet()
        if c.quoi and c.quoi.startswith("repere:"):
            vue = c.quoi[7:]
            m.addAction("Renommer le détail…", lambda: self.proteger(self.renommer, vue))
            m.addAction("Ouvrir la feuille du détail", lambda: self._ouvrir_detail(vue))
        elif isinstance(o, Vue):
            m.addAction("Renommer…", lambda: self.proteger(self.renommer, o.id))
        if isinstance(o, Vue):
            if o.cadre != "projection":
                m.addAction("Modifier le contenu de la vue", lambda: c.activer_vue(o))
                m.addAction("Séparer un dessin de cette vue…", lambda: self.proteger(self.separer_vue))
            s = m.addMenu("Envoyer vers la planche")
            for i, pl in enumerate(self.projet.planches):
                if pl.id != c.id:
                    s.addAction(f"{i + 1}. {self.projet.nom_planche(pl)}", lambda x=pl.id: self.proteger(self.envoyer_vue, o.id, x))
            s.setEnabled(len(self.projet.planches) > 1)
            if o.caches:
                m.addAction("Réafficher les éléments masqués", lambda: self._modifier("caches", ()))
        if o:
            m.addAction("Couper", lambda: self.proteger(self.couper))
            m.addAction("Copier", lambda: self.proteger(self.copier))
        if self.presse:
            m.addAction("Coller", lambda: self.proteger(self.coller))
        m.addAction("Insérer un dessin…", lambda: self.proteger(self.inserer_dessin))
        if c.quoi:
            m.addSeparator()
            m.addAction("Supprimer" if o else "Retirer", c.supprimer)
        m.exec(pos)

    # --- presse-papiers ---
    def copier(self, coupe=False):
        c = self.canevas()
        if c is self.feuille and not c.active:
            o = c.objet()
            if o is None:
                raise ValueError("Cliquer d'abord une vue ou un texte de la planche, ou double-cliquer dans une vue "
                                 "pour prendre ce qu'elle contient.")
            self.presse = ("vue" if isinstance(o, Vue) else "note", o, coupe)
        else:
            l = c.elements_sel()
            if not l:
                raise ValueError("Rien n'est sélectionné.")
            self.presse = ("elements", l, coupe)
        if coupe:
            c.supprimer()
        self.statusBar().showMessage("Copié. Ouvrir une planche ou un espace de dessin, puis Ctrl+V.")

    def couper(self):
        self.copier(True)

    def coller(self):
        if not self.presse:
            raise ValueError("Rien à coller : copier d'abord quelque chose avec Ctrl+C.")
        nature, o, coupe = self.presse
        c, p = self.canevas(), self.projet
        sur_feuille = c is self.feuille and not c.active
        if nature == "elements" and not sur_feuille:
            p.memoriser()
            meme = not coupe and any(e.cadre == c.cadre for e in o)
            milieu = c.vue_active().centre if c is self.feuille else c.monde(QRectF(c.rect()).center())
            n = op.coller_elements(p, o, c.cadre, (c.metres(20), -c.metres(20)) if meme else (0, 0),
                                   None if meme or (coupe and o[0].cadre == c.cadre) else milieu)
            p.elements += n
            op.repartir(p, n, self.feuille.active if c is self.feuille else "")
            self.activer("selection")
            c.choisir({e.id for e in n})
            self.actualiser()
            return
        if not sur_feuille:
            raise ValueError("Une vue se colle sur une planche, pas dans un espace de dessin.")
        pl = c.planche()
        if nature == "elements":
            presents = {e.id for e in p.elements}
            p.memoriser()
            if all(e.id in presents for e in o):  # vue liée au dessin d'origine
                ids = [e.id for e in o]
            else:  # coupé : le dessin s'installe dans son propre espace
                n = op.coller_elements(p, o, p.cadre_libre("Dessin collé", o[0].cadre))
                p.elements += n
                ids = [e.id for e in n]
            self._poser_vue(op.vue_des_elements(p, ids, pl))
            return
        p.memoriser()
        if nature == "note":
            n = replace(o, id=nouvel_id(), points=tuple((x + 5, y + 5) for x, y in o.points))
            p.remplacer("planches", pl.id, replace(pl, annotations=pl.annotations + (n,)))
            c.quoi = n.id
            self.actualiser()
            self.montrer_proprietes(n)
            return
        ids = {v.id for _, v in p.toutes_vues()}
        garder = coupe and o.id not in ids  # déplacée : elle garde son repère et ses détails
        self._poser_vue(o if garder else replace(o, id=nouvel_id(), parent="", repere=()))

    def _poser_vue(self, v):
        """Ajoute une vue à la planche ouverte ; l'historique est déjà mémorisé."""
        c = self.feuille
        pl = c.planche()
        z = rendu.zone_dessin(pl)
        occupe = {tuple(round(a) for a in w.pos) for w in pl.vues}
        x = max(z.left(), min(v.pos[0], z.right() - v.dim[0]))
        y = max(z.top(), min(v.pos[1], z.bottom() - 6 - v.dim[1]))
        while (round(x), round(y)) in occupe:
            x, y = x + 6, y + 6
        v = replace(v, pos=(x, y))
        # la légende recense ce que les vues montrent : elle s'affiche dès qu'un dessin arrive
        self.projet.remplacer("planches", pl.id, replace(pl, vues=pl.vues + (v,), legende=pl.legende or v.dessin))
        c.quoi = v.id
        self.activer("selection")
        self.actualiser()
        self.montrer_proprietes(c.objet())

    def envoyer_vue(self, vue, planche):
        c, p = self.feuille, self.projet
        v = next(x for x in c.planche().vues if x.id == vue)
        p.memoriser()
        c.remplacer(vue, None)
        self.montrer_planche(planche)
        self._poser_vue(v)

    # --- mettre un dessin sur une planche ---
    def inserer_dessin(self):
        if self.canevas() is not self.feuille:
            raise ValueError("Ouvrir d'abord la planche où mettre le dessin.")
        self.feuille.desactiver()
        choix = op.dessins(self.projet)
        if not choix:
            raise ValueError("Aucun dessin dans le projet.")
        d = dlg.DialogueListe(self, "Insérer un dessin", "Il sera posé dans une nouvelle vue, à déplacer et agrandir "
                              "ensuite. Pour n'en montrer qu'une partie, la sélectionner dans l'espace de dessin, "
                              "Ctrl+C, puis Ctrl+V sur la planche.", choix)
        if d.ok():
            v = op.vue_des_elements(self.projet, d.valeur(), self.feuille.planche())
            self.projet.memoriser()
            self._poser_vue(v)

    def _ids_selection(self):
        ids = [e.id for e in self.canevas().elements_sel()]
        if not ids:
            raise ValueError("Sélectionner d'abord le dessin voulu (un clic, un rectangle, ou B pour tout le bloc).")
        return ids

    def selection_sur_planche(self):
        ids = self._ids_selection()
        choix = [("Nouvelle planche", "")] + [(f"{i + 1}. {self.projet.nom_planche(x)}", x.id) for i, x in enumerate(self.projet.planches)]
        d = dlg.DialogueListe(self, "Mettre sur une planche", f"{len(ids)} éléments. La vue restera liée au dessin.",
                              choix, "Planche")
        if not d.ok():
            return
        if d.valeur():
            pl = next(x for x in self.projet.planches if x.id == d.valeur())
            v = op.vue_des_elements(self.projet, ids, pl)
            self.projet.memoriser()
            self.montrer_planche(pl.id)
            self._poser_vue(v)
        else:
            self._ajouter_planche(op.planche_des_elements(self.projet, ids, f"Zone {len(self.projet.planches) + 1}"))

    def masquer_dans_vue(self):
        c = self.feuille
        v, ids = c.vue_active(), tuple(c.sel)
        if v and ids:
            self.projet.memoriser()
            c.remplacer(v.id, replace(v, caches=v.caches + ids))
            c.choisir(())
            self.actualiser()
            self.statusBar().showMessage("Masqué dans cette vue seulement. Clic droit sur la vue pour réafficher.")

    def _ouvrir_detail(self, vue):
        pl = next((p for p, v in self.projet.toutes_vues() if v.id == vue), None)
        if pl:
            self.montrer_planche(pl.id)

    # --- dessins d'échelles différentes ---
    def separer_selection(self):
        ids = self._ids_selection()
        nom, ok = QInputDialog.getText(self, "Espace de dessin", "Nom du nouvel espace :", text="Vue générale")
        if ok:
            self.projet.memoriser()
            cadre = op.separer(self.projet, ids, nom)
            self.montrer_modele(cadre)
            self.actualiser()
            self.modele.ajuster()

    def vraie_echelle(self):
        """Un plan réunit souvent des dessins d'échelles différentes, chacun avec sa barre."""
        ids = self._ids_selection()
        d = dlg.Dialogue(self, "Donner sa vraie échelle", "On cliquera les deux bouts de la barre d'échelle de ce "
                         "dessin. Il ira dans son propre espace, à sa vraie taille. Les planches gardent leur aspect : "
                         "seule l'échelle annoncée devient juste.")
        lon = dlg.nombre_champ(1000, .1, 1e6, 1, " m")
        nom = QLineEdit("Vue générale")
        d.form.addRow("Longueur de la barre", lon)
        d.form.addRow("Nom de l'espace", nom)
        if not d.ok():
            return
        cadre = next(e.cadre for e in self.projet.elements if e.id == ids[0])
        self.montrer_modele(cadre)
        b = op.boite([e for e in self.projet.elements if e.id in set(ids)], self.modele.echelle)
        self.modele.cadrer_sur(b)
        self._calage = (None, ("dessin", ids, lon.value(), nom.text()))
        self.modele.choisir_outil("points_scan", nb_points=2)
        self.statusBar().showMessage("Cliquer les deux bouts de la barre d'échelle de ce dessin (molette : zoom).")

    def _transformation(self, f):
        """Agrandir et tourner avec des valeurs exactes."""
        k, a = dlg.nombre_champ(1, .01, 1000, 3), dlg.nombre_champ(0, -360, 360, 1, "°")
        b = QPushButton("Appliquer")
        b.clicked.connect(lambda: self.proteger(lambda: self.canevas().agrandir(k.value(), a.value())))
        f.addRow("Agrandir ×", k)
        f.addRow("Tourner de", a)
        f.addRow(b)

    def _couleurs_topodroid(self, v):
        self.modele.topodroid = v
        self.modele.update()

    def actualiser(self):
        self._montrer_epaisseur()
        self._montrer_echelle()
        p = self.projet
        if self.canevas() is self.feuille and not self.feuille.planche():
            self.pile.setCurrentWidget(self.modele)
        if self.feuille.active and not self.feuille.vue_active():
            self.feuille.active = ""  # vue supprimée, ou création annulée
        r = p.reseau
        nom = os.path.basename(p.chemin) if p.chemin else "sans nom"
        self.setWindowTitle(f"{'• ' if p.modifie else ''}{p.infos.titre} ({nom}) - SpéléoTopo")
        a = self.arbre
        fermes = {a.topLevelItem(i).text(0).split(" (")[0] for i in range(a.topLevelItemCount())
                  if not a.topLevelItem(i).isExpanded()}
        a.clear()

        def groupe(titre, lignes):
            g = QTreeWidgetItem([f"{titre} ({len(lignes)})"])
            a.addTopLevelItem(g)
            for texte, donnees in lignes:
                it = QTreeWidgetItem([texte])
                it.setData(0, Qt.UserRole, donnees)
                g.addChild(it)
            g.setExpanded(titre not in fermes)
        groupe("Espaces de dessin", [(nom_cadre(c), ("cadre", c)) for c in p.cadres()])
        groupe("Relevés", [(f"{x.nom}  [{x.origine}]", ("releve", x.nom)) for x in p.releves])
        groupe("Scans", [(x.nom + ("" if x.visible else "  (masqué)"), ("scan", x.id)) for x in p.scans])
        groupe("Planches", [(f"{i + 1}. {p.nom_planche(x)}  [{x.format}]", ("planche", x.id)) for i, x in enumerate(p.planches)])
        self.coordonnees("")
        if r.pos:
            self.pos_texte.setText(f"Développement {r.developpement:.0f} m, dénivelé {r.denivele:.0f} m")
        if isinstance(self.selection, tuple):
            self._rafraichir_selection()
        elif isinstance(self.selection, Element) and self.selection.cadre != "feuille":
            self._rafraichir_selection()
        elif isinstance(self.selection, (Vue, Element)):
            self.montrer_proprietes(self.feuille.objet() if self.canevas() is self.feuille else None)
        elif isinstance(self.selection, (Planche, Scan)):
            n = next((x for x in p.planches + p.scans if x.id == self.selection.id), None)
            if n is not self.selection:  # changé ailleurs : ne pas laisser un panneau périmé
                self.montrer_proprietes(n)
        else:
            self.montrer_proprietes(None)
        self.modele.update()
        self.feuille.update()

    # --- arbre ---
    def _clic_arbre(self, it, _=0):
        d = it.data(0, Qt.UserRole)
        if not d:
            return
        if d[0] == "cadre":
            self.montrer_modele(d[1])
        elif d[0] == "planche":
            self.montrer_planche(d[1])
            self.montrer_proprietes(self.feuille.planche())
        elif d[0] == "scan":
            s = next(s for s in self.projet.scans if s.id == d[1])
            self.montrer_modele(s.cadre)
            self.montrer_proprietes(s)

    def _double_clic_arbre(self, it, _=0):
        d = it.data(0, Qt.UserRole)
        if d and d[0] == "releve":
            self.proteger(self.editer_releve, d[1])
        elif d and d[0] == "planche":
            self.proteger(self.renommer, d[1])

    def renommer(self, id_):
        """Planche ou détail : demande le nouveau nom et l'applique partout."""
        p = self.projet
        pl = next((x for x in p.planches if x.id == id_ or any(v.id == id_ for v in x.vues)), None)
        if pl is None:
            raise ValueError("Ouvrir d'abord la planche à renommer.")
        d = p.detail_de(pl)
        v = next((v for v in pl.vues if v.id == id_), d[1] if d else None)
        lettre = p.reperes_details().get(v.id) if v else None
        avant = (p.nom_detail(v) or v.titre) if v else pl.nom
        nom, ok = QInputDialog.getText(self, "Renommer", f"Nom du détail {lettre} (sa planche et son repère suivent) :"
                                       if lettre else "Nom :", text=avant)
        if ok and nom.strip() and nom.strip() != avant:
            p.memoriser()
            p.renommer(id_, nom)
            self.actualiser()

    def _menu_arbre(self, pos):
        it = self.arbre.itemAt(pos)
        d = it.data(0, Qt.UserRole) if it else None
        if not d or d[0] == "cadre":
            return
        m = QMenu(self)
        if d[0] == "releve":
            m.addAction("Modifier les visées…", lambda: self.proteger(self.editer_releve, d[1]))
        if d[0] == "planche":
            m.addAction("Renommer…", lambda: self.proteger(self.renommer, d[1]))
        m.addAction("Supprimer", lambda: self.proteger(self.supprimer_objet, d))
        m.exec(self.arbre.viewport().mapToGlobal(pos))

    def supprimer_objet(self, d):
        p = self.projet
        if d[0] == "releve":
            n = sum(e.releve == d[1] for e in p.elements)
            if QMessageBox.question(self, "Supprimer", f"Supprimer le relevé {d[1]} et ses {n} éléments de dessin ?"
                                    ) != QMessageBox.Yes:
                return
        p.memoriser()
        if d[0] == "releve":
            p.supprimer_releve(d[1])
        else:
            p.remplacer(d[0] + "s", d[1], None)
        self.selection = None
        self.actualiser()

    # --- propriétés ---
    def montrer_proprietes(self, objet):
        self.selection = objet
        w = QWidget()
        f = QFormLayout(w)
        if objet is None:
            i = self.projet.infos
            f.addRow(QLabel(f"<b>{i.titre}</b>"))
            b = QPushButton("Informations du projet…")
            b.clicked.connect(lambda: self.proteger(self.editer_infos))
            f.addRow(b)
        elif isinstance(objet, tuple):
            f.addRow(QLabel(f"<b>{len(objet)} éléments</b>"))
            self._transformation(f)
            b = QPushButton("Dégrouper" if all(e.groupe for e in objet) else "Grouper")
            b.clicked.connect(lambda: self.canevas().degrouper() if all(e.groupe for e in objet)
                              else self.canevas().grouper())
            f.addRow(b)
            genres = {e.genre for e in objet}
            if len(genres) == 1 and (g := genres.pop()) in TABLES:
                c = QComboBox()
                c.addItem("(changer pour tous)", "")
                for k, v in TABLES[g].items():
                    c.addItem(v[0], k)
                c.activated.connect(lambda _: self._modifier_lot("type", c.currentData()))
                f.addRow("Type", c)
            r = QComboBox()
            r.addItem("(changer pour tous)", None)
            r.addItem("(le plus proche)", "")
            for x in self.projet.releves:
                r.addItem(x.nom, x.nom)
            r.activated.connect(lambda _: self._modifier_lot("releve", r.currentData()))
            f.addRow("Suivre le relevé", r)
            self._boutons_couleur(f, lambda c: self._modifier_lot("couleur", c))
            lignes = [e for e in objet if e.genre == "ligne"]
            if lignes:
                self._epaisseur(f, lignes)
            textes = [e for e in objet if e.genre == "texte"]
            if textes:
                self._corps(f, textes)
                b = QPushButton("Gras" if not all(e.gras for e in textes) else "Maigre")
                b.clicked.connect(lambda: self._modifier_lot("gras", not all(e.gras for e in textes)))
                f.addRow(b)
            b = QPushButton("Supprimer ces éléments")
            b.clicked.connect(lambda: self.canevas().supprimer())
            f.addRow(b)
        elif isinstance(objet, Element):
            if objet.origine:
                f.addRow("TopoDroid", QLabel(objet.origine))
            f.addRow(QLabel(f"<b>{ {'ligne': 'Ligne', 'aire': 'Remplissage', 'point': 'Symbole', 'texte': 'Texte', 'fleche': 'Annotation', 'cote': 'Cote'}[objet.genre]}</b>"))
            if objet.genre in TABLES:
                self._choix(f, "Type", "type", {k: v[0] for k, v in TABLES[objet.genre].items()}, objet)
            if objet.genre in ("point", "texte", "fleche", "cote"):
                self._saisie(f, "Texte", "texte", objet)
                self._corps(f, [objet])
                if objet.genre == "texte":
                    self._case(f, "Gras", "gras", objet)
                if sur_courbe(objet):
                    self._case(f, "Espacement normal (sans étaler)", "serre", objet)
                    self._case(f, "Écrire de l'autre côté", "inverse", objet)
                    x = QLabel("Les points orange modifient la courbe.")
                    x.setWordWrap(True)
                    f.addRow(x)
            if objet.genre in ("point", "texte") and not sur_courbe(objet):
                self._nombre(f, "Orientation", "angle", objet, -360, 360, "°")
            if objet.genre == "ligne":
                self._epaisseur(f, [objet])
                b = QPushButton("Écrire un texte le long de cette ligne…")
                b.clicked.connect(lambda: self.proteger(self.canevas().texte_sur_ligne))
                f.addRow(b)
            if objet.genre in ("ligne", "aire") and objet.cadre != "feuille":
                c = self.canevas()
                f.addRow(QLabel(f"{len(objet.points)} points, {len(c.pts)} choisis" if c.pts else
                                f"{len(objet.points)} points : en cliquer un, ou tracer un rectangle autour de "
                                "plusieurs, pour les supprimer"))
                f.itemAt(f.rowCount() - 1, QFormLayout.SpanningRole).widget().setWordWrap(True)
                if c.pts:
                    for nom, trou in (("Supprimer ces points (Suppr)", False), ("Effacer ce morceau et couper", True)):
                        if trou and objet.genre == "aire":
                            continue
                        b = QPushButton(nom)
                        b.clicked.connect(lambda _, t=trou: self.proteger(c.supprimer_points, t))
                        f.addRow(b)
                else:
                    b = QPushButton("Alléger : moins de points")
                    b.clicked.connect(lambda: self.proteger(c.alleger))
                    f.addRow(b)
            if objet.genre == "ligne":
                self._case(f, "Inverser le côté ou le sens", "inverse", objet)
                self._case(f, "Ligne fermée", "ferme", objet)
            if objet.genre == "aire" and AIRES.get(objet.type, AIRES["autre"])[2] != "noir":
                if AIRES.get(objet.type, AIRES["autre"])[2] in rendu._SEMIS:
                    self._nombre(f, "Taille des symboles ×", "taille", objet, .2, 10)
                self._case(f, "Ignorer les parois (remplir tout le contour)", "libre", objet)
            if objet.genre in ("ligne", "aire"):
                self._case(f, "Courbe lissée", "lisse", objet)
            if objet.genre in ("ligne", "aire", "texte"):
                self._boutons_couleur(f, lambda c: self._modifier("couleur", c))
            if objet.cadre != "feuille":
                self._choix(f, "Suit le relevé", "releve",
                            {"": "(le plus proche)"} | {r.nom: r.nom for r in self.projet.releves}, objet)
        elif isinstance(objet, Vue):
            f.addRow(QLabel("<b>Vue</b>"))
            if objet.cadre != "projection":
                b = QPushButton("Modifier le contenu de la vue")
                b.setToolTip("Ou double-cliquer dans la vue")
                b.clicked.connect(lambda: self.feuille.activer_vue(self.feuille.objet()))
                f.addRow(b)
                b = QPushButton("Séparer un dessin de cette vue…")
                b.setToolTip("Le mettre dans sa propre vue, à déplacer et à agrandir indépendamment")
                b.clicked.connect(lambda: self.proteger(self.separer_vue))
                f.addRow(b)
            self._saisie(f, "Nom du détail" if objet.id in self.projet.reperes_details() else "Titre", "titre", objet)
            calee = op.vue_calee(self.projet, objet)
            if not calee:
                x = QLabel("<span style='color:#c00'><b>Échelle inconnue.</b> Ce plan n'a pas encore été calé sur sa "
                           "barre d'échelle.</span>")
                x.setWordWrap(True)
                f.addRow(x)
            if objet.cadre != "projection" and not self.projet.reseau.pos:
                b = QPushButton("Régler l'échelle avec la barre du plan…")
                b.clicked.connect(lambda: self.proteger(self.echelle_de_la_vue))
                f.addRow(b)
            e = QLineEdit(f"1:{rendu.nombre_echelle(objet.echelle)}")
            avant = e.text()
            e.editingFinished.connect(lambda: self.proteger(
                lambda: e.text() != avant and self._modifier("echelle", dlg.lire_echelle(e.text())
                                                             or self.selection.echelle)))
            e.setEnabled(calee)
            f.addRow("Échelle", e)
            if objet.cadre == "projection":
                self._nombre(f, "Direction du regard", "azimut", objet, 0, 360, "°")
            for nom, c in (("Squelette", "squelette"), ("Stations", "stations"), ("Dessin", "dessin"),
                           ("Annotations", "textes"), ("Scans", "scans"), ("Grille", "grille")):
                self._case(f, nom, c, objet)
            if est_plan(objet.cadre):
                cle = "nord:" + objet.id
                c = QCheckBox("Rose des vents")
                c.setChecked(cle in self.feuille.boites or not any(d[0] == cle and d[3] <= 0
                                                                   for d in self.feuille.planche().decor))
                c.toggled.connect(lambda oui: self._montrer_rose(cle, oui))
                f.addRow(c)
        elif isinstance(objet, Planche):
            f.addRow(QLabel("<b>Planche</b>"))
            self._saisie(f, "Nom", "nom", objet)
            self._choix(f, "Format", "format", {k: k for k in rendu.FORMATS}, objet)
            self._case(f, "Paysage", "paysage", objet)
            self._case(f, "Légende", "legende", objet)
            if objet.decor:
                b = QPushButton("Remettre titres, nord et légende en place")
                b.clicked.connect(lambda: self._modifier("decor", ()))
                f.addRow(b)
        elif isinstance(objet, Scan):
            f.addRow(QLabel("<b>Scan</b>"))
            f.addRow(QLabel("À sa vraie échelle." if objet.cale is not False else
                            "<span style='color:#c00'><b>Échelle inconnue</b> : à caler.</span>"))
            self._saisie(f, "Nom", "nom", objet)
            self._nombre(f, "Opacité", "opacite", objet, .05, 1)
            self._case(f, "Visible", "visible", objet)
            for t, g in (("Transformer en dessin vectoriel…", self.vectoriser), ("Caler par la barre d'échelle…", self.caler_echelle),
                         ("Caler sur des points connus…", self.caler_points)):
                b = QPushButton(t)
                b.clicked.connect(lambda _, g=g: self.proteger(g))
                f.addRow(b)
        w.setMaximumWidth(self.defile.viewport().width())
        ancien = self.defile.takeWidget()
        self.defile.setWidget(w)
        if ancien:
            ancien.deleteLater()

    def _montrer_rose(self, cle, oui):
        self.projet.memoriser()
        self.feuille._regler_decor(cle, 0.0, 0.0, 1.0 if oui else 0.0)
        QTimer.singleShot(0, self.actualiser)

    def _modifier(self, champ, valeur):
        o = self.selection
        if o is None or getattr(o, champ) == valeur:
            return
        self.projet.memoriser()
        n = replace(o, **{champ: valeur})
        if isinstance(o, Vue) and champ == "echelle":  # le cadre suit : la vue montre toujours la même chose
            k = o.echelle / valeur
            n = replace(n, dim=(o.dim[0] * k, o.dim[1] * k), pos=(o.pos[0] + o.dim[0] * (1 - k) / 2,
                                                                  o.pos[1] + o.dim[1] * (1 - k) / 2))
        if (isinstance(o, Planche) and champ == "nom") or (isinstance(o, Vue) and champ == "titre"):
            self.projet.renommer(o.id, valeur)
            n = next(x for p in self.projet.planches for x in (p, *p.vues) if x.id == o.id)
        elif isinstance(o, Planche):
            self.projet.remplacer("planches", o.id, n)
        elif isinstance(o, Scan):
            self.projet.remplacer("scans", o.id, n)
        elif isinstance(o, Vue) or o.cadre == "feuille":
            self.feuille.remplacer(o.id, n)
        else:
            self.projet.remplacer("elements", o.id, n)
        self.selection = n
        # différé : reconstruire le panneau pendant le signal détruirait le champ émetteur
        QTimer.singleShot(0, self.actualiser)

    def _corps(self, f, textes):
        """Taille des lettres en points, comme dans un traitement de texte, sur le papier."""
        e = textes[0]
        note = e.cadre == "feuille"
        mm = 2.4 * e.taille if note else rendu.hauteur_monde(e) * 1000 / self.canevas().echelle
        s = dlg.nombre_champ(round(mm / CAPITALE, 1), .5, 500, 1, " pt")
        s.setToolTip("À l'échelle de la vue active, ou à l'échelle de dessin dans le plan.")

        def appliquer(pt):
            k = pt * CAPITALE / mm
            if abs(k - 1) < .004:
                return
            ids = {x.id for x in textes}
            agrandi = lambda x: replace(x, taille=x.taille * k) if not x.hauteur else replace(x, hauteur=x.hauteur * k)
            if len(textes) > 1:  # même taille pour tous
                h = pt * CAPITALE * self.canevas().echelle / 1000
                agrandi = lambda x: replace(x, hauteur=h)
            self.projet.memoriser()
            if e.cadre == "feuille":
                n = agrandi(e)
                self.feuille.remplacer(e.id, n)
                self.selection = n
            else:
                self.projet.elements = [agrandi(x) if x.id in ids else x for x in self.projet.elements]
            QTimer.singleShot(0, self.actualiser)
        s.editingFinished.connect(lambda: appliquer(s.value()))
        f.addRow("Taille", s)
        w = QWidget()
        l = QHBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        for nom, k in (("A-", 1 / 1.2), ("A+", 1.2)):
            b = QPushButton(nom)
            b.clicked.connect(lambda _, k=k: appliquer(s.value() * k))
            l.addWidget(b)
        f.addRow("", w)

    def _boutons_couleur(self, f, appliquer):
        def choisir():
            c = QColorDialog.getColor(Qt.black, self, "Couleur")
            if c.isValid():
                appliquer(c.name())
        b, d = QPushButton("Changer la couleur…"), QPushButton("Couleur normale")
        b.clicked.connect(lambda: self.proteger(choisir))
        d.clicked.connect(lambda: appliquer(""))
        f.addRow(b, d)

    def _modifier_lot(self, champ, valeur):
        if valeur is None or (champ == "type" and not valeur):
            return
        self.projet.memoriser()
        ids = set(self.canevas().sel)
        self.projet.elements = [replace(e, **{champ: valeur}) if e.id in ids else e for e in self.projet.elements]
        QTimer.singleShot(0, self.actualiser)

    def _saisie(self, f, nom, champ, o):
        e = QLineEdit(getattr(o, champ).replace("\n", "\\n"))
        e.editingFinished.connect(lambda: self._modifier(champ, e.text().replace("\\n", "\n")))
        f.addRow(nom, e)

    def _case(self, f, nom, champ, o):
        c = QCheckBox(nom)
        c.setChecked(getattr(o, champ))
        c.toggled.connect(lambda v: self._modifier(champ, v))
        f.addRow(c)

    def _nombre(self, f, nom, champ, o, a, b, suffixe=""):
        s = dlg.nombre_champ(getattr(o, champ), a, b, 2, suffixe)
        s.editingFinished.connect(lambda: self._modifier(champ, s.value()))
        f.addRow(nom, s)

    def _choix(self, f, nom, champ, options, o):
        c = QComboBox()
        for k, v in options.items():
            c.addItem(v, k)
        c.setCurrentIndex(max(0, c.findData(getattr(o, champ))))
        c.activated.connect(lambda _: self._modifier(champ, c.currentData()))
        f.addRow(nom, c)

    # --- fichier ---
    def _abandon_permis(self) -> bool:
        if not self.projet.modifie:
            return True
        b = QMessageBox(QMessageBox.Question, "SpéléoTopo", "Enregistrer les modifications ?",
                        QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, self)
        for s, t in ((QMessageBox.Save, "Enregistrer"), (QMessageBox.Discard, "Ne pas enregistrer"),
                     (QMessageBox.Cancel, "Annuler")):
            b.button(s).setText(t)
        r = b.exec()
        if r == QMessageBox.Save:
            self.proteger(self.enregistrer)
            return not self.projet.modifie
        return r == QMessageBox.Discard

    def _installer(self, projet):
        for i, s in enumerate(projet.scans):
            if s.cale is None:  # projet d'avant la 0.7 : encore à la taille provisoire de l'import ?
                l = QImage.fromData(projet.images.get(s.image, b"")).width()
                projet.scans[i] = replace(s, cale=not l or abs(abs(complex(*s.transfo[:2])) * l - 100) > 1e-6)
        self.projet, self.selection = projet, None
        for c in (self.modele, self.feuille):
            c.cache = rendu.Cache()
            c.fermer_editeur()
            c.sel, c.entre, c.points, c.geste = set(), "", [], None
        self.feuille.quoi, self.feuille.active = None, ""
        self.modele.cadre = PLAN
        self.pile.setCurrentWidget(self.modele)
        self.actualiser()
        self.modele.ajuster()

    def nouveau(self):
        if self._abandon_permis():
            self._installer(Projet())

    def ouvrir(self, chemin=""):
        if not self._abandon_permis():
            return
        chemin = chemin or QFileDialog.getOpenFileName(self, "Ouvrir", "", FILTRE)[0]
        if chemin:
            self._installer(Projet.ouvrir(chemin))
            s = chemin + ".secours"
            if os.path.exists(s) and os.path.getmtime(s) > os.path.getmtime(chemin):
                self.statusBar().showMessage(f"Une copie de secours plus récente existe : {s}")

    def enregistrer(self):
        if not self.projet.chemin:
            return self.enregistrer_sous()
        self.projet.enregistrer(self.projet.chemin)
        if os.path.exists(self.projet.chemin + ".secours"):
            os.unlink(self.projet.chemin + ".secours")
        self.actualiser()
        self.statusBar().showMessage("Enregistré.", 4000)

    def enregistrer_sous(self):
        c = QFileDialog.getSaveFileName(self, "Enregistrer", self.projet.infos.titre + ".speleo", FILTRE)[0]
        if c:
            self.projet.enregistrer(c if c.endswith(".speleo") else c + ".speleo")
            self.actualiser()

    def _copie_secours(self):
        if self.projet.modifie and self.projet.chemin:
            try:
                self.projet.enregistrer(self.projet.chemin + ".secours", copie=True)
            except OSError as e:
                self.statusBar().showMessage(f"Copie de secours impossible : {e}")

    def closeEvent(self, ev):
        ev.accept() if self._abandon_permis() else ev.ignore()

    def _historique(self, f, vide):
        for c in (self.modele, self.feuille):
            c.abandonner()
        if not f():
            self.statusBar().showMessage(vide, 3000)
        self.selection = None
        for c in (self.modele, self.feuille):
            c.sel = set()
        self.actualiser()

    def annuler(self):
        self._historique(self.projet.annuler, "Rien à annuler.")

    def refaire(self):
        self._historique(self.projet.refaire, "Rien à refaire.")

    def editer_infos(self):
        d = dlg.Dialogue(self, "Informations du projet", "Ces textes remplissent le cartouche de chaque planche.")
        champs = {}
        for c, n in (("titre", "Nom de la cavité"), ("lieu", "Lieu"), ("equipe", "Topographes"),
                     ("dessin", "Dessin"), ("dates", "Date"), ("societe", "Société"), ("notes", "Notes"),
                     ("developpement", "Développement"), ("denivele", "Dénivelé")):
            champs[c] = QLineEdit(getattr(self.projet.infos, c))
            d.form.addRow(n, champs[c])
        for c in ("developpement", "denivele"):
            champs[c].setPlaceholderText("calculé sur le squelette")
        d.resize(520, 360)
        if d.ok():
            self.projet.memoriser()
            self.projet.infos = Infos(**{c: w.text().strip() for c, w in champs.items()})
            self.actualiser()

    # --- imports ---
    def importer_topodroid(self, chemin=""):
        self._importer(topodroid.importer, chemin, "Archive TopoDroid (*.zip)")

    def importer_therion(self, chemin=""):
        self._importer(therion.importer, chemin, "Therion (*.th)")

    def _importer(self, lecteur, chemin, filtre):
        chemin = chemin or QFileDialog.getOpenFileName(self, "Importer", "", filtre)[0]
        if not chemin:
            return
        p = self.projet
        r = lecteur(chemin, p.nom_libre)
        premier = not p.releves
        p.memoriser()
        p.ajouter_releve(r.releve, r.elements, r.reperes)
        if premier and p.infos.titre == Infos.titre:
            p.infos = replace(p.infos, titre=r.releve.nom, equipe=r.releve.equipe, dates=r.releve.date)
        self.actualiser()
        self.montrer_modele(PLAN)
        self.modele.ajuster()
        legs = sum(bool(v.a) for v in r.releve.visees)
        self.informer("Import terminé", [f"{legs} visées et {len(r.elements)} éléments de dessin importés."]
                      + r.messages)
        if not premier:
            self.raccorder(r.releve.nom)

    def informer(self, titre, lignes):
        QMessageBox.information(self, titre, "\n".join(lignes))

    def raccorder(self, nouveau=""):
        if len(self.projet.releves) < 2:
            raise ValueError("Il faut au moins deux relevés.")
        d = dlg.DialogueRaccord(self, self.projet, nouveau)
        if d.ok():
            a, b = d.valeurs()
            self.projet.memoriser()
            self.projet.raccorder(a, b)
            self.actualiser()
            self.modele.ajuster()
            self.statusBar().showMessage("Raccordé. " + dlg.resume_boucles(self.projet.reseau))

    def editer_releve(self, nom=""):
        rs = self.projet.releves
        if not rs:
            raise ValueError("Aucun relevé dans le projet.")
        if not nom:
            nom, ok = QInputDialog.getItem(self, "Relevé", "Relevé à modifier :", [r.nom for r in rs], 0, False)
            if not ok:
                return
        i = next(i for i, r in enumerate(rs) if r.nom == nom)
        d = dlg.DialogueReleve(self, rs[i])
        if d.ok():
            n = d.valeurs()
            self.projet.memoriser()
            self.projet.releves[i] = n
            self.projet.recalculer()
            self.actualiser()

    def etat_reseau(self):
        r = self.projet.reseau
        self.informer("État du réseau", [f"Stations : {len(r.pos)}", f"Développement : {r.developpement:.1f} m",
                                         f"Dénivelé : {r.denivele:.1f} m", dlg.resume_boucles(r)] + r.alertes)

    # --- scans ---
    def importer_scan(self, chemin=""):
        chemin = chemin or QFileDialog.getOpenFileName(
            self, "Importer un scan", "", "Images et PDF (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp *.pdf)")[0]
        if not chemin:
            return
        im, ext = QImage(), os.path.splitext(chemin)[1].lower()
        pdf, page = b"", 0
        if ext == ".pdf":
            with open(chemin, "rb") as f:
                pdf = f.read()
            nombre = pdfvec.nombre_pages(pdf)
            if nombre > 1:
                n, ok = QInputDialog.getInt(self, "PDF", "Page à importer :", 1, 1, nombre)
                if not ok:
                    return
                page = n - 1
            a = pdfvec.rendre(pdf, page, 200, 30e6)
            im = QImage(a.data, a.shape[1], a.shape[0], a.strides[0], QImage.Format_BGR888).copy()
        else:
            im.load(chemin)
        if im.isNull():
            raise ValueError("Cette image ne peut pas être lue.")
        if ext in (".png", ".jpg", ".jpeg"):
            with open(chemin, "rb") as f:
                donnees = f.read()
        else:  # les autres formats ne sont pas lisibles partout
            ext, tampon = ".png", QByteArray()
            b = QBuffer(tampon)
            b.open(QIODevice.WriteOnly)
            im.save(b, "PNG")
            donnees = bytes(tampon)
        cadre = self.modele.cadre
        if cadre == PLAN and not self.projet.reseau.pos and any(s.cadre == PLAN for s in self.projet.scans):
            # chaque plan a son échelle : le deuxième ne se mélange pas au premier
            cadre = self.projet.cadre_libre(os.path.splitext(os.path.basename(chemin))[0])
        id_ = nouvel_id()
        self.projet.memoriser()
        self.projet.images[id_ + ext] = donnees
        source = ""
        if pdf:
            source = id_ + ".pdf"
            self.projet.images[source] = pdf
        x, y = self.modele.centre
        k = 100 / im.width()  # provisoire : 100 m de large, jusqu'au calage
        s = Scan(id_, os.path.basename(chemin), id_ + ext, (k, 0.0, x - 50, y + k * im.height() / 2), cadre,
                 source=source, page=page, cale=False)
        self.projet.scans.append(s)
        self.montrer_modele(cadre)
        self.actualiser()
        self.modele.ajuster()
        self.montrer_proprietes(s)
        self.vectoriser()

    def vectoriser(self):
        """Le scan devient un dessin modifiable, comme un croquis importé."""
        s = self.scan_actif()
        d = DialogueVectorisation(self, QImage.fromData(self.projet.images[s.image]),
                                  self.projet.images.get(s.source, b""), s.page)
        traits = d.traits() if d.ok() else None
        d.arreter()
        if traits is None:
            self.statusBar().showMessage("Scan importé sans vectorisation (menu Scan pour la lancer plus tard).")
            return
        p = self.projet
        anciens = {e.id for e in p.elements if e.scan == s.id}
        if anciens and QMessageBox.question(self, "Vectoriser", "Remplacer le dessin déjà tiré de ce scan ? Les "
                                            "retouches faites sur ce dessin seront perdues.") != QMessageBox.Yes:
            return
        p.memoriser()
        s = next(x for x in p.scans if x.id == s.id)
        p.elements = [e for e in p.elements if e.id not in anciens] + op.elements_du_scan(p, s, traits, not d.exact)
        n = replace(s, opacite=min(s.opacite, .25))
        p.remplacer("scans", s.id, n)
        self.selection = n
        self.montrer_modele(s.cadre)
        self.actualiser()
        self.modele.ajuster()
        self.montrer_proprietes(n)
        nt = sum(t.classe == "texte" for t in traits)
        self.statusBar().showMessage(f"{len(traits)} éléments créés, dont {nt} textes.")
        if n.cale is False:
            self.proposer_calage(n)

    def proposer_calage(self, scan):
        """Juste après l'import : sans calage, aucune échelle n'est juste."""
        barre = self._barre_dessinee([e.id for e in self.projet.elements if e.scan == scan.id and not e.groupe])
        b = QMessageBox(QMessageBox.Question, "Échelle du plan", "", QMessageBox.NoButton, self)
        if barre:
            (x0, y0), (x1, y1), m = barre
            l = abs(x1 - x0)
            self.modele.cadrer_sur((x0 - l / 2, y0 - l / 2, x1 + l / 2, y1 + l / 2))
            b.setText(f"J'ai trouvé une barre d'échelle de {m:g} m, encadrée au centre de l'écran. "
                      "L'utiliser pour mettre le plan à sa vraie taille ?")
            self.modele.cadre_sel = [(x0, y0 - l / 8), (x1, y1 + l / 8)]
            self.modele.update()
            oui = b.addButton(f"Oui, {m:g} m", QMessageBox.AcceptRole)
        else:
            b.setText("Je n'ai pas trouvé la barre d'échelle. Sans elle, les échelles des planches resteraient "
                      "inconnues.")
            oui = None
        clic = b.addButton("Je clique la barre moi-même", QMessageBox.ActionRole)
        b.addButton("Plus tard", QMessageBox.RejectRole)
        choix = self._demander(b)
        self.modele.cadre_sel = None
        if choix is oui and oui is not None:
            px = [op.monde_vers_pixel(scan, q) for q in barre[:2]]
            self.projet.memoriser()
            op.recaler(self.projet, scan.id, op.caler_par_echelle(*px, barre[2], origine_monde=barre[0]))
            self.selection = next(s for s in self.projet.scans if s.id == scan.id)
            self.actualiser()
            self.montrer_proprietes(self.selection)
            self.statusBar().showMessage(f"Plan à sa vraie taille, d'après sa barre de {barre[2]:g} m.")
        elif choix is clic:
            self.montrer_proprietes(scan)
            self.caler_echelle()
            return
        self.modele.ajuster()

    def _demander(self, boite):
        boite.exec()
        return boite.clickedButton()

    def scan_actif(self) -> Scan:
        if isinstance(self.selection, Scan):
            return self.selection
        ss = [s for s in self.projet.scans if s.cadre == self.modele.cadre and s.visible]
        if len(ss) != 1:
            raise ValueError("Choisir d'abord le scan dans l'arbre." if ss else "Aucun scan visible ici.")
        return ss[0]

    def caler_echelle(self):
        s = self.scan_actif()
        d = dlg.DialogueEchelleScan(self)
        if d.ok():
            self._caler(s, ("echelle", d.lon.value()), 4 if d.nord.isChecked() else 2,
                        "Cliquer les deux bouts de la barre d'échelle"
                        + (", puis le pied et la pointe du nord." if d.nord.isChecked() else "."))

    def caler_points(self):
        s = self.scan_actif()
        n, ok = QInputDialog.getInt(self, "Calage", "Nombre de points connus à cliquer :", 3, 2, 20)
        if ok:
            self._caler(s, ("points",), n, f"Cliquer les {n} points connus (molette pour zoomer).")

    def _caler(self, scan, methode, n, aide):
        self.montrer_modele(scan.cadre)
        self._calage = (scan, methode)
        self.modele.choisir_outil("points_scan", nb_points=n)
        self.statusBar().showMessage(aide)

    def fin_points_scan(self, points):
        self.proteger(self._finir_calage, points)
        self.activer("selection")

    def echelle_de_la_vue(self):
        """Depuis une planche : deux clics sur la barre dessinée, et l'échelle de la vue devient juste."""
        c = self.feuille
        v = c.vue_active() or c.objet()
        ids = [e.id for e in op.visibles(self.projet, v)]
        if not ids:
            raise ValueError("Cette vue est vide.")
        barre = self._barre_dessinee(ids)
        d = dlg.Dialogue(self, "Régler l'échelle", "Indiquer la longueur écrite sur la barre d'échelle du plan, puis "
                         "cliquer ses deux bouts dans la vue (molette pour zoomer). La feuille garde son aspect : "
                         "l'échelle annoncée et la barre deviennent justes.")
        lon = dlg.nombre_champ(barre[2] if barre else 100, .1, 1e6, 1, " m")
        d.form.addRow("Longueur de la barre", lon)
        if d.ok():
            c.activer_vue(v)
            self._calage = (None, ("vue", v.id, ids, lon.value()))
            c.choisir_outil("points_scan", nb_points=2)
            self.statusBar().showMessage(f"Cliquer les deux bouts de la barre de {lon.value():g} m.")

    def _barre_dessinee(self, ids):
        """Barre d'échelle reconnue parmi ces éléments : (bout, bout, mètres), ou None."""
        from .. import vectoriser as vec
        ids, traits = set(ids), []
        for e in self.projet.elements:
            if e.id in ids:
                texte = e.genre == "texte"
                h = e.hauteur or .1
                traits.append(vec.Trait([(x, -y) for x, y in e.points], "texte" if texte else "trait", texte=e.texte if
                                        texte else "", angle=e.angle, hauteur=h,
                                        etendue=rendu.largeur_texte(e.texte, h) if texte else 0))
        b = vec.trouver_barre(traits)
        return ((b[0][0], -b[0][1]), (b[1][0], -b[1][1]), b[2]) if b else None

    def _taille_reelle(self, ids, k, nom):
        """Un scan seul dans son espace se recale ; un dessin mêlé à d'autres part d'abord dans le sien."""
        p, ids = self.projet, set(ids)
        els = [e for e in p.elements if e.id in ids]
        # prendre tout le dessin de ces scans, même ce qui dépasse de la vue, s'il n'a pas d'encadré à part
        scans = {e.scan for e in els}
        if len(scans) == 1 and "" not in scans and not any(e.groupe for e in p.elements if e.scan in scans):
            ids |= {e.id for e in p.elements if e.scan in scans and e.cadre == els[0].cadre}
            s = next((s for s in p.scans if s.id in scans), None)
            if s and all(e.id in ids for e in p.elements if e.cadre == s.cadre):  # seul dans son espace : il y reste
                op.recaler(p, s.id, tuple(x * k for x in s.transfo))
                return s.cadre
        return op.donner_taille_reelle(p, ids, k, nom)

    def _finir_calage(self, points):
        scan, methode = self._calage
        if methode[0] == "vue":
            _, vue, ids, metres = methode
            mesure = math.dist(*points)
            if mesure < 1e-6:
                raise ValueError("Les deux points sont confondus.")
            p = self.projet
            v = next(v for _, v in p.toutes_vues() if v.id == vue)
            p.memoriser()
            nom = p.nom_detail(v) or v.titre or "Dessin"
            if v.isolee:  # ne pas entraîner le reste du scan, qui a sa propre vue
                op.donner_taille_reelle(p, ids, metres / mesure, nom)
            else:
                self._taille_reelle(ids, metres / mesure, nom)
            self.feuille.desactiver()
            self.feuille.quoi = vue
            self.selection = None
            self.actualiser()
            v = self.feuille.objet()
            self.montrer_proprietes(v)
            self.statusBar().showMessage(f"Échelle réglée : 1:{rendu.nombre_echelle(v.echelle)}.")
            return
        if methode[0] == "dessin":
            _, ids, metres, nom = methode
            mesure = math.dist(*points)
            if mesure < 1e-6:
                raise ValueError("Les deux points sont confondus.")
            self.projet.memoriser()
            cadre = op.donner_taille_reelle(self.projet, ids, metres / mesure, nom)
            self.montrer_modele(cadre)
            self.selection = None
            self.actualiser()
            self.modele.ajuster()
            self.statusBar().showMessage(f"Dessin à sa vraie taille, dans l'espace « {nom_cadre(cadre)} ».")
            return
        px = [op.monde_vers_pixel(scan, p) for p in points]
        ecart = None
        if methode[0] == "echelle":
            t = op.caler_par_echelle(px[0], px[1], methode[1], px[2:4] or None, origine_monde=points[0])
        else:
            d = dlg.DialogueCoordonnees(self, self.projet, len(px), scan.cadre)
            if not d.ok():
                return
            t, ecart = op.caler_par_points(px, d.valeurs())
        self.projet.memoriser()
        op.recaler(self.projet, scan.id, t)
        n = next(s for s in self.projet.scans if s.id == scan.id)
        self.selection = n
        self.actualiser()
        self.montrer_proprietes(n)
        self.modele.ajuster()
        if ecart is not None:
            self.informer("Calage", [f"Scan calé. Écart maximal sur les points : {ecart:.2f} m."])

    def fin_cheminement(self, points, depart, arrivee):
        self.proteger(self._finir_cheminement, points, depart, arrivee)

    def _finir_cheminement(self, points, depart, arrivee):
        pos = self.projet.reseau.pos
        fixes = {i: pos[k][2] for i, k in ((0, depart), (len(points) - 1, arrivee)) if k}
        d = dlg.DialogueAltitudes(self, len(points), fixes)
        if not d.ok():
            return
        z, nom = d.valeurs()
        scans = [s for s in self.projet.scans if s.cadre == PLAN and s.visible]
        self.projet.memoriser()
        op.ajouter_cheminement(self.projet, points, z, nom, depart, arrivee, scans[0].id if len(scans) == 1 else "")
        self.actualiser()

    # --- planches ---
    def nouvelle_planche(self, cadre):
        dessin = any(e.cadre == cadre for e in self.projet.elements)
        if not self.projet.reseau.pos and not dessin:
            raise ValueError("Il faut d'abord un squelette : importer un relevé, ou le tracer sur un scan.")
        d = dlg.DialoguePlanche(self, "Nouvelle vue d'ensemble",
                                "Squelette fil de fer de toute la cavité. En automatique : A3, à la plus "
                                "grande échelle qui tient dans la feuille.", demander_nom=False)
        az = dlg.nombre_champ(0, 0, 360, 0, "°")
        if cadre == "projection":
            d.form.addRow("Direction du regard", az)
        if d.ok():
            _, f, e = d.valeurs()
            self._ajouter_planche(op.planche_squelette(self.projet, f, e, cadre, az.value()))

    def _ajouter_planche(self, pl):
        self.projet.memoriser()
        self.projet.planches.append(pl)
        self.montrer_planche(pl.id)
        self.actualiser()
        self.montrer_proprietes(pl)

    def detail_depuis_modele(self, zone):
        if self.detail_attente:
            (parent, repere, nom, f, e), self.detail_attente = self.detail_attente, None
            pl = op.planche_detail(self.projet, self.modele.cadre, zone, nom, parent, f, e)
            self._ajouter_planche(replace(pl, vues=(replace(pl.vues[0], repere=repere),)))
            return
        self.creer_detail(op.parent_par_defaut(self.projet, self.modele.cadre, zone), zone, self.modele.cadre)

    def separer_vue(self):
        """Première étape : tracer un rectangle autour du dessin qui doit avoir sa propre vue."""
        v = self.feuille.objet()
        if not isinstance(v, Vue):
            raise ValueError("Cliquer d'abord la vue à séparer.")
        self.activer("zone")
        self.a_separer = v.id
        self.statusBar().showMessage("Tracer un rectangle autour du dessin à isoler. Il peut déborder de la vue.")

    def _isoler(self, vue, ids):
        avant = self.projet._etat()
        n = op.isoler(self.projet, vue, ids)
        apres, self.projet.planches = self.projet.planches, avant[1]["planches"]
        self.projet.memoriser()
        self.projet.planches = apres
        self.feuille.desactiver()
        self.activer("selection")
        self.feuille.quoi = n
        self.actualiser()
        self.montrer_proprietes(self.feuille.objet())
        self.statusBar().showMessage("Ce dessin a sa propre vue : elle se déplace et change d'échelle seule.")

    def isoler_selection(self):
        if not self.feuille.active or not self.feuille.sel:
            raise ValueError("Sélectionner d'abord, dans la vue, ce qu'il faut isoler.")
        self._isoler(self.feuille.active, set(self.feuille.sel))

    def creer_detail(self, parent, zone, cadre=None):
        if self.a_separer:
            v = next(v for _, v in self.projet.toutes_vues() if v.id == parent)
            self.proteger(self._isoler, parent, op.dans_zone(self.projet, v, zone))
            return
        self.proteger(self._creer_detail, parent, zone, cadre)

    def _creer_detail(self, parent, zone, cadre):
        cadre = cadre or next(v.cadre for _, v in self.projet.toutes_vues() if v.id == parent)
        d = dlg.DialoguePlanche(self, "Nouveau détail",
                                f"Zone de {zone[2] - zone[0]:.0f} × {zone[3] - zone[1]:.0f} m. Elle sera dessinée sur "
                                "une nouvelle feuille et repérée sur la vue d'ensemble. Laisser le format en "
                                "automatique et choisir l'échelle donne le plus petit format possible.",
                                f"Zone {len(self.projet.planches) + 1}")
        if parent:
            lettres = self.projet.reperes_details()
            d.proposer_contenu(
                [("Cette zone, agrandie", ("zone",)),
                 ("Une autre zone, que je trace ensuite dans le dessin", ("trace",))]
                + [(nom, ("ids", ids)) for nom, ids in op.dessins(self.projet)]
                + [(f"La vue « {v.titre or p.nom} » de la feuille {i + 1}", ("vue", v.id))
                   for i, p in enumerate(self.projet.planches) for v in p.vues
                   if v.id != parent and v.id not in lettres])
        if d.ok():
            nom, f, e = d.valeurs()
            choix = d.contenu.currentData() if parent else ("zone",)
            if choix[0] == "trace":
                self.montrer_modele(PLAN)
                self.activer("zone")
                self.detail_attente = (parent, tuple(zone), nom or "Détail", f, e)
                self.statusBar().showMessage("Tracer le rectangle de ce que le détail doit montrer. Un autre espace de "
                                             "dessin se choisit dans l'arbre, à gauche.")
                return
            if choix[0] == "ids":
                pl = op.planche_des_elements(self.projet, choix[1], nom or "Détail", f, e)
                self._ajouter_planche(replace(pl, vues=(replace(pl.vues[0], parent=parent, repere=tuple(zone)),)))
                return
            if choix[0] == "vue":
                v = next(v for _, v in self.projet.toutes_vues() if v.id == choix[1])
                self.projet.memoriser()
                pv = next(p for p, x in self.projet.toutes_vues() if x.id == v.id)
                op.remplacer_vue(self.projet, replace(v, parent=parent, repere=tuple(zone), titre=v.titre or pv.nom))
                self.activer("selection")
                self.actualiser()
                self.statusBar().showMessage("Zone repérée. Double-clic sur le bord du repère : ouvrir le détail.")
                return
            self._ajouter_planche(op.planche_detail(self.projet, cadre, zone, nom or "Détail", parent, f, e))

    def deplacer_planche(self, sens):
        ps = self.projet.planches
        i = next((i for i, p in enumerate(ps) if p.id == self.feuille.id), None)
        if i is None or self.canevas() is not self.feuille:
            raise ValueError("Ouvrir d'abord la planche à déplacer.")
        j = i + sens
        if 0 <= j < len(ps):
            self.projet.memoriser()
            self.projet.planches[i], self.projet.planches[j] = ps[j], ps[i]
            self.actualiser()

    def exporter_pdf(self, chemin=""):
        if not self.projet.planches:
            raise ValueError("Créer d'abord une planche (menu Planches).")
        chemin = chemin or QFileDialog.getSaveFileName(self, "Exporter le PDF", self.projet.infos.titre + ".pdf",
                                                       "PDF (*.pdf)")[0]
        if chemin:
            rendu.exporter_pdf(self.projet, chemin if chemin.lower().endswith(".pdf") else chemin + ".pdf")
            self.statusBar().showMessage(f"PDF exporté : {chemin}")


def autotest() -> int:
    """Contrôle de l'exécutable fabriqué : dessin, sauvegarde et PDF."""
    import tempfile

    from ..modele import Releve, Visee
    f = Fenetre()
    f.projet.ajouter_releve(Releve("test", (Visee("0", "1", 10, 45, -10), Visee("1", "2", 8, 90, 0))))
    f.projet.planches.append(op.planche_squelette(f.projet))
    f.projet.planches.append(op.planche_detail(f.projet, PLAN, (0, 0, 10, 10), "Détail",
                                               f.projet.planches[0].vues[0].id))
    f.actualiser()
    f.grab()
    import numpy as np

    from .. import vectoriser
    im = np.full((300, 400), 255, np.uint8)
    im[100:103, 50:350] = im[150:153, 50:350] = 0
    if len(vectoriser.analyser(im).traits) != 2:
        return 2
    from .. import texte
    img = QImage(500, 200, QImage.Format_RGB32)
    img.fill(Qt.white)
    qp = QPainter(img)
    qp.setRenderHint(QPainter.Antialiasing)
    rendu.Peintre(qp).texte(150, 120, "P10", 40)
    qp.end()
    if [m.texte for m in texte.lire(vectoriser.pixels_depuis_qimage(img)[1], 6)] != ["P10"]:
        return 3
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        f.projet.enregistrer(os.path.join(d, "t.speleo"))
        Projet.ouvrir(os.path.join(d, "t.speleo"))
        pdf = os.path.join(d, "t.pdf")
        rendu.exporter_pdf(f.projet, pdf)
        os.replace(pdf, pdf + "2")  # échoue sous Windows si l'export garde le fichier ouvert
        pdf += "2"
        with open(pdf, "rb") as x:
            if not pdfvec.lire(x.read(), 0).traits:
                return 4
        from PySide6.QtPdf import QPdfDocument
        doc = QPdfDocument()
        bon = doc.load(pdf) == QPdfDocument.Error.None_ and doc.pageCount() == 2
        doc.close()
    return 0 if bon else 1


def _autotest_journalise(journal: str):
    """Sans console, une erreur ouvrirait une boîte de dialogue et bloquerait
    le contrôle : tout part dans un journal, et un blocage y laisse sa trace."""
    import faulthandler
    with open(journal, "w", encoding="utf-8", buffering=1) as f:
        faulthandler.dump_traceback_later(60, exit=True, file=f)
        code = 1
        try:
            app = QApplication(sys.argv)
            f.write(f"affichage : {app.platformName()}\n")
            code = autotest()
            f.write(f"résultat : {code}\n")
        except BaseException:
            f.write(traceback.format_exc())
        faulthandler.cancel_dump_traceback_later()
    os._exit(code)


def _essai_maj(adresse: str):
    """Contrôle en conditions réelles : se met à jour depuis `adresse`, puis
    relance la nouvelle version, qui écrit relance.log."""
    import faulthandler
    exe = maj.executable()
    with open("maj.log", "w", encoding="utf-8", buffering=1) as f:
        faulthandler.dump_traceback_later(90, exit=True, file=f)
        from PySide6.QtNetwork import QSslSocket
        app = QApplication(sys.argv)
        f.write(f"https : {QSslSocket.supportsSsl()}\n")
        m = maj.MiseAJour(adresse=adresse)

        def fin(code, s):
            f.write(s + "\n")
            app.exit(code)

        def installer(chemin):
            try:
                maj.remplacer(exe, chemin)
                maj.relancer(exe, ["--autotest", "relance.log"])
                fin(0, "remplacé")
            except Exception:
                fin(1, traceback.format_exc())
        m.echec.connect(lambda s: fin(1, s))
        m.a_jour.connect(lambda: fin(1, "aucune version plus récente"))
        m.disponible.connect(lambda a: m.telecharger(a, exe + ".nouveau"))
        m.pret.connect(installer)
        m.verifier()
        code = app.exec()
        faulthandler.cancel_dump_traceback_later()
    sys.exit(code)


def main():
    if "--essai-maj" in sys.argv:
        _essai_maj(sys.argv[sys.argv.index("--essai-maj") + 1])
    if "--autotest" in sys.argv:
        _autotest_journalise(sys.argv[sys.argv.index("--autotest") + 1])
    app = QApplication(sys.argv)
    app.setApplicationName("SpéléoTopo")
    f = Fenetre()
    sys.excepthook = lambda *e: f.erreur_inattendue("".join(traceback.format_exception(*e)))
    f.show()
    if maj.executable():
        QTimer.singleShot(8000, lambda: maj.nettoyer(maj.executable()))
        QTimer.singleShot(2500, f.chercher_maj)
    if len(sys.argv) > 1 and sys.argv[1].endswith(".speleo"):
        f.proteger(f.ouvrir, sys.argv[1])
    sys.exit(app.exec())
