"""Robustesse de la collecte : reprise, budgets, parallélisme (§C26)."""
import time

import pytest

from muse_paris.collecte.http import CollecteError
from muse_paris.cycle import _avec_garde, _collecter_parallele


def test_reprise_apres_echec_transitoire():
    appels = {"n": 0}

    def flaky():
        appels["n"] += 1
        if appels["n"] == 1:
            raise CollecteError("connexion coupée")
        return ["ok"]

    assert _avec_garde("test", flaky, pause=lambda s: None) == ["ok"]
    assert appels["n"] == 2


def test_echec_persistant_leve_collecte_error():
    def toujours_ko():
        raise CollecteError("panne")

    with pytest.raises(CollecteError, match="panne"):
        _avec_garde("test", toujours_ko, pause=lambda s: None)


def test_budget_depasse_ne_bloque_pas():
    def lent():
        time.sleep(5)
        return ["trop tard"]

    debut = time.monotonic()
    with pytest.raises(CollecteError, match="budget"):
        _avec_garde("test", lent, budget_s=0.2, tentatives=1)
    assert time.monotonic() - debut < 3


def test_parallele_isole_les_pannes():
    def ko():
        raise CollecteError("source morte")

    def ok():
        return [1, 2]

    res = _collecter_parallele({"morte": ko, "vivante": ok})
    assert isinstance(res["morte"], CollecteError)
    assert res["vivante"] == [1, 2]


def test_parallele_exception_inattendue_devient_collecte_error():
    def bug():
        raise ValueError("bug de parsing")

    res = _collecter_parallele({"buggee": bug})
    assert isinstance(res["buggee"], CollecteError)
    assert "ValueError" in str(res["buggee"])


def test_compactage_archive(tmp_path):
    from datetime import datetime, timedelta, timezone
    import json as _json

    from muse_paris.collecte.base import compacter_archive

    arch = tmp_path / "releves.jsonl"
    recent = datetime.now(timezone.utc).isoformat(timespec="seconds")
    vieux = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat(
        timespec="seconds")
    lignes = [
        _json.dumps({"releve_le": recent, "cote": 2.0}),
        _json.dumps({"releve_le": vieux, "cote": 3.0}),
        "ligne corrompue {{{",
        _json.dumps({"releve_le": recent, "cote": 1.5}),
    ]
    arch.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    stats = compacter_archive(arch, jours=21)
    assert stats["avant"] == 4
    assert stats["apres"] == 2
    contenu = arch.read_text(encoding="utf-8")
    assert "corrompue" not in contenu
    assert contenu.count("releve_le") == 2


# ---------- §C28 : observabilité des durées, compactage persistant ----------

def test_lanceur_journalise_durees_et_compactage_une_fois(tmp_path):
    """Les durées par source/phase atteignent le journal du lanceur, et
    le compactage ne repart pas après un redémarrage le même jour."""
    from muse_paris import lanceur

    archive = tmp_path / "releves.jsonl"
    archive.write_text(
        '{"releve_le": "2999-01-01T00:00:00+00:00"}\n', encoding="utf-8")
    journal = tmp_path / "journal.jsonl"

    def faux_passage(arch, journ, phase="test"):
        return {"releves": {}, "detections": 0, "prises": 0, "erreurs": {},
                "durees_sources": {"kambi": 12.5},
                "durees_phases": {"books": 30.0},
                "ligues_pinnacle": 48}

    lignes = []
    lanceur.boucle(intervalle_min=0.001, max_passages=1,
                   archive=str(archive), journal=str(journal),
                   fonction_passage=faux_passage, dormir=lambda s: None,
                   journaliser=lignes.append,
                   chemin_sante=tmp_path / "sante.json",
                   dossier_sauvegardes=tmp_path / "sauv")
    assert lignes[0]["durees_sources"] == {"kambi": 12.5}
    assert lignes[0]["durees_phases"] == {"books": 30.0}
    assert lignes[0]["ligues_pinnacle"] == 48
    assert "compactage" in lignes[0]

    # Redémarrage simulé le même jour : pas de second compactage.
    lignes2 = []
    lanceur.boucle(intervalle_min=0.001, max_passages=1,
                   archive=str(archive), journal=str(journal),
                   fonction_passage=faux_passage, dormir=lambda s: None,
                   journaliser=lignes2.append,
                   chemin_sante=tmp_path / "sante.json",
                   dossier_sauvegardes=tmp_path / "sauv")
    assert "compactage" not in lignes2[0]


def test_lanceur_alerte_cadence_depassee(tmp_path):
    """Un passage plus long que l'intervalle déclenche alerte_duree."""
    import time as _time

    from muse_paris import lanceur

    def passage_lent(arch, journ, phase="test"):
        _time.sleep(0.2)
        return {"releves": {}, "detections": 0, "prises": 0, "erreurs": {}}

    lignes = []
    lanceur.boucle(intervalle_min=0.001, max_passages=1,
                   archive=str(tmp_path / "releves.jsonl"),
                   journal=str(tmp_path / "journal.jsonl"),
                   fonction_passage=passage_lent, dormir=lambda s: None,
                   journaliser=lignes.append,
                   chemin_sante=tmp_path / "sante.json",
                   dossier_sauvegardes=tmp_path / "sauv")
    assert "alerte_duree" in lignes[0]
