# Règlement automatique des paris — état des lieux et recommandations

**Projet :** muse-paris
**Date de rédaction :** 13 décembre 2026
**Statut :** préparation décisionnelle. Aucun pari réel n'est autorisé à ce stade ; le projet est en paper trading. Ce document prépare la décision à prendre *si* une stratégie valide ses critères pré-enregistrés.

**Question posée :** comment passer d'un signal paper (détection + mise Kelly calculée) à un pari réel chez un bookmaker français, le plus automatiquement possible, légalement, et sans se faire fermer ses comptes ?

---

## Résumé en 30 secondes

1. **Aucune API officielle de placement de paris n'est accessible à un résident français.** Pinnacle, Betfair, Smarkets, Matchbook et Betdaq ont tous des APIs de placement, mais aucun n'accepte les résidents français et aucun n'est agréé ANJ. Les books français (Winamax, Betclic, Unibet, PMU) n'offrent aucune API client de placement.
2. **Tous les books FR interdisent contractuellement les robots de placement**, avec des clauses explicites et des sanctions lourdes (annulation des paris, fermeture définitive, solde mis en réserve 6 ans chez Betclic). Un bot de placement non autorisé = risque maximal de perdre comptes et gains.
3. **L'ANJ, en revanche, ne qualifie pas le robot de pari sportif de « fraude »** dans son guide 2026 : l'interdiction est contractuelle (CGU), pas réglementaire. Conséquence pratique : l'opérateur peut fermer le compte et annuler les paris au titre du contrat, mais il doit prouver le manquement pour refuser durablement un gain — un simple soupçon ne suffit pas.
4. **La voie recommandée est le semi-automatique « alerte + 1 tap »** : détection automatique, mise Kelly calculée, lien profond vers le panier pré-rempli du book, confirmation humaine en un geste. C'est rapide (5–20 s), conforme aux CGU (le joueur place lui-même), et ça préserve les comptes. L'automatisation complète chez les books FR est à proscrire.
5. **Le vrai plafond n'est pas technique, il est commercial** : les books FR limitent les comptes gagnants (mises plafonnées à quelques euros) même sans aucun bot. La durée de vie utile d'un compte rentable se compte en mois. Toute stratégie réelle doit intégrer ce plafond dès la conception.

---

## 1. APIs officielles de placement de paris

### 1.1 Pinnacle

- Pinnacle dispose d'une API officielle permettant le placement programmatique de paris (soumission authentifiée, retour d'acceptation avec identifiant de pari ou motif de rejet), historiquement ouverte aux clients vérifiés. Depuis le 23 juillet 2025, l'accès à la suite API est fermé au grand public selon le dépôt GitHub de documentation ; l'accès passe désormais par une demande commerciale au cas par cas, réservée aux clients à forte valeur et partenaires. Sources : https://betting-access.com/operator/pinnacle-api-betting ; https://www.pinnaccess.com/sharp-betting/pinnacle-api-and-data/
- **Bloquant pour nous : Pinnacle n'accepte pas les résidents français.** Ses conditions générales listent « the French Republic and its territories » parmi les juridictions restreintes, et toute tentative d'accès depuis une juridiction restreinte (y compris par contournement technique) constitue une violation substantielle des conditions. Source : https://www.pinnacle.com/en/termsandconditions/malta
- Pinnacle n'a pas d'agrément ANJ. L'accès via « brokers » (BetInAsia/PS3838, etc.) existe dans la pratique mais sort du cadre ANJ : aucun recours auprès de l'ANJ ni du médiateur des jeux en cas de litige, fonds non protégés. Les brokers imposent en outre des conditions professionnelles (ex. dépôt de 10 000 USD et turnover mensuel de 100 000 USD par sport pour l'API PS3838 selon le centre d'aide BetInAsia). Source : https://www.pinnaccess.com/sharp-betting/pinnacle-api-and-data/
- **Verdict : inutilisable légalement depuis la France.** Pinnacle reste notre référence de prix (lecture), pas un lieu d'exécution.

### 1.2 Betfair Exchange

- API officielle mature : clé « delayed » gratuite, clé « live » à 499 £ (paiement unique, après approbation). L'API permet placement, annulation et suivi d'ordres. Source : https://sportsapis.dev/betting-exchange-api
- **Bloquant : Betfair Exchange n'est pas agréé ANJ et n'accepte pas les résidents français.** Le modèle « exchange » (pari entre joueurs, l'opérateur n'est pas contrepartie) n'entre dans aucune catégorie d'agrément du droit français (paris sportifs, hippiques, poker). Les appels API depuis la France figurent parmi les pays bloqués. Sources : https://unitedinvitations.org/fr/polymarket-alternatives-france.php ; https://dino.markets/sources/betfair-exchange/ ; https://pronotest.com/comprendre-le-betting-exchange-sur-betfair/
- L'accès via white-labels de brokers (OrbitX, SharpXchange) donne le même pool de liquidité mais hors cadre ANJ : compte gelable sans recours, aucune protection. Source : https://pronotest.com/comprendre-le-betting-exchange-sur-betfair/
- **Verdict : inutilisable légalement depuis la France.**

### 1.3 Smarkets, Matchbook, Betdaq

| Exchange | API de placement | France acceptée ? |
|---|---|---|
| Smarkets | Oui, sur approbation après formulaire (carnet d'ordres temps réel, placement/annulation) | Non — la France est dans la liste des pays dont les résidents ne peuvent pas s'inscrire |
| Matchbook | Oui, accès immédiat avec les identifiants du compte (le plus simple des quatre) | Non — usage restreint en France (liste des pays restreints) |
| Betdaq | Oui, sur demande avec compte vérifié (méthodes sécurisées par mot de passe) | Non — liste courte de pays acceptés, la France n'y figure pas |

Sources : https://sportsapis.dev/betting-exchange-api ; https://thebetmatrix.win/betting-exchanges/betdaq-matchbook-smarkets-accepted-countries/ ; https://wager.supply/betting-exchange/smarkets

**Verdict : même conclusion que Betfair.** Toutes les APIs d'execution « propres » du marché sont fermées aux résidents français, parce qu'aucun exchange n'est agréé en France.

### 1.4 Books français (Winamax, Betclic, Unibet, PMU, Parions Sport)

- **Aucun ne propose d'API client de placement de paris.** Leurs interfaces internes (celles que notre collecte lit en lecture seule : socket.io Winamax, gRPC-web Betclic, SSR Unibet, Kambi PMU) ne sont pas des APIs publiques documentées pour les joueurs ; les utiliser pour *placer* des paris reviendrait à automatiser via des endpoints non prévus à cet effet, en violation directe des CGU (voir §2).
- Les seuls mécanismes « officiels » de pré-remplissage sont les fonctions de partage/copie de panier intégrées aux produits (voir §4.2).
- **Verdict : pas d'exécution programmatique légitime chez les books FR. L'exécution y sera nécessairement humaine, au mieux assistée.**

---

## 2. CGU des books FR sur l'automatisation

Les quatre opérateurs visés interdisent explicitement les robots/logiciels de placement. Extraits vérifiés le 13/12/2026 :

### Winamax — Règlement des paris sportifs, section « Paris interdits »

> « Le joueur s'engage à ne pas faire usage de robots ou de logiciels permettant des prises de paris automatiques. »
> « Winamax annulera tout pari en contradiction avec les règles suivantes, suspendra le versement des gains pendant la période d'investigation et prendra les mesures appropriées à l'encontre du joueur concerné. »

Le règlement interdit aussi les « paris en série » (prises répétées des mêmes sélections pour dépasser les limites de mise) et les paris sur instructions à titre professionnel. Source : https://dm.winamax.fr/cgu-paris-sportifs

### Betclic — CGU v8.10 (23/11/2026), article 1.5 « Fraude »

Sont considérés comme de la fraude, notamment :

> « Le fait de placer des paris pris à l'aide de robots ou de logiciels ; »
> « Le fait de s'accorder un avantage déloyal notamment avec l'aide d'un logiciel d'aide au jeu ou d'un robot ; »
> « Vous reconnaissez que la création et l'utilisation d'un compte Betclic sont interdits aux robots informatiques » (conditions préalables).

Sanctions prévues : suspension pendant investigation, puis « toute mesure nécessaire et proportionnée pouvant aller de l'annulation d'une action de jeu à la fermeture définitive du Compte et le non-reversement de tout ou partie de votre éventuel solde, qui sera alors mis en réserve pour une durée de 6 (six) ans, avant reversement à l'État », annulation des paris en cours et interdiction de rouvrir un compte pendant 6 ans. Source : https://www.betclic.fr/termsandconditions

### Unibet — CGU du 14/11/2025, article 7 « Activités irrégulières »

Il est strictement interdit de :

> « s'accorder un avantage déloyal, seul, avec l'aide d'un ou plusieurs tiers, ou avec l'aide d'un logiciel ; utiliser un logiciel d'aide au jeu ou un robot (utilisation avérée ou soupçonnée) »

Noter le « avérée **ou soupçonnée** » : Unibet se réserve une marge d'appréciation large. Autres clauses pertinentes : interdiction des « procédés frauduleux d'analyse des informations figurant sur le Site » (avec blocage d'IP à partir de 800 requêtes HTTP en 10 minutes), interdiction de concentrer des paris successifs sur une même sélection en peu de temps (seul le premier pari est valide). Sanctions : suspension pendant investigation, annulation des bonus et gains des paris en infraction, clôture du compte sans possibilité de réouverture, frais de 100 % du montant de la fraude en cas d'utilisation d'un logiciel frauduleux (article 6.3). Source : https://cdn.zeturf.com/migration/CGU-UnibetFR.pdf

### PMU (PMU PLAY / paris sportifs PMU)

Les conditions générales du compte PMU encadrent la fraude et les techniques donnant un avantage indu ; les synthèses disponibles indiquent qu'utiliser « un robot ou un logiciel de trading » expose à une limitation de l'enjeu, y compris sur simple soupçon, et que la clôture est possible en cas de techniques frauduleuses (dont l'utilisation d'un logiciel de jeu). La clause exacte doit être relue dans la version en vigueur des CGU PMU PLAY avant toute décision ; le sens est le même que chez les concurrents. Sources : https://bonus-paris-sportif.com/arnaque-pmu/ ; https://kohenavocats.com/pmu-play-compte-pmu-fr-agrement-limites-bonus-poker-leon-recours-2026/

### Risques concrets d'un bot de placement chez un book FR

1. **Annulation rétroactive des paris et des gains** placés par le robot (les quatre opérateurs le prévoient).
2. **Fermeture définitive du compte**, avec interdiction de réinscription (6 ans chez Betclic).
3. **Solde bloqué/mis en réserve** pendant l'investigation, voire jusqu'à 6 ans (Betclic) ; frais pouvant atteindre 100 % du montant de la fraude (Unibet).
4. **Détection facile** : les opérateurs surveillent en continu (fréquence des requêtes, régularité des horaires, IP, empreinte d'appareil, schémas de paris identiques). Un bot de placement produit exactement les signaux qu'ils cherchent.
5. **Perte du capital de confiance** : un compte fermé pour robot ne se remplace pas (un seul compte par personne, réinscription interdite). Le « coût » d'un bot n'est pas une amende, c'est la fin de l'accès au marché FR.

**Conclusion du §2 : l'automatisation complète du placement chez les books FR est contractuellement interdite partout, et le risque est asymétrique (gain : quelques secondes par pari ; perte : comptes et gains). À proscrire.**

---

## 3. Cadre ANJ : interdiction réglementaire ou contractuelle ?

- La loi du 12 mai 2010 encadre l'offre (agrément des opérateurs) et le compte joueur, mais **ne contient pas d'interdiction directe des outils automatisés côté joueur**. La question des bots est renvoyée aux conditions générales des opérateurs.
- Le **guide ANJ sur la fraude du joueur (31 août 2026)** tranche explicitement : dans sa typologie, la « fraude au jeu » couvre les robots **au poker** et la manipulation de compétitions, mais l'ANJ choisit de **ne pas qualifier de fraude** (au sens de ce guide) les « robots en paris sportifs ou hippiques », au même titre que les erreurs manifestes de cote ou les paris tardifs. Un opérateur peut néanmoins interdire ces pratiques dans ses CGU et en prévoir le traitement contractuel. Source : https://tirage-gagnant.com/118749/fraude-jeux-argent-guide-anj/
- Conséquences pratiques de cette distinction :
  - **Pas de sanction pénale ou réglementaire** pour le joueur qui automatise ses paris sportifs ; le risque est contractuel (annulation, fermeture) et commercial (limitation).
  - **Protection procédurale réelle** : selon le guide ANJ, un opérateur ne peut pas refuser définitivement un gain ou un solde sur la seule base de soupçons ; il doit réunir des éléments probants. En cas de blocage, le parcours est : réclamation écrite à l'opérateur, puis médiateur des jeux (gratuit), puis juge si nécessaire. Source : https://tirage-gagnant.com/118749/fraude-jeux-argent-guide-anj/
  - **La limitation des comptes gagnants est légale** : l'ANJ la considère comme relevant de la liberté commerciale des opérateurs ; les CGU la prévoient sans obligation de justification. Aucun recours ne peut contraindre un book à accepter une mise. Source : https://buteurcote.com/articles/limites-de-paris-et-plafonds/
- Parier sur un site **non agréé** (Pinnacle direct, exchanges via brokers, VPN) sort du cadre : pas d'infraction pénale pour le joueur occasionnel selon les analyses disponibles, mais aucune protection (pas de médiateur, pas de garantie des fonds, gains contestables sans recours effectif), et violation des conditions de l'opérateur étranger lui-même (Pinnacle interdit l'accès depuis la France). C'est une zone à écarter pour un projet qui veut durer.

**Conclusion du §3 : l'automatisation du placement n'est pas illégale au sens réglementaire, mais elle est interdite par tous les contrats qui comptent. Le terrain de jeu réel est donc : maximiser la vitesse d'exécution *dans* les CGU.**

---

## 4. Alternatives semi-automatiques légitimes

### 4.1 Alerte instantanée avec mise pré-calculée (recommandé, socle)

Le système de détection existant (collecte ~15 min, signaux S1–S4, Kelly 1/8 plafonné) produit, au moment de la prise paper, une **fiche d'exécution** : book, événement, marché, sélection, cote détectée, cote plancher acceptable, mise Kelly en euros, heure limite. Envoi instantané sur le téléphone (notification push / message). Matt ouvre, vérifie la cote, valide. Tout le travail cognitif (détection, dimensionnement, discipline) est automatisé ; seul le geste final est humain.

- **Conformité CGU : totale** (le joueur place lui-même, à la main).
- **Délai d'exécution :** détection → notification ~secondes ; action humaine 10–30 s selon disponibilité. Pour des paris pré-match à horizon de plusieurs heures (nos stratégies S1/S4), ce délai est sans conséquence mesurable. Pour S2 (steam), il dégrade le signal — mais S2 est déjà structurellement limité par notre cadence de collecte, pas par l'exécution.
- **Effort :** faible. Le journal produit déjà toutes les données ; il manque un canal d'alerte et une vue mobile (la page GitHub Pages peut servir de tableau de bord, complétée par des notifications).

### 4.2 Liens profonds vers le panier pré-rempli (recommandé, accélérateur)

Objectif : un tap sur l'alerte ouvre l'app/site du book avec la sélection déjà dans le panier ; il ne reste que la mise à confirmer.

- **Winamax** dispose d'une fonction de partage de panier entre joueurs (« partager un pari dans le panier d'un ami » via le menu du ticket), et des services tiers d'odds proposent des « betslip links » Winamax (un clic dépose la sélection dans le panier). Le format exact des URL de partage doit être vérifié empiriquement sur notre propre compte le moment venu (sans automatiser la validation). Sources : https://app.oddstream.io/en/bookmakers/winamax ; https://www.winamax.fr/completer-mon-pari
- **Betclic** intègre un réseau social : chaque ticket publié peut être **copié** en un clic dans son propre panier (les sélections sont reconstruites automatiquement, la mise reste à saisir, aucune mise n'est engagée par la copie). Le mécanisme de copie repose sur des publications internes ; un lien profond externe équivalent n'est pas documenté publiquement. Source : https://www.pronor.fr/comment-copier-un-pari-sur-betclic/
- **Unibet / PMU** : pas de mécanisme public documenté de lien de panier pré-rempli pour les tiers. Le lien profond réaliste est la page de l'événement (que notre collecte connaît déjà : identifiants d'événements par book), ce qui supprime la recherche manuelle du match — l'étape la plus lente.
- **Conformité CGU : totale** tant que la validation finale est humaine. Ces liens utilisent les fonctions prévues par les produits.
- **Délai d'exécution estimé : 5–15 s** de l'alerte à la validation.
- **Effort :** moyen (cartographier les formats d'URL par book, les tester, les maintenir — ils peuvent changer sans préavis).

### 4.3 Extension navigateur d'aide à la saisie (à manier avec prudence)

Une extension qui, sur la page du book ouverte par le joueur, pré-remplit le champ de mise avec le montant Kelly et met en évidence la sélection détectée, **sans jamais cliquer à la place du joueur**.

- **Zone grise CGU :** Winamax interdit les « logiciels permettant des prises de paris automatiques » ; Betclic interdit les paris « pris à l'aide de robots ou de logiciels » et l'« avantage déloyal notamment avec l'aide d'un logiciel d'aide au jeu » ; Unibet interdit « un logiciel d'aide au jeu ou un robot (utilisation avérée ou soupçonnée) ». Un pré-remplissage qui ne valide pas n'est pas une « prise automatique », mais un opérateur pourrait le lire comme un « logiciel d'aide au jeu ». Le bénéfice (saisir un nombre) est faible face au risque d'interprétation.
- **Verdict : à éviter**, ou à limiter à un affichage passif (la fiche d'exécution à côté du panier, sans injection dans la page du book).

### 4.4 Tipstrr (déjà connu, rappel)

Tipstrr ne propose **ni API ni publication automatisée** : les paris sont publiés manuellement, maximum 10 par betslip (réponse du support du 09/12/2026, déjà documentée dans le projet). Tipstrr est donc un canal de *publication/vitrine*, pas un outil d'exécution. Il ne résout pas la question du règlement automatique.

### 4.5 Ce qu'il ne faut pas faire

- **Bot de placement via les endpoints internes des books** (réutiliser nos collecteurs en écriture) : violation directe des CGU des quatre opérateurs, détection quasi certaine, perte des comptes et des gains. Écarté.
- **Automatisation navigateur déguisée** (clics synthétiques, délais aléatoires « humains ») : même violation, avec en plus une intention de dissimulation qui aggrave le dossier en cas de litige (le guide ANJ fait de l'intention un ingrédient central de la fraude). Écarté.
- **Comptes étrangers / VPN / brokers offshore** pour accéder à Pinnacle ou Betfair : hors cadre ANJ, violation des conditions des opérateurs concernés, fonds non protégés. Écarté.
- **Multi-comptes ou comptes de tiers** pour contourner les limitations : fraude caractérisée au sens ANJ (famille « identité civile »), fermeture de tous les comptes y compris le légitime. Écarté.

---

## 5. Recommandation classée par risque / rendement

| Rang | Option | Faisabilité technique | Risque CGU | Délai d'exécution | Effort de mise en place |
|---|---|---|---|---|---|
| 1 | **Alerte + fiche d'exécution** (mise Kelly, cote plancher, lien événement) | Immédiate (données déjà produites) | Nul | 10–30 s (humain) | Faible |
| 2 | **Alerte + lien profond panier pré-rempli** (Winamax d'abord, puis Betclic/événement) | Bonne, formats à cartographier | Nul (validation humaine) | 5–15 s | Moyen |
| 3 | **File d'exécution assistée sur mobile** (vue « paris à placer » dans la page projet, boutons d'action par book, journalisation de l'exécution réelle vs paper) | Bonne | Nul | 5–15 s | Moyen |
| 4 | Extension de pré-remplissage de la mise (sans validation auto) | Bonne | **Élevé** (lecture « logiciel d'aide au jeu » possible) | 3–8 s | Moyen |
| 5 | Bot de placement complet chez les books FR | Techniquement possible | **Maximal** (interdit partout, annulation + fermeture + réserve 6 ans) | < 1 s | Élevé |
| 6 | Exécution via Pinnacle/exchanges (direct ou brokers) | APIs existantes | **Hors cadre** (résidents FR exclus, pas d'agrément ANJ, fonds non protégés) | < 1 s | Élevé |

### Recommandation

**Construire les rangs 1 à 3, dans cet ordre, et s'arrêter là.**

1. **Rang 1 dès la validation d'une stratégie** : brancher un canal d'alerte (notification immédiate avec fiche d'exécution complète) sur le journal existant. C'est le minimum viable d'exécution réelle, conforme et robuste.
2. **Rang 2 en accélérateur** : cartographier et tester les liens profonds (panier Winamax, page événement partout, copie Betclic si exploitable). Chaque seconde gagnée compte pour S2, beaucoup moins pour S1/S4/S3.
3. **Rang 3 comme poste de pilotage** : une vue mobile « à placer » qui suit l'écart entre le paper et le réel (cote obtenue vs cote détectée, mise acceptée vs mise demandée, limitations rencontrées). C'est aussi l'outil qui mesurera le vrai plafond : la limitation des comptes.

### Points de vigilance pour l'exécution réelle (quand elle sera autorisée)

- **Limitation des comptes gagnants** : Winamax et Betclic limitent les comptes rentables, parfois à quelques euros de mise maximale, en quelques mois de gains soutenus ; PMU/Parions Sport sont réputés moins agressifs. La rentabilité réelle d'une stratégie validée sera donc bornée par la capacité des comptes, pas par le signal. Répartir l'exécution entre les quatre books et suivre les plafonds par book fait partie du dispositif. Sources : https://www.laybetaccess.com/fr/bookmaker-account-limited ; https://www.team-soccerbet.com/compte-limite-bookmaker/
- **Écart paper/réel** : cote bougée entre détection et validation, mise partiellement refusée, marché suspendu. Le journal doit enregistrer l'exécution réelle pour comparer CLV paper et CLV obtenue.
- **Discipline d'arrêt** : les critères d'abandon pré-enregistrés s'appliquent aussi au réel ; un compte limité n'est pas un échec de la stratégie, c'est un échec de capacité — à distinguer dans les rapports.
- **Recours** : en cas de blocage de gains, réclamation écrite puis médiateur des jeux ; le guide ANJ 2026 rappelle qu'un soupçon ne suffit pas à refuser un gain. Conserver tickets, relevés et captures.

---

## 6. Conclusion

L'automatisation complète du règlement des paris est, en France, un cul-de-sac : les APIs propres existent mais sont fermées aux résidents français, et les books français interdisent les robots sous peine de perdre comptes et gains. La bonne nouvelle : **nos stratégies n'ont pas besoin d'un robot**. Elles sont pré-match, à horizon de plusieurs heures ; une exécution humaine assistée de 10 à 20 secondes ne dégrade pas le signal de façon mesurable. Le projet doit donc investir dans la **vitesse d'assistance** (alertes, liens profonds, poste de pilotage mobile) plutôt que dans l'automatisation du geste final — et préparer dès maintenant la mesure du vrai plafond, la limitation des comptes gagnants.

Aucun pari réel n'est autorisé à ce stade. Ce document sera relu et, si besoin, mis à jour au moment où une stratégie atteindra son critère de validation.

---

## Sources

- Pinnacle, conditions générales (juridictions restreintes, France incluse) : https://www.pinnacle.com/en/termsandconditions/malta
- Pinnacle API, accès et conditions : https://betting-access.com/operator/pinnacle-api-betting ; https://www.pinnaccess.com/sharp-betting/pinnacle-api-and-data/
- Betfair Exchange, API et pays bloqués : https://sportsapis.dev/betting-exchange-api ; https://dino.markets/sources/betfair-exchange/
- Exchanges et France (aucun agréé ANJ) : https://unitedinvitations.org/fr/polymarket-alternatives-france.php ; https://pronotest.com/comprendre-le-betting-exchange-sur-betfair/
- Smarkets / Matchbook / Betdaq, pays acceptés : https://thebetmatrix.win/betting-exchanges/betdaq-matchbook-smarkets-accepted-countries/ ; https://wager.supply/betting-exchange/smarkets
- Winamax, règlement des paris sportifs (clause robot) : https://dm.winamax.fr/cgu-paris-sportifs
- Betclic, CGU v8.10 du 23/11/2026 (article 1.5, fraude et sanctions) : https://www.betclic.fr/termsandconditions
- Unibet, CGU du 14/11/2025 (article 7, activités irrégulières) : https://cdn.zeturf.com/migration/CGU-UnibetFR.pdf
- PMU, conditions et limitations : https://bonus-paris-sportif.com/arnaque-pmu/ ; https://kohenavocats.com/pmu-play-compte-pmu-fr-agrement-limites-bonus-poker-leon-recours-2026/
- ANJ, guide fraude du joueur (31/08/2026), synthèse : https://tirage-gagnant.com/118749/fraude-jeux-argent-guide-anj/
- Limitation des comptes gagnants : https://www.laybetaccess.com/fr/bookmaker-account-limited ; https://www.team-soccerbet.com/compte-limite-bookmaker/ ; https://buteurcote.com/articles/limites-de-paris-et-plafonds/
- Liens betslip Winamax : https://app.oddstream.io/en/bookmakers/winamax ; copie de panier Betclic : https://www.pronor.fr/comment-copier-un-pari-sur-betclic/
