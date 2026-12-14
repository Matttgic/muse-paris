"""Rapport de validation : le journal paper face aux critères pré-enregistrés.

Lit le journal (muse_paris/journal.py) et rend, par stratégie, un
verdict mécanique contre docs/STRATEGIES.md — pas d'interprétation
après coup :

- S1 : validée si n >= 150 paris pris avec CLV, >= 30 jours actifs,
  CLV moyenne > 0 et borne basse IC95 > -0,5 %. Abandonnée si à n >= 150
  la CLV moyenne <= 0 avec borne haute IC95 < +0,5 %, ou volume
  < 1 pari/jour actif sur 30 jours.
- S2 : même critère CLV, n >= 100.
- S4 : validée si CLV(S4) > CLV(complément cotes > 2,20 prises par S1)
  avec IC95 de la différence excluant 0, n >= 150 dans chaque groupe.
- S3 : jugée sur la rétention (voir turf.py) ; ici on rapporte le
  volume et le ROI descriptif, le verdict rétention exige les
  instantanés de pools (hors journal sport).

Le ROI est toujours présenté comme descriptif : il ne valide rien.
"""
from __future__ import annotations

import argparse
import math
import statistics
from datetime import datetime
from pathlib import Path

from .clv import bilan_clv
from .journal import Detection, Journal

CRITERES = {
    "S1": {"n_min": 150, "jours_min": 30, "ic_bas_min": -0.005},
    "S2": {"n_min": 100, "jours_min": 30, "ic_bas_min": -0.005},
    "S4": {"n_min": 150, "jours_min": 30, "ic_bas_min": -0.005},
    "S3": {"n_min": 500, "jours_min": 30, "ic_bas_min": None},
}


def _jours_actifs(dets: list[Detection]) -> int:
    jours = set()
    for d in dets:
        try:
            jours.add(datetime.fromisoformat(d.detecte_le.replace("Z", "+00:00")).date())
        except ValueError:
            continue
    return len(jours)


def verdict_clv(clvs: list[float], jours: int, n_min: int, jours_min: int,
                ic_bas_min: float, n_prises: int | None = None) -> str:
    """Verdict mécanique S1/S2 : validée / abandonnée / en cours.

    Le critère de volume porte sur les paris PRIS, pas sur les CLV
    disponibles : une archive à trous (clôtures manquées) ne doit pas
    faire « abandonner » une stratégie pour défaut de mesure
    (critique §C5 de docs/CRITIQUE.md).
    """
    b = bilan_clv(clvs)
    n = b["n"]
    if n >= n_min and jours >= jours_min:
        if b["moyenne"] > 0 and b["ic95_bas"] > ic_bas_min:
            return "validée"
        if b["moyenne"] <= 0 and b["ic95_haut"] < 0.005:
            return "abandonnée"
        return "en cours (n atteint, CLV indécise)"
    volume = n_prises if n_prises is not None else n
    if jours >= jours_min and volume < jours:
        return "abandonnée (volume < 1 pari/jour actif)"
    return "en cours"


def _ic_difference(a: list[float], b: list[float]) -> tuple[float, float, float] | None:
    """(différence des moyennes, bas, haut) IC95 Welch simplifié."""
    if len(a) < 2 or len(b) < 2:
        return None
    ma, mb = statistics.fmean(a), statistics.fmean(b)
    va = statistics.variance(a) / len(a)
    vb = statistics.variance(b) / len(b)
    se = math.sqrt(va + vb)
    diff = ma - mb
    return diff, diff - 1.96 * se, diff + 1.96 * se


def retention_s3(detections: list[Detection], archive: list) -> dict:
    """Rétention médiane de l'avantage S3 (T-2 -> rapport final).

    Pour chaque prise S3 : EV à la détection (p_modèle × rapport pris)
    vs EV au rapport final (dernier relevé avant départ, turf.py).
    Critère pré-enregistré : rétention médiane >= 50 % à n >= 500.
    """
    from .turf import instantanes, retention

    snaps = {(s.course, s.selection): s for s in instantanes(archive)}
    valeurs = []
    for d in detections:
        if d.strategie != "S3" or not d.prise:
            continue
        course = d.evenement.split(":", 1)[-1]
        snap = snaps.get((course, d.selection))
        if snap is None or not snap.rapport_final:
            continue
        r = retention(d.p_reference, d.cote_prise, snap.rapport_final)
        if r is not None:
            valeurs.append(r)
    if not valeurs:
        return {"n": 0, "retention_mediane": None}
    return {"n": len(valeurs),
            "retention_mediane": round(statistics.median(valeurs), 4)}


def analyser(detections: list[Detection], archive: list | None = None,
             phase: str | None = "officiel",
             s3_depuis: str | None = None) -> dict[str, dict]:
    """Bilan par stratégie : volume, CLV, ROI descriptif, verdict.

    ``archive`` (relevés) permet le verdict rétention de S3 ; sans
    elle, S3 reste « en cours » quel que soit le volume. ``phase``
    filtre le comptage : « officiel » par défaut (les détections de
    test ne valident rien), None pour tout compter.
    """
    if phase is not None:
        detections = [d for d in detections if d.phase == phase]
    if s3_depuis is not None:
        # §C27 : sous-époque S3 — les prises S3 antérieures au correctif
        # des gardes restent journalisées mais ne comptent plus.
        detections = [d for d in detections
                      if d.strategie != "S3" or d.detecte_le >= s3_depuis]
    strategies = sorted({d.strategie for d in detections})
    out: dict[str, dict] = {}
    for s in strategies:
        dets = [d for d in detections if d.strategie == s]
        prises = [d for d in dets if d.prise]
        # CLV principale = clôture de la référence sharp quand elle est
        # capturée, sinon clôture du book (signalée dans le bilan).
        clvs = [d.clv_principale for d in prises if d.clv_principale is not None]
        jours = _jours_actifs(prises)
        profits = [d.profit_paper for d in prises if d.profit_paper is not None]
        mises = sum(d.mise_paper for d in prises if d.profit_paper is not None)
        crit = CRITERES.get(s, {"n_min": 150, "jours_min": 30, "ic_bas_min": -0.005})
        if s == "S4":
            complement = [d.clv_principale for d in detections
                          if d.strategie == "S1" and d.prise and d.cote_prise > 2.20
                          and d.clv_principale is not None]
            ic = _ic_difference(clvs, complement)
            if len(clvs) >= 150 and len(complement) >= 150 and ic is not None:
                verdict = "validée" if ic[1] > 0 else "abandonnée"
            else:
                verdict = "en cours"
            detail_s4 = {"n_complement": len(complement), "ic_difference": ic}
        elif s == "S3":
            if archive is not None:
                ret = retention_s3(detections, archive)
                detail_s4 = {"retention": ret}
                if ret["n"] >= crit["n_min"]:
                    verdict = ("validée" if ret["retention_mediane"] >= 0.50
                               else "abandonnée" if ret["retention_mediane"] < 0.30
                               else "en cours (rétention indécise)")
                else:
                    verdict = "en cours"
            else:
                verdict = ("en cours (verdict rétention : fournir --archive)"
                           if len(prises) < crit["n_min"] else "à juger sur la rétention")
                detail_s4 = {}
        else:
            verdict = verdict_clv(clvs, jours, crit["n_min"], crit["jours_min"],
                                  crit["ic_bas_min"], n_prises=len(prises))
            detail_s4 = {}
        # §C29 : corrélation intra-événement. Plusieurs prises sur le
        # même match (ou la même course pour S3, un seul gagnant)
        # ne sont pas des preuves indépendantes : rapporter aussi
        # le nombre d'événements distincts et le plus gros paquet.
        par_evenement: dict[str, int] = {}
        for d in prises:
            par_evenement[d.evenement] = par_evenement.get(d.evenement, 0) + 1
        out[s] = {
            "detections": len(dets), "prises": len(prises),
            "evenements_distincts": len(par_evenement),
            "prises_max_par_evenement": max(par_evenement.values(), default=0),
            "rejetees": len(dets) - len(prises), "jours_actifs": jours,
            "clv": bilan_clv(clvs),
            "clv_reference_n": sum(1 for d in prises if d.clv_reference is not None),
            "clv_reference_perimee_n": sum(
                1 for d in prises if d.cloture_reference_perimee),
            "clv_book_seul_n": sum(1 for d in prises
                                   if d.clv_reference is None and d.clv is not None),
            "references": sorted({d.reference_source for d in prises}),
            "roi_paper": (sum(profits) / mises) if mises > 0 else None,
            "profit_paper": round(sum(profits), 2) if profits else None,
            "verdict": verdict, **detail_s4,
        }
    return out


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x * 100:+.2f} %"


def rendre_markdown(bilans: dict[str, dict], genere_le: str | None = None,
                    entete: str | None = None) -> str:
    lignes = ["# Rapport de validation — muse-paris", ""]
    if genere_le:
        lignes.append(f"Généré le {genere_le}. Critères : docs/STRATEGIES.md "
                      "(pré-enregistrés). Le ROI est descriptif, il ne valide rien.")
        lignes.append("")
    if entete:
        lignes.append(entete)
        lignes.append("")
    if not bilans:
        lignes.append("Aucune détection dans la phase comptée pour l'instant. "
                      "Le comptage officiel démarre à l'époque "
                      "(voir docs/LANCEMENT.md).")
        return "\n".join(lignes) + "\n"
    lignes.append("| Stratégie | Détections | Prises | Jours actifs | CLV moy. (n) | IC95 CLV | ROI paper* | Verdict |")
    lignes.append("|---|---|---|---|---|---|---|---|")
    for s, b in sorted(bilans.items()):
        c = b["clv"]
        ic = ("—" if c["ic95_bas"] is None
              else f"[{_pct(c['ic95_bas'])} ; {_pct(c['ic95_haut'])}]")
        lignes.append(
            f"| {s} | {b['detections']} | {b['prises']} | {b['jours_actifs']} "
            f"| {_pct(c['moyenne'])} ({c['n']}) | {ic} | {_pct(b['roi_paper'])} "
            f"| **{b['verdict']}** |")
    lignes += ["", "* ROI paper descriptif uniquement (trop bruité pour valider).", ""]
    for s, b in sorted(bilans.items()):
        if b.get("prises") and b.get("evenements_distincts", b["prises"]) < b["prises"]:
            unite = "courses" if s == "S3" else "événements"
            lignes.append(f"{s} : {b['prises']} prises sur "
                          f"{b['evenements_distincts']} {unite} distincts "
                          f"(max {b['prises_max_par_evenement']} sur un seul) — "
                          "le n effectif est inférieur au n affiché, "
                          "voir CRITIQUE.md §C29.")
        if b.get("clv_reference_perimee_n"):
            lignes.append(f"{s} : {b['clv_reference_perimee_n']} clôture(s) de "
                          "référence périmée(s) (dernier relevé >45 min avant "
                          "le début, ex. panne de la référence) — exclues du "
                          "CLV de référence, repli book le cas échéant.")
        if b.get("clv_book_seul_n"):
            lignes.append(f"{s} : {b['clv_book_seul_n']} CLV mesurées contre la clôture "
                          f"du book seul (référence non capturée) sur "
                          f"{b['clv_reference_n'] + b['clv_book_seul_n']} — "
                          "preuve plus faible, voir CRITIQUE.md §C1.")
        if s == "S3" and b.get("retention"):
            r = b["retention"]
            lignes.append(f"S3 rétention de l'avantage (T-2 -> final) : "
                          f"médiane {r['retention_mediane']} sur n={r['n']} "
                          "(critère : >= 0,50 à n >= 500).")
        if s == "S4" and b.get("ic_difference"):
            diff, bas, haut = b["ic_difference"]
            lignes.append(f"S4 vs complément (cotes > 2,20, n={b['n_complement']}) : "
                          f"différence de CLV {_pct(diff)}, IC95 [{_pct(bas)} ; {_pct(haut)}].")
    return "\n".join(lignes) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Rapport de validation du journal paper")
    ap.add_argument("--journal", default="data/journal.jsonl")
    ap.add_argument("--archive", default=None,
                    help="archive de relevés (verdict rétention S3)")
    ap.add_argument("--sortie", default=None, help="fichier Markdown (défaut : stdout)")
    ap.add_argument("--phase", default="officiel",
                    choices=["officiel", "test", "toutes"],
                    help="phase comptée (défaut : officiel)")
    args = ap.parse_args(argv)
    journal = Journal(args.journal)
    archive = None
    if args.archive:
        # §C32 : seuls les relevés PMU servent à la rétention S3
        # (instantanes les filtre de toute façon) — lecture en flux
        # plutôt que l'archive entière en mémoire.
        from .collecte.base import _parser_ligne
        archive = []
        with Path(args.archive).open("rb") as f:
            for ligne in f:
                if b'"pmu"' not in ligne[:60] and b'"source": "pmu"' not in ligne:
                    continue
                r = _parser_ligne(ligne)
                if r is not None and r.source.startswith("pmu"):
                    archive.append(r)
    phase = None if args.phase == "toutes" else args.phase
    entete = f"Phase comptée : **{args.phase}**."
    epoque_path = Path("data/epoque.json")
    if epoque_path.exists():
        import json as _json
        from .parametres import empreinte
        epoque = _json.loads(epoque_path.read_text(encoding="utf-8"))
        courante = empreinte()
        conforme = "conforme" if courante == epoque.get("empreinte_parametres") \
            else f"**DIFFÉRENTE** (courante {courante}) — compteurs à relancer"
        entete += (f" Époque : début officiel {epoque.get('debut_officiel')}, "
                   f"empreinte paramètres {epoque.get('empreinte_parametres')} "
                   f"({conforme}).")
    s3_depuis = None
    if epoque_path.exists():
        s3_depuis = epoque.get("s3_comptage_depuis")
    texte = rendre_markdown(analyser(journal.lire(), archive, phase=phase,
                                     s3_depuis=s3_depuis),
                            genere_le=datetime.now().astimezone().isoformat(timespec="seconds"),
                            entete=entete)
    if args.sortie:
        Path(args.sortie).write_text(texte, encoding="utf-8")
        print(f"rapport -> {args.sortie}")
    else:
        print(texte)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
