"""Mise Kelly fractionnée avec garde-fous.

Le Kelly plein maximise la croissance à long terme mais avec une variance
brutale et une sensibilité extrême aux erreurs d'estimation de p. En
pratique on mise une fraction (1/4, 1/8) et on plafonne.

Règle du projet : jamais de Kelly plein en réel ; fraction par défaut 1/8,
plafond par pari 2 % de la bankroll, plafond par événement 5 %.
"""
from __future__ import annotations

FRACTION_DEFAUT = 0.125        # Kelly 1/8
PLAFOND_PARI = 0.02            # 2 % de la bankroll par pari
PLAFOND_EVENEMENT = 0.05       # 5 % par événement (tous paris confondus)


def kelly_plein(cote: float, p: float) -> float:
    """Fraction de bankroll selon Kelly : (p*cote - 1) / (cote - 1).

    Rend 0 si l'espérance est négative ou nulle.
    """
    if cote <= 1.0:
        raise ValueError("cote > 1 requis")
    if not 0.0 < p < 1.0:
        raise ValueError("0 < p < 1 requis")
    f = (p * cote - 1.0) / (cote - 1.0)
    return max(0.0, f)


def mise(cote: float, p: float, bankroll: float,
         fraction: float = FRACTION_DEFAUT,
         plafond: float = PLAFOND_PARI,
         deja_mise_evenement: float = 0.0,
         plafond_evenement: float = PLAFOND_EVENEMENT) -> float:
    """Mise en euros : Kelly * fraction, plafonnée par pari et par événement.

    ``deja_mise_evenement`` : montant déjà engagé sur le même événement
    (même match/course), pour respecter le plafond événement.
    """
    if bankroll < 0:
        raise ValueError("bankroll négative")
    if not 0.0 < fraction <= 1.0:
        raise ValueError("fraction dans (0, 1]")
    f = kelly_plein(cote, p) * fraction
    f = min(f, plafond)
    montant = f * bankroll
    reste_evenement = max(0.0, plafond_evenement * bankroll - deja_mise_evenement)
    return round(min(montant, reste_evenement), 2)
