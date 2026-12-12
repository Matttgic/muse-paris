"""Adaptateur Kambi « offering v2018 » — l'API publique des front-ends Kambi.

Kambi fournit les cotes de nombreux opérateurs (dont PMU Play en France
depuis 2026). Les sites web des opérateurs lisent leurs cotes sur le CDN
public ``*.offering-api.kambicdn.com`` en GET JSON, sans authentification :
c'est exactement ce que fait cet adaptateur, à basse fréquence.

Points vérifiés le 2026-12-12 (voir docs/FOURNISSEURS_COTES.md) :
- ``odds`` = cote décimale × 1000 ; ``line`` = ligne × 1000.
- Chaque outcome porte ``changedDate`` (dernier changement côté source).
- Pas de WebSocket public : polling. Cadence conseillée 15–30 s ;
  cet adaptateur impose 20 s minimum entre deux appels au même hôte.
- La clôture se capture en pollant jusqu'au coup d'envoi : la dernière
  cote OPEN avant ``start`` est la clôture.

Le slug opérateur PMU n'est pas publié ; l'adaptateur est générique par
slug. Opérateurs vérifiés en réel : ``svenskaspel``, ``rsiusnj``.
"""
from __future__ import annotations

from .base import Releve, maintenant_iso
from .http import CollecteError, get_json

HOTE = "eu-offering-api.kambicdn.com"
HOTE_ALT = "eu1.offering-api.kambicdn.com"
DELAI_MIN_S = 20.0
DELAI_ENTRE_CHEMINS_S = 3.0

# Opérateurs connus (slug -> paramètres publics du front-end).
OPERATEURS = {
    "svenskaspel": {"hote": HOTE_ALT, "lang": "sv_SE", "market": "SE",
                    "client_id": "200", "channel_id": "1"},
    "rsiusnj": {"hote": HOTE, "lang": "en_US", "market": "US"},
    # PMU Play (Kambi Turnkey FR) : slug relevé le 2026-12-12 par
    # recoupement page publique pmu.fr / API (événement 1027973790,
    # cotes identiques). client_id/channel_id inutiles.
    "pmusportsfr": {"hote": HOTE_ALT, "lang": "fr_FR", "market": "FR"},
}


def url_liste(operateur: str, chemin: str = "football/all/all/all",
              attribut: str = "matches") -> str:
    """URL listView. ``chemin`` = sport/région/ligue/participants (termKeys Kambi)."""
    p = OPERATEURS.get(operateur, {"hote": HOTE, "lang": "fr_FR", "market": "FR"})
    params = [f"lang={p['lang']}", f"market={p['market']}",
              "useCombined=true", "useCombinedLive=true"]
    if p.get("client_id"):
        params.append(f"client_id={p['client_id']}")
    if p.get("channel_id"):
        params.append(f"channel_id={p['channel_id']}")
    return (f"https://{p['hote']}/offering/v2018/{operateur}/listView/"
            f"{chemin}/{attribut}.json?" + "&".join(params))


def url_evenement(operateur: str, event_id: int | str) -> str:
    """URL du détail complet des marchés d'un événement."""
    p = OPERATEURS.get(operateur, {"hote": HOTE, "lang": "fr_FR", "market": "FR"})
    return (f"https://{p['hote']}/offering/v2018/{operateur}/betoffer/event/"
            f"{event_id}.json?lang={p['lang']}&market={p['market']}")


def _marche_nom(offre: dict) -> str:
    crit = offre.get("criterion") or {}
    return crit.get("englishLabel") or crit.get("label") or "?"


def parser_liste(payload: dict, operateur: str, releve_le: str | None = None) -> list[Releve]:
    """Parse une réponse listView Kambi en relevés. Fonction pure, testable."""
    releve_le = releve_le or maintenant_iso()
    releves: list[Releve] = []
    for entree in payload.get("events") or []:
        ev = entree.get("event") or {}
        if not ev.get("id"):
            continue
        # Score live (listView uniquement) : c'est la seule source de
        # résultat Kambi — l'événement disparaît (404) après la fin,
        # donc le score final se capture pendant le match (voir
        # resultats.py). Vérifié le 2026-12-12 : liveData.score.
        live = entree.get("liveData") or {}
        score = live.get("score") or {}
        horloge = live.get("matchClock") or {}
        # Chemin de ligue (termKeys) : indispensable pour piloter la
        # couverture Pinnacle par ligue et mesurer le biais de
        # sélection par ligue (CRITIQUE.md §C4/§C21). Sans lui,
        # l'archive ne sait pas de quelle ligue vient un événement.
        chemin = "/".join(x.get("termKey", "?") for x in ev.get("path") or [])
        ligue = (ev.get("path") or [{}])[-1].get("englishName") \
            or (ev.get("path") or [{}])[-1].get("name")
        for offre in entree.get("betOffers") or []:
            marche = _marche_nom(offre)
            for oc in offre.get("outcomes") or []:
                odds = oc.get("odds")
                if not isinstance(odds, (int, float)) or odds <= 1000:
                    continue
                ligne = oc.get("line")
                releves.append(Releve(
                    source=f"kambi:{operateur}",
                    evenement_id=str(ev["id"]),
                    evenement=ev.get("englishName") or ev.get("name") or "",
                    marche=marche,
                    selection=oc.get("englishLabel") or oc.get("label") or "",
                    cote=odds / 1000.0,
                    debut_evenement=ev.get("start"),
                    ligne=(ligne / 1000.0 if isinstance(ligne, (int, float)) else None),
                    statut=oc.get("status") or "OPEN",
                    modifie_le=oc.get("changedDate"),
                    releve_le=releve_le,
                    extra={"betOfferId": offre.get("id"), "outcomeId": oc.get("id"),
                           "sport": ev.get("sport"), "type": oc.get("type"),
                           "chemin": chemin, "ligue": ligue,
                           "etat_evenement": ev.get("state"),
                           "score_dom": score.get("home"), "score_ext": score.get("away"),
                           "periode": horloge.get("periodId"),
                           "minute": horloge.get("minute")},
                ))
    return releves


def parser_evenement(payload: dict, operateur: str, releve_le: str | None = None) -> list[Releve]:
    """Parse une réponse betoffer/event (détail complet des marchés).

    Format réel : {"betOffers": [...], "events": [{...}]} — les offres
    sont à plat, l'événement est dans ``events[0]``. On reconstruit
    l'entrée au format listView pour réutiliser ``parser_liste``.
    """
    if isinstance(payload, dict) and "betOffers" in payload:
        evenements = payload.get("events") or []
        entree = {"event": evenements[0] if evenements else {},
                  "betOffers": payload["betOffers"]}
        payload = {"events": [entree]}
    return parser_liste(payload, operateur, releve_le)


def collecter_evenement(operateur: str, event_id: int | str,
                        ouvrir=None) -> list[Releve]:
    """Détail complet des marchés d'un événement (betoffer/event).

    Réservé aux événements appariés avec une référence : un appel par
    événement, 3 s entre appels d'un même cycle (la cadence des cycles
    est gérée par le planificateur). Le listView ne donne que les
    lignes principales ; le détail expose tous les marchés (totaux par
    ligne, handicaps, mi-temps…) nécessaires à la correspondance fine.
    """
    payload = get_json(url_evenement(operateur, event_id),
                       delai_min_s=DELAI_ENTRE_CHEMINS_S, ouvrir=ouvrir)
    if not isinstance(payload, dict):
        raise CollecteError("réponse Kambi inattendue (pas un objet JSON)")
    return parser_evenement(payload, operateur)


def collecter(operateur: str = "svenskaspel", chemin: str = "tennis/atp/all/all",
              ouvrir=None, delai_min_s: float = DELAI_MIN_S) -> list[Releve]:
    """Récupère une liste Kambi en réel. Lève CollecteError si échec."""
    payload = get_json(url_liste(operateur, chemin), delai_min_s=delai_min_s,
                       ouvrir=ouvrir)
    if not isinstance(payload, dict):
        raise CollecteError("réponse Kambi inattendue (pas un objet JSON)")
    return parser_liste(payload, operateur)


# Couverture multi-ligues : un chemin « all » par sport ramène toutes les
# ligues proposées par l'opérateur (vérifié le 2026-12-12 sur pmusportsfr :
# football 141 événements / ~40 ligues, basket 55, hockey 55, hand 17).
# La cadence entre requêtes d'un même cycle reste polie (3 s) ; la cadence
# des cycles (20-60 s) est gérée par le planificateur, pas ici.
CHEMINS_MULTI = [
    "football/all/all/all",
    "basketball/all/all/all",
    "ice_hockey/all/all/all",
    "tennis/all/all/all",
    "handball/all/all/all",
]

def collecter_multi(operateur: str = "pmusportsfr", chemins: list[str] | None = None,
                    ouvrir=None) -> list[Releve]:
    """Collecte plusieurs chemins listView et déduplique les relevés.

    Un chemin en échec n'empêche pas les autres ; si tous échouent, la
    première erreur est relevée. Déduplication sur
    (événement, offre, issue) : un même match peut apparaître dans
    plusieurs chemins.
    """
    chemins = chemins or CHEMINS_MULTI
    vus: set[tuple] = set()
    out: list[Releve] = []
    premiere_erreur: CollecteError | None = None
    for chemin in chemins:
        try:
            releves = collecter(operateur, chemin, ouvrir=ouvrir,
                                delai_min_s=DELAI_ENTRE_CHEMINS_S)
        except CollecteError as e:
            premiere_erreur = premiere_erreur or e
            continue
        for r in releves:
            cle = (r.evenement_id, r.extra.get("betOfferId"), r.extra.get("outcomeId"))
            if cle in vus:
                continue
            vus.add(cle)
            out.append(r)
    if not out and premiere_erreur is not None:
        raise premiere_erreur
    return out
