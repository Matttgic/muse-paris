"""Signaux des stratégies du projet (voir docs/STRATEGIES.md).

Chaque fonction est pure : mêmes entrées, même décision. Les seuils sont
des paramètres explicites, figés avant une phase paper (pré-enregistrement) ;
les changer relance le compteur de validation.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Decision:
    prise: bool
    motif: str | None = None     # motif de rejet si prise=False
    ev: float = 0.0


def signal_value(cote_book: float, p_reference: float,
                 ev_min: float = 0.03, ev_max: float = 0.25) -> Decision:
    """S1 — Value vs référence sharp.

    Prend si l'EV vs probabilité juste de la référence est dans
    [ev_min, ev_max]. Au-delà de ev_max, on suspecte une erreur de
    correspondance (mauvais marché/équipe) plutôt qu'une vraie value.
    """
    ev = p_reference * cote_book - 1.0
    if ev < ev_min:
        return Decision(False, f"EV {ev:.3f} < seuil {ev_min}", ev)
    if ev > ev_max:
        return Decision(False, f"EV {ev:.3f} > plafond {ev_max} (correspondance suspecte)", ev)
    return Decision(True, None, ev)


def signal_steam(cote_avant: float, cote_apres: float,
                 p_reference: float, cote_book: float,
                 chute_min: float = 0.04, ev_max: float = 0.25) -> Decision:
    """S2 — Steam move : la référence sharp bouge fort, le book n'a pas suivi.

    ``cote_avant``/``cote_apres`` : cote de la référence avant/après le
    mouvement. On prend si la référence a chuté d'au moins ``chute_min``
    (en probabilité implicite relative) et que le book offre encore une EV
    positive vs la nouvelle probabilité juste. Plafond d'EV comme S1 :
    au-delà, erreur de correspondance probable, pas un book lent.
    """
    if cote_avant <= 1.0 or cote_apres <= 1.0:
        return Decision(False, "cotes de référence invalides")
    chute = (1.0 / cote_apres - 1.0 / cote_avant) / (1.0 / cote_avant)
    if chute < chute_min:
        return Decision(False, f"chute référence {chute:.3f} < {chute_min}")
    ev = p_reference * cote_book - 1.0
    if ev <= 0.0:
        return Decision(False, f"book déjà aligné (EV {ev:.3f})", ev)
    if ev > ev_max:
        return Decision(False, f"EV {ev:.3f} > plafond {ev_max} (correspondance suspecte)", ev)
    return Decision(True, None, ev)


def signal_longshot(cote_book: float, p_reference: float,
                    cote_min: float = 1.20, cote_max: float = 2.20,
                    ev_min: float = 0.02, ev_max: float = 0.25) -> Decision:
    """S4 — Biais favori-outsider exploité côté favoris.

    Les parieurs surpayent les outsiders ; les favoris courts sont
    relativement moins mal cotés. On ne prend que des favoris
    (cote dans [cote_min, cote_max]) avec EV positive vs référence.
    Plafond d'EV comme S1 : une EV énorme sur un favori court est
    une erreur de correspondance (marché d'équipe confondu avec le
    marché du match, cf. §C23), pas le biais visé.
    """
    ev = p_reference * cote_book - 1.0
    if not cote_min <= cote_book <= cote_max:
        return Decision(False, f"cote {cote_book} hors zone favori [{cote_min}, {cote_max}]", ev)
    if ev < ev_min:
        return Decision(False, f"EV {ev:.3f} < seuil {ev_min}", ev)
    if ev > ev_max:
        return Decision(False, f"EV {ev:.3f} > plafond {ev_max} (correspondance suspecte)", ev)
    return Decision(True, None, ev)


def signal_turf_pool(rapport_estime: float, p_modele: float,
                     ev_min: float = 0.10, ev_max: float = 1.0) -> Decision:
    """S3 — Turf : inefficience de pool PMU.

    ``rapport_estime`` : rapport probable du cheval (pool à T-2/T-1).
    ``p_modele`` : probabilité du modèle maison (forme, terrain, etc.).
    Seuil d'EV plus élevé que le sport : l'argent tardif dégrade le
    rapport final, il faut une marge de sécurité. Plafond d'EV à
    100 % : au-delà, c'est presque sûrement le modèle qui se trompe
    (feature absente, course étrangère aux données pauvres), pas le
    pool — même logique que le plafond S1 (critique §C18).
    """
    if rapport_estime <= 1.0:
        return Decision(False, "rapport estimé invalide")
    ev = p_modele * rapport_estime - 1.0
    if ev < ev_min:
        return Decision(False, f"EV {ev:.3f} < seuil {ev_min} (marge argent tardif)", ev)
    if ev > ev_max:
        return Decision(False, f"EV {ev:.3f} > plafond {ev_max} (modèle suspect)", ev)
    return Decision(True, None, ev)
