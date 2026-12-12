# Sources gratuites — cotes, résultats, turf PMU

> **Voie principale depuis le 2026-12-12 : sans clé d'abord.**
> Décision de Matt : aucune clé payante, et éviter même les clés
> gratuites quand un endpoint public suffit. La collecte principale
> utilise donc les endpoints publics des fournisseurs de cotes
> (Kambi offering v2018), l'API publique documentée de Polymarket et
> les endpoints publics turfinfo du PMU — voir
> [FOURNISSEURS_COTES.md](FOURNISSEURS_COTES.md) et
> [COLLECTE.md](COLLECTE.md). Les sources à clé gratuite ci-dessous
> (PinnFeed Free, The Odds API…) deviennent des **replis** : utiles
> comme référence Pinnacle différée ou contrôle croisé, pas comme
> fondation.
>
> Objectif : fonctionner à 0 €, sans abonnement payant, en paper trading /
> validation. Aucune source gratuite ne donne un flux temps réel complet
> et illimité. Le gratuit suffit pour du pré-match à basse fréquence, du
> backtest et la construction d'une archive propre. Il ne suffit pas pour
> du live in-play à grande échelle ni pour de l'arbitrage temps réel.
> Recherche du 12 décembre 2026 — les plans gratuits changent souvent,
> revérifier avant intégration.

## Résumé honnête

**Ce qui existe en gratuit :**
- Des cotes Pinnacle différées ou à très faible quota, via des tiers.
- Des cotes de 5 bookmakers FR via un agrégateur, à quota mensuel faible.
- Des résultats sportifs fiables pour les grandes ligues.
- Un historique football gratuit excellent jusqu'à 2024/25.
- Des pages publiques PMU complètes (programme, partants, rapports
  probables, arrivées, rapports définitifs), mais **sans API officielle
  gratuite**.

**Ce qui n'existe pas en gratuit :**
- API officielle Pinnacle en libre-service : fermée au public depuis le
  23 juillet 2025.
- API officielle gratuite Betclic, Winamax, Unibet, NetBet, PMU Sport,
  Parions Sport, ni PMU turf.
- WebSocket temps réel gratuit multi-bookmakers complet et sans limite.
- Historique tick-par-tick gratuit des cotes FR, cotes boostées,
  Bet Builder, cash-out.
- Flux live in-play gratuit exploitable en continu : les quotas tuent le
  polling.

## 1. Cotes sharp — Pinnacle et équivalents

### PinnFeed Free — meilleur gratuit Pinnacle dédié
- Cotes Pinnacle pré-match et live, marchés principaux, no-vig calculé,
  REST JSON. Quota : **1 000 requêtes/jour, délai 30 s, 2 sports au
  choix**. Pas de WebSocket ni d'historique de clôture en gratuit.
- Clé gratuite sans carte ni compte Pinnacle. Tiers non affilié à
  Pinnacle : dépendance à sa collecte.
- Le délai de 30 s interdit le live fin ; poller toutes les 15 min
  (96 appels/jour/sport) suffit pour le pré-match.
- https://pinnfeed.io/docs/limits

### OddsPapi — Pinnacle parmi 300+ books, historique inclus
- 1 appel = tous les bookmakers d'une fixture (Pinnacle, Betfair
  Exchange…), historique des fixtures terminées inclus en gratuit.
- Quota : **250 requêtes/mois** sans carte. Réponses énormes (~70 Mo
  pour une fixture de Premier League) : filtrer à l'ingestion.
- Excellent pour analyse ciblée et validation de clôtures historiques ;
  pas un scanner continu (~8 fixtures/jour).
- https://oddspapi.io/sportsbooks/pinnacle

### pinnapi / PinnWire — appoint et preuve de concept
- pinnapi : 100 requêtes/jour gratuites, sans carte. Secours / contrôle
  croisé, trop faible en source principale. http://sportsapis.dev/apis/pinnapi
- PinnWire : clé démo partagée (50/jour pour tous les utilisateurs),
  trial 100/jour. Preuve de concept, pas une production.
  https://pinnwire.com/free-pinnacle-odds-api-guide.html

### Betfair Exchange API — référence sharp alternative, limites FR
- Delayed Application Key gratuite : prix retardés de 1 à 180 s, pas de
  volume. Live Key : 499 £ uniques sur compte financé.
- Betfair Exchange n'est pas agréé ANJ en France : ses prix peuvent
  servir de référence en lecture, mais ne pas construire de placement
  de paris Betfair pour un usage FR.

## 2. Cotes bookmakers français

**Aucun bookmaker FR ne publie d'API publique gratuite**, mais leurs
fournisseurs exposent des endpoints publics : **PMU Play tourne sur
Kambi**, dont le CDN `offering v2018` sert les cotes en GET JSON sans
authentification (voir FOURNISSEURS_COTES.md). C'est la voie principale
« sans clé » du projet. Winamax/Betclic restent fermés en keyless
(plateformes propriétaires, anti-bot) : écartés comme flux.

### The Odds API — région FR (repli, clé gratuite)
- Région `fr` : `betclic_fr`, `netbet_fr`, `pmu_fr`, `unibet_fr`,
  `winamax_fr`. Région `eu` inclut Pinnacle.
- Quota gratuit : **500 crédits/mois** ; coût = marchés × régions.
  `fr` + `h2h` = 1 crédit/appel → ~16 appels/jour. Pas d'historique en
  gratuit, REST uniquement.
- Suffisant pour relever les cotes FR 2-4 fois/jour sur quelques ligues
  ciblées. Surveiller les en-têtes `x-requests-remaining`.
- https://the-odds-api.com/sports-odds-data/bookmaker-apis.html

### PulseScore — complément FR
- 500 requêtes/mois gratuites, bookmakers FR inclus (Betclic, Winamax,
  PMU, Unibet, NetBet, PS3838). Fournisseur plus récent : valider la
  fraîcheur réelle par mesure avant d'en faire une source principale.
- https://pulsescore.net/sportsbook-api

### À exclure du plan 0 €
- Odds-API.io : nouvelles clés gratuites en pause au 8 décembre 2026.
- Dataset Hugging Face `oddsfrance/french-bookmakers-odds` (CC BY 4.0) :
  snapshots quotidiens Winamax/NetBet/PokerStars — utile en appoint,
  continuité non garantie.

## 3. Résultats sportifs

- **football-data.org** : 12 compétitions gratuites (Ligue 1, PL,
  Bundesliga, Serie A, La Liga, LDC…), 10 appels/min, scores différés.
  Fiable pour régler les paris après match. Token gratuit.
- **API-Football (API-Sports)** : 1 000+ ligues, 100 requêtes/jour par
  sport. Cache agressif obligatoire. Ses cotes (MAJ toutes les 3 h)
  sont trop lentes pour servir de référence de prix.
- **football-data.co.uk** : CSV historiques par ligue/saison, résultats
  et cotes de clôture, téléchargement libre. **Attention** : colonnes
  Pinnacle fiables jusqu'à 2024/25 seulement ; depuis la fermeture de
  l'API Pinnacle (23/07/2025), ses cotes Pinnacle sont périmées —
  backtester la CLV Pinnacle 2025/26+ avec cette source serait une
  erreur. Usage personnel de recherche uniquement (CGU du site).
- **TheSportsDB** : métadonnées gratuites crowd-sourcées ; inadaptée au
  règlement de paris.

## 4. Turf PMU

**Le PMU ne publie pas d'API gratuite** (l'Infocentre PMU est un produit
professionnel sur devis, hors de portée 0 €).

- **PMU.fr (pages publiques)** : programme, partants, rapports probables
  e-Simple Gagnant, arrivées, rapports définitifs. Source officielle,
  sans quota publié ni contrat de données. Collecte automatisée
  massive contraire aux CGU ; une collecte personnelle à très basse
  fréquence, avec cache et sans redistribution, est la pratique courante
  mais reste juridiquement grise et techniquement fragile — risque
  documenté, casse à prévoir, jamais de dépendance silencieuse.
- **France Galop / Le Trot** : programmes, partants, résultats officiels.
  Pas d'API gratuite ; recoupement et données de performance.
- **Turfin Data** (CC BY 4.0, citation obligatoire) : agrégats nationaux
  recalculés chaque matin (48 484 courses depuis juin 2024) ; les
  lignes brutes ne sont pas distribuées. Statistiques de référence,
  pas un feed par course. https://turfin.fr/turfin-data
- **open-pmu-api** (MIT, GitHub) : arrivées par date/hippodrome, à
  auto-héberger ; à valider par recoupement avec PMU.fr.
- Geny / Equidia / Zone-Turf : recoupement manuel, pas de source
  primaire automatisée.

## 5. Stack 0 € retenue (sans clé d'abord)

| Besoin | Source | Rythme tenable |
|---|---|---|
| Cotes book + clôtures | **Kambi offering v2018** (sans clé) | Polling 20–30 s |
| Cotes FR | **Kambi PMU Play** dès le slug relevé | Polling 20–30 s |
| Référence marché | **Polymarket Gamma/CLOB** (sans clé) | 30–60 s |
| Turf probables/enjeux/définitifs | **PMU turfinfo** (sans clé) | Fenêtre T-35, 30–60 s |
| Référence Pinnacle (repli) | PinnFeed Free (clé gratuite) | Relevé toutes les 15 min |
| Cotes FR (repli) | The Odds API `fr` + `h2h` (clé gratuite) | 2-4 relevés/jour, ligues ciblées |
| Contrôle fin par fixture | OddsPapi | Fixtures ciblées, 250/mois |
| Secours FR | PulseScore | Relevés de validation |
| Résultats grandes ligues | football-data.org | Post-match |
| Résultats autres ligues | API-Football | 100/jour, cache |
| Backtest historique | football-data.co.uk ≤ 2024/25 | CSV hebdomadaires |
| Turf programme/rapports | PMU.fr pages publiques | Basse fréquence, cache |
| Turf statistiques | Turfin Data CC BY 4.0 | Agrégats quotidiens |

**Principe d'architecture : constituer sa propre archive dès le jour 1.**
Chaque relevé horodaté stocké localement devient l'historique que le
gratuit ne vend pas : ouvertures, mouvements, clôtures, rapports
probables PMU avant départ. C'est l'actif principal du projet à 0 €.

## 6. Risques transverses

1. **CGU et bases de données** : les cotes et rapports sont des bases
   protégées. Usage personnel de recherche ≠ redistribution ou produit
   public.
2. **Quotas qui changent** : prévoir un adaptateur par source et un mode
   dégradé (Pinnacle a fermé son API, Odds-API.io a pausé ses clés).
3. **Délais cachés** : 30 s (PinnFeed Free), scores différés, cotes
   toutes les 3 h — aucun flux gratuit ne supporte une stratégie live.
4. **Couverture FR partielle** : une « value » calculée sans le book où
   l'on parie réellement n'est pas exécutable.
5. **Multi-comptes** : contourner un quota par plusieurs comptes viole
   les CGU. Budgéter, cacher, cibler.

## Verdict

À 0 €, un projet sérieux de **validation pré-match** est faisable :
référence Pinnacle différée de 30 s, cotes FR relevées quelques fois par
jour, résultats fiables, backtest historique propre jusqu'à 2024/25, et
turf construit sur les pages officielles avec une archive maison. Toute
promesse de live temps réel ou de scan continu multi-books FR en
gratuit serait malhonnête.
