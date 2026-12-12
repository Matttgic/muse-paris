"""Collecte de cotes gratuites, sans clé.

Voie principale du projet (décision Matt, 2026-12-12) : les endpoints
publics que les sites des bookmakers servent à tout visiteur, et les API
publiques documentées sans authentification. Aucun abonnement, aucune
clé payante ; les clés gratuites éventuelles sont un repli, pas la voie
principale. Voir docs/FOURNISSEURS_COTES.md et docs/COLLECTE.md.
"""
from .base import Releve, ecrire_releves
from .http import CollecteError

__all__ = ["Releve", "ecrire_releves", "CollecteError"]
