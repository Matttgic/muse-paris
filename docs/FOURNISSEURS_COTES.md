# Fournisseurs de cotes et endpoints publics (sans clé)

Cartographie vérifiée le 2026-12-12. Objectif : obtenir cotes et clôtures
**sans abonnement et sans clé**, via les endpoints publics que les sites
des bookmakers servent à tout visiteur, et les API publiques documentées
sans authentification.

Principe directeur : ce sont des flux « consommateur » non documentés
pour les tiers (sauf Polymarket, documenté). Ils peuvent changer sans
préavis. Usage personnel de recherche/paper trading à basse fréquence ;
**ne pas redistribuer** les données brutes. Arrêt net sur 403/429, on ne
contourne pas.

## 1. Kambi — le fournisseur clé

Kambi fournit la plateforme et les cotes de nombreux opérateurs ; en
France, **PMU Play (sport) tourne sur Kambi Turnkey depuis le
2026-03-31**. Les front-ends lisent les cotes sur le CDN public
`*.offering-api.kambicdn.com`, en GET JSON sans authentification.

| Élément | Valeur |
|---|---|
| Hôtes | `eu-offering-api.kambicdn.com`, `eu1.offering-api.kambicdn.com` |
| Version | `v2018` (toujours servie en production) |
| Protocole | REST GET JSON, polling (pas de WebSocket public ; le push est B2B sous contrat) |
| Auth | Aucune sur le CDN public |
| Paramètres | `lang` (fr_FR…), `market` (FR…), `client_id`/`channel_id` publics de l'opérateur, `useCombined=true` |
| Cadence | Polling 15–30 s ; plus vite est inutile (cache CDN) |

Endpoints :

```
GET /offering/v2018/{operateur}/listView/{sport}/{region}/{ligue}/{participants}/{attribut}.json
GET /offering/v2018/{operateur}/betoffer/event/{eventId}.json
GET /offering/v2018/{operateur}/event/{eventId}.json
GET /offering/v2018/{operateur}/group/{groupId}.json
```

Attributs listView : `matches`, `competitions`, `in-play`,
`starting-soon`, `upcoming`, `streaming`.

Champs utiles :
- `outcomes[].odds` : cote décimale × 1000 (2900 = 2,90)
- `outcomes[].line` : handicap/total × 1000
- `outcomes[].changedDate` : horodatage source du dernier changement
- `criterion.englishLabel` : nom du marché ; `tags` (MAIN, MAIN_LINE…)
- `event.start`, `event.state`, `outcome.status`

Clôture : capturable en pollant jusqu'au coup d'envoi ; la dernière cote
OPEN avant `start` est la clôture. L'événement disparaît ensuite : il
faut journaliser en continu.

Opérateurs vérifiés en réel le 2026-12-12 :
- `svenskaspel` (Svenska Spel) — tennis et football, JSON complet
- `rsiusnj` (BetRivers NJ) — jusqu'à ~800 marchés sur un match NFL

**PMU Play** : slug relevé le 2026-12-12 par recoupement entre la page
publique pmu.fr/sport et l'API (événement 1027973790 Brest–Troyes, cotes
1,71 / 3,55 / 4,00 identiques des deux côtés) : **`pmusportsfr`** sur
`eu1.offering-api.kambicdn.com`, `lang=fr_FR&market=FR`, sans
client_id. Ajouté dans `OPERATEURS` : première cote FR « maison »
collectable sans clé.

## 2. Bookmakers français

| Bookmaker | Fournisseur | Endpoint public keyless | Verdict |
|---|---|---|---|
| PMU Play (sport) | Kambi Turnkey (2026) | kambicdn offering v2018, slug `pmusportsfr` vérifié | **Utilisable** |
| Unibet FR | FDJ United/Kindred ; le `.fr` semble sur KSP (propriétaire), pas Kambi (les Unibet SE/NL/DK sont Kambi) | Pas de kambicdn confirmé pour le `.fr` ; API affiliés avec clé partenaire | **Fragile** — traiter comme fermé sauf preuve contraire |
| Winamax | Propriétaire ; données/IDs Sportradar | Aucune API publique, jetons de session, anti-bot | **Écarté** en keyless propre |
| Betclic | Propriétaire (Betclic Everest) ; données Sportradar/IMG | Aucune API publique documentée | **Écarté** en keyless |
| NetBet | Non documenté publiquement | Aucun endpoint trouvé | **Écarté** |
| Vbet | BetConstruct | WebSocket propriétaire attendu, non documenté | **Fragile** |
| OlyBet | Olympic EG (a repris France-Pari) | Aucun endpoint documenté | **Écarté** en l'état |
| Betsson | Propriétaire Betsson AB | Aucune API publique | **Écarté** |
| Genybet / ZEbet | Geny Infos / FDJ United | Pas d'API cotes sport publique | **Écarté** (sport) ; turf via PMU |

Conséquence stratégique : la cote « book FR » de S1/S4 viendra d'abord
de **PMU via Kambi**. Winamax/Betclic ne sont pas des flux keyless
tenables ; au mieux des références manuelles ponctuelles.

## 3. Références sharp gratuites

### Polymarket (documenté, sans clé) — collecteur en place
- Gamma `gamma-api.polymarket.com` : événements/marchés, prix des outcomes
- CLOB `clob.polymarket.com` : carnets et prix (lectures sans clé)
- WebSocket marché public : `wss://ws-subscriptions-clob.polymarket.com/ws/market`
- Limites publiées (par IP, fenêtres 10 s) : Gamma /events 500, /markets 300
- Rôle : probabilité marché indépendante ; liquidité très variable, à
  journaliser avec le prix. Vérifié en réel : 348 relevés sport en un appel.

### Pinnacle
Pas de flux public officiel gratuit et stable comparable à Kambi/
Polymarket. Les voies connues passent par des agrégateurs à clé gratuite
(PinnFeed Free : délai 30 s, 1 000 requêtes/jour — insuffisant pour
mesurer un âge prix < 60 s) : **repli documenté dans
SOURCES_GRATUITES.md, pas la voie principale**. En attendant, la
référence « sharp » du projet est Polymarket + la clôture Kambi elle-même
(la CLV vs clôture du même marché reste mesurable).

### Exchanges (Betfair, Matchbook, Smarkets)
API publiques limitées sans compte ; pas de collecteur en v0.2. À
réévaluer si S1 a besoin d'une deuxième référence.

## 4. Turf PMU — utilisable

Base : `https://online.turfinfo.api.pmu.fr/rest/client/61`
(repli historique : `offline.turfinfo.api.pmu.fr/rest/client/1`).
Date au format JJMMAAAA ; horodatages epoch ms.

| Usage | Endpoint |
|---|---|
| Programme du jour | `programme/{date}` |
| Détail course | `programme/{date}/R{r}/C{c}` |
| Partants + rapports probables SG | `programme/{date}/R{r}/C{c}/participants` |
| Enjeux par cheval (pool) | `programme/{date}/R{r}/C{c}/citations?paris=E_SIMPLE_GAGNANT&specialisation=INTERNET&groupe=false` |
| Rapports définitifs | `programme/{date}/R{r}/C{c}/rapports-definitifs` (+ `?specialisation=INTERNET`) |

Champs clés :
- `dernierRapportDirect.rapport` : rapport probable Simple Gagnant (PDV)
- `dernierRapportReference` : rapport de référence (départ − 30 min observé)
- citations : `enjeu` (centimes), `ratio` (% de masse), `updatetime` ;
  masse du pool = somme des enjeux
- définitifs : `dividendePourUnEuro` (centimes)
- `heureDepart`, `nombreDeclaresPartants`, booléens `rapportsDefinitifsDisponibles`

Limites : pas d'API officielle documentée (endpoints internes des sites
PMU, stables de fait depuis ~10 ans mais sans garantie) ; les rapports
n'existent que le jour même ; aucun historique intra-journée rétroactif —
la dérive des pools se collecte en temps réel ou jamais. Cadence : voir
COLLECTE.md. Vérifié en réel le 2026-12-12 (programme + participants R1C1).

## 5. Verdicts

| Source | Rôle projet | Verdict |
|---|---|---|
| Kambi offering v2018 (générique) | Cotes book + clôtures par polling | **Utilisable** (collecteur en place) |
| Kambi PMU Play | Première cote FR maison | **Utilisable** dès le slug relevé |
| Polymarket Gamma/CLOB | Référence marché | **Utilisable** (collecteur en place) |
| PMU turfinfo | S3 : probables, enjeux, définitifs | **Utilisable** (collecteur en place) |
| Winamax, Betclic, NetBet, Betsson, OlyBet | — | **Écartés** en keyless |
| Unibet FR, Vbet | — | **Fragiles** |
| PinnFeed Free / The Odds API | Référence Pinnacle différée | **Repli** (clé gratuite, pas la voie principale) |
