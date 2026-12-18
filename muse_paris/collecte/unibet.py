"""Adaptateur Unibet FR — pages SSR publiques et API live de unibet.fr.

Unibet FR ne tourne **pas** sur Kambi : le slug Kambi ``ub`` répond
bien en JSON public, mais ce sont les prix Unibet international
(vérifié le 2026-12-12 sur Brest–Troyes : ``ub`` 1,78/3,70/4,20
contre 1,74/3,60/3,90 sur unibet.fr). Le ``.fr`` est sur la
plateforme FDJ United (même famille d'ids que FDJ/ZEbet). Deux
voies publiques, vérifiées en réel le 2026-12-12 avec notre
User-Agent honnête :

1. **Pages événements SSR** : ``GET /paris-football/france/
   ligue-1-mcdonalds/3402798/brest-vs-troyes`` rend un HTML dont le
   bloc ``<script type="application/json">`` contient
   ``EventsDetail.events[0].groupedMarkets`` — tous les marchés
   pré-match avec prix en chaîne française (``"1,74"``), ``spread``
   pour les lignes, drapeaux ``suspended``/``hidden``. Les pages
   ligue (``/paris-football/france/ligue-1-mcdonalds``) contiennent
   les liens d'événements : découverte par extraction des ``href``.
2. **API live** : ``GET /services-api/sportsbookdata/current/
   events/live/topmarket`` (déclarée dans ``app.config`` du front :
   ``pselLiveInitialUrl``) rend un JSON d'items chaînés par
   ``parent`` : ``l{id}`` événement, ``m{id}`` marché top,
   ``o{id}`` issue avec ``price``. Un endpoint delta existe
   (``…/delta/events/live/topmarket/from``) ; cet adaptateur fait
   des relevés ponctuels sur l'endpoint initial.

Attention DataDome : la racine ``https://www.unibet.fr/`` répond
403 avec un challenge DataDome (``captcha-delivery.com``) à notre
User-Agent/IP, alors que les pages sport/événements et l'API live
répondent 200. On ne contourne pas : si un 403 survient,
``CollecteError`` et arrêt. La voie est donc réelle mais fragile
(le filtrage peut s'étendre) — voir docs/FOURNISSEURS_COTES.md.

Cadence : pages événements lourdes (~2,5 Mo de HTML) — 5 s entre
pages, plafond d'événements par collecte. Horodatage prix : aucun
côté source (``up``/``down`` indiquent un sens de variation, pas un
instant) ; ``modifie_le`` reste ``None``.
"""
from __future__ import annotations

import json
import re
import time
import http.client
import urllib.error
import urllib.request

from .base import Releve, maintenant_iso
from .http import get_texte, USER_AGENT, CollecteError, get_json

BASE = "https://www.unibet.fr"
URL_LIVE = f"{BASE}/services-api/sportsbookdata/current/events/live/topmarket"
DELAI_MIN_S = 20.0          # cadence de cycle conseillée
DELAI_ENTRE_PAGES_S = 5.0   # entre deux pages événements d'une collecte (§C35 : 3,5 → 5,0, DataDome)
TIMEOUT_S = 25

# Chemins de ligues (slugs du front, vérifiés en réel le 2026-12-12 :
# page 200 avec liens d'événements). Les slugs devinés qui répondent
# 404 ne sont pas listés : ne jamais deviner un slug sans le vérifier.
LIGUES_DEFAUT = {
    "ligue1": "/paris-football/france/ligue-1-mcdonalds",
    "ligue2": "/paris-football/france/ligue-2-bkt",
    "premier_league": "/paris-football/angleterre/premier-league",
    "championship": "/paris-football/angleterre/championship",
    "laliga": "/paris-football/espagne/laliga",
    "serie_a": "/paris-football/italie/serie-a",
    "bundesliga": "/paris-football/allemagne/bundesliga-1",
    "portugal": "/paris-football/portugal/liga-portugal",
    "champions_league": "/paris-football/coupes-d-europe/championsleague",
    "nba": "/paris-basketball/usa/nba",
}

_dernier_appel: dict[str, float] = {}
import threading as _threading
_VERROU_DELAI = _threading.Lock()


def _prix(v) -> float | None:
    """Prix Unibet (``"1,74"`` ou nombre) → float, None si invalide."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v) if v > 1.0 else None
    if isinstance(v, str):
        try:
            p = float(v.replace(",", "."))
        except ValueError:
            return None
        return p if p > 1.0 else None
    return None


def _nom_marche(description: str, nb_issues: int) -> str:
    bas = (description or "").strip().lower()
    if bas.startswith("1 n 2") and "handicap" not in bas:
        return "Full Time" if nb_issues == 3 else "Match Odds"
    # Total du MATCH uniquement : « Plus / Moins But(s) - <équipe> »,
    # « Plus / Moins Tirs » ou « … Point(s) - QT » commencent pareil
    # mais ne sont pas le total du match — les mapper « Total »
    # fabriquerait de fausses values (critique §C23, vérifié en réel
    # le 2026-12-12 dans l'archive).
    if re.fullmatch(r"plus / moins [\d.,]+ (but|point)\(s\)", bas):
        return "Total"
    if "handicap" in bas:
        return "Spread"
    return description


def _selection(description: str, spread) -> tuple[str, float | None]:
    """Libellé normalisé + ligne depuis une issue SSR/live.

    « Plus 2.5 » → ("Over", 2.5) ; « Moins 2.5 » → ("Under", 2.5) ;
    « N » (nul 1N2) → "Draw" ; handicaps : le ``spread`` source fait
    foi (signe inclus, ex. -3/+3), libellé conservé tel quel.
    """
    desc = (description or "").strip()
    m = re.match(r"^Plus\s+(\d+(?:[.,]\d+)?)$", desc)
    if m:
        return "Over", float(m.group(1).replace(",", "."))
    m = re.match(r"^Moins\s+(\d+(?:[.,]\d+)?)$", desc)
    if m:
        return "Under", float(m.group(1).replace(",", "."))
    if desc == "N":
        return "Draw", None
    ligne = float(spread) if isinstance(spread, (int, float)) and not isinstance(spread, bool) else None
    return desc, ligne


def parser_evenement_json(detail: dict, releve_le: str | None = None) -> list[Releve]:
    """Parse un ``EventsDetail`` (ou un événement seul) en relevés. Pure."""
    releve_le = releve_le or maintenant_iso()
    if not isinstance(detail, dict):
        return []
    evenements = detail.get("events") if "events" in detail else [detail]
    releves: list[Releve] = []
    for ev in evenements or []:
        if not isinstance(ev, dict) or not ev.get("id"):
            continue
        chemin = ev.get("path") or {}
        ligue = ((chemin.get("league") or {}).get("label")
                 if isinstance(chemin.get("league"), dict) else chemin.get("League"))
        for groupe in ev.get("groupedMarkets") or []:
            for marche in groupe.get("markets") or []:
                if marche.get("suspended"):
                    continue
                issues = []
                for o in marche.get("outcomes") or []:
                    if o.get("suspended") or o.get("hidden"):
                        continue
                    cote = _prix(o.get("price"))
                    if cote is None:
                        continue
                    issues.append((o, cote))
                if not issues:
                    continue
                nom_marche = _nom_marche(marche.get("description") or groupe.get("description") or "",
                                         len(issues))
                for o, cote in issues:
                    selection, ligne = _selection(o.get("description") or "", o.get("spread"))
                    if ligne == 0.0 and not any(
                            mot in (marche.get("description") or "").lower()
                            for mot in ("handicap", "remboursé")):
                        ligne = None  # spread=0 = pas de ligne (hors handicaps)
                    releves.append(Releve(
                        source="unibet",
                        evenement_id=str(ev["id"]),
                        evenement=ev.get("descDisplay") or ev.get("description") or "",
                        marche=nom_marche,
                        selection=selection,
                        cote=cote,
                        debut_evenement=ev.get("parsedStart"),
                        ligne=ligne,
                        statut="OPEN",
                        modifie_le=None,
                        releve_le=releve_le,
                        extra={
                            "marche_brut": marche.get("description"),
                            "groupe": groupe.get("description"),
                            "marketId": marche.get("id"),
                            "outcomeId": o.get("id"),
                            "selection_brute": o.get("description"),
                            "spread": o.get("spread"),
                            "ligue": ligue,
                            "sportCode": ev.get("sportCode"),
                            "eventKind": ev.get("eventKind"),
                        },
                    ))
    return releves


def extraire_json_ssr(html: str) -> dict | None:
    """Extrait le bloc JSON SSR (``application/json``) d'une page unibet.fr."""
    m = re.search(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def parser_page_evenement(html: str, releve_le: str | None = None) -> list[Releve]:
    """Parse le HTML SSR d'une page événement. Pure."""
    data = extraire_json_ssr(html)
    if not data or "EventsDetail" not in data:
        return []
    return parser_evenement_json(data["EventsDetail"], releve_le)


def extraire_chemins_evenements(html: str) -> list[str]:
    """Chemins d'événements (``/paris-…/{id}/{slug}``) liés dans une page. Pure."""
    chemins = re.findall(r'href="(/paris-[^"]*/\d{6,}/[^"]*)"', html)
    vus: list[str] = []
    for c in chemins:
        if c not in vus:
            vus.append(c)
    return vus


def parser_live(payload: dict, releve_le: str | None = None) -> list[Releve]:
    """Parse la réponse topmarket live (items l/m/o chaînés). Pure."""
    releve_le = releve_le or maintenant_iso()
    items = (payload or {}).get("items") or {}
    releves: list[Releve] = []
    for cle, o in items.items():
        if not cle.startswith("o") or not isinstance(o, dict):
            continue
        cote = _prix(o.get("price"))
        if cote is None:
            continue
        marche = items.get(o.get("parent") or "") or {}
        ev_cle = marche.get("parent") or ""
        ev = items.get(ev_cle) or {}
        if not ev:
            continue
        selection, ligne = _selection(o.get("desc") or "", o.get("spread"))
        if ligne == 0.0 and "handicap" not in (marche.get("desc") or "").lower():
            ligne = None
        debut = None
        start = ev.get("start")
        if isinstance(start, str) and re.fullmatch(r"\d{10}", start):
            # Format source AAMMJJHHMM (ex. "2612112030" = 2026-12-11 20:30).
            debut = (f"20{start[0:2]}-{start[2:4]}-{start[4:6]}"
                     f"T{start[6:8]}:{start[8:10]}:00Z")
        releves.append(Releve(
            source="unibet",
            evenement_id=ev_cle.lstrip("l") or cle[1:],
            evenement=(ev.get("desc") or "").replace(" vs ", " - "),
            marche=_nom_marche(marche.get("desc") or "", 0),
            selection=selection,
            cote=cote,
            debut_evenement=debut,
            ligne=ligne,
            statut="OPEN",
            modifie_le=None,
            releve_le=releve_le,
            extra={
                "marche_brut": marche.get("desc"),
                "marketId": (o.get("parent") or "").lstrip("m"),
                "outcomeId": cle[1:],
                "selection_brute": o.get("desc"),
                "spread": o.get("spread"),
                "live": True,
                "score": ev.get("score"),
                "ligue": (ev.get("path") or {}).get("League"),
            },
        ))
    return releves


def _get_html(url: str, ouvrir=None, horloge=time.monotonic, pause=time.sleep) -> str:
    hote = urllib.request.urlparse(url).netloc
    # §C30 : ligues en parallèle — le délai poli par hôte doit rester
    # sérialisé, sinon 3 fils lisent le même "dernier appel" et
    # partent ensemble. Le verrou couvre attente + réservation.
    with _VERROU_DELAI:
        avant = _dernier_appel.get(hote)
        if avant is not None:
            reste = DELAI_ENTRE_PAGES_S - (horloge() - avant)
            if reste > 0:
                pause(reste)
        _dernier_appel[hote] = horloge()
    try:
        return get_texte(url, ouvrir=ouvrir,
                         headers={"Accept": "text/html"},
                         timeout=TIMEOUT_S)
    except CollecteError as e:
        raise CollecteError(f"Unibet {e}") from e
    finally:
        _dernier_appel[hote] = horloge()


def _est_defi_datadome(html: str) -> bool:
    """§C35 : page de défi DataDome (anti-bot) plutôt que page SSR.

    Signature observée le 2026-12-15 : HTML ~140 Ko avec marqueurs
    datadome/captcha et aucun JSON SSR extractible. Ce n'est ni un
    403 ni un changement de format : c'est un ralentissement
    anti-bot intermittent — on le nomme pour pouvoir le compter,
    et on ne contourne rien.
    """
    bas = html.lower()
    return "datadome" in bas and extraire_json_ssr(html) is None


# §C35 : bilan des échecs partiels de la dernière collecte. Avant,
# collecter_ligue/collecter avalaient les échecs par événement tant
# que le total n'était pas vide : la santé affichait 0 échec pendant
# que la moitié des pages événements tombait sur DataDome.
_VERROU_BILAN = _threading.Lock()
_BILAN: dict = {"evenements_tentes": 0, "evenements_echec": 0, "motifs": {}}


def _bilan_tenter() -> None:
    with _VERROU_BILAN:
        _BILAN["evenements_tentes"] += 1


def _bilan_echec(motif: str) -> None:
    with _VERROU_BILAN:
        _BILAN["evenements_echec"] += 1
        _BILAN["motifs"][motif] = _BILAN["motifs"].get(motif, 0) + 1


def dernier_bilan() -> dict:
    """Bilan des échecs partiels Unibet de la dernière collecte."""
    with _VERROU_BILAN:
        return {"evenements_tentes": _BILAN["evenements_tentes"],
                "evenements_echec": _BILAN["evenements_echec"],
                "motifs": dict(_BILAN["motifs"])}


def _motif_echec(e: CollecteError) -> str:
    texte = str(e)
    if "DataDome" in texte:
        return "datadome"
    if "aucun relevé parsé" in texte:
        return "page_sans_releves"
    return "autre"


MAX_REPRISES_DATADOME = 8   # §C35 : au-delà, le site bride — inutile d'insister


def _reprise_datadome_autorisee() -> bool:
    with _VERROU_BILAN:
        return _BILAN["motifs"].get("datadome", 0) < MAX_REPRISES_DATADOME


def collecter_evenement(chemin: str, ouvrir=None,
                        pause=time.sleep) -> list[Releve]:
    """Tous les marchés pré-match d'un événement (page SSR).

    §C35 : une page de défi DataDome donne droit à une seule reprise
    polie après 15 s, plafonnée à MAX_REPRISES_DATADOME par collecte
    (mesuré le 2026-12-15 : sans plafond, les reprises de 30 s
    faisaient dépasser 600 s à la collecte). Si le défi persiste,
    l'échec est nommé « DataDome » (compté, jamais contourné).
    """
    url = chemin if chemin.startswith("http") else BASE + chemin
    html = _get_html(url, ouvrir=ouvrir)
    if _est_defi_datadome(html):
        if _reprise_datadome_autorisee():
            pause(15.0)
            html = _get_html(url, ouvrir=ouvrir)
        if _est_defi_datadome(html):
            raise CollecteError(
                f"Unibet : défi DataDome persistant sur {chemin}")
    releves = parser_page_evenement(html)
    if not releves:
        raise CollecteError(f"Unibet : aucun relevé parsé sur {chemin} "
                            "(page sans EventsDetail ou format changé)")
    return releves


def collecter_ligue(chemin_ligue: str = LIGUES_DEFAUT["ligue1"],
                    max_evenements: int = 10, ouvrir=None) -> list[Releve]:
    """Événements d'une ligue : page ligue → pages événements (plafonnées)."""
    url = chemin_ligue if chemin_ligue.startswith("http") else BASE + chemin_ligue
    # Liens d'événements à venir sous le chemin de la ligue. Les
    # liens /paris-en-direct/ (matchs live) sont écartés : leurs pages
    # répondent 302 en boucle sans session (vérifié le 2026-12-12)
    # et un match déjà commencé ne sert pas la mesure pré-match.
    chemins = [c for c in extraire_chemins_evenements(_get_html(url, ouvrir=ouvrir))
               if c.startswith(chemin_ligue.rstrip("/") + "/")]
    out: list[Releve] = []
    premiere_erreur: CollecteError | None = None
    for chemin in chemins[:max_evenements]:
        _bilan_tenter()
        try:
            out.extend(collecter_evenement(chemin, ouvrir=ouvrir))
        except CollecteError as e:
            _bilan_echec(_motif_echec(e))
            premiere_erreur = premiere_erreur or e
    if not out and premiere_erreur is not None:
        raise premiere_erreur
    return out


def collecter_live(ouvrir=None) -> list[Releve]:
    """Marchés top des événements live (API sportsbookdata)."""
    payload = get_json(URL_LIVE, delai_min_s=DELAI_ENTRE_PAGES_S, ouvrir=ouvrir)
    if not isinstance(payload, dict):
        raise CollecteError("réponse Unibet live inattendue (pas un objet JSON)")
    releves = parser_live(payload)
    if not releves:
        raise CollecteError("Unibet live : aucun relevé parsé")
    return releves


def collecter(ligues=None, max_evenements: int = 5, ouvrir=None) -> list[Releve]:
    """Collecte les ligues demandées ; un échec n'arrête pas les autres.

    Plafond d'événements par ligue volontairement bas : chaque page
    événement coûte ~5 s de cadence polie, et le passage complet doit
    rester sous l'intervalle de 15 min du lanceur.
    """
    ligues = list(LIGUES_DEFAUT.values()) if ligues is None else list(ligues)
    with _VERROU_BILAN:
        _BILAN.update({"evenements_tentes": 0, "evenements_echec": 0,
                       "motifs": {}})
    out: list[Releve] = []
    premiere_erreur: CollecteError | None = None

    def _une(chemin):
        return collecter_ligue(chemin, max_evenements=max_evenements, ouvrir=ouvrir)

    # §C30 : ligues en parallèle — séquentiel, Unibet coûtait
    # ~353 s par passage (mesuré 2026-12-13), le premier poste books.
    # §C35 : délai inter-pages 3,5 → 5,0 s (le verrou par hôte
    # sérialise le débit quel que soit le nombre de fils : c'est lui
    # le limiteur, les fils ne font que recouvrir les latences).
    # DataDome servait des pages de défi sur ~la moitié des pages
    # événements (2026-12-15), signature d'un ralentissement
    # anti-bot sensible au débit. On baisse la pression, on ne
    # contourne rien.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=3) as ex:
        resultats = list(ex.map(lambda c: _essayer(_une, c), ligues))
    for rels, err in resultats:
        if err is not None:
            premiere_erreur = premiere_erreur or err
        out.extend(rels)
    if not out and premiere_erreur is not None:
        raise premiere_erreur
    return out


def _essayer(fn, chemin):
    try:
        return fn(chemin), None
    except CollecteError as e:
        return [], e
