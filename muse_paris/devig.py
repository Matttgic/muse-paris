"""Retrait de la marge (devig) : convertir des cotes en probabilités justes.

Trois méthodes :
- ``proportional`` : normalisation simple des probabilités implicites.
  Rapide mais biaisée : elle surestime les outsiders (biais favori-outsider).
- ``shin`` : modèle de Shin (1992, 1993). Suppose une proportion z de
  parieurs informés ; corrige le biais favori-outsider. Méthode de
  référence quand la source est un bookmaker sharp (ex. Pinnacle).
- ``power`` : probabilités proportionnelles à q^(1/k) ; intermédiaire,
  parfois utilisée pour les marchés à 2 issues.

Toutes les fonctions prennent une liste de cotes décimales (> 1.0) et
rendent des probabilités qui somment à 1.
"""
from __future__ import annotations

import math


def _valider(cotes: list[float]) -> list[float]:
    if len(cotes) < 2:
        raise ValueError("il faut au moins 2 cotes")
    for c in cotes:
        if not isinstance(c, (int, float)) or not math.isfinite(c) or c <= 1.0:
            raise ValueError(f"cote invalide : {c!r}")
    return [float(c) for c in cotes]


def implied(cotes: list[float]) -> list[float]:
    """Probabilités implicites brutes 1/cote (somment à > 1 : la marge)."""
    return [1.0 / c for c in _valider(cotes)]


def marge(cotes: list[float]) -> float:
    """Marge du bookmaker (overround - 1). Ex. 0.05 = 5 %."""
    return sum(implied(cotes)) - 1.0


def proportional(cotes: list[float]) -> list[float]:
    """Devig proportionnel : p_i = q_i / somme(q)."""
    q = implied(cotes)
    s = sum(q)
    return [x / s for x in q]


def power(cotes: list[float], iterations: int = 100) -> list[float]:
    """Devig « power » : p_i = q_i^k, k choisi pour que la somme vaille 1."""
    q = implied(cotes)
    lo, hi = 0.01, 10.0
    for _ in range(iterations):
        k = (lo + hi) / 2.0
        s = sum(x ** k for x in q)
        if s > 1.0:
            lo = k
        else:
            hi = k
    k = (lo + hi) / 2.0
    p = [x ** k for x in q]
    s = sum(p)
    return [x / s for x in p]


def _shin_probs(q: list[float], z: float) -> list[float]:
    """Probabilités de Shin pour une proportion z de parieurs informés."""
    s = sum(q)
    out = []
    for x in q:
        # p_i = ( sqrt(z^2 + 4(1-z) q_i^2 / S) - z ) / (2(1-z))
        out.append((math.sqrt(z * z + 4.0 * (1.0 - z) * x * x / s) - z) / (2.0 * (1.0 - z)))
    return out


def shin(cotes: list[float], iterations: int = 200) -> list[float]:
    """Devig de Shin : résout z tel que les probabilités somment à 1.

    Si le marché n'a pas de marge (somme <= 1), retombe sur le
    proportionnel (z = 0).
    """
    q = implied(cotes)
    if sum(q) <= 1.0:
        return proportional(cotes)
    lo, hi = 0.0, 0.999999
    for _ in range(iterations):
        z = (lo + hi) / 2.0
        s = sum(_shin_probs(q, z))
        if s > 1.0:
            lo = z
        else:
            hi = z
    p = _shin_probs(q, (lo + hi) / 2.0)
    s = sum(p)
    return [x / s for x in p]


METHODES = {"proportional": proportional, "shin": shin, "power": power}


def devig(cotes: list[float], methode: str = "shin") -> list[float]:
    """Point d'entrée unique. ``methode`` : proportional | shin | power."""
    try:
        return METHODES[methode](cotes)
    except KeyError:
        raise ValueError(f"méthode inconnue : {methode!r} (choix : {sorted(METHODES)})") from None


def cote_juste(p: float) -> float:
    """Cote décimale juste pour une probabilité p."""
    if not 0.0 < p < 1.0:
        raise ValueError(f"probabilité invalide : {p!r}")
    return 1.0 / p


def ev(cote: float, p: float) -> float:
    """Espérance de gain par unité misée : p*cote - 1."""
    if cote <= 1.0 or not 0.0 < p < 1.0:
        raise ValueError("cote > 1 et 0 < p < 1 requis")
    return p * cote - 1.0
