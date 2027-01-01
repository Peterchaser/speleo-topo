# SpéléoTopo

Logiciel Windows de mise au propre de topographies de grottes : import TopoDroid ou scans, dessin 2D,
planches avec détails et annotations, export PDF.

## Installer

Dans la page **Releases** du dépôt, télécharger `SpeleoTopo.exe` et double-cliquer. Windows peut afficher
« Windows a protégé votre ordinateur », car le fichier n'est pas signé : *Informations complémentaires*,
puis *Exécuter quand même*.

## Depuis TopoDroid

1. Dans TopoDroid, exporter le relevé en archive **ZIP** et copier le fichier sur l'ordinateur.
2. *Fichier > Importer un relevé TopoDroid*. Visées, plan, coupe développée et sections sont repris.
3. Si le projet contient déjà une topographie, le logiciel demande la station commune et raccorde le tout.

## Depuis un scan

1. *Fichier > Importer un scan* (image ou PDF).
2. Le caler : *Scan > Caler par la barre d'échelle*, ou *sur des points connus* (grille de coordonnées),
   plus précis si la photocopie est penchée.
3. *Squelette sur scan* : cliquer les stations le long de la galerie, puis saisir les altitudes connues.
   Partir d'une station existante prolonge le réseau ; finir sur une station ferme une boucle.
4. Redessiner les parois par-dessus avec les outils *Ligne*, *Remplissage* et *Symbole*.

Un squelette tracé sur un scan donne une longueur approximative, limitée par la précision du plan.

## Planches

1. *Planches > Nouvelle vue d'ensemble* : feuille 1, squelette fil de fer.
2. Outil **Détail** : tracer un rectangle dans la vue. Une nouvelle feuille est créée, avec renvoi
   réciproque (« A, feuille 2 »). Format et échelle sont automatiques ou imposés, de A4 à A0.
3. *Fichier > Exporter le PDF*.

Molette : zoom. Bouton du milieu, ou Espace + glisser : déplacer. F : tout cadrer. Échap : sélection.
Alt : suspendre l'accrochage.

## Limites de la version 0.1

- Import TopoDroid écrit d'après le code source de TopoDroid ; à valider sur de vrais exports.
- Pas encore pris en charge : relevés de plongée, points GPS, dessins Therion `.th2`, photos et audio.
- Une coupe dont on inverse l'extension après dessin n'est pas retournée en miroir.
- Les symboles s'inspirent des plans de la SQS ; ils sont tous définis dans `speleotopo/symboles.py`.

## Pour développer

```
pip install -r requirements-dev.txt
python -m speleotopo
python -m pytest
```

| Fichier | Rôle |
|---|---|
| `modele.py` | données, historique, fichier `.speleo` |
| `reseau.py` | position des stations, boucles, dessin qui suit |
| `topodroid.py`, `therion.py` | imports |
| `rendu.py`, `symboles.py` | tracé écran et PDF |
| `operations.py` | calage, cheminement, planches |
| `ui/` | fenêtre, zones graphiques, dialogues |
