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
| Unibet FR | FDJ United (plateforme FDJ, pas Kambi — le slug Kambi `ub` donne les prix internationaux, pas FR) | Pages événements SSR + API live `services-api/sportsbookdata` (voir §6.3) | **Utilisable, fragile** (DataDome sur la racine) |
| Winamax | Propriétaire ; données/IDs Sportradar | Flux socket.io public du front (voir §6.1) | **Utilisable** (collecteur en place) |
| Betclic | Propriétaire (Betclic Everest) ; données Sportradar/IMG | API gRPC-web publique du front (voir §6.2) | **Utilisable** (collecteur en place ; POST de lecture, écart « GET » à valider) |
| NetBet | Non documenté publiquement | Aucun endpoint trouvé | **Écarté** |
| Vbet | BetConstruct | WebSocket propriétaire attendu, non documenté | **Fragile** |
| OlyBet | Olympic EG (a repris France-Pari) | Aucun endpoint documenté | **Écarté** en l'état |
| Betsson | Propriétaire Betsson AB | Aucune API publique | **Écarté** |
| Genybet / ZEbet | Geny Infos / FDJ United | Pas d'API cotes sport publique | **Écarté** (sport) ; turf via PMU |

Conséquence stratégique (mise à jour 2026-12-12, §6) : les trois
grands books FR ont chacun une voie keyless propre vérifiée en réel
— Winamax (socket.io), Betclic (gRPC-web), Unibet FR (SSR + API
live) — en plus de PMU via Kambi. La cote « book FR » de S1/S4 peut
donc être mesurée sur quatre sources indépendantes.

## 3. Références sharp gratuites

### Polymarket (documenté, sans clé) — collecteur en place
- Gamma `gamma-api.polymarket.com` : événements/marchés, prix des outcomes
- CLOB `clob.polymarket.com` : carnets et prix (lectures sans clé)
- WebSocket marché public : `wss://ws-subscriptions-clob.polymarket.com/ws/market`
- Limites publiées (par IP, fenêtres 10 s) : Gamma /events 500, /markets 300
- Rôle : probabilité marché indépendante ; liquidité très variable, à
  journaliser avec le prix. Vérifié en réel : 348 relevés sport en un appel.

### Pinnacle — API « guest » Arcadia (intégrée en v0.4)

Le site grand public pinnacle.com lit ses cotes sur une API JSON
« guest » servie à tout visiteur, sans authentification. Vérifié en
réel le 2026-12-12 (collecteur `collecte/pinnacle.py`, fixtures dans
`tests/fixtures/pinnacle_*.json`) :

| Élément | Valeur |
|---|---|
| Base | `https://guest.api.arcadia.pinnacle.com/0.1` |
| Auth | Aucune (la `X-API-Key` publique du front est inutile : réponse identique avec/sans, vérifié) |
| Endpoints | `/sports`, `/sports/{id}/leagues`, `/leagues/{id}/matchups`, `/leagues/{id}/markets/straight`, `/matchups/{id}`, `/matchups/{id}/markets/related/straight` |
| Prix | Américains entiers (convertis en décimales par l'adaptateur), `designation` home/away/draw/over/under, `period`, `key`, `version` monotone |
| Horodatage prix | **Aucun** (`version` seulement) ; cache Cloudflare `max-age≈905`, `Age` observé 0–813 s → prix vieux de 0 à ~15 min |
| Ligues de départ | Ligue 1 (2036), Premier League (1980), La Liga (2196), Bundesliga (1842), Serie A (2436), Champions League (2627), NBA (487) ; tennis par découverte (ids éphémères) |
| Cadence | 15 min/ligue (alignée cache) ; 60 s par matchup apparié en T−30 → départ pour la clôture |

Voies écartées après test : `api.arcadia.pinnacle.com` (API connectée,
401 sans jeton), anciens hôtes `guest.api.pinnacle.com` (morts),
agrégateurs à clé gratuite type PinnFeed (hors périmètre « sans clé »,
et délai 30 s insuffisant pour un âge < 60 s).

**Réserve CGU (importante)** : les conditions Pinnacle (v3.5,
2026-04-15) interdisent explicitement l'accès automatisé aux cotes, y
compris via une API publique, sauf accord écrit. La voie est
techniquement propre (aucun contournement, aucune impersonation,
cadences polies, arrêt net sur 403/429, aucune redistribution) mais
contractuellement grise pour un usage automatisé sans autorisation —
même statut de fait que Kambi/PMU dans ce projet. La voie 100 % propre
serait une demande d'accès recherche à `api@pinnacle.com` (l'API
officielle est sur dossier depuis le 2025-07-23). Décision d'usage
continu : à Matt. Le cycle peut tourner sans Pinnacle
(`--sans-pinnacle`, repli Polymarket).

Rôle projet : référence sharp prioritaire de S1/S2/S4 (devig Shin sur
le 1X2 complet — supérieur aux 3 binaires Polymarket reconstruits) ;
Polymarket reste le repli et le terme de comparaison des CLV.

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
| Polymarket Gamma/CLOB | Référence marché (repli) | **Utilisable** (collecteur en place) |
| Pinnacle guest Arcadia | Référence sharp prioritaire S1/S2/S4 | **Utilisable techniquement** (collecteur en place) ; réserve CGU documentée ci-dessus |
| PMU turfinfo | S3 : probables, enjeux, définitifs, arrivées | **Utilisable** (collecteur en place) |
| Winamax (socket.io front) | Cote FR de référence S1/S4 | **Utilisable** (collecteur en place, §6.1) |
| Betclic (gRPC-web front) | Cote FR S1/S4 | **Utilisable** (collecteur en place, §6.2 ; POST de lecture à valider) |
| Unibet FR (SSR + API live FDJ) | Cote FR S1/S4 | **Utilisable, fragile** (collecteur en place, §6.3) |
| NetBet, Betsson, OlyBet | — | **Écartés** en keyless |
| Vbet | — | **Fragile** |
| PinnFeed Free / The Odds API | — | **Écartés** (sources à clé, hors périmètre) |

Résultats sportifs (vérifié le 2026-12-12) : Kambi expose le score
live dans `liveData.score` du listView, mais l'événement disparaît
après la fin (`betoffer/event` → 404) — le score final se capture
pendant le match ou se récupère via la résolution Polymarket
(marchés fermés, prix 1/0). Voir `resultats.py`.

## 6. Books FR directs — Winamax, Betclic, Unibet (vérifiés le 2026-12-12)

Recherche et essais menés le 2026-12-12 avec le User-Agent honnête
du projet, sans compte, sans clé, sans impersonation TLS/UA, arrêt
net sur 403/429. Recoupement croisé sur Brest–Troyes (Ligue 1,
coup d'envoi 19:45Z) : Winamax, Betclic 1,82/3,65/3,88, Unibet FR
1,74/3,60/3,90, PMU/Kambi 1,71/3,55/4,00, Kambi `ub` (international)
1,78/3,70/4,20 — quatre prix FR distincts, aucun ne recopie l'autre.

### 6.1 Winamax — flux socket.io du front (retenu)

| Élément | Valeur |
|---|---|
| Voie | Socket.io (Engine.IO v4, transport polling) sur `sports-eu-west-3.winamax.fr/uof-sports-server/socket.io` — le canal réel du front winamax.fr |
| Auth | Aucune (session socket anonyme ; cookie de stickiness AWSALB de transport, pas de compte) |
| Routes | `tournament:{id}` (marchés principaux), `match:{id}` (tous marchés), `sport:{id}`, `category:{id}`, `live`, `menu` (découverte des ids) |
| Format | Paquets `42["m", {entités}]` fusionnés par id et par champ (deltas partiels) ; cotes dans `odds`, lignes dans `bets[].specialBetValue` (`total=2.5`, `hcp=-1.5`) |
| Horodatage prix | Aucun côté source |
| Cadence | 1 session par collecte, polls 1 s, arrêt à la réponse ; 20 s entre sessions |
| Collecteur | `collecte/winamax.py` ; fixtures `tests/fixtures/winamax_*.json` |

Essais : la page `/paris-sportifs` répond 200 mais ne contient
aucune cote (SPA) ; le HTML public expose `BETTING_CONFIGURATION`
et `window.__SOCKETS__`, le bundle JS public
(`s.winamax.fr/betting/winabet/static/js/main.*.js`) montre le
protocole (`Go.send({route})`, événement `m`). Poignée de main
Engine.IO → 200 ; sans le cookie AWSALB, les polls répondent
`400 Session ID unknown` (nœuds non collants) — le cookie de
transport règle le problème, comme dans un navigateur. Passage
réel : tournoi Ligue 1 (id 4) = 63 relevés / 17 événements ;
détail d'un match = 383 relevés.

Fragilité : protocole non documenté, ids de tournois à découvrir
via `menu` ; le serveur peut exiger demain une version de client
(`version`/`store` du front). Aucun anti-bot rencontré sur ce
canal avec notre UA. CGU : comme pour Kambi/Pinnacle, flux
consommateur non documenté pour les tiers — usage personnel de
mesure à basse fréquence, pas de redistribution ; l'automatisation
peut contrevenir aux conditions Winamax, risque contractuel à
connaître (pas de contournement technique en jeu).

Dépôts GitHub consultés : aucun scraper de cotes Winamax maintenu
trouvé (les résultats « winamax » sur GitHub sont des parseurs
poker). Les acteurs commerciaux (Apify/scrape.ly, agrégateurs à
clé) confirment l'absence d'API publique et passent par le site ;
notre voie socket.io est documentée ici pour la première fois
dans le projet.

### 6.2 Betclic — API gRPC-web du front (retenu, écart POST à valider)

| Élément | Valeur |
|---|---|
| Voie | gRPC-web (protobuf binaire) sur `offering.begmedia.com/web/offering.access.api`, services `MatchService.GetMatchesBySportWithNotifications` et `GetMatchWithNotification` |
| Auth | Aucune pour la lecture ; en-têtes de routage `x-bg-*` du front requis (sinon 404) |
| Format | Trames gRPC-web ; liste = métadonnées sans cotes, détail = marchés (champ 11), cote = double fixed64 (champ 12 de la sélection) |
| Horodatage prix | Aucun identifié |
| Cadence | 3 s entre appels ; liste (40 matchs/page) + détails plafonnés |
| Collecteur | `collecte/betclic.py` ; fixtures `tests/fixtures/betclic_*.bin` |

Essais : `www.betclic.fr` répond 403 à notre UA (protection du
site vitrine), mais le backend d'offre répond 200 en flux gRPC-web
avec notre UA honnête et les seuls en-têtes de routage `x-bg-*`
(plateforme/régulation/marque — paramètres d'application publics,
pas une impersonation ; le dépôt de référence envoie un UA Chrome,
inutile d'après nos essais). Sans `x-bg-*` : 404. Le serveur garde
le flux ouvert (push) : on lit la première trame complète puis on
ferme. Passage réel : Ligue 1 filtrée, 3 détails demandés →
502 relevés (1 match abouti ; les deux autres basculaient en live
au coup d'envoi, détail sans marchés parsables).

**Écart assumé** : le front parle en POST, il n'existe pas
d'équivalent GET. Ce sont des lectures pures (aucun état modifié,
aucun compte), mais la règle « GET publics » du projet est
formellement dépassée — décision d'usage continu à Matt. En
attendant, l'adaptateur est **inactif par défaut**
(`BETCLIC_POST_VALIDE = False` dans cycle.py, couvert par
l'empreinte des paramètres de l'époque). Fragilité :
schéma protobuf non documenté (numéros de champs rétro-conçus),
peut changer sans préavis ; CGU Betclic : le dépôt de référence
rappelle l'interdiction d'usage automatisé/commercial sans
autorisation — même réserve contractuelle que les autres flux.

Dépôts GitHub consultés : `TapsHTS/betclic-api` (MIT, créé le
2026-06-16, 1 commit, 1 étoile) — client Python complet du
protocole gRPC-web (encodage manuel, motifs de sélections A/B/C) ;
c'est notre source de recoupement du schéma, réimplémentée en
stdlib ici (le dépôt dépend de `requests` et usurpe un UA Chrome,
deux choses que nous ne reprenons pas). Aucun autre dépôt Betclic
pertinent trouvé.

### 6.3 Unibet FR — SSR FDJ + API live (retenu, fragile)

| Élément | Valeur |
|---|---|
| Voie pré-match | Pages événements SSR : le bloc JSON `EventsDetail.groupedMarkets` contient tous les marchés (prix `"1,74"`, `spread` = ligne) ; découverte des événements par les liens des pages ligue |
| Voie live | `GET /services-api/sportsbookdata/current/events/live/topmarket` (JSON d'items `l/m/o` chaînés par `parent`) |
| Auth | Aucune sur ces voies |
| Horodatage prix | Aucun (drapeaux `up`/`down` seulement) |
| Cadence | 5 s entre pages (HTML ~2,5 Mo), plafond d'événements par collecte |
| Collecteur | `collecte/unibet.py` ; fixtures `tests/fixtures/unibet_*.json` |

Essais et rejet de la voie Kambi : le slug Kambi `ub` répond 200
avec `lang=fr_FR&market=FR`, mais les prix sont identiques en
`market=GB` et diffèrent du site FR (Brest–Troyes : `ub`
1,78/3,70/4,20 vs unibet.fr 1,74/3,60/3,90) — c'est l'offre
Unibet internationale, pas FR ; les autres slugs (`unibet`,
`unibetfr`…) répondent `429 No access` (CDN Kambi, accès refusé
pour ce client/IP). Le `.fr` est sur la plateforme FDJ (même
famille d'ids que FDJ/ZEbet, confirmé par les mesures OddsPapi
du 2026-09-28 : `unibet.fr` partage son id d'événement avec `fdj`
et `zebet.fr`, pas avec les 39 feeds Kambi).

DataDome : la racine `www.unibet.fr/` et `parionssport.fdj.fr`
répondent 403 avec challenge DataDome (`captcha-delivery.com`) à
notre UA/IP, mais les pages `/sport/…`, `/paris-football/…` et
l'API live répondent 200. On ne contourne pas : tout 403 arrête la
collecte. La voie est donc réelle mais **fragile** : le filtrage
peut s'étendre aux pages sport. Passage réel : Ligue 1, 3
événements = 11 465 relevés (tous marchés SSR) ; live topmarket =
256 relevés / 73 événements.

Alternative FDJ écartée comme substitut : l'offre publique
Parions Sport Point de Vente (ZIP SQLite
`spdv_mobile_offre.sqlite.zip`, 200 sans clé) donne les prix
**retail** FDJ, pas les prix en ligne Unibet FR — utile comme
autre book FR éventuel, pas comme voie Unibet.

Dépôts GitHub consultés : `teefloo/parions-sport-odds-mcp` (MIT,
créé le 2026-05-11, 16 commits) — lit le ZIP SQLite FDJ PDV
ci-dessus, explicitement sans contournement DataDome ; source de
l'URL du ZIP. Pour Unibet international/Kambi : `sjhouston23/
oddswrap` (adaptateur Kambi paramétrable, mais `curl_cffi` avec
impersonation TLS — contraire à nos règles) et
`DanielTomaro13/sportsdata-mcp` (Kambi AU) — non repris. Aucun
dépôt public ne documente la voie SSR unibet.fr utilisée ici.
CGU : même réserve que les autres flux consommateurs ; la
présence de DataDome sur la racine signale une volonté de filtrer
l'accès automatisé — cadences polies et arrêt net indispensables.
