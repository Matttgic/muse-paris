"""Adaptateur Winamax FR — flux socket.io public du front winamax.fr.

Le front paris sportifs de winamax.fr ne lit pas ses cotes en REST :
il ouvre une connexion socket.io (transport polling/websocket) sur
``https://sports-eu-west-3.winamax.fr/uof-sports-server/socket.io``
(voir ``window.__SOCKETS__`` et ``BETTING_CONFIGURATION`` dans le HTML
public, et le bundle ``s.winamax.fr/betting/winabet/static/js/main.*.js``).
Le protocole, vérifié en réel le 2026-12-12 :

1. ``GET ?EIO=4&transport=polling&language=FR`` → paquet d'ouverture
   Engine.IO ``0{"sid": …}``. Le répartiteur AWS pose un cookie de
   stickiness (``AWSALB``) : sans lui, les requêtes suivantes tombent
   sur un autre nœud et répondent ``400 Session ID unknown``. C'est un
   cookie de transport, pas un cookie de compte : cet adaptateur le
   conserve le temps de la session, comme le navigateur.
2. ``POST`` du paquet socket.io ``40`` (connexion au namespace ``/``).
3. ``POST`` de ``42["m", {"route": …, "requestId": …}]`` — c'est
   exactement ce qu'émet le front (``Go.send({route})`` dans le
   bundle). Routes utiles : ``tournament:{id}`` (matchs + marché
   principal), ``match:{id}`` (tous les marchés d'un match),
   ``sport:{id}``, ``category:{id}``, ``live``, ``calendar:{h}``.
4. Le serveur pousse des paquets ``42["m", {…}]`` d'entités
   (``matches``, ``bets``, ``outcomes``, ``odds``, ``tournaments``…)
   à fusionner par id ; la réponse à une route porte le
   ``requestId`` demandé. Les cotes vivent dans ``odds`` (id d'issue
   → cote décimale), les lignes dans ``bets[].specialBetValue``
   (``total=2.5``, ``hcp=-1``…), les libellés dans
   ``outcomes[].label`` (``code`` : ``1``/``x``/``2``, ``over``/``under``…).

Aucune authentification, aucun jeton de compte : la session socket
anonyme suffit, avec notre User-Agent honnête. Cadence : une session
par collecte, polls espacés d'1 s, arrêt dès la réponse reçue ;
``DELAI_MIN_S`` entre deux sessions vers le même hôte. Arrêt net sur
403/429 (``CollecteError``), aucun contournement.

Horodatage prix : aucun côté source (les paquets d'entités ne portent
pas de ``changedDate``) ; ``modifie_le`` reste ``None``, le temps de
réception fait foi. En session maintenue, le serveur pousse les
changements en continu ; cet adaptateur fait des relevés ponctuels
(session courte par collecte), cohérent avec les cadences du projet.

Tournois de départ (ids relevés le 2026-12-12 dans le paquet
``menu``) : Ligue 1 = 4, Premier League = 1. La découverte complète
passe par la route ``menu`` (``collecter_menu``).
"""
from __future__ import annotations

import http.cookiejar
import json
import re
import time
import http.client
import urllib.error
import urllib.request
from datetime import datetime, timezone

from .base import Releve, maintenant_iso
from .http import USER_AGENT, CollecteError

HOTE = "https://sports-eu-west-3.winamax.fr"
CHEMIN = "/uof-sports-server/socket.io/"
DELAI_MIN_S = 20.0          # entre deux sessions vers le même hôte
DELAI_POLL_S = 1.0          # entre deux polls d'une même session
TIMEOUT_S = 25
DUREE_MAX_SESSION_S = 20.0  # borne d'attente par tournoi (réponse ou pas)
BUDGET_COLLECTE_S = 240.0   # borne totale d'une collecte multi-tournois

# Tournois vérifiés par découverte du menu public le 2026-12-12
# (collecter_menu) : les ligues couvertes aussi par la référence
# Pinnacle, pour maximiser les événements appariables.
TOURNOIS_DEFAUT = {
    4: "Ligue 1 McDonald's®", 19: "Ligue 2 BKT®", 77: "Coupe de France",
    1: "Premier League", 2: "Championship",
    36: "LaLiga", 37: "LaLiga 2",
    33: "Serie A", 34: "Serie B",
    42: "Bundesliga", 41: "2. Bundesliga",
    39: "Eredivisie", 52: "Liga Portugal", 280: "Liga Portugal 2",
    38: "Jupiler Pro League", 62: "Süper Lig", 54: "Premiership (Écosse)",
    29: "Bundesliga (Autriche)", 1060: "Super League (Suisse)",
    127: "Super League (Grèce)", 64: "Ekstraklasa", 5: "Eliteserien",
    219: "SuperLiga (Roumanie)", 50: "OTP Bank Liga (Hongrie)",
    48: "HNL (Croatie)", 92: "Fortuna Liga (Slovaquie)",
    384: "Premier League (Ukraine)", 82: "J-League", 144: "A-League",
    877: "Ligat ha'Al", 681: "First Division (Chypre)", 3640: "Botola Pro",
    883: "NIFL Premiership", 932: "Premier League (Malte)",
    2557: "Premier League (Bosnie)", 3590: "Premier League (Azerbaïdjan)",
    3708: "Saudi Pro League", 16887: "LigaPro Serie A (Équateur)",
    151665: "Ligue des Champions",
    177: "NBA", 153: "Euroligue", 269: "Lega Basket Serie A",
    142: "NHL", 96: "National League (Suisse hockey)",
    125: "ICE Hockey League",
}

_dernier_appel: dict[str, float] = {}


def _iso_depuis_epoch(ts) -> str | None:
    if not isinstance(ts, (int, float)) or isinstance(ts, bool):
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds")


def _ligne_depuis_special(special) -> float | None:
    """Ligne d'un marché depuis ``specialBetValue`` (``total=2.5``, ``hcp=-1``…)."""
    if not isinstance(special, str):
        return None
    m = re.search(r"(?:total|hcp|handicap)=(-?\d+(?:\.\d+)?)", special)
    return float(m.group(1)) if m else None


def _nom_marche(bet: dict, nb_issues: int) -> str:
    """Libellé aligné sur les familles du cycle, brut conservé dans extra."""
    nom = bet.get("betTypeName") or bet.get("betTitle") or "?"
    template = bet.get("template") or ""
    if nom == "Résultat" and template in ("3way", "2way"):
        return "Full Time" if nb_issues == 3 else "Match Odds"
    # Total du match uniquement (libellé exact) : un total d'équipe
    # porterait un suffixe et ne doit pas être confondu (cf. §C23).
    if nom.strip() in ("Nombre de buts", "Nombre de points") and template == "OverUnder":
        return "Total"
    if "handicap" in nom.lower():
        return "Spread"
    return nom


def _selection(outcome: dict) -> str:
    code = outcome.get("code")
    label = outcome.get("label") or ""
    if code == "x" or label == "Match nul":
        return "Draw"
    if code == "over":
        return "Over"
    if code == "under":
        return "Under"
    return label


def parser_etat(etat: dict, releve_le: str | None = None) -> list[Releve]:
    """Parse un état d'entités Winamax fusionné en relevés. Fonction pure.

    ``etat`` = dict d'entités tel que poussé par le serveur (clés
    ``matches``, ``bets``, ``outcomes``, ``odds``, éventuellement
    ``tournaments``/``categories``/``sports`` pour les libellés).
    Seuls les marchés et issues ``available`` avec une cote > 1 sont
    retenus ; un marché suspendu disparaît des cotes ou passe
    ``available=false`` côté source.
    """
    releve_le = releve_le or maintenant_iso()
    if not isinstance(etat, dict):
        return []
    matches = etat.get("matches") or {}
    bets = etat.get("bets") or {}
    outcomes = etat.get("outcomes") or {}
    odds = etat.get("odds") or {}
    tournois = etat.get("tournaments") or {}
    releves: list[Releve] = []
    for bet_id, bet in bets.items():
        if not isinstance(bet, dict) or not bet.get("available", True):
            continue
        match = matches.get(str(bet.get("matchId"))) or {}
        if not match or not match.get("available", True):
            continue
        issues = []
        for oid in bet.get("outcomes") or []:
            outcome = outcomes.get(str(oid)) or {}
            cote = odds.get(str(oid))
            if not outcome.get("available", True):
                continue
            if not isinstance(cote, (int, float)) or isinstance(cote, bool) or cote <= 1.0:
                continue
            issues.append((oid, outcome, float(cote)))
        if not issues:
            continue
        marche = _nom_marche(bet, len(bet.get("outcomes") or []))
        ligne = _ligne_depuis_special(bet.get("specialBetValue"))
        tournoi = tournois.get(str(match.get("tournamentId"))) or {}
        statut_match = match.get("status") or "PREMATCH"
        for oid, outcome, cote in issues:
            releves.append(Releve(
                source="winamax",
                evenement_id=str(match.get("matchId")),
                evenement=match.get("title") or "",
                marche=marche,
                selection=_selection(outcome),
                cote=cote,
                debut_evenement=_iso_depuis_epoch(match.get("matchStart")),
                ligne=ligne,
                statut="OPEN",
                modifie_le=None,  # pas d'horodatage source (voir docstring)
                releve_le=releve_le,
                extra={
                    "betId": bet.get("betId") or bet_id,
                    "outcomeId": oid,
                    "betType": bet.get("betType"),
                    "betTypeName": bet.get("betTypeName"),
                    "template": bet.get("template"),
                    "specialBetValue": bet.get("specialBetValue"),
                    "code": outcome.get("code"),
                    "label": outcome.get("label"),
                    "sportId": match.get("sportId"),
                    "categoryId": match.get("categoryId"),
                    "tournamentId": match.get("tournamentId"),
                    "tournoi": tournoi.get("tournamentName"),
                    "statut_match": statut_match,
                    "srTournamentId": match.get("srTournamentId"),
                },
            ))
    return releves


def _fusionner(etat: dict, payload: dict) -> None:
    """Fusionne un paquet d'entités dans l'état accumulé.

    Le serveur pousse des deltas partiels (ex. un outcome réduit à
    ``{"hotUsers": 348}``) : la fusion se fait champ par champ dans
    chaque entité, jamais par remplacement de l'entité entière.
    """
    for cle, valeur in payload.items():
        if isinstance(valeur, dict):
            cible = etat.setdefault(cle, {})
            for eid, entite in valeur.items():
                if isinstance(entite, dict) and isinstance(cible.get(eid), dict):
                    cible[eid].update(entite)
                else:
                    cible[eid] = entite
        else:
            etat[cle] = valeur


def _paquets(texte: str):
    """Découpe un corps de poll Engine.IO en paquets socket.io ``42[...]``."""
    for paquet in texte.split("\x1e"):
        paquet = paquet.strip()
        if paquet.startswith("42"):
            try:
                arr = json.loads(paquet[2:])
            except json.JSONDecodeError:
                continue
            if isinstance(arr, list) and len(arr) >= 2 and isinstance(arr[1], dict):
                yield arr[1]


class _Session:
    """Session socket.io polling minimale (stdlib uniquement)."""

    def __init__(self, ouvrir=None, horloge=time.monotonic, pause=time.sleep):
        self._jar = http.cookiejar.CookieJar()
        self._opener = ouvrir or urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self._jar)).open
        self._horloge = horloge
        self._pause = pause
        # Transport curl en réel : le proxy casse la poignée de main
        # urllib (RemoteDisconnected systématique depuis le
        # 2026-12-13, §C26) alors que curl passe. Le cookie jar curl
        # ne porte que le cookie de transport AWSALB, comme avant.
        self._curl = ouvrir is None
        self._jar_curl: str | None = None
        self.sid: str | None = None

    def _requete_curl(self, url: str, data: bytes | None = None) -> bytes:
        import shutil
        import subprocess
        import tempfile
        curl = shutil.which("curl")
        if not curl:
            raise CollecteError("Winamax : curl introuvable")
        if self._jar_curl is None:
            fd, self._jar_curl = tempfile.mkstemp(prefix="winamax-cookies-")
            import os
            os.close(fd)
        args = [curl, "-sS", "--max-time", str(int(TIMEOUT_S) + 10),
                "-A", USER_AGENT, "-H", "Accept: */*",
                "-c", self._jar_curl, "-b", self._jar_curl]
        if data is not None:
            args += ["-H", "Content-Type: text/plain;charset=UTF-8",
                     "--data-binary", "@-"]
        args.append(url)
        try:
            r = subprocess.run(args, input=data, capture_output=True,
                               timeout=TIMEOUT_S + 20)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise CollecteError(f"Winamax curl {type(e).__name__}: {e}") from e
        if r.returncode != 0:
            raise CollecteError(
                f"Winamax curl rc={r.returncode} sur {url.split('?')[0]}")
        return r.stdout[:4_000_000]

    def _requete(self, url: str, data: bytes | None = None) -> bytes:
        if self._curl:
            return self._requete_curl(url, data=data)
        headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
        if data is not None:
            headers["Content-Type"] = "text/plain;charset=UTF-8"
        requete = urllib.request.Request(
            url, headers=headers, data=data,
            method="POST" if data is not None else "GET")
        try:
            with self._opener(requete, timeout=TIMEOUT_S) as r:
                return r.read(4_000_000)
        except urllib.error.HTTPError as e:
            raise CollecteError(f"Winamax HTTP {e.code} sur {url.split('?')[0]}") from e
        except (urllib.error.URLError, OSError, TimeoutError, http.client.HTTPException) as e:
            raise CollecteError(f"Winamax {type(e).__name__}: {e}") from e

    def _url(self, sid: str | None = None) -> str:
        url = f"{HOTE}{CHEMIN}?EIO=4&transport=polling&language=FR"
        return url + (f"&sid={sid}" if sid else "")

    def ouvrir(self) -> None:
        brut = self._requete(self._url()).decode("utf-8", "ignore")
        try:
            self.sid = json.loads(brut[brut.index("{"):])["sid"]
        except (ValueError, KeyError) as e:
            raise CollecteError(f"Winamax : poignée de main illisible ({brut[:120]!r})") from e
        self._requete(self._url(self.sid), data=b"40")

    def demander(self, payload: dict, request_id: str) -> dict:
        """Émet ``payload`` et fusionne les paquets jusqu'à la réponse."""
        paquet = '42["m",' + json.dumps(payload, separators=(",", ":")) + "]"
        self._requete(self._url(self.sid), data=paquet.encode("utf-8"))
        etat: dict = {}
        debut = self._horloge()
        while self._horloge() - debut < DUREE_MAX_SESSION_S:
            brut = self._requete(self._url(self.sid)).decode("utf-8", "ignore")
            for recu in _paquets(brut):
                _fusionner(etat, recu)
            if etat.get("requestId") == request_id:
                return etat
            self._pause(DELAI_POLL_S)
        raise CollecteError(f"Winamax : pas de réponse à {payload.get('route')!r} "
                            f"en {DUREE_MAX_SESSION_S:.0f} s")

    def fermer(self) -> None:
        if self.sid:
            try:
                self._requete(self._url(self.sid), data=b"41")
            except CollecteError:
                pass
            self.sid = None


def _respecter_cadence(horloge=time.monotonic, pause=time.sleep) -> None:
    avant = _dernier_appel.get(HOTE)
    if avant is not None:
        reste = DELAI_MIN_S - (horloge() - avant)
        if reste > 0:
            pause(reste)
    _dernier_appel[HOTE] = horloge()


def _collecter_route(route: str, ouvrir=None) -> dict:
    _respecter_cadence()
    session = _Session(ouvrir=ouvrir)
    request_id = f"muse-paris-{int(time.time() * 1000)}"
    try:
        session.ouvrir()
        return session.demander({"route": route, "requestId": request_id}, request_id)
    finally:
        session.fermer()


def collecter_tournoi(tournoi_id: int | str = 4, ouvrir=None) -> list[Releve]:
    """Marchés principaux des matchs d'un tournoi (route ``tournament:{id}``)."""
    etat = _collecter_route(f"tournament:{tournoi_id}", ouvrir=ouvrir)
    releves = parser_etat(etat)
    if not releves:
        raise CollecteError(f"Winamax : aucun relevé pour le tournoi {tournoi_id} "
                            "(réponse vide ou format changé)")
    return releves


def collecter_evenement(match_id: int | str, ouvrir=None) -> list[Releve]:
    """Tous les marchés d'un match (route ``match:{id}``)."""
    etat = _collecter_route(f"match:{match_id}", ouvrir=ouvrir)
    releves = parser_etat(etat)
    if not releves:
        raise CollecteError(f"Winamax : aucun relevé pour le match {match_id}")
    return releves


def collecter(tournoi_ids=None, ouvrir=None) -> list[Releve]:
    """Collecte plusieurs tournois dans UNE session ; un échec n'arrête pas les autres.

    Le front réutilise sa session socket.io en naviguant : on fait de
    même (une poignée de main, une route par tournoi) plutôt qu'une
    session par tournoi — plus poli et plus rapide.
    """
    tournoi_ids = list(TOURNOIS_DEFAUT) if tournoi_ids is None else list(tournoi_ids)
    _respecter_cadence()
    session = _Session(ouvrir=ouvrir)
    out: list[Releve] = []
    premiere_erreur: CollecteError | None = None
    debut_collecte = time.monotonic()
    try:
        session.ouvrir()
        for tournoi_id in tournoi_ids:
            if time.monotonic() - debut_collecte > BUDGET_COLLECTE_S:
                # Budget atteint : rendre ce qu'on a plutôt que de
                # pendre le passage (constaté §C26 : 600 s dépassés).
                premiere_erreur = premiere_erreur or CollecteError(
                    "Winamax : budget collecte atteint, tournois restants sautés")
                break
            request_id = f"muse-paris-{int(time.time() * 1000)}-{tournoi_id}"
            try:
                etat = session.demander(
                    {"route": f"tournament:{tournoi_id}", "requestId": request_id},
                    request_id)
                releves = parser_etat(etat)
                if not releves:
                    raise CollecteError(
                        f"Winamax : aucun relevé pour le tournoi {tournoi_id}")
                out.extend(releves)
            except CollecteError as e:
                premiere_erreur = premiere_erreur or e
    finally:
        session.fermer()
    if not out and premiere_erreur is not None:
        raise premiere_erreur
    return out


def collecter_menu(ouvrir=None) -> dict:
    """État ``menu`` brut (sports/catégories/tournois) pour découvrir les ids."""
    _respecter_cadence()
    session = _Session(ouvrir=ouvrir)
    try:
        session.ouvrir()
        request_id = f"muse-paris-{int(time.time() * 1000)}"
        session._requete(session._url(session.sid),
                         data=('42["m",' + json.dumps(
                             {"menu": True, "clientTime": int(time.time() * 1000),
                              "requestId": request_id},
                             separators=(",", ":")) + "]").encode("utf-8"))
        etat: dict = {}
        debut = time.monotonic()
        while time.monotonic() - debut < DUREE_MAX_SESSION_S:
            brut = session._requete(session._url(session.sid)).decode("utf-8", "ignore")
            for recu in _paquets(brut):
                _fusionner(etat, recu)
            if etat.get("tournaments") and len(etat["tournaments"]) > 50:
                return etat
            time.sleep(DELAI_POLL_S)
        return etat
    finally:
        session.fermer()
