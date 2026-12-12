# Collecte de cotes — mode d'emploi

Collecte gratuite, sans clé, à basse fréquence. Les relevés alimentent
l'archive `data/releves.jsonl` (une ligne JSON par cote observée), base
de la correspondance des marchés puis du journal paper.

## Lancer

```bash
python -m muse_paris.collecte kambi            # PMU (pmusportsfr), multi-ligues par défaut
python -m muse_paris.collecte kambi --chemin football/france/ligue_1/all   # une ligue
python -m muse_paris.collecte polymarket
python -m muse_paris.collecte pmu            # R1C1 du jour par défaut
python -m muse_paris.collecte tout           # les trois sources
```

Option `--archive` pour changer le fichier de sortie. Un échec de
source est affiché et n'arrête pas les autres.

Couverture multi-ligues par défaut (`CHEMINS_MULTI`) : un chemin « all »
par sport (football, basket, hockey, tennis, handball), soit toutes les
ligues proposées par PMU — vérifié le 2026-12-12 : 1 520 relevés,
~270 événements, ~40 ligues de football (Ligue 1/2, Premier League,
Liga, Serie A/B, Bundesliga, Eredivisie, Primeira Liga, Jupiler Pro
League, Süper Lig…) plus NBA, NHL, Euroligue… Les relevés sont
dédupliqués entre chemins ; un chemin en échec n'arrête pas les autres.

## Cadences conseillées (quotas implicites)

| Source | Cadence | Pourquoi |
|---|---|---|
| Kambi listView | 20–30 s par liste suivie | Cache CDN ; plus vite n'apporte rien |
| Kambi clôture | Poller jusqu'au coup d'envoi, puis s'arrêter | La dernière cote OPEN avant `start` est la clôture |
| Polymarket Gamma | 30–60 s (limites publiées très supérieures) | Pré-match : le prix bouge lentement |
| PMU programme | 1×/heure max | Le programme change peu |
| PMU participants/citations | 30–60 s, fenêtre T-35 → départ, courses suivies seulement | Mesure de dérive des pools ; dédupliquer sur `updatetime`/`dateRapport` |
| PMU définitifs | Poller le programme jusqu'à `rapportsDefinitifsDisponibles`, puis 1 appel par pool (PDV + Internet) | Une seule lecture suffit |

Volume S3 estimé : ~50 courses/jour × ~40 snapshots × 3 appels ≈
6 000 GET/jour si on suit tout — réduire au périmètre réel de la
stratégie (réunions/courses ciblées).

## Règles de politesse (non négociables)

- User-Agent honnête du projet, aucun cookie de session, aucune clé.
- Délais minimaux imposés par les adaptateurs (Kambi 20 s, PMU 30 s,
  Polymarket 5 s entre appels au même hôte).
- Sur 403/429 : **arrêt net**, pas de contournement, pas de rotation
  d'identité. On réessaie plus tard, plus lentement.
- Ne pas redistribuer les données brutes collectées.

## Si un endpoint change

1. L'adaptateur lève `CollecteError` ou parse 0 relevé : vérifier
   l'URL à la main dans un navigateur (JSON attendu).
2. Kambi : vérifier le slug opérateur et les termKeys du chemin
   (`football/all/all/all` peut changer de structure) ; tester
   `betoffer/event/{id}` sur un événement connu.
3. PMU : vérifier le numéro de client (`61`) et l'hôte
   (`online` vs `offline`) ; les champs peuvent évoluer — le parseur
   ignore les champs inconnus, adapter les noms si besoin.
4. Polymarket : Gamma est documenté ; vérifier le changelog officiel
   (passage keyset en 2026 : `/events/keyset` + `after_cursor`).
5. Mettre à jour la fixture de test avec un payload réel réduit, puis
   relancer `pytest`.

## De l'archive au journal paper

L'archive contient des cotes brutes par source. L'étape suivante
(correspondance) rapproche un même événement entre sources (ex. Kambi
PMU vs Polymarket), devig la référence (Shin), applique le signal de la
stratégie, et écrit une `Detection` dans le journal — prise ou rejetée
avec motif. La clôture est relue dans l'archive : dernière cote de la
référence avant le début, dans la fenêtre 0–30 min, clôtures figées
exclues.

## Cycle paper (un passage)

```bash
python -m muse_paris.cycle --une-fois          # collecte + correspondance + S1-S4 + journal + clôtures + résultats
python -m muse_paris.cycle --une-fois --sans-profondeur
python -m muse_paris.cycle --une-fois --sans-pinnacle   # repli Polymarket seul
python -m muse_paris.resultats                 # rattacher les résultats (hors cycle)
python -m muse_paris.rapport --archive data/releves.jsonl   # verdicts + rétention S3
```

Le cycle apparie Kambi ↔ référence (Pinnacle prioritaire, repli
Polymarket ; confiance ≥ 0,75, débuts à ±30 min), appelle le détail
Kambi (`betoffer/event`) pour les seuls événements appariés,
journalise toutes les détections S1/S4, S3 (prochaine course turf) et
S2 (steam sur l'archive) — prises et rejets motivés, sans doublons
entre passages — remplit les clôtures (book et référence) des
événements commencés, puis rattache les résultats. Durée d'un
passage : ~3-5 minutes (délais polis inclus).

## Collecte continue (prête, inactive)

Le lanceur répète les passages ; **il ne démarre que sur lancement
explicite de Matt** — rien ne l'active automatiquement.

```bash
python -m muse_paris.lanceur --une-fois        # tester le lanceur (1 passage, phase test)
python -m muse_paris.lanceur                   # boucle phase test, passage toutes les 15 min
python -m muse_paris.lanceur --initialiser-epoque   # fige le départ officiel (une fois, au go)
python -m muse_paris.lanceur --officiel        # boucle du comptage officiel
```

Le comptage officiel exige l'époque (début figé, empreinte des
paramètres, journal de test archivé) : voir docs/LANCEMENT.md, la
checklist complète de lancement.

- Arrêt propre : Ctrl-C ou SIGTERM (le passage en cours se termine).
- Verrou `data/lanceur.lock` : un seul lanceur à la fois.
- Résumés par passage dans `data/lanceur.log` (JSONL) ; santé des
  sources dans `data/sante.json` ; 3 échecs consécutifs ou chute de
  volume > 80 % = alerte dans le log (403/429 répété = arrêt net et
  relecture de docs/CRITIQUE.md).
- Archive dédupliquée (un prix inchangé n'est pas réécrit) et filtrée
  (rejets de sanité dans `data/rejets.jsonl`) ; sauvegarde gzip
  quotidienne du journal et de l'archive dans `data/sauvegardes/`
  (7 jours) ; passage sauté si moins de 500 Mo libres.
- Cadence 15 min par défaut : alignée sur le cache Pinnacle (~15 min)
  et suffisante pour la CLV pré-match ; les clôtures se capturent
  depuis l'archive. Plus vite n'améliore pas la mesure. Un passage
  complet dure ~15-20 min (délais réseau) : la cadence effective
  est donc `max(15 min, durée du passage)`.
- La nuit, PMU n'a aucune course à venir : le passage le journalise
  « sans activité » (pas une panne, aucune alerte de santé).
- Lancement durable (optionnel, à décider) : `nohup python -m
  muse_paris.lanceur > data/lanceur.out 2>&1 &` ou une unité
  systemd utilisateur avec `Restart=on-failure`. L'archive et le
  journal vivent dans `data/` (hors git) ; les sauvegardes
  quotidiennes automatiques sont dans `data/sauvegardes/`.
