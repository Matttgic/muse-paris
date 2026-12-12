"""Adaptateur PMU turf — endpoints publics turfinfo, sans clé.

Le site PMU lit son programme et ses rapports sur l'API JSON publique
``online.turfinfo.api.pmu.fr/rest/client/61`` (GET sans compte ni clé,
vérifié le 2026-12-12). C'est la source de S3 : rapports probables et
enjeux par cheval avant le départ, rapports définitifs après.

Cadence respectueuse (voir docs/COLLECTE.md) : programme 1×/heure max ;
``participants``/``citations`` seulement dans la fenêtre T-35 → départ,
toutes les 30–60 s, et seulement sur les courses suivies. Arrêt net sur
403/429 : on ne contourne pas.

Champs clés (détail dans docs/FOURNISSEURS_COTES.md) :
- ``dernierRapportDirect.rapport`` : rapport probable Simple Gagnant (pool PDV).
- ``citations`` : enjeux par cheval (centimes) et ``ratio`` (% de la masse) ;
  la masse du pool = somme des enjeux.
- ``rapports-definitifs`` : dividendes en centimes (``dividendePourUnEuro``).
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from .base import Releve, maintenant_iso
from .http import CollecteError, get_json

BASE = "https://online.turfinfo.api.pmu.fr/rest/client/61"
DELAI_MIN_S = 30.0


def _date_pmu(jour: date | None = None) -> str:
    return (jour or date.today()).strftime("%d%m%Y")


def _epoch_iso(ms) -> str | None:
    if not isinstance(ms, (int, float)):
        return None
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).isoformat(timespec="seconds")


def url_programme(jour: date | None = None) -> str:
    return f"{BASE}/programme/{_date_pmu(jour)}"


def url_course(jour: date | None, reunion: int, course: int, suffixe: str = "") -> str:
    return f"{BASE}/programme/{_date_pmu(jour)}/R{reunion}/C{course}{suffixe}"


def parser_programme(payload: dict) -> list[dict]:
    """Liste des courses du jour : [{reunion, course, libelle, depart, partants}]."""
    courses = []
    programme = (payload or {}).get("programme") or {}
    for reunion in programme.get("reunions") or []:
        for c in reunion.get("courses") or []:
            courses.append({
                "reunion": c.get("numReunion") or reunion.get("numOfficiel"),
                "course": c.get("numOrdre"),
                "libelle": c.get("libelle") or "",
                "depart": _epoch_iso(c.get("heureDepart")),
                "partants": c.get("nombreDeclaresPartants"),
                "statut": c.get("statut"),
                "rapports_definitifs": bool(c.get("rapportsDefinitifsDisponibles")),
            })
    return courses


def parser_participants(payload: dict, jour: date | None, reunion: int, course: int,
                        libelle: str = "", depart: str | None = None,
                        releve_le: str | None = None) -> list[Releve]:
    """Rapports probables Simple Gagnant (pool PDV) par cheval partant."""
    releve_le = releve_le or maintenant_iso()
    releves = []
    for p in (payload or {}).get("participants") or []:
        if p.get("statut") not in (None, "PARTANT"):
            continue
        direct = p.get("dernierRapportDirect") or {}
        rapport = direct.get("rapport")
        if not isinstance(rapport, (int, float)) or rapport <= 1.0:
            continue
        reference = p.get("dernierRapportReference") or {}
        releves.append(Releve(
            source="pmu",
            evenement_id=f"{_date_pmu(jour)}-R{reunion}C{course}",
            evenement=libelle or f"R{reunion}C{course}",
            marche="turf:simple_gagnant",
            selection=f"cheval:{p.get('numPmu')}",
            cote=float(rapport),
            debut_evenement=depart,
            statut="OPEN",
            modifie_le=_epoch_iso(direct.get("dateRapport")),
            releve_le=releve_le,
            extra={"nom": p.get("nom"), "rapport_reference": reference.get("rapport"),
                   "reference_le": _epoch_iso(reference.get("dateRapport")),
                   "favori": direct.get("favoris"), "pool": "PDV"},
        ))
    return releves


def parser_citations(payload: dict, jour: date | None, reunion: int, course: int,
                     libelle: str = "", depart: str | None = None,
                     releve_le: str | None = None) -> list[Releve]:
    """Enjeux par cheval -> rapport probable reconstruit (masse/enjeu).

    Le rapport probable publié par le PMU intègre le prélèvement ; ici on
    journalise le rapport brut masse/enjeu et la part de masse (``ratio``),
    le taux de redistribution étant estimé ex post (voir docs/COLLECTE.md).
    ``cote`` = rapport brut (borne haute du rapport net).
    """
    releve_le = releve_le or maintenant_iso()
    releves = []
    for bloc in (payload or {}).get("listeCitations") or []:
        type_pari = bloc.get("typePari") or "SIMPLE_GAGNANT"
        lignes = []
        for p in bloc.get("participants") or []:
            citations = p.get("citations") or []
            if not citations:
                continue
            enjeu = citations[0].get("enjeu")
            if isinstance(enjeu, (int, float)) and enjeu > 0:
                lignes.append((p.get("numero") or p.get("numPmu"), enjeu,
                               citations[0].get("ratio")))
        masse = sum(e for _, e, _ in lignes)
        if masse <= 0:
            continue
        for numero, enjeu, ratio in lignes:
            releves.append(Releve(
                source="pmu",
                evenement_id=f"{_date_pmu(jour)}-R{reunion}C{course}",
                evenement=libelle or f"R{reunion}C{course}",
                marche=f"turf:{type_pari.lower()}",
                selection=f"cheval:{numero}",
                cote=round(masse / enjeu, 4),
                debut_evenement=depart,
                statut="OPEN",
                modifie_le=_epoch_iso(bloc.get("updatetime")),
                releve_le=releve_le,
                extra={"enjeu_centimes": enjeu, "masse_centimes": masse,
                       "ratio_pct": ratio, "rapport": "brut_avant_prelevement"},
            ))
    return releves


def parser_rapports_definitifs(payload, jour: date | None, reunion: int, course: int,
                               libelle: str = "", releve_le: str | None = None) -> list[Releve]:
    """Rapports définitifs : dividendes pour 1 € par combinaison gagnante."""
    releve_le = releve_le or maintenant_iso()
    releves = []
    blocs = payload if isinstance(payload, list) else (payload or {}).get("rapports") or []
    for bloc in blocs:
        type_pari = bloc.get("typePari") or ""
        for r in bloc.get("rapports") or []:
            div = r.get("dividendePourUnEuro")
            if not isinstance(div, (int, float)) or div <= 0:
                continue
            releves.append(Releve(
                source="pmu",
                evenement_id=f"{_date_pmu(jour)}-R{reunion}C{course}",
                evenement=libelle or f"R{reunion}C{course}",
                marche=f"turf:{type_pari.lower()}:definitif",
                selection=str(r.get("combinaison") or r.get("libelle") or ""),
                cote=div / 100.0,
                statut="DEFINITIF",
                releve_le=releve_le,
                extra={"libelle": r.get("libelle"),
                       "nombre_gagnants": r.get("nombreGagnants")},
            ))
    return releves


def collecter_prochaine(jour: date | None = None, ouvrir=None,
                        maintenant: datetime | None = None) -> list[Releve]:
    """Rapports probables de la prochaine course non partie (participants
    + citations). C'est la collecte utile pour S3 : des instantanés
    avant départ, pas une course déjà courue."""
    maintenant = maintenant or datetime.now(timezone.utc)
    programme = get_json(url_programme(jour), delai_min_s=DELAI_MIN_S, ouvrir=ouvrir)
    courses = parser_programme(programme)
    futures = [c for c in courses if c["depart"] and
               datetime.fromisoformat(c["depart"]) > maintenant]
    if not futures:
        raise CollecteError("PMU : aucune course à venir aujourd'hui")
    cible = min(futures, key=lambda c: c["depart"])
    rels: list[Releve] = []
    for suffixe, parseur in (("/participants", parser_participants),
                             ("/citations", parser_citations)):
        payload = get_json(url_course(jour, cible["reunion"], cible["course"], suffixe),
                           delai_min_s=DELAI_MIN_S, ouvrir=ouvrir)
        if isinstance(payload, dict):
            rels += parseur(payload, jour, cible["reunion"], cible["course"],
                            libelle=cible["libelle"], depart=cible["depart"])
    if not rels:
        raise CollecteError("PMU : aucun rapport probable pour la prochaine course")
    return rels


def collecter(jour: date | None = None, reunion: int = 1, course: int = 1,
              ouvrir=None) -> list[Releve]:
    """Relevé ponctuel : rapports probables SG d'une course (participants)."""
    programme = get_json(url_programme(jour), delai_min_s=DELAI_MIN_S, ouvrir=ouvrir)
    courses = parser_programme(programme)
    cible = next((c for c in courses if c["reunion"] == reunion and c["course"] == course), None)
    payload = get_json(url_course(jour, reunion, course, "/participants"),
                       delai_min_s=DELAI_MIN_S, ouvrir=ouvrir)
    if not isinstance(payload, dict):
        raise CollecteError("réponse PMU inattendue (pas un objet JSON)")
    return parser_participants(payload, jour, reunion, course,
                               libelle=(cible or {}).get("libelle", ""),
                               depart=(cible or {}).get("depart"))
