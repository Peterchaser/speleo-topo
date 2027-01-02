"""Boîtes de dialogue."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QHeaderView, QLabel, QLineEdit, QPlainTextEdit, QTableWidget, QTableWidgetItem, QVBoxLayout)

from .. import reseau
from ..modele import Projet, Visee, cle
from ..rendu import ECHELLES, FORMATS, nombre


class Dialogue(QDialog):
    def __init__(self, parent, titre, explication=""):
        super().__init__(parent)
        self.setWindowTitle(titre)
        self.v = QVBoxLayout(self)
        if explication:
            l = QLabel(explication)
            l.setWordWrap(True)
            self.v.addWidget(l)
        self.form = QFormLayout()
        self.v.addLayout(self.form)
        self.boutons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.boutons.button(QDialogButtonBox.Cancel).setText("Annuler")
        self.boutons.accepted.connect(self.accept)
        self.boutons.rejected.connect(self.reject)

    def ok(self) -> bool:
        self.v.addWidget(self.boutons)
        return self.exec() == QDialog.Accepted


def nombre_champ(valeur=0.0, mini=-1e7, maxi=1e7, dec=2, suffixe=""):
    s = QDoubleSpinBox()
    s.setRange(mini, maxi)
    s.setDecimals(dec)
    s.setValue(valeur)
    s.setSuffix(suffixe)
    return s


def liste_stations(projet: Projet, releve: str) -> list[str]:
    r = next((r for r in projet.releves if r.nom == releve), None)
    return list(dict.fromkeys(s for v in (r.visees if r else ()) if v.a for s in (v.de, v.a)))


class _Saisie(QPlainTextEdit):
    def __init__(self, dialogue, texte):
        super().__init__(texte)
        self.dialogue = dialogue

    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key_Return, Qt.Key_Enter) and not ev.modifiers() & Qt.ShiftModifier:
            self.dialogue.accept()
        else:
            super().keyPressEvent(ev)


class DialogueTexte(Dialogue):
    """Entrée valide ; Maj + Entrée passe à la ligne."""

    def __init__(self, parent, defaut=""):
        super().__init__(parent, "Texte", "Entrée : valider. Maj + Entrée : aller à la ligne.")
        self.saisie = _Saisie(self, defaut)
        self.saisie.selectAll()
        self.v.addWidget(self.saisie)
        self.resize(420, 190)
        self.saisie.setFocus()

    def texte(self):
        return self.saisie.toPlainText().strip()


class DialogueRaccord(Dialogue):
    """Choisir la station commune à deux relevés."""

    def __init__(self, parent, projet: Projet, nouveau=""):
        super().__init__(parent, "Raccorder deux relevés",
                         "Choisir la station physique commune. Le deuxième relevé et son dessin viendront "
                         "s'y placer. Un second raccord entre les mêmes relevés ferme une boucle.")
        self.projet = projet
        noms = [r.nom for r in projet.releves]
        self.r1, self.s1, self.r2, self.s2 = QComboBox(), QComboBox(), QComboBox(), QComboBox()
        for r, s in ((self.r1, self.s1), (self.r2, self.s2)):
            r.addItems(noms)
            s.setEditable(True)
            s.setInsertPolicy(QComboBox.NoInsert)
            r.currentTextChanged.connect(lambda n, s=s: (s.clear(), s.addItems(liste_stations(projet, n))))
        self.r2.setCurrentText(nouveau or noms[-1])
        for r, s in ((self.r1, self.s1), (self.r2, self.s2)):
            s.clear()
            s.addItems(liste_stations(projet, r.currentText()))
        self.form.addRow("Relevé existant", self.r1)
        self.form.addRow("Station", self.s1)
        self.form.addRow("Relevé à raccorder", self.r2)
        self.form.addRow("Station", self.s2)

    def valeurs(self):
        a, b = cle(self.r1.currentText(), self.s1.currentText()), cle(self.r2.currentText(), self.s2.currentText())
        connues = self.projet.reseau.pos
        if a not in connues or b not in connues:
            raise ValueError("Cette station n'existe pas dans le relevé choisi.")
        if a == b:
            raise ValueError("C'est deux fois la même station.")
        return a, b


class DialoguePlanche(Dialogue):
    """Format et échelle d'une nouvelle feuille."""

    def __init__(self, parent, titre, explication, nom="", demander_nom=True):
        super().__init__(parent, titre, explication)
        self.nom = QLineEdit(nom)
        if demander_nom:
            self.form.addRow("Nom de la zone", self.nom)
        self.format = QComboBox()
        self.format.addItems(["Automatique"] + list(FORMATS))
        self.echelle = QComboBox()
        self.echelle.setEditable(True)
        self.echelle.addItems(["Automatique"] + [f"1:{nombre(e)}" for e in ECHELLES])
        self.form.addRow("Format", self.format)
        self.form.addRow("Échelle", self.echelle)

    def proposer_contenu(self, choix):
        """`choix` : [(libellé, valeur)]. Un détail peut montrer un autre dessin que celui où il est repéré."""
        self.contenu = QComboBox()
        for nom, v in choix:
            self.contenu.addItem(nom, v)
        self.contenu.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.contenu.setMinimumContentsLength(48)
        self.form.insertRow(0, "Montrer", self.contenu)

        def adapter(_=0):
            libre = (self.contenu.currentData() or ("",))[0] != "vue"
            for w in (self.nom, self.format, self.echelle):
                w.setEnabled(libre)
        self.contenu.currentIndexChanged.connect(adapter)
        adapter()

    def valeurs(self):
        f = self.format.currentText()
        return self.nom.text().strip(), None if f == "Automatique" else f, lire_echelle(self.echelle.currentText())


class DialogueListe(Dialogue):
    """Un choix dans une liste, avec un nom facultatif."""

    def __init__(self, parent, titre, explication, choix, etiquette="Dessin"):
        super().__init__(parent, titre, explication)
        self.liste = QComboBox()
        for nom, v in choix:
            self.liste.addItem(nom, v)
        self.liste.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.liste.setMinimumContentsLength(48)
        self.form.addRow(etiquette, self.liste)

    def valeur(self):
        return self.liste.currentData()


def lire_echelle(s: str):
    s = s.replace(" ", "").replace("\u202f", "")
    if not s or s.lower().startswith("auto"):
        return None
    try:
        e = float(s.split(":")[-1].replace(",", "."))
    except ValueError as x:
        raise ValueError("Échelle non comprise. Exemple : 1:200") from x
    if not 1 <= e <= 1e6:
        raise ValueError("Échelle hors limites.")
    return e


def _tableau(lignes, entetes):
    t = QTableWidget(len(lignes), len(entetes))
    t.setHorizontalHeaderLabels(entetes)
    for i, l in enumerate(lignes):
        for j, x in enumerate(l):
            t.setItem(i, j, QTableWidgetItem(str(x)))
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    return t


class DialogueAltitudes(Dialogue):
    """Altitudes lues sur le scan, pour donner du relief au squelette tracé."""

    def __init__(self, parent, n, fixes):
        super().__init__(parent, "Altitudes du cheminement",
                         "Saisir les altitudes inscrites sur le plan (en mètres ; négatif pour une profondeur). "
                         "Les cases vides sont interpolées. Sans altitude, le cheminement reste horizontal.")
        self.t = _tableau([(i, f"{fixes[i]:.1f}" if i in fixes else "") for i in range(n)],
                          ["Point", "Altitude (m)"])
        for i in range(n):
            self.t.item(i, 0).setFlags(Qt.ItemIsEnabled)
            if i in fixes:
                self.t.item(i, 1).setFlags(Qt.ItemIsEnabled)
        self.nom = QLineEdit()
        self.nom.setPlaceholderText("automatique")
        self.form.addRow("Nom du relevé", self.nom)
        self.v.addWidget(self.t)
        self.resize(420, 480)

    def valeurs(self):
        z = {}
        for i in range(self.t.rowCount()):
            s = self.t.item(i, 1).text().strip().replace(",", ".").replace("−", "-")
            if s:
                try:
                    z[i] = float(s)
                except ValueError as e:
                    raise ValueError(f"Altitude non comprise au point {i} : « {s} ».") from e
        return z, self.nom.text().strip()


class DialogueCoordonnees(Dialogue):
    """Position réelle de chaque point cliqué : coordonnées, ou nom de station."""

    def __init__(self, parent, projet, n, cadre):
        super().__init__(parent, "Position réelle des points",
                         "Pour chaque point, saisir soit ses coordonnées (par exemple celles de la grille du "
                         "plan), soit le nom complet d'une station (« relevé:station »).")
        self.projet, self.cadre = projet, cadre
        self.t = _tableau([(i + 1, "", "", "") for i in range(n)],
                          ["Point", "X (est)" if cadre == "plan" else "X", "Y (nord)" if cadre == "plan" else "Z",
                           "ou station"])
        self.v.addWidget(self.t)
        self.resize(520, 300)

    def valeurs(self):
        r = []
        for i in range(self.t.rowCount()):
            x, y, s = (self.t.item(i, j).text().strip() for j in (1, 2, 3))
            if s:
                p = self.projet.position(s, self.cadre)
                if p is None:
                    raise ValueError(f"Station inconnue : {s}")
                r.append(p)
            else:
                try:
                    r.append((float(x.replace(",", ".")), float(y.replace(",", "."))))
                except ValueError as e:
                    raise ValueError(f"Coordonnées incomplètes au point {i + 1}.") from e
        return r


class DialogueReleve(Dialogue):
    """Tableau des visées d'un relevé."""
    ENTETES = ["De", "À", "Longueur", "Azimut", "Pente", "Extension", "Surface", "Doublon"]

    def __init__(self, parent, releve):
        super().__init__(parent, f"Relevé {releve.nom}",
                         "« À » vide : visée rayonnante. Extension : 1 vers la droite, -1 vers la gauche, "
                         "0 vertical (coupe développée).")
        self.releve = releve
        self.date, self.equipe = QLineEdit(releve.date), QLineEdit(releve.equipe)
        self.decl = nombre_champ(releve.declinaison, -180, 180, 2, "°")
        self.form.addRow("Date", self.date)
        self.form.addRow("Équipe", self.equipe)
        self.form.addRow("Déclinaison", self.decl)
        self.t = _tableau([(v.de, v.a, f"{v.longueur:.2f}", f"{v.azimut:.1f}", f"{v.pente:.1f}", f"{v.extension:g}",
                            "oui" if v.surface else "", "oui" if v.doublon else "") for v in releve.visees]
                          + [("",) * 8] * 20, self.ENTETES)
        self.v.addWidget(self.t)
        self.resize(820, 600)

    def valeurs(self):
        from dataclasses import replace
        vs = []
        for i in range(self.t.rowCount()):
            c = [(self.t.item(i, j).text().strip() if self.t.item(i, j) else "") for j in range(8)]
            if not any(c):
                continue
            try:
                n = [float(x.replace(",", ".")) for x in c[2:5]]
                ext = float(c[5].replace(",", ".")) if c[5] else 1.0
            except ValueError as e:
                raise ValueError(f"Ligne {i + 1} : longueur, azimut ou pente illisible.") from e
            if not c[0] or n[0] < 0 or not -90 <= n[2] <= 90:
                raise ValueError(f"Ligne {i + 1} : station manquante, longueur négative ou pente hors de ±90°.")
            ancienne = self.releve.visees[i].commentaire if i < len(self.releve.visees) else ""
            oui = lambda s: s.lower() in ("oui", "o", "x", "1")
            vs.append(Visee(c[0], c[1], *n, ext, oui(c[6]), oui(c[7]), ancienne))
        return replace(self.releve, visees=tuple(vs), date=self.date.text(), equipe=self.equipe.text(),
                       declinaison=self.decl.value())


class DialogueEchelleScan(Dialogue):
    def __init__(self, parent):
        super().__init__(parent, "Caler par la barre d'échelle",
                         "On cliquera les deux bouts de la barre d'échelle, puis, si demandé, le pied et la "
                         "pointe de la flèche du nord.")
        self.lon = nombre_champ(50, .1, 1e5, 1, " m")
        self.nord = QCheckBox("Le nord n'est pas vers le haut de l'image (ou le scan est penché)")
        self.form.addRow("Longueur de la barre", self.lon)
        self.form.addRow(self.nord)


def resume_boucles(r: reseau.Reseau) -> str:
    if not r.boucles:
        return "Aucune boucle."
    pire = max(r.boucles, key=lambda b: b.erreur)
    return (f"{len(r.boucles)} boucle(s) compensée(s). La plus imprécise : {pire.ecart:.2f} m d'écart sur "
            f"{pire.longueur:.0f} m ({pire.erreur:.1f} %).")
