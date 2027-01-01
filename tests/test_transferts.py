"""Passer un dessin d'une planche ou d'un espace à l'autre, et détails montrant un autre dessin."""
import math
from dataclasses import replace

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from speleotopo import operations as op
from speleotopo import rendu
from speleotopo.modele import PLAN, Infos, Projet, est_plan, nom_cadre
from speleotopo.ui import dialogues as dlg
from test_edition import double, el, encadre, sur
from test_interface import clic, f, glisser  # noqa: F401


@pytest.fixture
def g(f):  # noqa: F811
    """Comme le plan Tepepa : une vue générale encadrée (barre de 10 m pour 1000), et à côté la galerie détaillée."""
    general = encadre(0, 0, "G") + [el("ligne", [(2, 2), (12, 2)], type="trait", groupe="G")]
    galerie = [el("ligne", [(30, 0), (35, 12), (42, 30)]), el("ligne", [(33, 0), (38, 12), (45, 30)]),
               el("texte", [(40, 10)], texte="P10", hauteur=1)]
    f.projet.elements += general + galerie
    f.actualiser()
    return f


def ids(f, a, b):  # noqa: F811
    return [e.id for e in f.projet.elements[a:b]]


def choisir(monkeypatch, debut):
    """Simule le choix, dans la boîte « Montrer », de la ligne qui commence par `debut`."""
    def ok(d):
        c = getattr(d, "contenu", None) or getattr(d, "liste", None)
        if c is not None:
            i = next(i for i in range(c.count()) if c.itemText(i).startswith(debut))
            c.setCurrentIndex(i)
        return True
    monkeypatch.setattr(dlg.Dialogue, "ok", ok)


def feuille_generale(g):
    g._ajouter_planche(op.planche_des_elements(g.projet, ids(g, 0, 4), "Vue d'ensemble"))
    g.feuille.grab()
    return g.feuille.planche()


def tracer_zone(g, a, b):
    c = g.feuille
    v = c.planche().vues[0]
    g.activer("zone")
    a, b = sur(c, v, a), sur(c, v, b)
    glisser(c, [a, (a + b) / 2, b])


def test_noms_des_espaces():
    assert est_plan("plan:Vue générale") and nom_cadre("plan:Vue générale") == "Vue générale"
    p = Projet()
    p.elements.append(replace(el("ligne", [(0, 0), (1, 1)]), cadre="plan:Essai"))
    assert p.cadre_libre("essai") == "plan:essai 2" and p.cadre_libre("a:b") == "plan:a b"


def test_vue_liee_ne_montre_que_la_selection(g):
    p = g.projet
    pl = feuille_generale(g)
    v = pl.vues[0]
    assert {e.id for e in op.visibles(p, v)} == set(ids(g, 0, 4))
    # un dessin proche est masqué dans cette vue seulement
    n = op.vue_des_elements(p, [p.elements[4].id], pl)
    assert p.elements[5].id in n.caches and p.elements[4].id not in n.caches
    # masqué = impossible à prendre
    p.remplacer("planches", pl.id, replace(pl, vues=(n,)))
    g.feuille.activer_vue(n)
    g.tout_selectionner()
    assert g.feuille.sel == {p.elements[4].id}


def test_detail_montre_un_autre_dessin(g, monkeypatch):
    """Le cas demandé : rectangle sur la vue générale, le détail montre la galerie."""
    feuille_generale(g)
    choisir(monkeypatch, "Une autre zone")
    tracer_zone(g, (12, 3), (18, 9))
    assert g.canevas() is g.modele and g.detail_attente
    m = g.modele
    m.ajuster()
    a, b = m.pixel((29, 31)), m.pixel((46, -1))
    glisser(m, [a, (a + b) / 2, b])
    assert len(g.projet.planches) == 2 and g.detail_attente is None
    gen, det = (x.vues[0] for x in g.projet.planches)
    assert det.parent == gen.id and det.repere == pytest.approx((12, 3, 18, 9), abs=.2)
    assert abs(det.centre[0] - 37.5) < .3 and {e.id for e in op.visibles(g.projet, det)} == set(ids(g, 4, 7))
    r = rendu.rect_detail(gen, det)  # le repère entoure la zone tracée, pas la galerie
    assert abs(r.width() - 6000 / gen.echelle) < 1


def test_detail_choisi_dans_la_liste_ou_deja_pose(g, monkeypatch):
    feuille_generale(g)
    for e in g.projet.elements[4:7]:
        g.projet.remplacer("elements", e.id, replace(e, groupe="H"))
    choisir(monkeypatch, "Bloc « P10 »")
    tracer_zone(g, (12, 3), (18, 9))
    det = g.projet.planches[1].vues[0]
    assert det.repere and {e.id for e in op.visibles(g.projet, det)} == set(ids(g, 4, 7))
    # le repère se déplace, s'ouvre au double-clic, et s'efface sans supprimer le détail
    c = g.feuille
    g.montrer_planche(g.projet.planches[0].id)
    c.grab()
    r = c.boites["repere:" + det.id]
    bord = c.ecran((r.left(), r.center().y() + 2))
    glisser(c, [bord, bord + QPointF(8, 0), bord + QPointF(30, 0)])
    n = g.projet.planches[1].vues[0]
    assert n.repere[0] > det.repere[0] and n.centre == det.centre
    g.annuler()
    assert g.projet.planches[1].vues[0] == det
    c.grab()
    clic(c, bord)
    QTest.keyClick(c, Qt.Key_Delete)
    libre = g.projet.planches[1].vues[0]
    assert not libre.parent and len(g.projet.planches) == 2
    choisir(monkeypatch, "La vue")
    tracer_zone(g, (1, 1), (6, 6))
    assert len(g.projet.planches) == 2 and g.projet.planches[1].vues[0].parent
    c.grab()
    r = c.boites["repere:" + det.id]
    double(c, c.ecran((r.left(), r.center().y() + 1)))
    assert c.id == g.projet.planches[1].id


def test_copier_coller_entre_plan_et_planche(g):
    p = g.projet
    feuille_generale(g)
    g._ajouter_planche(replace(op.planche_detail(p, PLAN, (0, 0, 5, 5), "Vide"), vues=()))
    g.montrer_modele(PLAN)
    g.modele.choisir(ids(g, 4, 7))
    g.copier()
    g.montrer_planche(p.planches[1].id)
    g.coller()
    v, = p.planches[1].vues
    assert v.cadre == PLAN and len(p.elements) == 7  # vue liée, aucun double
    p.remplacer("elements", p.elements[6].id, replace(p.elements[6], texte="P11"))
    assert [e.texte for e in op.visibles(p, v) if e.texte] == ["P11"]
    # la vue passe à l'autre planche : copie, puis déplacement
    g.copier()
    g.montrer_planche(p.planches[0].id)
    g.coller()
    assert len(p.planches[0].vues) == 2 and p.planches[0].vues[1].id != v.id
    g.couper()
    assert len(p.planches[0].vues) == 1
    g.montrer_planche(p.planches[1].id)
    g.coller()
    assert len(p.planches[1].vues) == 2
    g.envoyer_vue(v.id, p.planches[0].id)
    assert [len(x.vues) for x in p.planches] == [2, 1] and p.planches[0].vues[1].id == v.id
    for _ in range(5):
        g.annuler()
    assert [len(x.vues) for x in p.planches] == [1, 0]


def test_copier_coller_dans_le_plan_et_couper_vers_une_planche(g):
    p, m = g.projet, g.modele
    g.montrer_modele(PLAN)
    m.choisir(ids(g, 4, 7))
    g.copier()
    g.coller()
    assert len(p.elements) == 10 and len(m.sel) == 3 and len({e.id for e in p.elements}) == 10
    g.annuler()
    m.choisir(ids(g, 4, 7))
    g.couper()
    assert len(p.elements) == 4
    feuille_generale(g)
    g.coller()
    assert len(p.elements) == 7 and "plan:Dessin collé" in p.cadres()
    assert p.planches[0].vues[1].cadre == "plan:Dessin collé" and "Coller" not in g.erreurs
    with pytest.raises(ValueError):
        g.feuille.quoi = None
        g.copier()


def test_inserer_et_mettre_sur_planche(g, monkeypatch):
    p = g.projet
    feuille_generale(g)
    choisir(monkeypatch, "Tout l'espace")
    g.inserer_dessin()
    assert len(p.planches[0].vues) == 2 and not p.planches[0].vues[1].caches
    g.montrer_modele(PLAN)
    g.modele.choisir(ids(g, 4, 7))
    choisir(monkeypatch, "Nouvelle")
    g.selection_sur_planche()
    choisir(monkeypatch, "1.")
    g.montrer_modele(PLAN)
    g.modele.choisir(ids(g, 4, 5))
    g.selection_sur_planche()
    assert [len(x.vues) for x in p.planches] == [3, 1]


def test_vraie_echelle_sans_changer_la_planche(g):
    """La vue générale a sa propre barre : 10 m mesurés pour 1000 m réels."""
    p = g.projet
    pl = feuille_generale(g)
    v = pl.vues[0]
    c = g.feuille
    avant = [sur(c, v, q) for q in p.elements[1].points]
    autres = p.elements[4:7]
    g.montrer_modele(PLAN)
    m = g.modele
    m.choisir(ids(g, 0, 4))
    g.vraie_echelle()  # 1000 m proposés par défaut
    for q in ((2, 2), (12, 2)):
        clic(m, m.pixel(q))
    n = p.planches[0].vues[0]
    assert n.cadre == "plan:Vue générale" and m.cadre == n.cadre
    assert n.echelle / v.echelle == pytest.approx(100, rel=.03) and n.dim == v.dim and n.pos == v.pos
    barre = p.elements[3].points
    assert math.dist(*barre) == pytest.approx(1000, rel=1e-6) or abs(math.dist(*barre) - 1000) < 30
    for a, b in zip(avant, (sur(c, n, q) for q in p.elements[1].points)):
        assert (a - b).manhattanLength() < .01  # rien n'a bougé sur la feuille
    assert p.elements[4:7] == autres  # la galerie n'est pas touchée
    g.montrer_planche(p.planches[0].id)
    c.grab()
    assert "nord:" + n.id in c.boites  # toujours un plan
    g.annuler()
    assert p.planches[0].vues[0] == v


def test_separer_garde_les_reperes(g):
    p = g.projet
    pl = feuille_generale(g)
    d = op.planche_detail(p, PLAN, (1, 1, 6, 6), "d", pl.vues[0].id)
    p.planches.append(d)
    r = rendu.rect_detail(pl.vues[0], d.vues[0])
    op.separer(p, ids(g, 0, 4), "Général")
    gen, det = (x.vues[0] for x in p.planches)
    assert gen.cadre == det.cadre == "plan:Général"
    assert rendu.rect_detail(gen, det) == r
    with pytest.raises(ValueError):
        op.separer(p, ids(g, 0, 7), "x")


def test_masquer_dans_une_vue(g):
    p = g.projet
    v = feuille_generale(g).vues[0]
    c = g.feuille
    c.activer_vue(v)
    c.choisir({p.elements[2].id})
    g.masquer_dans_vue()
    assert p.elements[2].id in c.planche().vues[0].caches and len(p.elements) == 7
    c.grab()


def test_infos_saisies_et_fichier(g, tmp_path):
    p = g.projet
    feuille_generale(g)
    p.infos = Infos(developpement="27 789 m", denivele="-900 m")
    op.donner_taille_reelle(p, ids(g, 0, 4), 100, "Général")
    p.enregistrer(str(tmp_path / "a.speleo"))
    q = Projet.ouvrir(str(tmp_path / "a.speleo"))
    assert q.planches == p.planches and q.elements == p.elements and q.infos == p.infos
    rendu.exporter_pdf(q, str(tmp_path / "a.pdf"))
    assert rendu.nombre_echelle(4712.35) == "4 710" and rendu.nombre_echelle(500) == "500"


def test_un_detail_et_sa_planche_ont_le_meme_nom(g, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    p = g.projet
    gen = feuille_generale(g).vues[0]
    p.planches.append(op.planche_detail(p, PLAN, (1, 1, 6, 6), "Zone 2", gen.id))
    p.planches.append(op.planche_detail(p, PLAN, (8, 8, 12, 12), "Zone 3", gen.id))
    g.actualiser()
    noms = lambda: [p.nom_planche(x) for x in p.planches]
    arbre = lambda: [g.arbre.topLevelItem(3).child(i).text(0) for i in range(len(p.planches))]
    assert noms() == ["Vue d'ensemble", "Détail A : Zone 2", "Détail B : Zone 3"]
    assert arbre()[1].startswith("2. Détail A : Zone 2")
    det = p.planches[1]

    def verifier(nom):
        assert noms()[1] == f"Détail A : {nom}" and arbre()[1].startswith(f"2. Détail A : {nom}")
        assert p.planches[1].nom == p.planches[1].vues[0].titre == p.nom_detail(p.planches[1].vues[0]) == nom
        assert noms()[2] == "Détail B : Zone 3"
    # depuis l'arbre, F2 ou le repère ; le préfixe retapé n'est pas doublé
    for id_, saisi, nom in ((det.id, "Les amonts", "Les amonts"), (det.vues[0].id, "Détail A : Galérics", "Galérics")):
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, t=saisi, **k: (t, True))
        g.renommer(id_)
        verifier(nom)
    # depuis le panneau, sur la vue puis sur la planche
    g.montrer_planche(det.id)
    g.montrer_proprietes(p.planches[1].vues[0])
    g._modifier("titre", "Salle")
    g.actualiser()
    verifier("Salle")
    g.montrer_proprietes(p.planches[1])
    g._modifier("nom", "Puits")
    g.actualiser()
    verifier("Puits")
    g._modifier("legende", False)  # le panneau n'est pas périmé : le nom reste
    g.actualiser()
    verifier("Puits")
    # directement sur la feuille
    c = g.feuille
    c.grab()
    t = c.boites["titre:" + det.vues[0].id]
    double(c, c.ecran((t.left() + 5, t.center().y())))
    assert c.editeur.toPlainText() == "Puits"
    QTest.keyClicks(c.editeur, "Siphon")
    QTest.keyClick(c.editeur, Qt.Key_Return)
    verifier("Siphon")
    g.annuler()
    verifier("Puits")
    # la lettre suit l'ordre des feuilles ; une planche ordinaire garde son nom
    p.planches[1], p.planches[2] = p.planches[2], p.planches[1]
    assert noms()[1:] == ["Détail A : Zone 3", "Détail B : Puits"]
    p.renommer(p.planches[0].id, "Général")
    assert noms()[0] == "Général" and p.planches[0].vues[0].titre == "Vue d'ensemble"
