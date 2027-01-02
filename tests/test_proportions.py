"""Textes et symboles gardent leurs proportions partout ; outil gardé par double-clic."""
import json
import zipfile
from dataclasses import replace

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest

from speleotopo import operations as op
from speleotopo import rendu
from speleotopo.modele import PLAN, Planche, Projet, nouvel_id
from test_edition import el
from test_interface import clic, f  # noqa: F401


def grotte(k=1.0):
    return [el("ligne", [(0, 0), (80 * k, 0)]), el("ligne", [(0, 5 * k), (80 * k, 5 * k)]),
            el("texte", [(10 * k, 7 * k)], texte="pseudo-siphon"), el("texte", [(40 * k, 7 * k)], texte="P10"),
            el("texte", [(0, -4 * k), (70 * k, -6 * k)], texte="rivière des Rêves", lisse=True),
            el("fleche", [(60 * k, 5 * k), (62 * k, 9 * k)], texte="siphon"),
            el("point", [(20 * k, 2 * k)], type="bloc"),
            el("aire", [(25 * k, 0), (40 * k, 0), (40 * k, 5 * k), (25 * k, 5 * k)], type="blocs", ferme=True)]


def ecrits(projet, v):
    """[(texte, hauteur en mm)] réellement dessinés dans une vue."""
    res = []

    class Espion(rendu.Peintre):
        def texte(self, x, y, s, h=2.5, *a, **k):
            res.append((s, h))
            return super().texte(x, y, s, h, *a, **k)
    im = QImage(50, 50, QImage.Format_RGB32)
    q = QPainter(im)
    rendu.dessiner_contenu(Espion(q), projet, v, rendu.repere_vue(v), rendu.rect_vue(v), rendu.Cache(), True)
    q.end()
    return res


def planche(p, echelle=None):
    pl = Planche(nouvel_id(), "x", "A3", True)
    p.planches = [replace(pl, vues=(op.vue_des_elements(p, [e.id for e in p.elements], pl, echelle=echelle),))]
    return p.planches[0].vues[0]


@pytest.mark.parametrize("echelle", [100.0, 500.0, 2000.0])
def test_meme_proportion_a_toutes_les_echelles(app, echelle):
    p = Projet()
    p.elements = grotte()
    v = planche(p, echelle)
    t = dict(ecrits(p, v))
    assert t["pseudo-siphon"] * echelle / 1000 == pytest.approx(.48)  # en mètres : comme au 1:200
    assert t["P10"] == t["siphon"] == t["r"]


def test_regler_l_echelle_ne_change_pas_l_aspect(app):
    """Cas signalé : textes énormes après « Régler l'échelle avec la barre du plan »."""
    p = Projet()
    p.elements = grotte()
    v = planche(p)
    avant = ecrits(p, v)
    cadre = op.donner_taille_reelle(p, [e.id for e in p.elements], 23.0, "Angel")
    w = p.planches[0].vues[0]
    assert w.echelle == pytest.approx(v.echelle * 23)
    apres = ecrits(p, w)
    assert [s for s, _ in apres] == [s for s, _ in avant]
    assert [h for _, h in apres] == pytest.approx([h for _, h in avant])
    assert p.echelle_dessin(cadre) == pytest.approx(4600)  # les prochains textes auront la même taille


def test_projet_deja_abime_se_repare_a_l_ouverture(app, tmp_path):
    p = Projet()
    p.elements = grotte(20)
    p.elements = [replace(e, taille=20.0) if e.genre != "ligne" else e for e in p.elements]  # fait par la 0.8
    c = tmp_path / "a.speleo"
    p.enregistrer(str(c))
    with zipfile.ZipFile(c) as z:
        d = json.loads(z.read("projet.json"))
    del d["echelles"]
    with zipfile.ZipFile(c, "w") as z:
        z.writestr("projet.json", json.dumps(d))
    q = Projet.ouvrir(str(c))
    assert q.echelle_dessin(PLAN) == 4000
    v = planche(q)
    assert max(h for _, h in ecrits(q, v)) < 3
    q.enregistrer(str(c))
    assert Projet.ouvrir(str(c)).echelles == q.echelles


def test_remplissage_reste_visible_quand_c_est_petit(app):
    p = Projet()
    p.elements = [el("aire", [(0, 0), (900, 0), (900, 600), (0, 600)], type="sable", ferme=True)]
    im = QImage(900, 600, QImage.Format_RGB32)
    im.fill(Qt.white)
    q = QPainter(im)
    q.scale(3, 3)
    v = planche(p, 3000.0)
    rendu.dessiner_contenu(rendu.Peintre(q), p, v, rendu.Repere((450, 300), 3000, (150, 100)), QRectF(0, 0, 300, 200),
                           rendu.Cache())
    q.end()
    assert sum(im.pixelColor(x, y).lightness() < 250 for x in range(0, 900, 5) for y in range(0, 600, 5)) > 100


def test_nouveaux_textes_a_la_taille_du_dessin(f):  # noqa: F811
    p = f.projet
    p.elements += grotte()
    cadre = op.donner_taille_reelle(p, [e.id for e in p.elements], 10.0, "Angel")
    f.actualiser()
    f.montrer_modele(cadre)
    assert f.ech.currentData() == pytest.approx(2000)
    f.demander_texte = lambda *a: "P7"
    f.activer("texte")
    clic(f.modele, f.modele.pixel((300, 90)))
    e = p.elements[-1]
    assert rendu.hauteur_monde(e) == pytest.approx(4.8)
    avant = p.elements[2]
    f.modele.choisir_echelle(500.0)
    assert p.elements[2] == avant
    f.montrer_modele(PLAN)
    assert f.ech.currentData() == 200


def bouton(f, outil):  # noqa: F811
    from PySide6.QtWidgets import QToolBar
    return f.findChild(QToolBar, "outils").widgetForAction(f.boutons[outil])


def test_double_clic_garde_l_outil(f):  # noqa: F811
    f.projet.elements += grotte()
    f.modele.ajuster()
    f.demander_texte = lambda *a: "P9"
    m, b = f.modele, bouton(f, "texte")
    QTest.mouseClick(b, Qt.LeftButton)  # un clic : une seule fois
    clic(m, m.pixel((30, 12)))
    assert m.outil == "selection" and len(f.projet.elements) == 9
    QTest.mouseClick(b, Qt.LeftButton)
    QTest.mouseDClick(b, Qt.LeftButton)
    QTest.mouseRelease(b, Qt.LeftButton)  # comme une vraie souris
    assert f.garder
    for x in (10, 30, 50):
        clic(m, m.pixel((x, 14)))
        assert m.outil == "texte"
    assert len(f.projet.elements) == 12 and f.boutons["texte"].isChecked()
    QTest.keyClick(m, Qt.Key_Escape)
    assert m.outil == "selection" and not f.garder
    QTest.mouseClick(b, Qt.LeftButton)
    clic(m, m.pixel((30, 16)))
    assert m.outil == "selection"


def test_double_clic_garde_l_outil_sur_une_planche(f):  # noqa: F811
    f._ajouter_planche(Planche(nouvel_id(), "x", "A3", True))
    f.demander_texte = lambda *a: "note"
    b = bouton(f, "texte")
    QTest.mouseClick(b, Qt.LeftButton)
    QTest.mouseDClick(b, Qt.LeftButton)
    for x in (60, 120, 180):
        clic(f.feuille, f.feuille.ecran((x, 80)))
    assert len(f.projet.planches[0].annotations) == 3 and f.feuille.outil == "texte"
