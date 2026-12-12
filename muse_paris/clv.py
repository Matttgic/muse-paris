"""CLV (Closing Line Value) : le critère de validation principal du projet.

La CLV compare la cote obtenue à la cote de clôture du marché sharp
(Pinnacle), corrigée de la marge. Battre systématiquement la clôture est
le meilleur prédicteur connu d'un edge réel ; le ROI, lui, est trop bruité
pour juger une stratégie sur quelques centaines de paris.

Deux définitions complémentaires :
- ``clv_prix`` : cote_prise / cote_cloture_juste - 1 (en % de prix).
- ``clv_ev`` : espérance du pari évaluée avec la probabilité de clôture
  deviggée : p_cloture * cote_prise - 1. C'est la mesure à privilégier
  pour juger une stratégie (elle pondère par la probabilité).

Attention aux clôtures « figées » : une clôture lue trop tôt, ou identique
au prix de détection sans mouvement, ne prouve rien. Le journal doit donc
enregistrer l'horodatage de lecture de la clôture.
"""
from __future__ import annotations

import math
import statistics

from .devig import devig


def clv_prix(cote_prise: float, cotes_cloture: list[float], indice: int,
             methode: str = "shin") -> float:
    """cote_prise / cote_juste_cloture - 1 pour l'issue ``indice``."""
    p = devig(cotes_cloture, methode)[indice]
    return cote_prise * p - 1.0


def clv_ev(cote_prise: float, cotes_cloture: list[float], indice: int,
           methode: str = "shin") -> float:
    """Même grandeur que clv_prix (p_cloture * cote_prise - 1).

    Conservée sous deux noms car la littérature distingue « prix battu »
    et « EV à la clôture » ; numériquement identiques avec un devig donné.
    """
    return clv_prix(cote_prise, cotes_cloture, indice, methode)


def bilan_clv(valeurs: list[float]) -> dict:
    """Résumé statistique d'une série de CLV : moyenne, IC 95 %, t.

    Le critère de validation du projet : moyenne > 0 avec borne basse de
    l'intervalle de confiance à 95 % > -0,5 % (voir docs/STRATEGIES.md).
    """
    n = len(valeurs)
    if n == 0:
        return {"n": 0, "moyenne": None, "ecart_type": None,
                "ic95_bas": None, "ic95_haut": None, "t": None,
                "part_positive": None}
    moy = statistics.fmean(valeurs)
    if n == 1:
        return {"n": 1, "moyenne": moy, "ecart_type": 0.0,
                "ic95_bas": moy, "ic95_haut": moy, "t": None,
                "part_positive": 1.0 if moy > 0 else 0.0}
    sd = statistics.stdev(valeurs)
    se = sd / math.sqrt(n)
    marge = 1.96 * se
    return {
        "n": n,
        "moyenne": moy,
        "ecart_type": sd,
        "ic95_bas": moy - marge,
        "ic95_haut": moy + marge,
        "t": moy / se if se > 0 else None,
        "part_positive": sum(1 for v in valeurs if v > 0) / n,
    }


def n_requis_clv(ecart_type: float, effet: float = 0.02, z: float = 1.96) -> int:
    """Nombre de paris pour détecter une CLV moyenne ``effet``.

    n = (z * ecart_type / effet)^2. Sert à dimensionner une phase paper
    avant de la lancer, pas après avoir vu les résultats.
    """
    if ecart_type <= 0 or effet <= 0:
        raise ValueError("ecart_type et effet > 0 requis")
    return math.ceil((z * ecart_type / effet) ** 2)
