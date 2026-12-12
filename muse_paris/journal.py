"""Journal de paper trading : la mémoire du projet.

Principe non négociable : on journalise TOUTES les détections, y compris
celles rejetées (avec le motif). Ne garder que les paris « pris » fausse
la mesure du volume et de la CLV (biais de sélection).

Format : JSONL (une ligne JSON par détection), append-only. Chaque ligne
porte les horodatages de détection et de clôture pour pouvoir exclure les
clôtures figées ou lues trop tôt.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path


def _maintenant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Detection:
    """Une détection de pari (prise ou rejetée)."""

    strategie: str
    evenement: str                 # ex. "football:PSG-OM:2026-12-20"
    marche: str                    # ex. "1X2", "TOTAL_2.5", "turf:simple_gagnant"
    selection: str                 # ex. "domicile", "cheval:7"
    cote_prise: float              # cote du bookmaker visé au moment de la détection
    p_reference: float             # probabilité juste de la référence (devig)
    detecte_le: str = field(default_factory=_maintenant)
    debut_evenement: str | None = None
    cote_reference: float | None = None     # cote brute de la référence (ex. Pinnacle)
    age_prix_reference_s: float | None = None
    prise: bool = False                     # True si le pari paper est pris
    motif_rejet: str | None = None          # obligatoire si prise=False
    mise_paper: float = 0.0
    # Remplis après coup :
    cotes_cloture: list[float] | None = None
    indice_cloture: int | None = None
    cloture_lue_le: str | None = None
    resultat: str | None = None             # "gagne" | "perdu" | "rembourse"

    def valider(self) -> None:
        if not self.prise and not self.motif_rejet:
            raise ValueError("un rejet exige un motif_rejet")
        if self.cote_prise <= 1.0:
            raise ValueError("cote_prise > 1 requis")
        if not 0.0 < self.p_reference < 1.0:
            raise ValueError("p_reference dans (0, 1) requis")

    @property
    def ev(self) -> float:
        return self.p_reference * self.cote_prise - 1.0

    @property
    def clv(self) -> float | None:
        """CLV vs clôture deviggée, None si la clôture n'est pas encore lue."""
        if self.cotes_cloture is None or self.indice_cloture is None:
            return None
        from .clv import clv_ev
        return clv_ev(self.cote_prise, self.cotes_cloture, self.indice_cloture)

    @property
    def profit_paper(self) -> float | None:
        if self.resultat is None or not self.prise:
            return None
        if self.resultat == "gagne":
            return round(self.mise_paper * (self.cote_prise - 1.0), 2)
        if self.resultat == "perdu":
            return -self.mise_paper
        return 0.0  # remboursé


class Journal:
    """Journal JSONL append-only."""

    def __init__(self, chemin: str | Path):
        self.chemin = Path(chemin)
        self.chemin.parent.mkdir(parents=True, exist_ok=True)

    def ajouter(self, detection: Detection) -> None:
        detection.valider()
        with self.chemin.open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(detection), ensure_ascii=False) + "\n")

    def lire(self) -> list[Detection]:
        if not self.chemin.exists():
            return []
        out = []
        for ligne in self.chemin.read_text(encoding="utf-8").splitlines():
            ligne = ligne.strip()
            if ligne:
                out.append(Detection(**json.loads(ligne)))
        return out

    def bilan(self, strategie: str | None = None) -> dict:
        """Bilan par stratégie : volume, CLV, ROI paper (descriptif)."""
        from .clv import bilan_clv

        dets = [d for d in self.lire() if strategie is None or d.strategie == strategie]
        prises = [d for d in dets if d.prise]
        clvs = [d.clv for d in prises if d.clv is not None]
        profits = [d.profit_paper for d in prises if d.profit_paper is not None]
        mises = sum(d.mise_paper for d in prises if d.profit_paper is not None)
        return {
            "detections": len(dets),
            "prises": len(prises),
            "rejetees": len(dets) - len(prises),
            "clv": bilan_clv(clvs),
            "profit_paper": round(sum(profits), 2) if profits else None,
            "roi_paper": (sum(profits) / mises) if mises > 0 else None,
        }
