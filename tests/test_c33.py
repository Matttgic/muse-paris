"""§C33 : résultats turf complets, backoff, ordre de file."""
from datetime import datetime, timedelta, timezone

from muse_paris.journal import Detection
from muse_paris.resultats import (ResultatEvenement, _en_backoff,
                                  _noter_tentative, resultat_turf)

MAINTENANT = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def _det(sel):
    return Detection(strategie="S3", evenement="pmu:13122026-R1C7",
                     marche="turf:simple_gagnant", selection=sel,
                     cote_prise=5.0, p_reference=0.2, prise=True,
                     mise_paper=10.0, phase="officiel")


def test_resultat_turf_absent_partant_perdu():
    res = ResultatEvenement("13122026-R1C7", arrivee={5: 1, 13: 2},
                            statuts={5: "PARTANT", 13: "PARTANT",
                                     2: "PARTANT", 11: "NON_PARTANT"},
                            source="pmu_arrivee", final=True)
    assert resultat_turf(_det("cheval:5"), res) == "gagne"
    assert resultat_turf(_det("cheval:13"), res) == "perdu"
    assert resultat_turf(_det("cheval:2"), res) == "perdu"      # couru, pas fini
    assert resultat_turf(_det("cheval:11"), res) == "rembourse"  # non-partant


def test_resultat_turf_sans_statuts_reste_prudent():
    res = ResultatEvenement("x", arrivee={5: 1}, source="pmu_arrivee",
                            final=True)
    assert resultat_turf(_det("cheval:2"), res) is None


def test_backoff_fenetres():
    etat = {}
    _noter_tentative(etat, "ev", MAINTENANT, succes=False)
    assert not _en_backoff(etat, "ev", MAINTENANT)
    _noter_tentative(etat, "ev", MAINTENANT, succes=False)
    assert _en_backoff(etat, "ev", MAINTENANT + timedelta(minutes=10))
    assert not _en_backoff(etat, "ev", MAINTENANT + timedelta(minutes=31))
    _noter_tentative(etat, "ev", MAINTENANT, succes=True)
    assert "ev" not in etat


def test_verrou_pid_recycle_repris(tmp_path, monkeypatch):
    """§C33 : PID vivant mais pas un lanceur -> verrou repris."""
    import muse_paris.lanceur as lanceur
    verrou = tmp_path / "lanceur.lock"
    verrou.write_text("424242")
    monkeypatch.setattr(lanceur.os, "kill", lambda pid, sig: None)
    monkeypatch.setattr(lanceur, "_pid_est_lanceur", lambda pid: False)
    assert lanceur._prendre_verrou(verrou, intervalle_s=900.0) is True


def test_verrou_lanceur_vivant_respecte(tmp_path, monkeypatch):
    import muse_paris.lanceur as lanceur
    verrou = tmp_path / "lanceur.lock"
    verrou.write_text("424242")
    monkeypatch.setattr(lanceur.os, "kill", lambda pid, sig: None)
    monkeypatch.setattr(lanceur, "_pid_est_lanceur", lambda pid: True)
    assert lanceur._prendre_verrou(verrou, intervalle_s=900.0) is False


def test_cloture_reference_perimee_exclue():
    """§C34 : âge >45 min -> plus de CLV de référence."""
    d = Detection(strategie="S1", evenement="kambi:1", marche="1x2",
                  selection="1", cote_prise=2.0, p_reference=0.55,
                  prise=True, mise_paper=10.0, phase="officiel",
                  p_cloture_reference=0.6, age_cloture_reference_min=55.0)
    assert d.cloture_reference_perimee
    assert d.clv_reference is None
    d.age_cloture_reference_min = 12.0
    assert not d.cloture_reference_perimee
    assert d.clv_reference == 0.6 * 2.0 - 1.0
    d.age_cloture_reference_min = None
    assert d.clv_reference is not None  # ancien schéma : toléré
