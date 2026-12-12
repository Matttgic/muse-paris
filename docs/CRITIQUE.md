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

Dernière passe complète : 2026-12-12 (v0.4).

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
