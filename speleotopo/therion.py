"""Import du squelette depuis un fichier Therion .th (TopoDroid, Ariane Topo...)."""
from __future__ import annotations

import os
import re

from .modele import Releve, Visee
from .topodroid import ErreurImport, Resultat

_NOMS = {"length": "l", "tape": "l", "compass": "a", "bearing": "a", "clino": "p", "gradient": "p",
         "from": "de", "to": "a_", "station": "st"}


def importer(chemin: str, nom_libre=lambda n: n) -> Resultat:
    with open(chemin, encoding="utf-8", errors="replace") as f:
        lignes = f.read().replace("\\\n", " ").splitlines()
    nom, ordre, visees, messages = "", None, [], []
    decl, date, equipe, ext, dedans, surface, doublon = 0.0, "", [], None, False, False, False
    for brut in lignes:
        l = re.sub(r"(^|\s)#.*", "", brut).strip()
        m = re.findall(r'"[^"]*"|\[[^\]]*\]|\S+', l)
        if not m:
            continue
        mot = m[0].lower()
        if mot == "survey" and len(m) > 1 and not nom:
            nom = m[1]
        elif mot in ("centreline", "centerline"):
            dedans, ordre = True, None
        elif mot in ("endcentreline", "endcenterline"):
            dedans = False
        elif not dedans:
            continue
        elif mot == "date" and len(m) > 1:
            date = m[1].replace(".", "-")
        elif mot == "team":
            equipe.append(l[4:].strip().replace('"', ""))
        elif mot == "declination" and len(m) > 1:
            try:
                decl = float(m[1].strip("[]").split()[0])
            except ValueError:
                messages.append("Déclinaison non comprise, 0° utilisé.")
        elif mot == "units" and re.search(r"feet|foot|grad|mils|inch|yard|percent", l, re.I):
            raise ErreurImport("Ce fichier Therion n'est pas en mètres et degrés : pas pris en charge.")
        elif mot == "extend" and len(m) == 2:
            ext = {"left": -1.0, "right": 1.0, "vertical": 0.0}.get(m[1].lower(), ext)
        elif mot == "flags":
            non = False
            for x in m[1:]:
                non = x == "not" or (non and x not in ("surface", "duplicate", "splay"))
                if x == "surface":
                    surface, non = not non, False
                elif x == "duplicate":
                    doublon, non = not non, False
        elif mot == "data":
            ordre = [_NOMS.get(x.lower(), "") for x in m[2:]] if m[1].lower() == "normal" else None
            if ordre is None:
                messages.append(f"Bloc de données « {m[1]} » ignoré.")
            elif not {"de", "a_", "l", "a", "p"} <= set(ordre):
                raise ErreurImport("Ordre des colonnes Therion non pris en charge.")
        elif ordre and len(m) >= len(ordre):
            d = dict(zip(ordre, m))
            try:
                az = 0.0 if d["a"] == "-" else float(d["a"])
                p = {"up": 90.0, "down": -90.0, "-": 0.0}.get(d["p"].lower())
                p = float(d["p"]) if p is None else p
                lon = float(d["l"])
            except ValueError:
                continue
            arrivee = "" if d["a_"] in ("-", ".") else d["a_"]
            if d["de"] in ("-", "."):
                continue
            e = ext if ext is not None else (1.0 if az < 180 else -1.0)
            visees.append(Visee(d["de"], arrivee, lon, az, p, e, surface, doublon))
    if not visees:
        raise ErreurImport("Aucune visée trouvée dans ce fichier Therion.")
    nom = nom_libre(nom or os.path.splitext(os.path.basename(chemin))[0])
    return Resultat(Releve(nom, tuple(visees), date, ", ".join(equipe), decl, "therion"),
                    messages=messages)
