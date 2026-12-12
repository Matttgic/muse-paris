"""Lanceur de collecte continue — PRÊT MAIS INACTIF.

Ce module répète les passages du cycle paper à intervalle régulier.
Il n'est lancé par rien automatiquement : Matt décide du démarrage
(voir docs/COLLECTE.md, section « Collecte continue »).

    python -m muse_paris.lanceur                  # boucle (Ctrl-C = arrêt propre)
    python -m muse_paris.lanceur --une-fois       # un passage, puis sortie
    python -m muse_paris.lanceur --intervalle-min 15

Garde-fous :
- Un seul lanceur à la fois (fichier verrou ``data/lanceur.lock``,
  retiré à l'arrêt ; un verrou orphelin de plus de 2× l'intervalle
  est repris avec avertissement).
- Arrêt propre sur SIGINT/SIGTERM : le passage en cours se termine,
  puis la boucle sort.
- Chaque passage journalise un résumé JSON dans ``data/lanceur.log``
  (une ligne par passage : horodatage, relevés, détections, erreurs).
- Une erreur de passage ne tue pas la boucle : elle est journalisée
  et le passage suivant a lieu à l'intervalle prévu. Trois échecs
  consécutifs de la même source -> pause de cette source signalée
  dans le résumé (le cycle tolère déjà l'échec par source ; en cas de
  403/429 répété, arrêter le lanceur et relire docs/CRITIQUE.md).
- Cadence par défaut : 15 min entre passages. C'est aligné sur le
  cache Pinnacle (~15 min) et suffisant pour la CLV pré-match ; les
  clôtures se capturent dans l'archive (dernier relevé avant départ).
  Un intervalle plus court augmente le volume sans améliorer la
  mesure (critique §C9).
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .collecte.base import maintenant_iso
from .cycle import passage

INTERVALLE_DEFAUT_MIN = 15.0
VERROU = Path("data/lanceur.lock")
LOG = Path("data/lanceur.log")

_arret_demande = False


def _sur_signal(signum, frame):     # noqa: ARG001
    global _arret_demande
    _arret_demande = True


def _journaliser(ligne: dict, chemin: Path = LOG) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with chemin.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ligne, ensure_ascii=False) + "\n")


def _prendre_verrou(chemin: Path = VERROU, intervalle_s: float = 900.0) -> bool:
    """Verrou simple par fichier PID. Rend False si un lanceur vit déjà."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    if chemin.exists():
        try:
            pid = int(chemin.read_text().strip())
            os.kill(pid, 0)                     # lève si le processus est mort
            age = time.time() - chemin.stat().st_mtime
            if age < 2 * intervalle_s:
                return False
            print(f"verrou orphelin (pid {pid}, {age:.0f} s) : repris",
                  file=sys.stderr)
        except (ValueError, ProcessLookupError, PermissionError, OSError):
            pass                                # verrou illisible/mort : on reprend
    chemin.write_text(str(os.getpid()))
    return True


def _relacher_verrou(chemin: Path = VERROU) -> None:
    try:
        if chemin.read_text().strip() == str(os.getpid()):
            chemin.unlink()
    except OSError:
        pass


def boucle(intervalle_min: float = INTERVALLE_DEFAUT_MIN,
           archive: str = "data/releves.jsonl",
           journal: str = "data/journal.jsonl",
           max_passages: int | None = None,
           fonction_passage=passage, dormir=time.sleep,
           journaliser=_journaliser) -> int:
    """Boucle de passages. Rend le nombre de passages effectués."""
    global _arret_demande
    _arret_demande = False
    intervalle_s = intervalle_min * 60.0
    n = 0
    echecs_consecutifs: dict[str, int] = {}
    while not _arret_demande:
        debut = time.monotonic()
        ligne: dict = {"debut": maintenant_iso(), "passage": n + 1}
        try:
            resume = fonction_passage(archive, journal)
            ligne.update({k: resume.get(k) for k in
                          ("releves", "detections", "prises", "clotures",
                           "clotures_reference", "erreurs", "bankroll_paper")})
            for source in ("kambi", "pinnacle", "polymarket", "pmu"):
                if source in (resume.get("erreurs") or {}):
                    echecs_consecutifs[source] = echecs_consecutifs.get(source, 0) + 1
                else:
                    echecs_consecutifs[source] = 0
            ligne["echecs_consecutifs"] = dict(echecs_consecutifs)
            for source, nb in echecs_consecutifs.items():
                if nb >= 3:
                    ligne.setdefault("alertes", []).append(
                        f"source {source} en échec {nb} passages de suite : "
                        "vérifier (403/429 = arrêt net, voir CRITIQUE.md)")
        except Exception as e:                  # un passage raté ne tue pas la boucle
            ligne["erreur_passage"] = f"{type(e).__name__}: {e}"
        ligne["duree_s"] = round(time.monotonic() - debut, 1)
        journaliser(ligne)
        n += 1
        if max_passages is not None and n >= max_passages:
            break
        reste = intervalle_s - (time.monotonic() - debut)
        while reste > 0 and not _arret_demande:
            dormir(min(reste, 5.0))             # réveil rapide sur signal
            reste = intervalle_s - (time.monotonic() - debut)
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Collecte continue muse-paris (prêt mais inactif : "
                    "ne démarre que sur lancement explicite)")
    ap.add_argument("--une-fois", action="store_true",
                    help="un seul passage puis sortie (test du lanceur)")
    ap.add_argument("--intervalle-min", type=float, default=INTERVALLE_DEFAUT_MIN,
                    help="minutes entre passages (défaut 15)")
    ap.add_argument("--archive", default="data/releves.jsonl")
    ap.add_argument("--journal", default="data/journal.jsonl")
    args = ap.parse_args(argv)
    if not _prendre_verrou(intervalle_s=args.intervalle_min * 60):
        print("un lanceur tourne déjà (data/lanceur.lock) : arrêt", file=sys.stderr)
        return 1
    signal.signal(signal.SIGINT, _sur_signal)
    signal.signal(signal.SIGTERM, _sur_signal)
    try:
        n = boucle(args.intervalle_min, args.archive, args.journal,
                   max_passages=1 if args.une_fois else None)
    finally:
        _relacher_verrou()
    print(f"lanceur arrêté proprement après {n} passage(s) ; "
          f"résumés dans {LOG}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
