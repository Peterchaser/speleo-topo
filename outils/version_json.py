"""Écrit version.json, que le logiciel installé consulte pour se mettre à jour.

Usage : python outils/version_json.py SpeleoTopo.exe version.json [version]
"""
import hashlib
import json
import pathlib
import re
import sys

racine = pathlib.Path(__file__).resolve().parent.parent
exe, sortie = map(pathlib.Path, sys.argv[1:3])
version = re.search(r'__version__ = "(.+?)"', (racine / "speleotopo/__init__.py").read_text("utf-8"))[1]
nouveautes = re.search(rf"^## {re.escape(version)}\n(.*?)(?=^## |\Z)", (racine / "NOUVEAUTES.md").read_text("utf-8"),
                       re.S | re.M)
if not nouveautes:
    sys.exit(f"NOUVEAUTES.md ne décrit pas la version {version}")
donnees = exe.read_bytes()
sortie.write_text(json.dumps({
    "version": sys.argv[3] if len(sys.argv) > 3 else version, "fichier": exe.name, "taille": len(donnees),
    "sha256": hashlib.sha256(donnees).hexdigest(), "nouveautes": nouveautes[1].strip()},
    ensure_ascii=False, indent=1), "utf-8")
