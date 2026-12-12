"""Adaptateur Pinnacle guest (prototype) — fixtures capturées en réel le 2026-12-12.

- pinnacle_ligue1.json : Brest–Troyes (France - Ligue 1, ligue 2036) +
  un spécial « 3-Way Handicap » ; marchés réduits (moneyline p0/p1,
  spread principal + alternatif, total principal + alternatif,
  team_total, marché du spécial en prix participantId).
- pinnacle_tennis.json : un match ATP Challenger (unités Sets) + son
  marché lié Games (parentId), écarté par défaut.
"""
import copy
import json
from pathlib import Path

import pytest

from muse_paris.collecte import pinnacle
from muse_paris.collecte.http import CollecteError

FIXTURES = Path(__file__).parent / "fixtures"
RELEVE_LE = "2026-12-12T18:44:00+00:00"


def _charger(nom):
    return json.loads((FIXTURES / nom).read_text(encoding="utf-8"))


def _parser_l1(**kw):
    fx = _charger("pinnacle_ligue1.json")
    return pinnacle.parser_ligue(fx["matchups"], fx["markets"],
                                 releve_le=RELEVE_LE, **kw)


def test_conversion_americain_decimal():
    assert pinnacle.americain_en_decimal(-124) == pytest.approx(1 + 100 / 124, abs=1e-4)
    assert pinnacle.americain_en_decimal(353) == 4.53
    assert pinnacle.americain_en_decimal(100) == 2.0
    assert pinnacle.americain_en_decimal(-100) == 2.0
    assert pinnacle.americain_en_decimal(0) is None
    assert pinnacle.americain_en_decimal(-50) is None
    assert pinnacle.americain_en_decimal("abc") is None


def test_ligue1_moneyline_1x2_et_conversion():
    releves = _parser_l1(periodes=(0,))
    ft = [r for r in releves if r.marche == "Full Time"]
    assert len(ft) == 3
    cotes = {r.selection: r.cote for r in ft}
    assert cotes["Brest"] == pytest.approx(1 + 100 / 124, abs=1e-4)
    assert cotes["Troyes"] == 4.53
    assert cotes["Draw"] == 3.96
    assert all(r.source == "pinnacle" for r in releves)
    assert all(r.evenement == "Brest - Troyes" for r in releves)
    assert all(r.debut_evenement == "2026-12-12T19:45:00Z" for r in releves)
    assert all(r.modifie_le is None for r in releves)   # pas d'horodatage source
    brest = next(r for r in ft if r.selection == "Brest")
    assert brest.extra["prix_americain"] == -124
    assert brest.extra["maxRiskStake"] == 10000
    assert brest.extra["ligue"] == "France - Ligue 1"
    assert brest.extra["version"] == 3836394589


def test_ligue1_spread_total_team_total_lignes():
    releves = _parser_l1(periodes=(0,))
    spread = [r for r in releves if r.marche == "Spread"]
    assert {(r.selection, r.ligne) for r in spread} == {
        ("Brest", -0.75), ("Troyes", 0.75), ("Brest", -1.75), ("Troyes", 1.75)}
    principaux = [r for r in spread if not r.extra["isAlternate"]]
    assert len(principaux) == 2
    total = [r for r in releves if r.marche == "Total"]
    assert {(r.selection, r.ligne) for r in total} == {
        ("Over", 2.75), ("Under", 2.75), ("Over", 1.75), ("Under", 1.75)}
    tt = [r for r in releves if r.marche == "Team Total"]
    assert {(r.selection, r.ligne, r.extra["side"]) for r in tt} == {
        ("Over", 1.5, "home"), ("Under", 1.5, "home")}


def test_periodes_libellees_et_filtrables():
    releves = _parser_l1()
    p1 = [r for r in releves if r.extra["period"] == 1]
    assert len(p1) == 3 and all(r.marche == "Full Time - period 1" for r in p1)
    assert _parser_l1(periodes=(0,)) != releves
    assert all(r.extra["period"] == 0 for r in _parser_l1(periodes=(0,)))


def test_special_ecarte_par_defaut_inclus_sur_demande():
    assert all(r.evenement_id == "1641374522" for r in _parser_l1())
    avec = _parser_l1(inclure_speciaux=True)
    speciaux = [r for r in avec if r.evenement_id == "1641820448"]
    assert len(speciaux) == 3
    assert {r.selection for r in speciaux} == {
        "Rennes (-2)", "Draw - (Rennes -2)", "Monaco (+2)"}
    assert all(r.extra["special"] == "3-Way Handicap Rennes -2" for r in speciaux)


def test_marche_ferme_ecarte_et_payload_vide():
    fx = _charger("pinnacle_ligue1.json")
    markets = copy.deepcopy(fx["markets"])
    markets[0]["status"] = "closed"
    releves = pinnacle.parser_ligue(fx["matchups"], markets, releve_le=RELEVE_LE)
    assert not [r for r in releves if r.marche == "Full Time"]
    assert pinnacle.parser_ligue([], []) == []
    assert pinnacle.parser_ligue(None, None) == []


def test_tennis_moneyline_2_issues_et_games_ecarte():
    fx = _charger("pinnacle_tennis.json")
    releves = pinnacle.parser_ligue(fx["matchups"], fx["markets"], releve_le=RELEVE_LE)
    assert all(r.evenement_id == "1642100527" for r in releves)  # Games (parentId) écarté
    mo = [r for r in releves if r.marche == "Match Odds"]
    assert {r.selection: r.cote for r in mo} == {
        "Lucas Andrade Da Silva": pytest.approx(1 + 100 / 155, abs=1e-4),
        "Luciano Emanuel Ambrogi": 2.35}
    assert all(r.extra["units"] == "Sets" for r in releves)
    total = [r for r in releves if r.marche == "Total"]
    assert {(r.selection, r.ligne) for r in total} == {("Over", 2.5), ("Under", 2.5)}


def test_urls_guest_sans_cle():
    assert pinnacle.url_markets_ligue(2036) == \
        "https://guest.api.arcadia.pinnacle.com/0.1/leagues/2036/markets/straight"
    assert "key" not in pinnacle.url_matchups_ligue(2036).lower()


def test_collecter_ligue_vide_leve_collecte_error():
    class Reponse:
        def __init__(self, corps): self._corps = corps
        def read(self): return self._corps
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def ouvrir_vide(req, timeout=None):
        return Reponse(b"[]")

    with pytest.raises(CollecteError):
        pinnacle.collecter(2036, ouvrir=ouvrir_vide)
