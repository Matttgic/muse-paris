"""Cycle paper en un passage : collecte -> correspondance -> signaux -> journal.

Un passage fait, dans l'ordre :
1. Collecte des books FR jouables (PMU via Kambi, et les adaptateurs
   books FR disponibles), Pinnacle (ligues choisies d'après les chemins
   Kambi présents, voir collecte/pinnacle.py), Polymarket, PMU turf
   (prochaine course, détaillée) — chaque source tolère l'échec des
   autres. Relevés filtrés (sanité, rejets journalisés dans
   ``data/rejets.jsonl``) et dédupliqués -> archive ``data/releves.jsonl``.
2. Correspondance book ↔ référence, pour chaque book. Référence
   prioritaire : Pinnacle quand l'événement y est apparié et le marché
   couvert ; repli Polymarket sinon. La source de référence de chaque
   détection est journalisée (``reference_source``), le book visé aussi
   (préfixe de ``evenement`` : « kambi:… », « winamax:… »).
3. Profondeur Kambi : détail betoffer/event pour les seuls événements
   appariés (marchés complets), un appel par événement.
4. Probabilités de référence : Pinnacle déviggé Shin ; Polymarket
   (prix = probabilités, 1X2 reconstruit, normalisation). Une
   référence périmée (> 6 h sans mise à jour) fait rejeter la prise.
5. Signaux S1 (value) et S4 (favoris) sur chaque sélection appariée de
   chaque book ; S3 turf sur la prochaine course (modèle
   modele_turf.py, mise plate paper) ; S2 steam sur l'archive
   (steam.py). TOUTES les détections sont journalisées, prises ou
   rejetées avec motif. Déduplication par phase : une même opportunité
   (stratégie, événement, marché, sélection, cote inchangée) n'est pas
   re-journalisée à chaque passage ; un pari déjà pris sur la sélection
   bloque toute nouvelle prise (motif doublon). Mise paper Kelly 1/8
   plafonnée, bankroll paper dynamique (1 000 € + profits paper
   réalisés de la phase, plancher 100 €).
6. Clôtures : dernière cote OPEN de chaque sélection avant le début,
   marché COMPLET exigé (3 issues pour un 1X2), pour le book visé ET
   pour la référence (``p_cloture_reference`` — le critère CLV
   principal, voir docs/CRITIQUE.md §C1). La lecture par sélection
   (et non par instantané complet) est compatible avec la
   déduplication de l'archive : une cote inchangée n'est pas réécrite,
   son dernier relevé reste le prix en vigueur.
7. Résultats : rattachement des résultats des événements terminés
   (resultats.py), plafonné en appels par passage.

Phase : « test » par défaut. Le comptage officiel (phase « officiel »)
n'est lancé que par le lanceur après initialisation de l'époque
(lanceur.py) : les détections de test ne contaminent ni les compteurs,
ni la déduplication, ni la bankroll officielle (CRITIQUE.md §C19).

Aucun pari réel, aucune notification externe. Un passage unique par
invocation : la répétition (collecte continue) est une décision de
Matt, pas de ce module (voir lanceur.py, prêt mais inactif).
"""
from __future__ import annotations

import argparse
import json
import time
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturTimeout
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .collecte import kambi, pmu, polymarket
from .collecte.base import (Releve, ecrire_releves, ecrire_releves_stats,
                            filtrer_releves, lire_releves, maintenant_iso)
from .collecte.http import CollecteError
from .correspondance import (apparier, extraire_equipes, normaliser_nom,
                             score_equipe, score_evenements)
from .devig import devig
from .journal import Detection, Journal
from .kelly import mise as mise_kelly
from .strategies import signal_longshot, signal_value

BANKROLL_PAPER = 1000.0
LIQUIDITE_MIN = 1000.0        # liquidité Polymarket minimale pour une référence
AGE_REFERENCE_MAX_S = 6 * 3600.0   # référence plus vieille que 6 h = périmée
MISE_PLATE_TURF = 10.0        # S3 : mise plate paper (Kelly turf = modèle calibré d'abord)
FENETRE_ARCHIVE_JOURS = 0.5  # §C32 : cache mémoire = S2 seul (6 h + graine 6 h) ;
# clôtures et résultats lisent l'archive en flux ciblé (lire_releves_cibles),
# sans borne d'âge — un relevé de référence vieux de 4 jours reste le
# dernier état connu et doit compter dans la clôture.
FENETRE_STEAM_H = 6.0  # §C30 : mouvements ≤ 60 min détectés au passage suivant ;
                        # 6 h + graine couvrent largement les trous de collecte
                        # 24 h + graine d'état suffisent et bornent le coût
_CACHE_ARCHIVE = None  # CacheArchive du processus (lecture incrémentale)


def _archive_recente(archive):
    global _CACHE_ARCHIVE
    from .collecte.base import CacheArchive
    if _CACHE_ARCHIVE is None:
        _CACHE_ARCHIVE = CacheArchive()
    return _CACHE_ARCHIVE.lire(archive, fenetre_jours=FENETRE_ARCHIVE_JOURS)


def _fenetre_steam(releves, heures=FENETRE_STEAM_H):
    """Relevés des dernières ``heures`` + graine d'état cumulatif.

    La série de référence S2 est cumulative (dernier prix connu par
    sélection) : tronquer sans graine ferait disparaître des marchés
    dont le dernier relevé précède la fenêtre. La graine = dernier
    relevé de chaque (source, événement, marché, sélection, ligne)
    avant la fenêtre ; les mouvements entièrement antérieurs à la
    fenêtre ont déjà été journalisés aux passages précédents.
    """
    if not releves:
        return releves
    seuil = (datetime.now(timezone.utc) - timedelta(hours=heures)).isoformat(timespec="seconds")
    graines: dict[tuple, object] = {}
    recents = []
    for r in releves:
        if r.releve_le >= seuil:
            recents.append(r)
        else:
            cle = (r.source, r.evenement_id, r.marche, r.selection, r.ligne)
            actuel = graines.get(cle)
            if actuel is None or actuel.releve_le <= r.releve_le:  # égalité : le dernier écrit gagne (comme le tri stable du plein)
                graines[cle] = r
    return list(graines.values()) + recents
RECENCE_CLOTURE_H = 2.0       # l'archive doit avoir vu l'événement <= 2 h avant le début
# Betclic parle en POST gRPC-web (protocole de son front, lectures
# pures) : écart formel à la règle « GET publics » du projet.
# L'adaptateur est intégré mais inactif tant que Matt n'a pas validé
# cet écart (voir docs/FOURNISSEURS_COTES.md §6.2 et LANCEMENT.md).
# Passer à True avant l'initialisation de l'époque si validé :
# l'empreinte des paramètres couvre ce choix.
BETCLIC_POST_VALIDE = True  # validé par Matt le 2026-12-12 (versions FR vérifiées par recoupement)

# Marchés des books -> famille comparable à la référence.
_FAMILLES_KAMBI = {
    "Full Time": "1x2",
    "Match Odds - Regular Time": "1x2",
    "Match Odds": "moneyline",
    "Moneyline - Including Overtime": "moneyline",
    "Total Goals": "totaux",
    "Total Goals - Regular Time": "totaux",
    "Total Points - Including Overtime": "totaux",
    "Total Games": "totaux",
}
# Noms génériques (books FR : libellés FR ou EN selon le front).
_FAMILLES_GENERIQUES = {
    "1x2": "1x2", "résultat du match": "1x2", "resultat du match": "1x2",
    "résultat": "1x2", "full time": "1x2",
    "match odds": "moneyline", "vainqueur": "moneyline",
    "vainqueur du match": "moneyline", "moneyline": "moneyline",
    "total goals": "totaux", "nombre de buts": "totaux", "totaux": "totaux",
    "total": "totaux", "plus/moins": "totaux", "over/under": "totaux",
}
_FAMILLES_PAR_BOOK: dict[str, dict[str, str]] = {"kambi": _FAMILLES_KAMBI}


def famille_marche(book: str, marche: str) -> str | None:
    """Famille comparable (1x2/moneyline/totaux) d'un marché de book."""
    table = _FAMILLES_PAR_BOOK.get(book, {})
    if marche in table:
        return table[marche]
    return _FAMILLES_GENERIQUES.get((marche or "").strip().lower())


def _selection_canonique(famille: str, selection: str,
                         equipes: tuple[str, str] | None) -> str | None:
    """Sélection canonique : « 1 »/« X »/« 2 », Over/Under, ou nom d'équipe.

    Les books ne nomment pas les sélections pareil (Kambi : 1/X/2 ;
    books FR : noms d'équipes et « Nul »). La forme canonique est celle
    du journal, des clôtures et des résultats. None = irrésoluble
    (on préfère ne pas détecter plutôt que détecter faux).
    """
    sel = (selection or "").strip()
    if famille == "totaux":
        bas = sel.lower()
        if bas.startswith(("over", "plus")):
            return "Over"
        if bas.startswith(("under", "moins")):
            return "Under"
        return None
    if famille == "1x2":
        if sel in ("1", "X", "2"):
            return sel
        bas = sel.lower()
        if "nul" in bas or "draw" in bas or bas == "x":
            return "X"
        if equipes:
            if score_equipe(sel, equipes[0]) >= 0.8:
                return "1"
            if score_equipe(sel, equipes[1]) >= 0.8:
                return "2"
        return None
    return sel or None


def bankroll_courante(detections: list[Detection]) -> float:
    """Bankroll paper : 1 000 € + profits réalisés (plancher 100 €).

    Le Kelly se calcule sur la bankroll courante, pas sur un capital
    figé — sinon les mises ne reflètent ni les gains ni les pertes
    paper (critique §C7 de docs/CRITIQUE.md). L'appelant filtre par
    phase : la bankroll officielle ne dépend que des paris officiels.
    """
    profits = sum(d.profit_paper or 0.0 for d in detections)
    return max(100.0, BANKROLL_PAPER + profits)


def _prix(releve: Releve) -> float:
    """Probabilité implicite d'un relevé Polymarket (prix, sinon 1/cote)."""
    p = releve.extra.get("prix")
    if isinstance(p, (int, float)) and 0 < p < 1:
        return float(p)
    return 1.0 / releve.cote


def _normaliser_probs(probs: list[float]) -> list[float]:
    total = sum(probs)
    if total <= 0:
        return probs
    return [p / total for p in probs]


def references_polymarket(releves: list[Releve]) -> dict[str, dict]:
    """Probabilités de référence par événement Polymarket.

    Rend {evenement_id: {"1x2": {"1": p, "X": p, "2": p},
    "moneyline": {nom_normalisé: p}, "totaux": {ligne: {"Over": p, "Under": p}},
    "liquidite_min": float}}.
    """
    par_ev: dict[str, list[Releve]] = defaultdict(list)
    for r in releves:
        par_ev[r.evenement_id].append(r)
    out: dict[str, dict] = {}
    for ev_id, rels in par_ev.items():
        equipes = extraire_equipes(rels[0].evenement)
        ref: dict = {"1x2": None, "moneyline": {}, "totaux": {},
                     "liquidite_min": None}
        # 1X2 : trois marchés binaires « Will X win… » / « end in a draw »
        p_dom = p_nul = p_ext = None
        liq: list[float] = []
        for r in rels:
            q = r.marche
            if isinstance(r.extra.get("liquidite"), (int, float)):
                liq.append(float(r.extra["liquidite"]))
            if r.selection.lower() != "yes":
                continue
            m = re.match(r"Will (.+?) win on ", q)
            if m and equipes:
                if score_equipe(m.group(1), equipes[0]) >= 0.8:
                    p_dom = _prix(r)
                elif score_equipe(m.group(1), equipes[1]) >= 0.8:
                    p_ext = _prix(r)
            elif "end in a draw" in q:
                p_nul = _prix(r)
        if None not in (p_dom, p_nul, p_ext):
            p1, px, p2 = _normaliser_probs([p_dom, p_nul, p_ext])
            ref["1x2"] = {"1": p1, "X": px, "2": p2}
        # Moneyline 2 issues : marché dont les sélections sont les équipes
        par_marche: dict[str, list[Releve]] = defaultdict(list)
        for r in rels:
            par_marche[r.marche].append(r)
        for marche, mrels in par_marche.items():
            sels = {normaliser_nom(r.selection) for r in mrels}
            if equipes and len(mrels) == 2 and len(sels) == 2:
                if all(any(score_equipe(r.selection, e) >= 0.8 for e in equipes)
                       for r in mrels) and "spread" not in marche.lower():
                    probs = _normaliser_probs([_prix(r) for r in mrels])
                    for r, p in zip(mrels, probs):
                        ref["moneyline"][normaliser_nom(r.selection)] = p
            # Totaux : « … O/U 2.5 » Over/Under
            m = re.search(r"O/U\s*([0-9]+(?:\.[0-9]+)?)", marche)
            if m:
                ligne = float(m.group(1))
                cotes = {r.selection: r for r in mrels
                         if r.selection in ("Over", "Under")}
                if len(cotes) == 2:
                    po, pu = _normaliser_probs([_prix(cotes["Over"]), _prix(cotes["Under"])])
                    ref["totaux"][ligne] = {"Over": po, "Under": pu}
        if liq:
            ref["liquidite_min"] = min(liq)
        majs = [r.modifie_le for r in rels if r.modifie_le]
        ref["maj_max"] = max(majs) if majs else None
        out[ev_id] = ref
    return out


def references_pinnacle(releves: list[Releve]) -> dict[str, dict]:
    """Probabilités de référence depuis les relevés Pinnacle (devig Shin).

    Format de l'adaptateur (collecte/pinnacle.py) : marché « Full Time »
    (3 issues, sélections = équipes + « Draw », designation home/draw/
    away), « Match Odds » (2 issues), « Total » (Over/Under + ligne).
    Période 0 uniquement (match entier) ; pour les totaux, la ligne
    principale (isAlternate=False) prime à ligne égale. Même structure
    de sortie que references_polymarket. Pinnacle ne fournit pas
    d'horodatage de prix : ``maj_max`` = dernier relevé_le (borne haute
    de fraîcheur, cache CDN ~15 min — voir collecte/pinnacle.py).
    """
    par_ev: dict[str, list[Releve]] = defaultdict(list)
    for r in releves:
        if (r.extra.get("period") or 0) == 0:
            par_ev[r.evenement_id].append(r)
    out: dict[str, dict] = {}
    for ev_id, rels in par_ev.items():
        ref: dict = {"1x2": None, "moneyline": {}, "totaux": {},
                     "liquidite_min": None}
        par_marche: dict[tuple, list[Releve]] = defaultdict(list)
        for r in rels:
            par_marche[(r.marche, r.ligne)].append(r)
        for (marche, ligne), mrels in par_marche.items():
            # À ligne égale, écarter les lignes alternatives si la
            # principale est présente.
            principales = [r for r in mrels if not r.extra.get("isAlternate")]
            if principales:
                mrels = principales
            if len(mrels) < 2:
                continue
            probs = devig([r.cote for r in mrels], "shin")
            if marche == "Full Time" and len(mrels) == 3:
                cle = {"home": "1", "draw": "X", "away": "2"}
                ref["1x2"] = {cle.get(r.extra.get("designation"), r.selection): p
                              for r, p in zip(mrels, probs)}
            elif marche == "Match Odds" and len(mrels) == 2:
                for r, p in zip(mrels, probs):
                    ref["moneyline"][normaliser_nom(r.selection)] = p
            elif marche == "Total" and ligne is not None:
                ref["totaux"][float(ligne)] = {r.selection: p
                                               for r, p in zip(mrels, probs)}
        ref["maj_max"] = max((r.releve_le for r in rels), default=None)
        out[ev_id] = ref
    return out


def _age_reference_s(ref: dict, maintenant: datetime | None = None) -> float | None:
    maj = ref.get("maj_max")
    if not maj:
        return None
    try:
        t = datetime.fromisoformat(str(maj).replace("Z", "+00:00"))
    except ValueError:
        return None
    maintenant = maintenant or datetime.now(timezone.utc)
    return max(0.0, (maintenant - t).total_seconds())


def _p_reference(ref: dict, famille: str, releve_book: Releve,
                 inverse: bool) -> float | None:
    """Probabilité de référence pour une sélection canonique donnée."""
    if famille == "1x2" and ref.get("1x2"):
        cle = releve_book.selection
        if inverse and cle in ("1", "2"):
            cle = "2" if cle == "1" else "1"
        return ref["1x2"].get(cle)
    if famille == "moneyline" and ref.get("moneyline"):
        for nom, p in ref["moneyline"].items():
            if score_equipe(releve_book.selection, nom) >= 0.8:
                return p
        return None
    if famille == "totaux" and releve_book.ligne is not None:
        tot = ref.get("totaux", {}).get(float(releve_book.ligne))
        if tot:
            return tot.get(releve_book.selection)
    return None


def detections_pour_appariement(releves_book: list[Releve], ref: dict,
                               inverse: bool, nom_evenement: str,
                               debut: str | None,
                               deja_mise: dict[str, float],
                               source_ref: str = "polymarket",
                               evenement_ref: str | None = None,
                               bankroll: float = BANKROLL_PAPER,
                               maintenant: datetime | None = None,
                               book: str = "kambi") -> list[Detection]:
    """Détections S1/S4 pour un événement apparié (toutes journalisées)."""
    out: list[Detection] = []
    liq = ref.get("liquidite_min")
    age = _age_reference_s(ref, maintenant)
    equipes = extraire_equipes(nom_evenement)
    for r in releves_book:
        famille = famille_marche(book, r.marche)
        if famille is None:
            continue
        selection = _selection_canonique(famille, r.selection, equipes)
        if selection is None:
            continue
        canonique = Releve(source=r.source, evenement_id=r.evenement_id,
                           evenement=r.evenement, marche=r.marche,
                           selection=selection, cote=r.cote, ligne=r.ligne)
        p = _p_reference(ref, famille, canonique, inverse)
        if p is None:
            continue
        ev_id = f"{book}:{r.evenement_id}"
        for strategie, signal in (("S1", signal_value), ("S4", signal_longshot)):
            dec = signal(r.cote, p)
            motif = dec.motif
            prise = dec.prise
            if prise and source_ref == "polymarket" and liq is not None \
                    and liq < LIQUIDITE_MIN:
                prise, motif = False, f"liquidité Polymarket faible ({liq:.0f})"
            if prise and age is not None and age > AGE_REFERENCE_MAX_S:
                prise, motif = False, f"référence {source_ref} périmée ({age / 3600:.1f} h)"
            mise = 0.0
            if prise:
                mise = mise_kelly(r.cote, p, bankroll,
                                  deja_mise_evenement=deja_mise.get(ev_id, 0.0))
                if mise <= 0:
                    prise, motif = False, "plafond événement atteint"
                else:
                    deja_mise[ev_id] = deja_mise.get(ev_id, 0.0) + mise
            marche_det = f"{famille}:{r.marche}"
            if r.ligne is not None:
                marche_det += f"@{r.ligne:g}"
            out.append(Detection(
                strategie=strategie, evenement=ev_id,
                marche=marche_det, selection=selection,
                cote_prise=r.cote, p_reference=round(p, 6),
                debut_evenement=debut,
                cote_reference=round(1.0 / p, 4) if p > 0 else None,
                age_prix_reference_s=round(age, 1) if age is not None else None,
                reference_source=source_ref,
                evenement_reference=evenement_ref,
                prise=prise, motif_rejet=None if prise else motif,
                mise_paper=mise,
            ))
    return out


MASSE_MIN_CENTIMES = 1_000_000    # pool SG < 10 000 € : trop petit (STRATEGIES.md)
FENETRE_TURF_MAX_MIN = 30.0       # S3 vise T-2 : au-delà de 30 min avant le
                                  # départ, le pool n'est pas formé (cadence
                                  # de passage ~15 min) ; après le départ,
                                  # le rapport lu est la clôture, pas un T-2


def detections_turf(participants: list[dict], evenement_id: str,
                    libelle: str, debut: str | None,
                    discipline_musique: str | None = None,
                    beta: float | None = None, alpha: float | None = None,
                    masse_centimes: float | None = None,
                    maintenant: datetime | None = None) -> list[Detection]:
    """Détections S3 pour une course : modèle vs rapport probable SG.

    Tous les chevaux évalués sont journalisés (prises et rejetées).
    Mise plate paper (STRATEGIES.md : le Kelly turf attend un modèle
    calibré). La « référence » est le modèle : p_reference = p modèle
    mélangée, cote_reference = 1/p. Garde-fous (critique §C18) : pas
    de prise sans musique (le modèle n'a alors presque rien à dire),
    pas de prise sur un pool trop petit (notre mise y déplacerait le
    rapport, et les rapports y sont bruités).
    """
    from . import modele_turf
    from .strategies import signal_turf_pool

    beta = modele_turf.BETA_DEFAUT if beta is None else beta
    alpha = modele_turf.ALPHA_POOL_DEFAUT if alpha is None else alpha
    chevaux = [p for p in participants
               if isinstance(p.get("rapport"), (int, float)) and p["rapport"] > 1.0]
    if len(chevaux) < 3:
        return []
    rapports = [float(p["rapport"]) for p in chevaux]
    probs = modele_turf.probabilites(chevaux, rapports, beta, alpha,
                                     discipline_musique)
    out: list[Detection] = []
    for p, rapport, prob in zip(chevaux, rapports, probs):
        dec = signal_turf_pool(rapport, prob)
        prise, motif = dec.prise, dec.motif
        if prise and not p.get("musique"):
            prise, motif = False, "musique absente (modèle sans forme)"
        if prise and masse_centimes is None:
            # §C27 : sans citations, la masse est inconnue ; l'ancienne
            # garde (masse is not None) laissait passer ces prises.
            prise, motif = False, "masse de pool inconnue (citations absentes)"
        if prise and masse_centimes is not None and masse_centimes < MASSE_MIN_CENTIMES:
            prise, motif = False, f"pool trop petit ({masse_centimes / 100:.0f} €)"
        if prise and debut:
            # §C27 : S3 est pré-enregistrée à T-2. Une détection après
            # l'heure de départ lit le rapport de clôture (l'avantage
            # mesuré contre l'argent tardif devient circulaire) ; une
            # détection des heures avant lit un pool non formé.
            try:
                depart = datetime.fromisoformat(debut.replace("Z", "+00:00"))
                ref = maintenant or datetime.now(timezone.utc)
                ecart_min = (depart - ref).total_seconds() / 60.0
                if ecart_min <= 0:
                    prise, motif = False, "détection après l'heure de départ"
                elif ecart_min > FENETRE_TURF_MAX_MIN:
                    prise, motif = False, (f"trop tôt avant le départ "
                                           f"({ecart_min:.0f} min, cible T-2)")
            except ValueError:
                pass
        out.append(Detection(
            strategie="S3", evenement=f"pmu:{evenement_id}",
            marche="turf:simple_gagnant", selection=f"cheval:{p.get('num')}",
            cote_prise=rapport, p_reference=round(prob, 6),
            debut_evenement=debut,
            cote_reference=round(1.0 / prob, 4) if prob > 0 else None,
            reference_source="modele_turf",
            evenement_reference=evenement_id,
            prise=prise, motif_rejet=None if prise else motif,
            mise_paper=MISE_PLATE_TURF if prise else 0.0,
        ))
    return out


def _instant(brut: str | None) -> datetime | None:
    if not brut:
        return None
    try:
        return datetime.fromisoformat(str(brut).replace("Z", "+00:00"))
    except ValueError:
        return None


def _derniers_par_selection(rels: list[Releve], debut: datetime,
                            famille: str,
                            equipes: tuple[str, str] | None) -> dict[str, Releve]:
    """Dernier relevé de chaque sélection canonique, strictement avant le début."""
    derniers: dict[str, Releve] = {}
    for r in rels:
        t = _instant(r.releve_le)
        if t is None or t >= debut:
            continue
        selection = _selection_canonique(famille, r.selection, equipes)
        if selection is None:
            continue
        actuel = derniers.get(selection)
        if actuel is None or _instant(actuel.releve_le) < t:
            derniers[selection] = r
    return derniers


_ORDRES = {"1x2": ["1", "X", "2"], "totaux": ["Over", "Under"]}


def capturer_clotures(detections: list[Detection], archive: list[Releve],
                      maintenant: datetime | None = None) -> int:
    """Remplit cotes_cloture des détections dont l'événement a commencé.

    Clôture = dernier relevé OPEN de chaque sélection avant le début,
    marché COMPLET exigé (toutes les issues de la famille, pour le
    devig) et archive ayant vu l'événement dans les 2 h avant le
    début (sinon le « dernier prix » peut décrire un marché mort
    depuis des jours). Rend le nombre de détections enrichies.
    """
    maintenant = maintenant or datetime.now(timezone.utc)
    par_cle: dict[tuple, list[Releve]] = defaultdict(list)
    noms: dict[tuple, str] = {}
    for r in archive:
        book = r.source.split(":", 1)[0]
        par_cle[(book, r.evenement_id, r.marche)].append(r)
        noms[(book, r.evenement_id)] = r.evenement
    n = 0
    for d in detections:
        if d.cotes_cloture is not None or not d.debut_evenement:
            continue
        debut = _instant(d.debut_evenement)
        if debut is None or debut > maintenant:
            continue
        book, _, ev_id = d.evenement.partition(":")
        marche_book = d.marche.split(":", 1)[-1]
        ligne_cible = None
        if "@" in marche_book:
            marche_book, _, ligne_txt = marche_book.partition("@")
            try:
                ligne_cible = float(ligne_txt)
            except ValueError:
                continue
        # §C31 : les relevés PMU portent le marché complet
        # (« turf:simple_gagnant ») là où les books portent le suffixe ;
        # sans ce repli, aucune clôture S3 n'était jamais capturée.
        rels_bruts = par_cle.get((book, ev_id, marche_book)) or \
            par_cle.get((book, ev_id, d.marche), [])
        rels = [r for r in rels_bruts
                if ligne_cible is None or r.ligne == ligne_cible]
        if not rels:
            continue
        famille = d.marche.split(":", 1)[0]
        equipes = extraire_equipes(noms.get((book, ev_id), ""))
        derniers = _derniers_par_selection(rels, debut, famille, equipes)
        attendues = {"1x2": {"1", "X", "2"}, "totaux": {"Over", "Under"}}.get(famille)
        if attendues is not None and set(derniers) != attendues:
            continue
        if famille == "moneyline" and len(derniers) != 2:
            continue
        if d.selection not in derniers:
            continue
        if any(r.statut != "OPEN" for r in derniers.values()):
            continue            # marché suspendu à la clôture : pas de clôture propre
        dernier_t = max(_instant(r.releve_le) for r in derniers.values())
        if dernier_t < debut - timedelta(hours=RECENCE_CLOTURE_H):
            continue            # archive aveugle près du début : clôture non fiable
        ordre = _ORDRES.get(famille) or list(derniers)
        d.cotes_cloture = [derniers[s].cote for s in ordre]
        d.indice_cloture = ordre.index(d.selection)
        d.cloture_lue_le = max(r.releve_le for r in derniers.values())
        n += 1
    return n


def capturer_clotures_reference(detections: list[Detection], archive: list[Releve],
                                maintenant: datetime | None = None) -> int:
    """Remplit p_cloture_reference : probabilité juste de la sélection à
    la clôture de la RÉFÉRENCE (dernier état connu avant le début).

    C'est le critère CLV principal (docs/CRITIQUE.md §C1) : battre la
    clôture du book visé ne suffit pas. L'état de clôture est construit
    par sélection (dernier relevé de chaque marché/sélection avant le
    début), compatible avec la déduplication de l'archive. La
    correspondance inverse (domicile/extérieur) est redéduite des noms
    d'événements archive.
    """
    maintenant = maintenant or datetime.now(timezone.utc)
    par_evenement: dict[tuple, list[Releve]] = defaultdict(list)
    for r in archive:
        if r.source in ("polymarket", "pinnacle"):
            par_evenement[(r.source, r.evenement_id)].append(r)
    noms_book = {(r.source.split(":", 1)[0], r.evenement_id): r.evenement
                 for r in archive if r.source not in ("polymarket", "pinnacle", "pmu")}
    noms_ref = {r.evenement_id: r.evenement for r in archive
                if r.source in ("polymarket", "pinnacle")}
    n = 0
    for d in detections:
        if d.p_cloture_reference is not None or not d.debut_evenement \
                or not d.evenement_reference:
            continue
        debut = _instant(d.debut_evenement)
        if debut is None or debut > maintenant:
            continue
        rels = par_evenement.get((d.reference_source, d.evenement_reference), [])
        if not rels:
            continue
        # État cumulatif : dernier relevé de chaque (marché, sélection, ligne)
        etat: dict[tuple, Releve] = {}
        for r in rels:
            t = _instant(r.releve_le)
            if t is None or t >= debut:
                continue
            cle = (r.marche, r.selection, r.ligne)
            actuel = etat.get(cle)
            if actuel is None or _instant(actuel.releve_le) < t:
                etat[cle] = r
        if not etat:
            continue
        instantane = list(etat.values())
        # §C34 : âge du relevé de référence le plus récent utilisé.
        _dernier = max(_instant(r.releve_le) for r in instantane)
        _age_min = (debut - _dernier).total_seconds() / 60.0
        if d.reference_source == "pinnacle":
            ref = references_pinnacle(instantane).get(d.evenement_reference)
        else:
            ref = references_polymarket(instantane).get(d.evenement_reference)
        if not ref:
            continue
        book, _, ev_book = d.evenement.partition(":")
        _, inverse = score_evenements(noms_book.get((book, ev_book), ""),
                                      noms_ref.get(d.evenement_reference, ""))
        famille = d.marche.split(":", 1)[0]
        ligne = None
        if "@" in d.marche:
            try:
                ligne = float(d.marche.rsplit("@", 1)[1])
            except ValueError:
                ligne = None
        faux = Releve(source=f"{book}:x", evenement_id=ev_book, evenement="",
                      marche="", selection=d.selection, cote=d.cote_prise,
                      ligne=ligne)
        p = _p_reference(ref, famille, faux, inverse)
        if p is None:
            continue
        d.age_cloture_reference_min = round(_age_min, 1)
        d.p_cloture_reference = round(p, 6)
        d.cloture_reference_lue_le = max(r.releve_le for r in instantane)
        n += 1
    return n


def _profondeur_utile(rels_listview: list[Releve], ref: dict) -> bool:
    """True si la référence couvre un marché absent du listView Kambi.

    Les lignes de totaux alternatives de la référence ne déclenchent
    pas la profondeur : le listView donne la ligne principale, et un
    appel par événement pour des lignes secondaires coûterait plus de
    temps de passage qu'elles ne rapportent de détections.
    """
    familles_couvertes: set[str] = set()
    for r in rels_listview:
        famille = famille_marche("kambi", r.marche)
        if famille:
            familles_couvertes.add(famille)
    if ref.get("1x2") and "1x2" not in familles_couvertes:
        return True
    if ref.get("moneyline") and "moneyline" not in familles_couvertes:
        return True
    if ref.get("totaux") and "totaux" not in familles_couvertes:
        return True
    return False


def _cle_detection(d: Detection) -> tuple:
    return (d.strategie, d.evenement, d.marche, d.selection)


def _ecrire_rejets(rejets: list[dict], source: str, chemin: Path) -> None:
    if not rejets:
        return
    chemin.parent.mkdir(parents=True, exist_ok=True)
    horodatage = maintenant_iso()
    with chemin.open("a", encoding="utf-8") as f:
        for rejet in rejets:
            f.write(json.dumps({"le": horodatage, "source": source, **rejet},
                               ensure_ascii=False) + "\n")



BUDGET_SOURCE_S = 600.0        # plafond par source et par tentative
BUDGET_PROFONDEUR_S = 240.0    # plafond total de la phase profondeur


def _avec_garde(nom: str, fonction, budget_s: float = BUDGET_SOURCE_S,
                tentatives: int = 2, pause=time.sleep):
    """Exécute une collecte avec reprise et budget temps.

    Une panne transitoire (connexion coupée, timeout) ne doit pas
    coûter toute la source pour le passage : une seconde tentative
    après courte pause. Le budget borne chaque tentative : une source
    qui pend ne peut plus retarder tout le passage indéfiniment.
    Lève CollecteError si les deux tentatives échouent.
    """
    derniere: Exception | None = None
    for essai in range(tentatives):
        if essai:
            pause(5.0)
        ex = ThreadPoolExecutor(max_workers=1)
        futur = ex.submit(fonction)
        try:
            return futur.result(timeout=budget_s)
        except FuturTimeout:
            derniere = CollecteError(
                f"{nom} : budget de {budget_s:.0f} s dépassé")
        except CollecteError as e:
            derniere = e
        finally:
            # Ne pas attendre un fil pendu : il finira (ou mourra avec
            # ses timeouts réseau) sans retarder le passage.
            ex.shutdown(wait=False, cancel_futures=True)
    raise derniere if derniere else CollecteError(f"{nom} : échec inconnu")


def _collecter_parallele(taches: dict) -> dict:
    """Lance les collectes indépendantes en parallèle.

    ``taches`` : {nom: fonction sans argument}. Rend
    {nom: résultat} pour les succès et {nom: CollecteError} pour les
    échecs — une source en panne n'empêche jamais les autres.
    """
    resultats: dict = {}
    if not taches:
        return resultats
    debuts: dict = {}
    fins: dict = {}

    def _chronometre(nom, fn):
        debuts[nom] = time.monotonic()
        try:
            return _avec_garde(nom, fn)
        finally:
            # §C29 : fin propre à chaque source. Calculer les durées
            # après coup (maintenant - début) donnait à toutes les
            # sources la durée du bloc parallèle entier.
            fins[nom] = time.monotonic()

    with ThreadPoolExecutor(max_workers=min(8, len(taches))) as ex:
        futurs = {nom: ex.submit(_chronometre, nom, fn)
                  for nom, fn in taches.items()}
        for nom, futur in futurs.items():
            try:
                resultats[nom] = futur.result()
            except CollecteError as e:
                resultats[nom] = e
            except Exception as e:  # jamais laisser une source tuer le passage
                resultats[nom] = CollecteError(f"{nom} {type(e).__name__}: {e}")
    resultats["__durees__"] = {
        nom: round(fins[nom] - debuts[nom], 1) for nom in debuts}
    return resultats

def _collecter_books(ouvrir, resume: dict, archive: Path,
                     chemin_rejets: Path) -> dict[str, list[Releve]]:
    """Collecte les books FR jouables disponibles. {book: relevés}."""
    books: dict[str, list[Releve]] = {}

    def _enregistrer(book: str, releves: list[Releve]) -> None:
        # Seuls les relevés sains alimentent appariement et détections :
        # un relevé aberrant rejeté à l'écriture ne doit pas produire
        # de détection (ni planter le journal).
        valides, rejets = filtrer_releves(releves)
        if book != "kambi":
            # Périmètre de mesure : les books FR exposent des milliers
            # de marchés annexes (props, handicaps) qu'aucune stratégie
            # ne lit ; les archiver gonflerait l'archive sans rien
            # mesurer. On ne garde que les familles comparables.
            gardes = [r for r in valides if famille_marche(book, r.marche)]
            if len(gardes) < len(valides):
                resume.setdefault("hors_perimetre", {})[book] = \
                    len(valides) - len(gardes)
            valides = gardes
        stats = ecrire_releves_stats(valides, archive)
        # Volume de santé = relevés collectés (avant déduplication) :
        # le nombre écrit chute mécaniquement quand les prix sont
        # stables, ce n'est pas une panne de source.
        resume["releves"][book] = len(valides)
        resume.setdefault("releves_ecrits", {})[book] = stats["ecrits"]
        if stats["doublons"]:
            resume.setdefault("doublons_archive", {})[book] = stats["doublons"]
        if rejets:
            resume.setdefault("rejets", {})[book] = len(rejets)
            _ecrire_rejets(rejets, book, chemin_rejets)
        books[book] = valides

    # Collecte parallèle : les sources sont indépendantes, une lente
    # (Betclic ~35 s/appel) ne retarde plus les autres ; chacune a sa
    # reprise et son budget (_avec_garde). L'écriture archive reste
    # séquentielle, dans le fil principal.
    taches: dict = {
        "kambi": lambda: kambi.collecter_multi("pmusportsfr", ouvrir=ouvrir),
    }
    # Books FR supplémentaires : adaptateurs optionnels (présents quand
    # leur voie d'accès propre est établie, voir FOURNISSEURS_COTES.md).
    books_fr = ["winamax", "unibet"] + (["betclic"] if BETCLIC_POST_VALIDE else [])
    for book in books_fr:
        try:
            module = __import__(f"muse_paris.collecte.{book}", fromlist=["collecter"])
        except ImportError:
            continue
        taches[book] = (lambda m=module: m.collecter(ouvrir=ouvrir))
    resultats = _collecter_parallele(taches)
    resume["durees_sources"] = resultats.pop("__durees__", {})
    for nom, resultat in resultats.items():
        if isinstance(resultat, CollecteError):
            resume["erreurs"][nom] = str(resultat)
        else:
            _enregistrer(nom, resultat)
    # §C35 : échecs partiels Unibet (pages événements en défi
    # DataDome avalées par l'adaptateur) — sans ce bilan, la santé
    # affichait 0 échec pendant que la moitié du catalogue manquait.
    if "unibet" in resultats and not isinstance(resultats["unibet"], CollecteError):
        from .collecte import unibet as _unibet
        bilan = _unibet.dernier_bilan()
        if bilan["evenements_echec"]:
            resume.setdefault("echecs_partiels", {})["unibet"] = bilan
    return books


def passage(archive: str | Path = "data/releves.jsonl",
            journal_chemin: str | Path = "data/journal.jsonl",
            profondeur: bool = True, ouvrir=None,
            avec_pinnacle: bool = True, avec_resultats: bool = True,
            phase: str = "test") -> dict:
    """Un passage complet. Rend le résumé chiffré du cycle."""
    archive, journal_chemin = Path(archive), Path(journal_chemin)
    chemin_rejets = archive.parent / "rejets.jsonl"
    resume: dict = {"releves": {}, "erreurs": {}, "appariements": {},
                    "detections": 0, "prises": 0, "clotures": 0,
                    "clotures_reference": 0, "doublons_ignores": 0,
                    "profondeur_evenements": 0, "detections_par_strategie": {},
                    "phase": phase}
    _t0 = time.monotonic()
    books = _collecter_books(ouvrir, resume, archive, chemin_rejets)
    resume["durees_phases"] = {"books": round(time.monotonic() - _t0, 1)}
    rel_kambi = books.get("kambi", [])
    rel_poly: list[Releve] = []
    rel_pinn: list[Releve] = []
    detail_pmu: dict | None = None

    def _enregistrer(source: str, releves: list[Releve]) -> list[Releve]:
        valides, rejets = filtrer_releves(releves)
        stats = ecrire_releves_stats(valides, archive)
        resume["releves"][source] = len(valides)
        resume.setdefault("releves_ecrits", {})[source] = stats["ecrits"]
        if stats["doublons"]:
            resume.setdefault("doublons_archive", {})[source] = stats["doublons"]
        if rejets:
            resume.setdefault("rejets", {})[source] = len(rejets)
            _ecrire_rejets(rejets, source, chemin_rejets)
        return valides

    taches_ref: dict = {
        "polymarket": lambda: polymarket.collecter(limite=50, pages=3, ouvrir=ouvrir),
        "pmu": lambda: pmu.collecter_prochaine_detaille(ouvrir=ouvrir),
    }
    if avec_pinnacle:
        from .collecte import pinnacle
        compteur: Counter = Counter()
        vus_ev: set[str] = set()
        for r in rel_kambi:
            if r.evenement_id not in vus_ev:
                vus_ev.add(r.evenement_id)
                compteur[r.extra.get("chemin") or ""] += 1
        ligues = pinnacle.ligues_pour_chemins(dict(compteur))
        if any(c.startswith("tennis/") for c in compteur):
            try:
                ligues += [l for l in pinnacle.ligues_tennis(ouvrir=ouvrir)
                           if l not in ligues]
            except CollecteError as e:
                resume["erreurs"]["pinnacle_tennis"] = str(e)
        resume["ligues_pinnacle"] = len(ligues)
        taches_ref["pinnacle"] = (
            lambda: pinnacle.collecter_multi(ligues, ouvrir=ouvrir, periodes=(0,)))
    _t0 = time.monotonic()
    resultats_ref = _collecter_parallele(taches_ref)
    resume.setdefault("durees_sources", {}).update(
        resultats_ref.pop("__durees__", {}))
    resume["durees_phases"]["references"] = round(time.monotonic() - _t0, 1)
    if isinstance(resultats_ref.get("pinnacle"), CollecteError):
        resume["erreurs"]["pinnacle"] = str(resultats_ref["pinnacle"])
    elif "pinnacle" in resultats_ref:
        rel_pinn = _enregistrer("pinnacle", resultats_ref["pinnacle"])
    if isinstance(resultats_ref.get("polymarket"), CollecteError):
        resume["erreurs"]["polymarket"] = str(resultats_ref["polymarket"])
    elif "polymarket" in resultats_ref:
        rel_poly = _enregistrer("polymarket", resultats_ref["polymarket"])
    if isinstance(resultats_ref.get("pmu"), CollecteError):
        resume["erreurs"]["pmu"] = str(resultats_ref["pmu"])
    elif "pmu" in resultats_ref:
        detail_pmu = resultats_ref["pmu"]
        detail_pmu["releves"] = _enregistrer("pmu", detail_pmu["releves"])
        if detail_pmu.get("sans_course"):
            resume.setdefault("sources_sans_activite", []).append("pmu")

    _t_phase = time.monotonic()
    journal = Journal(journal_chemin)
    # §C32 : lecture du journal en flux. On ne garde en mémoire que
    # les agrégats (bankroll, clés de déduplication, mises par
    # événement, clés S2) et les détections en attente de clôture —
    # le journal croît de ~40 000 lignes/jour, le charger entier
    # coûtait des gigaoctets.
    from .steam import cle_s2 as _cle_s2
    journalisees_passage: list[Detection] = []
    profits = 0.0
    deja_mise: dict[str, float] = defaultdict(float)
    # Déduplication (critique §C2), dans la phase du passage : même
    # opportunité à cote inchangée déjà journalisée -> ignorée ; pari
    # déjà pris sur la sélection -> toute nouvelle prise devient un
    # rejet « doublon ».
    vues: dict[tuple, float] = {}
    prises_cles: set[tuple] = set()
    cles_s2: set[tuple] = set()
    en_attente_cloture: list[tuple[int, Detection]] = []
    _maintenant = datetime.now(timezone.utc)
    for _idx, d in journal.lire_flux():
        if d.phase != phase:
            continue
        profits += d.profit_paper or 0.0
        vues[_cle_detection(d)] = d.cote_prise
        if d.prise:
            deja_mise[d.evenement] += d.mise_paper
            prises_cles.add(_cle_detection(d))
        _c = _cle_s2(d)
        if _c is not None:
            cles_s2.add(_c)
        _debut = _instant(d.debut_evenement)
        if _debut is not None and _debut <= _maintenant and (
                d.cotes_cloture is None or
                (d.evenement_reference and d.p_cloture_reference is None)):
            en_attente_cloture.append((_idx, d))
    if journal.lignes_illibles:
        resume["journal_lignes_illibles"] = journal.lignes_illibles
    bankroll = max(100.0, BANKROLL_PAPER + profits)
    resume["bankroll_paper"] = round(bankroll, 2)

    def journaliser(dets: list[Detection]) -> None:
        lot: list[Detection] = []
        for d in dets:
            d.phase = phase
            cle = _cle_detection(d)
            if vues.get(cle) == d.cote_prise:
                resume["doublons_ignores"] += 1
                continue
            if d.prise and cle in prises_cles:
                d.prise = False
                d.mise_paper = 0.0
                d.motif_rejet = "doublon : pari déjà pris sur cette sélection"
            vues[cle] = d.cote_prise
            if d.prise:
                prises_cles.add(cle)
            lot.append(d)
            resume["detections"] += 1
            resume["prises"] += 1 if d.prise else 0
            s = resume["detections_par_strategie"]
            s[d.strategie] = s.get(d.strategie, 0) + 1
        journal.ajouter_lot(lot)
        journalisees_passage.extend(lot)

    refs_pinn = references_pinnacle(rel_pinn) if rel_pinn else {}
    refs_poly = references_polymarket(rel_poly) if rel_poly else {}
    # §C29 : chronométrer aussi ce qui suit la collecte — au
    # 2026-12-13, ~48 % de la durée d'un passage n'était attribué
    # à aucune phase (journal, détections, archive/S2, clôtures).
    resume["durees_phases"]["journal"] = round(time.monotonic() - _t_phase, 1)
    _t_phase = time.monotonic()
    maintenant = datetime.now(timezone.utc)
    resume["evenements_commences_ignores"] = 0

    for book, rel_book in books.items():
        par_book: dict[str, list[Releve]] = defaultdict(list)
        for r in rel_book:
            par_book[r.evenement_id].append(r)
        # Référence prioritaire Pinnacle, repli Polymarket par événement.
        appariements: dict[str, tuple] = {}
        detail: dict = {}
        if rel_book and rel_pinn:
            corr = apparier(rel_book, rel_pinn)
            detail["pinnacle"] = len(corr.appariements)
            for app in corr.appariements:
                appariements[app.evenement_a] = (app, "pinnacle",
                                                 refs_pinn.get(app.evenement_b, {}))
        if rel_book and rel_poly:
            corr = apparier(rel_book, rel_poly)
            detail["polymarket"] = len(corr.appariements)
            for app in corr.appariements:
                appariements.setdefault(app.evenement_a,
                                        (app, "polymarket",
                                         refs_poly.get(app.evenement_b, {})))
        detail["evenements"] = len(par_book)
        detail["couverture"] = (round(len(appariements) / len(par_book), 3)
                                if par_book else None)
        # Couverture par chemin de ligue (biais de sélection mesuré, §C4)
        chemins_ev = {ev: (rels[0].extra.get("chemin") or "?")
                      for ev, rels in par_book.items()}
        par_chemin: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for ev, chemin in chemins_ev.items():
            par_chemin[chemin][1] += 1
            if ev in appariements:
                par_chemin[chemin][0] += 1
        detail["couverture_par_chemin"] = {
            c: f"{a}/{t}" for c, (a, t) in sorted(par_chemin.items())
            if t >= 3}
        resume["appariements"][book] = detail
        if book == "kambi":
            resume["evenements_kambi"] = len(par_book)
            resume["couverture_appariement"] = detail["couverture"]

        depth_releves: list[Releve] = []
        debut_profondeur = time.monotonic()
        for ev_book, (app, source, ref) in appariements.items():
            rels = list(par_book[ev_book])
            # Stratégies pré-match : un événement déjà commencé n'est pas
            # une opportunité S1/S4 (les prix live relèvent d'une autre
            # stratégie, non pré-enregistrée — critique §C18).
            debut_ev = rels[0].debut_evenement if rels else None
            debut_dt = _instant(debut_ev)
            if debut_dt is not None and debut_dt <= maintenant:
                resume["evenements_commences_ignores"] += 1
                continue
            if (profondeur and book == "kambi" and _profondeur_utile(rels, ref)
                    and time.monotonic() - debut_profondeur < BUDGET_PROFONDEUR_S):
                # Profondeur seulement si le listView ne couvre pas un
                # marché de la référence : avec ~160 événements appariés,
                # un appel systématique par événement dépasserait le
                # budget du passage (15 min) sans rien mesurer de plus.
                try:
                    detail_k = kambi.collecter_evenement(
                        "pmusportsfr", ev_book, ouvrir=ouvrir)
                    if detail_k:
                        # Écriture différée en un lot (fsync + état de
                        # déduplication une fois, pas par événement).
                        depth_releves.extend(detail_k)
                        rels = detail_k
                        resume["profondeur_evenements"] += 1
                except CollecteError:
                    pass        # le listView suffit pour ce passage
            dets = detections_pour_appariement(
                rels, ref, app.inverse, app.nom_a,
                rels[0].debut_evenement if rels else None, deja_mise,
                source_ref=source, evenement_ref=app.evenement_b,
                bankroll=bankroll, book=book)
            journaliser(dets)
        if depth_releves:
            ecrire_releves(depth_releves, archive)

    # S3 turf : prochaine course, modèle vs rapports probables.
    if detail_pmu and detail_pmu.get("participants"):
        lettres = {"ATTELE": "a", "MONTE": "m", "PLAT": "p", "HAIES": "h",
                   "STEEPLE": "s", "CROSS": "c"}
        discipline = lettres.get((detail_pmu["course"].get("discipline") or "").upper())
        masses = [r.extra.get("masse_centimes") for r in detail_pmu["releves"]
                  if isinstance(r.extra.get("masse_centimes"), (int, float))]
        libelle = detail_pmu["course"].get("libelle") or ""
        dets = detections_turf(detail_pmu["participants"],
                               detail_pmu["evenement_id"], libelle,
                               detail_pmu["course"].get("depart"), discipline,
                               masse_centimes=max(masses) if masses else None)
        journaliser(dets)
        resume["turf_course"] = detail_pmu["evenement_id"]

    resume["durees_phases"]["detections"] = round(time.monotonic() - _t_phase, 1)
    _t_phase = time.monotonic()

    # Archive récente : lecture incrémentale (§C30) pour S2, clôtures,
    # résultats. Le cache ne re-parse que les relevés ajoutés.
    archive_recente = _archive_recente(archive)

    # S2 steam : fenêtre 24 h + graine (§C30), séries de référence
    # construites une fois par source au lieu d'une fois par book.
    try:
        from .steam import _series_reference, cles_journalisees, detecter_steam
        cles = cles_s2 | cles_journalisees(journalisees_passage)
        # §C32 : le cache mémoire ne couvre que 12 h ; la graine
        # d'état (dernier prix avant la fenêtre de 6 h) est retrouvée
        # en flux sur l'archive disque pour les clés de la fenêtre —
        # identique à la graine calculée sur archive complète.
        _seuil_steam = (datetime.now(timezone.utc)
                        - timedelta(hours=FENETRE_STEAM_H)).isoformat(
                            timespec="seconds")
        _cles_fenetre = {(r.source, r.evenement_id, r.marche,
                          r.selection, r.ligne)
                         for r in archive_recente
                         if r.releve_le >= _seuil_steam}
        from .collecte.base import graines_avant
        _graines = graines_avant(archive, _seuil_steam, _cles_fenetre)
        fenetre = _fenetre_steam(archive_recente + _graines)
        refs_fenetre = {source: [r for r in fenetre if r.source == source]
                        for source in ("pinnacle", "polymarket")}
        series_ref = {source: _series_reference(rels, source)
                      for source, rels in refs_fenetre.items() if rels}
        for book in books:
            rel_book_arch = [r for r in fenetre
                             if r.source.split(":", 1)[0] == book]
            for source, rels_ref in refs_fenetre.items():
                if not rels_ref or not rel_book_arch:
                    continue
                dets = detecter_steam(rel_book_arch, rels_ref, source_ref=source,
                                      deja_journalisees=cles,
                                      deja_mise=deja_mise, book=book,
                                      bankroll=bankroll,
                                      series=series_ref.get(source))
                journaliser(dets)
    except Exception as e:      # S2 ne doit jamais casser le passage
        resume["erreurs"]["steam"] = f"{type(e).__name__}: {e}"
    resume["durees_phases"]["archive_s2"] = round(time.monotonic() - _t_phase, 1)
    _t_phase = time.monotonic()

    # §C32 : clôtures sur relevés ciblés (flux sur l'archive, seuls
    # les événements en attente), réécriture du journal en flux.
    phase_dets = [d for _i, d in en_attente_cloture]
    ids_cibles: set[str] = set()
    debuts_cibles: dict[str, str] = {}
    for d in phase_dets:
        _bid = d.evenement.partition(":")[2]
        ids_cibles.add(_bid)
        if d.debut_evenement:
            debuts_cibles[_bid] = d.debut_evenement
        if d.evenement_reference:
            ids_cibles.add(d.evenement_reference)
            if d.debut_evenement:
                debuts_cibles[d.evenement_reference] = d.debut_evenement
    from .collecte.base import lire_releves_cibles
    releves_cibles = lire_releves_cibles(archive, ids_cibles,
                                         debuts=debuts_cibles)
    _avant = {id(d): (d.cotes_cloture, d.p_cloture_reference)
              for d in phase_dets}
    n_clot = capturer_clotures(phase_dets, releves_cibles)
    n_clot_ref = capturer_clotures_reference(phase_dets, releves_cibles)
    if n_clot or n_clot_ref:
        journal.reecrire({_i: d for _i, d in en_attente_cloture
                          if _avant[id(d)] != (d.cotes_cloture,
                                               d.p_cloture_reference)})
    resume["clotures"] = n_clot
    resume["clotures_reference"] = n_clot_ref

    if avec_resultats:
        try:
            from .resultats import passage_resultats
            # Résultats descriptifs : plafond bas par passage (les appels
            # PMU/Polymarket sont lents, le rattachement peut attendre
            # le passage suivant sans rien fausser).
            resume["resultats"] = passage_resultats(
                journal_chemin, archive, ouvrir=ouvrir, phase=phase,
                max_appels=8, max_appels_pmu=8)
        except Exception as e:
            resume["erreurs"]["resultats"] = f"{type(e).__name__}: {e}"
    resume["durees_phases"]["clotures_resultats"] = round(
        time.monotonic() - _t_phase, 1)
    resume["termine_le"] = maintenant_iso()
    return resume


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Cycle paper muse-paris (un passage)")
    ap.add_argument("--une-fois", action="store_true",
                    help="un seul passage (seul mode : pas de boucle)")
    ap.add_argument("--archive", default="data/releves.jsonl")
    ap.add_argument("--journal", default="data/journal.jsonl")
    ap.add_argument("--sans-profondeur", action="store_true",
                    help="ne pas appeler betoffer/event sur les appariés")
    ap.add_argument("--sans-pinnacle", action="store_true",
                    help="ne pas collecter la référence Pinnacle (guest)")
    ap.add_argument("--sans-resultats", action="store_true",
                    help="ne pas rattacher les résultats en fin de passage")
    ap.add_argument("--phase", default="test", choices=["test", "officiel"],
                    help="phase de comptage (défaut test ; officiel via le lanceur)")
    args = ap.parse_args(argv)
    resume = passage(args.archive, args.journal,
                     profondeur=not args.sans_profondeur,
                     avec_pinnacle=not args.sans_pinnacle,
                     avec_resultats=not args.sans_resultats,
                     phase=args.phase)
    print(json.dumps(resume, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
