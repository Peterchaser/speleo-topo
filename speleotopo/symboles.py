"""Bibliothèque de symboles, tracés en millimètres papier (y vers le bas).

Tracé : M x,y  L x,y  C x1,y1,x2,y2,x,y  Z  O cx,cy,r (cercle). Un tracé par
couleur et remplissage. Inspiré des plans de la Société québécoise de
spéléologie ; changer la convention = changer ce seul fichier.
"""
NOIR, BLEU, BRUN, GRIS, ROUGE = "#111111", "#1f6fb5", "#7a5230", "#777777", "#b3261e"

# code: (libellé, [(tracé, couleur, rempli), ...])
POINTS = {
    "bloc": ("Bloc", [("M-1.4,.9 L-1.1,-.7 L.3,-1.2 L1.4,-.3 L1.1,1 Z M-1.1,-.7 L.2,-.1 L1.4,-.3 M.2,-.1 L.1,1", NOIR, 0)]),
    "eboulis": ("Éboulis", [("M-1.4,1 L-1,-.1 L-.2,.9 Z M.1,1 L.7,0 L1.4,1 Z M-.5,-.3 L.1,-1.2 L.6,-.3 Z", NOIR, 0)]),
    "galets": ("Galets", [("O-.8,.5,.5 O.5,.6,.6 O-.1,-.6,.55", NOIR, 0)]),
    "sable": ("Sable", [("O-.9,.5,.12 O0,.7,.12 O.8,.3,.12 O-.4,-.3,.12 O.5,-.6,.12 O-.9,-.8,.12", NOIR, 1)]),
    "argile": ("Argile", [("M-1.3,-.4 L-.3,-.4 M.2,-.4 L1.2,-.4 M-.8,.4 L.6,.4", BRUN, 0)]),
    "stalactite": ("Stalactite", [("M-.9,-1.2 L.9,-1.2 M0,-1.2 L0,1.2", NOIR, 0)]),
    "stalagmite": ("Stalagmite", [("M-.9,1.2 L.9,1.2 M0,1.2 L0,-1.2", NOIR, 0)]),
    "colonne": ("Colonne", [("M-.9,-1.2 L.9,-1.2 M0,-1.2 L0,1.2 M-.9,1.2 L.9,1.2", NOIR, 0)]),
    "fistuleuse": ("Fistuleuse", [("M-1,-1 L1,-1 M-.6,-1 L-.6,1 M0,-1 L0,.5 M.6,-1 L.6,1.1", NOIR, 0)]),
    "draperie": ("Draperie", [("M-1.2,-.6 C-.8,1,-.4,1,0,-.6 C.4,1,.8,1,1.2,-.6", NOIR, 0)]),
    "coulee": ("Coulée stalagmitique", [("M-1.2,-.7 C-.6,.1,-.3,.1,0,-.7 C.3,.1,.6,.1,1.2,-.7 M-1.2,.4 C-.6,1.2,-.3,1.2,0,.4 C.3,1.2,.6,1.2,1.2,.4", NOIR, 0)]),
    "excentrique": ("Excentrique", [("M0,1.2 L0,-.2 L-.8,-1 M0,-.2 L.9,-.5 M0,.5 L.7,.9", NOIR, 0)]),
    "aragonite": ("Aragonite", [("M0,1.2 L0,-1.2 M0,.3 L-.9,-.8 M0,.3 L.9,-.8 M0,1 L-.7,.2 M0,1 L.7,.2", NOIR, 0)]),
    "gypse": ("Gypse", [("M-1,1 L-1,-1 L1,-1 L1,1 Z M-1,1 L1,-1", NOIR, 0)]),
    "choux_fleurs": ("Choux-fleurs", [("M0,1.2 L0,.2 M0,.7 L-.7,.1 M0,.7 L.7,.1 O0,-.2,.4 O-.9,-.2,.35 O.9,-.2,.35", NOIR, 0)]),
    "calcite_paroi": ("Calcite de paroi", [("M-1.3,-.8 L1.3,-.8 M-1,-.8 L-1,.2 M-.3,-.8 L-.3,.7 M.4,-.8 L.4,.3 M1,-.8 L1,.6", NOIR, 0)]),
    "cristaux": ("Cristaux", [("M0,-1.2 L0,1.2 M-1,-.6 L1,.6 M-1,.6 L1,-.6", NOIR, 0)]),
    "lait_de_lune": ("Lait de lune", [("M-1.2,0 C-1.2,-1,-.2,-1,0,-.1 C.2,-1,1.2,-1,1.2,0 C1.2,1,-1.2,1,-1.2,0", NOIR, 0)]),
    "gours": ("Gours", [("M-1.3,-.3 C-.8,-.9,-.4,-.9,0,-.3 C.4,-.9,.8,-.9,1.3,-.3 M-.8,.7 C-.4,.1,0,.1,.3,.7 C.6,.1,.9,.1,1.2,.7", BLEU, 0)]),
    "eau": ("Sens de l'eau", [("M0,1.8 L0,-.8", BLEU, 0), ("M0,-1.8 L-.6,-.5 L.6,-.5 Z", BLEU, 1)]),
    "arrivee_eau": ("Arrivée d'eau", [("O0,0,.5 O0,0,1.1", BLEU, 0)]),
    "goutte": ("Ruissellement de voûte", [("M0,-1.2 C.9,.2,.7,1.1,0,1.1 C-.7,1.1,-.9,.2,0,-1.2", BLEU, 0)]),
    "perte": ("Perte", [("O0,0,1.1 M-.7,-.7 L.7,.7 M.7,-.7 L-.7,.7", BLEU, 0)]),
    "air": ("Courant d'air", [("M0,1.9 L0,-1.6 M-.6,-.9 L0,-1.7 L.6,-.9 M-.6,1.9 L0,1.3 L.6,1.9 M-.6,1.4 L0,.8 L.6,1.4", NOIR, 0)]),
    "pente": ("Pente (vers le bas)", [("M-.5,1.3 L0,-1.3 L.5,1.3", NOIR, 0)]),
    "entree": ("Entrée", [("M0,-1.5 L-1.2,1.1 L1.2,1.1 Z", NOIR, 1)]),
    "suite": ("Suite possible", [("M-.7,-.8 C-.7,-1.9,.8,-1.9,.8,-.8 C.8,-.1,0,0,0,.8", NOIR, 0), ("O0,1.5,.16", NOIR, 1)]),
    "cheminee": ("Cheminée", [("O0,0,1.1", NOIR, 0), ("M0,-.7 L-.5,.4 L.5,.4 Z", NOIR, 1)]),
    "puits": ("Puits", [("O0,0,1 M0,-1 L0,-.5 M.87,.5 L.43,.25 M-.87,.5 L-.43,.25 M.87,-.5 L.43,-.25 M-.87,-.5 L-.43,-.25 M0,1 L0,.5", NOIR, 0)]),
    "etroiture": ("Étroiture", [("M-1,-1.2 C-.1,-.5,-.1,.5,-1,1.2 M1,-1.2 C.1,-.5,.1,.5,1,1.2", NOIR, 0)]),
    "amarrage": ("Amarrage", [("O0,0,.6 M0,-.6 L0,-1.4", ROUGE, 0)]),
    "danger": ("Danger", [("M0,-1.3 L-1.3,1 L1.3,1 Z M0,-.4 L0,.3", ROUGE, 0), ("O0,.65,.12", ROUGE, 1)]),
    "ossements": ("Archéologie, ossements", [("M-.9,0 L.9,0 O-1.2,-.3,.3 O-1.2,.3,.3 O1.2,-.3,.3 O1.2,.3,.3", NOIR, 0)]),
    "guano": ("Guano", [("M-1.3,-.4 C-.6,-1,-.2,0,0,0 C.2,0,.6,-1,1.3,-.4 M-.8,.9 L.8,.9", BRUN, 0)]),
    "neige": ("Neige", [("M0,-1.1 L0,1.1 M-.95,-.55 L.95,.55 M-.95,.55 L.95,-.55", BLEU, 0)]),
    "glace": ("Glace", [("M-1,-.5 L1,-.5 M-1,.5 L1,.5 M-.5,-1 L-.5,1 M.5,-1 L.5,1", BLEU, 0)]),
    "paleontologie": ("Paléontologie", [("M1.1,.3 C1.1,-1.3,-1.1,-1.3,-1.1,.2 C-1.1,1.3,.6,1.3,.6,.3 C.6,-.5,-.5,-.5,-.5,.2 C-.5,.6,.1,.6,.1,.3", NOIR, 0)]),
    "desobstruction": ("Désobstruction", [("M-.9,1.2 L.7,-.7 M-.4,-1.1 C.3,-1.1,1.1,-.4,1.1,.4", NOIR, 0)]),
    "coups_gouge": ("Coups de gouge", [("M-1.2,-.5 C-1,.3,-.2,.3,0,-.5 C.2,.3,1,.3,1.2,-.5 M-.6,.5 C-.4,1.3,.4,1.3,.6,.5", NOIR, 0)]),
    "plus": ("Plus haut (+)", [("M-.9,0 L.9,0 M0,-.9 L0,.9", NOIR, 0)]),
    "moins": ("Plus bas (-)", [("M-.9,0 L.9,0", NOIR, 0)]),
    "plus_moins": ("Plus ou moins (±)", [("M-.9,-.4 L.9,-.4 M0,-1.2 L0,.4 M-.9,1 L.9,1", NOIR, 0)]),
    "racines": ("Racines", [("M0,-1.2 L0,0 L-.7,1.1 M0,0 L.1,1.2 M0,0 L.8,.9", BRUN, 0)]),
    "section": ("Coupe transversale", [("M-1.4,0 L1.4,0 M-1.4,0 L-1.4,-.8 M1.4,0 L1.4,-.8", NOIR, 0)]),
    "photo": ("Photo", [("M-1.2,-.6 L1.2,-.6 L1.2,.9 L-1.2,.9 Z O0,.15,.45", GRIS, 0)]),
    "autre": ("Autre (non reconnu)", [("M-.8,0 L0,-.8 L.8,0 L0,.8 Z", GRIS, 0)]),
}

# code: (libellé, couleur, épaisseur mm, style, ornement)
#   style : plein, tirets, points ; ornement : "", dents (vers la gauche du tracé),
#   triangles, fleche, sautes
LIGNES = {
    "paroi": ("Paroi", NOIR, .45, "plein", ""),
    "paroi_presumee": ("Paroi présumée", NOIR, .35, "tirets", ""),
    "paroi_inferieure": ("Galerie sous-jacente", NOIR, .25, "points", ""),
    "trait": ("Trait fin", NOIR, .18, "plein", ""),
    "paroi_blocs": ("Paroi de blocs", NOIR, .4, "plein", "s:bloc"),
    "paroi_eboulis": ("Paroi d'éboulis", NOIR, .4, "plein", "s:eboulis"),
    "paroi_argile": ("Paroi d'argile", NOIR, .4, "plein", "s:argile"),
    "paroi_glace": ("Paroi de glace", NOIR, .4, "plein", "s:glace"),
    "paroi_concretion": ("Paroi concrétionnée", NOIR, .4, "plein", "festons"),
    "puits": ("Ressaut, puits", NOIR, .25, "plein", "dents"),
    "cheminee": ("Cheminée, décrochement de voûte", NOIR, .25, "tirets", "dents"),
    "rocher": ("Contour de rocher", NOIR, .2, "plein", ""),
    "pente": ("Ligne de pente", NOIR, .18, "plein", "triangles"),
    "limite": ("Limite de remplissage", NOIR, .18, "points", ""),
    "contour": ("Courbe de niveau", BRUN, .15, "plein", ""),
    "meandre": ("Surcreusement au sol", NOIR, .25, "plein", ""),
    "fleche": ("Flèche", NOIR, .2, "plein", "bout"),
    "voute": ("Chenal de voûte", NOIR, .2, "tirets", ""),
    "coulee": ("Coulée stalagmitique", NOIR, .18, "plein", "festons"),
    "eau": ("Écoulement", BLEU, .25, "plein", "fleche"),
    "rive": ("Bord de l'eau", BLEU, .2, "plein", ""),
    "section": ("Trait de coupe", NOIR, .35, "tirets", ""),
    "corde": ("Corde, équipement", ROUGE, .2, "plein", ""),
    "autre": ("Autre (non reconnu)", GRIS, .2, "plein", ""),
}

# code: (libellé, couleur, motif)
AIRES = {
    "eau": ("Eau", BLEU, "hachures"),
    "siphon": ("Siphon", BLEU, "croise"),
    "blocs": ("Blocs", NOIR, "bloc"),
    "eboulis": ("Éboulis", NOIR, "eboulis"),
    "galets": ("Galets", NOIR, "galets"),
    "sable": ("Sable", NOIR, "sable"),
    "argile": ("Argile", BRUN, "argile"),
    "coulee": ("Concrétion", NOIR, "coulee"),
    "neige": ("Neige", BLEU, "neige"),
    "glace": ("Glace", BLEU, "glace"),
    "noir": ("Aplat noir", NOIR, "noir"),
    "ecriture": ("Écriture du scan", NOIR, "noir"),
    "masque": ("Masque blanc", "white", "noir"),
    "pilier": ("Pilier, roche en place", GRIS, "plein"),
    "autre": ("Autre (non reconnu)", GRIS, "hachures"),
}
TABLES = {"point": POINTS, "ligne": LIGNES, "aire": AIRES}

# Éléments sans signification propre, absents de la légende
SANS_LEGENDE = {("ligne", "trait"), ("aire", "noir"), ("aire", "ecriture"), ("aire", "masque"), ("point", "photo")}

# Affichage « comme sur le téléphone » : couleurs des fichiers de symboles de TopoDroid, fond noir
_TD = {
    "point": {"#ffcc66": "bloc eboulis galets sable coulee", "#ccff33": "argile", "#cccccc": "cristaux",
              "#ccff66": "stalactite stalagmite colonne fistuleuse draperie excentrique aragonite choux_fleurs "
                         "calcite_paroi",
              "#ffffcc": "lait_de_lune", "#6699ff": "eau arrivee_eau goutte perte gours", "#00ccff": "air",
              "#33ff66": "pente", "#ff3333": "entree suite danger", "#ff6666": "etroiture desobstruction",
              "#cc6633": "guano paleontologie", "#6666ff": "coups_gouge", "#ffcc99": "racines"},
    "ligne": {"#ff0000": "paroi paroi_presumee paroi_inferieure paroi_blocs paroi_eboulis paroi_argile paroi_glace "
                         "paroi_concretion",
              "#ff00ff": "puits meandre", "#ff99ff": "cheminee voute", "#ffcc66": "rocher", "#ffcc00": "pente",
              "#00cc00": "limite", "#6699ff": "eau rive", "#cccccc": "fleche"},
    "aire": {"#ff3333": "blocs", "#99ff00": "argile", "#ff6666": "eboulis", "#ff9900": "galets",
             "#ffff66": "sable", "#6699ff": "eau siphon", "#cccccc": "glace"},
}
COULEURS_TD = {(g, t): c for g, d in _TD.items() for c, ts in d.items() for t in ts.split()}
INVERSES = {NOIR: "#ffffff", "white": "#000000", BLEU: "#6699ff", BRUN: "#cc6633", GRIS: "#aaaaaa",
            ROUGE: "#ff6666", "#e8f1f9": "#0d1b2e", "#c9c9c9": "#555555", "#b5b5b5": "#333333",
            "#888888": "#888888"}

# Noms Therion / TopoDroid -> codes ci-dessus
_ALIAS = {
    "point": {"blocks": "bloc", "debris": "eboulis", "pebbles": "galets", "sand": "sable", "clay": "argile",
              "mud": "argile", "stalactite": "stalactite", "stalagmite": "stalagmite", "pillar": "colonne",
              "soda-straw": "fistuleuse", "curtain": "draperie", "flowstone": "coulee", "moonmilk": "lait_de_lune",
              "helictite": "excentrique", "crystal": "cristaux", "aragonite": "aragonite", "gypsum": "gypse",
              "popcorn": "choux_fleurs", "wall-calcite": "calcite_paroi", "dig": "desobstruction",
              "scallop": "coups_gouge", "plus": "plus", "minus": "moins", "plus-minus": "plus_moins", "rimstone-dam": "gours", "rimstone-pool": "gours", "water-flow": "eau",
              "spring": "arrivee_eau", "water-drip": "goutte", "water": "eau", "sink": "perte",
              "air-draught": "air", "gradient": "pente", "slope": "pente", "entrance": "entree",
              "continuation": "suite", "chimney": "cheminee", "pit": "puits", "narrow-end": "etroiture",
              "low-end": "etroiture", "anchor": "amarrage", "danger": "danger", "archeo-material": "ossements",
              "archeo": "ossements", "paleo-material": "paleontologie", "paleo": "paleontologie", "guano": "guano",
              "snow": "neige", "ice": "glace", "root": "racines", "section": "section", "photo": "photo"},
    "ligne": {"wall": "paroi", "wall:presumed": "paroi_presumee", "wall:underlying": "paroi_inferieure",
              "wall:invisible": "limite",
              "wall:blocks": "paroi_blocs", "wall:debris": "paroi_eboulis", "wall:pebbles": "paroi_eboulis",
              "wall:clay": "paroi_argile", "wall:sand": "paroi_argile", "wall:ice": "paroi_glace",
              "wall:flowstone": "paroi_concretion", "wall:moonmilk": "paroi_concretion", "pit": "puits", "floor-step": "puits", "overhang": "puits",
              "chimney": "cheminee", "ceiling-step": "cheminee", "rock-border": "rocher", "rock-edge": "rocher",
              "slope": "pente", "border": "limite", "contour": "contour", "ceiling-meander": "voute",
              "floor-meander": "meandre", "flowstone": "coulee", "water-flow": "eau", "arrow": "fleche",
              "section": "section", "rope": "corde", "border:visible": "limite"},
    "aire": {"water": "eau", "sump": "siphon", "blocks": "blocs", "debris": "eboulis", "pebbles": "galets",
             "sand": "sable", "clay": "argile", "flowstone": "coulee", "snow": "neige", "ice": "glace",
             "pillar": "pilier", "bedrock": "pilier"},
}


def type_connu(genre: str, nom: str) -> str:
    nom = nom.strip().lower().removeprefix("u:")
    alias = _ALIAS[genre]
    court = nom.split(":")[0]
    return alias.get(nom) or alias.get(court) or (nom if nom in TABLES[genre] else "autre")
