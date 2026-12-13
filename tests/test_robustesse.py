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
