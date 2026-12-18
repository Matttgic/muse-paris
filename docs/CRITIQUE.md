# Auto-critique du projet — passe « challenge »

Ce document est l'attaque systématique du projet par lui-même, pièce
par pièce, comme le ferait un relecteur hostile mais juste. Pour
chaque critique : **gravité** (critique / majeure / mineure), le
**correctif appliqué** (avec le test qui le prouve) ou la raison pour
laquelle le risque est **accepté en connaissance de cause**.

Règle permanente (voir PROMPT_EQUIPE_DEV.md) : toute pièce ajoutée ou
modifiée passe par ce document avant d'être considérée terminée —
*qu'est-ce qui pourrait rendre ce résultat faux, quel test le
prouverait, l'ai-je fait ?*

Dernière passe complète : 2026-12-12 (v0.5, audit pré-lancement).

---

## §C1 — La CLV était mesurée contre le mauvais marché (CRITIQUE — corrigé)

**Critique.** Jusqu'en v0.3, `capturer_clotures` remplissait la
clôture depuis l'archive **Kambi** : la CLV mesurait donc « battre la
clôture du book récréatif PMU », pas « battre la clôture du marché
sharp ». Or tout le critère de validation de S1/S2/S4 repose sur la
littérature « battre la clôture sharp prédit le profit ». Battre la
clôture PMU est beaucoup plus faible : PMU peut clôturer mou, et une
CLV positive contre PMU est compatible avec une EV négative contre le
marché. **C'est la faille qui, non corrigée, aurait invalidé le plus
de conclusions du projet** : des stratégies « validées » sur une
preuve qui ne prouve pas.

**Correctif (v0.4).** Capture de la clôture de la **référence**
(`p_cloture_reference`, `capturer_clotures_reference`) et CLV
principale = CLV vs référence (`Detection.clv_reference`). Le rapport
juge sur la CLV principale et signale combien de CLV reposent encore
sur la clôture du book seul. Test :
`test_cloture_reference_capturee`. La clôture du book reste journalisée
comme mesure secondaire (elle reste informative : un book qui clôture
systématiquement au-dessus de nos prises est un book exploitable même
si le sharp dit autre chose — mais ce n'est plus le critère).

**Risque résiduel accepté.** La clôture de référence Polymarket reste
une clôture d'échange mince sur les petits matchs ; Pinnacle (v0.4)
réduit ce risque sur son périmètre. Le rapport distingue les
références (`references` par stratégie) pour ne jamais mélanger les
preuves sans le dire.

## §C2 — Doublons entre passages : le n de validation gonflé (CRITIQUE — corrigé)

**Critique.** Le cycle v0.3 re-journalisait les mêmes détections à
chaque passage : en collecte continue (un passage toutes les 15 min),
le même pari aurait été compté des dizaines de fois. Le critère
« n ≥ 150 » aurait été atteint avec ~10 paris réels, et la CLV moyenne
aurait pondéré les événements anciens par leur durée d'exposition,
pas par leur information. Fausse validation garantie à terme.

**Correctif (v0.4).** Déduplication dans le cycle : même
(stratégie, événement, marché, sélection) à cote inchangée = ignoré
(compté dans `doublons_ignores`) ; pari déjà pris sur la sélection =
toute nouvelle prise devient un rejet « doublon ». S2 a sa propre
déduplication par instant de mouvement. Le compteur n mesure donc des
opportunités distinctes.

**Risque résiduel.** Une cote qui bouge puis revient crée deux
détections rejetées pour la même sélection : acceptable (le journal
documente la dynamique), et les prises restent uniques par sélection.

## §C3 — Clôture sur marché incomplet (MAJEURE — corrigé)

**Critique.** `capturer_clotures` acceptait un instantané à 2 issues
pour un 1X2 (sélection suspendue absente du dernier relevé) : le devig
Shin sur 2 cotes produit une probabilité fausse, donc une CLV fausse,
silencieusement.

**Correctif.** Le nombre d'issues de la famille est exigé (1X2 = {1,
X, 2}). Test : `test_cloture_exige_marche_complet`. Une clôture
manquée vaut mieux qu'une clôture fausse : le rapport compte les CLV
disponibles et n'abandonne plus une stratégie pour défaut de mesure
(§C5).

## §C4 — Correspondance : le biais de sélection des appariés (MAJEURE — accepté, mesuré)

**Critique.** Seuls les événements appariés à une référence sont
évalués. Les appariés sont les gros matchs (Polymarket/Pinnacle
couvrent les grandes ligues) : toute conclusion S1/S4 vaut pour « les
matchs couverts par la référence », pas pour « les cotes PMU » en
général. Extrapoler serait un biais de sélection classique. De plus,
l'appariement par noms + ±30 min peut confondre deux matchs des mêmes
équipes le même jour (réserves, jeunes) — le plafond EV 25 % de S1
attrape les erreurs grossières, pas les subtiles.

**Traitement.** Accepté et mesuré : le résumé du cycle publie
`couverture_appariement` (appariés / événements Kambi). Les verdicts
du rapport doivent être lus avec ce périmètre. Le seuil de confiance
0,75 et la pénalité d'écart d'heure réduisent les faux appariements ;
le plafond EV reste le filet de sécurité.

## §C5 — Verdict d'abandon confondu avec les trous d'archive (MAJEURE — corrigé)

**Critique.** Le verdict « abandonnée (volume < 1 pari/jour) » de
v0.3 comptait les paris **avec CLV** : une archive à trous (clôtures
manquées, lanceur arrêté) aurait fait abandonner une stratégie pour
défaut de mesure, pas pour défaut d'edge.

**Correctif.** Le critère de volume porte sur les paris pris
(`n_prises`), le critère CLV sur les CLV disponibles. Test :
`test_verdict_volume_sur_prises_pas_clv`.

## §C6 — Référence périmée ou mince présentée comme fraîche (MAJEURE — corrigé)

**Critique.** v0.3 journalisait `age_prix_reference_s = None` et ne
rejetait que sur la liquidité. Un prix Polymarket vieux de 12 h (marché
mince, aucun trade) passait pour une référence sharp : la « value »
détectée est alors souvent juste le retard du marché de référence, pas
celui du book. Même problème, en pire, pour Pinnacle : aucun
horodatage source, cache CDN jusqu'à ~15 min.

**Correctif.** Âge de référence calculé et journalisé ; prise rejetée
si âge > 6 h (Polymarket : `updatedAt` du marché ; Pinnacle : âge du
relevé, borne basse — le cache ajoute jusqu'à ~15 min invisibles,
documenté dans collecte/pinnacle.py). Liquidité Polymarket minimale
conservée. Le seuil 6 h est un choix pré-enregistré discutable ; il
est explicite (`AGE_REFERENCE_MAX_S`) et tout changement relance les
compteurs.

## §C7 — Bankroll figée dans le Kelly (MINEURE — corrigé)

**Critique.** Kelly calculé sur 1 000 € fixes : après +200 € paper,
les mises auraient dû croître ; après −200 €, décroître. Une bankroll
figée fausse le ROI paper et la simulation de risque.

**Correctif.** `bankroll_courante` = 1 000 € + profits réalisés
(plancher 100 €). Test : `test_bankroll_dynamique`. Le changement ne
touche que les mises, pas la sélection des paris : il ne relance pas
les compteurs CLV (la CLV ne dépend pas de la mise).

## §C8 — Socle de mesure (devig, Kelly, CLV) : seuils arbitraires assumés (MINEURE — accepté)

**Critique.** Devig Shin suppose un modèle d'informés ; sur un marché
d'échange (Polymarket), la normalisation proportionnelle est utilisée
à la place — cohérent (les prix somment déjà ≈ 1), mais le choix de
méthode déplace les probabilités de quelques dixièmes de %. Les
seuils S1 (EV ∈ [3 %, 25 %]), S4 ([1,20 ; 2,20], EV ≥ 2 %), S2 (4 %),
S3 (EV ≥ 10 %) sont des conventions, pas des constantes de la nature :
un edge réel à EV 2,5 % serait rejeté par S1. L'IC95 de `bilan_clv`
suppose des CLV indépendantes — faux si plusieurs paris du même
événement (corrélés) : les IC sont optimistes.

**Traitement.** Accepté : les seuils sont pré-enregistrés (les changer
relance les compteurs, c'est le prix de l'honnêteté statistique).
L'indépendance des CLV est une limite connue : le plafond de mise par
événement (5 %) limite la corrélation intra-événement, et le rapport
devra être lu avec cette réserve tant que n < ~300. Amélioration
possible (non faite) : IC par bootstrap groupé par événement.

## §C9 — Collecte : endpoints non documentés, dérive silencieuse (MAJEURE — accepté, surveillé)

**Critique.** Kambi offering v2018, PMU turfinfo et Pinnacle guest
sont des flux « consommateur » non documentés pour les tiers : un
changement de champ (`odds` → autre échelle, `rapport` → autre
sémantique) produirait des relevés faux sans erreur visible. Les
parseurs ignorent les champs inconnus — c'est robuste aux ajouts,
aveugle aux changements de sens. Le slug PMU et les termKeys peuvent
changer. Pinnacle ajoute une réserve CGU explicite (accès automatisé
interdit sans accord écrit) : le risque n'est pas technique mais
contractuel, et un blocage IP est possible.

**Traitement.** Accepté avec surveillance : fixtures réelles dans les
tests (un changement de format casse les tests au prochain passage),
résumés de cycle chiffrés (un effondrement du nombre de relevés se
voit), arrêt net sur 403/429, `--sans-pinnacle` pour couper la source
la plus exposée juridiquement. La voie propre Pinnacle (demande
d'accès recherche) est documentée dans FOURNISSEURS_COTES.md.

## §C10 — S2 steam : le gratuit est probablement trop lent (MAJEURE — accepté, critère d'abandon armé)

**Critique.** Avec un polling de 15 min et un cache Pinnacle de
~15 min, l'instantané « après » peut décrire un mouvement vieux de
30 min : le book a eu le temps de s'aligner, et la cote Kambi retenue
(dernière connue ≤ instant du mouvement) peut elle-même être un
relevé vieux de 15 min. Les « steams » détectés seront donc en partie
des artefacts d'échantillonnage. La fenêtre de 60 min borne le
problème sans l'éliminer.

**Traitement.** Accepté : c'est exactement ce que le critère
d'abandon S2 (< 0,5 signal/jour actif, CLV ≤ 0 à n ≥ 100) est censé
juger. La détection exige la cote Kambi **antérieure ou égale** à
l'instant du mouvement (pas de fuite du futur — testé :
`test_steam_detecte_book_en_retard` vérifie la cote retenue).
Si S2 meurt, elle mourra proprement, avec des chiffres.

## §C11 — S3 turf : fuite d'information dans la calibration (CRITIQUE — corrigé par construction)

**Critique.** Calibrer le modèle turf sur des courses terminées est
un nid à fuites : le payload participants d'une course terminée
contient des compteurs **post-course** (nombreVictoires inclut la
victoire du jour, gains incluent le prix gagné) et le rapport final
du pool (pas celui de T-2). Un modèle calibré naïvement « prédirait »
le passé avec les réponses dans les features, et sa log-loss serait
flatteuse et fausse.

**Correctif.** Le jeu de calibration corrige les compteurs
(−1 course pour tous, −1 victoire/place et −prix gagné pour les
placés du jour ; la musique, vérifiée, n'inclut pas la performance du
jour). Le rapport utilisé est le dernier rapport probable connu
(approximation de T-0, légèrement optimiste vs T-2 : biais documenté,
il favorise le pool, donc il est conservateur pour le modèle). Split
temporel train/test, jamais de réglage sur le test. Détail chiffré :
voir la section calibration de docs/STRATEGIES.md (S3).

**Risque résiduel — confirmé et traité.** La première version du
modèle (poids d'expert) était simplement mauvaise : log-loss hors
échantillon 2,93, pire que l'uniforme (2,36), simulation ROI −41 %.
La passe challenge l'a attrapée avant tout comptage. Correctif :
poids appris par logit conditionnel régularisé sur le train
(98 courses), mélange avec le pool — log-loss test 1,398 vs pool
1,549. Mais le modèle seul reste moins bon que le pool (1,978), le
poids négatif de `gains_annee` sent la colinéarité, et l'écart de ROI
simulé train/test (+143 % / +23 %) signale du sur-ajustement. Le
modèle est donc « pas réfuté », pas « bon » : la phase paper S3
mesurera la rétention et la calibration sur des centaines de courses
avant tout verdict, et le critère d'abandon (modèle non calibré après
1 000 courses) s'applique.

## §C12 — S3 : le pool « déviggé » n'est pas une probabilité juste (MINEURE — accepté)

**Critique.** `probabilites_pool` normalise 1/rapport : cela retire
le prélèvement proportionnellement, alors que le prélèvement réel
n'est pas uniforme entre favoris et outsiders (biais favori-outsider
des pools). Le mélange modèle/pool hérite de ce biais.

**Traitement.** Accepté : le biais joue contre les outsiders
(surestimés par le pool normalisé), donc le modèle signalera moins de
fausses EV sur les outsiders que l'inverse. La calibration par
tranches (`calibration_par_tranches`) rend le biais visible au lieu
de le cacher.

## §C13 — Résultats sportifs : couverture incomplète assumée (MINEURE — accepté)

**Critique.** Kambi ne donne le score que pendant le match
(`liveData`) et supprime l'événement ensuite (404 vérifié). Un
événement dont aucun relevé live n'a été capturé et qui n'est pas
résolu sur Polymarket n'aura jamais de résultat : le ROI paper sera
calculé sur un sous-ensemble (biais possible si les événements
manqués diffèrent — ex. matchs de nuit pendant un arrêt du lanceur).
Les totaux via résolution Polymarket ne sont pas rattachés (pas de
score exact) : seuls score live et 1X2/moneyline résolus le sont.

**Traitement.** Accepté : le ROI est descriptif, jamais un critère de
validation. Le résumé `resultats` compte les `sans_resultat` pour que
le trou soit visible. Avec le lanceur actif en continu, la capture
live couvre l'essentiel.

## §C14 — Rapport : verdicts mécaniques, interprétation humaine (MINEURE — accepté)

**Critique.** Un verdict « validée » mécanique peut être lu comme
« rentable » : il signifie seulement « CLV positive au seuil
pré-enregistré, sur le périmètre apparié, avec cette référence ». Il
ne dit rien des limites de mise réelles (les books limitent les
gagnants), de la capacité (une EV de 3 % sur des mises plafonnées à
2 % de 1 000 € ne paie pas un loyer), ni de la persistance de l'edge
(les books corrigent leurs prix).

**Traitement.** Accepté et écrit ici : la validation CLV est une
condition nécessaire, pas suffisante, pour risquer du capital. Toute
décision d'argent réel exige en plus une estimation de capacité et un
plan de limitation — hors périmètre de ce projet de mesure.

## §C15 — Backtest/Monte Carlo : précision illusoire (MINEURE — accepté)

**Critique.** `backtest.py` rejoue un journal et simule des
trajectoires de bankroll : les percentiles produits ont l'air
précis, mais ils héritent de toutes les hypothèses du journal
(indépendance des paris, CLV stationnaire). Un Monte Carlo sur 150
paris corrélés surestime la confiance.

**Traitement.** Accepté : le backtest sert à dimensionner le risque
(ordres de grandeur de drawdown), pas à promettre un rendement. Les
docs le présentent comme tel ; aucun verdict du rapport ne s'appuie
dessus.

## §C16 — Lanceur : le risque d'exploitation (MINEURE — corrigé)

**Critique.** Une boucle de collecte mal gardée peut : tourner en
double (archive dupliquée), marteler une source en échec (403 ->
bannissement), ou mourir en silence (plus aucune donnée, compteurs
gelés sans alerte).

**Correctif.** Verrou PID, arrêt propre sur signal, résumé JSONL par
passage, compteur d'échecs consécutifs par source avec alerte à 3,
un passage raté ne tue pas la boucle. Tests :
`test_lanceur_boucle_et_verrou`. Le lanceur reste **inactif** tant que
Matt ne le lance pas.

## §C18 — Défauts trouvés en inspectant le premier passage réel v0.4 (MAJEURE — corrigé)

**Critique.** Le premier passage réel du cycle v0.4 (2026-12-12,
18:59 UTC) a produit trois contaminations que les tests unitaires
n'avaient pas vues :

1. **Détections live** : le listView Kambi inclut les matchs en cours ;
   S1 a « pris » un Over 3,5 à 10,5 pendant le match (St. Gallen–
   Vaduz, commencé 1 h 50 plus tôt) et S2 un Under sur le même match.
   Les stratégies pré-enregistrées sont pré-match : ces prises
   polluent les compteurs avec une autre stratégie, non déclarée.
2. **S3 sans garde-fous** : 6 prises sur 14 chevaux d'une course
   étrangère, dont un rapport de 134 avec EV modèle de +670 % — le
   modèle criait « erreur de données », le signal entendait « value ».
   Aucun plafond d'EV, aucun filtre de masse de pool (pourtant promis
   dans STRATEGIES.md), prises sur des chevaux sans musique.
3. **Clôtures à 0** : pas un bug — l'archive a démarré après le coup
   d'envoi des matchs terminés (18:13 pour des débuts à 17:00) ; il
   n'existe aucun relevé pré-début pour eux. Mais le résumé ne le
   disait pas : un « 0 » muet peut cacher un vrai bug le jour où
   l'archive couvrira la fenêtre.

**Correctifs.** Événements commencés ignorés par S1/S4 (comptés dans
le résumé) ; mouvements S2 lus après le coup d'envoi ignorés ;
plafond d'EV S3 à 100 % ; prise S3 interdite sans musique et sur
pool < 10 000 € (masse lue des citations) ; discipline de la course
transmise au modèle. Tests : `test_turf_garde_fous_ev_musique_masse`,
`test_steam_ignore_apres_coup_denvoi`. Le journal contaminé du
premier passage a été restauré depuis la sauvegarde v0.3 et le
passage relancé proprement — le comptage paper officiel n'avait pas
commencé (collecte continue non lancée), donc aucune donnée de
validation n'est perdue ; ce nettoyage est consigné ici pour qu'il
ne devienne jamais une habitude silencieuse.

## §C19 — Contamination du comptage par les passages de test (CRITIQUE — corrigé)

**Critique.** Au 2026-12-12, le journal contenait 1 984 détections de
mise au point, dont 4 prises S3. Lancer la collecte continue sur ce
journal aurait : (1) compté des paris de test dans les n de
validation, (2) bloqué les prises officielles correspondantes par la
déduplication (« doublon »), (3) fait démarrer la bankroll officielle
avec des profits de test. Après quelques semaines, impossible de
démêler proprement. C'est le défaut typique qui ne se voit qu'après.

**Correctif (v0.5).** Phase de comptage sur chaque détection
(« test » par défaut, y compris les anciennes lignes), schéma
versionné (`version_schema`), époque de lancement
(`data/epoque.json` : début officiel, empreinte des paramètres,
archive du journal de test, journal reparti vide). Déduplication,
bankroll, clôtures, résultats et rapport sont filtrés par phase. Le
lanceur officiel refuse de démarrer sans époque ou si l'empreinte des
paramètres (`parametres.py`, lue depuis le code) a changé. Tests :
`test_epoque_initialisation_et_verification`,
`test_passage_phases_isolees`,
`test_rapport_ne_compte_que_la_phase_officielle`.

## §C20 — Archive : croissance illimitée et contamination silencieuse (MAJEURE — corrigé)

**Critique.** Trois défauts d'archive, tous irréversibles une fois la
collecte lancée : (1) chaque passage réécrivait ~13 000 relevés
presque tous identiques (59 Mo après une poignée de passages de test)
et le cycle relisait l'archive entière deux fois par passage — la
durée de passage aurait dérivé pendant des semaines ; (2) un relevé
aberrant (cote NaN — qui passait l'ancien `valider`, les comparaisons
NaN étant fausses — cote 99 999, horodatage illisible) entrait dans
l'archive ou plantait le passage ; (3) une ligne tronquée par un
crash rendait `Journal.lire()` et `_lire_archive()` fatals pour
toujours : la mesure serait morte sur un passage interrompu.

**Correctif (v0.5).** Filtre de sanité avant écriture (rejets
journalisés dans `data/rejets.jsonl`, jamais fatals, et les relevés
rejetés n'alimentent ni l'appariement ni les détections) ;
déduplication d'archive par état (un prix inchangé n'est pas réécrit,
état écrit après fsync de l'archive) ; lecture tolérante partout
(lignes corrompues sautées et comptées) ; lecture d'archive fenêtrée
(21 jours) et unique par passage ; écritures fsyncées, réécritures
atomiques. Conséquences assumées et traitées : les clôtures et la
série S2 sont reconstruites par sélection (dernier état connu), pas
par instantané complet — tests `test_cloture_par_selection_archive_dedoublonnee`,
`test_steam_serie_cumulative_sur_instantanes_partiels`. Une clôture
exige en plus que l'archive ait vu l'événement dans les 2 h avant le
début (sinon le « dernier prix » peut être celui d'un marché mort).

## §C21 — Couverture : le périmètre mesuré était minuscule (MAJEURE — corrigé, mesuré)

**Critique.** §C4 acceptait le biais de sélection des appariés, mais
son ampleur n'était pas mesurée par ligue : 15,6 % des événements
Kambi appariés au 2026-12-12. Diagnostic : l'appariement n'était pas
en cause (confiances Pinnacle ≥ 0,96, aucun quasi-appariement
récupérable), c'étaient les 7 ligues Pinnacle de départ face aux
~40 ligues Kambi. De plus l'archive ne stockait pas la ligue des
événements Kambi : le biais par ligue était inobservable après coup.

**Correctif (v0.5).** Le parseur Kambi stocke le chemin de ligue
(termKeys) ; les ligues Pinnacle sont choisies par passage d'après
les chemins Kambi présents (mapping vérifié par découverte, plafond
48 ligues servies par volume décroissant, tennis découvert
dynamiquement) ; le résumé de passage publie la couverture par
chemin. Mesure réelle du 2026-12-12 (252 événements Kambi) :
couverture union **15,6 % → 65,1 %** (Pinnacle seul 61,9 %, 156
événements ; Polymarket 10,7 %). Passages d'endurance du même jour
(plafond relevé à 48 ligues, correctif basket actif) : Kambi
**71,9 % puis 68,9 %**, Winamax 47,4 % puis 44,6 % (409/361
événements, beaucoup de ligues mineures sans équivalent Pinnacle),
Unibet 65,7 % puis 64,7 %. Le basket a en plus révélé des noms
sponsorisés (« Happy Casa Brindisi » vs « New Basket Brindisi ») :
score par jeton distinctif partagé, avec garde anti-faux-positif
(« Paris » ⊂ « Paris Saint Germain » ne suffit plus à apparier).
Restent hors périmètre : les ligues au-delà du plafond, les
événements sans équivalent Pinnacle (coupes mineures, AHL partiel),
et les sports non couverts par la référence. Le périmètre reste
celui des ligues couvertes par les deux sources — les verdicts
doivent continuer à être lus ainsi.

## §C22 — Exploitation continue : mourir en silence (MAJEURE — corrigé)

**Critique.** Le lanceur v0.4 journalisait les échecs, mais rien ne
détectait : un endpoint qui change de format (relevés faux mais
nombreux), un disque qui se remplit (passages en échec en boucle),
une archive corrompue par un crash (cf. §C20), ou la perte du journal
(pas de sauvegarde). Sur des semaines, chaque défaillance silencieuse
devient un biais de mesure indétectable.

**Correctif (v0.5).** `data/sante.json` par source (dernier succès,
échecs consécutifs, volumes) avec alertes dans le log dès 3 échecs
ou une chute de volume > 80 % vs médiane ; sauvegarde gzip
quotidienne du journal et de l'archive (rotation 7 jours) ; garde
disque (passage sauté sous 500 Mo libres) ; reprise après crash
testée (ligne tronquée tolérée, déduplication par phase). Tests :
`test_sante_detecte_chute_de_volume_et_echecs`,
`test_sauvegarde_quotidienne_et_rotation`,
`test_lanceur_saute_passage_si_disque_plein`.

**Endurance mesurée (2026-12-12, 3 passages réels + crash simulé).**
Passage 1 : 25 min 58 s (avant optimisations). Optimisations :
écriture du journal en lot (un fsync par lot), profondeur Kambi
limitée aux familles absentes, résultats plafonnés à 8 appels,
délais Pinnacle 3 s → 1,5 s et Unibet 5 s → 3,5 s, marchés hors
périmètre des books FR filtrés avant archivage (Unibet : ~104 000
relevés annexes écartés par passage). Passage 2 : 21 min 05 s.
Crash simulé (`kill -9` en pleine collecte + lignes déchirées
ajoutées au journal et à l'archive) : journal relu avec 1 ligne
illisible comptée, verrou repris, passage 3 complet en
**16 min 21 s**, 0 erreur, **0 prise en double** (52 prises,
toutes clés uniques), la réécriture atomique du journal a éliminé
la ligne déchirée. Cadence effective à retenir :
`max(15 min, durée du passage)` ≈ 16-20 min. Archive : 141 Mo
après les passages de test (le premier passage v0.5 réécrit tout
une fois pour amorcer la déduplication ; ensuite seuls les prix
changés s'écrivent — passage 3 : 160 relevés Kambi écrits sur
1 426 collectés). La nuit, PMU sans course est journalisé « sans
activité » (pas une panne) : sans cela, 3 fausses alertes par nuit
auraient noyé les vraies.

## §C23 — Books FR supplémentaires : plus d'opportunités, plus de fragilité (MAJEURE — accepté, surveillé)

**Critique.** Ajouter Winamax/Betclic/Unibet comme books visés
multiplie les opportunités S1/S4 mesurables, mais chaque adaptateur
repose sur un endpoint non documenté d'un front qui peut changer ou
se fermer sans préavis (anti-bot, session requise). Deux risques
spécifiques : (1) une source qui meurt en cours de comptage change le
périmètre mesuré — les verdicts doivent être lus par book et par
période, jamais agrégés aveuglément ; (2) les libellés de marchés et
sélections FR (« Nul », noms d'équipes) exigent une canonisation —
une erreur y fabrique de fausses values, d'où le plafond EV S1 et la
canonisation testée (`_selection_canonique`, rejet si irrésoluble).
Les résultats des books sans score live reposent sur la résolution
Polymarket : couverture ROI plus faible, assumée (le ROI reste
descriptif).

**Traitement.** Accepté avec surveillance : mêmes règles de politesse
que Kambi/Pinnacle (GET public du front, aucun contournement, arrêt
net sur 403/429), santé par source (§C22), book journalisé dans
chaque détection (préfixe de `evenement`), détail par book dans
FOURNISSEURS_COTES.md. La mesure survit à la perte d'une source :
le cycle tolère l'échec par source et les compteurs par stratégie
restent lisibles par book.

**Défaut trouvé par l'endurance (2026-12-12, corrigé avant le go).**
Les prises de test se concentraient sur Unibet (47/52) : l'archive a
montré pourquoi — « Plus / Moins But(s) - <équipe> », les totaux de
tirs et les totaux de quart-temps basket étaient mappés « Total »
comme le total du match, fabriquant des values fictives (une prise
S4 à EV +45,7 % était un total d'équipe). C'est exactement le risque
(2) ci-dessus, attrapé parce que la phase test ne compte pas.
Correctifs : libellés de totaux acceptés en correspondance exacte
uniquement (les trois books FR), plafonds d'EV 25 % ajoutés à S2 et
S4 (même logique que S1), tests
`test_totaux_equipe_ne_sont_pas_des_totaux_de_match` et
`test_plafonds_ev_s2_s4_contre_erreurs_de_correspondance`. Leçon :
toute nouvelle source doit passer un passage de test relu à la main
(prises inspectées une à une) avant d'entrer dans le comptage
officiel — c'est dans la checklist de LANCEMENT.md.

## §C17 — Ce que le projet ne peut pas prouver, même parfait

- **La rentabilité réelle** : limites de compte, délais d'exécution
  humains, et correction des prix par les books sont hors mesure.
- **La stabilité des edges** : un edge mesuré sur 30 jours peut
  disparaître le 31e (le book corrige, le marché s'adapte). La
  validation est datée, pas éternelle.
- **Le turf au-delà du Simple** : S3 ne mesure que le Simple Gagnant ;
  rien ne dit que le modèle vaut pour les combinés (prélèvements
  différents, corrélations différentes).
- **Les sports non couverts** : conclusions limitées aux événements
  appariés des ligues collectées.

---

## Journal des passes

| Date | Portée | Critiques majeures trouvées | Correctifs |
|---|---|---|---|
| 2026-12-12 (v0.4) | Projet entier | §C1 CLV mauvais marché, §C2 doublons, §C3 clôture incomplète, §C5 verdict volume, §C6 référence périmée, §C11 fuite calibration S3 | v0.4 (tests test_v04.py) |
| 2026-12-12 (v0.5, pré-lancement) | Ce qui serait irrécupérable après le lancement | §C19 contamination par les tests, §C20 archive illimitée/fragile, §C21 couverture 15,6 %, §C22 exploitation silencieuse, §C23 fragilité books FR | v0.5 (tests test_pre_lancement.py, test_books_fr.py) |

## §C24 — IncompleteRead échappait au filet d'erreurs (corrigé après le go)

Les deux premiers passages officiels (2026-12-12, 22:03 et 22:18 UTC)
ont échoué sur `http.client.IncompleteRead` : cette exception hérite de
`HTTPException`, pas d'`OSError`, donc elle traversait les
`except (URLError, OSError, TimeoutError)` et tuait le passage entier
au lieu de dégrader une source. Correctif : capture de `HTTPException`
dans les quatre lecteurs HTTP + une seconde tentative sur lecture
tronquée dans `get_json`, test de non-régression. Correctif
d'infrastructure pur (aucun seuil, aucun schéma, aucun critère
modifié) : l'empreinte des paramètres de l'époque reste valide, le
comptage officiel n'est pas relancé — aucun passage réussi n'avait
encore été compté au moment du correctif. Leçon : tester les chemins
d'erreur réseau avec les vraies classes d'exceptions de la stdlib,
pas seulement URLError.

Suite §C24 : la capture d'`HTTPException` a transformé le crash en
échec propre, mais la référence Pinnacle restait tronquée par le proxy
d'egress sous urllib (chunked cassé sur ~500 Ko ; curl traverse sans
perte, vérifié). Repli curl ajouté dans `get_json` (même UA, même URL,
uniquement après échec urllib). Sans référence, un passage produit des
détections mais aucune prise mesurable : la santé des sources de
référence est donc un indicateur de premier rang, pas un détail.

## §C25 — Challenge du 2026-12-13 (jour 1 officiel)

Relecture hostile après les premiers passages officiels :
- **Betclic tombait en « réponse vide »** : même troncature proxy que
  §C24, mais sur le POST gRPC-web (la boucle de lecture gardait le lu,
  et le lu était vide). Repli curl ajouté au POST, vérifié en réel
  (414 relevés sur 3 matchs). Leçon répétée : toute lecture réseau
  doit avoir un chemin de repli ou un échec propre par source.
- **Les 6 premières prises reposent sur Polymarket, pas Pinnacle**
  (Pinnacle était tronqué ce passage-là) : leur CLV de référence sera
  mesurée contre la clôture Polymarket, plus faible. Accepté et
  journalisé (`reference_source`), mais si Pinnacle reste fragile,
  S1/S4 valideront contre un étalon dégradé — à surveiller dans les
  rapports (part des prises par source de référence).
- **PMU en timeouts répétés la nuit** : `collecter()` rend 0 relevé
  proprement quand il n'y a pas de course, mais les timeouts comptent
  comme échecs ; S3 ne doit pas être jugée sur des nuits sans courses.
  Le rapport distingue déjà les jours actifs.
- **S2 : 2 599 détections, 0 prise** : le volume de détections steam
  est élevé mais aucune n'a passé le filtre EV — cohérent avec un
  marché qui bouge sans retard exploitable à notre cadence, ou avec
  un seuil trop strict. Le critère d'abandon (< 0,5 signal/jour)
  tranchera ; ne pas assouplir en cours d'époque.
- **Cadence effective ~20 min** (passages de 13-21 min) : les
  clôtures capturées sont donc à ~20 min du coup d'envoi au mieux.
  Accepté dans les paramètres figés, mais la CLV mesurée est une CLV
  « à 20 min », pas la clôture exacte — biais conservateur (elle
  sous-estime l'edge plutôt qu'elle ne l'invente).
- **Betclic ralentissait tout le passage** : ~35 s par appel via le
  proxy, 20 matchs = ~12 min pour une seule source, cadence effective
  dégradée pour toutes les autres. Correctif d'infrastructure :
  curl d'abord (urllib en repli) et plafond ramené à 8 matchs par
  passage. Le plafond de matchs Betclic n'est pas un paramètre de
  stratégie figé ; il borne le temps, pas les critères.

## §C26 — Durcissement de la collecte (demande de Matt, 2026-12-13)

Matt exige une collecte « vraiment solide, pas de pannes ». Audit des
modes de défaillance observés en jour 1 et correctifs :
- **Séquentiel = fragile** : une source lente (Betclic ~35 s/appel)
  retardait toutes les autres, un passage a duré 26 min. Collecte
  désormais **parallèle** (books entre eux, références entre elles,
  ligues Pinnacle en 6 fils) ; l'écriture archive reste séquentielle
  dans le fil principal. Passage réel mesuré : ~10 min contre 17-26.
- **Panne transitoire = source perdue pour le passage** (Winamax
  RemoteDisconnected). Chaque source a maintenant une **reprise**
  (2 tentatives) et un **budget temps** (600 s/tentative) : une
  source qui pend est déclarée en erreur sans bloquer le passage.
  Une exception inattendue d'une source devient une CollecteError
  journalisée, jamais un crash du passage.
- **Repli curl généralisé** : `get_json` et le nouveau `get_texte`
  retombent sur curl pour toute erreur réseau (reset, timeout,
  troncature), pas seulement IncompleteRead. Unibet passe par
  `get_texte`. Le test réel a attrapé un bug de signature dans ce
  repli avant mise en production — d'où la règle : tout correctif
  réseau se vérifie par un passage réel, pas seulement par les tests.
- **Archive sans borne** : seul la lecture était fenêtrée (21 j), le
  fichier grossissait indéfiniment (174 Mo au jour 1). Compactage
  atomique quotidien ajouté au lanceur.
- **Surveillance** : watchdog passé de 30 à 10 min (réinstallation du
  service après remplacement de VM), alerte si un passage dépasse
  45 min, durées par source et par phase journalisées à chaque
  passage pour diagnostiquer sans deviner.
- Limite honnête : « zéro panne » n'existe pas avec des endpoints
  publics non documentés. L'objectif réel est : aucune panne ne
  contamine les mesures, aucune ne passe inaperçue, et la collecte
  repart seule. Les sources fragiles (Unibet DataDome, Pinnacle
  guest, Betclic POST) restent des risques assumés et mesurés par
  `sante.json`.
- **Winamax tombé en RemoteDisconnected systématique** (3 passages) :
  la poignée de main urllib ne passe plus le proxy, curl passe
  (vérifié : handshake 200). Transport curl avec cookie jar pour la
  session socket.io en réel ; urllib conservé pour les tests. Leçon
  §C24/§C25 confirmée une troisième fois : dans cet environnement,
  curl est le transport fiable, urllib le repli — pas l'inverse.
- **Winamax curl trop lent** : le transport curl a réparé la
  connexion mais chaque poll Engine.IO rouvre une connexion ; sans
  borne, la collecte dépassait le budget source (600 s). Bornes
  ajoutées : 20 s par tournoi, 240 s par collecte, rendu partiel
  plutôt qu'échec total. Vérifié en réel : 1 152 relevés en 237 s.

## §C27 — Gardes S3 contournées (2026-12-13, jour 1 officiel)

Audit des 13 premières prises S3 (journal officiel, 2026-12-13) :
- **Masse inconnue = garde contournée** : la garde pool minimum ne
  rejetait que si `masse_centimes is not None`. Sans citations
  (réunions secondaires, nuit), la masse vaut None et la prise
  passait. Cas réels : R9C1 (aucun relevé avec masse) et R2C4
  Hong Kong Vase (masse inconnue à la détection, pool resté à
  642 € max sur la journée, très sous les 10 000 € requis).
- **Détections hors fenêtre T-2** : 3 prises détectées après
  l'heure de départ (R2C10 +2 min 22, R3C3 +2 min 26 ×2) — le
  rapport lu est alors la clôture du pool, et la rétention
  mesurée contre l'argent tardif devient circulaire ; 1 prise à
  T-3 h 54 (R2C4, pool non formé). Les 8 restantes sont à
  T-65 s … T-177 s, conformes en pratique.
- Correctif : rejet explicite si masse inconnue ; rejet si
  détection après le départ ou plus de 30 min avant (cible T-2,
  cadence de passage ~15 min). La fenêtre entre dans l'empreinte
  des paramètres : le comptage S3 repart à zéro au déploiement
  (sous-époque `s3_comptage_depuis` dans epoque.json), les 13
  prises restent journalisées mais ne comptent plus. S1/S2/S4
  inchangées. Perte : 1 jour de S3 (13/500) contre une preuve
  propre.
- Vigilance associée : 4 prises sur la même course (R4C3) —
  corrélées ; le n effectif de S3 est inférieur au n nominal,
  à garder en tête au jugement des 500.
## §C28 — Durées de passage inattribuables et compactage non quotidien (2026-12-13)

Constat (journal lanceur du 2026-12-13, passages officiels) : la durée
des passages dérive de ~745 s (07:27 UTC) à 886 s (13:11 UTC), soit
près de l'intervalle de 900 s ; la cadence effective se réduit
d'autant (impact S2 steam, fenêtre T-2 de S3, âge des clôtures CLV).
Trois causes d'observabilité, prouvées dans le code :

1. Le cycle calcule `durees_sources` et `durees_phases`
   (`cycle.py`), mais la liste blanche de `ligne.update` dans
   `lanceur.boucle` ne les recopie pas : elles n'atteignent jamais
   `lanceur.log`. La dérive est donc inattribuable par source.
2. `dernier_compactage` est en mémoire : chaque redémarrage du
   service (remplacements de VM quasi horaires le 2026-12-13) relance
   le compactage — réécriture complète de l'archive (361 Mo,
   646 112 lignes, ~7 s de parsing + écriture) — au lieu d'une fois
   par jour. Vérifié : compactage présent aux passages de 13:11 et
   13:37 UTC le même jour. L'archive croît d'environ 300 Mo/jour ;
   à fenêtre de 21 jours, l'état stationnaire avoisinera 6 Go.
3. `alerte_duree` ne se déclenchait qu'au-delà de 2 700 s (45 min),
   très au-delà de l'intervalle de 900 s : un passage qui mange la
   cadence ne laissait aucune trace d'alerte.

Correctif (journalisation et robustesse uniquement — aucun paramètre
de stratégie, empreinte inchangée) : recopier `durees_sources`,
`durees_phases`, `ligues_pinnacle`, `profondeur_evenements` et
`detections_par_strategie` dans la ligne de journal ; persister la
date du dernier compactage dans `data/compactage.etat` ; alerter dès
que la durée dépasse l'intervalle. 2 tests ajoutés, suite 127/127.

Vérifications négatives du même audit : l'Euroleague basket à 0/10
en appariement n'est pas un défaut — Pinnacle (ligue 382) n'a pas
encore ouvert les matchs des 15-16 décembre (seul le futur
« vainqueur » est en ligne au 2026-12-13 13:46 UTC) ; l'appariement
des 10 affiches Kambi contre les noms Pinnacle donne des confiances
de 0,85 à 1,00, au-dessus du seuil de 0,75. Les alertes PMU
« chute de volume » (10-12 relevés contre médiane 84) sont
transitoires entre courses : le passage suivant revient à 80-96
relevés sans erreur ; le libellé « format probablement changé »
surestime le diagnostic sur un seul passage.

## §C29 — L'attribution §C28 était illusoire, la page comptait faux, S3 corrélé (2026-12-13 soir)

Audit des 5 premiers passages journalisés par §C28 (14:28–16:03 UTC,
§C28 étant entré en service par les redémarrages du watchdog après
remplacements de VM, avant tout push GitHub) :

1. **`durees_sources` ne mesure pas les sources.** `_collecter_parallele`
   calculait `maintenant - début` pour chaque source *après* la fin du
   bloc parallèle : les 4 books affichent tous 368,1 s, les 3
   références 89,1 s — la durée du bloc, copiée. L'attribution par
   source promise par §C28 n'existait pas.
2. **~48 % du passage restait sans phase.** Books ~350 s + références
   ~89 s pour un total de 845–1 096 s : journal, appariement,
   détections, lecture d'archive/S2 et clôtures n'étaient pas
   chronométrés. C'est le plus gros morceau, et il croît avec
   l'archive (417 Mo de relevés, 20–26 k doublons triés par passage).
3. **La page publique comptait S3 faux.** `generer_page.py`
   n'appliquait pas le filtre de sous-époque §C27 : 34 prises S3
   affichées contre 17 comptées le 2026-12-13 à 16:46 UTC. Le
   rapport hebdomadaire, lui, appliquait le filtre — deux compteurs
   publics divergents.
4. **S3 : 17 prises, 4 courses.** Post-reset : 6 prises sur R1C7,
   6 sur R5C3, 3 sur R1C8, 2 sur R4C7. Un seul gagnant par course :
   le n effectif est très inférieur à 17, et le critère « 500 paris »
   doit se lire avec le nombre de courses distinctes à côté.

Correctifs (observabilité et comptage d'affichage uniquement — aucun
paramètre de stratégie, empreinte inchangée) : fin chronométrée par
source dans le fil de collecte ; phases `journal`, `detections`,
`archive_s2`, `clotures_resultats` ajoutées à `durees_phases` ;
filtre S3 partagé par la page ; le rapport affiche prises et
événements distincts (courses pour S3) avec le plus gros paquet.
3 tests ajoutés (`tests/test_c29.py`), suite 129/129 (le test de
performance d'appariement, seuil 5 s, est sensible à la charge de
la machine et passe isolé).

Cadence réelle du 2026-12-13 : passages de ~14 min + intervalle de
15 min = démarrages toutes les ~30 min (médiane), avec 6 écarts
> 40 min liés aux remplacements de VM. La CLV mesurée est donc une
CLV « à ~30 min », plus conservatrice que le « ~20 min » annoncé —
à rappeler dans les verdicts. Le compactage quotidien §C28, lui,
fonctionne (`compactage.etat` = 2026-12-13, un seul compactage).

## §C30 — Le traitement local mangeait la cadence (2026-12-13)

**Constat (première attribution §C29, passage 16:58 UTC, 966 s)** :
la collecte ne représentait que ~450 s ; le reste était du calcul
local qui croît avec l'historique — archive/S2 269 s,
clôtures/résultats 173 s, et Unibet 353 s côté sources.

**Mesures sur données réelles (780 300 relevés, avant → après)** :
lecture d'archive 67 s → 0,2 s en régime établi (cache incrémental :
seuls les octets ajoutés sont parsés ; compactage = relecture
complète) ; S2 steam 298 s → 54 s (fenêtre 6 h + graine d'état
cumulatif, séries de référence construites une fois par source) ;
clôtures référence 112 s → 18 s (index par événement au lieu d'un
balayage par détection). Journal lu une fois par passage au lieu de
trois. Unibet : ligues en parallèle (3 fils, délai poli par hôte
sérialisé par verrou).

**Ce qui pourrait rendre ces optimisations fausses, et les garde-fous** :
(1) fenêtre steam : un mouvement à cheval sur la borne pourrait être
manqué si un trou de collecte dépassait 6 h — les trous observés
sont ≤ 46 min, et la graine préserve l'état cumulatif ; équivalence
vérifiée sur données réelles pour les détections récentes.
(2) cache : une ligne partielle n'est jamais consommée (seules les
lignes terminées par \n comptent) ; inode ou taille rétrécie force
une relecture complète — tests dédiés. (3) parallélisme Unibet :
sans verrou, le délai poli par hôte devenait racy ; verrou ajouté.
Aucun paramètre de stratégie touché (empreinte inchangée) : ce sont
des changements d'infrastructure, pas de sélection.

## §C31 — S3 mesurait dans le vide depuis le lancement (2026-12-14)

**Constat (watchdog 09:26, vérifié indépendamment)** : 457 détections
S3 officielles, 42 prises, **0 clôture et 0 résultat**, pendant que
S1/S2/S4 accumulaient des dizaines de milliers de clôtures et
13 607 résultats. La stratégie turf — celle dont le verdict exige
500 paris — ne produisait aucune mesure de rétention exploitable
côté résultats, en silence.

**Deux causes prouvées** : (1) famine de budget dans
`passage_resultats` : un seul plafond de 8 appels par passage,
consommé par les événements sportifs irrésolus en tête de file et
retentés à chaque passage ; le premier événement PMU arrivait en
position 205/264, jamais atteint. Le résumé des résultats n'était
pas journalisé, donc la famine était invisible. (2) clôtures turf
jamais capturées : les relevés PMU portent le marché complet
« turf:simple_gagnant » là où `capturer_clotures` cherchait le
suffixe « simple_gagnant » — clé d'index incompatible.

**Correctifs** : courses PMU traitées en premier avec budget dédié
(8/passage), résumé des résultats journalisé dans le log du
lanceur, repli de clé marché pour les clôtures turf. Rattrapage
vérifié possible : les arrivées PMU des 12 et 13 décembre se
récupèrent encore (test direct OK), donc aucune donnée perdue —
les résultats et clôtures S3 se reconstruisent au fil des passages.

**Leçon** : un compteur à zéro sur une stratégie entière doit être
une alerte, pas un état. Le rapport hebdomadaire lit désormais les
résultats par stratégie ; un zéro persistant sur S3 y sera visible.

## §C32 — Le service pesait 3,2 Gio et grossissait sans borne (2026-12-14)

**Constat** : le processus de collecte occupait 3,24 Gio de RAM pour
1,2 million de relevés, et tout croissait linéairement — archive
21 jours en mémoire (~600 000 relevés/jour → 12 millions à terme),
journal entier relu et réécrit à chaque passage (~40 000
lignes/jour). Le 14 décembre au matin, un processus concurrent de
3 Gio a suffi à faire tuer le service 4 fois (trou de 55 min,
aucune contamination). La collecte « très solide » exigée par Matt
ne peut pas reposer sur un processus qui sature la machine.

**Correctifs, tous à mesures identiques** :
- Journal lu et réécrit en flux : seuls les agrégats (bankroll,
  clés de déduplication, mises par événement, clés S2) et les
  détections en attente de clôture/résultat restent en mémoire.
  La réécriture remplace les lignes modifiées et recopie les
  autres telles quelles, lignes illisibles comprises.
- Clôtures et résultats : relevés ciblés lus en flux sur
  l'archive disque (pré-filtre par événement, réduction au dernier
  relevé par clé avant le début — exactement ce que les captures
  sélectionnent, plus le dernier score par événement). Aucune
  borne d'âge : un relevé de référence vieux de 4 jours reste le
  dernier état connu et compte dans la clôture (test de
  régression dédié).
- Cache mémoire réduit à 12 h (S2 seul) ; la graine d'état S2 est
  retrouvée en flux sur le disque, identique à la graine calculée
  sur archive complète (prouvé sur données réelles : 17 563
  graines, 0 différence).
- Chargement du cache en flux avec seuil (l'ancien `f.read()` +
  `splitlines()` doublait le fichier en RAM), `slots` et
  internement des chaînes répétées, `malloc_trim` après parsing.
- Compactage : relevés sportifs 5 jours, relevés PMU conservés
  sans limite (la rétention S3 se calcule sur l'historique
  complet ; ~0,1 % du volume).
- `MemoryMax=2500M` dans l'unité systemd : redémarrage propre
  plutôt que kill aléatoire sous pression.

**Équivalences prouvées sur données réelles** : clôtures
414/414 et 0 différence sur 8 522 détections en attente entre
ancien et nouveau chemin ; graine S2 identique ; empreinte des
paramètres inchangée. **Mémoire mesurée : 491 Mio contre
3 244 Mio**, et bornée (fenêtre 12 h + événements en attente),
là où l'ancien chemin croissait sans limite.

**Limite honnête** : le passage en flux sur l'archive disque
coûte ~12 s par passage aujourd'hui, croissant avec la taille du
fichier (bornée par le compactage 5 jours : ~3 millions de
lignes à terme, ~30 s). Acceptable dans un passage de 600 s.

## §C33 — La file résultats ne se vidait jamais (2026-12-14)

Constat (watchdog 12:43 CET, vérifié) : cadence effective ~17 min
devenue structurelle — 5e passage consécutif >15 min, phase
clotures_resultats ~521 s stable alors que rattaches=0 depuis
3 passages. Le rattrapage §C31 était résorbé ; la phase ne
retombait pas.

Cause prouvée : `resultat_turf` rendait None pour tout cheval
absent de l'arrivée officielle. Or un PARTANT tombé/arrêté n'a pas
d'ordreArrivee (vérifié sur R1C7 du 13-12 : chevaux 2 et 11,
statut PARTANT, ordreArrivee null) — ses détections restaient en
attente pour toujours. 31 événements PMU en attente, budget
8/passage, ordre de file stable : les mêmes 8 courses étaient
retentées à chaque passage (16 appels × 30 s de politesse ≈ 480 s)
sans jamais rien rattacher, et les courses au-delà du budget
n'étaient jamais atteintes. Même schéma côté sportif : 8 appels
Polymarket/passage sur des événements irrésolus, retentés sans
backoff.

Correctif :
- statuts participants récupérés avec l'arrivée ; mapping turf :
  place 1 = gagne, place >1 ou PARTANT sans place = perdu,
  NON_PARTANT = rembourse (profit 0, déjà géré par profit_paper).
  Sans statuts (ancien format), comportement prudent inchangé.
- file triée par début croissant dans chaque famille : elle se
  vide au lieu de tourner.
- backoff persistant (data/resultats_etat.json) : événement tenté
  sans succès reporté 30 min, fenêtre doublée jusqu'à 6 h ; un
  succès efface l'entrée ; un événement jamais tenté (budget) ne
  compte pas comme échec.
- pas d'appel PMU avant départ+20 min (arrivée non publiée avant).
- lectures post-course PMU espacées de 10 s au lieu de 30 s
  (aucune sensibilité cotes live ; la collecte en fenêtre T-35
  reste à 30 s).
- verrou de politesse dans get_json (réservation atomique du
  créneau, même défaut que §C30 Unibet).

Preuves (données réelles, copie du journal) : round 1 : 30
rattachés (production : 0) ; rounds 2-3 : 97 puis 81 rattachés,
phase 210 s pendant la vidange, 38 événements sportifs reportés
par backoff. État stable attendu : appels PMU = courses du jour
fraîchement terminées seulement, phase <~100 s, cadence 15 min
restaurée. 142 tests verts (1 échec environnemental sur copie
partielle, vert sur dépôt complet), empreinte inchangée.

Ce qui pourrait rendre ce correctif faux : un statut PMU
inattendu (le mapping ne rembourse que sur NON_PARTANT explicite ;
tout autre statut non vide = perdu, à surveiller si PMU introduit
un statut « annulé » distinct — les courses annulées rendraient
alors des perdu au lieu de remboursé ; aucun cas observé). Le
backoff peut retarder un résultat sportif légitime de quelques
heures au pire (plafond 6 h) — sans effet sur les mesures, les
clôtures étant indépendantes.

## §C34 — Clôtures de référence périmées (2026-12-14)

Constat (watchdog 15:56 CET, vérifié) : pendant la maintenance
Pinnacle (depuis 12:29 UTC), capturer_clotures_reference prend le
dernier relevé de référence avant le début — quel que soit son
âge. Distribution mesurée sur les 52 clôtures de référence des
prises : médiane 5,4 min, max normal ~26 min ; les 2 prises du
match de 13:00 UTC pendant la panne portent une « clôture » vieille
de 55 min. 60 prises Pinnacle à événements futurs sont exposées si
la maintenance dure. Une clôture vieille de plusieurs heures
biaise le CLV (elle mesure un état de marché qui n'est plus la
clôture) sans aucun signal dans le journal.

Correctif : âge du dernier relevé de référence journalisé à la
capture (age_cloture_reference_min) ; au-delà de 45 min (max
normal mesuré 26 min + marge), la clôture est périmée : valeur
conservée pour réanalyse, mais clv_reference rend None (repli
book, compté et signalé dans le rapport). Rétro-remplissage des
âges existants depuis l'archive : 58 564 clôtures âgées, 808
périmées (1,4 %, surtout périodes de cadence dégradée) ; effet
sur le titre S1 : +7,89 % -> +7,84 % (n inchangé, 1 prise en
repli book). Le seuil de 45 min est une convention de mesure,
pas un paramètre de stratégie : il ne change ni les détections
ni les prises, seulement la validité d'une clôture — même classe
que §C1 (mesurer contre la mauvaise clôture).

Ce qui pourrait rendre ce correctif faux : un marché de
référence légitimement figé >45 min avant le début (marché
illiquide sans mouvement) serait exclu à tort ; le coût est une
perte de n, pas un biais — le sens conservateur. Les clôtures
d'avant §C34 sans âge rétro-rempli (archive purgée) restent
tolérées : le rétro-remplissage couvre tout l'historique actuel.

## §C35 — Unibet à moitié aveugle sans le dire (2026-12-15)

**Le défaut.** Le 2026-12-15 au matin, Unibet ne fournissait plus
que ~50 % de ses relevés (557 contre 1 166) avec 0 échec affiché.
Première hypothèse (rareté des fixtures un mardi) réfutée par la
sonde des pages événements : DataDome servait des pages de défi
anti-bot sur environ la moitié des pages événements, et
`collecter_ligue`/`collecter` avalaient ces échecs tant que le
total n'était pas vide. La santé ne voyait rien : ni échec franc,
ni chute sous le seuil de 20 % de la médiane.

**Le correctif.** (1) Le défi DataDome est détecté et nommé
(marqueurs datadome + aucun JSON SSR), avec une seule reprise
polie après 15 s, plafonnée à 8 par collecte (sans plafond, les
reprises faisaient dépasser 600 s à la collecte — mesuré) — aucun contournement. (2) Bilan des échecs
partiels par collecte (événements tentés/échoués, motifs),
journalisé dans la ligne de passage et dans sante.json, avec
alerte si ≥30 % des événements échouent (≥5 tentés) : le ratio
distingue une dégradation d'une rareté de fixtures. (3) Pression
réduite : délai inter-pages 3,5 → 5,0 s (le verrou par hôte
sérialise le débit, les fils ne font que recouvrir les latences).

**Mesures du correctif (2026-12-15).** Collecte réelle sur copie :
351 s, 19 événements, bilan 20/39 en échec (19 DataDome). Les
reprises récupèrent peu : le défi est persistant par session/IP
(un pot de cookies de transport n'y change rien — testé, aucun
cookie émis). Notre IP est probablement marquée après les sondes
du jour ; le taux peut refluer si la pression baisse. Si le bilan
reste >30 % plusieurs jours, l'étape suivante est un espacement
à 8 s ou un périmètre réduit — jamais un contournement. Impact
mesures : les détections Unibet manquantes sont absentes, pas
fausses ; S1/S4 accumulent plus lentement (879 détections au
passage de 10:42 UTC malgré tout).

**Ce qui pourrait rendre ce correctif faux.** La signature
DataDome repose sur deux marqueurs textuels : un changement de
page de défi la rendrait aveugle (le bilan compterait alors des
« page_sans_releves », toujours visible). Le coût : Unibet plus
lent par passage (351 s mesurés, budget source 600 s), borné.
