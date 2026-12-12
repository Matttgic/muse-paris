"""Récupération HTTP polie : GET JSON public, sans clé, sans contournement.

Règles du projet :
- User-Agent honnête qui identifie le projet.
- Délai minimal entre deux requêtes vers le même hôte (défaut 2 s ;
  les adaptateurs imposent leurs propres cadences, plus lentes).
- Aucune impersonation TLS, aucun cookie de session, aucune clé.
- Échec = exception ``CollecteError`` capturée par l'appelant ; la
  collecte ne doit jamais planter le cycle.
"""
from __future__ import annotations

import json
import time
import http.client
import urllib.error
import urllib.request

USER_AGENT = "muse-paris/0.2 (collecte personnelle, basse frequence)"
TIMEOUT_S = 20

_dernier_appel: dict[str, float] = {}


class CollecteError(Exception):
    """Échec de récupération (réseau, HTTP, JSON illisible)."""


def get_json(url: str, delai_min_s: float = 2.0, timeout_s: float = TIMEOUT_S,
             ouvrir=None, horloge=time.monotonic, pause=time.sleep):
    """GET ``url`` et décode le JSON. Lève ``CollecteError`` en cas d'échec."""
    ouvrir = ouvrir or urllib.request.urlopen
    hote = urllib.request.urlparse(url).netloc
    avant = _dernier_appel.get(hote)
    if avant is not None:
        reste = delai_min_s - (horloge() - avant)
        if reste > 0:
            pause(reste)
    requete = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                   "Accept": "application/json"})
    brut = None
    for tentative in (1, 2):
        try:
            with ouvrir(requete, timeout=timeout_s) as r:
                brut = r.read()
            break
        except http.client.IncompleteRead as e:
            # Réponse tronquée (proxy/réseau) : une seconde tentative suffit
            # presque toujours ; sinon échec propre en CollecteError.
            if tentative == 2:
                _dernier_appel[hote] = horloge()
                raise CollecteError(f"IncompleteRead: {e}") from e
            pause(2.0)
        except (urllib.error.URLError, OSError, TimeoutError,
                http.client.HTTPException) as e:
            _dernier_appel[hote] = horloge()
            raise CollecteError(f"{type(e).__name__}: {e}") from e
    _dernier_appel[hote] = horloge()
    try:
        return json.loads(brut.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise CollecteError(f"JSON illisible depuis {hote}: {e}") from e
