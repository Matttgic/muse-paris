"""Adaptateur Pinnacle — API « guest » Arcadia, sans clé (prototype, non intégré au cycle).

Pinnacle est la référence sharp du projet (S1/S2/S4). Son API officielle
sur compte est fermée au grand public depuis le 2025-07-23 (accès sur
dossier), mais le site grand public pinnacle.com lit ses cotes sur une
API JSON « guest » servie à tout visiteur, sans authentification :

    https://guest.api.arcadia.pinnacle.com/0.1/...

Vérifié en réel le 2026-12-12 (voir rapport de recherche) :
- ``GET /0.1/sports`` → 200 sans clé ni cookie (63 sports).
- ``GET /0.1/sports/{id}/leagues`` → 200 (Soccer = 29, Tennis = 33,
  Basketball = 4 ; France - Ligue 1 = 2036, England - Premier League
  = 1980, NBA = 487).
- ``GET /0.1/leagues/{id}/matchups`` + ``/leagues/{id}/markets/straight``
  → 200 ; la jointure se fait sur ``markets[].matchupId``.
- ``GET /0.1/matchups/{id}`` et ``/matchups/{id}/markets/related/straight``
  → 200 (détail d'un événement, utile près du coup d'envoi).
- L'hôte ``api.arcadia.pinnacle.com`` (sans « guest ») est l'API
  connectée : 401 sans jeton. On ne l'utilise pas.
- La clé ``X-API-Key`` du client web public, documentée par la
  communauté depuis 2022, est **inutile** : réponse strictement
  identique (même empreinte) avec et sans. Cet adaptateur n'envoie
  donc aucune clé, aucun cookie, aucun en-tête d'impersonation.

Format des prix : cotes **américaines** entières (``-124``, ``+353``),
converties ici en décimales. Trois formes de prix coexistent :
``{designation: home|away|draw, price}`` (moneyline),
``{designation: home|away|over|under, points, price}`` (spread, total,
team_total) et ``{participantId, price}`` (spéciaux/props, écartés par
défaut). Chaque marché porte ``key`` (ex. ``s;0;m``, ``s;0;ou;2.5``),
``period`` (0 = match entier ; 1 = 1re période/mi-temps/set selon le
sport), ``isAlternate``, ``status``, ``cutoffAt``, ``limits``
(maxRiskStake) et ``version`` (compteur monotone, pas un horodatage :
``modifie_le`` reste donc ``None`` et la version va dans ``extra``).

Fraîcheur — limite honnête : les réponses sont servies par Cloudflare
avec ``Cache-Control: public, max-age≈905``. L'en-tête ``Age`` observé
allait de 0 à ~813 s : un relevé REST peut donc décrire un prix vieux
de 0 à ~15 min (le site compense par un flux WebSocket MQTT, hors
périmètre de ce prototype). C'est cohérent avec le design S1/S2
pré-enregistré (relevés à 5–15 min, mouvements lents), mais pas avec
une mesure d'âge < 60 s ni une clôture à la seconde. Poller plus vite
que le cache ne sert à rien : cadence conseillée 15 min par ligue,
60 s par matchup suivi dans la dernière demi-heure, déduplication sur
``(matchupId, key, version)``.

CGU — à connaître avant intégration : les conditions Pinnacle
(v3.5, 2026-04-15) interdisent explicitement l'accès automatisé aux
cotes, y compris via une API publique, sauf accord écrit. La voie est
techniquement propre (aucun contournement, cadences polies, arrêt net
sur 403/429, aucune redistribution), mais contractuellement grise pour
un usage automatisé sans autorisation. Décision d'intégration et,
le cas échéant, demande d'autorisation (api@pinnacle.com, accès
recherche sur dossier) : à trancher avant tout usage continu.
"""
from __future__ import annotations

from .base import Releve, maintenant_iso
from .http import CollecteError, get_json

GUEST = "https://guest.api.arcadia.pinnacle.com/0.1"
DELAI_MIN_S = 30.0            # cadence de cycle conseillée par ligue (cache CDN ~905 s)
DELAI_ENTRE_APPELS_S = 5.0    # entre les 2 appels d'une même collecte (matchups + markets)

# Sports utiles au projet (ids stables de l'API guest, vérifiés 2026-12-12).
SPORTS = {"soccer": 29, "tennis": 33, "basketball": 4, "hockey": 19,
          "football": 15, "handball": 18}

# Ligues de départ S1/S4 (football 1X2 + totaux, tennis vainqueur).
# Les ids de ligues tennis sont éphémères (un tournoi = une ligue) :
# pour le tennis, découvrir les ligues via /sports/33/leagues à chaque cycle.
LIGUES_DEFAUT = {
    2036: "France - Ligue 1",
    1980: "England - Premier League",
    2196: "Spain - La Liga",
    1842: "Germany - Bundesliga",
    2436: "Italy - Serie A",
    2627: "UEFA - Champions League",
    487: "NBA",
}


def url_matchups_ligue(ligue_id: int | str) -> str:
    return f"{GUEST}/leagues/{ligue_id}/matchups"


def url_markets_ligue(ligue_id: int | str) -> str:
    return f"{GUEST}/leagues/{ligue_id}/markets/straight"


def url_matchup(matchup_id: int | str) -> str:
    return f"{GUEST}/matchups/{matchup_id}"


def url_markets_matchup(matchup_id: int | str) -> str:
    return f"{GUEST}/matchups/{matchup_id}/markets/related/straight"


def americain_en_decimal(prix) -> float | None:
    """Cote américaine → décimale. None si prix invalide (|p| < 100 ou non numérique)."""
    if not isinstance(prix, (int, float)) or isinstance(prix, bool):
        return None
    if prix >= 100:
        return round(1.0 + prix / 100.0, 4)
    if prix <= -100:
        return round(1.0 + 100.0 / abs(prix), 4)
    return None


def _participants_par_alignment(matchup: dict) -> dict[str, str]:
    return {p.get("alignment"): p.get("name") or ""
            for p in matchup.get("participants") or []}


def _nom_marche(market: dict, trois_issues: bool) -> str:
    """Libellé de marché aligné sur les familles du cycle (Full Time, Match Odds…)."""
    type_ = market.get("type")
    periode = market.get("period") or 0
    suffixe = "" if periode == 0 else f" - period {periode}"
    if type_ == "moneyline":
        base = "Full Time" if trois_issues else "Match Odds"
        return base + suffixe
    if type_ == "total":
        return "Total" + suffixe
    if type_ == "spread":
        return "Spread" + suffixe
    if type_ == "team_total":
        return "Team Total" + suffixe
    return f"{type_ or '?'}{suffixe}"


def _selection(prix: dict, market: dict, par_alignment: dict[str, str],
               par_id: dict[int, str]) -> str | None:
    """Nom de sélection lisible (équipe, Draw, Over/Under) ou None si irrésoluble."""
    designation = prix.get("designation")
    if designation == "home":
        return par_alignment.get("home") or "home"
    if designation == "away":
        return par_alignment.get("away") or "away"
    if designation == "draw":
        return "Draw"
    if designation == "over":
        return "Over"
    if designation == "under":
        return "Under"
    pid = prix.get("participantId")
    if pid is not None:
        return par_id.get(pid)
    return None


def parser_ligue(matchups_payload, markets_payload, releve_le: str | None = None,
                 periodes: tuple[int, ...] | None = None,
                 inclure_speciaux: bool = False) -> list[Releve]:
    """Joint matchups + markets d'une ligue en relevés. Fonction pure, testable.

    Par défaut : seuls les événements principaux (``type="matchup"`` sans
    ``parentId`` ; unités « Regular » au football/basket, « Sets » au
    tennis) — les marchés liés (Corners/Bookings, tennis « Games »,
    rattachés par ``parentId``) et les spéciaux (props, handicaps
    3-way…) sont écartés. Les marchés non ``open`` sont écartés.
    ``periodes=None`` garde toutes les périodes (libellées
    « - period N »), sinon ne garde que celles listées.
    """
    releve_le = releve_le or maintenant_iso()
    matchups = matchups_payload if isinstance(matchups_payload, list) else []
    markets = markets_payload if isinstance(markets_payload, list) else []

    # participantId -> nom, pour les prix des spéciaux.
    par_id: dict[int, str] = {}
    for m in matchups:
        for p in m.get("participants") or []:
            if p.get("id") is not None and p.get("name"):
                par_id[p["id"]] = p["name"]

    retenus: dict[int, dict] = {}
    for m in matchups:
        if not m.get("id"):
            continue
        if m.get("type") == "matchup" and not m.get("parentId"):
            retenus[m["id"]] = m
        elif inclure_speciaux and m.get("type") == "special":
            retenus[m["id"]] = m

    releves: list[Releve] = []
    for market in markets:
        matchup = retenus.get(market.get("matchupId"))
        if matchup is None:
            continue
        statut_brut = market.get("status")
        if statut_brut is not None and statut_brut != "open":
            continue
        periode = market.get("period") or 0
        if periodes is not None and periode not in periodes:
            continue
        par_alignment = _participants_par_alignment(matchup)
        prix_liste = market.get("prices") or []
        trois_issues = any(p.get("designation") == "draw" for p in prix_liste)
        ligue = matchup.get("league") or {}
        sport = ligue.get("sport") or {}
        nom_evenement = " - ".join(
            par_alignment.get(a) or a for a in ("home", "away")) \
            if par_alignment.get("home") and par_alignment.get("away") \
            else (matchup.get("participants") or [{}])[0].get("name") or ""
        limites = {l.get("type"): l.get("amount")
                   for l in market.get("limits") or [] if isinstance(l, dict)}
        for prix in prix_liste:
            cote = americain_en_decimal(prix.get("price"))
            if cote is None:
                continue
            selection = _selection(prix, market, par_alignment, par_id)
            if not selection:
                continue
            points = prix.get("points")
            releves.append(Releve(
                source="pinnacle",
                evenement_id=str(matchup["id"]),
                evenement=nom_evenement,
                marche=_nom_marche(market, trois_issues),
                selection=selection,
                cote=cote,
                debut_evenement=matchup.get("startTime"),
                ligne=(float(points) if isinstance(points, (int, float)) else None),
                statut="OPEN",
                modifie_le=None,   # pas d'horodatage source ; version dans extra
                releve_le=releve_le,
                extra={
                    "type": market.get("type"),
                    "period": periode,
                    "key": market.get("key"),
                    "isAlternate": bool(market.get("isAlternate")),
                    "version": market.get("version"),
                    "cutoffAt": market.get("cutoffAt"),
                    "maxRiskStake": limites.get("maxRiskStake"),
                    "designation": prix.get("designation"),
                    "prix_americain": prix.get("price"),
                    "side": market.get("side"),
                    "ligue_id": ligue.get("id"),
                    "ligue": ligue.get("name"),
                    "sport_id": sport.get("id"),
                    "sport": sport.get("name"),
                    "units": matchup.get("units"),
                    "isLive": bool(matchup.get("isLive")),
                    "special": (matchup.get("special") or {}).get("description"),
                },
            ))
    return releves


def parser_evenement(matchup_payload, markets_payload,
                     releve_le: str | None = None,
                     periodes: tuple[int, ...] | None = None) -> list[Releve]:
    """Parse le détail d'un événement (/matchups/{id} + related/straight)."""
    matchups = [matchup_payload] if isinstance(matchup_payload, dict) else []
    return parser_ligue(matchups, markets_payload, releve_le, periodes)


def collecter(ligue_id: int | str = 2036, ouvrir=None,
              periodes: tuple[int, ...] | None = None) -> list[Releve]:
    """Collecte une ligue (2 appels : matchups puis markets). Lève CollecteError si vide."""
    matchups = get_json(url_matchups_ligue(ligue_id),
                        delai_min_s=DELAI_ENTRE_APPELS_S, ouvrir=ouvrir)
    markets = get_json(url_markets_ligue(ligue_id),
                       delai_min_s=DELAI_ENTRE_APPELS_S, ouvrir=ouvrir)
    if not isinstance(matchups, list) or not isinstance(markets, list):
        raise CollecteError("réponse Pinnacle inattendue (listes JSON attendues)")
    releves = parser_ligue(matchups, markets, periodes=periodes)
    if not releves:
        raise CollecteError(
            f"Pinnacle : aucun relevé parsé pour la ligue {ligue_id} "
            "(réponse vide ou format changé)")
    return releves


def collecter_evenement(matchup_id: int | str, ouvrir=None,
                        periodes: tuple[int, ...] | None = None) -> list[Releve]:
    """Détail d'un événement (2 appels). Réservé aux événements suivis près du départ."""
    matchup = get_json(url_matchup(matchup_id),
                       delai_min_s=DELAI_ENTRE_APPELS_S, ouvrir=ouvrir)
    markets = get_json(url_markets_matchup(matchup_id),
                       delai_min_s=DELAI_ENTRE_APPELS_S, ouvrir=ouvrir)
    if not isinstance(matchup, dict) or not isinstance(markets, list):
        raise CollecteError("réponse Pinnacle inattendue (détail événement)")
    return parser_evenement(matchup, markets, periodes=periodes)


def collecter_multi(ligue_ids=None, ouvrir=None,
                    periodes: tuple[int, ...] | None = None) -> list[Releve]:
    """Collecte plusieurs ligues ; un échec de ligue n'arrête pas les autres.

    Déduplication sur (événement, key, sélection) : un même marché ne doit
    pas être journalisé deux fois dans le même passage.
    """
    ligue_ids = list(LIGUES_DEFAUT) if ligue_ids is None else list(ligue_ids)
    vus: set[tuple] = set()
    out: list[Releve] = []
    premiere_erreur: CollecteError | None = None
    for ligue_id in ligue_ids:
        try:
            releves = collecter(ligue_id, ouvrir=ouvrir, periodes=periodes)
        except CollecteError as e:
            premiere_erreur = premiere_erreur or e
            continue
        for r in releves:
            cle = (r.evenement_id, r.extra.get("key"), r.selection)
            if cle in vus:
                continue
            vus.add(cle)
            out.append(r)
    if not out and premiere_erreur is not None:
        raise premiere_erreur
    return out
