"""Fiches d'exécution semi-auto : plancher, slippage, rendu."""
from types import SimpleNamespace

from muse_paris.execution import cote_plancher, fiche_depuis_detection, slippage


def _det(**kw):
    base = dict(prise=True, strategie="S1", evenement="winamax:123",
                marche="1x2:Full Time", selection="1", cote_prise=2.20,
                p_reference=0.50, mise_paper=12.5,
                detecte_le="2026-12-13T10:00:00+00:00")
    base.update(kw)
    return SimpleNamespace(**base)


def test_plancher_conserve_la_moitie_de_ev():
    # EV détectée : 0,5*2,20-1 = +10 % ; plancher = EV +5 % -> cote 2,10
    assert abs(cote_plancher(2.20, 0.50) - 2.10) < 1e-9


def test_fiche_depuis_prise():
    f = fiche_depuis_detection(_det())
    assert f is not None
    assert f.book == "winamax"
    assert f.cote_plancher == 2.1
    assert "winamax.fr" in f.lien
    assert "12.50" in f.texte()


def test_pas_de_fiche_sans_prise():
    assert fiche_depuis_detection(_det(prise=False)) is None


def test_slippage_verdict():
    f = fiche_depuis_detection(_det())
    ok = slippage(f, 2.15, 0.50)
    assert ok["executer"] is True
    assert abs(ok["part_ev_conservee"] - 0.75) < 1e-9
    ko = slippage(f, 2.05, 0.50)
    assert ko["executer"] is False
