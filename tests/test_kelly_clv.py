import pytest

from muse_paris import clv, kelly


def test_kelly_plein():
    # p=0.55, cote 2.0 -> (1.1-1)/1 = 0.10
    assert kelly.kelly_plein(2.0, 0.55) == pytest.approx(0.10)
    assert kelly.kelly_plein(2.0, 0.45) == 0.0  # EV négative


def test_mise_fractionnee_et_plafonds():
    # Kelly plein 10 % -> 1/8 = 1,25 % de 1000 = 12,50
    assert kelly.mise(2.0, 0.55, 1000.0) == pytest.approx(12.50)
    # plafond pari 2 % : Kelly énorme bridé
    assert kelly.mise(3.0, 0.9, 1000.0, fraction=1.0) == pytest.approx(20.0)
    # plafond événement : déjà 45 misés, reste 5 sur 5 % de 1000
    assert kelly.mise(2.0, 0.55, 1000.0, deja_mise_evenement=45.0) == pytest.approx(5.0)
    # EV négative -> 0
    assert kelly.mise(2.0, 0.4, 1000.0) == 0.0


def test_clv_positive_si_prix_battu():
    # clôture juste ~ [0.5, 0.5] ; pris à 2.10 -> CLV = 0.5*2.10-1 = +5 %
    assert clv.clv_ev(2.10, [2.0, 2.0], 0) == pytest.approx(0.05)
    assert clv.clv_ev(1.90, [2.0, 2.0], 0) == pytest.approx(-0.05)


def test_bilan_clv():
    b = clv.bilan_clv([0.05, 0.03, -0.01, 0.04, 0.02])
    assert b["n"] == 5
    assert b["moyenne"] == pytest.approx(0.026)
    assert b["ic95_bas"] < b["moyenne"] < b["ic95_haut"]
    assert b["part_positive"] == pytest.approx(0.8)
    assert clv.bilan_clv([])["n"] == 0


def test_n_requis():
    # (1.96*0.08/0.02)^2 = 61.47 -> 62
    assert clv.n_requis_clv(0.08, 0.02) == 62
