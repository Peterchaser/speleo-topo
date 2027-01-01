"""Échelle jamais inventée, calage par la barre reconnue, points de ligne, taille des textes."""
import math
from dataclasses import replace

import cv2
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDoubleSpinBox, QMessageBox

from speleotopo import operations as op
from speleotopo import rendu
from speleotopo import vectoriser as vec
from speleotopo.modele import PLAN, Projet
from speleotopo.ui.fenetre import CAPITALE, Fenetre
from speleotopo.ui.vectorisation import DialogueVectorisation
from test_edition import el, sur
from test_interface import clic, f, glisser  # noqa: F401


# --- barre d'échelle ---
def barre(x, y, l, texte, a_droite=False, h=12):
    t = [vec.Trait([(x + i * l / 4, y), (x + (i + 1) * l / 4, y), (x + (i + 1) * l / 4, y + 6), (x + i * l / 4, y + 6)],
                   "aplat" if i % 2 == 0 else "trait", True) for i in range(4)]
    lt = len(texte) * h * .8
    p = (x + l + h, y + h / 2) if a_droite else (x + l - lt / 2, y - h)
    return t + [vec.Trait([p], "texte", texte=texte, hauteur=h, etendue=lt)]


@pytest.mark.parametrize("texte,metres", [("200m", 200), ("50 m", 50), ("1 000 m", 1000), ("1,5 km", 1500), ("0 20 m", 20)])
@pytest.mark.parametrize("a_droite", [False, True])
def test_barre_reconnue(texte, metres, a_droite):
    bruit = [vec.Trait([(0, 0), (900, 500)], "paroi"), vec.Trait([(50, 40)], "texte", texte="Cascade 20m", hauteur=12, etendue=90),
             vec.Trait([(400, 700), (480, 702)], "trait"), vec.Trait([(600, 40)], "texte", texte="P10", hauteur=12, etendue=30)]
    a, b, m = vec.trouver_barre(bruit + barre(300, 300, 160, texte, a_droite))
    assert m == metres and abs(a[0] - 300) < 1 and abs(b[0] - 460) < 1
    assert vec.trouver_barre(bruit) is None


def image_avec_barre(chemin):
    k = 3
    im = np.full((700 * k, 1000 * k, 3), 255, np.uint8)
    for dy in (0, 40):
        x = np.linspace(100, 800, 200)
        p = np.stack([x, 400 + 60 * np.sin(x / 90) + dy], 1)
        cv2.polylines(im, [np.round(p * k).astype(np.int32).reshape(-1, 1, 2)], False, (0, 0, 0), 3 * k, cv2.LINE_AA)
    for i in range(4):
        cv2.rectangle(im, ((600 + i * 50) * k, 150 * k), ((650 + i * 50) * k, 158 * k), (0, 0, 0), -1 if i % 2 == 0 else 2 * k)
    cv2.putText(im, "200 m", (775 * k, 135 * k), cv2.FONT_HERSHEY_SIMPLEX, .8 * k, (0, 0, 0), 2 * k, cv2.LINE_AA)
    cv2.imwrite(str(chemin), cv2.resize(im, (1000, 700), interpolation=cv2.INTER_AREA))
    return str(chemin)


@pytest.fixture
def importer(f, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(DialogueVectorisation, "ok", lambda d: (d.attendre(), True)[1])
    return lambda nom="plan.png": f.importer_scan(image_avec_barre(tmp_path / nom))


def test_import_propose_et_applique_la_barre(f, importer, monkeypatch):  # noqa: F811
    vu = []
    monkeypatch.setattr(Fenetre, "_demander", lambda s, b: (vu.append(b.text()), next(
        x for x in b.buttons() if b.buttonRole(x) == QMessageBox.AcceptRole))[1])
    importer()
    assert "200 m" in vu[0]
    s, = f.projet.scans
    assert s.cale and abs(abs(complex(*s.transfo[:2])) * 200 - 200) < 2  # 200 px = 200 m
    xs = [x for e in f.projet.elements if e.type == "paroi" for x, _ in e.points]
    assert abs(max(xs) - min(xs) - 700) < 8
    f.nouvelle_planche(PLAN)
    f.feuille.grab()
    v = f.feuille.planche().vues[0]
    assert "echelle:" + v.id in f.feuille.boites and op.vue_calee(f.projet, v)


def test_echelle_inconnue_jamais_affichee_puis_reglee_sur_la_planche(f, importer):  # noqa: F811
    """Le cas signalé : planche faite sans caler, barre du logiciel sans rapport avec celle du plan."""
    importer()  # « Plus tard »
    p = f.projet
    assert p.scans[0].cale is False
    f.nouvelle_planche(PLAN)
    c = f.feuille
    c.grab()
    v = c.planche().vues[0]
    assert not op.vue_calee(p, v) and "echelle:" + v.id not in c.boites
    f.montrer_proprietes(v)
    a, b, m = f._barre_dessinee([e.id for e in p.elements])
    assert m == 200
    avant = [sur(c, v, q) for q in (a, b)]
    clic(c, sur(c, v, v.centre))
    f.echelle_de_la_vue()
    for q in avant:
        clic(c, q)
    n = c.planche().vues[0]
    c.grab()
    assert p.scans[0].cale and op.vue_calee(p, n) and n.dim == v.dim and n.pos == v.pos
    assert "echelle:" + n.id in c.boites and not c.active
    a, b, _ = f._barre_dessinee([e.id for e in p.elements])
    assert abs(math.dist(a, b) - 200) < 200 * .02
    for x, y in zip(avant, (sur(c, n, q) for q in (a, b))):
        assert (x - y).manhattanLength() < .5  # rien ne bouge sur la feuille
    # la barre du logiciel et celle du plan disent enfin la même chose
    sur_papier = math.dist(a, b) * 1000 / n.echelle
    metres, long_ = rendu._longueur_barre(n.echelle, n.dim[0])
    assert abs(sur_papier / 200 - long_ / metres) < .03 * long_ / metres
    f.annuler()
    assert c.planche().vues[0] == v and p.scans[0].cale is False


def test_recaler_un_scan_garde_les_planches(f, importer):  # noqa: F811
    importer()
    p = f.projet
    f.nouvelle_planche(PLAN)
    v = p.planches[0].vues[0]
    d = op.planche_detail(p, PLAN, (v.centre[0] - 5, v.centre[1] - 5, v.centre[0] + 5, v.centre[1] + 5), "d", v.id)
    p.planches.append(d)
    r = rendu.rect_detail(v, d.vues[0])
    s = p.scans[0]
    op.recaler(p, s.id, tuple(20 * x for x in s.transfo))
    n, m = p.planches[0].vues[0], p.planches[1].vues[0]
    assert n.echelle == pytest.approx(20 * v.echelle) and n.dim == v.dim
    q = rendu.rect_detail(n, m)
    assert (q.x(), q.y(), q.width()) == pytest.approx((r.x(), r.y(), r.width()))


def test_deuxieme_plan_dans_son_propre_espace(f, importer):  # noqa: F811
    importer()
    f.montrer_modele(PLAN)
    importer("Sistema de Angel.png")
    assert [s.cadre for s in f.projet.scans] == [PLAN, "plan:Sistema de Angel"]
    assert f.modele.cadre == "plan:Sistema de Angel"


def test_projet_d_avant(f, importer, tmp_path):  # noqa: F811
    importer()
    p = f.projet
    for t, attendu in ((p.scans[0].transfo, False), (tuple(3 * x for x in p.scans[0].transfo), True)):
        q = Projet()
        q.images, q.scans = p.images, [replace(p.scans[0], transfo=t, cale=None)]
        q.enregistrer(str(tmp_path / "v.speleo"))
        f._installer(Projet.ouvrir(str(tmp_path / "v.speleo")))
        assert f.projet.scans[0].cale is attendu


# --- points d'une ligne ---
def test_sans_points():
    e = el("ligne", [(i, 0) for i in range(6)])
    (a,) = op.sans_points(e, {2, 3})
    assert a.id == e.id and [x for x, _ in a.points] == [0, 1, 4, 5]
    a, b = op.sans_points(e, {2, 3}, trou=True)
    assert [x for x, _ in a.points] == [0, 1] and [x for x, _ in b.points] == [4, 5] and a.id != b.id
    assert op.sans_points(e, range(5)) == [] and op.sans_points(e, {1, 4}, trou=True)[0].points == ((2, 0), (3, 0))
    f_ = replace(e, ferme=True)
    (a,) = op.sans_points(f_, {2}, trou=True)  # une boucle coupée une fois reste d'un seul tenant
    assert not a.ferme and [x for x, _ in a.points] == [3, 4, 5, 0, 1]
    assert op.sans_points(f_, {2})[0].ferme


@pytest.fixture
def l(f):  # noqa: F811, E743
    f.projet.elements += [el("ligne", [(i * 5, (i % 2) * 6) for i in range(9)]), el("ligne", [(0, 30), (40, 30)])]
    f.actualiser()
    f.modele.ajuster()
    f.activer("selection")
    clic(f.modele, f.modele.pixel((2.5, 3)))
    assert f.selection.id == f.projet.elements[0].id
    return f


def test_supprimer_un_point_puis_plusieurs(l):  # noqa: E741
    m, p = l.modele, l.projet
    clic(m, m.pixel((5, 6)))
    assert m.pts == {1}
    QTest.keyClick(m, Qt.Key_Delete)
    assert len(p.elements) == 2 and len(p.elements[0].points) == 8 and l.selection.id == p.elements[0].id
    # rectangle autour de plusieurs points : la ligne reste sélectionnée
    a, b = m.pixel((17, 9)), m.pixel((32, -3))
    glisser(m, [a, (a + b) / 2, b])
    assert m.pts == {3, 4, 5} and l.selection.id == p.elements[0].id
    QTest.mouseClick(m, Qt.LeftButton, Qt.ControlModifier, m.pixel((40, 0)).toPoint())
    assert m.pts == {3, 4, 5, 7}
    m.supprimer_points()
    assert len(p.elements[0].points) == 4
    l.annuler()
    assert len(p.elements[0].points) == 8
    l.annuler()
    assert len(p.elements[0].points) == 9


def test_couper_deplacer_ajouter_alleger(l):  # noqa: E741
    m, p = l.modele, l.projet
    a, b = m.pixel((17, 9)), m.pixel((27, -3))
    glisser(m, [a, (a + b) / 2, b])
    assert m.pts == {4, 5}
    m.supprimer_points(True)
    assert [len(e.points) for e in p.elements] == [4, 3, 2]
    l.annuler()
    clic(m, m.pixel((2.5, 3)))
    glisser(m, [a, (a + b) / 2, b])
    c = m.pixel((20, 0))  # glisser un point choisi entraîne les autres
    glisser(m, [c, c + (m.pixel((20, 5)) - c) * .5, m.pixel((20, 5))])
    q = p.elements[0].points
    assert abs(q[4][1] - 5) < .2 and abs(q[5][1] - 11) < .2 and q[3] == (15, 6) and q[6] == (30, 0)
    m.ajouter_point((2.5, 3))
    assert len(p.elements[0].points) == 10 and p.elements[0].points[1] == (2.5, 3)
    m.alleger()
    assert len(p.elements[0].points) == 9  # le point aligné ne servait à rien
    clic(m, m.pixel((60, 50)))
    assert l.selection is None


def test_rectangle_sans_point_de_la_ligne_choisit_des_elements(l):  # noqa: E741
    m = l.modele
    a, b = m.pixel((-3, 33)), m.pixel((43, 27))
    glisser(m, [a, (a + b) / 2, b])
    assert l.selection.id == l.projet.elements[1].id


# --- taille des textes ---
def taille(f):  # noqa: F811
    return next(s for s in f.defile.widget().findChildren(QDoubleSpinBox) if s.suffix() == " pt")


def test_nouveau_texte_ouvre_le_panneau_de_taille(f, app):  # noqa: F811
    f.projet.elements += [el("ligne", [(-20, 0), (20, 0)])]
    f.modele.ajuster()
    f.demander_texte = lambda *a: "Rivière des rêves"
    f.activer("texte")
    clic(f.modele, f.modele.pixel((0, 5)))
    e = f.projet.elements[-1]
    assert f.selection.id == e.id and f.modele.outil == "selection"
    s = taille(f)
    assert s.value() == pytest.approx(2.4 / CAPITALE, abs=.06)
    s.setValue(24)
    s.editingFinished.emit()
    app.processEvents()
    e = f.projet.elements[-1]
    assert 2.4 * e.taille == pytest.approx(24 * CAPITALE) and taille(f).value() == 24
    # texte tiré d'un plan, taille liée au terrain : même réglage, en points à l'échelle affichée
    f.projet.elements.append(el("texte", [(0, -8)], texte="P8", hauteur=1.0))
    f.modele.choisir({x.id for x in f.projet.elements if x.genre == "texte"})
    taille(f).setValue(12)
    taille(f).editingFinished.emit()
    app.processEvents()
    a, b = f.projet.elements[-2:]
    assert 2.4 * a.taille == pytest.approx(12 * CAPITALE)
    assert b.hauteur * 1000 / f.modele.echelle == pytest.approx(12 * CAPITALE)


def test_texte_pose_sur_la_planche(f, app):  # noqa: F811
    f.projet.elements += [el("ligne", [(-20, 0), (20, 9)])]
    f._ajouter_planche(op.planche_detail(f.projet, PLAN, (-21, -5, 21, 12), "Essai"))
    f.demander_texte = lambda *a: "Siphon"
    c = f.feuille
    f.activer("texte")
    clic(c, c.ecran((60, 60)))
    a, = c.planche().annotations
    assert f.selection is a and c.outil == "selection"
    taille(f).setValue(18)
    taille(f).editingFinished.emit()
    app.processEvents()
    f._modifier("gras", True)
    app.processEvents()
    n, = c.planche().annotations
    assert 2.4 * n.taille == pytest.approx(18 * CAPITALE) and n.gras and taille(f).value() == 18


# --- épaisseur des traits ---
def champ_mm(f):  # noqa: F811
    return next(s for s in f.defile.widget().findChildren(QDoubleSpinBox) if s.suffix() == " mm")


def test_epaisseur_par_type_et_par_ligne(f, app, tmp_path):  # noqa: F811
    p = f.projet
    p.elements += [el("ligne", [(0, i * 5), (30, i * 5)]) for i in range(3)]
    p.elements[2] = replace(p.elements[2], trait=.1)  # venue d'un scan
    k = 1000 / 200
    ep = lambda i: rendu.epaisseur_ligne(p.elements[i], p.styles, k)
    assert ep(0) == 0 and ep(2) == pytest.approx(.5)
    f.listes["ligne"].setCurrentRow(0)
    assert "Paroi" in f.titre_ep.text()
    f.reglage_ep.setValue(.8)
    f.reglage_ep.editingFinished.emit()
    assert [ep(i) for i in range(3)] == [.8, .8, .8]  # toutes les parois, scannées comprises
    f.modele.choisir({p.elements[0].id, p.elements[2].id})
    assert champ_mm(f).value() == .8
    champ_mm(f).setValue(1.5)
    champ_mm(f).editingFinished.emit()
    app.processEvents()
    assert [ep(i) for i in range(3)] == [1.5, .8, 1.5]
    p.enregistrer(str(tmp_path / "a.speleo"))
    q = Projet.ouvrir(str(tmp_path / "a.speleo"))
    assert q.styles == {"paroi": .8} and q.elements == p.elements
    f.annuler()
    f.annuler()
    assert p.styles == {} and [ep(i) for i in range(2)] == [0, 0]
    f.refaire()
    assert p.styles == {"paroi": .8} and f.reglage_ep.value() == .8


def test_epaisseur_visible_sur_la_planche(f):  # noqa: F811
    """Mesurée sur l'image : 2 mm demandés, 2 mm tracés, quelle que soit l'échelle."""
    from PySide6.QtGui import QImage, QPainter
    f.projet.elements += [el("ligne", [(0, 0), (30, 0)], epaisseur=2.0)]
    for echelle in (100, 5000):
        pl = op.planche_detail(f.projet, PLAN, (-1, -5, 31, 5), "x", None or "", "A4", echelle)
        im = QImage(2970, 2100, QImage.Format_RGB32)
        im.fill(Qt.white)
        qp = QPainter(im)
        qp.scale(10, 10)
        rendu.dessiner_planche(qp, f.projet, pl, rendu.Cache())
        qp.end()
        c = rendu.repere_vue(pl.vues[0]).mm((15, 0))
        x, y = int(c[0] * 10), int(c[1] * 10)
        noir = sum(im.pixelColor(x, j).lightness() < 128 for j in range(y - 25, y + 25))
        assert 18 <= noir <= 22
