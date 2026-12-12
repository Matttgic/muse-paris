"""Cycle paper en un passage : collecte -> correspondance -> signaux -> journal.

Un passage fait, dans l'ordre :
1. Collecte Kambi multi-ligues (PMU), Pinnacle (si l'adaptateur est
   disponible), Polymarket, PMU turf (prochaine course, détaillée) —
   chaque source tolère l'échec des autres. Relevés -> archive
   ``data/releves.jsonl`` (append-only).
2. Correspondance Kambi ↔ référence. Référence prioritaire : Pinnacle
   quand l'événement y est apparié et le marché couvert ; repli
   Polymarket sinon. La source de référence de chaque détection est
   journalisée (``reference_source``).
3. Profondeur Kambi : détail betoffer/event pour les seuls événements
   appariés (marchés complets), un appel par événement.
4. Probabilités de référence : Pinnacle déviggé Shin ; Polymarket
   (prix = probabilités, 1X2 reconstruit, normalisation). Une
   référence périmée (> 6 h sans mise à jour) fait rejeter la prise.
5. Signaux S1 (value) et S4 (favoris) sur chaque sélection appariée ;
   S3 turf sur la prochaine course (modèle modele_turf.py, mise plate
   paper) ; S2 steam sur l'archive (steam.py). TOUTES les détections
   sont journalisées, prises ou rejetées avec motif. Déduplication :
   une même opportunité (stratégie, événement, marché, sélection, cote
   inchangée) n'est pas re-journalisée à chaque passage ; un pari déjà
   pris sur la sélection bloque toute nouvelle prise (motif doublon).
   Mise paper Kelly 1/8 plafonnée, bankroll paper dynamique
   (1 000 € + profits paper réalisés, plancher 100 €).
6. Clôtures : dernière cote OPEN avant le début, marché COMPLET exigé
   (3 issues pour un 1X2), pour le book visé ET pour la référence
   (``p_cloture_reference`` — le critère CLV principal, voir
   docs/CRITIQUE.md §C1).
7. Résultats : rattachement des résultats des événements terminés
   (resultats.py), plafonné en appels par passage.

Aucun pari réel, aucune notification externe. Un passage unique par
invocation : la répétition (collecte continue) est une décision de
Matt, pas de ce module (voir lanceur.py, prêt mais inactif).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .collecte import kambi, pmu, polymarket
from .collecte.base import Releve, ecrire_releves, maintenant_iso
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


def bankroll_courante(detections: list[Detection]) -> float:
    """Bankroll paper : 1 000 € + profits réalisés (plancher 100 €).

    Le Kelly se calcule sur la bankroll courante, pas sur un capital
    figé — sinon les mises ne reflètent ni les gains ni les pertes
    paper (critique §C7 de docs/CRITIQUE.md).
    """
    profits = sum(d.profit_paper or 0.0 for d in detections)
    return max(100.0, BANKROLL_PAPER + profits)

# Marchés Kambi -> famille de marché comparable à Polymarket.
_FAMILLES = {
    "Full Time": "1x2",
    "Match Odds - Regular Time": "1x2",
    "Match Odds": "moneyline",
    "Moneyline - Including Overtime": "moneyline",
    "Total Goals": "totaux",
    "Total Goals - Regular Time": "totaux",
    "Total Points - Including Overtime": "totaux",
    "Total Games": "totaux",
}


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
                noms = [normaliser_nom(equipes[0]), normaliser_nom(equipes[1])]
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


def _p_reference(ref: dict, famille: str, releve_kambi: Releve,
                 inverse: bool) -> float | None:
    """Probabilité de référence pour une sélection Kambi donnée."""
    if famille == "1x2" and ref.get("1x2"):
        cle = releve_kambi.selection
        if inverse and cle in ("1", "2"):
            cle = "2" if cle == "1" else "1"
        return ref["1x2"].get(cle)
    if famille == "moneyline" and ref.get("moneyline"):
        for nom, p in ref["moneyline"].items():
            if score_equipe(releve_kambi.selection, nom) >= 0.8:
                return p
        return None
    if famille == "totaux" and releve_kambi.ligne is not None:
        tot = ref.get("totaux", {}).get(float(releve_kambi.ligne))
        if tot:
            return tot.get(releve_kambi.selection)
    return None


def detections_pour_appariement(releves_kambi: list[Releve], ref: dict,
                               inverse: bool, nom_evenement: str,
                               debut: str | None,
                               deja_mise: dict[str, float],
                               source_ref: str = "polymarket",
                               evenement_ref: str | None = None,
                               bankroll: float = BANKROLL_PAPER,
                               maintenant: datetime | None = None) -> list[Detection]:
    """Détections S1/S4 pour un événement apparié (toutes journalisées)."""
    out: list[Detection] = []
    liq = ref.get("liquidite_min")
    age = _age_reference_s(ref, maintenant)
    for r in releves_kambi:
        famille = _FAMILLES.get(r.marche)
        if famille is None:
            continue
        p = _p_reference(ref, famille, r, inverse)
        if p is None:
            continue
        ev_id = f"kambi:{r.evenement_id}"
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
                marche=marche_det, selection=r.selection,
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


def detections_turf(participants: list[dict], evenement_id: str,
                    libelle: str, debut: str | None,
                    discipline_musique: str | None = None,
                    beta: float | None = None, alpha: float | None = None,
                    masse_centimes: float | None = None) -> list[Detection]:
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
        if prise and masse_centimes is not None and masse_centimes < MASSE_MIN_CENTIMES:
            prise, motif = False, f"pool trop petit ({masse_centimes / 100:.0f} €)"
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


def _lire_archive(chemin: Path) -> list[Releve]:
    if not chemin.exists():
        return []
    out = []
    for ligne in chemin.read_text(encoding="utf-8").splitlines():
        if ligne.strip():
            out.append(Releve(**json.loads(ligne)))
    return out


def capturer_clotures(detections: list[Detection], archive: list[Releve],
                      maintenant: datetime | None = None) -> int:
    """Remplit cotes_cloture des détections dont l'événement a commencé.

    Clôture = dernier relevé OPEN de l'archive avant le début, pour le
    marché complet (toutes sélections, pour le devig). Rend le nombre
    de détections enrichies. Ne touche pas aux détections déjà closes.
    """
    maintenant = maintenant or datetime.now(timezone.utc)
    par_cle: dict[tuple, list[Releve]] = defaultdict(list)
    for r in archive:
        if r.source.startswith("kambi"):
            par_cle[(r.evenement_id, r.marche)].append(r)
    n = 0
    for d in detections:
        if d.cotes_cloture is not None or not d.debut_evenement:
            continue
        try:
            debut = datetime.fromisoformat(d.debut_evenement.replace("Z", "+00:00"))
        except ValueError:
            continue
        if debut > maintenant:
            continue
        marche_kambi = d.marche.split(":", 1)[-1]
        ligne_cible = None
        if "@" in marche_kambi:
            marche_kambi, _, ligne_txt = marche_kambi.partition("@")
            ligne_cible = float(ligne_txt)
        ev_id = d.evenement.split(":", 1)[-1]
        rels = [r for r in par_cle.get((ev_id, marche_kambi), [])
                if r.statut == "OPEN" and r.releve_le < debut.isoformat()
                and (ligne_cible is None or r.ligne == ligne_cible)]
        if not rels:
            continue
        dernier = max(r.releve_le for r in rels)
        # Marché complet au dernier instantané (même ligne pour les totaux).
        # Un 1X2 à 2 issues (sélection suspendue absente) donnerait un
        # devig faux : on exige le nombre d'issues de la famille.
        instantane = [r for r in rels if r.releve_le == dernier]
        selections = [r.selection for r in instantane]
        famille = d.marche.split(":", 1)[0]
        attendues = {"1x2": {"1", "X", "2"}}.get(famille)
        if attendues is not None and set(selections) != attendues:
            continue
        if d.selection not in selections or len(instantane) < 2:
            continue
        d.cotes_cloture = [r.cote for r in instantane]
        d.indice_cloture = selections.index(d.selection)
        d.cloture_lue_le = dernier
        n += 1
    return n


def capturer_clotures_reference(detections: list[Detection], archive: list[Releve],
                                maintenant: datetime | None = None) -> int:
    """Remplit p_cloture_reference : probabilité juste de la sélection à
    la clôture de la RÉFÉRENCE (dernier instantané avant le début).

    C'est le critère CLV principal (docs/CRITIQUE.md §C1) : battre la
    clôture du book visé ne suffit pas. La correspondance inverse
    (domicile/extérieur) est redéduite des noms d'événements archive.
    """
    maintenant = maintenant or datetime.now(timezone.utc)
    par_source: dict[str, list[Releve]] = defaultdict(list)
    for r in archive:
        if r.source in ("polymarket", "pinnacle"):
            par_source[r.source].append(r)
    noms_kambi = {r.evenement_id: r.evenement for r in archive
                  if r.source.startswith("kambi")}
    noms_ref = {r.evenement_id: r.evenement for r in archive
                if r.source in ("polymarket", "pinnacle")}
    n = 0
    for d in detections:
        if d.p_cloture_reference is not None or not d.debut_evenement \
                or not d.evenement_reference:
            continue
        try:
            debut = datetime.fromisoformat(d.debut_evenement.replace("Z", "+00:00"))
        except ValueError:
            continue
        if debut > maintenant:
            continue
        rels = [r for r in par_source.get(d.reference_source, [])
                if r.evenement_id == d.evenement_reference
                and r.releve_le < debut.isoformat()]
        if not rels:
            continue
        dernier = max(r.releve_le for r in rels)
        instantane = [r for r in rels if r.releve_le == dernier]
        if d.reference_source == "pinnacle":
            ref = references_pinnacle(instantane).get(d.evenement_reference)
        else:
            ref = references_polymarket(instantane).get(d.evenement_reference)
        if not ref:
            continue
        ev_kambi = d.evenement.split(":", 1)[-1]
        _, inverse = score_evenements(noms_kambi.get(ev_kambi, ""),
                                      noms_ref.get(d.evenement_reference, ""))
        famille = d.marche.split(":", 1)[0]
        ligne = None
        if "@" in d.marche:
            try:
                ligne = float(d.marche.rsplit("@", 1)[1])
            except ValueError:
                ligne = None
        faux = Releve(source="kambi:x", evenement_id=ev_kambi, evenement="",
                      marche="", selection=d.selection, cote=d.cote_prise,
                      ligne=ligne)
        p = _p_reference(ref, famille, faux, inverse)
        if p is None:
            continue
        d.p_cloture_reference = round(p, 6)
        d.cloture_reference_lue_le = dernier
        n += 1
    return n


def _reecrire_journal(journal: Journal, detections: list[Detection]) -> None:
    tmp = journal.chemin.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for d in detections:
            f.write(json.dumps(_asdict(d), ensure_ascii=False) + "\n")
    tmp.replace(journal.chemin)


def _asdict(d: Detection) -> dict:
    from dataclasses import asdict
    return asdict(d)


def _cle_detection(d: Detection) -> tuple:
    return (d.strategie, d.evenement, d.marche, d.selection)


def passage(archive: str | Path = "data/releves.jsonl",
            journal_chemin: str | Path = "data/journal.jsonl",
            profondeur: bool = True, ouvrir=None,
            avec_pinnacle: bool = True, avec_resultats: bool = True) -> dict:
    """Un passage complet. Rend le résumé chiffré du cycle."""
    archive, journal_chemin = Path(archive), Path(journal_chemin)
    resume: dict = {"releves": {}, "erreurs": {}, "appariements": {},
                    "detections": 0, "prises": 0, "clotures": 0,
                    "clotures_reference": 0, "doublons_ignores": 0,
                    "profondeur_evenements": 0, "detections_par_strategie": {}}
    rel_kambi: list[Releve] = []
    rel_poly: list[Releve] = []
    rel_pinn: list[Releve] = []
    detail_pmu: dict | None = None
    try:
        rel_kambi = kambi.collecter_multi("pmusportsfr", ouvrir=ouvrir)
        resume["releves"]["kambi"] = ecrire_releves(rel_kambi, archive)
    except CollecteError as e:
        resume["erreurs"]["kambi"] = str(e)
    if avec_pinnacle:
        try:
            from .collecte import pinnacle
            rel_pinn = pinnacle.collecter_multi(ouvrir=ouvrir, periodes=(0,))
            resume["releves"]["pinnacle"] = ecrire_releves(rel_pinn, archive)
        except CollecteError as e:
            resume["erreurs"]["pinnacle"] = str(e)
    try:
        rel_poly = polymarket.collecter(limite=50, pages=2, ouvrir=ouvrir)
        resume["releves"]["polymarket"] = ecrire_releves(rel_poly, archive)
    except CollecteError as e:
        resume["erreurs"]["polymarket"] = str(e)
    try:
        detail_pmu = pmu.collecter_prochaine_detaille(ouvrir=ouvrir)
        resume["releves"]["pmu"] = ecrire_releves(detail_pmu["releves"], archive)
    except CollecteError as e:
        resume["erreurs"]["pmu"] = str(e)

    journal = Journal(journal_chemin)
    existantes = journal.lire()
    bankroll = bankroll_courante(existantes)
    resume["bankroll_paper"] = round(bankroll, 2)
    deja_mise: dict[str, float] = defaultdict(float)
    # Déduplication (critique §C2) : même opportunité à cote inchangée
    # déjà journalisée -> ignorée ; pari déjà pris sur la sélection ->
    # toute nouvelle prise devient un rejet « doublon ».
    vues: dict[tuple, float] = {}
    prises_cles: set[tuple] = set()
    for d in existantes:
        vues[_cle_detection(d)] = d.cote_prise
        if d.prise:
            deja_mise[d.evenement] += d.mise_paper
            prises_cles.add(_cle_detection(d))

    def journaliser(dets: list[Detection]) -> None:
        for d in dets:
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
            journal.ajouter(d)
            resume["detections"] += 1
            resume["prises"] += 1 if d.prise else 0
            s = resume["detections_par_strategie"]
            s[d.strategie] = s.get(d.strategie, 0) + 1

    par_kambi: dict[str, list[Releve]] = defaultdict(list)
    for r in rel_kambi:
        par_kambi[r.evenement_id].append(r)

    # Référence prioritaire Pinnacle, repli Polymarket par événement.
    refs_pinn = references_pinnacle(rel_pinn) if rel_pinn else {}
    refs_poly = references_polymarket(rel_poly) if rel_poly else {}
    appariements: dict[str, tuple] = {}   # ev_kambi -> (app, source, ref)
    if rel_kambi and rel_pinn:
        corr = apparier(rel_kambi, rel_pinn)
        resume["appariements"]["pinnacle"] = len(corr.appariements)
        for app in corr.appariements:
            appariements[app.evenement_a] = (app, "pinnacle",
                                             refs_pinn.get(app.evenement_b, {}))
    if rel_kambi and rel_poly:
        corr = apparier(rel_kambi, rel_poly)
        resume["appariements"]["polymarket"] = len(corr.appariements)
        resume["non_apparies_kambi"] = len(corr.non_apparies_a)
        for app in corr.appariements:
            appariements.setdefault(app.evenement_a,
                                    (app, "polymarket",
                                     refs_poly.get(app.evenement_b, {})))
    resume["evenements_kambi"] = len(par_kambi)
    resume["couverture_appariement"] = (
        round(len(appariements) / len(par_kambi), 3) if par_kambi else None)

    maintenant = datetime.now(timezone.utc)
    resume["evenements_commences_ignores"] = 0
    for ev_kambi, (app, source, ref) in appariements.items():
        rels = list(par_kambi[ev_kambi])
        # Stratégies pré-match : un événement déjà commencé n'est pas
        # une opportunité S1/S4 (les prix live relèvent d'une autre
        # stratégie, non pré-enregistrée — critique §C18).
        debut_ev = rels[0].debut_evenement if rels else None
        if debut_ev:
            try:
                if datetime.fromisoformat(debut_ev.replace("Z", "+00:00")) <= maintenant:
                    resume["evenements_commences_ignores"] += 1
                    continue
            except ValueError:
                pass
        if profondeur:
            try:
                detail = kambi.collecter_evenement(
                    "pmusportsfr", ev_kambi, ouvrir=ouvrir)
                if detail:
                    ecrire_releves(detail, archive)
                    rels = detail
                    resume["profondeur_evenements"] += 1
            except CollecteError:
                pass        # le listView suffit pour ce passage
        dets = detections_pour_appariement(
            rels, ref, app.inverse, app.nom_a,
            rels[0].debut_evenement if rels else None, deja_mise,
            source_ref=source, evenement_ref=app.evenement_b,
            bankroll=bankroll)
        journaliser(dets)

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

    # S2 steam : sur l'archive complète (référence prioritaire).
    try:
        from .steam import cles_journalisees, detecter_steam
        archive_complete = _lire_archive(archive)
        rel_k_arch = [r for r in archive_complete if r.source.startswith("kambi")]
        for source, rels_ref in (("pinnacle", [r for r in archive_complete
                                               if r.source == "pinnacle"]),
                                 ("polymarket", [r for r in archive_complete
                                                 if r.source == "polymarket"])):
            if not rels_ref:
                continue
            dets = detecter_steam(rel_k_arch, rels_ref, source_ref=source,
                                  deja_journalisees=cles_journalisees(journal.lire()),
                                  deja_mise=deja_mise)
            journaliser(dets)
    except Exception as e:      # S2 ne doit jamais casser le passage
        resume["erreurs"]["steam"] = f"{type(e).__name__}: {e}"

    detections = journal.lire()
    archive_complete = _lire_archive(archive)
    n_clot = capturer_clotures(detections, archive_complete)
    n_clot_ref = capturer_clotures_reference(detections, archive_complete)
    if n_clot or n_clot_ref:
        _reecrire_journal(journal, detections)
    resume["clotures"] = n_clot
    resume["clotures_reference"] = n_clot_ref

    if avec_resultats:
        try:
            from .resultats import passage_resultats
            resume["resultats"] = passage_resultats(journal_chemin, archive,
                                                    ouvrir=ouvrir)
        except Exception as e:
            resume["erreurs"]["resultats"] = f"{type(e).__name__}: {e}"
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
    args = ap.parse_args(argv)
    resume = passage(args.archive, args.journal,
                     profondeur=not args.sans_profondeur,
                     avec_pinnacle=not args.sans_pinnacle,
                     avec_resultats=not args.sans_resultats)
    print(json.dumps(resume, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
