"""S2 — Steam moves : détection sur l'archive de relevés.

Hypothèse (docs/STRATEGIES.md) : quand la référence sharp bouge fort
(probabilité implicite +4 % relatif entre deux relevés), le book FR
(ici PMU via Kambi) met du temps à s'aligner ; prendre sa cote encore
en retard capture une partie du mouvement.

Méthode, sur l'archive horodatée (fonction pure, testable) :
1. Apparier les événements référence ↔ Kambi (correspondance.py).
2. Pour chaque marché comparable (1x2, moneyline, totaux) et chaque
   sélection, construire la série temporelle des probabilités de
   référence (relevés groupés par instantané ``releve_le``).
3. Un « steam » = deux instantanés consécutifs où la probabilité de la
   sélection monte d'au moins ``chute_min`` en relatif (4 % pré-enregistré).
   Fenêtre maximale entre les deux instantanés : 60 min (au-delà, ce
   n'est plus un mouvement, c'est une dérive lente — S1 la couvre).
4. Au moment du mouvement (instantané « après »), prendre la dernière
   cote Kambi connue à cet instant (relevé <= instant du mouvement,
   pas de fuite du futur). Si son EV vs la nouvelle probabilité juste
   est > 0 (signal_steam), détection prise ; sinon rejetée avec motif.
   TOUTES les détections sont journalisées, prises et rejetées.
5. Déduplication : une détection par (événement, marché, sélection,
   instant du mouvement) — le cycle ne re-journalise pas les mêmes
   mouvements à chaque passage.

Limite honnête : avec un polling pré-match de 10-15 min, on ne capte
que les mouvements lents. Les steams de quelques secondes sont hors de
portée du gratuit ; le critère d'abandon S2 (< 0,5 signal/jour actif)
jugera. La référence est Polymarket (ou Pinnacle quand disponible) :
un « steam » Polymarket peut être du bruit de marché mince — la
liquidité minimale s'applique comme pour S1.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from .collecte.base import Releve
from .correspondance import apparier, extraire_equipes, normaliser_nom, score_equipe
from .cycle import (LIQUIDITE_MIN, _selection_canonique, famille_marche,
                    references_polymarket)
from .journal import Detection
from .kelly import mise as mise_kelly
from .strategies import signal_steam

CHUTE_MIN = 0.04          # pré-enregistré (docs/STRATEGIES.md)
FENETRE_MAX_MIN = 60.0
BANKROLL_PAPER = 1000.0   # défaut si l'appelant ne fournit pas la bankroll courante


def _instant(iso: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None


def _series_reference(releves_ref: list[Releve], source: str) -> dict[str, list[tuple[str, dict]]]:
    """{evenement_ref: [(releve_le, ref_dict), ...] triés} par instantané.

    État cumulatif : à chaque instant, on met à jour le dernier relevé
    connu de chaque (marché, sélection, ligne) et on reconstruit la
    référence depuis l'état complet. Indispensable depuis la
    déduplication de l'archive (un prix inchangé n'est pas réécrit :
    l'instantané brut serait partiel et le 1X2 Polymarket, qui exige
    ses 3 marchés binaires, disparaîtrait de la série).
    """
    par_ev: dict[str, list[Releve]] = defaultdict(list)
    for r in releves_ref:
        par_ev[r.evenement_id].append(r)
    series: dict[str, list[tuple[str, dict]]] = {}
    for ev_id, rels in par_ev.items():
        rels.sort(key=lambda r: r.releve_le)
        etat: dict[tuple, Releve] = {}
        snaps: list[tuple[str, dict]] = []
        i = 0
        while i < len(rels):
            t = rels[i].releve_le
            while i < len(rels) and rels[i].releve_le == t:
                r = rels[i]
                etat[(r.marche, r.selection, r.ligne)] = r
                i += 1
            instantane = list(etat.values())
            if source == "polymarket":
                ref = references_polymarket(instantane).get(ev_id)
            else:
                from .cycle import references_pinnacle
                ref = references_pinnacle(instantane).get(ev_id)
            if ref:
                snaps.append((t, ref))
        if snaps:
            series[ev_id] = snaps
    return series


def _p_ref(ref: dict, famille: str, selection: str, ligne: float | None,
           inverse: bool) -> float | None:
    if famille == "1x2" and ref.get("1x2"):
        cle = selection
        if inverse and cle in ("1", "2"):
            cle = "2" if cle == "1" else "1"
        return ref["1x2"].get(cle)
    if famille == "moneyline" and ref.get("moneyline"):
        for nom, p in ref["moneyline"].items():
            if score_equipe(selection, nom) >= 0.8:
                return p
        return None
    if famille == "totaux" and ligne is not None:
        tot = ref.get("totaux", {}).get(float(ligne))
        if tot:
            return tot.get(selection)
    return None


def detecter_steam(releves_book: list[Releve], releves_ref: list[Releve],
                   source_ref: str = "polymarket",
                   chute_min: float = CHUTE_MIN,
                   fenetre_max_min: float = FENETRE_MAX_MIN,
                   deja_journalisees: set[tuple] | None = None,
                   deja_mise: dict[str, float] | None = None,
                   book: str = "kambi",
                   bankroll: float = BANKROLL_PAPER,
                   series: dict | None = None) -> list[Detection]:
    """Détections S2 depuis l'archive, pour un book. Fonction pure."""
    deja_journalisees = deja_journalisees or set()
    deja_mise = deja_mise if deja_mise is not None else defaultdict(float)
    if not releves_book or not releves_ref:
        return []
    corr = apparier(releves_book, releves_ref)
    if series is None:
        series = _series_reference(releves_ref, source_ref)
    par_book: dict[tuple, list[Releve]] = defaultdict(list)
    equipes_par_ev: dict[str, tuple[str, str] | None] = {}
    for r in releves_book:
        famille = famille_marche(book, r.marche)
        if not famille:
            continue
        if r.evenement_id not in equipes_par_ev:
            equipes_par_ev[r.evenement_id] = extraire_equipes(r.evenement)
        selection = _selection_canonique(famille, r.selection,
                                         equipes_par_ev[r.evenement_id])
        if selection is None:
            continue
        par_book[(r.evenement_id, famille, selection, r.ligne)].append(r)
    for rels in par_book.values():
        rels.sort(key=lambda r: r.releve_le)

    out: list[Detection] = []
    for app in corr.appariements:
        snaps = series.get(app.evenement_b) or []
        if len(snaps) < 2:
            continue
        debut = None
        rels_ev = [r for r in releves_book if r.evenement_id == app.evenement_a]
        if rels_ev:
            debut = rels_ev[0].debut_evenement
        # Sélections comparables pour cet événement
        selections = {(fam, sel, ligne) for (ev, fam, sel, ligne) in par_book
                      if ev == app.evenement_a}
        for famille, selection, ligne in sorted(selections, key=str):
            serie_p: list[tuple[str, float, float | None]] = []
            for releve_le, ref in snaps:
                p = _p_ref(ref, famille, selection, ligne, app.inverse)
                if p is not None and 0 < p < 1:
                    serie_p.append((releve_le, p, ref.get("liquidite_min")))
            for (t0, p0, _), (t1, p1, liq) in zip(serie_p, serie_p[1:]):
                i0, i1 = _instant(t0), _instant(t1)
                if i0 is None or i1 is None:
                    continue
                if (i1 - i0).total_seconds() / 60.0 > fenetre_max_min:
                    continue
                # S2 est pré-match : un mouvement lu après le coup
                # d'envoi n'est pas un steam, c'est le match (critique §C18).
                debut_i = _instant(debut) if debut else None
                if debut_i is not None and i1 >= debut_i:
                    continue
                cle = ("S2", f"{book}:{app.evenement_a}", famille, selection,
                       ligne, t1)
                if cle in deja_journalisees:
                    continue
                # Dernière cote du book connue à l'instant du mouvement
                rels_k = [r for r in par_book[(app.evenement_a, famille, selection, ligne)]
                          if r.releve_le <= t1]
                if not rels_k:
                    continue
                rk = rels_k[-1]
                dec = signal_steam(1.0 / p0, 1.0 / p1, p1, rk.cote,
                                   chute_min=chute_min)
                prise, motif = dec.prise, dec.motif
                if prise and source_ref == "polymarket" and liq is not None \
                        and liq < LIQUIDITE_MIN:
                    prise, motif = False, f"liquidité Polymarket faible ({liq:.0f})"
                mise = 0.0
                if prise:
                    ev_id = f"{book}:{app.evenement_a}"
                    mise = mise_kelly(rk.cote, p1, bankroll,
                                      deja_mise_evenement=deja_mise.get(ev_id, 0.0))
                    if mise <= 0:
                        prise, motif = False, "plafond événement atteint"
                    else:
                        deja_mise[ev_id] = deja_mise.get(ev_id, 0.0) + mise
                marche_det = f"{famille}:{rk.marche}"
                if ligne is not None:
                    marche_det += f"@{ligne:g}"
                out.append(Detection(
                    strategie="S2", evenement=f"{book}:{app.evenement_a}",
                    marche=marche_det, selection=selection,
                    cote_prise=rk.cote, p_reference=round(p1, 6),
                    detecte_le=t1, debut_evenement=debut,
                    cote_reference=round(1.0 / p1, 4),
                    reference_source=source_ref,
                    evenement_reference=app.evenement_b,
                    prise=prise, motif_rejet=None if prise else motif,
                    mise_paper=mise,
                ))
                deja_journalisees.add(cle)
    return out


def cle_s2(d: Detection) -> tuple | None:
    """Clé de déduplication S2 d'une détection (None si pas S2)."""
    if d.strategie != "S2":
        return None
    famille = d.marche.split(":", 1)[0]
    ligne = None
    if "@" in d.marche:
        try:
            ligne = float(d.marche.rsplit("@", 1)[1])
        except ValueError:
            ligne = None
    return ("S2", d.evenement, famille, d.selection, ligne, d.detecte_le)


def cles_journalisees(detections: list[Detection]) -> set[tuple]:
    """Clés de déduplication S2 depuis le journal existant."""
    return {c for d in detections if (c := cle_s2(d)) is not None}
