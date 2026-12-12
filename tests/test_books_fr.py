"""Adaptateurs books FR (Winamax, Betclic, Unibet) — fixtures réelles.

Fixtures capturées en réel le 2026-12-12 (voir docs/FOURNISSEURS_COTES.md) :
- Winamax : états d'entités socket.io (tournoi Premier League, match
  Arsenal–Bournemouth) réduits aux marchés testés.
- Betclic : trames gRPC-web brutes (liste football, détail Brest–Troyes
  catégorie résultat).
- Unibet : EventsDetail SSR élagué (Brest–Troyes) et items live topmarket.
"""
import json
from pathlib import Path

import pytest

from muse_paris.collecte import betclic, unibet, winamax
from muse_paris.collecte.http import CollecteError

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture_binaire(nom: str) -> bytes:
    """Fixtures protobuf stockées en base64 texte (dépôt 100 % texte)."""
    import base64
    return base64.b64decode((FIXTURES / nom).read_text())
RELEVE_LE = "2026-12-12T19:30:00+00:00"


def _charger(nom):
    return json.loads((FIXTURES / nom).read_text(encoding="utf-8"))


# ------------------------------------------------------------------ Winamax

def test_winamax_tournoi_parse_1x2():
    releves = winamax.parser_etat(_charger("winamax_tournoi.json"), releve_le=RELEVE_LE)
    assert len(releves) == 6
    arsenal = {r.selection: r.cote for r in releves if r.evenement == "Arsenal - Bournemouth"}
    assert arsenal == {"Arsenal": 1.54, "Draw": 3.95, "Bournemouth": 4.8}
    assert all(r.marche == "Full Time" and r.source == "winamax" for r in releves)
    assert all(r.modifie_le is None for r in releves)


def test_winamax_match_parse_total_et_handicap():
    releves = winamax.parser_etat(_charger("winamax_match.json"), releve_le=RELEVE_LE)
    total = {r.selection: r.cote for r in releves if r.marche == "Total"}
    assert total == {"Over": 1.62, "Under": 1.84}
    assert all(r.ligne == 2.5 for r in releves if r.marche == "Total")
    spread = {r.selection: (r.cote, r.ligne) for r in releves if r.marche == "Spread"}
    assert spread == {"Arsenal -1.5": (2.25, -1.5), "Bournemouth +1.5": (1.38, -1.5)}
    assert releves[0].debut_evenement == "2026-12-13T14:00:00+00:00"
    assert releves[0].evenement_id == "72221476"


def test_winamax_fusion_delta_partiel_ne_perd_pas_les_champs():
    etat = {}
    winamax._fusionner(etat, {"outcomes": {"7": {"label": "Arsenal", "code": "1"}}})
    winamax._fusionner(etat, {"outcomes": {"7": {"hotUsers": 348}}})
    assert etat["outcomes"]["7"] == {"label": "Arsenal", "code": "1", "hotUsers": 348}


def test_winamax_payload_vide_ne_casse_pas():
    assert winamax.parser_etat({}) == []
    assert winamax.parser_etat({"matches": {"1": {}}, "bets": {"2": {}}}) == []


def test_winamax_session_erreur_http_devient_collecte_error():
    import urllib.error

    def ouvrir_qui_echoue(*a, **k):
        raise urllib.error.HTTPError("https://x", 403, "interdit", None, None)

    with pytest.raises(CollecteError):
        winamax._Session(ouvrir=ouvrir_qui_echoue).ouvrir()


# ------------------------------------------------------------------ Betclic

def test_betclic_liste_parse_matchs():
    matchs = betclic.parser_liste(_fixture_binaire("betclic_liste.b64"))
    assert len(matchs) == 40
    brest = next(m for m in matchs if m["nom"] == "Brest - Troyes")
    assert brest["id"] == 1294287414251520
    assert brest["competition_id"] == 4
    assert brest["equipes"] == ["Brest", "Troyes"]
    assert brest["date"] == "2026-12-12T19:45:00.0000000Z"


def test_betclic_detail_parse_1x2_et_double_chance():
    releves = betclic.parser_detail(_fixture_binaire("betclic_detail.b64"),
                                    releve_le=RELEVE_LE)
    ft = {r.selection: r.cote for r in releves if r.marche == "Full Time"}
    assert ft == {"Brest": 1.82, "Draw": 3.65, "Troyes": 3.88}
    dc = {r.selection: r.cote for r in releves if r.marche == "Double chance (t. rég)"}
    assert dc == {"Brest ou Nul": 1.21, "Brest ou Troyes": 1.2, "Nul ou Troyes": 1.82}
    assert all(r.source == "betclic" and r.evenement_id == "1294287414251520"
               for r in releves)
    # Le marché « Extra gains » ne doit pas être confondu avec le 1X2.
    assert not any(r.marche == "Match Odds" for r in releves)


def test_betclic_ligne_depuis_nom_de_selection():
    assert betclic._ligne_et_selection("Nombre total de buts (t. rég)", "+ de 2,5") == (2.5, "Over")
    assert betclic._ligne_et_selection("Nombre total de buts (t. rég)", "- de 2,5") == (2.5, "Under")
    assert betclic._ligne_et_selection("Résultat du match (t. rég)", "Nul") == (None, "Draw")


def test_betclic_protobuf_aller_retour():
    payload = (betclic._champ_chaine(1, "football") + betclic._champ_varint(5, 40))
    champs = betclic.decoder_protobuf(payload)
    assert champs[1][0] == b"football"
    assert champs[5][0] == 40
    assert betclic.parser_liste(b"") == []
    assert betclic.parser_detail(b"\x00\x00") == []


def test_betclic_erreur_http_devient_collecte_error():
    import urllib.error

    def ouvrir_qui_echoue(*a, **k):
        raise urllib.error.HTTPError("https://x", 429, "trop", None, None)

    with pytest.raises(CollecteError):
        betclic._post_grpc("GetMatchWithNotification", b"", ouvrir=ouvrir_qui_echoue)


# ------------------------------------------------------------------ Unibet

def test_unibet_evenement_parse_1x2_total_handicap():
    releves = unibet.parser_evenement_json(_charger("unibet_evenement.json"),
                                           releve_le=RELEVE_LE)
    ft = {r.selection: r.cote for r in releves if r.marche == "Full Time"}
    assert ft == {"Brest": 1.74, "Draw": 3.6, "Troyes": 3.9}
    assert all(r.ligne is None for r in releves if r.marche == "Full Time")
    total = {r.selection: r.cote for r in releves
             if r.marche == "Total" and r.ligne == 2.5}
    assert total == {"Over": 1.62, "Under": 1.9}
    hcp = {r.selection: (r.cote, r.ligne) for r in releves if r.marche == "Spread"}
    assert hcp["Brest [-1]"] == (2.85, -1.0)
    assert hcp["Troyes [+1]"] == (1.9, 1.0)
    assert releves[0].evenement_id == "3402798"
    assert releves[0].debut_evenement == "2026-12-12T19:45:00.000Z"
    assert all(r.source == "unibet" for r in releves)


def test_unibet_live_parse_items_chainés():
    releves = unibet.parser_live(_charger("unibet_live.json"), releve_le=RELEVE_LE)
    assert len(releves) == 65
    assert all(r.evenement == "Mushuc Runa - Dep.Cuenca" for r in releves)
    assert all(r.evenement_id == "3406216" for r in releves)
    assert releves[0].debut_evenement == "2026-12-11T20:30:00Z"
    assert releves[0].extra["live"] is True


def test_unibet_extraction_ssr_et_chemins():
    html = ('<script type="application/json">{"EventsDetail": {"events": []}}</script>'
            '<a href="/paris-football/france/ligue-1-mcdonalds/3402798/brest-vs-troyes">x</a>'
            '<a href="/paris-football/france/ligue-1-mcdonalds/3402798/brest-vs-troyes">y</a>')
    assert unibet.extraire_json_ssr(html) == {"EventsDetail": {"events": []}}
    assert unibet.extraire_chemins_evenements(html) == [
        "/paris-football/france/ligue-1-mcdonalds/3402798/brest-vs-troyes"]
    assert unibet.parser_page_evenement("<html>sans json</html>") == []


def test_unibet_prix_francais():
    assert unibet._prix("1,74") == 1.74
    assert unibet._prix("0,95") is None
    assert unibet._prix("abc") is None
    assert unibet._prix(2.5) == 2.5


def test_unibet_erreur_http_devient_collecte_error():
    import urllib.error

    def ouvrir_qui_echoue(*a, **k):
        raise urllib.error.HTTPError("https://x", 403, "datadome", None, None)

    with pytest.raises(CollecteError):
        unibet._get_html("https://www.unibet.fr/x", ouvrir=ouvrir_qui_echoue,
                         horloge=lambda: 0.0, pause=lambda s: None)
