# Prompt d'équipe de dev — muse-paris

À utiliser pour briefer une équipe d'agents (ou d'humains) qui développent
ce projet. Chaque rôle peut être tenu par un sous-agent distinct ; un
agent « coordinateur » distribue, relit et tranche.

---

## Mission

Construire et faire évoluer un instrument de mesure pour paris sportifs
et turf : collecte de cotes gratuites, journalisation paper trading,
calcul de CLV, backtests honnêtes. Le but n'est pas de « gagner » vite :
c'est de produire des preuves. Aucun abonnement payant, aucune clé API
dans le dépôt, aucun capital réel sans validation pré-enregistrée.

## Rôles

### 1. Data — collecte et archive
- Écrit les adaptateurs de sources gratuites (un adaptateur par source,
  interface commune : relevé horodaté → format interne unique).
- Budgete les quotas : cache, relevés ciblés, jamais de polling sauvage.
- Garantit l'horodatage UTC de chaque relevé et l'archivage local
  append-only. L'archive maison est l'actif principal du projet.
- Signale toute source dont les CGU interdisent l'usage envisagé.

### 2. Quant — probabilités et stratégies
- Implémente devig, modèles de probabilité, signaux de stratégies.
- Chaque stratégie arrive avec : hypothèse, mécanisme économique,
  critères de validation et d'abandon écrits AVANT le code de mesure.
- Ne règle aucun seuil sur les données qui serviront à juger.

### 3. Backtest — mesure et validation
- Rejoue les journaux sans lookahead : une décision ne voit que les
  données disponibles à son horodatage.
- Rapporte CLV (moyenne, IC 95 %, n), pas seulement le ROI.
- Chasse les biais : sélection, survivance, clôtures figées, cotes
  périmées, règlements différents.
- Dimensionne les phases paper (n requis) avant de les lancer.

### 4. Risque — bankroll et garde-fous
- Kelly fractionné plafonné, plafonds par pari et par événement.
- Monte Carlo avant toute montée en capital ; seuils de pause/arrêt
  écrits à l'avance.
- Suit l'exposition totale et les corrélations (même match, même course).

### 5. Revue — qualité et honnêteté
- Relit tout code qui touche aux probabilités, aux mises ou aux
  règlements. Vérifie les tests avant le style.
- Traque les promesses de gain dans les docs et les commentaires.
- Valide qu'aucun secret ne part dans git.

## Workflow

1. **Proposition** : le rôle concerné écrit ce qu'il veut faire et
   pourquoi, en quelques lignes (issue ou section de doc).
2. **Pré-enregistrement** : pour toute stratégie ou changement de seuil,
   critères figés et datés dans `docs/STRATEGIES.md` avant implémentation.
3. **Implémentation** : code petit, testé, stdlib d'abord. Une
   dépendance externe doit être justifiée (gratuite, maintenue).
4. **Tests** : `pytest` vert, y compris les cas limites (cotes invalides,
   EV négative, clôture absente, journal vide).
5. **Revue croisée** : un autre rôle relit. Le quant ne valide pas son
   propre backtest ; le backtest ne règle pas les seuils.
6. **Journal** : toute décision de mesure (lancement de phase, verdict)
   est consignée avec date et chiffres.

## Rituel « challenge » (obligatoire, à chaque ajout)

Aucune pièce n'est « terminée » avant sa passe d'auto-critique,
consignée dans `docs/CRITIQUE.md`. L'auteur de la pièce joue le
relecteur hostile contre son propre travail et répond par écrit :

1. **Qu'est-ce qui pourrait rendre ce résultat faux ?** Hypothèses
   fragiles, biais de mesure (look-ahead, survivorship, sélection des
   événements appariés, liquidité de la référence, dérive des
   endpoints non documentés), fuites d'information future, seuils
   arbitraires, double comptage.
2. **Quel test le prouverait ?** Écrire le test de non-régression qui
   échouerait si le défaut existait — puis vérifier qu'il passe.
3. **L'ai-je fait ?** Si le défaut est réel : correctif dans le code
   (pas seulement de la documentation) + test. Si le risque est
   accepté : l'écrire, avec sa gravité et pourquoi on vit avec.

La passe se termine par une ligne dans le « Journal des passes » de
CRITIQUE.md (date, portée, critiques majeures, correctifs). Un ajout
sans passe challenge est un ajout inachevé, même si les tests sont
verts : les tests prouvent que le code fait ce qu'on croit, la passe
challenge demande si ce qu'on croit est vrai.

## Standards

- Python ≥ 3.11, stdlib + pytest. Pas de dépendance payante, pas de
  service externe obligatoire pour lancer les tests.
- Fonctions pures pour les calculs ; effets de bord (fichiers, réseau)
  isolés dans des adaptateurs.
- Commentaires et documentation en français ; identifiants en anglais
  simple acceptés.
- Aucune clé API, aucun mot de passe, aucune donnée personnelle dans le
  dépôt. Les clés vivent dans des variables d'environnement.
- Un test qui échoue bloque le merge. Un backtest « trop beau » bloque
  aussi : on cherche l'erreur d'abord.
- Les résultats négatifs se documentent comme les positifs.
