# Lancement de la collecte continue — checklist

Ce document est le contrat de démarrage du comptage paper officiel.
Tant que ces étapes n'ont pas été exécutées, tout ce que produit le
projet est de la mise au point (phase « test ») et ne valide rien.

## 1. Conditions de démarrage (toutes requises)

- [ ] `python -m pytest tests -q` au vert sur le commit de lancement.
- [ ] CI GitHub au vert sur ce commit (onglet Actions du dépôt).
- [ ] Un passage de test complet récent sans erreur de source
      (`python -m muse_paris.lanceur --une-fois`), résumé relu :
      relevés par source, couverture d'appariement, rejets de sanité.
- [ ] Prises du passage de test inspectées une à une (marché,
      sélection, EV) : c'est ce contrôle qui a attrapé les totaux
      d'équipe Unibet mappés en totaux de match (CRITIQUE §C23).
      Toute source ajoutée plus tard repasse ce contrôle en phase
      test avant d'entrer dans le comptage officiel.
- [ ] Espace disque suffisant (le lanceur refuse sous 500 Mo libres ;
      prévoir ~1 Go/mois d'archive dédupliquée + sauvegardes).
- [ ] Décision explicite de Matt : c'est le go qui démarre le
      comptage, pas un effet de bord d'un test.
- [ ] Décision Betclic : son front parle en POST gRPC-web (lectures
      pures, mais écart formel à la règle « GET publics »). Valider
      l'écart = passer `BETCLIC_POST_VALIDE` à True dans cycle.py
      **avant** l'initialisation de l'époque (l'empreinte couvre ce
      choix) ; sinon Betclic reste hors périmètre. Détail :
      FOURNISSEURS_COTES.md §6.2.

## 2. Initialisation de l'époque (une fois)

```bash
python -m muse_paris.lanceur --initialiser-epoque
```

Effets : `data/epoque.json` créé (horodatage de début officiel,
version de schéma, empreinte des paramètres figés et leur détail),
journal de test archivé en `journal_avant_epoque_<horodatage>.jsonl`,
nouveau journal vide. L'archive de relevés est **conservée** : les
prix réels collectés pendant la mise au point servent aux clôtures et
à S2 dès le premier jour officiel (une clôture exige des relevés
d'avant le coup d'envoi ; repartir d'une archive vide perdrait les
premiers jours de mesure).

## 3. Lancement

```bash
python -m muse_paris.lanceur --officiel
```

Le lanceur vérifie l'époque et l'empreinte des paramètres avant de
démarrer. Cadence : 15 min entre passages — en pratique la cadence
effective est `max(15 min, durée du passage)` : un passage complet
dure ~15-20 min (délais de politesse réseau, pas du calcul), donc
les instantanés arrivent toutes les ~15-20 min. C'est suffisant
pour la CLV pré-match et la fenêtre steam de 60 min, mais c'est un
paramètre de mesure à connaître avant le go. Arrêt propre : Ctrl-C
(le passage en cours se termine).

Ne pas lancer de passage manuel (`cycle --une-fois`) pendant que le
lanceur officiel tourne : les délais de politesse HTTP sont
par-processus, deux processus doubleraient la cadence vers les
sources. Les passages manuels de test restent possibles lanceur
arrêté (phase « test », sans effet sur le comptage officiel).

## 4. Paramètres figés au lancement

Source de vérité : `muse_paris/parametres.py` (empreinte dans
`data/epoque.json`, affichée par chaque rapport). Valeurs au
2026-12-12 :

| Paramètre | Valeur |
|---|---|
| S1 | EV ∈ [3 %, 25 %] vs référence Shin |
| S2 | chute référence ≥ 4 % (relatif), fenêtre ≤ 60 min, EV book ∈ ]0 %, 25 %] |
| S3 | EV ∈ [10 %, 100 %], mise plate 10 €, pool ≥ 10 000 €, musique requise, beta 3,0, alpha pool 0,7 |
| S4 | cote ∈ [1,20 ; 2,20], EV ∈ [2 %, 25 %] |
| Kelly | 1/8, plafond 2 %/pari, 5 %/événement, bankroll paper 1 000 € + profits réalisés |
| Référence | Pinnacle prioritaire, Polymarket en repli ; rejet si âge > 6 h ou liquidité Polymarket < 1 000 |
| Correspondance | confiance ≥ 0,75, écart d'horaire ≤ 30 min |
| Critères | S1 n ≥ 150, S2 n ≥ 100, S4 n ≥ 150/groupe, S3 rétention n ≥ 500 ; ≥ 30 jours actifs (détail : STRATEGIES.md) |

**Modifier l'un de ces paramètres pendant le comptage = nouvelle
époque = compteurs relancés.** Le lanceur officiel refuse de démarrer
si l'empreinte a changé ; le rapport signale toute divergence.

## 5. Surveillance pendant le comptage

- `data/lanceur.log` : un résumé JSON par passage (relevés,
  détections, prises, clôtures, couverture, rejets, alertes).
- `data/sante.json` : état par source (dernier succès, échecs
  consécutifs, volumes récents). Alerte dans le log dès 3 échecs
  consécutifs ou une chute de volume > 80 % (format probablement
  changé : vérifier l'adaptateur avant que l'archive se remplisse de
  données fausses).
- `data/rejets.jsonl` : relevés écartés par le filtre de sanité,
  avec motif. Un volume de rejets qui explose = format source changé.
- `data/sauvegardes/` : gzip quotidien du journal et de l'archive,
  7 jours conservés.

## 6. Revue des rapports

Cadence : **hebdomadaire** (le rapport ne sert à rien au jour le jour :
la CLV exige des semaines pour parler, et regarder le ROI quotidien
est exactement le bruit que le projet refuse).

```bash
python -m muse_paris.rapport --archive data/releves.jsonl --sortie rapport.md
```

Le rapport compte la phase officielle par défaut et affiche
l'empreinte des paramètres. Verdicts mécaniques uniquement
(STRATEGIES.md) : pas d'arrêt sur le ROI, pas d'ajustement de seuil
en cours de route.

## 7. Arrêt d'urgence

Arrêter le lanceur (Ctrl-C) et consigner la raison dans CRITIQUE.md si :

- une source répond 403/429 de façon répétée (risque de blocage :
  ne pas insister, relire FOURNISSEURS_COTES.md) ;
- l'alerte « chute de volume » se déclenche (données possiblement
  fausses : mieux vaut un trou d'archive qu'une archive fausse) ;
- le journal signale des lignes illisibles (`journal_lignes_illibles`
  dans le résumé) — signe d'un crash ou d'un disque défaillant ;
- l'espace disque approche du seuil (le lanceur saute les passages,
  mais il faut libérer ou archiver).

Un arrêt ne perd pas le comptage : au redémarrage, la déduplication
par phase reprend où le journal s'était arrêté. Les événements dont
la fenêtre pré-départ n'a pas été collectée auront simplement des
clôtures manquantes (comptées comme telles, jamais inventées).

## 8. Ce que le lancement ne change pas

- Aucun pari réel n'est possible depuis ce code.
- Une stratégie « validée » par le rapport signifie : CLV positive au
  seuil pré-enregistré, sur le périmètre apparié, avec cette
  référence. Pas « rentable à coup sûr » (CRITIQUE.md §C14/§C17).
- La décision d'argent réel, si elle vient un jour, exige en plus une
  estimation de capacité et un plan de limitation des comptes.
