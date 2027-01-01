"""Sélectionner, déplacer, agrandir, tourner, éditer : dans le plan et sur la planche."""
import math
from dataclasses import replace

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest

from speleotopo import operations as op
from speleotopo import rendu
from speleotopo import vectoriser as vec
from speleotopo.modele import PLAN, Element, Projet, Scan, nouvel_id
from speleotopo.ui.canevas import poignees
from test_interface import clic, f, glisser  # noqa: F401


def el(genre, pts, **k):
    return Element(nouvel_id(), genre, k.pop("type", {"ligne": "paroi", "texte": "texte"}.get(genre, genre)),
                   tuple(pts), PLAN, **k)


def encadre(x, y, g=""):
    """Un encadré avec un trait et un texte, comme la vue annexe d'un plan."""
    return [el("ligne", [(x, y), (x + 20, y), (x + 20, y + 20), (x, y + 20)], ferme=True, groupe=g, trait=.1),
            el("ligne", [(x + 4, y + 4), (x + 9, y + 12), (x + 15, y + 9)], groupe=g, trait=.1),
            el("texte", [(x + 3, y + 16)], texte="Vue en plan", hauteur=1.2, groupe=g)]


@pytest.fixture
def g(f):  # noqa: F811
    f.projet.elements += encadre(0, 0, "G") + [el("ligne", [(-30, 0), (-25, 8), (-12, 3)])]
    f.actualiser()
    f.modele.ajuster()
    f.activer("selection")
    return f


def double(c, p):
    clic(c, p)
    QTest.mouseDClick(c, Qt.LeftButton, Qt.NoModifier, p.toPoint())


def maj_glisser(c, a, b):
    for t, bt in ((QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseMove, Qt.NoButton)):
        p = a if t == QEvent.MouseButtonPress else b
        ev = QMouseEvent(t, p, c.mapToGlobal(p), bt, Qt.LeftButton, Qt.ShiftModifier)
        (c.mousePressEvent if t == QEvent.MouseButtonPress else c.mouseMoveEvent)(ev)
    c.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, b, c.mapToGlobal(b), Qt.LeftButton, Qt.NoButton,
                                    Qt.ShiftModifier))


# --- calculs ---
def test_homothetie_garde_les_proportions():
    t = el("texte", [(10, 0)], texte="P8", hauteur=2, angle=10)
    n = op.transformer(t, complex(3), complex(-20, 0))
    assert n.points == ((10.0, 0.0),) and n.hauteur == 6 and n.angle == 10
    l = op.transformer(el("ligne", [(0, 0), (4, 3)], trait=.2), complex(0, 2), 0j)  # quart de tour et x 2
    assert l.trait == .4 and abs(math.dist(*l.points) - 10) < 1e-9 and abs(l.points[1][0] + 6) < 1e-9
    assert op.transformer(t, 1j, 0j).angle == -80  # sens horaire
    assert op.transformer(el("point", [(0, 0)], type="bloc"), complex(2), 0j).taille == 2


def test_echelle_lisible():
    assert op.arrondir_echelle(505) == 500 and op.arrondir_echelle(437) == 440 and op.arrondir_echelle(1234) == 1200


def test_bloc_trouve_sans_groupe(app):
    p = Projet()
    a, b = encadre(0, 0), encadre(21, 0)
    c = [el("ligne", [(100, 0), (110, 0)]), el("ligne", [(110.3, 0), (120, 9)]), el("ligne", [(170, 0), (180, 0)])]
    p.elements += a + b + c
    assert op.bloc(p, a[1], 200) == {e.id for e in a} and op.bloc(p, b[2], 200) == {e.id for e in b}
    assert op.bloc(p, c[0], 200) == {c[0].id, c[1].id}


def test_encadre_garde_devient_un_bloc():
    r = vec.Analyse(traits=[vec.Trait([(20, 20), (60, 50)], "trait"), vec.Trait([(200, 200), (300, 300)], "paroi")],
                    encadres=[vec.Encadre((10, 10, 100, 100), True)], epaisseur=1)
    assert [t.bloc for t in vec.choisir(r)] == [0]
    r.encadres[0].exclu = False
    traits = vec.choisir(r)
    assert sorted(t.bloc for t in traits) == [0, 1, 1]  # le trait de l'encadré est redessiné
    p = Projet()
    els = op.elements_du_scan(p, Scan("s", "s", "s", (1.0, 0.0, 0.0, 0.0)), traits)
    assert len({e.groupe for e in els}) == 2 and sum(bool(e.groupe) for e in els) == 2
    r.encadres[0].annexe = False  # renvoi posé sur la galerie : rien à regrouper
    assert {t.bloc for t in vec.choisir(r)} == {0}


# --- dans le plan ---
def test_groupe_deplacer_agrandir_tourner(g):
    m, p = g.modele, g.projet
    avant = {e.id: e for e in p.elements}
    clic(m, m.pixel((6.5, 8)))  # sur le trait du milieu : tout l'encadré vient
    assert len(g.selection) == 3
    glisser(m, [m.pixel((6.5, 8)), m.pixel((10, 8)), m.pixel((26.5, 13))])
    e = [x for x in p.elements if x.groupe == "G"]
    assert all(abs(x.points[0][0] - avant[x.id].points[0][0] - 20) < .3 for x in e)
    assert p.elements[3] is avant[p.elements[3].id]  # le reste n'a pas bougé
    g.annuler()
    assert p.elements[0].points == avant[p.elements[0].id].points
    # coin haut droit : homothétie autour du coin opposé
    clic(m, m.pixel((6.5, 8)))
    r = m._boite_ecran()
    d = poignees(r)
    a, b = d["ne"], d["so"]
    u = a - b - QPointF(10, -10)  # la boîte affichée a 5 pixels de marge
    glisser(m, [a, a + u * .5, a + u])
    n = p.elements
    assert abs(n[0].points[1][0] - n[0].points[0][0] - 40) < .5  # 20 -> 40 m
    assert abs(n[2].hauteur - 2.4) < .05 and abs(n[0].trait - .2) < .005
    assert abs(n[0].points[0][0]) < .5 and abs(n[0].points[0][1]) < .5  # le coin opposé est resté
    g.annuler()
    assert p.elements[2].hauteur == 1.2
    # rotation de 90° par pas (Maj)
    clic(m, m.pixel((6.5, 8)))
    r = m._boite_ecran()
    t, c = poignees(r)["tour"], r.center()
    maj_glisser(m, t, QPointF(c.x() + (c.y() - t.y()), c.y()))
    assert abs(p.elements[2].angle - 90) < 1e-6
    # valeurs exactes et flèches du clavier
    g.annuler()
    clic(m, m.pixel((6.5, 8)))
    m.agrandir(.5)
    assert abs(p.elements[2].hauteur - .6) < 1e-9
    x = p.elements[0].points[0][0]
    QTest.keyClick(m, Qt.Key_Right)
    assert abs(p.elements[0].points[0][0] - x - m.metres(1)) < 1e-9


def test_double_clic_edite_le_texte(g):
    m, p = g.modele, g.projet
    ici = m.pixel((6, 16.5))
    double(m, ici)
    assert m.editeur and m.editeur.toPlainText() == "Vue en plan" and g.selection.texte == "Vue en plan"
    QTest.keyClicks(m.editeur, "Bloc B L")  # les lettres ne déclenchent pas les raccourcis
    QTest.keyClick(m.editeur, Qt.Key_Return, Qt.ShiftModifier)
    QTest.keyClicks(m.editeur, "suite")
    QTest.keyClick(m.editeur, Qt.Key_Return)
    assert p.elements[2].texte == "Bloc B L\nsuite" and m.editeur is None
    g.annuler()
    assert p.elements[2].texte == "Vue en plan"
    double(m, ici)
    QTest.keyClicks(m.editeur, "xx")
    QTest.keyClick(m.editeur, Qt.Key_Escape)
    assert p.elements[2].texte == "Vue en plan" and m.editeur is None
    double(m, ici)
    QTest.keyClicks(m.editeur, "Nouveau")
    clic(m, m.pixel((-20, 25)))  # cliquer ailleurs valide
    assert p.elements[2].texte == "Nouveau"


def test_entrer_dans_un_groupe_grouper_degrouper(g):
    m, p = g.modele, g.projet
    double(m, m.pixel((6.5, 8)))
    assert g.selection.id == p.elements[1].id  # un seul élément, modifiable par ses points
    glisser(m, [m.pixel((9, 12)), m.pixel((10, 13)), m.pixel((12, 15))])
    assert abs(p.elements[1].points[1][0] - 12) < .3 and p.elements[0].points[0] == (0, 0)
    clic(m, m.pixel((-20, 20)))
    assert g.selection is None and m.entre == ""
    m.choisir({e.id for e in p.elements})
    m.grouper()
    assert len({e.groupe for e in p.elements}) == 1 and p.elements[0].groupe != "G"
    m.degrouper()
    assert not any(e.groupe for e in p.elements)
    clic(m, m.pixel((20, 10)))
    m.choisir_bloc()
    assert len(m.sel) == 3
    m.dupliquer()
    assert len(p.elements) == 7 and len(m.sel) == 3 and len({e.id for e in p.elements}) == 7


def test_la_selection_ne_decale_pas_le_dessin(g):
    m, t = g.modele, g.modele.size()
    for ids in ({e.id for e in g.projet.elements}, {g.projet.elements[2].id}, {g.projet.elements[0].id}, set()):
        m.choisir(ids)
        for _ in range(3):
            QTest.qWait(5)
        assert m.size() == t


def test_simple_clic_ne_remplit_pas_l_historique(g):
    n = len(g.projet._annuler)
    clic(g.modele, g.modele.pixel((6.5, 8)))
    clic(g.modele, g.modele.pixel((6.5, 8)))
    clic(g.modele, g.modele.pixel((-20, 20)))
    assert len(g.projet._annuler) == n


# --- sur la planche ---
@pytest.fixture
def h(g):
    g._ajouter_planche(op.planche_detail(g.projet, PLAN, (-35, -5, 25, 25), "Essai"))
    g.feuille.grab()
    return g


def sur(c, v, p):
    return c.ecran(rendu.repere_vue(v).mm(p))


def test_vue_agrandie_garde_son_contenu_et_dit_sa_vraie_echelle(h):
    c = h.feuille
    v = c.planche().vues[0]
    clic(c, sur(c, v, (-30, 20)))
    assert h.selection is v
    r, d = c._poignees_feuille()
    zone = lambda v: (v.dim[0] * v.echelle, v.dim[1] * v.echelle)
    glisser(c, [d["se"], d["se"] + QPointF(-60, -40), (d["se"] + d["no"]) / 2])
    n = c.planche().vues[0]
    assert abs(n.echelle / v.echelle - 2) < .1 and n.centre == v.centre and n.pos == pytest.approx(v.pos, abs=.01)
    assert zone(n) == pytest.approx(zone(v)) and n.dim[0] / n.dim[1] == pytest.approx(v.dim[0] / v.dim[1])
    # côté : recadrage à la même échelle, le dessin ne bouge pas
    r, d = c._poignees_feuille()
    avant = sur(c, n, (0, 0))
    glisser(c, [d["e"], d["e"] + QPointF(-10, 0), d["e"] + QPointF(-25, 0)])
    k = c.planche().vues[0]
    assert k.echelle == n.echelle and k.dim[0] < n.dim[0]
    assert (sur(c, k, (0, 0)) - avant).manhattanLength() < 1e-6
    h.annuler()
    h.annuler()
    assert c.planche().vues[0] == v


def test_modifier_dans_une_vue_active(h):
    c, p = h.feuille, h.projet
    v = c.planche().vues[0]
    double(c, sur(c, v, (-30, 20)))
    assert c.active == v.id
    clic(c, sur(c, v, (6.5, 8)))
    assert len(h.selection) == 3
    glisser(c, [sur(c, v, (6.5, 8)), sur(c, v, (8, 8)), sur(c, v, (1.5, 8))])
    assert abs(p.elements[0].points[0][0] + 5) < .3
    assert c.planche().vues[0] is v  # la vue, elle, n'a pas bougé
    double(c, sur(c, v, (1, 16.5)))
    QTest.keyClicks(c.editeur, "Tepepa")
    QTest.keyClick(c.editeur, Qt.Key_Return)
    assert p.elements[2].texte == "Tepepa"
    c.grab()
    clic(c, QPointF(4, 4))  # hors de la vue
    assert not c.active and not c.sel


def test_habillage_deplacable(h):
    c = h.feuille
    c.grab()
    v = c.planche().vues[0]
    nord = c.boites["nord:" + v.id]
    a = c.ecran((nord.center().x(), nord.center().y()))
    glisser(c, [a, a + QPointF(-10, 10), a + QPointF(-50, 30)])
    c.grab()
    assert c.quoi == "nord:" + v.id
    assert abs(c.boites["nord:" + v.id].x() - nord.x() + 50 / c.z) < .01
    r, d = c._poignees_feuille()
    glisser(c, [d["se"], d["se"] + QPointF(6, 10), d["se"] + (d["se"] - d["no"])])
    c.grab()
    assert abs(c.boites["nord:" + v.id].height() / nord.height() - 2) < .1
    QTest.keyClick(c, Qt.Key_Delete)
    c.grab()
    assert "nord:" + v.id not in c.boites
    h.annuler()
    c.grab()
    assert "nord:" + v.id in c.boites
    # la barre d'échelle se déplace sans poignées : agrandie, elle mentirait
    b = c.boites["echelle:" + v.id]
    clic(c, c.ecran((b.center().x(), b.center().y())))
    assert c.quoi.startswith("echelle:") and c._poignees_feuille()[1] == {}
    t = c.boites["titre:" + v.id]
    double(c, c.ecran((t.left() + 5, t.center().y())))
    QTest.keyClicks(c.editeur, "Les amonts")
    QTest.keyClick(c.editeur, Qt.Key_Return)
    assert c.planche().vues[0].titre == "Les amonts"


def test_annotations_et_cartouche(h, monkeypatch):
    c = h.feuille
    pl = c.planche()
    a = Element(nouvel_id(), "texte", "texte", ((60.0, 200.0),), "feuille", texte="Note")
    h.projet.remplacer("planches", pl.id, replace(pl, annotations=(a,)))
    c.grab()
    ici = c.ecran((62, 199))
    glisser(c, [ici, ici + QPointF(10, 0), ici + QPointF(40, -20)])
    n = c.planche().annotations[0]
    assert abs(n.points[0][0] - 60 - 40 / c.z) < .01
    r, d = c._poignees_feuille()
    glisser(c, [d["se"], d["se"] + QPointF(5, 5), d["se"] + (d["se"] - d["no"])])
    assert abs(c.planche().annotations[0].taille - 2) < .1
    o = c.planche().annotations[0]
    double(c, c.ecran((o.points[0][0] + 2, o.points[0][1] - 1)))
    QTest.keyClicks(c.editeur, "Étroit")
    QTest.keyClick(c.editeur, Qt.Key_Return)
    assert c.planche().annotations[0].texte == "Étroit"
    vu = []
    monkeypatch.setattr(h, "editer_infos", lambda: vu.append(1))
    L, H = rendu.taille_feuille(c.planche())
    double(c, c.ecran((L - 40, H - 30)))
    assert vu == [1]


def test_enregistrer_et_pdf_apres_modifications(h, tmp_path):
    c, p = h.feuille, h.projet
    c._regler_decor("nord:" + c.planche().vues[0].id, 3.0, 4.0, 1.5)
    p.enregistrer(str(tmp_path / "a.speleo"))
    q = Projet.ouvrir(str(tmp_path / "a.speleo"))
    assert q.planches == p.planches and q.elements == p.elements
    rendu.exporter_pdf(q, str(tmp_path / "a.pdf"))
