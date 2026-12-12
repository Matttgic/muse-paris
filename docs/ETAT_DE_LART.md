# État de l'art honnête — value betting sportif et turf

Synthèse de recherche (décembre 2026). Les chiffres CLV les plus précis
proviennent de rapports techniques et vendeurs d'outils 2026 —
convergents entre eux et avec la théorie, mais non relus par les pairs :
le projet doit les **remesurer** sur ses propres données paper avant
d'en faire des seuils de décision.

## Verdict en cinq points

1. **Le mécanisme documenté est le prix, pas la prédiction du
   vainqueur.** Un pari est rentable en espérance si la cote obtenue
   dépasse la cote juste. Le meilleur estimateur public de cette cote
   juste : la ligne de clôture Pinnacle, marge retirée (devig Shin ou
   Power — le proportionnel laisse un biais favori-outsider résiduel).
2. **La CLV se détecte en centaines de paris ; le ROI exige des
   milliers.** Distinguer un ROI de +3 % du hasard à cote ~2,00 demande
   ~4 000 à 9 000 paris indépendants. Tout bilan de 100-300 paris est
   quasi muet sur le ROI.
3. **Les edges réels sont minces et fragiles** : +2 % à +5 % de ROI dans
   les meilleures configurations publiques, décroissants dans le temps,
   survivant mal aux corrections pour tests multiples. Et les books
   soft limitent les comptes gagnants : la monétisation est plafonnée.
4. **Au turf, l'adversaire est le prélèvement** : ~14-15 % sur le
   Simple, jusqu'à ~28-30 % sur le Quinté+ ordre. Miser le favori PMU
   rend environ −12 % : le biais favori-outsider ne suffit pas, il faut
   battre le pool de plus que le prélèvement, avec un rapport final
   inconnu au moment de miser.
5. **Martingale, systèmes de mise et tipsters « sûrs » sont du bruit.**
   Aucun système de mise ne change l'espérance d'un pari (preuve :
   E[profit] = −e × E[turnover] pour toute règle de mise). Sur 1 000
   tipsters sans skill, ~101 affichent ≥60 % de réussite sur 50 picks :
   les classements de tipsters sont une illusion statistique.

## Ce que disent les études CLV

| Étude | Données | Résultat |
|---|---|---|
| StatPair | 25 007 matchs, 20 ligues, 2022-2026 | Paris battant la clôture no-vig : **+4,5 %** de ROI ; ceux qui la manquent : **−8,5 %**. Relation monotone (CLV ≥10 % → +9,9 % ; CLV ≤−10 % → −19,6 %), tenue sur 4 saisons |
| SportsLabs SLR-2026-01 | 30 632 matchs, 2012-2025 | La CLV prédit le ROI ~1-pour-1 (pente 0,91 ± 0,09) et détecte un edge avec ~300× moins de paris que le ROI |
| OddsHub (vendeur) | 25 954 paris réels, 2026 | CLV moyen +4,9 %, ROI +2,8 % ; le ROI hebdomadaire oscille (−2,6 % à +4,4 %) pendant que la CLV reste stable (+4,1 % à +5,3 %) : **le profit saute, la CLV non** |

Pourquoi la CLV converge vite : l'écart-type d'une CLV individuelle est
de 5-10 points, contre ~100 points pour le profit d'un pari à cote 2,00.
Détecter une CLV moyenne de +2 % (σ = 10 %) demande ~100 paris ; avec
σ = 15 %, ~220. Le projet mesure son propre σ plutôt que de reprendre
ces chiffres.

**Limites de la CLV** : elle suppose le prix réellement obtenu (dans
l'expérience Kaunitz, ~30 % des prix repérés avaient déjà bougé à la
vérification) ; elle exige un benchmark unique (Pinnacle), des
horodatages exacts et un devig Shin/Power ; elle prouve un edge de
prix, pas une capacité à le monétiser (limites de compte).

## L'expérience Kaunitz et son correctif moderne

Kaunitz, Zhong & Kreiner (2017) : parier là où un book s'écarte du
consensus a donné +3,5 % sur 56 435 paris simulés, +8,5 % en argent
réel sur 5 mois — avant limitation des comptes à ~1,25 $ de mise max.

La réplication SportsLabs corrige l'histoire : la règle « meilleur prix
> cote juste Pinnacle + 2 % » donne +4,7 % de ROI et +3,4 % de CLV, mais
**aucune configuration ne survit à une correction de Holm sur 75
tests**, le ROI décroît après 2018 — **mais la CLV reste positive
(+2,6 % à +3,3 %) dans chaque sous-période**. La même règle construite
sur la moyenne du marché au lieu du sharp **perd** −2,7 % : le benchmark
doit être sharp, pas moyen. Les modèles de prédiction propres
(Dixon-Coles, Elo) sont pires que la clôture sur les grandes ligues :
leur place est dans les marchés minces.

## Steam moves

Un mouvement rapide de Pinnacle suivi d'un book lent = prix périmé.
Backtest vendeur (281 matchs, oct. 2026, marchés US) : après un
mouvement Pinnacle favorable, l'ancien prix battait la clôture 76,9 %
du temps, contre 64,9 % sans mouvement. Mécanisme réel, mais l'edge
dépend entièrement de la latence d'exécution : en paper, horodater le
signal et appliquer un délai réaliste, sinon on mesure un edge fantôme.

## Biais favori-outsider

La régularité la plus répliquée des marchés de paris : les parieurs
surpayent les outsiders. Rendements historiques en pari mutuel : ~85
cents par dollar près de la cote paire, ~63 cents à 30/1, ~39 cents à
100/1+. Conséquences pour le projet :

- Ne pas parier les longshots « parce qu'ils paient gros » : c'est le
  côté taxé par le biais.
- Ne pas parier les favoris aveuglément : au PMU, le favori rend
  −12,33 % à la cote de départ (87 444 courses).
- Exploitation correcte : **relative** — chercher, parmi favoris et
  cotes moyennes, les prix supérieurs au prix juste de plus que le
  prélèvement. Et méfiance envers tout modèle qui trouve de la « value »
  surtout sur les outsiders : presque toujours un défaut de calibration
  dans les queues.

## Turf : les chiffres qui structurent

- Prélèvement : ~14-15 % Simple, ~18 % Couplé, ~22 % Tiercé, ~25 %
  Quarté, ~28-30 % Quinté+ ordre. Le choix du type de pari est le
  levier le plus puissant : passer d'un combiné au Simple vaut une
  quinzaine de points à compétence égale.
- L'argent tardif (gros joueurs, masse commune) déplace les pools dans
  les dernières minutes : un modèle turf doit prédire le **rapport
  final**, pas comparer sa probabilité au rapport du matin.
- Petits pools : sa propre mise déplace le rapport ; filtrer par taille
  de pool.
- Équivalent turf de la CLV : prix à la décision vs rapport final net
  de prélèvement.

## Pièges statistiques (résumé)

- **Tests multiples** : 100 règles aléatoires de 100 paris → 99,9 % de
  chances qu'une atteigne +10 %. Pré-enregistrer, compter les essais,
  holdout temporel intact.
- **Lookahead** : cote de clôture en feature, stats de saison entière
  appliquées au début de saison, horodatages non synchrones. Parade :
  walk-forward strict, features reconstruites sur préfixe tronqué.
- **Biais de sélection/survie** : ne rapporter que les stratégies
  survivantes fabrique un edge. Toutes les stratégies lancées sont
  journalisées et rapportées, y compris les mortes.
- **Dégradation backtest → live** : les modèles publics perdent
  typiquement 30-60 % de leur edge annoncé en déploiement réel.
- **Calibration d'abord** : log-loss/Brier vs clôture Pinnacle et courbe
  de calibration avant tout discours de profit.

## Tailles d'échantillon (cote ~2,00, paris indépendants)

| Objectif | Paris nécessaires |
|---|---|
| Distinguer un ROI +4 % de zéro (95 %) | ~2 400 |
| Distinguer un ROI +3 % de zéro (95 %) | ~4 300 |
| Distinguer un ROI +2 % de zéro (95 %) | ~9 600 |
| ROI +3 % à cote 10,00 | ~22 400 |

Corollaires : un parieur sans edge a ~48 % de chances d'être en profit
après 500 paris à cote 2,00 ; un vrai edge de +4 % laisse encore ~31 %
de chances d'être en perte après 100 paris. Les paris corrélés
réduisent l'échantillon effectif : bootstrap par grappes (match,
journée, course) pour les intervalles.

## Mise

Kelly fractionné uniquement. Simulations (1 000 paris, edge fort) :
drawdown médian maximal ~42 % en Kelly plein, ~24 % en demi-Kelly,
~14 % en quart-Kelly. L'incertitude sur p est l'argument décisif :
shrinker p vers la probabilité du marché sharp, caps par pari et par
événement. Le projet retient Kelly 1/8 (plus conservateur que la
littérature, adapté à des probabilités estimées sur données gratuites).

## Sources

1. StatPair — CLV : 25 007 matchs, +4,5 % / −8,5 %. https://statpair.com/blog/closing-line-value-clv-betting-strategy
2. SportsLabs SLR-2026-01 — 30 632 matchs, devig Shin/Power, correction de Holm, CLV prédit le ROI 1-pour-1. https://sportslabshq.com/media/research/SportsLabs-SLR-2026-01-Pricing-Mispricing-Staking.pdf
3. OddsHub — 25 954 paris réels (vendeur). https://www.oddshub.io/blog/does-value-betting-work
4. Kaunitz, Zhong & Kreiner (2017), résumé MIT Technology Review. https://www.technologyreview.com/2017/10/19/67760/the-secret-betting-strategy-that-beats-online-bookmakers/amp/
5. Upside — steam chasing (vendeur, 281 matchs). https://upside.tools/research/steam-chasing-sports-betting
6. Cheval Vapeur — pari mutuel, prélèvement, favori PMU −12,33 %. https://chevalvapeur.fr/guides/comment-marche-le-pari-mutuel
7. JepTurf — prélèvements PMU par type de pari. https://jepturf.net/larealiteturf/
8. Riley & Li (2023), Journal of Gambling Studies — tipsters : prédictions meilleures, résultats monétaires identiques. https://researchnow-admin.flinders.edu.au/ws/portalfiles/portal/82761051/Riley_Betting_P2023.pdf
9. Brown & Reade (2019), EJOR — la foule agrégée rend +1,317 % ; sélectionner les « meilleurs » tipsters n'améliore rien. https://centaur.reading.ac.uk/78439/1/OddsportalEJORrev4.pdf
10. TipManager — pièges de backtest (tests multiples, lookahead). https://tipmanager.net/en/learn/backtesting-pitfalls
11. WINS Academy — variance et tailles d'échantillon. https://www.wcwins.com/academy/lessons/variance-correlation-sample-size
12. SportsBettingMath — variance quadratique en la cote. https://www.sportsbettingmath.org/en/learn/ev-variance-sample-size/
13. Olympus Bets — Kelly vs flat : drawdowns simulés. https://app.olympus-bets.com/?page=guides&guide=kelly-criterion-vs-flat-betting
14. Martingale : preuve d'espérance inchangée. https://provablyfairplay.com/martingale-why-it-fails/
