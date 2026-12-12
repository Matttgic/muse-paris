# Stratégies — hypothèses falsifiables

Quatre stratégies en parallèle, chacune avec : mécanisme économique
(qui perd en face ?), données requises, critère de validation,
critère d'abandon. Les seuils ci-dessous sont **pré-enregistrés** : les
modifier relance le compteur de la stratégie concernée.

Règles communes :
- Paper trading d'abord. Aucun capital réel sans validation.
- Journalisation exhaustive (détections prises ET rejetées, avec motif).
- Pas d'arrêt sur le ROI : trop bruité. Les arrêts anticipés ne sont que
  rupture de données ou risque.
- Critère sport principal : **CLV vs clôture Pinnacle deviggée (Shin)**.
  Validation si CLV moyenne > 0, borne basse IC 95 % > −0,5 %, n minimum
  atteint, sur au moins 30 jours actifs.
- Mise paper : Kelly 1/8, plafonds 2 %/pari et 5 %/événement.

---

## S1 — Value vs référence sharp (Pinnacle)

**Hypothèse.** Les bookmakers récréatifs FR cotent certains marchés avec
retard ou avec une marge mal répartie ; quand leur cote dépasse la cote
juste Pinnacle (devig Shin) d'au moins 3 % d'EV, parier ces écarts bat
la clôture en moyenne.

**Mécanisme.** Le book FR optimise son exposition et son marketing, pas
la précision de chaque prix ; Pinnacle agrège l'argent informé.

**Données.** Cotes Pinnacle (PinnFeed Free, relevé 15 min), cotes FR
(The Odds API `fr`), clôtures Pinnacle archivées par nos relevés,
résultats (football-data.org). Sports de départ : football (1X2,
totaux), tennis (vainqueur).

**Règle.** Prendre si EV ∈ [3 %, 25 %] vs probabilité juste Shin.
Au-delà de 25 %, correspondance suspecte → rejet journalisé.

**Validation.** n ≥ 150 paris jouables, ≥ 30 jours actifs, CLV moyenne
> 0 avec borne basse IC 95 % > −0,5 %. n recalculé une fois après les 50
premiers paris à partir de l'écart-type de CLV mesuré
(n = (1,96·σ/0,02)² ; σ = 8 % → n ≈ 62 pour détecter +2 %).
Contexte (voir ETAT_DE_LART.md) : les paris battant la clôture no-vig
rendent +4,5 % de ROI contre −8,5 % pour ceux qui la manquent (25 007
matchs) ; la CLV prédit le ROI ~1-pour-1. En revanche, prouver un ROI de
+3 % exigerait ~4 000-9 000 paris : le ROI reste descriptif.

**Abandon.** CLV moyenne ≤ 0 avec borne haute IC 95 % < +0,5 % à
n ≥ 150, ou volume jouable < 1/jour actif sur 30 jours (stratégie
inexploitable en gratuit).

## S2 — Steam moves (mouvement de la référence)

**Hypothèse.** Quand Pinnacle bouge fort (chute de cote ≥ 4 % en
probabilité implicite relative entre deux relevés), les books FR mettent
du temps à s'aligner ; parier le book encore en retard capture une
partie du mouvement.

**Mécanisme.** L'argent informé arrive d'abord chez le sharp ; les
books récréatifs ajustent avec latence et par paliers.

**Données.** Relevés Pinnacle horodatés à 5-15 min (archive maison),
cotes FR au même instant. Limite honnête : avec un délai source de 30 s
et un relevé à 15 min, on ne capte que les mouvements lents ; les steams
de quelques secondes sont hors de portée du gratuit.

**Règle.** Référence en chute ≥ 4 % entre deux relevés ET EV du book FR
> 0 vs nouvelle probabilité juste.

**Validation.** Même critère CLV que S1, n ≥ 100 (volume attendu plus
faible), ≥ 30 jours actifs.

**Abandon.** CLV ≤ 0 à n ≥ 100, ou moins de 0,5 signal/jour actif :
le gratuit est trop lent pour cette stratégie, verdict assumé.

## S3 — Turf : inefficiences de pools PMU

**Hypothèse.** Dans les pools PMU, certains chevaux sont sur- ou
sous-joués par rapport à leur probabilité réelle (effets de popularité,
numéros, jockeys médiatiques). Un modèle maison simple (forme récente,
terrain, distance, gains) peut repérer des rapports probables à T-2/T-1
qui conservent un avantage après l'argent tardif.

**Mécanisme.** Le pool agrège des parieurs récréatifs ; le prélèvement
est la marge à battre : ~14-15 % sur le Simple, ~18 % Couplé, jusqu'à
~28-30 % sur le Quinté+ ordre. La répartition entre chevaux n'est pas
efficiente au niveau d'un marché sharp, mais le favori PMU rend déjà
−12,33 % à la cote de départ (87 444 courses) : il faut battre le pool
de plus que le prélèvement, pas seulement « trouver le gagnant ».
Conséquence : commencer par le Simple Gagnant/Placé (prélèvement le
plus bas), pas par les combinés.

**Données.** Partants, rapports probables et rapports définitifs PMU.fr
(archive maison relevée avant départ), résultats officiels, agrégats
Turfin Data pour les statistiques de référence.

**Règle.** Prendre si EV ≥ 10 % vs probabilité du modèle au rapport
probable T-2 (marge de sécurité pour l'argent tardif, qui déplace les
pools dans les dernières minutes). Simple Gagnant/Placé uniquement au
départ. Mises paper plates d'abord (le Kelly turf attendra un modèle
calibré). Filtrer les petits pools : sa propre mise y déplace le
rapport.

**Validation.** Critère principal : **dérive des pools** — rétention de
l'avantage entre rapport à T-2 et rapport final ≥ 50 %, mesurée sur
≥ 500 paris ; jugement complet à 1 500 paris. ROI final ≥ +3,7 %
(plancher) comme critère secondaire.

**Abandon.** Rétention < 30 % à 500 paris (l'argent tardif mange tout),
ou modèle non calibré (probabilités prédites ≠ fréquences observées,
test par tranches) après 1 000 courses mesurées.

## S4 — Biais favori-outsider, côté favoris

**Hypothèse.** Les parieurs surpayent systématiquement les outsiders
(longshot bias) ; symétriquement, les favoris courts sont relativement
moins mal cotés. Ne prendre que des favoris (cote 1,20-2,20) avec EV
positive vs référence donne une CLV supérieure à la même règle appliquée
à toutes les cotes.

**Mécanisme.** Préférence pour les gros gains rares ; les books chargent
la marge là où la demande est la moins élastique : les outsiders.

**Données.** Mêmes sources que S1 ; comparaison directe S4 vs S1 sur les
mêmes détections (S4 = sous-ensemble favoris de S1).

**Règle.** Cote book ∈ [1,20 ; 2,20] et EV ≥ 2 % vs probabilité juste.

**Validation.** CLV moyenne de S4 > CLV moyenne du complément (cotes
> 2,20) avec différence significative (IC 95 % de la différence excluant
0), n ≥ 150 dans chaque groupe.

**Abandon.** Différence de CLV non significative ou négative à n ≥ 150 :
le biais, s'il existe, est déjà dans les prix FR.

---

## Ce qui n'est pas une stratégie

- **Martingale et systèmes de mise** : aucune progression ne change une
  espérance négative ; elles ne font que concentrer le risque.
- **Arbitrage (surebets) en gratuit** : exige un temps réel que les
  sources gratuites ne donnent pas, et fait limiter les comptes vite.
  Hors périmètre.
- **Suivre des tipsters** : aucun historique vérifié, biais de
  survivance massif. Hors périmètre.
- **Modèles « IA » opaques sans CLV** : un modèle qui ne bat pas la
  clôture n'a pas d'edge, quelle que soit son exactitude apparente.

## Ordre de lancement

1. **S1** d'abord : données disponibles en gratuit, critère CLV direct.
2. **S4** en parallèle gratuit : même journal, simple filtre.
3. **S2** dès que l'archive de relevés Pinnacle dépasse quelques
   semaines (il faut des séries temporelles).
4. **S3** en chantier séparé : modèle turf à construire et calibrer
   avant tout comptage.
