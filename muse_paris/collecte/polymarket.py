"""Adaptateur Polymarket — référence sharp publique, sans clé.

Polymarket expose ses marchés en lecture publique, sans authentification
(documentation officielle : « public market data is available without
credentials ») :
- Gamma API (``gamma-api.polymarket.com``) : événements et marchés sport,
  prix des outcomes.
- CLOB API (``clob.polymarket.com``) : carnets d'ordres et prix.
- WebSocket marché public (``wss://ws-subscriptions-clob.polymarket.com/ws/market``)
  pour le temps réel — non utilisé ici (polling REST suffit au pré-match).

Rôle dans le projet : référence de probabilité « marché » indépendante
des bookmakers, utile pour S1/S4 quand un marché Polymarket couvre le
même événement (sports US surtout, football en croissance). Limite
honnête : liquidité très variable ; un prix Polymarket sans profondeur
ne vaut pas une clôture Pinnacle. On journalise donc aussi la liquidité.

Cote décimale équivalente : 1 / prix (le prix est une probabilité).
"""
from __future__ import annotations

import json

from .base import Releve, maintenant_iso
from .http import CollecteError, get_json

GAMMA = "https://gamma-api.polymarket.com"
DELAI_MIN_S = 5.0


def _json_texte(valeur):
    """Gamma renvoie outcomes/prices en JSON-encodé-dans-une-chaîne."""
    if isinstance(valeur, str):
        try:
            return json.loads(valeur)
        except json.JSONDecodeError:
            return []
    return valeur or []


def parser_evenements(payload, releve_le: str | None = None) -> list[Releve]:
    """Parse une réponse Gamma /events en relevés. Fonction pure."""
    releve_le = releve_le or maintenant_iso()
    releves: list[Releve] = []
    evenements = payload if isinstance(payload, list) else (payload or {}).get("events") or []
    for ev in evenements:
        titre = ev.get("title") or ""
        for m in ev.get("markets") or []:
            if m.get("closed") or not m.get("active", True):
                continue
            outcomes = _json_texte(m.get("outcomes"))
            prix = _json_texte(m.get("outcomePrices"))
            if len(outcomes) != len(prix) or len(outcomes) < 2:
                continue
            for nom, p in zip(outcomes, prix):
                try:
                    p = float(p)
                except (TypeError, ValueError):
                    continue
                if not 0.01 < p < 0.99:
                    continue
                releves.append(Releve(
                    source="polymarket",
                    evenement_id=str(ev.get("id") or m.get("id") or ""),
                    evenement=titre,
                    marche=m.get("question") or m.get("groupItemTitle") or "marché",
                    selection=str(nom),
                    cote=round(1.0 / p, 4),
                    debut_evenement=ev.get("startDate") or m.get("startDate"),
                    statut="OPEN",
                    modifie_le=m.get("updatedAt"),
                    releve_le=releve_le,
                    extra={"prix": p, "liquidite": m.get("liquidityNum") or m.get("liquidity"),
                           "volume24h": m.get("volume24hr"), "slug": m.get("slug"),
                           "fin": m.get("endDate")},
                ))
    return releves


def collecter(tag_slug: str = "sports", limite: int = 20, ouvrir=None,
              pages: int = 1) -> list[Releve]:
    """Récupère les événements sportifs ouverts les plus actifs (Gamma).

    Gamma refuse limit > 50 (HTTP 406, vérifié le 2026-12-12) : on
    pagine par ``offset`` quand on veut plus d'événements.
    """
    limite = min(limite, 50)
    releves: list[Releve] = []
    for page in range(pages):
        url = (f"{GAMMA}/events?tag_slug={tag_slug}&closed=false&active=true"
               f"&limit={limite}&offset={page * limite}"
               f"&order=volume24hr&ascending=false")
        payload = get_json(url, delai_min_s=DELAI_MIN_S, ouvrir=ouvrir)
        releves += parser_evenements(payload)
    if not releves:
        raise CollecteError("Polymarket : aucun marché parsé (réponse vide ou format changé)")
    return releves
