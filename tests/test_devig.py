import pytest

from muse_paris import devig as dv


def test_proportional_somme_a_un():
    p = dv.proportional([2.0, 3.0, 4.0])
    assert sum(p) == pytest.approx(1.0)
    assert p[0] > p[1] > p[2]


def test_sans_marge_identique():
    # cotes justes : 1/0.5, 1/0.3, 1/0.2
    cotes = [2.0, 1 / 0.3, 5.0]
    assert dv.proportional(cotes) == pytest.approx([0.5, 0.3, 0.2])
    assert dv.shin(cotes) == pytest.approx([0.5, 0.3, 0.2], abs=1e-6)


def test_shin_corrige_le_biais_favori_outsider():
    # marché avec marge : Shin doit donner MOINS de probabilité à l'outsider
    # que le proportionnel (le proportionnel surestime les outsiders)
    cotes = [1.5, 4.5, 8.0]
    p_prop = dv.proportional(cotes)
    p_shin = dv.shin(cotes)
    assert sum(p_shin) == pytest.approx(1.0)
    assert p_shin[2] < p_prop[2]
    assert p_shin[0] > p_prop[0]


def test_power_somme_a_un():
    p = dv.power([1.8, 3.4, 4.2])
    assert sum(p) == pytest.approx(1.0)


def test_marge():
    assert dv.marge([2.0, 2.0]) == pytest.approx(0.0)
    assert dv.marge([1.9, 1.9]) == pytest.approx(0.0526, abs=1e-3)


def test_cotes_invalides():
    with pytest.raises(ValueError):
        dv.proportional([2.0])
    with pytest.raises(ValueError):
        dv.shin([1.0, 2.0])
    with pytest.raises(ValueError):
        dv.devig([2.0, 2.0], "inconnue")


def test_ev():
    assert dv.ev(2.0, 0.55) == pytest.approx(0.10)
    assert dv.ev(2.0, 0.45) == pytest.approx(-0.10)
    assert dv.cote_juste(0.5) == 2.0
