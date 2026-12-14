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
import threading
import shutil
import subprocess
import time
import http.client
import urllib.error
import urllib.request

USER_AGENT = "muse-paris/0.2 (collecte personnelle, basse frequence)"
TIMEOUT_S = 20

_dernier_appel: dict[str, float] = {}
_VERROU_DELAI = threading.Lock()


class CollecteError(Exception):
    """Échec de récupération (réseau, HTTP, JSON illisible)."""


def _via_curl(url: str, timeout_s: float) -> bytes | None:
    """Repli curl pour les réponses que le proxy tronque sous urllib."""
    curl = shutil.which("curl")
    if not curl:
        return None
    try:
        r = subprocess.run(
            [curl, "-sS", "--max-time", str(int(timeout_s) + 10),
             "-H", f"User-Agent: {USER_AGENT}",
             "-H", "Accept: application/json", url],
            capture_output=True, timeout=timeout_s + 20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0 or not r.stdout:
        return None
    return r.stdout


def get_json(url: str, delai_min_s: float = 2.0, timeout_s: float = TIMEOUT_S,
             ouvrir=None, horloge=time.monotonic, pause=time.sleep):
    """GET ``url`` et décode le JSON. Lève ``CollecteError`` en cas d'échec."""
    ouvrir = ouvrir or urllib.request.urlopen
    hote = urllib.request.urlparse(url).netloc
    # §C33 : réservation atomique du créneau de politesse — sans
    # verrou, des appels parallèles lisent le même « dernier appel »
    # et partent en rafale (même défaut corrigé sur Unibet en §C30).
    with _VERROU_DELAI:
        avant = _dernier_appel.get(hote)
        maintenant = horloge()
        if avant is not None:
            reste = delai_min_s - (maintenant - avant)
            if reste > 0:
                pause(reste)
                maintenant = horloge()
        _dernier_appel[hote] = maintenant
    requete = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                   "Accept": "application/json"})
    brut = None
    for tentative in (1, 2):
        try:
            with ouvrir(requete, timeout=timeout_s) as r:
                brut = r.read()
            break
        except http.client.IncompleteRead as e:
            # Réponse tronquée : le proxy d'egress casse le chunked
            # d'urllib sur les grosses réponses (Pinnacle, constaté le
            # 2026-12-12, CRITIQUE §C24). Repli curl (même UA honnête,
            # même URL) qui traverse le proxy sans troncature.
            if tentative == 2:
                brut = _via_curl(url, timeout_s)
                if brut is None:
                    _dernier_appel[hote] = horloge()
                    raise CollecteError(f"IncompleteRead: {e}") from e
                break
            pause(2.0)
        except (urllib.error.URLError, OSError, TimeoutError,
                http.client.HTTPException) as e:
            # Connexion coupée, reset, timeout : le repli curl traverse
            # souvent là où urllib échoue (même proxy, autre pile).
            if ouvrir is urllib.request.urlopen:
                brut = _via_curl(url, timeout_s)
                if brut is not None:
                    break
            _dernier_appel[hote] = horloge()
            raise CollecteError(f"{type(e).__name__}: {e}") from e
    _dernier_appel[hote] = horloge()
    try:
        return json.loads(brut.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise CollecteError(f"JSON illisible depuis {hote}: {e}") from e


def get_texte(url: str, ouvrir=None, headers: dict | None = None,
              timeout: float = TIMEOUT_S) -> str:
    """GET texte robuste : urllib, repli curl si lecture tronquée (§C24)."""
    requete = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    ouvrir = ouvrir or urllib.request.urlopen
    try:
        with ouvrir(requete, timeout=timeout) as r:
            brut = r.read(4_000_000)
    except urllib.error.HTTPError as e:
        raise CollecteError(f"HTTP {e.code} sur {url}") from e
    except (urllib.error.URLError, OSError, TimeoutError,
            http.client.HTTPException) as e:
        if ouvrir is not urllib.request.urlopen:
            raise CollecteError(f"{type(e).__name__}: {e}") from e
        brut = _via_curl(url, timeout)
        if brut is None:
            raise CollecteError(f"{type(e).__name__}: {e}") from e
    return brut.decode("utf-8", "ignore")
