"""Tests de l'audit pré-lancement (v0.5) : ce qui doit être vrai AVANT
que la collecte continue démarre, parce qu'après il serait trop tard
(données perdues, compteurs contaminés, biais figés). Voir
docs/CRITIQUE.md §C19-§C23."""
import json
import math
from datetime import datetime, timedelta, timezone

import pytest

from muse_paris import cycle, lanceur, parametres, rapport, steam
from muse_paris.collecte import pinnacle
from muse_paris.collecte.base import (Releve, ecrire_releves_stats,
                                      filtrer_releves, lire_releves)
from muse_paris.journal import VERSION_SCHEMA, Detection, Journal

T0 = datetime(2026, 12, 20, 20, 0, tzinfo=timezone.utc)


def rel(source="kambi:pmusportsfr", ev="k1", nom="Arsenal - Chelsea",
        marche="Full Time", sel="1", cote=2.10, releve_le="2026-12-20T18:00:00+00:00",
        debut="2026-12-20T20:00:00Z", **extra):
    return Releve(source=source, evenement_id=ev, evenement=nom, marche=marche,
                  selection=sel, cote=cote, debut_evenement=debut,
                  releve_le=releve_le, extra=extra)


# ---------- §C20 : sanité et déduplication de l'archive ----------

def test_sanite_rejette_cotes_aberrantes():
    valides, rejets = filtrer_releves([
        rel(cote=2.0),
        rel(cote=float("nan")),
        rel(cote=float("inf")),
        rel(cote=0.5),
        rel(cote=99999.0),
        rel(sel=""),
        rel(debut="pas-une-date"),
    ])
    assert len(valides) == 1
    assert len(rejets) == 6
    assert all(r["motif"] for r in rejets)


def test_archive_dedoublonne_les_inchanges(tmp_path):
    chemin = tmp_path / "releves.jsonl"
    lot = [rel(sel="1", cote=2.10), rel(sel="X", cote=3.30)]
    s1 = ecrire_releves_stats(lot, chemin)
    assert s1["ecrits"] == 2
    # Passage suivant : mêmes cotes -> rien de réécrit
    lot2 = [rel(sel="1", cote=2.10, releve_le="2026-12-20T18:15:00+00:00"),
            rel(sel="X", cote=3.25, releve_le="2026-12-20T18:15:00+00:00")]
    s2 = ecrire_releves_stats(lot2, chemin)
    assert s2["ecrits"] == 1 and s2["doublons"] == 1
    assert len(lire_releves(chemin)) == 3


def test_lire_releves_tolere_ligne_tronquee_et_fenetre(tmp_path):
    chemin = tmp_path / "releves.jsonl"
    ecrire_releves_stats([rel(releve_le="2026-12-01T10:00:00+00:00"),
                          rel(sel="X", releve_le="2026-12-20T10:00:00+00:00")], chemin)
    with chemin.open("a", encoding="utf-8") as f:
        f.write('{"source": "kambi", "cote": 2.1, "releve_le": "2026-12-20T11:0')  # crash
    tout = lire_releves(chemin)
    assert len(tout) == 2
    recent = lire_releves(chemin, fenetre_jours=7, maintenant=T0)
    assert len(recent) == 1 and recent[0].selection == "X"


# ---------- §C19 : schéma, phases, époque ----------

def test_journal_tolere_lignes_corrompues_et_anciennes(tmp_path):
    chemin = tmp_path / "journal.jsonl"
    j = Journal(chemin)
    j.ajouter(Detection(strategie="S1", evenement="kambi:k1", marche="1x2:Full Time",
                        selection="1", cote_prise=2.2, p_reference=0.5,
                        prise=False, motif_rejet="EV faible"))
    with chemin.open("a", encoding="utf-8") as f:
        f.write('{"strategie": "S1", "evenement": "kambi:k2", "marche": "1x2", '
                '"selection": "1", "cote_prise": 2.0, "p_reference": 0.5, '
                '"prise": false, "motif_rejet": "ancien schéma", '
                '"champ_futur_inconnu": 42}\n')          # schéma v1 + champ futur
        f.write('{"strategie": "S1", "eveneme')          # ligne tronquée (crash)
    dets = j.lire()
    assert len(dets) == 2
    assert j.lignes_illibles == 1
    ancien = dets[1]
    assert ancien.phase == "test"                        # défaut : pas officiel
    assert ancien.version_schema == VERSION_SCHEMA
    assert dets[0].version_schema == VERSION_SCHEMA


def test_epoque_initialisation_et_verification(tmp_path):
    journal = tmp_path / "journal.jsonl"
    j = Journal(journal)
    j.ajouter(Detection(strategie="S1", evenement="kambi:k1", marche="1x2:Full Time",
                        selection="1", cote_prise=2.2, p_reference=0.5,
                        prise=False, motif_rejet="test"))
    chemin_epoque = tmp_path / "epoque.json"
    epoque = lanceur.initialiser_epoque(journal, chemin_epoque, maintenant=T0)
    assert epoque["debut_officiel"] == T0.isoformat(timespec="seconds")
    assert epoque["empreinte_parametres"] == parametres.empreinte()
    # Journal de test archivé, nouveau journal vide
    assert not journal.exists() or journal.stat().st_size == 0
    assert (tmp_path / "journal_avant_epoque_20261220T200000.jsonl").exists()
    assert lanceur.verifier_epoque(chemin_epoque)["debut_officiel"] == epoque["debut_officiel"]
    with pytest.raises(FileExistsError):
        lanceur.initialiser_epoque(journal, chemin_epoque, maintenant=T0)
    # Empreinte falsifiée -> refus
    data = json.loads(chemin_epoque.read_text())
    data["empreinte_parametres"] = "0000000000000000"
    chemin_epoque.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        lanceur.verifier_epoque(chemin_epoque)


def test_empreinte_parametres_sensible_aux_seuils():
    p = parametres.parametres_strategies()
    assert p["S1"]["ev_min"] == 0.03 and p["S3"]["beta"] == 3.0
    e1 = parametres.empreinte(p)
    p2 = json.loads(json.dumps(p, default=str))
    p2["S1"]["ev_min"] = 0.05
    assert parametres.empreinte(p2) != e1


def test_rapport_ne_compte_que_la_phase_officielle():
    def det(phase):
        return Detection(strategie="S1", evenement="kambi:k1", marche="1x2:Full Time",
                         selection="1", cote_prise=2.0, p_reference=0.52,
                         prise=True, mise_paper=10.0, phase=phase,
                         p_cloture_reference=0.55)
    dets = [det("test") for _ in range(5)] + [det("officiel")]
    b = rapport.analyser(dets)
    assert b["S1"]["prises"] == 1
    b_tout = rapport.analyser(dets, phase=None)
    assert b_tout["S1"]["prises"] == 6


# ---------- §C21 : couverture Pinnacle par ligues ----------

def test_ligues_pinnacle_suivent_les_chemins_kambi():
    compteur = {"football/france/ligue_2": 9, "football/netherlands/eredivisie": 7,
                "ice_hockey/nhl": 17, "football/malta/premier_league": 1}
    ligues = pinnacle.ligues_pour_chemins(compteur)
    assert 2037 in ligues and 1928 in ligues and 1456 in ligues
    assert set(pinnacle.LIGUES_DEFAUT) <= set(ligues)
    # Plafond respecté, grosses ligues servies d'abord
    beaucoup = {f"football/x{i}/y": 100 - i for i in range(60)}
    beaucoup.update({c: 50 for c in pinnacle.LIGUES_PAR_CHEMIN_KAMBI})
    assert len(pinnacle.ligues_pour_chemins(beaucoup)) <= pinnacle.MAX_LIGUES_PASSAGE


def test_kambi_parser_expose_le_chemin_de_ligue():
    from muse_paris.collecte.kambi import parser_liste
    payload = {"events": [{
        "event": {"id": 1, "englishName": "A - B", "start": "2026-12-20T20:00:00Z",
                  "sport": "FOOTBALL",
                  "path": [{"termKey": "football", "englishName": "Football"},
                           {"termKey": "france", "englishName": "France"},
                           {"termKey": "ligue_2", "englishName": "Ligue 2"}]},
        "betOffers": [{"id": 9, "criterion": {"englishLabel": "Full Time"},
                       "outcomes": [{"id": 3, "englishLabel": "1", "odds": 2100,
                                     "status": "OPEN"}]}]}]}
    rels = parser_liste(payload, "pmusportsfr")
    assert rels[0].extra["chemin"] == "football/france/ligue_2"
    assert rels[0].extra["ligue"] == "Ligue 2"


# ---------- clôtures et S2 compatibles avec l'archive dédupliquée ----------

def test_cloture_par_selection_archive_dedoublonnee():
    # Archive dédupliquée : chaque sélection a son dernier relevé à un
    # instant différent (la cote inchangée n'est pas réécrite).
    archive = [
        rel(sel="1", cote=2.10, releve_le="2026-12-20T17:00:00+00:00"),
        rel(sel="X", cote=3.30, releve_le="2026-12-20T19:30:00+00:00"),
        rel(sel="2", cote=3.50, releve_le="2026-12-20T19:45:00+00:00"),
    ]
    d = Detection(strategie="S1", evenement="kambi:k1", marche="1x2:Full Time",
                  selection="1", cote_prise=2.30, p_reference=0.5,
                  debut_evenement="2026-12-20T20:00:00Z", prise=True)
    n = cycle.capturer_clotures([d], archive, T0 + timedelta(hours=2))
    assert n == 1 and d.cotes_cloture == [2.10, 3.30, 3.50]


def test_cloture_refusee_si_archive_aveugle_avant_depart():
    archive = [
        rel(sel=s, cote=c, releve_le="2026-12-20T10:00:00+00:00")
        for s, c in (("1", 2.1), ("X", 3.3), ("2", 3.5))
    ]
    d = Detection(strategie="S1", evenement="kambi:k1", marche="1x2:Full Time",
                  selection="1", cote_prise=2.30, p_reference=0.5,
                  debut_evenement="2026-12-20T20:00:00Z", prise=True)
    assert cycle.capturer_clotures([d], archive, T0 + timedelta(hours=2)) == 0


def test_steam_serie_cumulative_sur_instantanes_partiels():
    # Après déduplication, le second instantané Polymarket ne contient
    # que le marché qui a bougé : la série doit rester complète.
    kambi = [rel(sel="1", cote=2.10, releve_le="2026-12-20T18:00:00+00:00")]
    poly = []
    for q, p in (("Will Arsenal win on 2026-12-20?", 0.45),
                 ("Will Arsenal vs. Chelsea end in a draw?", 0.28),
                 ("Will Chelsea win on 2026-12-20?", 0.27)):
        poly.append(rel(source="polymarket", ev="p1", nom="Arsenal vs. Chelsea",
                        marche=q, sel="Yes", cote=round(1 / p, 4),
                        releve_le="2026-12-20T18:00:00+00:00",
                        prix=p, fin="2026-12-20T20:00:00Z", liquidite=50000))
    poly.append(rel(source="polymarket", ev="p1", nom="Arsenal vs. Chelsea",
                    marche="Will Arsenal win on 2026-12-20?", sel="Yes",
                    cote=round(1 / 0.55, 4), releve_le="2026-12-20T18:15:00+00:00",
                    prix=0.55, fin="2026-12-20T20:00:00Z", liquidite=50000))
    dets = steam.detecter_steam(kambi, poly)
    assert any(d.prise for d in dets)


def test_appariement_prefiltre_rapide_et_exact():
    import time as _time

    from muse_paris.correspondance import apparier
    a, b = [], []
    for i in range(200):
        a.append(rel(ev=f"a{i}", nom=f"Equipe{i} - Rival{i}"))
        b.append(rel(source="pinnacle", ev=f"b{i}", nom=f"Equipe{i} - Rival{i}"))
    debut = _time.monotonic()
    res = apparier(a, b)
    duree = _time.monotonic() - debut
    assert len(res.appariements) == 200
    assert duree < 5.0, f"appariement trop lent : {duree:.1f} s"


def test_appariement_noms_sponsorises_basket():
    from muse_paris.correspondance import apparier
    a = [rel(ev="a1", nom="Happy Casa Brindisi - Fortitudo Lavoropiù Bologna")]
    b = [rel(source="pinnacle", ev="b1", nom="New Basket Brindisi - Fortitudo Bologna")]
    assert len(apparier(a, b).appariements) == 1


def test_appariement_pas_de_faux_positif_paris():
    from muse_paris.correspondance import apparier
    # Même adversaire, même horaire : PSG et Paris FC ne doivent pas se confondre.
    a = [rel(ev="a1", nom="Paris SG - Marseille")]
    b = [rel(source="pinnacle", ev="b1", nom="Paris FC - Marseille")]
    assert apparier(a, b).appariements == []


# ---------- §C22 : exploitation (santé, sauvegardes, disque) ----------

def test_sante_detecte_chute_de_volume_et_echecs(tmp_path):
    chemin = tmp_path / "sante.json"
    for _ in range(3):
        lanceur.maj_sante({"releves": {"kambi": 1000}, "erreurs": {}}, chemin)
    r = lanceur.maj_sante({"releves": {"kambi": 40}, "erreurs": {}}, chemin)
    assert any("chute de volume" in a for a in r["alertes"])
    for _ in range(3):
        r = lanceur.maj_sante({"releves": {}, "erreurs": {"pinnacle": "403"}}, chemin)
    assert any("pinnacle" in a and "échec" in a for a in r["alertes"])
    sante = json.loads(chemin.read_text())
    assert sante["pinnacle"]["echecs_consecutifs"] == 3


def test_sauvegarde_quotidienne_et_rotation(tmp_path):
    journal = tmp_path / "journal.jsonl"
    journal.write_text('{"x": 1}\n')
    dossier = tmp_path / "sauvegardes"
    faites = lanceur.sauvegarder(tmp_path / "releves.jsonl", journal,
                                 dossier, maintenant=T0)
    assert len(faites) == 1 and (dossier / "2026-12-20-journal.jsonl.gz").exists()
    # Idempotent le même jour
    assert lanceur.sauvegarder(tmp_path / "releves.jsonl", journal,
                               dossier, maintenant=T0) == []


def test_lanceur_saute_passage_si_disque_plein(tmp_path):
    lignes = []
    n = lanceur.boucle(intervalle_min=0.001, max_passages=1,
                       fonction_passage=lambda a, j, phase="test": {},
                       dormir=lambda s: None, journaliser=lignes.append,
                       chemin_sante=tmp_path / "sante.json",
                       dossier_sauvegardes=tmp_path / "sauv",
                       espace_libre=lambda p: 0)
    assert n == 1 and "disque" in lignes[0]["erreur_passage"]


# ---------- passage complet : phases isolées ----------

def _passage_faux(monkeypatch, tmp_path, phase):
    """Passage complet avec collecteurs factices (aucun réseau)."""
    from muse_paris.collecte import pinnacle as pinn_mod

    kambi_rels = [
        rel(sel="1", cote=2.30, chemin="football/england/premier_league"),
        rel(sel="X", cote=3.40, chemin="football/england/premier_league"),
        rel(sel="2", cote=3.60, chemin="football/england/premier_league"),
    ]
    pinn_rels = []
    for designation, sel, cote in (("home", "Arsenal", 1.95),
                                   ("draw", "Draw", 3.50),
                                   ("away", "Chelsea", 3.90)):
        pinn_rels.append(rel(source="pinnacle", ev="p9", sel=sel, cote=cote,
                             designation=designation, period=0, isAlternate=False))
    monkeypatch.setattr(cycle.kambi, "collecter_multi",
                        lambda op, ouvrir=None: list(kambi_rels))
    # Books FR : coupés dans ce test (aucun réseau)
    for book in ("winamax", "betclic", "unibet"):
        try:
            module = __import__(f"muse_paris.collecte.{book}", fromlist=["collecter"])
        except ImportError:
            continue
        monkeypatch.setattr(module, "collecter",
                            lambda ouvrir=None: (_ for _ in ()).throw(
                                cycle.CollecteError("book coupé (test)")))
    monkeypatch.setattr(pinn_mod, "collecter_multi",
                        lambda ligues=None, ouvrir=None, periodes=None: list(pinn_rels))
    monkeypatch.setattr(cycle.polymarket, "collecter",
                        lambda **kw: (_ for _ in ()).throw(
                            cycle.CollecteError("polymarket coupé (test)")))
    monkeypatch.setattr(cycle.pmu, "collecter_prochaine_detaille",
                        lambda ouvrir=None: (_ for _ in ()).throw(
                            cycle.CollecteError("pmu coupé (test)")))
    archive = tmp_path / "releves.jsonl"
    journal = tmp_path / "journal.jsonl"
    resume = cycle.passage(archive, journal, profondeur=False,
                           avec_resultats=False, phase=phase)
    return resume, Journal(journal)


def test_passage_phases_isolees(monkeypatch, tmp_path):
    resume_test, journal = _passage_faux(monkeypatch, tmp_path, "test")
    assert resume_test["detections"] > 0
    prises_test = [d for d in journal.lire() if d.prise]
    assert prises_test, "le passage de test doit produire des prises"
    assert all(d.phase == "test" for d in journal.lire())
    # Passage officiel sur le même journal : les prises de test ne
    # bloquent pas les prises officielles (déduplication par phase).
    resume_off, journal = _passage_faux(monkeypatch, tmp_path, "officiel")
    prises_off = [d for d in journal.lire() if d.prise and d.phase == "officiel"]
    assert prises_off
    assert resume_off["bankroll_paper"] == 1000.0   # bankroll officielle vierge
    # Second passage officiel : déduplication active dans la phase
    resume_off2, _ = _passage_faux(monkeypatch, tmp_path, "officiel")
    assert resume_off2["detections"] == 0 and resume_off2["doublons_ignores"] > 0


def test_passage_journalise_les_rejets_de_sanite(monkeypatch, tmp_path):
    resume, _ = _passage_faux(monkeypatch, tmp_path, "test")
    # Ajoute un relevé aberrant côté Kambi et repasse
    from muse_paris.collecte import pinnacle as pinn_mod
    mauvais = rel(sel="1", cote=float("nan"))
    monkeypatch.setattr(cycle.kambi, "collecter_multi",
                        lambda op, ouvrir=None: [mauvais])
    resume2 = cycle.passage(tmp_path / "releves.jsonl", tmp_path / "journal.jsonl",
                            profondeur=False, avec_resultats=False, phase="test")
    assert resume2["rejets"]["kambi"] == 1
    rejets = (tmp_path / "rejets.jsonl").read_text().splitlines()
    assert json.loads(rejets[-1])["source"] == "kambi"
    assert "cote" in json.loads(rejets[-1])["motif"]


def test_pmu_sans_course_a_venir_n_est_pas_une_panne(monkeypatch):
    """La nuit, aucune course à venir : sentinel sans_course, pas d'erreur
    (sinon fausses alertes de santé chaque nuit)."""
    from muse_paris.collecte import pmu

    programme = {"programme": {"reunions": [{"numOfficiel": 1, "courses": [
        {"numReunion": 1, "numOrdre": 1, "libelle": "Course passée",
         "heureDepart": 1_700_000_000_000}]}]}}
    monkeypatch.setattr(pmu, "get_json", lambda *a, **k: programme)
    detail = pmu.collecter_prochaine_detaille(
        maintenant=datetime(2026, 12, 12, 22, 0, tzinfo=timezone.utc))
    assert detail["sans_course"] is True and detail["releves"] == []


def test_totaux_equipe_ne_sont_pas_des_totaux_de_match():
    """§C23 : « Plus / Moins But(s) - <équipe> » (Unibet), marchés
    combinés Betclic et suffixes Winamax ne doivent jamais devenir
    le Total du match — sinon fausses values fabriquées."""
    from muse_paris.collecte import betclic, unibet, winamax

    assert unibet._nom_marche("Plus / Moins 2.5 But(s)", 2) == "Total"
    assert unibet._nom_marche("Plus / Moins 224.5 Point(s)", 2) == "Total"
    assert unibet._nom_marche("Plus / Moins But(s) - Bayern Munich 1,5", 2) != "Total"
    assert unibet._nom_marche("Plus / Moins Tirs cadrés", 2) != "Total"
    assert unibet._nom_marche("Plus / Moins 55.5 Point(s) - QT", 2) != "Total"

    assert betclic._nom_marche("Nombre total de buts", 2) == "Total"
    assert betclic._nom_marche("Résultat & Nombre total de buts", 6) != "Total"
    assert betclic._nom_marche("1ère mi-temps (seule) - Résultat & Nombre total de buts", 6) != "Total"

    assert winamax._nom_marche({"betTypeName": "Nombre de buts", "template": "OverUnder"}, 2) == "Total"
    assert winamax._nom_marche({"betTypeName": "Nombre de buts - Brest", "template": "OverUnder"}, 2) != "Total"


def test_plafonds_ev_s2_s4_contre_erreurs_de_correspondance():
    """§C23 : une EV énorme est une erreur de mapping, pas une value."""
    from muse_paris.strategies import signal_longshot, signal_steam

    # Favori 1.72 avec p_ref 0.749 -> EV 28,8 % : refusé par le plafond.
    assert not signal_longshot(1.72, 0.749).prise
    assert signal_longshot(1.72, 0.62).prise  # EV 6,6 % : pris
    # Steam : référence 2.10 -> 1.90 (chute > 4 %), book à 2.60 (EV ~35 %).
    assert not signal_steam(2.10, 1.90, 0.52, 2.60).prise
    assert signal_steam(2.10, 1.90, 0.52, 2.05).prise  # EV 6,6 % : pris


def test_get_json_incomplete_read_retry_puis_echec_propre():
    import http.client
    from muse_paris.collecte.http import CollecteError, get_json

    class Reponse:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): raise http.client.IncompleteRead(b"partiel")

    appels = {"n": 0}
    def ouvrir(req, timeout=None):
        appels["n"] += 1
        return Reponse()

    try:
        get_json("https://exemple.invalid/x.json", ouvrir=ouvrir,
                 pause=lambda s: None)
        raise AssertionError("devait lever CollecteError")
    except CollecteError:
        pass
    assert appels["n"] == 2
