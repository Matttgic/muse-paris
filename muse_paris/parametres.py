"""Paramètres figés du comptage officiel et leur empreinte.

Les seuils des stratégies sont pré-enregistrés (docs/STRATEGIES.md) :
les modifier relance les compteurs. Encore faut-il pouvoir PROUVER
qu'ils n'ont pas bougé pendant le comptage. Ce module rassemble tous
les paramètres qui influencent la sélection des paris ou leur jugement,
lus depuis le code (pas recopiés à la main : une copie manuelle
dériverait), et calcule une empreinte SHA-256 de leur forme canonique.

L'époque de lancement (lanceur.py) enregistre l'empreinte ; le lanceur
officiel refuse de démarrer si l'empreinte courante diffère — changer
un seuil en cours de comptage exige alors une décision explicite
(nouvelle époque, compteurs relancés), jamais un glissement silencieux.
"""
from __future__ import annotations

import hashlib
import inspect
import json


def _defauts(fonction) -> dict:
    return {nom: p.default for nom, p in inspect.signature(fonction).parameters.items()
            if p.default is not inspect.Parameter.empty}


def parametres_strategies() -> dict:
    """Tous les paramètres qui touchent sélection, mises ou jugement."""
    from . import cycle, kelly, modele_turf, rapport, steam, strategies
    from .correspondance import apparier
    from .journal import VERSION_SCHEMA

    return {
        "schema_journal": VERSION_SCHEMA,
        "S1": _defauts(strategies.signal_value),
        "S2": {"chute_min": steam.CHUTE_MIN, "fenetre_max_min": steam.FENETRE_MAX_MIN,
               **_defauts(strategies.signal_steam)},
        "S3": {**_defauts(strategies.signal_turf_pool),
               "beta": modele_turf.BETA_DEFAUT, "alpha_pool": modele_turf.ALPHA_POOL_DEFAUT,
               "decroissance_musique": modele_turf.DECROISSANCE_MUSIQUE,
               "poids_modele": modele_turf.POIDS,
               "mise_plate": cycle.MISE_PLATE_TURF,
               "masse_min_centimes": cycle.MASSE_MIN_CENTIMES,
               "fenetre_detection_max_min": cycle.FENETRE_TURF_MAX_MIN},
        "S4": _defauts(strategies.signal_longshot),
        "kelly": {"fraction": kelly.FRACTION_DEFAUT, "plafond_pari": kelly.PLAFOND_PARI,
                  "plafond_evenement": kelly.PLAFOND_EVENEMENT},
        "bankroll_paper": cycle.BANKROLL_PAPER,
        "liquidite_min_polymarket": cycle.LIQUIDITE_MIN,
        "age_reference_max_s": cycle.AGE_REFERENCE_MAX_S,
        "correspondance": {
            "confiance_min": _defauts(apparier)["confiance_min"],
            "tolerance_minutes": _defauts(apparier)["tolerance"].total_seconds() / 60,
        },
        "books": {"betclic_post_valide": cycle.BETCLIC_POST_VALIDE},
        "criteres_validation": rapport.CRITERES,
    }


def empreinte(parametres: dict | None = None) -> str:
    """SHA-256 (16 premiers hex) de la forme canonique des paramètres."""
    parametres = parametres_strategies() if parametres is None else parametres
    canonique = json.dumps(parametres, sort_keys=True, ensure_ascii=False,
                           default=str)
    return hashlib.sha256(canonique.encode("utf-8")).hexdigest()[:16]
