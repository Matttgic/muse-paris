"""Cycle paper en un passage : collecte -> correspondance -> signaux -> journal.

Un passage fait, dans l'ordre :
1. Collecte Kambi multi-ligues (PMU), Polymarket, PMU turf — chaque
   source tolère l'échec des autres. Les relevés vont à l'archive
   ``data/releves.jsonl`` (append-only).
2. Correspondance Kambi ↔ Polymarket (correspondance.py).
3. Profondeur Kambi : détail betoffer/event pour les seuls événements
   appariés (marchés complets), un appel par événement.
4. Probabilités de référence depuis Polymarket (prix = probabilités ;
   1X2 reconstruit depuis les trois marchés binaires « win/draw »,
   moneyline 2 issues, totaux O/U), déviggées par normalisation.
5. Signaux S1 (value) et S4 (favoris) sur chaque sélection appariée :
   TOUTES les détections sont journalisées, prises ou rejetées avec
   motif. Mise paper Kelly 1/8 plafonnée (bankroll paper 1 000 €).
6. Clôtures : pour les détections dont l'événement a commencé, la
   dernière cote OPEN de l'archive avant le début devient la clôture
   (marché complet, pour le devig CLV). Le journal est réécrit avec
   ces enrichissements (les détections elles-mêmes ne changent pas).

Aucun pari réel, aucune notification externe. Un passage unique par
invocation : la répétition (collecte continue) est une décision de
Matt, pas de ce module.

Limite honnête : la référence est Polymarket, pas Pinnacle. S1/S4 sont
donc mesurées contre un marché d'échange public, liquide sur les gros
matchs, mince ailleurs — la liquidité Polymarket est journalisée dans
les relevés et les détections à faible liquidité restent rejetables
par le plafond EV de S1. Le passage à une référence Pinnacle changera
la source de ``p_reference``, pas le reste du cycle.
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
from .correspondance import apparier, extraire_equipes, normaliser_nom, score_equipe
from .devig import devig
from .journal import Detection, Journal
from .kelly import mise as mise_kelly
from .strategies import signal_longshot, signal_value

BANKROLL_PAPER = 1000.0
LIQUIDITE_MIN = 1000.0        # liquidité Polymarket minimale pour une référence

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
        out[ev_id] = ref
    return out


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
                               deja_mise: dict[str, float]) -> list[Detection]:
    """Détections S1/S4 pour un événement apparié (toutes journalisées)."""
    out: list[Detection] = []
    liq = ref.get("liquidite_min")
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
            if prise and liq is not None and liq < LIQUIDITE_MIN:
                prise, motif = False, f"liquidité Polymarket faible ({liq:.0f})"
            mise = 0.0
            if prise:
                mise = mise_kelly(r.cote, p, BANKROLL_PAPER,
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
                prise=prise, motif_rejet=None if prise else motif,
                mise_paper=mise,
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
        # Marché complet au dernier instantané (même ligne pour les totaux)
        instantane = [r for r in rels if r.releve_le == dernier]
        selections = [r.selection for r in instantane]
        if d.selection not in selections or len(instantane) < 2:
            continue
        d.cotes_cloture = [r.cote for r in instantane]
        d.indice_cloture = selections.index(d.selection)
        d.cloture_lue_le = dernier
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


def passage(archive: str | Path = "data/releves.jsonl",
            journal_chemin: str | Path = "data/journal.jsonl",
            profondeur: bool = True, ouvrir=None) -> dict:
    """Un passage complet. Rend le résumé chiffré du cycle."""
    archive, journal_chemin = Path(archive), Path(journal_chemin)
    resume: dict = {"releves": {}, "erreurs": {}, "appariements": 0,
                    "detections": 0, "prises": 0, "clotures": 0,
                    "profondeur_evenements": 0}
    rel_kambi: list[Releve] = []
    rel_poly: list[Releve] = []
    try:
        rel_kambi = kambi.collecter_multi("pmusportsfr", ouvrir=ouvrir)
        resume["releves"]["kambi"] = ecrire_releves(rel_kambi, archive)
    except CollecteError as e:
        resume["erreurs"]["kambi"] = str(e)
    try:
        rel_poly = polymarket.collecter(limite=50, pages=2, ouvrir=ouvrir)
        resume["releves"]["polymarket"] = ecrire_releves(rel_poly, archive)
    except CollecteError as e:
        resume["erreurs"]["polymarket"] = str(e)
    try:
        rel_pmu = pmu.collecter_prochaine(ouvrir=ouvrir)
        resume["releves"]["pmu"] = ecrire_releves(rel_pmu, archive)
    except CollecteError as e:
        resume["erreurs"]["pmu"] = str(e)

    journal = Journal(journal_chemin)
    deja_mise: dict[str, float] = defaultdict(float)
    for d in journal.lire():
        if d.prise:
            deja_mise[d.evenement] += d.mise_paper

    if rel_kambi and rel_poly:
        corr = apparier(rel_kambi, rel_poly)
        resume["appariements"] = len(corr.appariements)
        resume["non_apparies"] = {"kambi": len(corr.non_apparies_a),
                                  "polymarket": len(corr.non_apparies_b)}
        refs = references_polymarket(rel_poly)
        par_kambi: dict[str, list[Releve]] = defaultdict(list)
        for r in rel_kambi:
            par_kambi[r.evenement_id].append(r)
        for app in corr.appariements:
            rels = list(par_kambi[app.evenement_a])
            if profondeur:
                try:
                    detail = kambi.collecter_evenement(
                        "pmusportsfr", app.evenement_a, ouvrir=ouvrir)
                    if detail:
                        ecrire_releves(detail, archive)
                        rels = detail
                        resume["profondeur_evenements"] += 1
                except CollecteError:
                    pass        # le listView suffit pour ce passage
            ref = refs.get(app.evenement_b, {})
            dets = detections_pour_appariement(
                rels, ref, app.inverse, app.nom_a,
                rels[0].debut_evenement if rels else None, deja_mise)
            for d in dets:
                journal.ajouter(d)
            resume["detections"] += len(dets)
            resume["prises"] += sum(1 for d in dets if d.prise)

    detections = journal.lire()
    n_clot = capturer_clotures(detections, _lire_archive(archive))
    if n_clot:
        _reecrire_journal(journal, detections)
    resume["clotures"] = n_clot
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
    args = ap.parse_args(argv)
    resume = passage(args.archive, args.journal,
                     profondeur=not args.sans_profondeur)
    print(json.dumps(resume, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
