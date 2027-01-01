"""Pilote la vraie fenêtre, à la souris et au clavier."""
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox, QMessageBox

import fabrique
from speleotopo import operations as op
from speleotopo.modele import COUPE, PLAN, Projet
from speleotopo.ui import dialogues as dlg
from speleotopo.ui.fenetre import Fenetre


@pytest.fixture
def f(app, monkeypatch):
    monkeypatch.setattr(dlg.Dialogue, "ok", lambda self: True)
    erreurs = []
    for n in ("warning", "critical"):
        monkeypatch.setattr(QMessageBox, n, lambda *a: erreurs.append(a[-1]))
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    w = Fenetre()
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
    f.importer_scan(str(tmp_path / "s.png"))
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
