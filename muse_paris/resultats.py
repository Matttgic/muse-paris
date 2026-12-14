"""Collecte des résultats et rattachement au journal (ROI descriptif).

Sources de résultat, par ordre de fiabilité (vérifiées le 2026-12-12) :

Sport (événements Kambi/PMU) :
1. **Score live Kambi** : ``liveData.score`` du listView, capturé dans
   l'archive pendant le match (collecte/kambi.py). L'événement Kambi
   disparaît après la fin (betoffer/event -> 404) : sans capture live,
   pas de score rétroactif côté Kambi. Le score « final » retenu est
   le dernier relevé live de l'archive ; on exige un relevé à >= 85 %
   du temps de jeu estimé (minute >= 80 au football) ou un événement
   absent des relevés récents pour le déclarer final — sinon on attend.
2. **Résolution Polymarket** : marché fermé avec prix 1/0 et
   ``umaResolutionStatus = resolved`` (Gamma /events/{id}). Couvre les
   événements appariés dont le score live a été manqué.

Turf (PMU) : ``ordreArrivee`` officiel des participants + rapports
définitifs (collecte/pmu.collecter_resultat_course).

Le rattachement est une fonction pure : (détection, résultat d'événement)
-> "gagne" | "perdu" | "rembourse" | None. Familles gérées : 1x2,
moneyline (2 issues, prolongations incluses si le marché le dit),
totaux (Over/Under vs ligne ; égalité exacte = remboursé), turf
Simple Gagnant (place 1 = gagné). Tout le reste rend None : mieux vaut
un résultat manquant qu'un résultat faux. Le ROI reste descriptif —
la CLV juge les stratégies, pas les résultats.
"""
from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from .collecte import pmu, polymarket
from .collecte.base import Releve, ecrire_releves, lire_releves, maintenant_iso
from .collecte.http import CollecteError, get_json
from .correspondance import normaliser_nom, score_equipe
from .journal import Detection, Journal


@dataclass
class ResultatEvenement:
    evenement_id: str                 # id Kambi (sans préfixe) ou id course PMU
    score_dom: float | None = None
    score_ext: float | None = None
    vainqueur: str | None = None      # nom d'équipe ou "1"/"X"/"2"
    arrivee: dict[int, int] | None = None   # turf : {num: place}
    statuts: dict[int, str] | None = None   # turf : {num: PARTANT/NON_PARTANT}
    source: str = ""
    final: bool = False


def _nombre(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def resultat_depuis_score(det: Detection, res: ResultatEvenement) -> str | None:
    """gagne/perdu/rembourse pour une détection sport, depuis le score final."""
    if res.score_dom is None or res.score_ext is None:
        return None
    famille = det.marche.split(":", 1)[0]
    dom, ext = res.score_dom, res.score_ext
    if famille == "1x2":
        issue = "1" if dom > ext else "X" if dom == ext else "2"
        return "gagne" if det.selection == issue else "perdu"
    if famille == "moneyline":
        if dom == ext:
            return "rembourse"       # nul remboursé sur les moneylines 2 issues
        return None                  # il faut le nom du vainqueur (voir ci-dessous)
    if famille == "totaux":
        m = re.search(r"@([0-9]+(?:\.[0-9]+)?)$", det.marche)
        if not m:
            return None
        ligne = float(m.group(1))
        total = dom + ext
        if total == ligne:
            return "rembourse"
        over_gagne = total > ligne
        if det.selection == "Over":
            return "gagne" if over_gagne else "perdu"
        if det.selection == "Under":
            return "perdu" if over_gagne else "gagne"
    return None


def resultat_depuis_vainqueur(det: Detection, res: ResultatEvenement) -> str | None:
    """Moneyline : compare la sélection au nom du vainqueur."""
    famille = det.marche.split(":", 1)[0]
    if famille != "moneyline" or not res.vainqueur:
        return None
    return "gagne" if score_equipe(det.selection, res.vainqueur) >= 0.8 else "perdu"


def resultat_turf(det: Detection, res: ResultatEvenement) -> str | None:
    """Simple Gagnant : place 1 = gagné. (Placé : non journalisé en S3 v0.4.)

    §C33 : arrivée publiée mais cheval absent — PARTANT sans place
    officielle = a couru sans finir, donc perdu ; NON_PARTANT =
    remboursé. Avant, l'absence rendait None et l'événement était
    retenté à chaque passage pour toujours (8 appels PMU/passage,
    ~520 s de phase résultats).
    """
    if not res.arrivee:
        return None
    m = re.match(r"cheval:(\d+)$", det.selection or "")
    if not m:
        return None
    num = int(m.group(1))
    place = res.arrivee.get(num)
    if place is not None:
        return "gagne" if place == 1 else "perdu"
    if res.statuts is not None:
        statut = (res.statuts.get(num) or "").upper()
        if "NON_PARTANT" in statut or "NON PARTANT" in statut:
            return "rembourse"
        if statut:
            return "perdu"
    return None


def rattacher(det: Detection, res: ResultatEvenement) -> str | None:
    """Résultat d'une détection, ou None si indéterminable proprement."""
    if det.evenement.startswith("pmu:"):
        return resultat_turf(det, res)
    r = resultat_depuis_score(det, res)
    if r is not None:
        return r
    return resultat_depuis_vainqueur(det, res)


# ---------- extraction depuis l'archive (scores live Kambi) ----------

def resultats_depuis_archive(archive: list[Releve],
                             maintenant: datetime | None = None) -> dict[str, ResultatEvenement]:
    """Scores finaux depuis les relevés live Kambi de l'archive.

    Un score est « final » si le dernier relevé live est à minute >= 80
    (football) ou si l'événement a commencé depuis plus de 4 h et que
    le dernier relevé live date d'après le début + 90 min. Sinon le
    score est rapporté avec final=False (on attend le prochain passage).
    """
    maintenant = maintenant or datetime.now(timezone.utc)
    par_ev: dict[str, list[Releve]] = {}
    for r in archive:
        if r.source.startswith("kambi") and r.extra.get("score_dom") is not None:
            par_ev.setdefault(r.evenement_id, []).append(r)
    out: dict[str, ResultatEvenement] = {}
    for ev_id, rels in par_ev.items():
        rels.sort(key=lambda r: r.releve_le)
        dernier = rels[-1]
        dom, ext = _nombre(dernier.extra.get("score_dom")), _nombre(dernier.extra.get("score_ext"))
        if dom is None or ext is None:
            continue
        minute = _nombre(dernier.extra.get("minute"))
        final = bool(minute is not None and minute >= 80)
        if not final and dernier.debut_evenement:
            try:
                debut = datetime.fromisoformat(dernier.debut_evenement.replace("Z", "+00:00"))
                releve = datetime.fromisoformat(dernier.releve_le.replace("Z", "+00:00"))
                final = (maintenant - debut).total_seconds() > 4 * 3600 and \
                        (releve - debut).total_seconds() > 90 * 60
            except ValueError:
                pass
        out[ev_id] = ResultatEvenement(ev_id, dom, ext, source="kambi_live",
                                       final=final)
    return out


# ---------- résolution Polymarket ----------

def parser_resolution_polymarket(payload: dict) -> ResultatEvenement | None:
    """Résultat depuis un événement Gamma fermé/résolu.

    1X2 : les trois marchés binaires « Will X win » / « end in a draw »
    résolus donnent l'issue. Moneyline : marché à 2 outcomes d'équipes
    résolu 1/0. Totaux : marché O/U résolu.
    """
    if not isinstance(payload, dict):
        return None
    ev_id = str(payload.get("id") or "")
    issue_1x2 = None
    vainqueur = None
    score = None
    for m in payload.get("markets") or []:
        if not m.get("closed"):
            continue
        outcomes = polymarket._json_texte(m.get("outcomes"))
        prix = polymarket._json_texte(m.get("outcomePrices"))
        if len(outcomes) != len(prix) or len(outcomes) < 2:
            continue
        try:
            prix_f = [float(p) for p in prix]
        except (TypeError, ValueError):
            continue
        if max(prix_f) < 0.99:
            continue                      # pas résolu proprement
        gagnant = str(outcomes[prix_f.index(max(prix_f))])
        q = m.get("question") or ""
        mm = re.match(r"Will (.+?) win on ", q)
        if mm and gagnant == "Yes":
            issue_1x2 = mm.group(1)       # nom de l'équipe gagnante
        elif "end in a draw" in q and gagnant == "Yes":
            issue_1x2 = "X"
        elif set(outcomes) == {"Over", "Under"}:
            pass                          # totaux : gérés via score si dispo
        elif gagnant not in ("Yes", "No"):
            vainqueur = gagnant
    if issue_1x2 is None and vainqueur is None:
        return None
    res = ResultatEvenement(ev_id, source="polymarket_resolution", final=True)
    if issue_1x2 == "X":
        res.score_dom, res.score_ext = 0.0, 0.0     # nul (score exact inconnu)
        res.vainqueur = "X"
    elif issue_1x2:
        res.vainqueur = issue_1x2
    if vainqueur:
        res.vainqueur = vainqueur
    return res


def collecter_resolution_polymarket(evenement_id: str, ouvrir=None) -> ResultatEvenement | None:
    payload = get_json(f"{polymarket.GAMMA}/events/{evenement_id}",
                       delai_min_s=polymarket.DELAI_MIN_S, ouvrir=ouvrir)
    return parser_resolution_polymarket(payload)


def _issue_1x2_depuis_vainqueur(det: Detection, res: ResultatEvenement,
                                noms_equipes: tuple[str, str] | None) -> str | None:
    """1X2 quand on connaît le nom du vainqueur (résolution Polymarket)."""
    if det.marche.split(":", 1)[0] != "1x2" or not res.vainqueur:
        return None
    if res.vainqueur == "X":
        return "gagne" if det.selection == "X" else "perdu"
    if noms_equipes is None:
        return None
    dom_gagne = score_equipe(res.vainqueur, noms_equipes[0]) >= 0.8
    ext_gagne = score_equipe(res.vainqueur, noms_equipes[1]) >= 0.8
    if dom_gagne == ext_gagne:
        return None
    issue = "1" if dom_gagne else "2"
    return "gagne" if det.selection == issue else "perdu"


# ---------- passage complet ----------

def _equipes_depuis_archive(archive: list[Releve]) -> dict[str, tuple[str, str]]:
    """Équipes par clé d'événement journal « book:id » (tous books)."""
    from .correspondance import extraire_equipes
    out: dict[str, tuple[str, str]] = {}
    for r in archive:
        if r.source in ("polymarket", "pinnacle", "pmu"):
            continue
        cle = f"{r.source.split(':', 1)[0]}:{r.evenement_id}"
        if cle not in out:
            eq = extraire_equipes(r.evenement)
            if eq:
                out[cle] = eq
    return out


def _instant(brut):
    if not brut:
        return None
    try:
        return datetime.fromisoformat(str(brut).replace("Z", "+00:00"))
    except ValueError:
        return None


def _chemin_etat(journal_chemin) -> Path:
    return Path(journal_chemin).with_name("resultats_etat.json")


def _lire_etat_resultats(journal_chemin) -> dict:
    try:
        return json.loads(_chemin_etat(journal_chemin).read_text(
            encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _ecrire_etat_resultats(journal_chemin, etat: dict) -> None:
    chemin = _chemin_etat(journal_chemin)
    tmp = chemin.with_suffix(".tmp")
    tmp.write_text(json.dumps(etat, ensure_ascii=False), encoding="utf-8")
    tmp.replace(chemin)


def _en_backoff(etat: dict, ev_cle: str, maintenant: datetime) -> bool:
    """§C33 : événement tenté sans succès récemment -> on attend.

    Fenêtre : 30 min après 2 échecs, doublée à chaque échec
    supplémentaire, plafond 6 h. Un succès efface l'entrée.
    """
    e = etat.get(ev_cle)
    if not e or e.get("echecs", 0) < 2:
        return False
    dernier = _instant(e.get("dernier_essai"))
    if dernier is None:
        return False
    fenetre = min(6 * 3600, 1800 * (2 ** (e["echecs"] - 2)))
    return (maintenant - dernier).total_seconds() < fenetre


def _noter_tentative(etat: dict, ev_cle: str, maintenant: datetime,
                     succes: bool) -> None:
    if succes:
        etat.pop(ev_cle, None)
        return
    e = etat.get(ev_cle, {"echecs": 0})
    e["echecs"] = e.get("echecs", 0) + 1
    e["dernier_essai"] = maintenant.isoformat(timespec="seconds")
    etat[ev_cle] = e


def passage_resultats(journal_chemin: str | Path = "data/journal.jsonl",
                      archive_chemin: str | Path = "data/releves.jsonl",
                      max_appels: int = 25, max_appels_pmu: int = 8,
                      ouvrir=None,
                      maintenant: datetime | None = None,
                      phase: str | None = None,
                      archive_releves: list[Releve] | None = None) -> dict:
    """Rattache les résultats aux détections sans résultat dont l'événement
    est terminé. Réécrit le journal atomiquement. Rend un résumé.

    ``phase`` restreint le rattachement à une phase de comptage ;
    ``archive_releves`` évite de relire l'archive quand l'appelant
    (le cycle) l'a déjà en mémoire.
    """
    maintenant = maintenant or datetime.now(timezone.utc)
    journal = Journal(journal_chemin)
    resume = {"rattaches": 0, "par_source": {}, "sans_resultat": 0,
              "appels": 0, "appels_pmu": 0, "erreurs": {}}
    # §C32 : journal en flux — seules les détections en attente de
    # résultat restent en mémoire, avec leur index de ligne pour la
    # réécriture en flux.
    en_attente: dict[str, list[Detection]] = {}
    indices: dict[int, Detection] = {}
    for idx, d in journal.lire_flux():
        if d.resultat is not None or not d.debut_evenement:
            continue
        if phase is not None and d.phase != phase:
            continue
        try:
            debut = datetime.fromisoformat(d.debut_evenement.replace("Z", "+00:00"))
        except ValueError:
            continue
        if debut <= maintenant:
            en_attente.setdefault(d.evenement, []).append(d)
            indices[idx] = d
    # Archive : relevés ciblés sur les événements en attente (flux),
    # équivalent exact au chargement complet pour les scores Kambi
    # et les noms d'équipes, qui ne regardent que ces événements.
    if archive_releves is not None:
        archive = archive_releves
    else:
        from .collecte.base import lire_releves_cibles
        ids = {ev.split(":", 1)[-1] for ev in en_attente}
        debuts = {}
        for ev, dets in en_attente.items():
            if dets and dets[0].debut_evenement:
                debuts[ev.split(":", 1)[-1]] = dets[0].debut_evenement
        archive = lire_releves_cibles(archive_chemin, ids, debuts=debuts)
    equipes = _equipes_depuis_archive(archive)
    scores_archive = resultats_depuis_archive(archive, maintenant)

    # §C31 : les courses PMU passent EN PREMIER avec un budget dédié.
    # Avant : un seul budget partagé, consommé par les événements
    # sportifs irrésolus en tête de file (retentés à chaque passage) ;
    # le premier événement PMU arrivait en position 205/264 et S3 n'a
    # jamais reçu un seul résultat depuis le lancement.
    # §C33 : dans chaque famille, plus vieux début d'abord (la file
    # se vide au lieu de tourner sur les mêmes événements), et
    # backoff persistant — un événement tenté sans succès n'est pas
    # retenté avant 30 min, puis fenêtre doublée jusqu'à 6 h.
    etat = _lire_etat_resultats(journal_chemin)
    resume["reportes_backoff"] = 0

    def _cle_tri(kv):
        ev, dets = kv
        debut = dets[0].debut_evenement or ""
        return (not ev.startswith("pmu:"), debut)

    evenements_tries = sorted(en_attente.items(), key=_cle_tri)
    for ev_cle, dets in evenements_tries:
        res: ResultatEvenement | None = None
        tente = False  # un appel réseau a réellement été fait (§C33)
        if _en_backoff(etat, ev_cle, maintenant):
            resume["reportes_backoff"] += 1
            resume["sans_resultat"] += len(dets)
            continue
        if ev_cle.startswith("pmu:"):
            m = re.match(r"pmu:(\d{8})-R(\d+)C(\d+)$", ev_cle)
            # §C33 : l'arrivée PMU paraît quelques minutes après la
            # course ; appeler avant 20 min gaspille un créneau de
            # politesse de 30 s pour une erreur certaine.
            _debut_ev = _instant(dets[0].debut_evenement)
            if _debut_ev is not None and \
                    (maintenant - _debut_ev).total_seconds() < 1200:
                resume["sans_resultat"] += len(dets)
                continue
            if m and resume["appels_pmu"] < max_appels_pmu:
                jour = datetime.strptime(m.group(1), "%d%m%Y").date()
                resume["appels_pmu"] += 1
                tente = True
                try:
                    r = pmu.collecter_resultat_course(jour, int(m.group(2)),
                                                      int(m.group(3)), ouvrir=ouvrir)
                    res = ResultatEvenement(ev_cle[4:], arrivee=r["arrivee"],
                                            statuts=r.get("statuts"),
                                            source="pmu_arrivee", final=True)
                    if r["definitifs"]:
                        ecrire_releves(r["definitifs"], archive_chemin)
                except CollecteError as e:
                    resume["erreurs"][ev_cle] = str(e)
        else:
            ev_id = ev_cle.split(":", 1)[-1]
            # Scores live : Kambi uniquement (les autres books n'exposent
            # pas de score dans leurs relevés ; repli résolution ci-dessous).
            candidat = scores_archive.get(ev_id) if ev_cle.startswith("kambi:") else None
            if candidat is not None and candidat.final:
                res = candidat
            elif dets[0].evenement_reference and resume["appels"] < max_appels:
                resume["appels"] += 1
                tente = True
                try:
                    res = collecter_resolution_polymarket(
                        dets[0].evenement_reference, ouvrir=ouvrir)
                except CollecteError as e:
                    resume["erreurs"][ev_cle] = str(e)
        if res is None or not res.final:
            if tente:
                _noter_tentative(etat, ev_cle, maintenant, succes=False)
            resume["sans_resultat"] += len(dets)
            continue
        for d in dets:
            r = rattacher(d, res)
            if r is None and res.source == "polymarket_resolution":
                r = _issue_1x2_depuis_vainqueur(d, res, equipes.get(ev_cle))
            if r is not None:
                d.resultat = r
                d.resultat_le = maintenant_iso()
                resume["rattaches"] += 1
                resume["par_source"][res.source] = resume["par_source"].get(res.source, 0) + 1
            else:
                resume["sans_resultat"] += 1
        _noter_tentative(etat, ev_cle, maintenant,
                         succes=all(d.resultat is not None for d in dets))

    _ecrire_etat_resultats(journal_chemin, etat)
    if resume["rattaches"]:
        journal.reecrire({i: d for i, d in indices.items()
                          if d.resultat is not None})
    resume["termine_le"] = maintenant_iso()
    return resume


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Rattachement des résultats au journal")
    ap.add_argument("--journal", default="data/journal.jsonl")
    ap.add_argument("--archive", default="data/releves.jsonl")
    ap.add_argument("--max-appels", type=int, default=25)
    args = ap.parse_args(argv)
    print(json.dumps(passage_resultats(args.journal, args.archive,
                                       max_appels=args.max_appels),
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
