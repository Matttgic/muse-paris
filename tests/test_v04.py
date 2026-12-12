"""v0.4 : modèle turf, résultats, steam S2, lanceur, correctifs CRITIQUE."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from muse_paris import lanceur, modele_turf, resultats, steam
from muse_paris.collecte.base import Releve
from muse_paris.collecte.pmu import extraire_participants, parser_arrivee
from muse_paris.cycle import (bankroll_courante, capturer_clotures,
                              capturer_clotures_reference, detections_turf)
from muse_paris.journal import Detection, Journal
from muse_paris.rapport import retention_s3, verdict_clv

FIXTURES = Path(__file__).parent / "fixtures"
T0 = datetime(2026, 12, 20, 20, 0, tzinfo=timezone.utc)


# ---------- modèle turf ----------

def test_parser_musique():
    assert modele_turf.parser_musique("8aDa7aDm4m(25)") == [
        (8, "a"), (None, "a"), (7, "a"), (None, "m"), (4, "m")]
    assert modele_turf.parser_musique("1p2p0p") == [(1, "p"), (2, "p"), (11, "p")]
    assert modele_turf.parser_musique(None) == []
    assert modele_turf.score_forme("1a1a") > modele_turf.score_forme("9a9a")
    # Discipline différente : moitié des points
    assert modele_turf.score_forme("1p", "a") < modele_turf.score_forme("1a", "a")


def test_probabilites_somment_a_un_et_pool_devigge():
    parts = [{"num": i, "musique": "1a" if i == 1 else "8a", "courses": 20,
              "victoires": 5 if i == 1 else 0, "gains_carriere": 100000,
              "age": 5} for i in range(1, 7)]
    rapports = [2.0, 5.0, 6.0, 8.0, 10.0, 12.0]
    probs = modele_turf.probabilites(parts, rapports)
    assert abs(sum(probs) - 1.0) < 1e-9
    assert probs[0] == max(probs)          # favori du pool + meilleure forme
    pool = modele_turf.probabilites_pool(rapports)
    assert abs(sum(pool) - 1.0) < 1e-9 and pool[0] > pool[-1]
    # alpha=1 : le mélange = pool seul (aucune EV possible)
    melange_pool = modele_turf.probabilites(parts, rapports, alpha=1.0)
    assert all(abs(a - b) < 1e-12 for a, b in zip(melange_pool, pool))


def test_apprendre_poids_retrouve_le_signal():
    # La forme détermine le gagnant dans ce jeu synthétique.
    courses = []
    for i in range(40):
        parts = [{"num": j, "musique": "1a1a" if j == (i % 5) + 1 else "9a9a",
                  "courses": 20, "victoires": 3, "gains_carriere": 100000,
                  "age": 5} for j in range(1, 6)]
        courses.append({"participants": parts, "rapports": [5.0] * 5,
                        "gagnant": i % 5, "discipline_musique": "a"})
    w = modele_turf.apprendre_poids(courses, iterations=200)
    assert w["forme"] > 0.5
    ev = modele_turf.evaluer(courses, 1.0, 0.0, w)
    assert ev["modele"]["log_loss"] < ev["uniforme"]["log_loss"]


def test_calibration_log_loss_et_brier():
    probs = [[0.7, 0.3], [0.2, 0.8]]
    assert modele_turf.log_loss(probs, [0, 1]) < modele_turf.log_loss(probs, [1, 0])
    assert modele_turf.brier([[1.0, 0.0]], [0]) == 0.0
    tranches = modele_turf.calibration_par_tranches(probs, [0, 1])
    assert sum(t["n"] for t in tranches) == 4


def test_extraire_participants_fixture_reelle():
    payload = json.loads((FIXTURES / "pmu_participants_reel.json").read_text())
    parts = extraire_participants(payload)
    assert len(parts) >= 8
    p = parts[0]
    assert p["musique"] and p["age"] and p["gains_carriere"] is not None
    probs = modele_turf.probabilites(
        parts, [p["rapport"] or 10.0 for p in parts])
    assert abs(sum(probs) - 1.0) < 1e-9
    arrivee = parser_arrivee(payload)
    assert 1 in arrivee.values()           # un gagnant officiel


def test_turf_garde_fous_ev_musique_masse():
    from muse_paris.strategies import signal_turf_pool
    # EV absurde (modèle suspect) : rejetée malgré une EV > seuil
    assert not signal_turf_pool(134.0, 0.057).prise
    parts = [{"num": i, "musique": "1a1a" if i == 1 else None,
              "courses": 20, "victoires": 5, "gains_carriere": 200000,
              "age": 5, "rapport": 2.2 if i <= 2 else 4.0} for i in range(1, 8)]
    dets = detections_turf(parts, "20122026-R1C1", "Prix", "2026-12-20T20:00:00Z",
                           masse_centimes=500_000)   # pool 5 000 € : trop petit
    assert all(not d.prise for d in dets)
    motifs = " ".join(d.motif_rejet or "" for d in dets)
    assert "pool trop petit" in motifs or "musique absente" in motifs


def test_steam_ignore_apres_coup_denvoi():
    kambi, poly = _archive_steam()
    for r in kambi + poly:
        r.debut_evenement = "2026-12-20T18:10:00Z"   # mouvement lu à 18:15
    poly_fin = "2026-12-20T18:10:00Z"
    for r in poly:
        r.extra["fin"] = poly_fin
    assert steam.detecter_steam(kambi, poly) == []


def test_detections_turf_journalisees():
    parts = [{"num": i, "musique": "1a1a1a" if i == 3 else "9a9a",
              "courses": 30, "victoires": 10 if i == 3 else 0,
              "gains_carriere": 500000 if i == 3 else 10000, "age": 5,
              "rapport": 15.0 if i == 3 else 4.0} for i in range(1, 8)]
    dets = detections_turf(parts, "20122026-R1C1", "Prix Test",
                           "2026-12-20T20:00:00Z")
    assert len(dets) == 7
    for d in dets:
        d.valider()
        assert d.strategie == "S3" and d.reference_source == "modele_turf"
    rejetees = [d for d in dets if not d.prise]
    assert rejetees and all(d.motif_rejet for d in rejetees)


# ---------- résultats ----------

def _det(marche, selection, evenement="kambi:k1", **kw):
    return Detection(strategie="S1", evenement=evenement, marche=marche,
                     selection=selection, cote_prise=2.0, p_reference=0.55,
                     debut_evenement="2026-12-20T20:00:00Z", prise=True,
                     mise_paper=10.0, **kw)


def test_resultat_depuis_score():
    res = resultats.ResultatEvenement("k1", 2.0, 1.0, final=True)
    assert resultats.rattacher(_det("1x2:Full Time", "1"), res) == "gagne"
    assert resultats.rattacher(_det("1x2:Full Time", "X"), res) == "perdu"
    assert resultats.rattacher(_det("totaux:Total Goals@2.5", "Over"), res) == "gagne"
    assert resultats.rattacher(_det("totaux:Total Goals@3", "Over"), res) == "rembourse"
    nul = resultats.ResultatEvenement("k1", 1.0, 1.0, final=True)
    assert resultats.rattacher(_det("moneyline:Match Odds", "A"), nul) == "rembourse"
    vainqueur = resultats.ResultatEvenement("k1", vainqueur="Arsenal", final=True)
    assert resultats.rattacher(_det("moneyline:Match Odds", "Arsenal"), vainqueur) == "gagne"
    assert resultats.rattacher(_det("moneyline:Match Odds", "Chelsea"), vainqueur) == "perdu"


def test_resultat_turf():
    res = resultats.ResultatEvenement("c1", arrivee={3: 1, 5: 2}, final=True)
    d = _det("turf:simple_gagnant", "cheval:3", evenement="pmu:20122026-R1C1")
    assert resultats.rattacher(d, res) == "gagne"
    d2 = _det("turf:simple_gagnant", "cheval:5", evenement="pmu:20122026-R1C1")
    assert resultats.rattacher(d2, res) == "perdu"


def test_resultats_depuis_archive_score_final():
    def rel_live(minute, releve_le):
        return Releve(source="kambi:pmusportsfr", evenement_id="k1",
                      evenement="A - B", marche="Full Time", selection="1",
                      cote=2.0, debut_evenement="2026-12-20T20:00:00Z",
                      releve_le=releve_le,
                      extra={"score_dom": "2", "score_ext": "1", "minute": minute})
    arch = [rel_live(45, "2026-12-20T20:50:00+00:00"),
            rel_live(90, "2026-12-20T21:40:00+00:00")]
    out = resultats.resultats_depuis_archive(arch, T0 + timedelta(hours=5))
    assert out["k1"].final and out["k1"].score_dom == 2.0
    # Score à la 45e seulement : pas final
    out2 = resultats.resultats_depuis_archive(arch[:1], T0 + timedelta(hours=1))
    assert not out2["k1"].final


def test_resolution_polymarket():
    payload = {"id": "p1", "markets": [
        {"closed": True, "question": "Will Arsenal win on 2026-12-20?",
         "outcomes": '["Yes", "No"]', "outcomePrices": '["1", "0"]'},
        {"closed": True, "question": "Will Arsenal vs. Chelsea end in a draw?",
         "outcomes": '["Yes", "No"]', "outcomePrices": '["0", "1"]'},
        {"closed": True, "question": "Will Chelsea win on 2026-12-20?",
         "outcomes": '["Yes", "No"]', "outcomePrices": '["0", "1"]'},
    ]}
    res = resultats.parser_resolution_polymarket(payload)
    assert res is not None and res.vainqueur == "Arsenal" and res.final


# ---------- steam S2 ----------

def _rel(source, ev, nom, marche, sel, cote, releve_le, **extra):
    return Releve(source=source, evenement_id=ev, evenement=nom, marche=marche,
                  selection=sel, cote=cote,
                  debut_evenement="2026-12-20T20:00:00Z",
                  releve_le=releve_le, extra=extra)


def _archive_steam(cote_kambi_apres=2.05):
    kambi = [
        _rel("kambi:pmusportsfr", "k1", "Arsenal - Chelsea", "Full Time", "1",
             2.10, "2026-12-20T18:00:00+00:00"),
        _rel("kambi:pmusportsfr", "k1", "Arsenal - Chelsea", "Full Time", "1",
             cote_kambi_apres, "2026-12-20T18:20:00+00:00"),
    ]
    poly = []
    for t, p_ars, p_nul, p_che in (("2026-12-20T18:00:00+00:00", 0.45, 0.28, 0.27),
                                   ("2026-12-20T18:15:00+00:00", 0.55, 0.25, 0.20)):
        for q, p in (("Will Arsenal win on 2026-12-20?", p_ars),
                     ("Will Arsenal vs. Chelsea end in a draw?", p_nul),
                     ("Will Chelsea win on 2026-12-20?", p_che)):
            poly.append(_rel("polymarket", "p1", "Arsenal vs. Chelsea", q,
                             "Yes", round(1 / p, 4), t,
                             prix=p, fin="2026-12-20T20:00:00Z", liquidite=50000))
    return kambi, poly


def test_steam_detecte_book_en_retard():
    kambi, poly = _archive_steam()
    dets = steam.detecter_steam(kambi, poly)
    prises = [d for d in dets if d.prise]
    assert len(prises) == 1
    d = prises[0]
    assert d.strategie == "S2" and d.cote_prise == 2.10   # cote connue au mouvement
    assert d.detecte_le == "2026-12-20T18:15:00+00:00"
    # Déduplication : second passage, aucune nouvelle détection
    dets2 = steam.detecter_steam(kambi, poly,
                                 deja_journalisees=steam.cles_journalisees(dets))
    assert dets2 == []


def test_steam_book_aligne_rejete():
    kambi, poly = _archive_steam()
    kambi[0].cote = 1.70        # book déjà aligné avant le mouvement
    dets = steam.detecter_steam(kambi, poly)
    assert dets and all(not d.prise for d in dets)
    assert all(d.motif_rejet for d in dets)


# ---------- correctifs CRITIQUE ----------

def test_cloture_exige_marche_complet():
    archive = [
        _rel("kambi:pmusportsfr", "k1", "A - B", "Full Time", "1", 2.1,
             "2026-12-20T19:55:00+00:00"),
        _rel("kambi:pmusportsfr", "k1", "A - B", "Full Time", "2", 3.5,
             "2026-12-20T19:55:00+00:00"),     # X manquant : marché incomplet
    ]
    d = _det("1x2:Full Time", "1")
    n = capturer_clotures([d], archive, T0 + timedelta(hours=2))
    assert n == 0 and d.cotes_cloture is None


def test_cloture_reference_capturee():
    archive = [
        _rel("kambi:pmusportsfr", "k1", "Arsenal - Chelsea", "Full Time", "1",
             2.1, "2026-12-20T19:55:00+00:00"),
    ]
    for q, p in (("Will Arsenal win on 2026-12-20?", 0.60),
                 ("Will Arsenal vs. Chelsea end in a draw?", 0.24),
                 ("Will Chelsea win on 2026-12-20?", 0.18)):
        archive.append(_rel("polymarket", "p1", "Arsenal vs. Chelsea", q, "Yes",
                            round(1 / p, 4), "2026-12-20T19:58:00+00:00",
                            prix=p, fin="2026-12-20T20:00:00Z", liquidite=50000))
    d = _det("1x2:Full Time", "1", reference_source="polymarket",
             evenement_reference="p1")
    n = capturer_clotures_reference([d], archive, T0 + timedelta(hours=2))
    assert n == 1 and d.p_cloture_reference is not None
    assert d.clv_reference is not None and d.clv_reference > 0


def test_verdict_volume_sur_prises_pas_clv():
    # 160 prises mais seulement 10 CLV (archive à trous) : pas d'abandon
    # pour volume ; le verdict attend les CLV.
    clvs = [0.03] * 10
    assert verdict_clv(clvs, 30, 150, 30, -0.005, n_prises=160) == "en cours"
    assert verdict_clv(clvs, 30, 150, 30, -0.005, n_prises=20) == \
        "abandonnée (volume < 1 pari/jour actif)"


def test_bankroll_dynamique():
    dets = [_det("1x2:Full Time", "1", resultat="gagne"),
            _det("1x2:Full Time", "2", resultat="perdu")]
    assert bankroll_courante(dets) == 1000.0 + 10.0 - 10.0
    assert bankroll_courante([]) == 1000.0


def test_retention_s3():
    def rel_pmu(sel, cote, minutes):
        return Releve(source="pmu", evenement_id="20122026-R1C1",
                      evenement="Prix", marche="turf:simple_gagnant",
                      selection=sel, cote=cote,
                      debut_evenement=T0.isoformat(),
                      releve_le=(T0 - timedelta(minutes=minutes)).isoformat())
    archive = [rel_pmu("cheval:1", 5.0, 2.2), rel_pmu("cheval:1", 4.5, 0.5)]
    d = Detection(strategie="S3", evenement="pmu:20122026-R1C1",
                  marche="turf:simple_gagnant", selection="cheval:1",
                  cote_prise=5.0, p_reference=0.30, prise=True, mise_paper=10.0)
    r = retention_s3([d], archive)
    assert r["n"] == 1 and 0 < r["retention_mediane"] < 1


# ---------- lanceur ----------

def test_lanceur_boucle_et_verrou(tmp_path, monkeypatch):
    appels = []

    def faux_passage(archive, journal):
        appels.append(1)
        return {"releves": {}, "detections": 0, "prises": 0, "erreurs": {}}

    lignes = []
    n = lanceur.boucle(intervalle_min=0.001, max_passages=2,
                       fonction_passage=faux_passage, dormir=lambda s: None,
                       journaliser=lignes.append)
    assert n == 2 and len(appels) == 2 and len(lignes) == 2
    verrou = tmp_path / "lanceur.lock"
    assert lanceur._prendre_verrou(verrou, intervalle_s=900)
    assert not lanceur._prendre_verrou(verrou, intervalle_s=900)   # déjà pris (nous)
    lanceur._relacher_verrou(verrou)
    assert not verrou.exists()


def test_journal_retrocompatibilite(tmp_path):
    # Une ligne v0.3 (sans les champs v0.4) doit rester lisible.
    j = Journal(tmp_path / "journal.jsonl")
    ligne_v03 = {"strategie": "S1", "evenement": "kambi:k1",
                 "marche": "1x2:Full Time", "selection": "1", "cote_prise": 2.0,
                 "p_reference": 0.55, "detecte_le": "2026-12-12T18:00:00+00:00",
                 "debut_evenement": None, "cote_reference": None,
                 "age_prix_reference_s": None, "prise": True,
                 "motif_rejet": None, "mise_paper": 10.0, "cotes_cloture": None,
                 "indice_cloture": None, "cloture_lue_le": None, "resultat": None}
    j.chemin.write_text(json.dumps(ligne_v03) + "\n")
    dets = j.lire()
    assert dets[0].reference_source == "polymarket"
    assert dets[0].clv_reference is None
