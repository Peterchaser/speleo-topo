import math
import time
from dataclasses import replace

import pytest

import fabrique
from speleotopo import operations as op
from speleotopo import rendu, reseau, therion, topodroid
from speleotopo.modele import COUPE, PLAN, Element, ErreurFichier, Lien, Projet, Releve, Scan, Visee


def proche(a, b, tol=1e-3):
    return all(abs(x - y) < tol for x, y in zip(a, b, strict=True))


def rel(nom, *v, **k):
    return Releve(nom, tuple(Visee(*x) for x in v), **k)


def importe(p, tmp, nom="Demo", **k):
    r = topodroid.importer(fabrique.grotte(tmp / f"{nom}.zip", nom, **k), p.nom_libre)
    p.ajouter_releve(r.releve, r.elements, r.reperes)
    return r


# --- réseau ---
def test_position_simple():
    r = reseau.calculer([rel("A", ("0", "1", 10, 90, 0), ("1", "2", 10, 0, -30))], [], [])
    assert proche(r.pos["A:2"], (10, 10 * math.cos(math.pi / 6), -5))
    assert r.developpement == 20 and abs(r.denivele - 5) < 1e-9


def test_declinaison():
    r = reseau.calculer([rel("A", ("0", "1", 10, 80, 0), declinaison=10)], [], [])
    assert proche(r.pos["A:1"], (10, 0, 0))


def test_boucle_repartie_selon_la_longueur():
    r = reseau.calculer([rel("A", ("0", "1", 10, 0, 0), ("1", "2", 10, 90, 0), ("2", "3", 10, 180, 0),
                             ("3", "0", 11, 270, 0))], [], [])
    (b,) = r.boucles
    assert abs(b.ecart - 1) < 1e-6 and abs(b.longueur - 41) < 1e-6
    # l'écart d'1 m vers l'ouest est réparti sur les visées : chacune reçoit longueur/41
    assert proche(r.pos["A:1"], (10 / 41, 10, 0))
    assert proche(r.pos["A:3"], (11 - 11 / 41, 0, 0))


def test_raccord_place_le_deuxieme_releve():
    a, b = rel("A", ("0", "1", 10, 90, 0)), rel("B", ("x", "y", 5, 0, 0))
    r = reseau.calculer([a, b], [Lien("A:1", "B:x")], [])
    assert proche(r.pos["B:y"], (10, 5, 0)) and r.composantes == 1
    assert reseau.calculer([a, b], [], []).composantes == 2


def test_deformation_exacte_sur_translation_et_rotation():
    p = [(0, 0), (10, 0), (20, 5), (30, 5)]
    assert proche(reseau.deformer([(3, 4)], p, [(x + 7, y - 2) for x, y in p])[0], (10, 2))
    assert proche(reseau.deformer([(3, 4)], p, [(-y, x) for x, y in p])[0], (-4, 3))


def test_deformation_identique_par_paquets():
    import random
    rnd = random.Random(3)
    p = [(rnd.uniform(0, 900), rnd.uniform(0, 900)) for _ in range(400)]
    q = [(x + y / 50, y - x / 70) for x, y in p]
    pts = [(rnd.uniform(0, 900), rnd.uniform(0, 900)) for _ in range(450)]
    ensemble = reseau.deformer(pts, p, q)
    for i in (0, 130, 449):  # seul ou en paquet : même résultat
        assert proche(ensemble[i], reseau.deformer([pts[i]], p, q)[0], 1e-9)


def test_gros_reseau_rapide():
    """60 km, 12 000 visées, 300 boucles."""
    v = [(f"{g}.{i}", f"{g}.{i + 1}", 5, 90 + 40 * math.sin(i / 7), 0) for g in range(20) for i in range(600)]
    v += [(f"{g}.{i}", f"{g + 1}.{i}", 20, 0, 0) for g in range(19) for i in range(0, 600, 38)]
    t = time.time()
    r = reseau.calculer([rel("A", *v)], [], [])
    assert time.time() - t < 20 and len(r.boucles) > 250 and r.developpement > 60000


# --- TopoDroid ---
@pytest.mark.parametrize("auto", [True, False])
def test_import_topodroid(tmp_path, auto):
    p = Projet()
    r = importe(p, tmp_path, auto_stations=auto)
    assert sum(bool(v.a) for v in r.releve.visees) == 8 and len(p.reseau.rayons) == 16
    assert r.releve.date == "2026-12-28" and r.releve.commentaire == "essai, (fictif)"
    assert set(p.cadres()) == {PLAN, COUPE, "section Demo x1"}
    types = {(e.genre, e.type) for e in p.elements}
    assert {("ligne", "paroi"), ("ligne", "puits"), ("aire", "eau"), ("aire", "blocs"), ("point", "eau"),
            ("texte", "texte"), ("point", "photo"), ("point", "autre")} <= types
    # « 2,2 m » à gauche de la station 0 : le croquis est bien posé sur le squelette
    paroi = next(e for e in p.elements if e.cadre == PLAN and e.type == "paroi")
    assert abs(math.dist(paroi.points[0], p.reseau.pos["Demo:0"][:2]) - 2.2) < 1e-3
    sol = next(e for e in p.elements if e.cadre == COUPE and e.type == "paroi")
    fin = p.reseau.positions(COUPE)["Demo:8"]
    assert proche(sol.points[-1], (fin[0], fin[1] - 1.5), 2e-2)


def test_croquis_suit_la_declinaison(tmp_path):
    p = Projet()
    importe(p, tmp_path, decl=7.5)
    paroi = next(e for e in p.elements if e.cadre == PLAN and e.type == "paroi")
    s0, s1 = p.reseau.pos["Demo:0"], p.reseau.pos["Demo:1"]
    a = math.atan2(paroi.points[0][0] - s0[0], paroi.points[0][1] - s0[1])
    b = math.atan2(s1[0] - s0[0], s1[1] - s0[1])
    assert abs(math.degrees((b - a) % (2 * math.pi)) - 90) < 1  # toujours perpendiculaire


def test_mesures_repetees_et_statuts(tmp_path):
    v = [("0", "1", 10, 359, 0, 1, 0, 0, 0, ""), ("", "", 10, 1, 0, 1, 0, 1, 0, ""),
         ("1", "2", 5, 90, 0, -1, 2, 0, 0, 'dit \x1bgrand\x1b'), ("2", "3", 5, 90, 0, 1, 0, 0, 1, "supprimée")]
    r = topodroid.importer(fabrique.archive(tmp_path / "a.zip", "a", v, []))
    a, b = r.releve.visees
    assert abs(a.azimut % 360) < 1e-6 or abs(a.azimut - 360) < 1e-6
    assert b.doublon and b.extension == -1 and b.commentaire == 'dit "grand"'


def test_croquis_tronque_ne_perd_pas_tout(tmp_path):
    d = fabrique.tdr(1, [fabrique.ligne("wall", [(0, 0), (1, 1)])] * 3)
    els, _, _, complet = topodroid.lire_tdr(d[:-60], PLAN, "a")
    assert not complet and len(els) >= 2


def test_bezier():
    d = fabrique.tdr(1, [fabrique.ligne("wall", [(0, 0), (10, 0, (0, 5), (10, 5))])])
    (e,), *_ = topodroid.lire_tdr(d, PLAN, "a")
    assert len(e.points) == 7 and abs(e.points[3][1] - 3.75) < 1e-4


def test_mauvaise_archive(tmp_path):
    (tmp_path / "x.zip").write_bytes(b"rien")
    with pytest.raises(topodroid.ErreurImport):
        topodroid.importer(str(tmp_path / "x.zip"))


def test_import_therion_ariane(tmp_path):
    (tmp_path / "a.th").write_text('''encoding utf-8
survey test -title "x"
  centreline
    date 2026.12.01
    declination 2.0 degrees
    station 0 "entrée" entrance
    data normal from to length compass clino
    0 1 10.0 88.0 0.0
    1 2 5.0 - down
    flags duplicate
    1 3 4 0 0
    1 - 2 0 0
  endcentreline
endsurvey''')
    r = therion.importer(str(tmp_path / "a.th"))
    p = Projet()
    p.ajouter_releve(r.releve)
    assert proche(p.reseau.pos["test:2"], (10, 0, -5)) and p.reseau.developpement == 15


# --- combinaison ---
def test_ajout_ulterieur_se_combine(tmp_path):
    p = Projet()
    importe(p, tmp_path)
    avant = [e for e in p.elements]
    importe(p, tmp_path, "Suite", cap=150)
    p.raccorder("Demo:8", "Suite:0")
    assert [e for e in p.elements if e.releve == "Demo"] == avant  # l'existant n'a pas bougé
    assert p.reseau.composantes == 1
    paroi = next(e for e in p.elements if e.releve == "Suite" and e.cadre == PLAN)
    assert abs(math.dist(paroi.points[0], p.reseau.pos["Demo:8"][:2]) - 2.2) < 1e-3


def test_annuler_refaire(tmp_path):
    p = Projet()
    p.memoriser()
    importe(p, tmp_path)
    n = len(p.elements)
    assert p.annuler() and not p.elements and not p.reseau.pos
    assert p.refaire() and len(p.elements) == n and p.reseau.pos
    assert not p.refaire()


def test_enregistrer_ouvrir(tmp_path):
    p = Projet()
    importe(p, tmp_path)
    p.images["s.png"] = b"image"
    p.scans.append(Scan("s", "s", "s.png"))
    p.planches.append(op.planche_squelette(p))
    f = str(tmp_path / "p.speleo")
    p.enregistrer(f)
    q = Projet.ouvrir(f)
    assert q._etat()[:2] == p._etat()[:2] and q.reseau.pos == p.reseau.pos and q.images == p.images
    (tmp_path / "faux.speleo").write_bytes(b"non")
    with pytest.raises(ErreurFichier):
        Projet.ouvrir(str(tmp_path / "faux.speleo"))


# --- scans ---
def test_calage_echelle_et_nord():
    t = op.caler_par_echelle((100, 500), (300, 500), 50, ((0, 0), (10, 0)))  # le nord pointe à droite
    s = Scan("s", "s", "s", t)
    assert proche(op.pixel_vers_monde(s, (100, 500)), (0, 0))
    assert proche(op.pixel_vers_monde(s, (300, 500)), (0, 50))  # donc la barre va vers le nord
    assert proche(op.pixel_vers_monde(s, (100, 300)), (-50, 0))  # et le haut de l'image est l'ouest
    assert proche(op.monde_vers_pixel(s, (0, 50)), (300, 500))


def test_calage_points():
    t, e = op.caler_par_points([(0, 0), (100, 0), (0, 100)], [(5000, 5000), (5050, 5000), (5000, 4950)])
    assert e < 1e-6 and proche(op.pixel_vers_monde(Scan("", "", "", t), (200, 100)), (5100, 4950))


def test_cheminement_altitudes_prolongement_et_boucle():
    p = Projet()
    nom = op.ajouter_cheminement(p, [(0, 0), (10, 0), (20, 0)], {0: 100, 2: 80})
    assert proche(p.reseau.pos[f"{nom}:1"], (10, 0, 90)) and proche(p.reseau.pos[f"{nom}:2"], (20, 0, 80))
    op.ajouter_cheminement(p, [(20, 0), (20, 10)], {}, depart=f"{nom}:2")
    assert len(p.releves) == 1 and proche(p.reseau.pos[f"{nom}:3"], (20, 10, 80))
    op.ajouter_cheminement(p, [(20, 10), (0, 10), (0, 0)], {}, depart=f"{nom}:3", arrivee=f"{nom}:0")
    assert len(p.reseau.boucles) == 1 and p.reseau.boucles[0].ecart < 1e-6


def test_scan_suit_son_squelette():
    p = Projet()
    p.ajouter_releve(rel("A", ("0", "1", 10, 0, 0)))
    p.scans.append(Scan("s", "s", "s", (1, 0, 0, 0)))
    nom = op.ajouter_cheminement(p, [(0, 0), (10, 0)], scan_id="s")
    assert p.scans[0].releve == nom
    p.raccorder("A:1", f"{nom}:0")
    assert proche(op.pixel_vers_monde(p.scans[0], (10, 0)), p.reseau.pos[f"{nom}:1"][:2])


# --- planches ---
def test_choix_du_format_et_de_l_echelle():
    assert rendu.choisir_page(10, 5)[0] == "A3"
    f, _, e = rendu.choisir_page(100, 60, echelle=200)
    assert e == 200 and f in ("A2", "A1")
    f, _, e = rendu.choisir_page(9000, 5000, "A4")
    assert f == "A4" and e >= 25000
    f, _, e = rendu.choisir_page(5000, 3000, echelle=100)  # ne tient pas : échelle réduite, pas de débordement
    assert f == "A0" and e > 100


def test_details_reperes(tmp_path):
    p = Projet()
    importe(p, tmp_path)
    p.planches.append(op.planche_squelette(p))
    v = p.planches[0].vues[0]
    zone = (v.centre[0] - 10, v.centre[1] - 8, v.centre[0] + 10, v.centre[1] + 8)
    assert op.parent_par_defaut(p, PLAN, zone) == v.id
    p.planches.append(op.planche_detail(p, PLAN, zone, "Salle", v.id, echelle=100))
    d = p.planches[1].vues[0]
    assert p.reperes_details() == {d.id: "A"}
    r = rendu.rect_detail(v, d)
    assert abs(r.width() - 20000 / v.echelle) < 1e-6 and abs(r.center().x() - rendu.rect_vue(v).center().x()) < 1e-6


def test_pdf(tmp_path, app):
    from PySide6.QtPdf import QPdfDocument
    p = Projet()
    importe(p, tmp_path)
    p.elements.append(Element("c", "cote", "cote", ((0, 0), (10, 0))))
    p.elements.append(Element("f", "fleche", "fleche", ((0, 0), (10, 9)), texte="Étroiture\nsévère"))
    p.planches.append(op.planche_squelette(p))
    b = rendu.emprise(p, PLAN)
    p.planches.append(replace(op.planche_detail(p, PLAN, b, "Tout", p.planches[0].vues[0].id, "A4")))
    f = str(tmp_path / "x.pdf")
    rendu.exporter_pdf(p, f)
    d = QPdfDocument()
    assert d.load(f) == QPdfDocument.Error.None_ and d.pageCount() == 2
    assert abs(d.pagePointSize(0).width() - 420 / 25.4 * 72) < 1.5
    assert abs(min(d.pagePointSize(1).width(), d.pagePointSize(1).height()) - 210 / 25.4 * 72) < 1.5


def test_nom_topodroid_conserve(tmp_path):
    from speleotopo.symboles import AIRES, LIGNES, POINTS, TABLES, _ALIAS
    p = Projet()
    importe(p, tmp_path)
    e = next(e for e in p.elements if e.type == "autre")
    assert e.origine == "bidule"
    for g, noms in _ALIAS.items():  # aucune traduction vers un symbole inexistant
        assert set(noms.values()) <= set(TABLES[g])
    for x in LIGNES.values():
        assert not x[4].startswith("s:") or x[4][2:] in POINTS
    for c, (_, _, motif) in AIRES.items():
        assert motif in POINTS or motif in ("hachures", "croise", "plein", "noir")
