"""§C30 : cache d'archive incrémental, fenêtre steam, équivalence."""
import json
from dataclasses import asdict

from muse_paris.collecte.base import CacheArchive, Releve, lire_releves
from muse_paris.cycle import _fenetre_steam


def _rel(i, releve_le="2026-12-13T10:00:00+00:00", cote=2.0):
    return Releve(source="kambi", evenement_id=f"e{i}", evenement=f"A{i} - B{i}",
                  marche="1x2", selection="1", cote=cote, releve_le=releve_le)


def _ecrire(chemin, rels):
    with open(chemin, "a", encoding="utf-8") as f:
        for r in rels:
            f.write(json.dumps(asdict(r)) + "\n")


def test_cache_equivalent_lecture_complete(tmp_path):
    chemin = tmp_path / "releves.jsonl"
    _ecrire(chemin, [_rel(i) for i in range(5)])
    cache = CacheArchive()
    a = cache.lire(chemin)
    _ecrire(chemin, [_rel(i) for i in range(5, 9)])
    b = cache.lire(chemin)
    ref = lire_releves(chemin)
    assert [r.evenement_id for r in b] == [r.evenement_id for r in ref]
    assert len(a) == 5 and len(b) == 9


def test_cache_ligne_partielle_non_consommee(tmp_path):
    chemin = tmp_path / "releves.jsonl"
    _ecrire(chemin, [_rel(1)])
    cache = CacheArchive()
    assert len(cache.lire(chemin)) == 1
    with open(chemin, "a", encoding="utf-8") as f:
        f.write('{"source": "kambi", "evenement_id": "e2"')  # pas de \n
    assert len(cache.lire(chemin)) == 1
    with open(chemin, "a", encoding="utf-8") as f:
        f.write(', "evenement": "A2 - B2", "marche": "1x2", "selection": "1",'
                ' "cote": 2.1, "releve_le": "2026-12-13T10:01:00+00:00"}\n')
    assert len(cache.lire(chemin)) == 2


def test_cache_compactage_force_relecture(tmp_path):
    chemin = tmp_path / "releves.jsonl"
    _ecrire(chemin, [_rel(i) for i in range(6)])
    cache = CacheArchive()
    assert len(cache.lire(chemin)) == 6
    chemin.write_text("")  # compactage simulé : taille rétrécie
    _ecrire(chemin, [_rel(99)])
    out = cache.lire(chemin)
    assert [r.evenement_id for r in out] == ["e99"]


def test_fenetre_steam_graine_et_recents():
    vieux = _rel(1, releve_le="2026-12-10T10:00:00+00:00", cote=1.9)
    vieux2 = _rel(1, releve_le="2026-12-11T10:00:00+00:00", cote=1.8)
    recent = _rel(2, releve_le="2999-01-01T00:00:00+00:00")
    out = _fenetre_steam([vieux, vieux2, recent], heures=24.0)
    ids = [(r.evenement_id, r.cote) for r in out]
    assert ("e1", 1.8) in ids          # graine = dernier état avant fenêtre
    assert ("e1", 1.9) not in ids
    assert ("e2", 2.0) in ids
