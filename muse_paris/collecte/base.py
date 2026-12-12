"""Format commun des relevés de cotes collectés.

Chaque adaptateur produit des ``Releve`` : une cote observée à un instant,
avec son horodatage de réception et, quand la source le fournit,
l'horodatage du dernier changement côté source. C'est ce format qui
alimente ensuite l'archive de cotes et, après correspondance des marchés,
le journal paper (``muse_paris/journal.py``).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path


def maintenant_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Releve:
    """Une cote observée chez une source, à un instant donné."""

    source: str                      # ex. "kambi:svenskaspel", "polymarket", "pmu"
    evenement_id: str
    evenement: str                   # ex. "Martin Landaluce - Rei Sakamoto"
    marche: str                      # ex. "Match Odds", "Total Games", "turf:simple_gagnant"
    selection: str                   # ex. "Martin Landaluce", "Over", "cheval:7"
    cote: float                      # cote décimale (> 1) ou rapport probable turf
    debut_evenement: str | None = None
    ligne: float | None = None       # handicap / total (ex. 23.5)
    statut: str = "OPEN"
    modifie_le: str | None = None    # horodatage source du dernier changement
    releve_le: str = field(default_factory=maintenant_iso)
    extra: dict = field(default_factory=dict)  # champs source utiles (ids, masse…)

    def valider(self) -> None:
        if not isinstance(self.cote, (int, float)) or self.cote <= 1.0:
            raise ValueError(f"cote invalide : {self.cote!r}")
        if not self.source or not self.evenement_id:
            raise ValueError("source et evenement_id requis")


def ecrire_releves(releves: list[Releve], chemin: str | Path) -> int:
    """Ajoute des relevés à une archive JSONL (append-only). Rend le nombre écrit."""
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with chemin.open("a", encoding="utf-8") as f:
        for r in releves:
            r.valider()
            f.write(json.dumps(asdict(r), ensure_ascii=False) + "\n")
            n += 1
    return n
