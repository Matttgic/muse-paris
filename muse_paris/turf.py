"""S3 — Mesure de la dérive des pools PMU (turf).

La question de S3 : un avantage repéré au rapport probable à T-2
survit-il à l'argent tardif ? On le mesure en comparant, cheval par
cheval, les rapports probables relevés à différents horizons avant le
départ (T-10, T-5, T-2, T-1 minutes) au rapport final (dernier relevé
avant départ, ou rapport définitif pour le gagnant).

Définitions (figées ici, avant mesure) :
- ``derive`` d'un cheval entre deux horizons : rapport_final /
  rapport_horizon - 1. Négative = le rapport a baissé (l'argent tardif
  est allé sur ce cheval), positive = il a monté.
- ``retention`` d'un avantage : pour un pari pris au rapport R_T2 avec
  probabilité modèle p, l'EV à T-2 vaut p*R_T2 - 1 et l'EV finale
  p*R_final - 1 ; la rétention est EV_finale / EV_T2. Le critère
  pré-enregistré de S3 : rétention médiane >= 50 % sur >= 500 paris.
- Sans modèle (phase de mesure pure), on rapporte la distribution des
  dérives : médiane, part de chevaux dont le rapport baisse de plus de
  10 %, et croissance de la masse du pool entre horizons (l'argent
  tardif en volume).

Tout est fonction pure sur des ``Releve`` PMU (citations ou
participants) : testable sur fixtures, sans réseau.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import datetime

from .collecte.base import Releve

HORIZONS_MIN = (10, 5, 2, 1)


def _instant(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None


@dataclass
class InstantaneCheval:
    course: str
    selection: str
    rapports: dict[int, float]      # horizon minutes -> rapport probable
    rapport_final: float | None     # dernier relevé avant départ
    rapport_definitif: float | None  # dividende officiel (gagnant seulement)
    masse_par_horizon: dict[int, float]


def _minutes_avant_depart(releve: Releve) -> float | None:
    depart = _instant(releve.debut_evenement)
    releve_le = _instant(releve.modifie_le) or _instant(releve.releve_le)
    if depart is None or releve_le is None:
        return None
    return (depart - releve_le).total_seconds() / 60.0


def instantanes(releves: list[Releve],
                horizons: tuple[int, ...] = HORIZONS_MIN) -> list[InstantaneCheval]:
    """Rapports par cheval aux horizons demandés, depuis l'archive PMU.

    Pour chaque horizon H, on retient le relevé le plus proche de H
    minutes avant le départ parmi ceux à >= H - 0,5 min (on ne « voit »
    jamais un relevé postérieur à l'horizon : pas de fuite du futur).
    Les rapports définitifs (statut DEFINITIF) sont attachés à part.
    """
    par_cheval: dict[tuple[str, str], list[Releve]] = {}
    definitifs: dict[tuple[str, str], float] = {}
    for r in releves:
        if not r.source.startswith("pmu"):
            continue
        if r.statut == "DEFINITIF" or r.marche.endswith(":definitif"):
            definitifs[(r.evenement_id, r.selection)] = r.cote
            continue
        par_cheval.setdefault((r.evenement_id, r.selection), []).append(r)
    out: list[InstantaneCheval] = []
    for (course, selection), rels in sorted(par_cheval.items()):
        points = []
        for r in rels:
            m = _minutes_avant_depart(r)
            if m is not None and m >= -0.5:
                points.append((m, r))
        if not points:
            continue
        points.sort(key=lambda x: x[0])
        rapports: dict[int, float] = {}
        masses: dict[int, float] = {}
        for h in horizons:
            candidats = [(m, r) for m, r in points if m >= h - 0.5]
            if candidats:
                m, r = min(candidats, key=lambda x: x[0])
                rapports[h] = r.cote
                masse = r.extra.get("masse_centimes")
                if isinstance(masse, (int, float)):
                    masses[h] = float(masse)
        rapport_final = points[0][1].cote     # relevé le plus proche du départ
        out.append(InstantaneCheval(
            course=course, selection=selection, rapports=rapports,
            rapport_final=rapport_final,
            rapport_definitif=definitifs.get((course, selection)),
            masse_par_horizon=masses,
        ))
    return out


def derive(rapport_horizon: float, rapport_final: float) -> float:
    """Dérive relative : rapport_final / rapport_horizon - 1."""
    if rapport_horizon <= 1.0:
        raise ValueError("rapport_horizon > 1 requis")
    return rapport_final / rapport_horizon - 1.0


def retention(p_modele: float, rapport_t2: float, rapport_final: float) -> float | None:
    """Part de l'EV à T-2 conservée au rapport final (None si EV T-2 <= 0)."""
    ev_t2 = p_modele * rapport_t2 - 1.0
    if ev_t2 <= 0:
        return None
    return (p_modele * rapport_final - 1.0) / ev_t2


def bilan_derive(snaps: list[InstantaneCheval], horizon: int = 2) -> dict:
    """Distribution des dérives horizon -> final, et croissance de masse."""
    derives = [derive(s.rapports[horizon], s.rapport_final)
               for s in snaps if horizon in s.rapports and s.rapport_final]
    croissances = []
    for s in snaps:
        if horizon in s.masse_par_horizon and s.masse_par_horizon:
            masse_finale = s.masse_par_horizon[min(s.masse_par_horizon)]
            if s.masse_par_horizon[horizon] > 0:
                croissances.append(masse_finale / s.masse_par_horizon[horizon] - 1.0)
    if not derives:
        return {"n": 0, "horizon_min": horizon, "derive_mediane": None,
                "part_baisse_10pct": None, "croissance_masse_mediane": None}
    return {
        "n": len(derives),
        "horizon_min": horizon,
        "derive_mediane": round(statistics.median(derives), 4),
        "derive_moyenne": round(statistics.fmean(derives), 4),
        "part_baisse_10pct": round(sum(1 for d in derives if d < -0.10) / len(derives), 4),
        "part_hausse_10pct": round(sum(1 for d in derives if d > 0.10) / len(derives), 4),
        "croissance_masse_mediane": (round(statistics.median(croissances), 4)
                                     if croissances else None),
    }
