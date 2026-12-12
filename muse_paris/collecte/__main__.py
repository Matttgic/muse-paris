"""Collecte ponctuelle en ligne de commande.

Exemples :
    python -m muse_paris.collecte kambi                      # PMU, multi-ligues
    python -m muse_paris.collecte kambi --chemin football/france/ligue_1/all
    python -m muse_paris.collecte polymarket
    python -m muse_paris.collecte pmu

Chaque relevé est ajouté à l'archive JSONL (défaut data/releves.jsonl).
Un échec de source est affiché, jamais fatal pour les autres sources.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .base import ecrire_releves
from .http import CollecteError


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Collecte de cotes gratuites sans clé")
    ap.add_argument("source", choices=["kambi", "pinnacle", "polymarket", "pmu", "tout"])
    ap.add_argument("--operateur", default="pmusportsfr", help="slug Kambi")
    ap.add_argument("--chemin", default=None,
                    help="chemin listView Kambi unique (sport/région/ligue/participants) ; "
                         "par défaut : couverture multi-ligues (CHEMINS_MULTI)")
    ap.add_argument("--archive", default="data/releves.jsonl")
    args = ap.parse_args(argv)

    sources = (["kambi", "pinnacle", "polymarket", "pmu"]
               if args.source == "tout" else [args.source])
    total = 0
    for nom in sources:
        try:
            if nom == "kambi":
                from . import kambi
                releves = (kambi.collecter(args.operateur, args.chemin) if args.chemin
                           else kambi.collecter_multi(args.operateur))
            elif nom == "pinnacle":
                from . import pinnacle
                releves = pinnacle.collecter_multi(periodes=(0,))
            elif nom == "polymarket":
                from . import polymarket
                releves = polymarket.collecter()
            else:
                from . import pmu
                releves = pmu.collecter()
        except CollecteError as e:
            print(f"[{nom}] échec : {e}", file=sys.stderr)
            continue
        n = ecrire_releves(releves, Path(args.archive))
        total += n
        print(f"[{nom}] {n} relevés -> {args.archive}")
        for r in releves[:5]:
            print(f"  {r.evenement} | {r.marche} | {r.selection} | {r.cote}")
    return 0 if total else 1


if __name__ == "__main__":
    raise SystemExit(main())
