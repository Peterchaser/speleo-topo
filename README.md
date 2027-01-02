# SpéléoTopo

Logiciel Windows de mise au propre de topographies de grottes : import TopoDroid ou scans, dessin 2D,
planches avec détails et annotations, export PDF.

## Installer

Dans la page **Releases** du dépôt, télécharger `SpeleoTopo.exe` et double-cliquer. Windows peut afficher
« Windows a protégé votre ordinateur », car le fichier n'est pas signé : *Informations complémentaires*,
puis *Exécuter quand même*.

Ensuite, le logiciel cherche les nouvelles versions au démarrage et propose de les installer en un clic (menu
*? > Rechercher une mise à jour* pour vérifier soi-même). Il lit pour cela un seul fichier sur GitHub et
n'envoie rien. Cela ne marche que si le dépôt est public.

## Depuis TopoDroid

1. Dans TopoDroid, exporter le relevé en archive **ZIP** et copier le fichier sur l'ordinateur.
2. *Fichier > Importer un relevé TopoDroid*. Visées, plan, coupe développée et sections sont repris.
3. Si le projet contient déjà une topographie, le logiciel demande la station commune et raccorde le tout.

## Depuis un scan

1. *Fichier > Importer un scan* (image ou PDF).
2. Le logiciel propose aussitôt de **transformer l'image en dessin** : parois, détails et écritures deviennent
   des lignes modifiables. Le cadre de la feuille est retiré ; les encadrés rouges (cartouche, vues annexes) sont
   ignorés, un clic dedans les garde. Les réglettes reprennent plus ou moins de traits pâles et de taches.
3. Le logiciel cherche la **barre d'échelle** et propose de s'en servir pour caler le plan. Tant qu'un plan n'est pas
   calé, ses vues indiquent « Échelle à définir ». Pour le faire plus tard : bouton *Régler l'échelle avec la barre du
   plan* (propriétés d'une vue), ou *Scan > Caler par la barre d'échelle*, ou *sur des points connus* (grille de
   coordonnées), plus précis si la photocopie est penchée.
4. *Squelette sur scan* : cliquer les stations le long de la galerie, puis saisir les altitudes connues.
   Partir d'une station existante prolonge le réseau ; finir sur une station ferme une boucle.
5. Retoucher : un rectangle de sélection (ou Ctrl + clic) prend plusieurs éléments à la fois, pour changer leur
   type, leur couleur ou les supprimer.

Un **PDF dessiné** (Illustrator, AutoCAD...) est relu exactement : lignes, couleurs, épaisseurs et textes. Pour une
image ou un PDF scanné, les lignes sont détectées et les textes lus zone par zone, sans connexion Internet. Un texte
reconnu devient une vraie boîte de texte ; une écriture que le logiciel n'arrive pas à lire reste en dessin.

Un scan d'au moins 300 dpi donne un bien meilleur résultat qu'une image réduite.

Un squelette tracé sur un scan donne une longueur approximative, limitée par la précision du plan.

## Planches

1. *Planches > Nouvelle vue d'ensemble* : feuille 1, squelette fil de fer.
2. Outil **Détail** : tracer un rectangle dans la vue. Une nouvelle feuille est créée, avec renvoi
   réciproque (« A, feuille 2 »). Format et échelle sont automatiques ou imposés, de A4 à A0.
3. *Fichier > Exporter le PDF*.

## Passer un dessin d'un endroit à l'autre

- **Détail qui montre un autre dessin** : outil *Détail*, tracer la zone sur la vue générale, puis choisir dans la liste
  *Montrer* : un bloc, le dessin d'un scan, une vue déjà posée, ou une zone à tracer ensuite. Le repère (« A, feuille
  2 ») se déplace par son bord ; un double-clic dessus ouvre la feuille du détail.
- **Renommer** : F2, double-clic sur la planche dans l'arbre, ou clic droit sur le repère. Un détail, sa planche
  (« Détail A : nom »), son cartouche et son repère portent toujours le même nom.
- **Séparer un dessin d'une vue** : bouton dans les propriétés de la vue, puis rectangle autour du dessin. Chaque vue
  se déplace et change d'échelle seule.
- **Ctrl+C / Ctrl+V** : des éléments collés sur une planche y créent une vue *liée* au dessin, qui ne montre qu'eux.
  Une vue se copie aussi d'une planche à l'autre (clic droit : *Envoyer vers la planche*).
- **Plusieurs échelles sur un même plan** : sélectionner le dessin, *Scan > Donner sa vraie échelle à la sélection*,
  cliquer les deux bouts de sa barre. Il part dans son propre espace ; les planches gardent leur aspect et annoncent
  la bonne échelle.

## Modifier

Avec l'outil *Sélection*, dans le plan comme sur une planche :

| Geste | Effet |
|---|---|
| Clic, ou rectangle | sélectionner (Ctrl : ajouter) ; un groupe vient entier |
| Glisser | déplacer (Maj : tout droit) ; flèches du clavier : au pixel |
| Coin | agrandir en gardant les proportions (Maj : depuis le centre) |
| Rond du haut | tourner (Maj : par pas de 15°) |
| Double-clic | modifier un texte, ou entrer dans un groupe |
| Ligne sélectionnée | cliquer un point (Ctrl : ajouter) ou tracer un rectangle autour de plusieurs ; Suppr les retire, clic droit : couper la ligne, ajouter un point |
| Poser plusieurs textes | double-clic sur le bouton *Texte* : l'outil reste actif jusqu'à Échap |
| Texte sur courbe | tracer la courbe avec cet outil, ou clic droit sur une ligne ; les lettres s'étalent d'un bout à l'autre |
| Remplissage | l'entourer largement : il s'arrête aux parois et les suit si elles bougent (case *Ignorer les parois* pour l'éviter) |
| Épaisseur | sous la liste *Lignes* : toutes les lignes de ce type ; dans *Propriétés* : seulement la sélection |
| B | étendre la sélection à tout le bloc |
| Ctrl+G, Ctrl+Maj+G, Ctrl+D | grouper, dégrouper, dupliquer |
| Clic droit | menu |

Sur une planche, un clic prend la vue entière : ses **coins** agrandissent le dessin (l'échelle affichée et la barre
suivent), ses **côtés** la recadrent sans changer l'échelle. Un **double-clic** l'active (cadre rouge) pour modifier son
contenu ; ces changements valent aussi pour le plan et les autres feuilles. Échap, ou un clic dehors, en sort. Un
double-clic sur le cartouche ouvre les informations du projet.

Molette : zoom. Bouton du milieu, ou Espace + glisser : déplacer. F : tout cadrer. Échap : sélection.
Alt : suspendre l'accrochage.

## Limites de la version 0.1

- Import TopoDroid écrit d'après le code source de TopoDroid ; à valider sur de vrais exports.
- Pas encore pris en charge : relevés de plongée, points GPS, dessins Therion `.th2`, photos et audio.
- Une coupe dont on inverse l'extension après dessin n'est pas retournée en miroir.
- Les symboles s'inspirent des plans de la SQS ; ils sont tous définis dans `speleotopo/symboles.py`. Un symbole
  TopoDroid inconnu devient « Autre » mais garde son nom, affiché dans la légende.
- *Affichage > Couleurs TopoDroid* reprend les couleurs du téléphone, à l'écran seulement.

## Pour développer

Nouvelle version : changer `speleotopo/__init__.py` et décrire la version dans `NOUVEAUTES.md` ; le message de mise
à jour affiche ce texte.

```
pip install -r requirements-dev.txt
pip install --no-deps -r requirements-ocr.txt
python -m speleotopo
python -m pytest
```

| Fichier | Rôle |
|---|---|
| `modele.py` | données, historique, fichier `.speleo` |
| `reseau.py` | position des stations, boucles, dessin qui suit |
| `topodroid.py`, `therion.py` | imports |
| `rendu.py`, `symboles.py` | tracé écran et PDF |
| `vectoriser.py`, `texte.py` | scan -> lignes et textes |
| `pdfvec.py` | tracés et textes exacts d'un PDF |
| `operations.py` | calage, cheminement, planches |
| `ui/` | fenêtre, zones graphiques, dialogues |
