import pytest

from muse_paris import backtest, strategies
from muse_paris.journal import Detection, Journal


def _det(**kw):
    base = dict(strategie="S1", evenement="foot:A-B", marche="1X2",
                selection="domicile", cote_prise=2.10, p_reference=0.52)
    base.update(kw)
    return Detection(**base)


def test_rejet_sans_motif_interdit():
    with pytest.raises(ValueError):
        _det(prise=False).valider()
    _det(prise=False, motif_rejet="EV insuffisante").valider()


def test_journal_aller_retour_et_bilan(tmp_path):
    j = Journal(tmp_path / "journal.jsonl")
    j.ajouter(_det(prise=True, mise_paper=10.0, resultat="gagne",
                   cotes_cloture=[2.0, 2.0], indice_cloture=0))
    j.ajouter(_det(prise=False, motif_rejet="EV insuffisante"))
    dets = j.lire()
    assert len(dets) == 2
    assert dets[0].profit_paper == pytest.approx(11.0)
    assert dets[0].clv == pytest.approx(0.05)
    b = j.bilan("S1")
    assert b["detections"] == 2 and b["prises"] == 1 and b["rejetees"] == 1
    assert b["clv"]["n"] == 1


def test_signal_value():
    assert strategies.signal_value(2.10, 0.52).prise        # EV +9,2 %
    assert not strategies.signal_value(2.10, 0.48).prise    # EV +0,8 %
    # EV absurdement haute -> suspecte
    d = strategies.signal_value(5.0, 0.5)
    assert not d.prise and "suspecte" in d.motif


def test_signal_steam():
    # référence 2.20 -> 2.00 (chute ~ +10 % en proba), book encore à 2.15
    assert strategies.signal_steam(2.20, 2.00, 0.51, 2.15).prise
    # pas de mouvement -> rejet
    assert not strategies.signal_steam(2.20, 2.18, 0.46, 2.15).prise


def test_signal_longshot():
    assert strategies.signal_longshot(1.80, 0.58).prise     # favori, EV +4,4 %
    assert not strategies.signal_longshot(4.50, 0.30).prise  # hors zone favori


def test_signal_turf():
    assert strategies.signal_turf_pool(5.0, 0.25).prise     # EV +25 %
    assert not strategies.signal_turf_pool(5.0, 0.21).prise  # EV +5 % < marge


def test_backtest_et_monte_carlo():
    dets = [
        _det(prise=True, mise_paper=10.0, resultat="gagne",
             cotes_cloture=[2.0, 2.0], indice_cloture=0,
             detecte_le="2026-01-01T10:00:00+00:00"),
        _det(prise=True, mise_paper=10.0, resultat="perdu",
             cotes_cloture=[2.0, 2.0], indice_cloture=0,
             detecte_le="2026-01-02T10:00:00+00:00"),
    ]
    r = backtest.rejouer(dets, 1000.0)
    assert r["paris"] == 2
    assert r["bankroll_finale"] == pytest.approx(1001.0)
    assert r["drawdown_max"] == pytest.approx(10.0)

    mc = backtest.monte_carlo(3.0, 0.04, 2.05, trajectoires=200, jours=90)
    assert 0.0 <= mc["p_gain"] <= 1.0
    assert mc["drawdown_p95"] >= mc["drawdown_median"] >= 0
    # EV négative : la médiane doit baisser
    mc_neg = backtest.monte_carlo(3.0, -0.05, 2.05, trajectoires=200, jours=365)
    assert mc_neg["finale_mediane"] < 1000.0
