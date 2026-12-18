"""Lanceur de collecte continue — PRÊT MAIS INACTIF.

Ce module répète les passages du cycle paper à intervalle régulier.
Il n'est lancé par rien automatiquement : Matt décide du démarrage
(voir docs/LANCEMENT.md pour la checklist complète).

    python -m muse_paris.lanceur                  # boucle, phase test
    python -m muse_paris.lanceur --une-fois       # un passage, puis sortie
    python -m muse_paris.lanceur --intervalle-min 15

Comptage officiel (phase « officiel ») :
    python -m muse_paris.lanceur --initialiser-epoque   # une fois, au go
    python -m muse_paris.lanceur --officiel             # boucle officielle

L'époque (data/epoque.json) fige le point de départ du comptage :
horodatage, empreinte des paramètres (parametres.py), version du
schéma. L'initialisation archive le journal de test et repart d'un
journal vide ; l'archive de relevés est conservée (les prix réels
servent aux clôtures et à S2 dès le premier jour). Le lanceur officiel
refuse de démarrer sans époque ou si l'empreinte des paramètres a
changé : modifier un seuil en cours de comptage exige une nouvelle
époque, donc une décision explicite (compteurs relancés).

Garde-fous d'exploitation (audit pré-lancement, CRITIQUE.md §C22) :
- Un seul lanceur à la fois (fichier verrou ``data/lanceur.lock``,
  retiré à l'arrêt ; un verrou orphelin de plus de 2× l'intervalle
  est repris avec avertissement).
- Arrêt propre sur SIGINT/SIGTERM : le passage en cours se termine,
  puis la boucle sort.
- Chaque passage journalise un résumé JSON dans ``data/lanceur.log``.
- Santé des sources dans ``data/sante.json`` : dernier succès, échecs
  consécutifs, chute de volume (> 80 % vs médiane des 10 derniers
  passages = format probablement changé). Alertes dans le log dès
  3 échecs consécutifs ou une chute de volume — jamais de silence.
- Sauvegarde quotidienne gzip du journal et de l'archive dans
  ``data/sauvegardes/`` (rotation : 7 jours conservés).
- Garde disque : passage sauté (et journalisé) si l'espace libre
  passe sous 500 Mo.
- Une erreur de passage ne tue pas la boucle.
- Cadence par défaut : 15 min entre passages (cache Pinnacle ~15 min,
  suffisant pour la CLV pré-match).
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .collecte.base import compacter_archive, maintenant_iso
from .cycle import passage
from .journal import VERSION_SCHEMA

INTERVALLE_DEFAUT_MIN = 15.0
VERROU = Path("data/lanceur.lock")
LOG = Path("data/lanceur.log")
EPOQUE = Path("data/epoque.json")
SANTE = Path("data/sante.json")
SAUVEGARDES = Path("data/sauvegardes")
ESPACE_MIN_OCTETS = 500 * 1024 * 1024
SOURCES = ("kambi", "winamax", "betclic", "unibet", "pinnacle", "polymarket", "pmu")

_arret_demande = False


def _sur_signal(signum, frame):     # noqa: ARG001
    global _arret_demande
    _arret_demande = True


def _journaliser(ligne: dict, chemin: Path = LOG) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with chemin.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ligne, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def _pid_est_lanceur(pid: int) -> bool | None:
    """True si le PID vivant est bien un lanceur muse-paris.

    §C33 : après un remplacement de VM, le PID du verrou orphelin
    peut être recyclé par un processus quelconque ; os.kill(pid, 0)
    réussit alors et le démarrage est bloqué à tort (constaté le
    2026-12-14, PID 1819 recyclé, verrou retiré à la main).
    Rend None si l'identité est invérifiable (/proc illisible).
    """
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return None
    return b"muse_paris.lanceur" in cmdline


def _prendre_verrou(chemin: Path = VERROU, intervalle_s: float = 900.0) -> bool:
    """Verrou simple par fichier PID. Rend False si un lanceur vit déjà."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    if chemin.exists():
        try:
            pid = int(chemin.read_text().strip())
            if pid == os.getpid():
                return False                    # verrou déjà à nous
            os.kill(pid, 0)                     # lève si le processus est mort
            identite = _pid_est_lanceur(pid)
            if identite is False:
                print(f"verrou orphelin (pid {pid} recyclé) : repris",
                      file=sys.stderr)
            else:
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


# ---------- époque de comptage officiel ----------

def initialiser_epoque(journal: str | Path = "data/journal.jsonl",
                       chemin_epoque: Path = EPOQUE,
                       maintenant: datetime | None = None) -> dict:
    """Fige le point de départ du comptage officiel.

    Archive le journal existant (détections de test) sous
    ``journal_avant_epoque_<horodatage>.jsonl`` et repart d'un journal
    vide. Refuse si une époque existe déjà : la réinitialiser relance
    les compteurs, c'est une décision à prendre en connaissance de
    cause (supprimer data/epoque.json à la main).
    """
    from .parametres import empreinte, parametres_strategies

    if chemin_epoque.exists():
        raise FileExistsError(
            f"époque déjà initialisée ({chemin_epoque}) : la réinitialiser "
            "relance les compteurs de validation")
    maintenant = maintenant or datetime.now(timezone.utc)
    journal = Path(journal)
    archive_journal = None
    if journal.exists() and journal.stat().st_size > 0:
        horodatage = maintenant.strftime("%Y%m%dT%H%M%S")
        archive_journal = journal.with_name(
            f"journal_avant_epoque_{horodatage}.jsonl")
        journal.replace(archive_journal)
    epoque = {
        "debut_officiel": maintenant.isoformat(timespec="seconds"),
        "version_schema": VERSION_SCHEMA,
        "empreinte_parametres": empreinte(),
        "parametres": parametres_strategies(),
        "journal_archive": str(archive_journal) if archive_journal else None,
    }
    chemin_epoque.parent.mkdir(parents=True, exist_ok=True)
    chemin_epoque.write_text(json.dumps(epoque, ensure_ascii=False, indent=1),
                             encoding="utf-8")
    return epoque


def verifier_epoque(chemin_epoque: Path = EPOQUE) -> dict:
    """Charge l'époque et vérifie l'empreinte des paramètres courants."""
    from .parametres import empreinte

    if not chemin_epoque.exists():
        raise FileNotFoundError(
            "aucune époque : lancer --initialiser-epoque au go de Matt "
            "(voir docs/LANCEMENT.md)")
    epoque = json.loads(chemin_epoque.read_text(encoding="utf-8"))
    courante = empreinte()
    if epoque.get("empreinte_parametres") != courante:
        raise ValueError(
            f"paramètres modifiés depuis l'époque (empreinte "
            f"{epoque.get('empreinte_parametres')} -> {courante}) : le "
            "comptage officiel ne peut pas continuer sur des seuils "
            "différents ; nouvelle époque = compteurs relancés")
    return epoque


# ---------- santé des sources et sauvegardes ----------

def _mediane(valeurs: list[float]) -> float | None:
    if not valeurs:
        return None
    triees = sorted(valeurs)
    n = len(triees)
    return triees[n // 2] if n % 2 else (triees[n // 2 - 1] + triees[n // 2]) / 2


def maj_sante(resume: dict, chemin: Path = SANTE) -> dict:
    """Met à jour data/sante.json depuis le résumé d'un passage.

    Rend les alertes du passage (échecs consécutifs, chute de volume).
    """
    try:
        sante = json.loads(chemin.read_text(encoding="utf-8"))
        if not isinstance(sante, dict):
            sante = {}
    except (OSError, json.JSONDecodeError):
        sante = {}
    alertes: list[str] = []
    erreurs = resume.get("erreurs") or {}
    releves = resume.get("releves") or {}
    for source in SOURCES:
        etat = sante.setdefault(source, {"echecs_consecutifs": 0,
                                         "dernier_succes": None,
                                         "volumes_recents": []})
        if source in erreurs:
            etat["echecs_consecutifs"] += 1
            etat["derniere_erreur"] = erreurs[source]
            if etat["echecs_consecutifs"] >= 3:
                alertes.append(
                    f"source {source} en échec {etat['echecs_consecutifs']} "
                    "passages de suite : vérifier (403/429 = arrêt net, "
                    "voir CRITIQUE.md)")
        elif source in releves:
            etat["echecs_consecutifs"] = 0
            etat["dernier_succes"] = maintenant_iso()
            etat["derniere_erreur"] = None
            if source in (resume.get("sources_sans_activite") or []):
                # Source joignable mais rien à collecter (ex. PMU la
                # nuit) : ni alerte de volume, ni 0 dans l'historique
                # (il fausserait la médiane et masquerait une vraie chute).
                continue
            # §C35 : échecs partiels (ex. pages Unibet en défi
            # DataDome avalées par l'adaptateur) — une source peut
            # réussir « en surface » en perdant la moitié de ses
            # événements. Le ratio distingue une vraie dégradation
            # d'une simple rareté de fixtures (volume bas sans échec).
            bilan = (resume.get("echecs_partiels") or {}).get(source)
            if bilan:
                etat["echecs_partiels"] = bilan
                tentes = bilan.get("evenements_tentes") or 0
                echecs = bilan.get("evenements_echec") or 0
                if tentes >= 5 and echecs / tentes >= 0.3:
                    alertes.append(
                        f"source {source} : {echecs}/{tentes} événements "
                        f"en échec partiel ({bilan.get('motifs')}) — "
                        "collecte dégradée malgré 0 échec franc")
            else:
                etat.pop("echecs_partiels", None)
            volume = releves[source]
            med = _mediane(etat["volumes_recents"][-10:])
            if med and med >= 50 and volume < 0.2 * med:
                alertes.append(
                    f"source {source} : chute de volume ({volume} relevés "
                    f"vs médiane {med:.0f}) — format probablement changé, "
                    "vérifier l'adaptateur avant que l'archive se remplisse "
                    "de données fausses")
            etat["volumes_recents"] = (etat["volumes_recents"] + [volume])[-10:]
    sante["_maj"] = maintenant_iso()
    chemin.parent.mkdir(parents=True, exist_ok=True)
    tmp = chemin.with_suffix(".tmp")
    tmp.write_text(json.dumps(sante, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(chemin)
    return {"alertes": alertes, "sante": sante}


def sauvegarder(archive: str | Path, journal: str | Path,
                dossier: Path = SAUVEGARDES, garder_jours: int = 7,
                maintenant: datetime | None = None) -> list[str]:
    """Sauvegarde quotidienne gzip (journal + archive), rotation 7 jours.

    Idempotent par jour : si la sauvegarde du jour existe, ne refait rien.
    """
    maintenant = maintenant or datetime.now(timezone.utc)
    jour = maintenant.strftime("%Y-%m-%d")
    dossier.mkdir(parents=True, exist_ok=True)
    faites: list[str] = []
    for source in (Path(journal), Path(archive)):
        if not source.exists():
            continue
        cible = dossier / f"{jour}-{source.name}.gz"
        if cible.exists():
            continue
        tmp = cible.with_suffix(".tmp")
        with source.open("rb") as entree, gzip.open(tmp, "wb") as sortie:
            shutil.copyfileobj(entree, sortie)
        tmp.replace(cible)
        faites.append(str(cible))
    # Rotation : supprimer les sauvegardes de plus de garder_jours jours
    # (date lue dans le nom de fichier, pas le mtime : déterministe).
    for f in dossier.glob("*.gz"):
        try:
            jour_f = datetime.strptime(f.name[:10], "%Y-%m-%d").date()
            if (maintenant.date() - jour_f).days > garder_jours:
                f.unlink()
        except (ValueError, OSError):
            pass
    return faites


def _espace_libre(chemin: Path) -> int:
    return shutil.disk_usage(chemin.parent if chemin.parent.exists() else ".").free


def boucle(intervalle_min: float = INTERVALLE_DEFAUT_MIN,
           archive: str = "data/releves.jsonl",
           journal: str = "data/journal.jsonl",
           max_passages: int | None = None,
           fonction_passage=passage, dormir=time.sleep,
           journaliser=_journaliser, phase: str = "test",
           chemin_sante: Path = SANTE, dossier_sauvegardes: Path = SAUVEGARDES,
           espace_libre=_espace_libre) -> int:
    """Boucle de passages. Rend le nombre de passages effectués."""
    global _arret_demande
    _arret_demande = False
    intervalle_s = intervalle_min * 60.0
    n = 0
    # §C28 : la date du dernier compactage survit aux redémarrages
    # (remplacements de VM fréquents) : sans cela, le compactage —
    # réécriture complète de l'archive — repartait à presque chaque
    # passage au lieu d'une fois par jour.
    chemin_etat_compactage = Path(archive).parent / "compactage.etat"
    try:
        dernier_compactage = chemin_etat_compactage.read_text(
            encoding="utf-8").strip()
    except OSError:
        dernier_compactage = ""
    while not _arret_demande:
        debut = time.monotonic()
        ligne: dict = {"debut": maintenant_iso(), "passage": n + 1, "phase": phase}
        if espace_libre(Path(archive)) < ESPACE_MIN_OCTETS:
            ligne["erreur_passage"] = (
                "espace disque insuffisant (< 500 Mo libres) : passage sauté")
            journaliser(ligne)
            n += 1
            if max_passages is not None and n >= max_passages:
                break
            continue
        try:
            import inspect
            if "phase" in inspect.signature(fonction_passage).parameters:
                resume = fonction_passage(archive, journal, phase=phase)
            else:
                resume = fonction_passage(archive, journal)
            ligne.update({k: resume.get(k) for k in
                          ("releves", "releves_ecrits", "detections", "prises",
                           "clotures", "clotures_reference", "erreurs",
                           "bankroll_paper", "couverture_appariement",
                           "rejets", "doublons_archive", "hors_perimetre",
                           "appariements", "sources_sans_activite",
                           "journal_lignes_illibles",
                           # §C28 : durées par source/phase et diagnostics
                           # calculés par le cycle — sans elles, une dérive
                           # de durée de passage est inattribuable.
                           "durees_sources", "durees_phases",
                           "ligues_pinnacle", "profondeur_evenements",
                           "detections_par_strategie",
                           # §C31 : le résumé des résultats (appels,
                           # rattachements) — sans lui, une famine de
                           # budget comme celle de S3 reste invisible.
                           "resultats",
                           # §C35 : échecs partiels par source (pages
                           # Unibet en défi DataDome) — sans eux, une
                           # source à moitié aveugle affiche 0 échec.
                           "echecs_partiels")})
            sante = maj_sante(resume, chemin_sante)
            ligne["echecs_consecutifs"] = {
                s: sante["sante"].get(s, {}).get("echecs_consecutifs", 0)
                for s in SOURCES}
            if sante["alertes"]:
                ligne["alertes"] = sante["alertes"]
            faites = sauvegarder(archive, journal, dossier_sauvegardes)
            if faites:
                ligne["sauvegardes"] = faites
            # Compactage de l'archive (fenêtre 21 j) une fois par jour :
            # sans lui le fichier grossit sans borne et finit par
            # ralentir chaque lecture.
            jour = maintenant_iso()[:10]
            if jour != dernier_compactage:
                try:
                    ligne["compactage"] = compacter_archive(archive)
                    dernier_compactage = jour
                    try:
                        chemin_etat_compactage.write_text(
                            jour, encoding="utf-8")
                    except OSError:
                        pass  # l'état mémoire suffit pour ce processus
                except OSError as e:
                    ligne["compactage_erreur"] = f"{type(e).__name__}: {e}"
        except Exception as e:                  # un passage raté ne tue pas la boucle
            ligne["erreur_passage"] = f"{type(e).__name__}: {e}"
        ligne["duree_s"] = round(time.monotonic() - debut, 1)
        if ligne["duree_s"] > intervalle_s:
            # §C28 : un passage plus long que l'intervalle réduit la
            # cadence effective (S2 steam, fenêtre T-2 de S3, âge des
            # clôtures CLV) : le signaler dès le dépassement, pas à
            # 45 min. Voir durees_sources pour l'attribution.
            ligne["alerte_duree"] = (
                f"passage de {ligne['duree_s'] / 60:.0f} min > "
                f"intervalle {intervalle_s / 60:.0f} min : cadence "
                "effective réduite (voir durees_sources)")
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
    ap.add_argument("--initialiser-epoque", action="store_true",
                    help="fige le départ du comptage officiel (archive le "
                         "journal de test, empreinte des paramètres)")
    ap.add_argument("--officiel", action="store_true",
                    help="comptage officiel (exige une époque valide)")
    args = ap.parse_args(argv)
    if args.initialiser_epoque:
        try:
            epoque = initialiser_epoque(args.journal)
        except FileExistsError as e:
            print(str(e), file=sys.stderr)
            return 1
        print(f"époque initialisée : début officiel {epoque['debut_officiel']}, "
              f"empreinte paramètres {epoque['empreinte_parametres']}, "
              f"journal de test archivé : {epoque['journal_archive']}")
        return 0
    phase = "test"
    if args.officiel:
        try:
            epoque = verifier_epoque()
        except (FileNotFoundError, ValueError) as e:
            print(str(e), file=sys.stderr)
            return 1
        phase = "officiel"
        print(f"comptage officiel depuis {epoque['debut_officiel']} "
              f"(empreinte {epoque['empreinte_parametres']})")
    if not _prendre_verrou(intervalle_s=args.intervalle_min * 60):
        print("un lanceur tourne déjà (data/lanceur.lock) : arrêt", file=sys.stderr)
        return 1
    signal.signal(signal.SIGINT, _sur_signal)
    signal.signal(signal.SIGTERM, _sur_signal)
    try:
        n = boucle(args.intervalle_min, args.archive, args.journal,
                   max_passages=1 if args.une_fois else None, phase=phase)
    finally:
        _relacher_verrou()
    print(f"lanceur arrêté proprement après {n} passage(s) ; "
          f"résumés dans {LOG}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
