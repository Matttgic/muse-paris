# muse-paris

Instrument de mesure pour paris sportifs et turf, construit par Muse
pour Matt. Objectif : déterminer, preuves à l'appui, si une stratégie
peut gagner de l'argent — et ne risquer du capital que si la réponse est
oui.

## Honnêteté d'abord

- La plupart des parieurs perdent : la marge des bookmakers et le
  prélèvement du PMU sont conçus pour ça.
- Ce projet ne promet aucun gain. Il promet une **mesure propre** :
  hypothèses falsifiables, paper trading, validation par la CLV
  (battre la cote de clôture du marché sharp), critères d'abandon écrits
  à l'avance.
- Une stratégie réfutée proprement est un résultat utile : elle évite de
  perdre de l'argent réel sur une illusion.
- Budget données : **0 €**. Sources gratuites uniquement
  (voir [docs/SOURCES_GRATUITES.md](docs/SOURCES_GRATUITES.md)).

## Architecture

```
muse_paris/
  devig.py       cotes -> probabilités justes (proportionnel, Shin, power)
  kelly.py       mise Kelly fractionnée plafonnée
  clv.py         Closing Line Value + statistiques de validation
  journal.py     journal paper trading JSONL (détections + rejets)
  strategies.py  signaux S1-S4 (fonctions pures, seuils explicites)
  backtest.py    rejeu de journal + Monte Carlo de bankroll
  collecte/      adaptateurs gratuits SANS CLÉ : Kambi (offering v2018,
                 slug PMU pmusportsfr, multi-ligues + détail + scores live),
                 Pinnacle (API guest Arcadia, référence sharp),
                 Polymarket (Gamma), PMU turf (turfinfo)
  correspondance.py  appariement des événements entre sources
  cycle.py       cycle paper en un passage (collecte -> signaux -> journal)
  steam.py       S2 : mouvements de la référence sur l'archive
  modele_turf.py S3 : modèle probabiliste turf (musique, gains, forme)
  turf.py        S3 : dérive des pools PMU, rétention de l'avantage
  resultats.py   résultats (scores live, résolution Polymarket, arrivées PMU)
  rapport.py     verdicts mécaniques vs critères pré-enregistrés
  parametres.py  paramètres figés du comptage + empreinte de contrôle
  lanceur.py     collecte continue répétée — prêt mais INACTIF
tests/           tests pytest (stdlib + pytest uniquement)
docs/
  STRATEGIES.md          4 stratégies, critères de validation/abandon
  SOURCES_GRATUITES.md   sources 0 €, quotas, limites, risques CGU
  FOURNISSEURS_COTES.md  qui fournit les cotes à qui, endpoints publics
  COLLECTE.md            lancer la collecte, cadences, quotas, dépannage
  LANCEMENT.md           checklist du comptage officiel (époque, paramètres figés)
  ETAT_DE_LART.md        ce qui marche, ce qui est du bruit, sources
  CRITIQUE.md            auto-critique systématique (rituel challenge)
PROMPT_EXPERT_IA.md      prompt d'expert IA paris sportifs
PROMPT_EQUIPE_DEV.md     prompt d'équipe de dev (rôles, workflow)
demo.py                  chaîne complète sur données synthétiques
```

## Lancer

```bash
python -m pytest tests -q     # la suite de tests
python demo.py                # démo bout en bout (données fictives)
python -m muse_paris.collecte tout   # relevé réel sans clé (Kambi, Polymarket, PMU)
python -m muse_paris.cycle --une-fois   # un passage paper complet (S1-S4, clôtures, résultats)
python -m muse_paris.resultats          # rattacher les résultats au journal
python -m muse_paris.rapport --archive data/releves.jsonl   # verdicts + rétention S3
python -m muse_paris.lanceur --une-fois # tester le lanceur (phase test)
python -m muse_paris.lanceur --initialiser-epoque  # fige le départ officiel (au go)
python -m muse_paris.lanceur --officiel # comptage officiel (décision de Matt)
```

Python ≥ 3.11. Aucune dépendance d'exécution ; pytest pour les tests.

## Les 4 stratégies (détail dans docs/STRATEGIES.md)

| # | Stratégie | Critère de jugement |
|---|---|---|
| S1 | Value vs Pinnacle (EV ≥ 3 %) | CLV vs clôture, n ≥ 150 |
| S2 | Steam moves de la référence | CLV, n ≥ 100 |
| S3 | Turf : inefficiences de pools PMU | Dérive des pools, n ≥ 500 |
| S4 | Biais favori-outsider, côté favoris | CLV S4 vs complément |

## Règles du projet

1. Paper trading d'abord ; capital réel seulement après validation
   pré-enregistrée.
2. On journalise toutes les détections, rejets compris.
3. On juge sur la CLV, pas sur le ROI à court terme.
4. Kelly 1/8 plafonné ; jamais de Kelly plein.
5. Aucun secret dans le dépôt ; les clés API vivent dans
   l'environnement.
6. Les seuils modifiés relancent le compteur de validation.
7. Tout ajout passe la passe « challenge » de docs/CRITIQUE.md avant
   d'être considéré terminé : qu'est-ce qui pourrait rendre ce
   résultat faux, quel test le prouverait, l'ai-je fait ?

## État

v0.5 — audit pré-lancement terminé : tout ce qui devait être ajouté
**avant** le premier jour de collecte l'a été, parce qu'après il
serait trop tard (données perdues, compteurs contaminés, biais figés) :

- **Époque de comptage** : phases « test » / « officiel » dans le
  journal (schéma v2), initialisation qui archive le journal de test
  et fige l'empreinte des paramètres ; le lanceur officiel refuse de
  démarrer si un seuil a bougé. Checklist : docs/LANCEMENT.md.
- **Archive saine et bornée** : filtre de sanité (rejets journalisés),
  déduplication des relevés inchangés, lecture tolérante aux crashs,
  fenêtre de lecture de 21 jours, écritures fsyncées.
- **Couverture élargie** : les ligues Pinnacle suivent les ligues
  Kambi présentes (mapping vérifié, tennis dynamique) ; couverture
  d'appariement mesurée à **65,1 %** des événements Kambi (contre
  15,6 % avec les 7 ligues de départ), **69-72 %** aux passages
  d'endurance, et publiée par ligue à chaque passage.
- **Exploitation surveillée** : santé par source (échecs, chute de
  volume), sauvegardes quotidiennes gzip, garde disque, reprise
  après crash testée en réel (kill -9 + lignes déchirées : 0 doublon,
  passage de reprise 16 min 21 s ; cadence effective ~16-20 min).
- **Books FR** : le cycle compare chaque book jouable disponible à la
  référence (Winamax socket.io, Unibet SSR FDJ, Betclic gRPC-web en
  attente de validation de son écart POST — voir
  docs/FOURNISSEURS_COTES.md §6). L'endurance a attrapé et corrigé
  un défaut réel : les totaux d'équipe Unibet étaient mappés en
  totaux de match (fausses values) ; libellés désormais exacts et
  plafonds d'EV 25 % sur S2/S4 (CRITIQUE §C23).

v0.4 — toutes les pièces de mesure sont construites et testées :

- **Référence sharp Pinnacle** sans clé (API guest Arcadia, devig
  Shin), prioritaire sur Polymarket (repli) ; réserve CGU documentée
  dans docs/FOURNISSEURS_COTES.md.
- **Modèle turf S3** (musique, taux de victoire/place, gains, âge,
  œillères, corde…) mélangé au pool, calibré sur courses réelles
  terminées avec correction anti-fuite ; signal branché dans le cycle.
- **S2 steam** détecté sur l'archive (mouvements de la référence,
  book en retard), dédupliqué entre passages.
- **Résultats** rattachés au journal (scores live Kambi capturés en
  archive, résolution Polymarket, arrivées PMU officielles).
- **CLV mesurée contre la clôture de la référence** (et plus seulement
  celle du book) ; déduplication des détections entre passages ;
  clôtures sur marchés complets uniquement ; bankroll paper dynamique.
- **Lanceur de collecte continue** prêt (verrou, arrêt propre, log
  JSONL) mais **inactif**.
- **Auto-critique systématique** : docs/CRITIQUE.md attaque chaque
  pièce (biais, fuites, seuils) ; les défauts réels trouvés sont
  corrigés dans le code avec tests de non-régression. Le rituel
  « challenge » est permanent (PROMPT_EQUIPE_DEV.md).

**En attente du go de Matt** : le lancement du comptage officiel
(`python -m muse_paris.lanceur --initialiser-epoque` puis
`--officiel`, voir docs/LANCEMENT.md). Sans lui, les compteurs de
validation (n ≥ 150, 30 jours actifs, rétention S3 à 500 paris) ne
démarrent pas : c'est le temps de mesure, pas du code manquant.
Aucun pari réel n'est possible depuis ce code.
