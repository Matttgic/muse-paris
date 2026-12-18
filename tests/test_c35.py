"""§C35 : échecs partiels Unibet (défi DataDome) rendus visibles."""

from muse_paris.collecte import unibet
from muse_paris.collecte.http import CollecteError
from muse_paris.lanceur import maj_sante


HTML_DEFI = "<html><body>datadome captcha challenge</body></html>"


def test_defi_datadome_detecte():
    assert unibet._est_defi_datadome(HTML_DEFI)


class _Reponse:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return HTML_DEFI.encode()


def test_collecter_evenement_reprise_puis_echec_nomme():
    appels = {"n": 0}

    def ouvrir(requete, timeout=None):
        appels["n"] += 1
        return _Reponse()

    pauses = []
    try:
        unibet.collecter_evenement("/x", ouvrir=ouvrir,
                                   pause=lambda s: pauses.append(s))
        raise AssertionError("devait lever")
    except CollecteError as e:
        assert "DataDome" in str(e)
    assert appels["n"] == 2          # une seule reprise polie
    assert pauses == [15.0]


def test_bilan_compte_les_echecs_partiels():
    with unibet._VERROU_BILAN:
        unibet._BILAN.update({"evenements_tentes": 0,
                              "evenements_echec": 0, "motifs": {}})
    unibet._bilan_tenter()
    unibet._bilan_tenter()
    unibet._bilan_echec("datadome")
    bilan = unibet.dernier_bilan()
    assert bilan == {"evenements_tentes": 2, "evenements_echec": 1,
                     "motifs": {"datadome": 1}}


def test_sante_alerte_sur_ratio_echecs_partiels(tmp_path):
    resume = {"releves": {"unibet": 500}, "erreurs": {},
              "echecs_partiels": {"unibet": {
                  "evenements_tentes": 40, "evenements_echec": 20,
                  "motifs": {"datadome": 20}}}}
    sortie = maj_sante(resume, tmp_path / "sante.json")
    assert any("échec partiel" in a for a in sortie["alertes"])
    assert sortie["sante"]["unibet"]["echecs_partiels"]["evenements_echec"] == 20


def test_sante_sans_alerte_si_ratio_faible(tmp_path):
    resume = {"releves": {"unibet": 500}, "erreurs": {},
              "echecs_partiels": {"unibet": {
                  "evenements_tentes": 40, "evenements_echec": 2,
                  "motifs": {"datadome": 2}}}}
    sortie = maj_sante(resume, tmp_path / "sante.json")
    assert not any("échec partiel" in a for a in sortie["alertes"])
