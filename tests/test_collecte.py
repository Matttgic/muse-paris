"""Parseurs de collecte (fixtures au format réel des sources).

- Kambi : fixture capturée en réel le 2026-12-12 (Svenska Spel tennis,
  réduite à 1 événement / 2 marchés).
- Polymarket : fixture construite au format Gamma documenté
  (outcomes/outcomePrices en JSON-dans-une-chaîne) ; la collecte réelle
  est vérifiée séparément par l'exécution du module, pas en CI.
"""
import json
from pathlib import Path

import pytest

from muse_paris.collecte import kambi, polymarket
from muse_paris.collecte.base import ecrire_releves
from muse_paris.collecte.http import CollecteError, get_json

FIXTURES = Path(__file__).parent / "fixtures"


def _charger(nom):
    return json.loads((FIXTURES / nom).read_text(encoding="utf-8"))


def test_kambi_parse_cotes_lignes_et_changed_date():
    releves = kambi.parser_liste(_charger("kambi_liste_tennis.json"), "svenskaspel",
                                 releve_le="2026-12-12T18:00:00+00:00")
    assert len(releves) == 4
    match = [r for r in releves if r.marche == "Match Odds"]
    assert {r.selection: r.cote for r in match} == {
        "Rei Sakamoto": 2.90, "Martin Landaluce": 1.41}
    total = [r for r in releves if r.marche == "Total Games"]
    assert all(r.ligne == 23.5 for r in total)
    assert all(r.modifie_le == "2026-12-12T15:44:13Z" for r in releves)
    assert all(r.source == "kambi:svenskaspel" for r in releves)
    assert match[0].debut_evenement == "2026-12-12T18:00:00Z"


def test_kambi_url_contient_operateur_et_params():
    url = kambi.url_liste("svenskaspel", "tennis/atp/all/all")
    assert "/offering/v2018/svenskaspel/listView/tennis/atp/all/all/matches.json" in url
    assert "client_id=200" in url and "market=SE" in url


def test_kambi_payload_vide_ne_casse_pas():
    assert kambi.parser_liste({}, "x") == []
    assert kambi.parser_liste({"events": [{"event": {}}]}, "x") == []


def test_polymarket_parse_prix_en_cotes():
    releves = polymarket.parser_evenements(_charger("polymarket_events.json"))
    assert len(releves) == 2                      # le marché fermé est écarté
    oui = next(r for r in releves if r.selection == "Yes")
    assert oui.cote == pytest.approx(1 / 0.62, abs=1e-3)
    assert oui.extra["liquidite"] == 125000.5
    assert oui.source == "polymarket"


def test_ecriture_archive_jsonl(tmp_path):
    releves = kambi.parser_liste(_charger("kambi_liste_tennis.json"), "svenskaspel")
    chemin = tmp_path / "releves.jsonl"
    assert ecrire_releves(releves, chemin) == 4
    lignes = chemin.read_text(encoding="utf-8").splitlines()
    assert len(lignes) == 4
    assert json.loads(lignes[0])["cote"] == 2.90


def test_get_json_erreur_reseau_devient_collecte_error():
    def ouvrir_qui_echoue(*a, **k):
        raise OSError("réseau coupé")
    with pytest.raises(CollecteError):
        get_json("https://example.invalid/x.json", ouvrir=ouvrir_qui_echoue,
                 horloge=lambda: 0.0, pause=lambda s: None)


def test_pmu_participants_ignore_non_partants_et_sans_rapport():
    from muse_paris.collecte import pmu
    releves = pmu.parser_participants(_charger("pmu_participants.json"), None, 1, 1)
    assert [r.selection for r in releves] == ["cheval:1", "cheval:2"]
    assert releves[0].cote == 8.2
    assert releves[0].extra["rapport_reference"] == 9.1
    assert releves[0].marche == "turf:simple_gagnant"


def test_pmu_citations_reconstruit_rapport_et_masse():
    from muse_paris.collecte import pmu
    releves = pmu.parser_citations(_charger("pmu_citations.json"), None, 1, 1)
    assert len(releves) == 3
    masse = 398400 + 1500000 + 1369100
    assert releves[0].extra["masse_centimes"] == masse
    assert releves[0].cote == pytest.approx(masse / 398400, abs=1e-3)
    assert releves[0].extra["ratio_pct"] == 12.19


def test_pmu_rapports_definitifs_centimes():
    from muse_paris.collecte import pmu
    payload = [{"typePari": "SIMPLE_GAGNANT",
                "rapports": [{"combinaison": "1", "libelle": "CHEVAL UN",
                              "dividendePourUnEuro": 720, "nombreGagnants": 3984.0}]}]
    releves = pmu.parser_rapports_definitifs(payload, None, 1, 1)
    assert len(releves) == 1 and releves[0].cote == 7.20
    assert releves[0].statut == "DEFINITIF"


def test_collecter_multi_dedoublonne_et_tolere_un_chemin_en_echec(monkeypatch):
    from muse_paris.collecte import kambi
    from muse_paris.collecte.base import Releve
    from muse_paris.collecte.http import CollecteError

    def faux(operateur, chemin, ouvrir=None, delai_min_s=0):
        if chemin == "tennis/all/all/all":
            raise CollecteError("boom")
        return [Releve(source="kambi:x", evenement_id="1", evenement="A-B",
                       marche="Full Time", selection="1", cote=2.0,
                       extra={"betOfferId": 7, "outcomeId": 8})]

    monkeypatch.setattr(kambi, "collecter", faux)
    out = kambi.collecter_multi("pmusportsfr",
                                ["football/all/all/all", "tennis/all/all/all",
                                 "basketball/all/all/all"])
    assert len(out) == 1 and out[0].cote == 2.0
