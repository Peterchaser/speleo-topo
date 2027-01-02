"""Mise à jour : lit version.json dans la dernière version publiée, télécharge
l'exécutable, vérifie son empreinte, prend la place de l'ancien et relance."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys

from PySide6.QtCore import QCoreApplication, QObject, QUrl, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from . import __version__

DEPOT = "https://github.com/Peterchaser/speleo-topo/releases"
ADRESSE = DEPOT + "/download/derniere-version/"
TAILLE_MAX = 600_000_000


def numero(v: str) -> tuple:
    return tuple(int(x) for x in v.split("."))


def lire_annonce(donnees: bytes) -> dict:
    """Contrôle tout ce qui vient du réseau ; ValueError si ce n'est pas conforme."""
    try:
        d = json.loads(donnees)
        a = {"version": str(d["version"]), "fichier": str(d["fichier"]), "taille": int(d["taille"]),
             "sha256": str(d["sha256"]), "nouveautes": str(d.get("nouveautes", ""))[:2000]}
    except (KeyError, TypeError, ValueError) as e:
        raise ValueError("Annonce de mise à jour illisible.") from e
    if (not re.fullmatch(r"\d{1,4}(\.\d{1,4}){1,3}", a["version"]) or not re.fullmatch(r"[\w.-]+\.exe", a["fichier"])
            or not re.fullmatch(r"[0-9a-f]{64}", a["sha256"]) or not 0 < a["taille"] <= TAILLE_MAX):
        raise ValueError("Annonce de mise à jour non conforme.")
    return a


def executable() -> str:
    """Chemin du .exe en cours, vide si le logiciel tourne depuis son code."""
    return sys.executable if getattr(sys, "frozen", False) else ""


_RANGS = ("", *map(str, range(2, 21)))


def nettoyer(exe: str):
    """Efface les anciennes versions laissées par les mises à jour précédentes."""
    for f in [exe + ".nouveau", *(f"{exe}.ancien{n}" for n in _RANGS)]:
        try:
            os.unlink(f)
        except OSError:
            pass  # absent, ou encore en cours de fermeture : ce sera pour la prochaine fois


def remplacer(exe: str, nouveau: str):
    """Windows interdit d'écraser un programme ouvert, mais permet de le renommer."""
    for n in _RANGS:  # un .ancien peut être encore ouvert (autre fenêtre, antivirus) : on prend le nom suivant
        ancien = f"{exe}.ancien{n}"
        try:
            if os.path.exists(ancien):
                os.unlink(ancien)
            break
        except OSError:
            continue
    else:
        raise OSError("D'anciennes versions de SpéléoTopo sont encore ouvertes. Ferme toutes ses fenêtres, ou "
                      "redémarre l'ordinateur, puis recommence.")
    os.rename(exe, ancien)
    try:
        os.rename(nouveau, exe)
    except OSError:
        os.rename(ancien, exe)  # on remet tout en place
        raise


def relancer(exe: str, args=()):
    # sans cette variable, le nouveau programme réutiliserait les fichiers temporaires de l'ancien
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    subprocess.Popen([exe, *args], env=env, close_fds=True, cwd=os.path.dirname(exe) or None)


def _gestionnaire() -> QNetworkAccessManager:
    """Un seul, attaché à l'application : détruit avec une requête encore en
    cours de fermeture, Qt ferait planter le logiciel."""
    app = QCoreApplication.instance()
    g = app.findChild(QNetworkAccessManager, "maj")
    if g is None:
        g = QNetworkAccessManager(app)
        g.setObjectName("maj")
    return g


class MiseAJour(QObject):
    disponible = Signal(dict)
    a_jour = Signal()
    echec = Signal(str)
    progression = Signal(int, int)
    pret = Signal(str)  # chemin du fichier téléchargé et vérifié

    def __init__(self, parent=None, adresse=ADRESSE):
        super().__init__(parent)
        self.adresse = adresse
        self.reseau = _gestionnaire()
        self.reponse = self.fichier = None
        self.annule = False

    def _demander(self, nom, delai):
        q = QNetworkRequest(QUrl(self.adresse + nom))
        q.setAttribute(QNetworkRequest.RedirectPolicyAttribute, QNetworkRequest.NoLessSafeRedirectPolicy)
        q.setAttribute(QNetworkRequest.CacheLoadControlAttribute, QNetworkRequest.AlwaysNetwork)
        q.setHeader(QNetworkRequest.UserAgentHeader, "SpeleoTopo")
        q.setTransferTimeout(delai)
        return self.reseau.get(q)

    # Les réponses sont reliées à des méthodes de cet objet, pas à des fonctions
    # locales : PySide peut confondre deux fonctions locales successives.
    def verifier(self):
        self.reponse = self._demander("version.json", 15000)
        self.reponse.finished.connect(self._annonce_recue)

    @Slot()
    def _annonce_recue(self):
        r, self.reponse = self.reponse, None
        r.deleteLater()
        if r.error() != QNetworkReply.NoError:
            self.echec.emit("Impossible de vérifier les mises à jour. Es-tu connecté à Internet ?")
            return
        try:
            a = lire_annonce(bytes(r.readAll()))
        except ValueError as e:
            self.echec.emit(str(e))
            return
        if numero(a["version"]) > numero(__version__):
            self.disponible.emit(a)
        else:
            self.a_jour.emit()

    def telecharger(self, annonce: dict, cible: str):
        """Écrit dans `cible` ; elle n'est gardée que si l'empreinte est exacte."""
        try:
            self.fichier = open(cible, "wb")
        except OSError:
            self.echec.emit("Impossible d'écrire dans le dossier du logiciel.")
            return
        self.annonce, self.cible = annonce, cible
        self.empreinte, self.recu, self.erreur, self.annule = hashlib.sha256(), 0, "", False
        self.reponse = self._demander(annonce["fichier"], 60000)
        self.reponse.readyRead.connect(self._lire)
        self.reponse.finished.connect(self._telechargement_fini)

    @Slot()
    def _lire(self):
        r = self.reponse
        if r is None or self.erreur or r.attribute(QNetworkRequest.HttpStatusCodeAttribute) != 200:
            return
        d = bytes(r.readAll())
        if not d:
            return
        self.recu += len(d)
        self.empreinte.update(d)
        try:
            if self.recu > self.annonce["taille"]:
                raise OSError
            self.fichier.write(d)
        except OSError:
            self.erreur = "Le téléchargement a échoué (disque plein ou fichier inattendu)."
            r.abort()
            return
        self.progression.emit(self.recu, self.annonce["taille"])

    @Slot()
    def _telechargement_fini(self):
        self._lire()
        r, self.reponse = self.reponse, None
        if r is None:
            return  # interruption déjà traitée
        r.deleteLater()
        self.fichier.close()
        probleme = self.erreur
        if not probleme and r.error() != QNetworkReply.NoError:
            probleme = "Le téléchargement a été interrompu."
        if not probleme and (self.recu != self.annonce["taille"]
                             or self.empreinte.hexdigest() != self.annonce["sha256"]):
            probleme = "Le fichier reçu est incomplet ou abîmé. Rien n'a été changé."
        if not probleme:
            self.pret.emit(self.cible)
            return
        os.unlink(self.cible)
        if not self.annule:
            self.echec.emit(probleme)

    def annuler(self):
        self.annule = True
        if self.reponse:
            self.reponse.abort()
