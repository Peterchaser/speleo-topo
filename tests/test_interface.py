"""Pilote la vraie fenêtre, à la souris et au clavier."""
import os

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox, QMessageBox

import fabrique
from speleotopo import operations as op
from speleotopo.modele import COUPE, PLAN, Projet
from speleotopo.ui import dialogues as dlg
from speleotopo.ui.fenetre import Fenetre
from speleotopo.ui.vectorisation import DialogueVectorisation


@pytest.fixture
def f(app, monkeypatch):
    monkeypatch.setattr(dlg.Dialogue, "ok", lambda self: True)
    erreurs = []
    for n in ("warning", "critical"):
        monkeypatch.setattr(QMessageBox, n, lambda *a: erreurs.append(a[-1]))
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    monkeypatch.setattr(Fenetre, "_demander", lambda self, b: None)  # « Plus tard »
    w = Fenetre()
    w.resize(*map(int, os.environ.get("TAILLE", "1400x880").split("x")))
    w.erreurs = erreurs
    w.show()
    app.processEvents()
    yield w
    w.projet.modifie = False
    w.close()
    assert not erreurs


def clic(c, p, bouton=Qt.LeftButton):
    QTest.mouseClick(c, bouton, Qt.NoModifier, QPoint(round(p.x()), round(p.y())))


def glisser(c, points):
    pts = [QPoint(round(p.x()), round(p.y())) for p in points]
    QTest.mousePress(c, Qt.LeftButton, Qt.NoModifier, pts[0])
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QMouseEvent
    for p in pts[1:]:  # QTest.mouseMove ne transmet pas le bouton enfoncé
        c.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, QPointF(p), c.mapToGlobal(QPointF(p)), Qt.NoButton,
                                     Qt.LeftButton, Qt.NoModifier))
    QTest.mouseRelease(c, Qt.LeftButton, Qt.NoModifier, pts[-1])


def test_dessiner_modifier_annuler(f):
    m = f.modele
    f.activer("ligne", "paroi")
    for p in ((-10, 0), (0, 5), (10, 0)):
        clic(m, m.pixel(p))
    clic(m, m.pixel((10, 0)), Qt.RightButton)
    (e,) = f.projet.elements
    assert e.genre == "ligne" and len(e.points) == 3
    f.activer("ligne", "paroi")  # main levée, départ accroché au bout de la première
    glisser(m, [m.pixel((10 + i, -i * .5)) for i in range(0, 9)])
    assert len(f.projet.elements) == 2 and f.projet.elements[1].points[0] == e.points[-1]
    f.activer("point", "stalagmite")
    clic(m, m.pixel((0, -8)))
    assert f.projet.elements[-1].type == "stalagmite"
    f.activer("selection")
    clic(m, m.pixel((0, -8)))
    assert f.selection.type == "stalagmite"
    avant = f.selection.points[0]
    glisser(m, [m.pixel(avant), m.pixel((avant[0] + 2, avant[1])), m.pixel((avant[0] + 5, avant[1]))])
    assert abs(f.projet.elements[-1].points[0][0] - avant[0] - 5) < .2
    f.annuler()
    assert f.projet.elements[-1].points[0] == avant
    clic(m, m.pixel(avant))
    QTest.keyClick(m, Qt.Key_Delete)
    assert len(f.projet.elements) == 2
    f.annuler()
    assert len(f.projet.elements) == 3


def test_parcours_complet(f, tmp_path, app):
    f.importer_topodroid(fabrique.grotte(tmp_path / "a.zip", "Demo"))
    assert f.projet.infos.titre == "Demo"
    f.nouvelle_planche(PLAN)
    assert f.canevas() is f.feuille
    c, v = f.feuille, f.projet.planches[0].vues[0]
    f.activer("zone")
    centre = QPointF(v.pos[0] + v.dim[0] / 2, v.pos[1] + v.dim[1] / 2)
    ecran = lambda dx, dy: c.haut + (centre + QPointF(dx, dy)) * c.z
    glisser(c, [ecran(-30, -20), ecran(0, 0), ecran(30, 20)])
    assert len(f.projet.planches) == 2
    d = f.projet.planches[1].vues[0]
    assert d.parent == v.id and d.echelle < v.echelle
    # annotations sur la feuille
    f.demander_texte = lambda *a: "Passage bas"
    f.activer("fleche")
    clic(c, c.haut + QPointF(100, 100) * c.z)
    clic(c, c.haut + QPointF(130, 80) * c.z)
    f.activer("cote")
    clic(c, c.haut + QPointF(d.pos[0] + 20, d.pos[1] + 20) * c.z)
    clic(c, c.haut + QPointF(d.pos[0] + 60, d.pos[1] + 20) * c.z)
    a, b = f.projet.planches[1].annotations
    assert a.texte == "Passage bas"
    lu = float(b.texte.split()[0].replace(",", "."))
    assert abs(lu - 40 * d.echelle / 1000) < .3
    # propriétés : changer le format depuis le panneau
    f.montrer_proprietes(f.feuille.planche())
    combo = f.props.widget().findChildren(QComboBox)[0]
    combo.setCurrentIndex(combo.findData("A2"))
    combo.activated.emit(combo.currentIndex())
    app.processEvents()
    assert f.feuille.planche().format == "A2"
    pdf, sauve = tmp_path / "s.pdf", tmp_path / "s.speleo"
    f.exporter_pdf(str(pdf))
    assert pdf.read_bytes()[:4] == b"%PDF"
    f.projet.enregistrer(str(sauve))
    assert len(Projet.ouvrir(str(sauve)).planches) == 2


def test_scan_calage_et_squelette(f, tmp_path, monkeypatch):
    from PySide6.QtGui import QImage
    im = QImage(400, 300, QImage.Format_RGB32)
    im.fill(Qt.white)
    im.save(str(tmp_path / "s.png"))
    monkeypatch.setattr(DialogueVectorisation, "ok", lambda self: False)  # « garder l'image seule »
    f.importer_scan(str(tmp_path / "s.png"))
    assert not f.projet.elements
    m = f.modele
    f.caler_echelle()  # 50 m par défaut
    s = f.projet.scans[0]
    for px in ((100, 200), (300, 200)):
        clic(m, m.pixel(op.pixel_vers_monde(s, px)))
    s = f.projet.scans[0]
    a, b = op.pixel_vers_monde(s, (100, 200)), op.pixel_vers_monde(s, (300, 200))
    assert abs(b[0] - a[0] - 50) < .5 and abs(b[1] - a[1]) < .5
    f.activer("cheminement")
    for px in ((50, 50), (150, 100), (250, 250)):
        clic(m, m.pixel(op.pixel_vers_monde(s, px)))
    QTest.keyClick(m, Qt.Key_Return)
    assert len(f.projet.reseau.pos) == 3 and f.projet.scans[0].releve == "scan"


def test_ajout_et_raccord(f, tmp_path, monkeypatch):
    f.importer_topodroid(fabrique.grotte(tmp_path / "a.zip", "Demo"))
    monkeypatch.setattr(dlg.DialogueRaccord, "valeurs", lambda self: ("Demo:8", "Suite:0"))
    f.importer_topodroid(fabrique.grotte(tmp_path / "b.zip", "Suite", cap=140))
    assert f.projet.reseau.composantes == 1
    f.montrer_modele(COUPE)
    f.editer_releve("Demo")
    f.supprimer_releve = None
    f.annuler()
    f.annuler()
    f.annuler()
    f.annuler()


def test_scan_vectorise_selection_et_calage(f, tmp_path, monkeypatch):
    import cv2

    from test_vectoriser import plan
    cv2.imwrite(str(tmp_path / "p.png"), plan(0)[0])

    def valider(d):
        d.attendre()
        d.apercu.grab()
        d.basculer((1100, 600))  # bascule le renvoi, puis le remet
        d.basculer((1100, 600))
        return True
    monkeypatch.setattr(DialogueVectorisation, "ok", valider)
    f.importer_scan(str(tmp_path / "p.png"))
    n = len(f.projet.elements)
    assert n >= 12 and f.projet.scans[0].opacite == .25
    m, s = f.modele, f.projet.scans[0]
    # rectangle autour des écritures, puis suppression
    f.activer("selection")
    a, b = (m.pixel(op.pixel_vers_monde(s, q)) for q in ((640, 240), (960, 372)))
    glisser(m, [a, (a + b) / 2, b])
    assert f.selection.genre == "texte" and f.selection.texte.replace(" ", "") == "P12CASCADE"
    nb = 1
    m.grab()
    QTest.keyClick(m, Qt.Key_Delete)
    assert len(f.projet.elements) == n - nb
    # changer le type de plusieurs éléments à la fois
    a, b = (m.pixel(op.pixel_vers_monde(s, q)) for q in ((875, 290), (960, 900)))
    glisser(m, [a, (a + b) / 2, b])
    ids = {e.id for e in f.selection}
    f._modifier_lot("releve", "")
    assert len(ids) == 3
    # calage : le dessin prend sa taille réelle avec le scan
    f.caler_echelle()
    for px in ((300, 1000), (700, 1000)):
        clic(m, m.pixel(op.pixel_vers_monde(s, px)))
    s2 = f.projet.scans[0]
    xs = [x for e in f.projet.elements if e.type == "paroi" for x, _ in e.points]
    assert abs((max(xs) - min(xs)) - 1240 * 50 / 400) < 2 and s2.transfo != s.transfo
    f.nouvelle_planche(PLAN)  # sans squelette : le dessin sert de vue d'ensemble
    assert f.projet.planches[0].vues[0].dessin
    f._couleurs_topodroid(True)
    f.montrer_modele(PLAN)
    m.grab()


def test_mise_a_jour_enregistre_avant_de_remplacer(f, tmp_path, monkeypatch):
    from speleotopo import maj
    exe, nouveau = tmp_path / "S.exe", tmp_path / "S.exe.nouveau"
    exe.write_bytes(b"vieux")
    nouveau.write_bytes(b"neuf")
    relances = []
    monkeypatch.setattr(maj, "relancer", lambda *a: relances.append(a))
    monkeypatch.setattr(f, "_abandon_permis", lambda: False)  # l'utilisateur renonce
    f._basculer_maj(str(exe), str(nouveau))
    assert exe.read_bytes() == b"vieux" and not nouveau.exists() and not relances
    nouveau.write_bytes(b"neuf")
    monkeypatch.setattr(f, "_abandon_permis", lambda: True)
    f.projet.chemin = "grotte.speleo"
    f._basculer_maj(str(exe), str(nouveau))
    assert exe.read_bytes() == b"neuf" and relances == [(str(exe), ["grotte.speleo"])]


def test_import_pdf_dessine(f, tmp_path, monkeypatch):
    from test_textes_pdf import faire_pdf
    chemin = tmp_path / "plan.pdf"
    faire_pdf(chemin)
    monkeypatch.setattr(DialogueVectorisation, "ok", lambda d: (d.attendre(), d.apercu.grab(), True)[-1])
    f.importer_scan(str(chemin))
    textes = {e.texte: e for e in f.projet.elements if e.genre == "texte"}
    assert set(textes) == {"P12 Étroiture sévère", "VIA LACTEA"}
    assert any(e.couleur == "#0b86cf" for e in f.projet.elements) and f.projet.scans[0].source
    # un clic sur le texte le sélectionne, et son contenu se modifie
    m, e = f.modele, textes["P12 Étroiture sévère"]
    f.activer("selection")
    clic(m, m.pixel((e.points[0][0] + 3 * e.hauteur, e.points[0][1] + e.hauteur / 2)))
    assert f.selection.id == e.id
    f._modifier("texte", "P15")
    assert any(x.texte == "P15" for x in f.projet.elements)
    f.projet.enregistrer(str(tmp_path / "p.speleo"))
    q = Projet.ouvrir(str(tmp_path / "p.speleo"))
    assert q.scans[0].source in q.images and q.elements == f.projet.elements
