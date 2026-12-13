#!/usr/bin/env python3
"""Génère docs/data.json pour la page publique muse-paris.

Lit le journal officiel + sante.json + lanceur.log et produit un JSON
compact consommé par docs/index.html (page GitHub Pages). Aucune
donnée sensible : uniquement des agrégats de mesure paper.
"""
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DATA = RACINE / "data"

CRITERES = {
    "S1": {"nom": "Value vs Pinnacle", "cible_prises": 150, "cible_jours": 30,
           "desc": "Cotes FR battant la cote juste Pinnacle (devig Shin) de 3 à 25 %."},
    "S2": {"nom": "Steam moves", "cible_prises": 100, "cible_jours": 30,
           "desc": "Book FR en retard quand la référence bouge de 4 % ou plus."},
    "S3": {"nom": "Turf PMU", "cible_prises": 500, "cible_jours": 30,
           "desc": "Modèle maison vs pools PMU, Simple Gagnant à T-2."},
    "S4": {"nom": "Biais favori-outsider", "cible_prises": 150, "cible_jours": 30,
           "desc": "Favoris courts (1,20–2,20) à EV positive, contre le complément."},
}


def _s3_hors_comptage(d: dict, s3_depuis: str | None) -> bool:
    """§C29 : même filtre de sous-époque S3 que rapport.py (§C27).

    Sans lui, la page comptait les prises S3 antérieures au
    correctif des gardes (34 affichées contre 17 comptées le
    2026-12-13) — un compteur public faux.
    """
    return (s3_depuis is not None and d.get("strategie") == "S3"
            and (d.get("detecte_le") or "") < s3_depuis)


def main() -> None:
    s3_depuis = None
    try:
        s3_depuis = json.loads(
            (DATA / "epoque.json").read_text(encoding="utf-8")
        ).get("s3_comptage_depuis")
    except (OSError, json.JSONDecodeError):
        pass
    det: dict = defaultdict(int)
    prises: dict = defaultdict(int)
    jours: dict = defaultdict(set)
    clvs: dict = defaultdict(list)
    gains = 0.0
    mises = 0.0
    regles = 0
    serie_clv: list = []
    dernieres_prises: list = []
    for ligne in (DATA / "journal.jsonl").open(encoding="utf-8"):
        d = json.loads(ligne)
        if d.get("phase") != "officiel":
            continue
        if _s3_hors_comptage(d, s3_depuis):
            continue
        s = d["strategie"]
        det[s] += 1
        if not d.get("prise"):
            continue
        prises[s] += 1
        jours[s].add(d["detecte_le"][:10])
        ev = (d["p_reference"] * d["cote_prise"] - 1) if d.get("p_reference") and d.get("cote_prise") else None
        dernieres_prises.append({
            "le": d["detecte_le"], "s": s, "evenement": d.get("evenement"),
            "marche": d.get("marche"), "selection": d.get("selection"),
            "cote": d.get("cote_prise"), "ev": round(ev, 4) if ev is not None else None,
            "mise": d.get("mise_paper"), "resultat": d.get("resultat"),
        })
        if d.get("p_cloture_reference") and d.get("cote_prise"):
            clv = d["p_cloture_reference"] * d["cote_prise"] - 1
            clvs[s].append(clv)
            serie_clv.append({"le": d["detecte_le"], "s": s, "clv": round(clv, 4)})
        if d.get("resultat") in ("gagne", "perdu", "rembourse") and d.get("mise_paper"):
            regles += 1
            mises += d["mise_paper"]
            if d["resultat"] == "gagne":
                gains += d["mise_paper"] * (d["cote_prise"] - 1)
            elif d["resultat"] == "perdu":
                gains -= d["mise_paper"]

    strategies = {}
    for s, crit in CRITERES.items():
        c = clvs.get(s, [])
        strategies[s] = {
            **crit,
            "detections": det.get(s, 0),
            "prises": prises.get(s, 0),
            "jours_actifs": len(jours.get(s, set())),
            "clv_n": len(c),
            "clv_moy": round(sum(c) / len(c), 4) if c else None,
        }

    sante = {}
    try:
        brut = json.loads((DATA / "sante.json").read_text(encoding="utf-8"))
        for nom, etat in brut.items():
            if nom.startswith("_") or not isinstance(etat, dict):
                continue
            sante[nom] = {
                "echecs": etat.get("echecs_consecutifs", 0),
                "volume": (etat.get("volumes_recents") or [None])[-1],
            }
    except (OSError, json.JSONDecodeError):
        pass

    dernier_passage = None
    try:
        lignes = (DATA / "lanceur.log").read_text(encoding="utf-8").strip().splitlines()
        d = json.loads(lignes[-1])
        dernier_passage = {
            "debut": d.get("debut"),
            "duree_s": d.get("duree_s"),
            "couverture": d.get("couverture_appariement"),
            "erreurs": list((d.get("erreurs") or {}).keys()),
        }
    except (OSError, json.JSONDecodeError, IndexError):
        pass

    epoque = {}
    try:
        epoque = json.loads((DATA / "epoque.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        pass

    sortie = {
        "genere_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "epoque": {
            "debut": epoque.get("debut_officiel"),
            "empreinte": (epoque.get("empreinte_parametres") or "")[:12],
        },
        "bankroll_paper": round(1000.0 + gains, 2),
        "gains_paper": round(gains, 2),
        "paris_regles": regles,
        "strategies": strategies,
        "serie_clv": serie_clv[-200:],
        "dernieres_prises": dernieres_prises[-10:][::-1],
        "sante": sante,
        "dernier_passage": dernier_passage,
    }
    cible = RACINE / "docs" / "data.json"
    cible.write_text(json.dumps(sortie, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"data.json écrit : {sum(prises.values())} prises, "
          f"{sum(len(v) for v in clvs.values())} CLV, bankroll {sortie['bankroll_paper']}")


if __name__ == "__main__":
    main()
