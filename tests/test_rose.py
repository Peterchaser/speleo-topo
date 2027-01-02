"""Rose des vents : chaque azimut est du bon côté, et rien ne sort de sa boîte."""
import math

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter

from speleotopo import rendu


@pytest.mark.parametrize("g", [.5, 1.0])
def test_rose(app, g):
    ecrits = {}

    class Espion(rendu.Peintre):
        def texte(self, x, y, s, h=2.5, *a, angle=0.0, **k):
            t = math.radians(angle)  # centre du texte
            ecrits[s] = (x + h / 2 * math.sin(t) - 20, 20 - (y - h / 2 * math.cos(t)), angle)
            return super().texte(x, y, s, h, *a, angle=angle, **k)
    im = QImage(800, 800, QImage.Format_RGB32)
    im.fill(Qt.white)
    q = QPainter(im)
    q.scale(20, 20)
    rendu._nord(Espion(q), 20, 20, g)
    q.end()
    for azimut, nom in zip(range(0, 360, 45), ("N", "NE", "E", "SE", "S", "SO", "O", "NO")):
        for s in (nom, f"{azimut}°"):
            x, y, angle = ecrits[s]
            assert math.degrees(math.atan2(x, y)) % 360 == pytest.approx(azimut, abs=.01) or azimut == 0 and abs(x) < 1e-6 < y
            assert -90 <= angle % 360 - (360 if angle % 360 > 180 else 0) <= 90  # jamais à l'envers
    r = rendu.RAYON_ROSE * g
    assert not any(im.pixelColor(x, y).lightness() < 200 for x in range(0, 800, 2) for y in range(0, 800, 2)
                   if math.hypot(x / 20 - 20, y / 20 - 20) > r + .05)
