"""PDF dessinés et lecture des textes."""
import math

import numpy as np
import pytest
from PySide6.QtCore import QMarginsF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPageLayout, QPageSize, QPainter, QPainterPath, QPdfWriter, QPen, QPolygonF

from speleotopo import operations as op
from speleotopo import pdfvec, texte
from speleotopo import vectoriser as vec
from speleotopo.modele import Projet, Scan

MM = 72 / 25.4


def faire_pdf(chemin):
    """A4 paysage, en mm : cadre, cartouche, galerie, flèche bleue, tirets, textes."""
    w = QPdfWriter(str(chemin))
    w.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Landscape, QMarginsF(0, 0, 0, 0)))
    w.setResolution(1200)
    q = QPainter(w)
    q.scale(1200 / 25.4, 1200 / 25.4)
    stylo = lambda c="black", e=.3, s=Qt.SolidLine: q.setPen(QPen(QColor(c), e, s, Qt.FlatCap))
    stylo(e=.5)
    q.drawRect(QRectF(8, 8, 281, 194))
    q.drawRect(QRectF(200, 15, 80, 40))
    stylo()
    for dy in (0, 10):
        p = QPainterPath(QPointF(40, 120 + dy))
        p.cubicTo(90, 60 + dy, 130, 170 + dy, 190, 110 + dy)
        q.drawPath(p)
    stylo("#0b86cf", .2)
    q.drawPolyline(QPolygonF([QPointF(100, 122), QPointF(103, 120), QPointF(106, 122)]))
    q.setBrush(QColor("#0b86cf"))
    q.setPen(Qt.NoPen)
    q.drawPolygon(QPolygonF([QPointF(106, 121), QPointF(109, 122), QPointF(106, 123)]))
    q.setBrush(Qt.white)
    stylo(e=.2)
    q.drawEllipse(QPointF(150, 133), 1, 1)
    q.setBrush(Qt.NoBrush)
    stylo("black", .3, Qt.DashLine)
    q.drawLine(QPointF(60, 150), QPointF(90, 150))
    f = QFont("Liberation Sans")
    f.setPixelSize(400)  # réduite ensuite : à 4 pixels, Windows arrondit la position des lettres
    q.setFont(f)
    q.setPen(QColor("black"))
    for x, y, angle, t in ((70, 100, 0, "P12 Étroiture sévère"), (210, 30, 0, "GROTTE FICTIVE"),
                           (120, 160, -30, "VIA LACTEA")):
        q.save()
        q.translate(x, y)
        q.rotate(angle)
        q.scale(.01, .01)
        q.drawText(QPointF(0, 0), t)
        q.restore()
    q.end()
    return chemin.read_bytes()


@pytest.fixture
def pdf(tmp_path, app):
    return faire_pdf(tmp_path / "p.pdf")


def analyse(pdf):
    page = pdfvec.lire(pdf)
    bgr = pdfvec.rendre(pdf, 0, 300, 60e6)
    return vec.depuis_pdf(page, bgr.min(2)), bgr, 300 / 25.4


def test_pdf_lu_exactement(pdf):
    page = pdfvec.lire(pdf)
    assert abs(page.largeur - 297 * MM) < 1 and abs(page.hauteur - 210 * MM) < 1
    r, _, k = analyse(pdf)
    traits = vec.choisir(r)
    parois = [t for t in traits if t.classe == "paroi"]
    assert len(parois) == 2 and all(abs(t.largeur / k - .3) < .02 for t in parois)
    haut = min(parois, key=lambda t: t.points[0][1])
    assert math.dist(haut.points[0], (40 * k, 120 * k)) < .05 * k
    # chaque point est sur la courbe de Bézier d'origine, au vingtième de mm près
    t = np.linspace(0, 1, 20001)[:, None]
    P = [np.array(x, float) for x in ((40, 120), (90, 60), (130, 170), (190, 110))]
    b = (1 - t)**3 * P[0] + 3 * (1 - t)**2 * t * P[1] + 3 * (1 - t) * t**2 * P[2] + t**3 * P[3]
    for p in haut.points:
        assert np.hypot(*(b - np.array(p) / k).T).min() < .05
    bleus = [t for t in traits if t.couleur == "#0b86cf"]
    assert {t.classe for t in bleus} == {"trait", "aplat"}
    assert sum(t.classe == "masque" for t in traits) == 1 and sum(t.classe == "tirets" for t in traits) >= 1


def test_textes_du_pdf_et_cadres(pdf):
    r, bgr, k = analyse(pdf)
    assert [e.exclu for e in r.encadres] == [True]
    textes = {t.texte: t for t in vec.choisir(r) if t.classe == "texte"}
    assert set(textes) == {"P12 Étroiture sévère", "VIA LACTEA"}  # pas le cartouche
    t = textes["P12 Étroiture sévère"]
    assert math.dist(t.points[0], (70 * k, 100 * k)) < .6 * k and abs(t.hauteur / k - 2.9) < .6
    assert abs(textes["VIA LACTEA"].angle + 30) < .5
    xy = np.array([p for t in vec.choisir(r) for p in t.points]) / k
    assert xy.min() > 30 and xy[:, 0].max() < 195  # ni cadre ni cartouche
    # la lecture optique ne double pas un texte déjà connu
    n = sum(t.classe == "texte" for t in r.traits)
    vec.poser_textes(r, texte.lire(bgr, r.epaisseur))
    assert sum(t.classe == "texte" for t in r.traits) == n


def test_image_du_meme_plan(pdf):
    """Même page, mais comme un scan : tout doit être retrouvé à partir des pixels."""
    bgr = pdfvec.rendre(pdf, 0, 300, 60e6)
    k = 300 / 25.4
    r = vec.analyser(bgr.min(2), couleurs=bgr)
    vec.poser_textes(r, texte.lire(bgr, r.epaisseur))
    traits = vec.choisir(r)
    textes = {t.texte: t for t in traits if t.classe == "texte"}
    assert {s.replace(" ", "") for s in textes} == {"P12Étroituresévère", "VIALACTEA"}
    t = next(t for s, t in textes.items() if s.startswith("P12"))
    assert math.dist(t.points[0], (70 * k, 100 * k)) < k and abs(t.hauteur / k - 2.9) < .7
    assert not any(t.classe == "ecriture" for t in traits)  # plus de lettres dessinées
    fleche = [t for t in traits if t.couleur]
    assert fleche and all(int(t.couleur[5:], 16) > int(t.couleur[1:3], 16) + 80 for t in fleche)
    xs = [x / k for t in fleche for x, _ in t.points]
    assert min(xs) < 101 and max(xs) > 108.5  # la pointe y est


def test_page_scannee_n_est_pas_un_dessin(tmp_path, app, pdf):
    from PySide6.QtGui import QImage
    a = pdfvec.rendre(pdf, 0, 100, 1e7)
    im = QImage(a.data, a.shape[1], a.shape[0], a.strides[0], QImage.Format_BGR888)
    w = QPdfWriter(str(tmp_path / "s.pdf"))
    q = QPainter(w)
    q.drawImage(q.viewport(), im)
    q.end()
    p = pdfvec.lire((tmp_path / "s.pdf").read_bytes())
    assert not p.dessinee
    with pytest.raises(ValueError):
        pdfvec.nombre_pages(b"pas un pdf")


def test_pdf_de_speleotopo_relu(tmp_path, app):
    import fabrique
    from speleotopo import rendu, topodroid
    p = Projet()
    r = topodroid.importer(fabrique.grotte(tmp_path / "a.zip"))
    p.ajouter_releve(r.releve, r.elements, r.reperes)
    p.planches.append(op.planche_detail(p, "plan", rendu.emprise(p, "plan"), "x"))
    rendu.exporter_pdf(p, str(tmp_path / "a.pdf"))
    assert pdfvec.lire((tmp_path / "a.pdf").read_bytes()).dessinee


@pytest.mark.parametrize("s,ok", [("P10", 1), ("?", 1), ("E", 1), ("1219(-205)", 1), ("Étoile d'Éric", 1), ("ooo", 0),
                                  ("O", 0), ("oO", 0), ("中文", 0), ("--", 0), ("l", 0), ("R2", 1), ("Ill", 0)])
def test_plausible(s, ok):
    assert texte.plausible(s, .97) == bool(ok)


def test_element_texte_suit_le_calage():
    p = Projet()
    s = Scan("s", "s", "s", (1.0, 0.0, 0.0, 0.0))
    p.scans.append(s)
    p.elements += op.elements_du_scan(p, s, [vec.Trait([(10, 20)], "texte", texte="P8", angle=1.0, hauteur=12),
                                             vec.Trait([(0, 0), (9, 0)], "trait", largeur=2, couleur="#0000ff")])
    e, l = p.elements
    assert e.genre == "texte" and e.texte == "P8" and e.angle == 0 and e.hauteur == 12 and l.trait == 2
    p.recaler_scan("s", op.caler_par_echelle((0, 0), (100, 0), 50, ((0, 0), (10, 0))))  # nord à droite
    e, l = p.elements
    assert abs(e.hauteur - 6) < 1e-9 and abs(e.angle + 90) < 1e-6 and abs(l.trait - 1) < 1e-9


def pdf_brut(contenu: str) -> bytes:
    """PDF minimal en Helvetica, pour choisir exactement comment le texte y est écrit."""
    flux = contenu.encode("latin-1")
    objets = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
              b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 400] /Contents 4 0 R "
              b"/Resources << /Font << /F 5 0 R >> >> >>",
              b"<< /Length %d >>\nstream\n%s\nendstream" % (len(flux), flux),
              b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    d, pos = b"%PDF-1.4\n", []
    for i, o in enumerate(objets, 1):
        pos.append(len(d))
        d += b"%d 0 obj\n%s\nendobj\n" % (i, o)
    x = len(d)
    d += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % p for p in pos)
    return d + b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % x


@pytest.mark.parametrize("angle", [0, 20, 45, 90, -30, -60])
@pytest.mark.parametrize("ecrit", ["(VIA LACTEA) Tj", "[(VIA) -278 (LACTEA)] TJ", "[(V) 20 (I) 35 (A) -300 (L) 40 (ACTEA)] TJ",
                                   "[(V) 0 (I) 0 (A) 0 ( ) 0 (L) 0 (A) 0 (C) 0 (T) 0 (E) 0 (A)] TJ"])
def test_espaces_des_textes_penches(angle, ecrit):
    a, b = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    page = pdfvec.lire(pdf_brut(f"BT /F 12 Tf {a:.5f} {b:.5f} {-b:.5f} {a:.5f} 300 200 Tm {ecrit} ET"))
    (t,) = page.traits
    assert t.texte == "VIA LACTEA" and abs(t.angle + angle) < .1 and math.dist(t.points[0], (300, 200)) < .01


def test_mots_du_pdf():
    for s in ("Cascade de 15 m", "L'Etoile d'Eric", "1048 (-376)", "P 12", "Illimit\xe9 fil"):
        ecrit = s.replace("(", "\\(").replace(")", "\\)")
        (t,) = pdfvec.lire(pdf_brut(f"BT /F 10 Tf 50 50 Td ({ecrit}) Tj ET")).traits
        assert t.texte == s
    deux = pdfvec.lire(pdf_brut("BT /F 10 Tf 50 50 Td (R2) Tj 80 0 Td (P8) Tj 0 -30 Td (E) Tj ET")).traits
    assert [t.texte for t in deux] == ["R2", "P8", "E"]
