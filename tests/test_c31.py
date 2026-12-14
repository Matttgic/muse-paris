"""§C31 : résultats S3 (budget PMU dédié) et clôtures turf."""
import json
from dataclasses import asdict
from datetime import datetime, timezone

from muse_paris.collecte.base import Releve
from muse_paris.cycle import capturer_clotures
from muse_paris.journal import Detection, Journal
from muse_paris.resultats import passage_resultats

MAINTENANT = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)


def _det_s3():
    return Detection(strategie="S3", evenement="pmu:13122026-R1C7",
                     marche="turf:simple_gagnant", selection="cheval:5",
                     cote_prise=6.0, p_reference=0.2, prise=True,
                     mise_paper=10.0, phase="officiel",
                     debut_evenement="2026-12-13T13:50:00+00:00",
                     detecte_le="2026-12-13T13:47:22+00:00")


def _det_sport(i):
    return Detection(strategie="S1", evenement=f"kambi:ev{i}",
                     marche="1x2:Full Time", selection="1",
                     cote_prise=2.0, p_reference=0.5, prise=True,
                     mise_paper=10.0, phase="officiel",
                     debut_evenement="2026-12-13T15:00:00+00:00",
                     detecte_le="2026-12-13T10:00:00+00:00",
                     evenement_reference=f"ref{i}")


def test_pmu_prioritaire_malgre_file_sportive(tmp_path, monkeypatch):
    journal = tmp_path / "journal.jsonl"
    j = Journal(journal)
    # 20 événements sportifs irrésolus AVANT la course dans le journal
    j.ajouter_lot([_det_sport(i) for i in range(20)] + [_det_s3()])

    appels_pmu = []
    def fausse_course(jour, r, c, ouvrir=None):
        appels_pmu.append((r, c))
        return {"arrivee": {5: 1, 3: 2}, "definitifs": []}
    import muse_paris.resultats as res_mod
    monkeypatch.setattr(res_mod.pmu, "collecter_resultat_course", fausse_course)
    monkeypatch.setattr(res_mod, "collecter_resolution_polymarket",
                        lambda ref, ouvrir=None: None)

    resume = passage_resultats(journal, tmp_path / "releves.jsonl",
                               max_appels=8, max_appels_pmu=8,
                               maintenant=MAINTENANT, archive_releves=[])
    assert appels_pmu == [(1, 7)]
    dets = Journal(journal).lire()
    s3 = [d for d in dets if d.strategie == "S3"][0]
    assert s3.resultat == "gagne"
    assert resume["appels_pmu"] == 1


def test_cloture_s3_capturee():
    d = _det_s3()
    rels = [Releve(source="pmu", evenement_id="13122026-R1C7",
                   evenement="PRIX X", marche="turf:simple_gagnant",
                   selection=f"cheval:{i}", cote=2.0 + i,
                   releve_le="2026-12-13T13:48:00+00:00",
                   debut_evenement="2026-12-13T13:50:00+00:00")
            for i in (3, 5, 8)]
    n = capturer_clotures([d], rels, maintenant=MAINTENANT)
    assert n == 1
    assert d.cotes_cloture and d.cotes_cloture[d.indice_cloture] == 7.0
