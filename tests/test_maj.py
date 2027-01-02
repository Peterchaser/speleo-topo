import functools
import hashlib
import http.server
import json
import os
import threading

import pytest
from PySide6.QtCore import QEventLoop, QTimer

from speleotopo import maj


@pytest.fixture
def serveur(tmp_path, app):
    d = tmp_path / "serveur"
    d.mkdir()

    class Muet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Muet, directory=str(d)))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield d, f"http://127.0.0.1:{s.server_port}/"
    s.shutdown()


def publier(d, version="99.0", contenu=b"nouveau" * 50000, **k):
    (d / "SpeleoTopo.exe").write_bytes(contenu)
    a = {"version": version, "fichier": "SpeleoTopo.exe", "taille": len(contenu),
         "sha256": hashlib.sha256(contenu).hexdigest(), "nouveautes": "- test"} | k
    (d / "version.json").write_text(json.dumps(a))
    return a


def attendre(m, action):
    boucle, recu = QEventLoop(), []
    for nom in ("disponible", "a_jour", "echec", "pret"):
        getattr(m, nom).connect(lambda *a, n=nom: (recu.append((n, *a)), boucle.quit()))
    QTimer.singleShot(8000, boucle.quit)
    action()
    if not recu:
        boucle.exec()
    return recu[0] if recu else None


def verifier(url):
    m = maj.MiseAJour(adresse=url)
    return attendre(m, m.verifier)


def test_verifier(serveur):
    d, url = serveur
    r = verifier(url)
    assert r[0] == "echec"  # rien de publié
    publier(d)
    r = verifier(url)
    assert r[1]["version"] == "99.0"
    for v in (maj.__version__, "0.0.9") * 5:  # même version, ou plus ancienne
        publier(d, v)
        r = verifier(url)
        assert r == ("a_jour",)


def test_telecharger_et_remplacer(serveur, tmp_path):
    d, url = serveur
    a = publier(d)
    exe = tmp_path / "SpeleoTopo.exe"
    exe.write_bytes(b"vieux")
    m = maj.MiseAJour(adresse=url)
    assert attendre(m, lambda: m.telecharger(a, str(exe) + ".nouveau"))[0] == "pret"
    maj.remplacer(str(exe), str(exe) + ".nouveau")
    assert exe.read_bytes().startswith(b"nouveau") and (tmp_path / "SpeleoTopo.exe.ancien").read_bytes() == b"vieux"
    maj.nettoyer(str(exe))
    assert sorted(x.name for x in tmp_path.iterdir()) == ["SpeleoTopo.exe", "serveur"]


@pytest.mark.parametrize("faux", [{"sha256": "0" * 64}, {"taille": 10}, {"taille": 10**6}, {"fichier": "absent.exe"}])
def test_fichier_abime_refuse(serveur, tmp_path, faux):
    d, url = serveur
    a = publier(d, **faux)
    m = maj.MiseAJour(adresse=url)
    cible = tmp_path / "x.nouveau"
    assert attendre(m, lambda: m.telecharger(a, str(cible)))[0] == "echec"
    assert not cible.exists()


@pytest.mark.parametrize("faux", [{"fichier": "../x.exe"}, {"fichier": "http://ailleurs/x.exe"}, {"version": "dernière"},
                                  {"sha256": "abc"}, {"taille": -1}, {"taille": 10**12}])
def test_annonce_non_conforme(tmp_path, faux):
    a = publier(tmp_path, **faux)
    with pytest.raises(ValueError):
        maj.lire_annonce(json.dumps(a).encode())
    with pytest.raises(ValueError):
        maj.lire_annonce(b"<html>404</html>")


def test_remplacement_impossible_remet_l_ancien(tmp_path):
    exe = tmp_path / "a.exe"
    exe.write_bytes(b"vieux")
    with pytest.raises(OSError):
        maj.remplacer(str(exe), str(tmp_path / "absent"))
    assert exe.read_bytes() == b"vieux" and len(os.listdir(tmp_path)) == 1


def test_ancien_encore_ouvert(tmp_path, monkeypatch):
    """« WinError 5 : accès refusé » : le .ancien de la mise à jour d'avant tourne encore."""
    exe, bloques, vrai = tmp_path / "a.exe", {str(tmp_path / "a.exe.ancien")}, os.unlink

    def unlink(f, *a, **k):
        if str(f) in bloques:
            raise PermissionError(5, "Accès refusé")
        vrai(f, *a, **k)
    monkeypatch.setattr(os, "unlink", unlink)
    (tmp_path / "a.exe.ancien").write_bytes(b"tres vieux")
    for tour in (b"v2", b"v3"):  # plusieurs mises à jour de suite
        avant = exe.read_bytes() if exe.exists() else b"v1"
        exe.write_bytes(avant)
        (tmp_path / "a.exe.nouveau").write_bytes(tour)
        maj.remplacer(str(exe), str(exe) + ".nouveau")
        assert exe.read_bytes() == tour and (tmp_path / "a.exe.ancien2").read_bytes() == avant
    bloques.clear()
    maj.nettoyer(str(exe))
    assert os.listdir(tmp_path) == ["a.exe"]
    bloques |= {f"{exe}.ancien{n}" for n in maj._RANGS}
    for f in bloques:
        open(f, "wb").close()
    with pytest.raises(OSError, match="encore ouvertes"):
        maj.remplacer(str(exe), str(exe) + ".nouveau")
    assert exe.read_bytes() == b"v3"


def test_numero():
    assert maj.numero("0.10.0") > maj.numero("0.9.3")
