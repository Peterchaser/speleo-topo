"""Texte le long d'une courbe, touche Entrée, légende automatique, remplissage Blocs."""
import json
import math
import zipfile
from dataclasses import replace

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest

from speleotopo import operations as op
from speleotopo import rendu
from speleotopo.modele import PLAN, Planche, Projet, nouvel_id
from speleotopo.symboles import AIRES, LIGNES
from speleotopo.ui import dialogues as dlg
from test_edition import double, el
from test_interface import clic, f, glisser  # noqa: F401

ARC = [(-20 + i * 4, 6 * math.sin(i / 3)) for i in range(11)]


# --- lettres réparties ---
def test_repartition_egale_d_un_bout_a_l_autre(app):
    l = rendu.lettres_sur_courbe([(0, 0), (100, 0)], False, "rivière des Rêves", 2.4)
    assert "".join(c for c, *_ in l) == "rivière des Rêves"
    assert l[0][1] - l[0][4] / 2 == pytest.approx(0) and l[-1][1] + l[-1][4] / 2 == pytest.approx(100)
    jeux = [b[1] - b[4] / 2 - a[1] - a[4] / 2 for a, b in zip(l, l[1:])]
    assert max(jeux) - min(jeux) < 1e-6 and jeux[0] > 2  # même blanc partout


def test_lettres_sur_la_courbe_et_tangentes(app):
    r = 50
    cercle = [(r * math.cos(t), -r * math.sin(t)) for t in [math.pi * (1 - i / 40) for i in range(41)]]
    for c, x, y, a, _ in rendu.lettres_sur_courbe(cercle, True, "GALERIE BELLA ARTES", 3):
        assert math.hypot(x, y) == pytest.approx(r, abs=.1)
        attendu = math.degrees(math.atan2(x, -y))  # tangente au cercle, en haut : 0°
        assert abs(a - attendu) < 1.5


def test_sens_de_lecture_et_cas_limites(app):
    ligne = [(0, 0), (60, 10)]
    a, b = (rendu.lettres_sur_courbe(l, False, "Siphon", 3) for l in (ligne, ligne[::-1]))
    assert [round(x[1], 6) for x in a] == [round(x[1], 6) for x in b] and a[0][1] < a[-1][1]
    n = rendu.lettres_sur_courbe(ligne, False, "Siphon", 3, inverse=True)
    assert n[0][1] > n[-1][1] and abs(abs(n[0][3]) - 170) < 2
    serre = rendu.lettres_sur_courbe(ligne, False, "Siphon", 3, serre=True)
    assert serre[-1][1] - serre[0][1] < .4 * (a[-1][1] - a[0][1])
    milieu = (serre[0][1] + serre[-1][1]) / 2
    assert abs(milieu - 30) < 1.5  # centré
    assert rendu.lettres_sur_courbe([(0, 0), (0, 0)], False, "x", 3) == []
    assert len(rendu.lettres_sur_courbe(ligne, False, "A", 3)) == 1


def test_outil_texte_sur_courbe(f):  # noqa: F811
    f.projet.elements += [el("ligne", [(-25, -8), (25, 10)])]
    f.modele.ajuster()
    f.demander_texte = lambda *a: "rivière des Rêves"
    m, p = f.modele, f.projet
    f.activer("courbe")
    for q in ARC[::2]:
        clic(m, m.pixel(q))
    clic(m, m.pixel(ARC[-1]), Qt.RightButton)
    e = p.elements[-1]
    assert e.genre == "texte" and len(e.points) == 6 and f.selection.id == e.id and m.outil == "selection"
    # la courbe se modifie par ses points ; le texte reste entier
    x, y = e.points[2]
    a = m.pixel((x, y))
    glisser(m, [a, a + (m.pixel((x, y + 4)) - a) * .5, m.pixel((x, y + 4))])
    assert abs(p.elements[-1].points[2][1] - y - 4) < .3 and p.elements[-1].texte == "rivière des Rêves"
    # un clic sur une lettre le reprend, un double-clic le modifie
    clic(m, m.pixel((-24, 20)))
    assert f.selection is None
    h = 2.4 * e.taille * m.echelle / 1000
    c, lx, ly, _, _ = rendu.lettres_sur_courbe([(u, -v) for u, v in p.elements[-1].points], True, e.texte, h)[3]
    double(m, m.pixel((lx, -ly + h / 2)))
    assert m.editeur
    QTest.keyClicks(m.editeur, "Via Lactea")
    QTest.keyClick(m.editeur, Qt.Key_Return)
    assert p.elements[-1].texte == "Via Lactea"
    m.grab()


def test_texte_sur_une_ligne_existante_puis_pdf(f, tmp_path):  # noqa: F811
    p = f.projet
    p.elements += [el("ligne", ARC, type="trait", lisse=True)]
    f.actualiser()
    f.modele.ajuster()
    f.modele.choisir({p.elements[0].id})
    f.demander_texte = lambda *a: ""
    f.modele.texte_sur_ligne()
    assert p.elements[0].genre == "ligne"  # annulé : la ligne reste
    f.demander_texte = lambda *a: "Galerie"
    f.modele.texte_sur_ligne()
    e, = p.elements
    assert e.genre == "texte" and e.points == tuple(ARC)
    g = op.transformer(replace(e, hauteur=1.0), complex(2), 0j)
    assert g.hauteur == 2 and g.points[0] == (-40, 0)
    b = op.boite([e], 200)
    assert b[0] < -19 and b[3] > 6
    f._ajouter_planche(op.planche_detail(p, PLAN, b, "x"))
    f.feuille.grab()
    p.enregistrer(str(tmp_path / "a.speleo"))
    assert Projet.ouvrir(str(tmp_path / "a.speleo")).elements == p.elements
    rendu.exporter_pdf(p, str(tmp_path / "a.pdf"))
    f.annuler()
    f.annuler()
    assert p.elements[0].genre == "ligne"


# --- boîte de texte ---
def test_entree_valide_maj_entree_passe_a_la_ligne(app):
    d = dlg.DialogueTexte(None)
    d.show()
    QTest.keyClicks(d.saisie, "Riviere")  # QTest ne sait pas taper les accents
    QTest.keyClick(d.saisie, Qt.Key_Return, Qt.ShiftModifier)
    QTest.keyClicks(d.saisie, "des Reves")
    assert d.isVisible()
    QTest.keyClick(d.saisie, Qt.Key_Return)
    assert not d.isVisible() and d.result() == dlg.DialogueTexte.Accepted
    assert d.texte() == "Riviere\ndes Reves"


# --- légende ---
def legende(projet, pl):
    """Libellés réellement écrits dans la légende."""
    textes = []

    class Espion(rendu.Peintre):
        def texte(self, x, y, s, *a, **k):
            textes.append(s)
            return super().texte(x, y, s, *a, **k)
    im = QImage(50, 50, QImage.Format_RGB32)
    q = QPainter(im)
    boites = {}
    rendu._legende(Espion(q), projet, pl, lambda c, r, t: (boites.__setitem__(c, r), t()))
    q.end()
    return textes, boites.get("legende")


def dessin():
    return [el("ligne", [(0, 0), (20, 0)]), el("ligne", [(0, 6), (20, 6)]), el("ligne", [(5, 0), (5, 6)], type="puits"),
            el("aire", [(6, 1), (12, 1), (12, 5), (6, 5)], type="eau", ferme=True),
            el("aire", [(13, 1), (19, 1), (19, 5), (13, 5)], type="blocs", ferme=True),
            el("point", [(2, 3)], type="stalactite")]


def test_coller_sur_une_planche_cree_la_legende(f):  # noqa: F811
    p = f.projet
    p.elements += dessin()
    f._ajouter_planche(Planche(nouvel_id(), "Ensemble", "A3", True, legende=False))
    f.montrer_modele(PLAN)
    f.modele.choisir({e.id for e in p.elements})
    f.copier()
    f.montrer_planche(p.planches[0].id)
    f.coller()
    pl = p.planches[0]
    assert pl.legende
    f.feuille.grab()
    assert "legende" in f.feuille.boites
    assert set(legende(p, pl)[0]) == {"LÉGENDE", "Paroi", "Ressaut, puits", "Eau", "Blocs", "Stalactite"}
    # elle suit le dessin : un symbole ajouté ou retiré la met à jour
    p.elements.append(el("point", [(3, 3)], type="colonne"))
    p.elements = [e for e in p.elements if e.type != "eau"]
    t = legende(p, pl)[0]
    assert "Colonne" in t and "Eau" not in t


@pytest.mark.parametrize("format_,paysage", [("A4", False), ("A4", True), ("A3", False), ("A3", True), ("A1", True)])
def test_legende_complete_sur_tous_les_formats(app, format_, paysage):
    """Même avec tous les types de lignes et de remplissages, rien n'est oublié ni ne sort de la feuille."""
    p = Projet()
    from speleotopo.symboles import SANS_LEGENDE
    for i, t in enumerate(LIGNES):
        p.elements.append(el("ligne", [(0, i), (20, i)], type=t))
    for i, t in enumerate(AIRES):
        p.elements.append(el("aire", [(21, i), (24, i), (24, i + 1)], type=t, ferme=True))
    pl = Planche(nouvel_id(), "x", format_, paysage)
    pl = replace(pl, vues=(op.vue_des_elements(p, [e.id for e in p.elements], pl),))
    textes, r = legende(p, pl)
    attendus = {v[0] for t, v in LIGNES.items() if ("ligne", t) not in SANS_LEGENDE} \
        | {v[0] for t, v in AIRES.items() if ("aire", t) not in SANS_LEGENDE}
    assert attendus <= set(textes)
    L, H = rendu.taille_feuille(pl)
    assert QRectF(0, 0, L, H).contains(r)
    cart = QRectF(L - rendu.MARGE - rendu._largeur_cartouche(L), H - rendu.MARGE - rendu.HAUT_CARTOUCHE,
                  rendu._largeur_cartouche(L), rendu.HAUT_CARTOUCHE)
    assert not r.intersects(cart)


# --- remplissage Blocs ---
def test_blocs_remplace_galets(tmp_path):
    assert "galets" not in AIRES and AIRES["blocs"][2] == "galets"
    p = Projet()
    p.elements = [el("aire", [(0, 0), (9, 0), (9, 9)], type="eau", ferme=True)]
    c = tmp_path / "a.speleo"
    p.enregistrer(str(c))
    with zipfile.ZipFile(c) as z:
        d = json.loads(z.read("projet.json"))
    d["elements"][0]["type"] = "galets"  # projet fait avec une version d'avant
    with zipfile.ZipFile(c, "w") as z:
        z.writestr("projet.json", json.dumps(d))
    assert Projet.ouvrir(str(c)).elements[0].type == "blocs"
