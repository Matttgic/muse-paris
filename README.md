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
                 slug PMU pmusportsfr, multi-ligues + détail par événement),
                 Polymarket (Gamma), PMU turf (turfinfo)
  correspondance.py  appariement des événements Kambi ↔ Polymarket
  cycle.py       cycle paper en un passage (collecte -> signaux -> journal)
  turf.py        S3 : dérive des pools PMU, rétention de l'avantage
  rapport.py     verdicts mécaniques vs critères pré-enregistrés
tests/           tests pytest (stdlib + pytest uniquement)
docs/
  STRATEGIES.md          4 stratégies, critères de validation/abandon
  SOURCES_GRATUITES.md   sources 0 €, quotas, limites, risques CGU
  FOURNISSEURS_COTES.md  qui fournit les cotes à qui, endpoints publics
  COLLECTE.md            lancer la collecte, cadences, quotas, dépannage
  ETAT_DE_LART.md        ce qui marche, ce qui est du bruit, sources
PROMPT_EXPERT_IA.md      prompt d'expert IA paris sportifs
PROMPT_EQUIPE_DEV.md     prompt d'équipe de dev (rôles, workflow)
demo.py                  chaîne complète sur données synthétiques
```

## Lancer

```bash
python -m pytest tests -q     # la suite de tests
python demo.py                # démo bout en bout (données fictives)
python -m muse_paris.collecte tout   # relevé réel sans clé (Kambi, Polymarket, PMU)
python -m muse_paris.cycle --une-fois   # un passage paper complet
python -m muse_paris.rapport            # verdicts vs critères pré-enregistrés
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

## État

v0.3 — chaîne paper complète et testée en réel : collecte sans clé
(Kambi PMU multi-ligues, Polymarket, PMU turf), correspondance des
événements entre sources, profondeur marchés Kambi sur les appariés,
signaux S1/S4 journalisés (prises et rejets), capture des clôtures,
mesure de dérive des pools turf (S3), rapport de validation mécanique.
La référence de probabilité est Polymarket (marché public), pas
Pinnacle : limite assumée, documentée dans cycle.py.

**En attente du go de Matt** : le lancement de la collecte continue
(cycles répétés qui constituent l'archive et le journal paper). Sans
elle, les compteurs de validation (n ≥ 150, 30 jours actifs) ne
démarrent pas. Aucun pari réel n'est possible depuis ce code.
