"""§C32 : mémoire bornée — flux journal/archive, équivalences."""
import json
from datetime import datetime, timezone

from muse_paris.collecte.base import Releve, compacter_archive, lire_releves_cibles
from muse_paris.cycle import capturer_clotures_reference
from muse_paris.journal import Detection, Journal

MAINTENANT = datetime(2026, 12, 14, 11, 0, tzinfo=timezone.utc)


def _det(**kw):
    base = dict(strategie="S1", evenement="kambi:ev1", marche="1x2:Full Time",
                selection="1", cote_prise=2.0, p_reference=0.5, prise=True,
                mise_paper=10.0, phase="officiel",
                debut_evenement="2026-12-14T10:00:00+00:00",
                detecte_le="2026-12-14T08:00:00+00:00")
    base.update(kw)
    return Detection(**base)


def test_reecrire_preserve_les_autres_lignes(tmp_path):
    chemin = tmp_path / "journal.jsonl"
    j = Journal(chemin)
    j.ajouter_lot([_det(), _det(evenement="kambi:ev2")])
    with chemin.open("a", encoding="utf-8") as f:
        f.write("ligne illisible {pas json\n")
    avant = chemin.read_text(encoding="utf-8").splitlines()
    flux = list(j.lire_flux())
    assert [i for i, _ in flux] == [0, 1]
    d = flux[0][1]
    d.resultat = "gagne"
    j.reecrire({0: d})
    apres = chemin.read_text(encoding="utf-8").splitlines()
    assert apres[1] == avant[1]            # intacte, octet pour octet
    assert apres[2] == avant[2]            # illisible préservée
    assert json.loads(apres[0])["resultat"] == "gagne"


def test_releves_cibles_equivalent_filtre_complet(tmp_path):
    chemin = tmp_path / "releves.jsonl"
    rels = [Releve(source="pinnacle", evenement_id=f"ev{i}", evenement="A - B",
                   marche="1x2", selection="1", cote=2.0,
                   releve_le="2026-12-14T09:00:00+00:00") for i in range(5)]
    with chemin.open("w", encoding="utf-8") as f:
        for r in rels:
            from dataclasses import asdict
            f.write(json.dumps(asdict(r)) + "\n")
    cibles = lire_releves_cibles(chemin, {"ev1", "ev3"})
    assert sorted(r.evenement_id for r in cibles) == ["ev1", "ev3"]


def test_cloture_reference_avec_releve_ancien(tmp_path):
    # Le cas que la réduction de fenêtre aurait cassé : dernier état
    # de référence vieux de 4 jours (prix inchangé depuis).
    d = _det(evenement_reference="ref1", reference_source="pinnacle")
    rels = [Releve(source="pinnacle", evenement_id="ref1", evenement="A - B",
                   marche="Full Time", selection=sel, cote=cote,
                   releve_le="2026-12-10T09:00:00+00:00",
                   debut_evenement="2026-12-14T10:00:00+00:00",
                   extra={"designation": des, "period": 0})
            for sel, cote, des in (("A", 2.0, "home"), ("Draw", 3.4, "draw"),
                                   ("B", 3.8, "away"))]
    chemin = tmp_path / "releves.jsonl"
    with chemin.open("w", encoding="utf-8") as f:
        from dataclasses import asdict
        for r in rels:
            f.write(json.dumps(asdict(r)) + "\n")
    cibles = lire_releves_cibles(chemin, {"ref1"})
    n = capturer_clotures_reference([d], cibles, maintenant=MAINTENANT)
    assert n == 1 and d.p_cloture_reference is not None


def test_compactage_garde_pmu_ancien(tmp_path):
    chemin = tmp_path / "releves.jsonl"
    lignes = [
        {"source": "pmu", "releve_le": "2026-11-01T10:00:00+00:00"},
        {"source": "kambi", "releve_le": "2026-11-01T10:00:00+00:00"},
        {"source": "kambi", "releve_le": "2026-12-14T10:00:00+00:00"},
    ]
    chemin.write_text("\n".join(json.dumps(x) for x in lignes) + "\n",
                      encoding="utf-8")
    compacter_archive(chemin, jours=5.0)
    reste = [json.loads(x) for x in chemin.read_text().splitlines()]
    assert [r["source"] for r in reste] == ["pmu", "kambi"]
    assert reste[1]["releve_le"].startswith("2026-12-14")
