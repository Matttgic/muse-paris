"""§C27 : gardes S3 — masse inconnue et fenêtre de détection T-2."""
from datetime import datetime, timedelta, timezone

from muse_paris.cycle import detections_turf
from muse_paris.rapport import analyser

DEPART = "2026-12-20T20:00:00Z"
T_MOINS_2 = datetime(2026, 12, 20, 19, 58, tzinfo=timezone.utc)


def _parts():
    return [{"num": i, "musique": "1a1a1a" if i == 3 else "9a9a",
             "courses": 30, "victoires": 10 if i == 3 else 0,
             "gains_carriere": 500000 if i == 3 else 10000, "age": 5,
             "rapport": 5.0 if i == 3 else 4.0} for i in range(1, 8)]


def test_masse_inconnue_rejette():
    dets = detections_turf(_parts(), "20122026-R1C1", "Prix", DEPART,
                           masse_centimes=None, maintenant=T_MOINS_2)
    assert all(not d.prise for d in dets)
    assert any("masse de pool inconnue" in (d.motif_rejet or "")
               for d in dets)


def test_apres_depart_rejette():
    dets = detections_turf(_parts(), "20122026-R1C1", "Prix", DEPART,
                           masse_centimes=2_000_000,
                           maintenant=T_MOINS_2 + timedelta(minutes=5))
    assert all(not d.prise for d in dets)
    assert any("après l'heure de départ" in (d.motif_rejet or "")
               for d in dets)


def test_trop_tot_rejette():
    dets = detections_turf(_parts(), "20122026-R1C1", "Prix", DEPART,
                           masse_centimes=2_000_000,
                           maintenant=T_MOINS_2 - timedelta(hours=4))
    assert all(not d.prise for d in dets)
    assert any("trop tôt" in (d.motif_rejet or "") for d in dets)


def test_a_t_moins_2_avec_masse_prise_possible():
    dets = detections_turf(_parts(), "20122026-R1C1", "Prix", DEPART,
                           masse_centimes=2_000_000, maintenant=T_MOINS_2)
    assert any(d.prise for d in dets)


def test_rapport_sous_epoque_s3():
    dets = detections_turf(_parts(), "20122026-R1C1", "Prix", DEPART,
                           masse_centimes=2_000_000, maintenant=T_MOINS_2)
    for d in dets:
        d.phase = "officiel"
        d.detecte_le = "2026-12-13T11:00:00+00:00"
    bilan = analyser(dets, phase="officiel",
                     s3_depuis="2026-12-14T00:00:00+00:00")
    assert bilan.get("S3", {}).get("n_prises", 0) == 0
