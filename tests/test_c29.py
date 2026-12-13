"""§C29 : durées par source réelles et corrélation intra-événement.

Régressions du 2026-12-13 :
- ``_collecter_parallele`` calculait les durées après la fin du bloc
  parallèle : toutes les sources héritaient de la durée du bloc.
- Le rapport comptait les prises S3 sans dire qu'elles se
  concentraient sur quelques courses (n effectif << n affiché).
"""
import time

import importlib.util
from pathlib import Path

from muse_paris.cycle import _collecter_parallele
from muse_paris.journal import Detection
from muse_paris.rapport import analyser, rendre_markdown


def _charger_generer_page():
    chemin = Path(__file__).resolve().parent.parent / "scripts" / "generer_page.py"
    spec = importlib.util.spec_from_file_location("generer_page", chemin)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_durees_par_source_pas_copie_du_bloc():
    def lente():
        time.sleep(0.30)
        return []

    def rapide():
        time.sleep(0.01)
        return []

    resultats = _collecter_parallele({"lente": lente, "rapide": rapide})
    durees = resultats["__durees__"]
    assert durees["lente"] >= 0.25
    # La rapide ne doit pas hériter de la durée du bloc parallèle.
    assert durees["rapide"] < 0.15
    assert durees["rapide"] < durees["lente"]


def _prise_s3(course: str, cheval: int) -> Detection:
    return Detection(
        strategie="S3", evenement=f"pmu:{course}", marche="simple_gagnant",
        selection=f"cheval:{cheval}", cote_prise=5.0, p_reference=0.25,
        detecte_le="2026-12-13T15:56:00+00:00", prise=True,
        mise_paper=1.0, reference_source="modele_turf", phase="officiel")


def test_rapport_signale_les_courses_distinctes():
    dets = ([_prise_s3("13122026-R1C7", i) for i in range(1, 7)]
            + [_prise_s3("13122026-R5C3", i) for i in range(1, 4)])
    bilans = analyser(dets, phase="officiel")
    assert bilans["S3"]["prises"] == 9
    assert bilans["S3"]["evenements_distincts"] == 2
    assert bilans["S3"]["prises_max_par_evenement"] == 6
    md = rendre_markdown(bilans)
    assert "9 prises sur 2 courses distincts" in md


def test_page_filtre_la_sous_epoque_s3():
    gp = _charger_generer_page()
    depuis = "2026-12-13T13:11:03+00:00"
    avant = {"strategie": "S3", "detecte_le": "2026-12-13T10:00:00+00:00"}
    apres = {"strategie": "S3", "detecte_le": "2026-12-13T15:56:00+00:00"}
    s1 = {"strategie": "S1", "detecte_le": "2026-12-13T10:00:00+00:00"}
    assert gp._s3_hors_comptage(avant, depuis)
    assert not gp._s3_hors_comptage(apres, depuis)
    assert not gp._s3_hors_comptage(s1, depuis)
    assert not gp._s3_hors_comptage(avant, None)
