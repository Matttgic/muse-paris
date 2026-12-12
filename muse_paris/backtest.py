"""Backtest minimal et Monte Carlo de bankroll.

Avertissement méthodologique : un backtest ne prouve rien si les données
ont servi à choisir les seuils (surapprentissage) ou si la cote « prise »
n'était pas réellement disponible à l'instant de la décision (lookahead).
Ici, le backtest rejoue un journal de détections déjà horodatées ; il sert
à vérifier la plomberie et à mesurer CLV/ROI, pas à fabriquer un edge.
"""
from __future__ import annotations

import math
import random
import statistics

from .journal import Detection


def rejouer(detections: list[Detection], bankroll_depart: float = 1000.0) -> dict:
    """Rejoue les paris paper pris et réglés, dans l'ordre chronologique."""
    prises = sorted(
        (d for d in detections if d.prise and d.profit_paper is not None),
        key=lambda d: d.detecte_le,
    )
    bankroll = bankroll_depart
    pic = bankroll
    drawdown_max = 0.0
    courbe = [bankroll]
    for d in prises:
        bankroll += d.profit_paper
        pic = max(pic, bankroll)
        drawdown_max = max(drawdown_max, pic - bankroll)
        courbe.append(round(bankroll, 2))
    clvs = [d.clv for d in prises if d.clv is not None]
    return {
        "paris": len(prises),
        "bankroll_finale": round(bankroll, 2),
        "profit": round(bankroll - bankroll_depart, 2),
        "drawdown_max": round(drawdown_max, 2),
        "clv_moyenne": statistics.fmean(clvs) if clvs else None,
        "courbe": courbe,
    }


def monte_carlo(paris_par_jour: float, ev_par_pari: float, cote_moyenne: float,
                bankroll: float = 1000.0, mise_fixe: float = 10.0,
                jours: int = 365, trajectoires: int = 2000,
                graine: int = 42) -> dict:
    """Simulation de trajectoires à mise fixe, pour dimensionner le risque.

    Modèle simplifié : chaque pari gagne avec p = (1+ev)/cote. Sert à
    répondre à « quel drawdown dois-je accepter ? », pas à promettre un
    gain : si ev_par_pari est une hypothèse, le résultat aussi.
    """
    if cote_moyenne <= 1.0 or paris_par_jour <= 0 or mise_fixe <= 0:
        raise ValueError("paramètres invalides")
    p = (1.0 + ev_par_pari) / cote_moyenne
    if not 0.0 < p < 1.0:
        raise ValueError("EV incompatible avec la cote moyenne")
    rng = random.Random(graine)
    n_paris = int(round(paris_par_jour * jours))
    finales, drawdowns = [], []
    for _ in range(trajectoires):
        bk, pic, dd = bankroll, bankroll, 0.0
        for _ in range(n_paris):
            bk += mise_fixe * (cote_moyenne - 1.0) if rng.random() < p else -mise_fixe
            if bk <= 0:
                bk = 0.0
                break
            pic = max(pic, bk)
            dd = max(dd, pic - bk)
        finales.append(bk)
        drawdowns.append(dd)
    finales.sort()
    drawdowns.sort()

    def q(valeurs: list[float], f: float) -> float:
        return valeurs[min(len(valeurs) - 1, int(f * len(valeurs)))]

    return {
        "paris_simules": n_paris,
        "p_gain": sum(1 for x in finales if x > bankroll) / len(finales),
        "p_ruine": sum(1 for x in finales if x <= 0) / len(finales),
        "finale_mediane": round(q(finales, 0.5), 2),
        "finale_p05": round(q(finales, 0.05), 2),
        "finale_p95": round(q(finales, 0.95), 2),
        "drawdown_median": round(q(drawdowns, 0.5), 2),
        "drawdown_p95": round(q(drawdowns, 0.95), 2),
    }
