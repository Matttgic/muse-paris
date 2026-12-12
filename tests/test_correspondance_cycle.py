"""Correspondance, cycle paper, turf S3, rapport de validation."""
from datetime import datetime, timedelta, timezone

from muse_paris import correspondance as C
from muse_paris import cycle, rapport, turf
from muse_paris.collecte.base import Releve
from muse_paris.journal import Detection, Journal

T0 = datetime(2026, 12, 20, 20, 0, tzinfo=timezone.utc)


def rel(source, ev_id, nom, marche="Full Time", sel="1", cote=2.0,
        debut="2026-12-20T20:00:00Z", **extra):
    return Releve(source=source, evenement_id=ev_id, evenement=nom,
                  marche=marche, selection=sel, cote=cote,
                  debut_evenement=debut, extra=extra)


def rel_poly(ev_id, nom, marche, sel, prix, fin="2026-12-20T20:00:00Z"):
    return Releve(source="polymarket", evenement_id=ev_id, evenement=nom,
                  marche=marche, selection=sel, cote=round(1 / prix, 4),
                  debut_evenement="2026-12-15T10:00:00Z",
                  extra={"prix": prix, "fin": fin, "liquidite": 50000})


# ---------- correspondance ----------

def test_normalisation_et_alias():
    assert C.normaliser_nom("Paris Saint-Germain FC") == "paris saint germain"
    assert C.normaliser_nom("PSG") == "paris saint germain"
    assert C.normaliser_nom("Borussia Mönchengladbach") == "borussia monchengladbach"
    assert C.score_equipe("Paris SG", "Paris Saint-Germain FC") == 1.0
    assert C.score_equipe("Manchester City", "Manchester City FC") == 1.0
    assert C.score_equipe("Lecce", "US Lecce") >= 0.9
    assert C.score_equipe("Arsenal", "Chelsea") < 0.5


def test_extraction_equipes():
    assert C.extraire_equipes("PSG - Paris FC") == ("PSG", "Paris FC")
    assert C.extraire_equipes("Paris Saint-Germain FC vs. Paris FC - More Markets") == \
        ("Paris Saint-Germain FC", "Paris FC")
    assert C.extraire_equipes("Dota 2: Team Yandex vs Team Liquid (BO3) - DreamLeague") == \
        ("Team Yandex", "Team Liquid")
    assert C.extraire_equipes("EPL: 2027 Champion") is None


def test_appariement_reel_psg_et_man_city():
    kambi = [rel("kambi:pmusportsfr", "k1", "PSG - Paris FC"),
             rel("kambi:pmusportsfr", "k2", "Manchester City - Chelsea"),
             rel("kambi:pmusportsfr", "k3", "Lecce - Sassuolo")]
    poly = [rel_poly("p1", "Paris Saint-Germain FC vs. Paris FC", "Will Paris Saint-Germain FC win on 2026-12-20?", "Yes", 0.7),
            rel_poly("p2", "Manchester City FC vs. Chelsea FC", "Will Manchester City FC win on 2026-12-20?", "Yes", 0.45),
            rel_poly("p3", "US Lecce vs. US Sassuolo Calcio", "Will US Lecce win on 2026-12-20?", "Yes", 0.3),
            rel_poly("p4", "Bucks vs. Grizzlies", "Bucks vs. Grizzlies", "Bucks", 0.6)]
    res = C.apparier(kambi, poly)
    paires = {(a.evenement_a, a.evenement_b) for a in res.appariements}
    assert paires == {("k1", "p1"), ("k2", "p2"), ("k3", "p3")}
    assert res.non_apparies_b == ["p4"]
    assert all(a.confiance >= 0.75 for a in res.appariements)


def test_appariement_refuse_si_heure_trop_loin():
    kambi = [rel("kambi:pmusportsfr", "k1", "Arsenal - Chelsea")]
    poly = [rel_poly("p1", "Arsenal vs. Chelsea", "Will Arsenal win on 2026-12-21?", "Yes", 0.5,
                     fin="2026-12-21T20:00:00Z")]
    res = C.apparier(kambi, poly)
    assert res.appariements == [] and res.non_apparies_a == ["k1"]


def test_appariement_inverse_domicile():
    conf, inverse = C.score_evenements("Chelsea - Arsenal", "Arsenal vs. Chelsea")
    assert conf >= 0.9 and inverse is True


# ---------- cycle : références et détections ----------

def _poly_1x2():
    return [
        rel_poly("p1", "Manchester City FC vs. Chelsea FC",
                 "Will Manchester City FC win on 2026-12-20?", "Yes", 0.50),
        rel_poly("p1", "Manchester City FC vs. Chelsea FC",
                 "Will Manchester City FC vs. Chelsea FC end in a draw?", "Yes", 0.27),
        rel_poly("p1", "Manchester City FC vs. Chelsea FC",
                 "Will Chelsea FC win on 2026-12-20?", "Yes", 0.25),
        rel_poly("p1", "Manchester City FC vs. Chelsea FC",
                 "Manchester City FC vs. Chelsea FC: O/U 2.5", "Over", 0.60),
        rel_poly("p1", "Manchester City FC vs. Chelsea FC",
                 "Manchester City FC vs. Chelsea FC: O/U 2.5", "Under", 0.42),
    ]


def test_reference_1x2_reconstruite_et_normalisee():
    refs = cycle.references_polymarket(_poly_1x2())
    r = refs["p1"]["1x2"]
    assert abs(sum(r.values()) - 1.0) < 1e-9
    assert r["1"] > r["X"] > r["2"]
    assert refs["p1"]["totaux"][2.5]["Over"] > 0.5


def test_detections_s1_s4_journalisees_avec_motifs():
    refs = cycle.references_polymarket(_poly_1x2())
    kambi = [rel("kambi:pmusportsfr", "k1", "Manchester City - Chelsea", sel="1", cote=2.30),
             rel("kambi:pmusportsfr", "k1", "Manchester City - Chelsea", sel="X", cote=3.40),
             rel("kambi:pmusportsfr", "k1", "Manchester City - Chelsea", sel="2", cote=3.60),
             rel("kambi:pmusportsfr", "k1", "Manchester City - Chelsea",
                 marche="Total Goals", sel="Over", cote=1.80)]
    kambi[3].ligne = 2.5
    dets = cycle.detections_pour_appariement(kambi, refs["p1"], False,
                                             "Manchester City - Chelsea",
                                             "2026-12-20T20:00:00Z", {})
    assert len(dets) == 8                       # 4 sélections × S1/S4
    prises = [d for d in dets if d.prise]
    assert prises and all(d.mise_paper > 0 for d in prises)
    rejetees = [d for d in dets if not d.prise]
    assert rejetees and all(d.motif_rejet for d in rejetees)
    for d in dets:
        d.valider()


def test_capture_clotures_derniere_cote_avant_depart():
    archive = [
        rel("kambi:pmusportsfr", "k1", "A - B", sel="1", cote=2.10),
        rel("kambi:pmusportsfr", "k1", "A - B", sel="X", cote=3.30),
        rel("kambi:pmusportsfr", "k1", "A - B", sel="2", cote=3.50),
    ]
    for r in archive:
        r.releve_le = "2026-12-20T19:55:00+00:00"
    tardif = rel("kambi:pmusportsfr", "k1", "A - B", sel="1", cote=9.99)
    tardif.releve_le = "2026-12-20T20:05:00+00:00"     # après le début : ignoré
    archive.append(tardif)
    d = Detection(strategie="S1", evenement="kambi:k1", marche="1x2:Full Time",
                  selection="1", cote_prise=2.30, p_reference=0.5,
                  debut_evenement="2026-12-20T20:00:00Z", prise=True)
    n = cycle.capturer_clotures([d], archive,
                                maintenant=datetime(2026, 12, 21, tzinfo=timezone.utc))
    assert n == 1 and d.cotes_cloture == [2.10, 3.30, 3.50] and d.indice_cloture == 0
    assert d.clv is not None


# ---------- turf S3 ----------

def _rel_pmu(sel, cote, minutes_avant, masse=None, statut="OPEN", marche="turf:simple_gagnant"):
    depart = T0
    releve_le = (depart - timedelta(minutes=minutes_avant)).isoformat()
    return Releve(source="pmu", evenement_id="20122026-R1C1", evenement="Prix Test",
                  marche=marche, selection=sel, cote=cote,
                  debut_evenement=depart.isoformat(), statut=statut,
                  releve_le=releve_le,
                  extra={"masse_centimes": masse} if masse else {})


def test_turf_instantanes_et_derive():
    rels = [_rel_pmu("cheval:1", 5.0, 12, masse=100000),
            _rel_pmu("cheval:1", 4.6, 6, masse=140000),
            _rel_pmu("cheval:1", 4.2, 2.2, masse=180000),
            _rel_pmu("cheval:1", 4.0, 0.8, masse=200000),
            _rel_pmu("cheval:2", 8.0, 12), _rel_pmu("cheval:2", 9.0, 1.0)]
    snaps = turf.instantanes(rels)
    c1 = next(s for s in snaps if s.selection == "cheval:1")
    assert c1.rapports[10] == 5.0 and c1.rapports[2] == 4.2 and c1.rapport_final == 4.0
    assert turf.derive(4.2, 4.0) < 0
    b = turf.bilan_derive(snaps, horizon=2)
    assert b["n"] == 2 and b["croissance_masse_mediane"] is not None


def test_turf_retention():
    # p=0,30, rapport T-2 4,2 (EV +26 %), final 4,0 (EV +20 %) -> rétention ~79 %
    assert abs(turf.retention(0.30, 4.2, 4.0) - 0.20 / 0.26) < 1e-9
    assert turf.retention(0.10, 4.2, 4.0) is None      # EV T-2 négative


# ---------- rapport ----------

def _det(strategie, i, clv_cible, jour=20):
    # clôture construite pour produire la CLV voulue : p_cloture = (1+clv)/cote
    cote = 2.0
    p = (1 + clv_cible) / cote
    cotes_cloture = [1 / p, 1 / (1 - p)]
    return Detection(strategie=strategie, evenement=f"ev{i}", marche="1x2:Full Time",
                     selection="1", cote_prise=cote, p_reference=0.52,
                     detecte_le=f"2026-12-{jour:02d}T10:00:00+00:00",
                     prise=True, mise_paper=10.0, cotes_cloture=cotes_cloture,
                     indice_cloture=0, resultat="gagne" if i % 2 else "perdu",
                     phase="officiel")


def test_rapport_verdicts():
    dets = [_det("S1", i, 0.04, jour=1 + (i % 30)) for i in range(160)]
    b = rapport.analyser(dets)
    assert b["S1"]["verdict"] == "validée" and b["S1"]["jours_actifs"] == 30
    dets2 = [_det("S1", i, -0.05, jour=1 + (i % 30)) for i in range(160)]
    assert rapport.analyser(dets2)["S1"]["verdict"] == "abandonnée"
    dets3 = [_det("S1", i, 0.04) for i in range(10)]
    assert rapport.analyser(dets3)["S1"]["verdict"] == "en cours"


def test_rapport_markdown_sur_journal_synthetique(tmp_path):
    j = Journal(tmp_path / "journal.jsonl")
    for i in range(160):
        j.ajouter(_det("S1", i, 0.04, jour=1 + (i % 30)))
    texte = rapport.rendre_markdown(rapport.analyser(j.lire()), genere_le="2026-12-20")
    assert "S1" in texte and "validée" in texte and "CLV" in texte
    assert rapport.rendre_markdown({}).startswith("# Rapport")
