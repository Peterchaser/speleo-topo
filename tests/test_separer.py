"""Séparer deux dessins d'une même vue ; cartouche compact."""
from dataclasses import replace

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtWidgets import QCheckBox, QPushButton

from speleotopo import operations as op
from speleotopo import rendu
from speleotopo.modele import PLAN, Infos, Planche, Projet, nouvel_id
from test_edition import el
from test_interface import clic, f, glisser  # noqa: F401

COUPE_ = [(0, -60), (30, -55), (55, -50)]


def deux_dessins(scan=""):
    """Une galerie en diagonale, et une coupe rangée sous elle, dans son rectangle."""
    return [el("ligne", [(0, 0), (60, -30), (100, -100)], scan=scan), el("ligne", [(0, 6), (64, -26), (106, -100)], scan=scan),
            el("texte", [(70, -20)], texte="siphon", scan=scan), el("aire", [(80, -60), (90, -60), (90, -80)], type="eau", scan=scan),
            el("ligne", COUPE_, type="trait", scan=scan), el("ligne", [(10, -75), (30, -75)], type="trait", scan=scan),
            el("texte", [(10, -73)], texte="20 m", scan=scan)]


@pytest.fixture
def h(f):  # noqa: F811
    f.projet.elements += deux_dessins()
    pl = Planche(nouvel_id(), "Angel", "A3", True)
    f._ajouter_planche(replace(pl, vues=(op.vue_des_elements(f.projet, [e.id for e in f.projet.elements], pl),)))
    return f


def sur_feuille(v, p):
    return rendu.repere_vue(v).mm(p)


def separer(f):  # noqa: F811
    """Comme l'utilisateur : bouton, puis rectangle qui déborde à gauche de la vue."""
    c, v = f.feuille, f.projet.planches[0].vues[0]
    c.quoi = v.id
    f.montrer_proprietes(v)
    next(b for b in f.findChildren(QPushButton) if b.text().startswith("Séparer un dessin")).click()
    a, b = sur_feuille(v, (-9, -45)), sur_feuille(v, (59, -84))
    glisser(c, [c.ecran(a), c.ecran(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)), c.ecran(b)])
    return v, *f.projet.planches[0].vues


def test_separer_au_rectangle(h):
    avant = list(h.projet.elements)
    v, a, b = separer(h)
    p = h.projet
    assert p.elements == avant and len(p.planches) == 1  # ni dessin modifié, ni feuille de détail
    assert {e.id for e in op.visibles(p, b)} == {e.id for e in avant[4:]}
    assert {e.id for e in op.visibles(p, a)} == {e.id for e in avant[:4]}
    for w, q in ((a, (60, -30)), (b, (30, -55))):  # rien ne bouge sur la feuille
        assert sur_feuille(w, q) == pytest.approx(sur_feuille(v, q))
        assert w.echelle == v.echelle
    assert b.dim[1] < .5 * v.dim[1]
    assert h.feuille.quoi == b.id and h.feuille.outil == "selection" and not h.a_separer
    h.feuille.grab()
    assert "nord:" + a.id in h.feuille.boites and "nord:" + b.id not in h.feuille.boites
    h.annuler()
    assert p.planches[0].vues == (v,)
    h.refaire()
    assert len(p.planches[0].vues) == 2


def test_deplacer_et_echelle_independants(h):
    _, a, b = separer(h)
    c, p = h.feuille, h.projet
    d = c.ecran(sur_feuille(b, (30, -62)))  # le cadre de l'autre vue passe aussi par là
    clic(c, d)
    assert c.quoi == b.id
    glisser(c, [d, d + QPointF(-30, 30), d + QPointF(-60, 60)])
    a2, b2 = p.planches[0].vues
    assert a2 == a and b2.pos[0] < b.pos[0] - 1 and b2.pos[1] > b.pos[1] + 1
    c.quoi = b.id
    h.selection = b2
    h._modifier("echelle", b.echelle / 2)
    a3, b3 = p.planches[0].vues
    assert a3 == a and b3.dim == pytest.approx((2 * b.dim[0], 2 * b.dim[1]))
    assert {e.id for e in op.visibles(p, b3)} == {e.id for e in op.visibles(p, b)}  # rien n'est coupé
    assert rendu.rect_vue(b3).center().x() == pytest.approx(rendu.rect_vue(b2).center().x())


@pytest.mark.parametrize("scan", ["", "s"])
def test_regler_l_echelle_d_une_seule_vue(h, scan):
    p = h.projet
    p.elements = [replace(e, scan=scan) for e in p.elements]
    _, a, b = separer(h)
    h._calage = (None, ("vue", b.id, {e.id for e in op.visibles(p, b)}, 200.0))
    h._finir_calage([(10, -75), (30, -75)])
    a2, b2 = p.planches[0].vues
    assert b2.echelle == pytest.approx(10 * b.echelle) and a2.echelle == a.echelle
    assert len(op.visibles(p, a2)) == 4 and len(op.visibles(p, b2)) == 3
    assert b2.dim == pytest.approx(b.dim)


def test_ce_qu_on_dessine_ensuite_va_a_la_bonne_vue(h):
    _, a, b = separer(h)
    p = h.projet
    h.montrer_modele(PLAN)
    h.demander_texte = lambda *x: "P7"
    for q, avec, sans in (((20, -60), 1, 0), ((62, -36), 0, 1)):
        h.activer("texte")
        clic(h.modele, h.modele.pixel(q))
        n = p.elements[-1].id
        vues = p.planches[0].vues
        assert n not in vues[avec].caches and n in vues[sans].caches


def test_isoler_une_selection_et_messages(h):
    c, p = h.feuille, h.projet
    v = p.planches[0].vues[0]
    c.activer_vue(v)
    c.choisir({e.id for e in p.elements[4:]})
    h.isoler_selection()
    assert len(p.planches[0].vues) == 2 and not c.active
    for ids in (set(), {e.id for e in p.elements}):
        with pytest.raises(ValueError):
            op.isoler(p, v.id, ids)


def test_repere_et_habillage_suivent(h):
    """Un détail de la coupe suit la coupe ; un nord déplacé à la main ne saute pas."""
    p, v = h.projet, h.projet.planches[0].vues[0]
    pl = p.planches[0]
    d = op.vue_des_elements(p, [p.elements[4].id], pl)
    p.planches.append(Planche(nouvel_id(), "D", "A4", True, (replace(d, parent=v.id, repere=(20, -58, 40, -50)),)))
    h.feuille._regler_decor("nord:" + v.id, -40.0, 12.0, 1.0)
    h.feuille.grab()
    h.feuille.repaint()
    avant = QRectF(h.feuille.boites["nord:" + v.id])
    n = op.isoler(p, v.id, {e.id for e in p.elements[4:]})
    assert p.planches[1].vues[0].parent == n
    h.actualiser()
    h.feuille.grab()
    apres = h.feuille.boites["nord:" + v.id]
    assert apres.right() == pytest.approx(avant.right(), abs=3) and apres.top() == pytest.approx(avant.top(), abs=3)


def test_case_rose_des_vents(h):
    v = h.projet.planches[0].vues[0]
    h.feuille.quoi = v.id
    h.montrer_proprietes(v)
    case = next(c for c in h.findChildren(QCheckBox) if c.text() == "Rose des vents")
    assert case.isChecked()
    case.click()
    h.feuille.grab()
    assert "nord:" + v.id not in h.feuille.boites


@pytest.mark.parametrize("format_,paysage", [("A4", False), ("A4", True), ("A3", True), ("A0", True)])
def test_cartouche_compact_et_rien_ne_deborde(app, format_, paysage):
    from PySide6.QtGui import QImage, QPainter
    p = Projet()
    p.infos = Infos("Sistema Tepepa et autres cavités du plateau", "Puebla", "A. Martin, B. Durand", "C. Petit", "1987-2026",
                    "Société de spéléologie", "Topographie de degré 4B", "27 789 m", "-900 m")
    pl = Planche(nouvel_id(), "Détail A : Les amonts des Galérics", format_, paysage)
    p.planches = [pl]
    r = rendu.rect_cartouche(pl)
    assert r.width() * r.height() < .45 * 180 * 42
    boites = []

    class Espion(rendu.Peintre):
        def texte(self, x, y, s, h=2.5, *a, gras=False, **k):
            boites.append(QRectF(x, y - h, rendu.largeur_texte(s, h, gras), h))
            return super().texte(x, y, s, h, *a, gras=gras, **k)
    im = QImage(50, 50, QImage.Format_RGB32)
    q = QPainter(im)
    rendu._cartouche(Espion(q), p, pl)
    q.end()
    assert len(boites) == 5 + 12 and all(r.contains(b) for b in boites)
    assert not any(a.intersects(b) for i, a in enumerate(boites) for b in boites[i + 1:])
