"""Journal de paper trading : la mémoire du projet.

Principe non négociable : on journalise TOUTES les détections, y compris
celles rejetées (avec le motif). Ne garder que les paris « pris » fausse
la mesure du volume et de la CLV (biais de sélection).

Format : JSONL (une ligne JSON par détection), append-only. Chaque ligne
porte les horodatages de détection et de clôture pour pouvoir exclure les
clôtures figées ou lues trop tôt.

Schéma et phases (audit pré-lancement, CRITIQUE.md §C19) :
- Chaque détection porte ``version_schema``. La lecture tolère les
  lignes d'anciennes versions (champs manquants = défauts), les champs
  inconnus (versions futures) et les lignes tronquées (crash en pleine
  écriture) : un journal illisible après un crash serait une perte
  totale de la mesure, la lecture ne doit jamais planter.
- Chaque détection porte ``phase`` : « test » (passages de mise au
  point) ou « officiel » (comptage de validation, après le go de Matt
  et l'initialisation de l'époque, voir lanceur.py). Les détections de
  test ne contaminent ni les compteurs, ni la déduplication, ni la
  bankroll du comptage officiel. Les lignes antérieures à ce champ
  sont des lignes de test : c'est le défaut.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

VERSION_SCHEMA = 2
PHASES = ("test", "officiel")


def _maintenant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Detection:
    """Une détection de pari (prise ou rejetée)."""

    strategie: str
    evenement: str                 # ex. "kambi:1027973790", "pmu:12122026-R1C1"
    marche: str                    # ex. "1x2:Full Time", "totaux:Total Goals@2.5"
    selection: str                 # ex. "1", "Over", "cheval:7"
    cote_prise: float              # cote du bookmaker visé au moment de la détection
    p_reference: float             # probabilité juste de la référence (devig)
    detecte_le: str = field(default_factory=_maintenant)
    debut_evenement: str | None = None
    cote_reference: float | None = None     # cote brute de la référence (ex. Pinnacle)
    age_prix_reference_s: float | None = None
    prise: bool = False                     # True si le pari paper est pris
    motif_rejet: str | None = None          # obligatoire si prise=False
    mise_paper: float = 0.0
    # Référence ayant servi à la détection (v0.4) : la CLV n'a de sens
    # que si l'on sait contre quel marché elle est mesurée.
    reference_source: str = "polymarket"    # "pinnacle" | "polymarket" | "modele_turf"
    evenement_reference: str | None = None  # evenement_id côté référence
    # Schéma v2 (pré-lancement) : version et phase de comptage.
    version_schema: int = VERSION_SCHEMA
    phase: str = "test"                     # "test" | "officiel"
    # Remplis après coup :
    cotes_cloture: list[float] | None = None        # clôture du book visé
    indice_cloture: int | None = None
    cloture_lue_le: str | None = None
    # Clôture de la RÉFÉRENCE sharp (critère principal, voir CRITIQUE.md §C1) :
    # probabilité juste de la sélection à la clôture de la référence.
    p_cloture_reference: float | None = None
    cloture_reference_lue_le: str | None = None
    # §C34 : âge (min) du dernier relevé de référence avant le début.
    # Au-delà de AGE_CLOTURE_REFERENCE_MAX_MIN, la « clôture » est un
    # état périmé (ex. panne Pinnacle) : la valeur est conservée mais
    # ne compte plus comme CLV de référence.
    age_cloture_reference_min: float | None = None
    resultat: str | None = None             # "gagne" | "perdu" | "rembourse"
    resultat_le: str | None = None          # horodatage de rattachement du résultat

    def valider(self) -> None:
        if not self.prise and not self.motif_rejet:
            raise ValueError("un rejet exige un motif_rejet")
        if not isinstance(self.cote_prise, (int, float)) \
                or not math.isfinite(self.cote_prise) or self.cote_prise <= 1.0:
            raise ValueError("cote_prise finie > 1 requise")
        if not isinstance(self.p_reference, (int, float)) \
                or not math.isfinite(self.p_reference) \
                or not 0.0 < self.p_reference < 1.0:
            raise ValueError("p_reference finie dans (0, 1) requise")
        if self.phase not in PHASES:
            raise ValueError(f"phase inconnue : {self.phase!r}")

    @property
    def ev(self) -> float:
        return self.p_reference * self.cote_prise - 1.0

    @property
    def clv(self) -> float | None:
        """CLV vs clôture deviggée DU BOOK VISÉ.

        Mesure secondaire : battre la clôture du book récréatif ne prouve
        pas un edge contre le marché sharp (voir docs/CRITIQUE.md §C1).
        """
        if self.cotes_cloture is None or self.indice_cloture is None:
            return None
        from .clv import clv_ev
        return clv_ev(self.cote_prise, self.cotes_cloture, self.indice_cloture)

    AGE_CLOTURE_REFERENCE_MAX_MIN = 45.0

    @property
    def cloture_reference_perimee(self) -> bool:
        return (self.age_cloture_reference_min is not None
                and self.age_cloture_reference_min
                > self.AGE_CLOTURE_REFERENCE_MAX_MIN)

    @property
    def clv_reference(self) -> float | None:
        """CLV vs clôture de la RÉFÉRENCE sharp : le critère principal.

        p_cloture_reference * cote_prise - 1. None si la clôture de la
        référence n'a pas été capturée (archive trop courte, événement
        non apparié à la clôture).
        """
        if self.p_cloture_reference is None or self.cloture_reference_perimee:
            return None
        return self.p_cloture_reference * self.cote_prise - 1.0

    @property
    def clv_principale(self) -> float | None:
        """CLV de jugement : référence si disponible, sinon book (à signaler)."""
        return self.clv_reference if self.clv_reference is not None else self.clv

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
    """Journal JSONL append-only, lecture tolérante."""

    def __init__(self, chemin: str | Path):
        self.chemin = Path(chemin)
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        self.lignes_illibles = 0      # lignes sautées à la dernière lecture

    def ajouter(self, detection: Detection) -> None:
        detection.valider()
        with self.chemin.open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(detection), ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def ajouter_lot(self, detections: list[Detection]) -> None:
        """Ajoute un lot de détections avec un seul fsync.

        Un fsync par détection coûtait des minutes par passage
        (milliers de détections). Le lot est l'unité de durabilité :
        un crash pendant le lot peut perdre ses dernières lignes,
        que la lecture tolérante saute et que le passage suivant
        re-détecte (mêmes relevés d'archive, déduplication par cote).
        """
        if not detections:
            return
        for d in detections:
            d.valider()
        with self.chemin.open("a", encoding="utf-8") as f:
            for d in detections:
                f.write(json.dumps(asdict(d), ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def lire(self) -> list[Detection]:
        """Lit les détections ; saute (et compte) les lignes illisibles.

        Tolère : ligne tronquée, JSON invalide, champs inconnus
        (schéma futur), champs manquants (schéma passé). Une ligne
        structurellement invalide est sautée, jamais fatale.
        """
        self.lignes_illibles = 0
        if not self.chemin.exists():
            return []
        champs = set(Detection.__dataclass_fields__)
        out: list[Detection] = []
        for ligne in self.chemin.read_text(encoding="utf-8", errors="replace").splitlines():
            ligne = ligne.strip()
            if not ligne:
                continue
            try:
                data = json.loads(ligne)
                if not isinstance(data, dict):
                    raise ValueError("ligne non-objet")
                det = Detection(**{k: v for k, v in data.items() if k in champs})
                det.valider()
            except (json.JSONDecodeError, TypeError, ValueError):
                self.lignes_illibles += 1
                continue
            out.append(det)
        return out

    def lire_flux(self):
        """Itère (index_ligne, Detection) sans tout charger (§C32).

        L'index est le numéro de ligne physique (0-based), lignes
        vides et illisibles comprises : c'est la clé de `reecrire`.
        """
        self.lignes_illibles = 0
        if not self.chemin.exists():
            return
        champs = set(Detection.__dataclass_fields__)
        with self.chemin.open(encoding="utf-8") as f:
            for index, ligne in enumerate(f):
                ligne = ligne.strip()
                if not ligne:
                    continue
                try:
                    data = json.loads(ligne)
                    if not isinstance(data, dict):
                        raise ValueError("ligne non-objet")
                    det = Detection(**{k: v for k, v in data.items()
                                       if k in champs})
                    det.valider()
                except (json.JSONDecodeError, TypeError, ValueError):
                    self.lignes_illibles += 1
                    continue
                yield index, det

    def reecrire(self, maj: dict[int, "Detection"]) -> None:
        """Réécrit le journal en flux, en remplaçant les lignes de `maj`.

        Les autres lignes sont recopiées telles quelles (y compris
        illisibles : on ne détruit rien en silence). Atomique
        (tmp + fsync + replace), mémoire bornée (§C32).
        """
        if not maj:
            return
        tmp = self.chemin.with_suffix(".tmp")
        with self.chemin.open(encoding="utf-8") as src, \
                tmp.open("w", encoding="utf-8") as dst:
            for index, ligne in enumerate(src):
                det = maj.get(index)
                if det is not None:
                    dst.write(json.dumps(asdict(det),
                                         ensure_ascii=False) + "\n")
                else:
                    dst.write(ligne if ligne.endswith("\n")
                              else ligne + "\n")
            dst.flush()
            os.fsync(dst.fileno())
        tmp.replace(self.chemin)

    def ecrire_tout(self, detections: list[Detection]) -> None:
        """Réécrit le journal atomiquement (tmp + fsync + replace)."""
        tmp = self.chemin.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            for d in detections:
                f.write(json.dumps(asdict(d), ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self.chemin)

    def bilan(self, strategie: str | None = None,
              phase: str | None = None) -> dict:
        """Bilan par stratégie : volume, CLV, ROI paper (descriptif)."""
        from .clv import bilan_clv

        dets = [d for d in self.lire()
                if (strategie is None or d.strategie == strategie)
                and (phase is None or d.phase == phase)]
        prises = [d for d in dets if d.prise]
        clvs = [d.clv_principale for d in prises if d.clv_principale is not None]
        profits = [d.profit_paper for d in prises if d.profit_paper is not None]
        mises = sum(d.mise_paper for d in prises if d.profit_paper is not None)
        return {
            "detections": len(dets),
            "prises": len(prises),
            "rejetees": len(dets) - len(prises),
            "clv": bilan_clv(clvs),
            "clv_reference_n": sum(1 for d in prises if d.clv_reference is not None),
            "clv_book_n": sum(1 for d in prises
                              if d.clv_reference is None and d.clv is not None),
            "profit_paper": round(sum(profits), 2) if profits else None,
            "roi_paper": (sum(profits) / mises) if mises > 0 else None,
        }
