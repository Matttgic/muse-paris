"""Préparation d'exécution semi-automatique « alerte + 1 tap ».

Contexte (voir docs/REGLEMENT_AUTO.md) : les books FR interdisent les
robots de placement et aucune API de placement n'est accessible à un
résident français. La voie conforme : la machine détecte, calcule la
mise et prépare une **fiche d'exécution** ; l'humain confirme le pari
en un geste chez le book. Ce module génère ces fiches à partir des
prises du journal paper et mesure l'écart entre le prix détecté et le
prix réellement obtenu (le « slippage » d'exécution), d'abord en
simulation.

Aucun pari réel n'est placé par ce code. Le passage au réel exigera
une stratégie validée ET une décision explicite de Matt.
"""
from __future__ import annotations

from dataclasses import dataclass

# Cote plancher d'exécution : on n'exécute que si la cote encore
# disponible conserve au moins la moitié de l'EV détectée. En dessous,
# l'opportunité est morte : ne pas courir après.
FRACTION_EV_MIN = 0.5

LIENS_EVENEMENT = {
    "winamax": "https://www.winamax.fr/paris-sportifs",
    "betclic": "https://www.betclic.fr",
    "unibet": "https://www.unibet.fr",
    "kambi": "https://www.pmu.fr/sport",
    "pmu": "https://www.pmu.fr/turf",
}


@dataclass
class FicheExecution:
    strategie: str
    book: str
    evenement: str
    marche: str
    selection: str
    cote_detectee: float
    cote_plancher: float
    mise: float
    ev_detectee: float
    lien: str
    detecte_le: str

    def texte(self) -> str:
        return (
            f"{self.strategie} · {self.book} · {self.marche} · "
            f"sélection {self.selection}\n"
            f"Mise {self.mise:.2f} € à cote ≥ {self.cote_plancher:.2f} "
            f"(détectée {self.cote_detectee:.2f}, EV {self.ev_detectee * 100:+.1f} %)\n"
            f"{self.lien}"
        )


def cote_plancher(cote_detectee: float, p_reference: float,
                  fraction_ev_min: float = FRACTION_EV_MIN) -> float:
    """Cote minimale acceptable à l'exécution.

    Conserve ``fraction_ev_min`` de l'EV détectée : si la cote a
    glissé en dessous, l'edge restant ne justifie plus le pari.
    """
    ev = p_reference * cote_detectee - 1.0
    ev_cible = ev * fraction_ev_min
    return (1.0 + ev_cible) / p_reference if p_reference > 0 else cote_detectee


def fiche_depuis_detection(d) -> FicheExecution | None:
    """Fiche d'exécution d'une détection prise (None si non prise)."""
    if not getattr(d, "prise", False):
        return None
    book = (d.evenement or "").split(":")[0] or "?"
    return FicheExecution(
        strategie=d.strategie,
        book=book,
        evenement=d.evenement,
        marche=d.marche,
        selection=d.selection,
        cote_detectee=d.cote_prise,
        cote_plancher=round(cote_plancher(d.cote_prise, d.p_reference), 3),
        mise=d.mise_paper or 0.0,
        ev_detectee=d.p_reference * d.cote_prise - 1.0,
        lien=LIENS_EVENEMENT.get(book, ""),
        detecte_le=d.detecte_le,
    )


def slippage(fiche: FicheExecution, cote_obtenue: float,
             p_reference: float) -> dict:
    """Écart entre le pari détecté et le pari réellement obtenu.

    Rend l'EV obtenue, la part d'EV conservée et le verdict
    d'exécution (exécuter / renoncer selon la cote plancher).
    """
    ev_obtenue = p_reference * cote_obtenue - 1.0
    part = (ev_obtenue / fiche.ev_detectee) if fiche.ev_detectee > 0 else 0.0
    return {
        "ev_obtenue": round(ev_obtenue, 4),
        "part_ev_conservee": round(part, 3),
        "executer": cote_obtenue >= fiche.cote_plancher,
    }
