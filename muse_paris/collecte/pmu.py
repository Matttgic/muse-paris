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
                "discipline": c.get("discipline"),
                "pays": (reunion.get("pays") or {}).get("code"),
                "hippodrome": (reunion.get("hippodrome") or {}).get("libelleCourt"),
            })
    return courses


def extraire_participants(payload: dict) -> list[dict]:
    """Features pré-course par cheval partant (pour le modèle turf S3).

    Champs réellement exposés par l'API (vérifié le 2026-12-12 sur
    Vincennes R1 et une réunion étrangère) : musique, âge, sexe,
    nombreCourses/Victoires/Places, gainsParticipant (centimes),
    œillères, déferré, driver/entraîneur + driverChange, placeCorde
    (galop), handicapPoids, indicateurInedit. Absents : terrain,
    état de piste, poids porté galop détaillé, historique course par
    course — le modèle fait avec (voir modele_turf.py).
    """
    out = []
    for p in (payload or {}).get("participants") or []:
        if p.get("statut") not in (None, "PARTANT"):
            continue
        gains = p.get("gainsParticipant") or {}
        direct = p.get("dernierRapportDirect") or {}
        out.append({
            "num": p.get("numPmu"),
            "nom": p.get("nom"),
            "age": p.get("age"),
            "sexe": p.get("sexe"),
            "musique": p.get("musique"),
            "courses": p.get("nombreCourses"),
            "victoires": p.get("nombreVictoires"),
            "places": p.get("nombrePlaces"),
            "places2": p.get("nombrePlacesSecond"),
            "places3": p.get("nombrePlacesTroisieme"),
            "gains_carriere": gains.get("gainsCarriere"),
            "gains_annee": gains.get("gainsAnneeEnCours"),
            "gains_annee_prec": gains.get("gainsAnneePrecedente"),
            "oeilleres": p.get("oeilleres"),
            "deferre": p.get("deferre"),
            "driver": p.get("driver"),
            "driver_change": bool(p.get("driverChange")),
            "entraineur": p.get("entraineur"),
            "place_corde": p.get("placeCorde"),
            "handicap_poids": p.get("handicapPoids"),
            "handicap_distance": p.get("handicapDistance"),
            "inedit": bool(p.get("indicateurInedit")),
            "rapport": direct.get("rapport"),
            "rapport_le": _epoch_iso(direct.get("dateRapport")),
        })
    return out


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


def parser_arrivee(payload: dict) -> dict[int, int]:
    """Ordre d'arrivée officiel {numPmu: place} depuis un payload participants
    d'une course terminée (``ordreArrivee``, vérifié le 2026-12-12)."""
    out: dict[int, int] = {}
    for p in (payload or {}).get("participants") or []:
        place = p.get("ordreArrivee")
        if isinstance(place, int) and place > 0 and p.get("numPmu") is not None:
            out[int(p["numPmu"])] = place
    return out


def collecter_prochaine_detaille(jour: date | None = None, ouvrir=None,
                                 maintenant: datetime | None = None) -> dict:
    """Prochaine course non partie : relevés + features + méta.

    Rend {"releves": [...], "participants": [features...],
    "course": {...}, "evenement_id": "..."}. Un seul appel
    ``participants`` sert aux relevés ET aux features du modèle S3
    (pas de double requête).
    """
    maintenant = maintenant or datetime.now(timezone.utc)
    programme = get_json(url_programme(jour), delai_min_s=DELAI_MIN_S, ouvrir=ouvrir)
    courses = parser_programme(programme)
    futures = [c for c in courses if c["depart"] and
               datetime.fromisoformat(c["depart"]) > maintenant]
    if not futures:
        # Nuit / journée terminée : état normal, pas une panne de
        # source. Le cycle le journalise comme « sans activité » pour
        # ne pas déclencher de fausses alertes de santé.
        return {"releves": [], "participants": [], "course": None,
                "evenement_id": None, "sans_course": True}
    cible = min(futures, key=lambda c: c["depart"])
    rels: list[Releve] = []
    participants: list[dict] = []
    illisibles = 0
    payload = None
    try:
        payload = get_json(url_course(jour, cible["reunion"], cible["course"], "/participants"),
                           delai_min_s=DELAI_MIN_S, ouvrir=ouvrir)
    except CollecteError as e:
        if "JSON illisible" not in str(e):
            raise
        illisibles += 1   # corps vide : pools pas encore ouverts
    if isinstance(payload, dict):
        rels += parser_participants(payload, jour, cible["reunion"], cible["course"],
                                    libelle=cible["libelle"], depart=cible["depart"])
        participants = extraire_participants(payload)
    payload_c = None
    try:
        payload_c = get_json(url_course(jour, cible["reunion"], cible["course"], "/citations"),
                             delai_min_s=DELAI_MIN_S, ouvrir=ouvrir)
    except CollecteError as e:
        if "JSON illisible" not in str(e):
            raise
        illisibles += 1
    if isinstance(payload_c, dict):
        rels += parser_citations(payload_c, jour, cible["reunion"], cible["course"],
                                 libelle=cible["libelle"], depart=cible["depart"])
    if illisibles == 2:
        raise CollecteError("PMU : participants et citations illisibles "
                            "pour la prochaine course (format changé ?)")
    if not rels:
        # Course à venir mais pools pas encore ouverts : normal.
        return {"releves": [], "participants": participants, "course": cible,
                "evenement_id": f"{_date_pmu(jour)}-R{cible['reunion']}C{cible['course']}",
                "sans_course": True}
    return {"releves": rels, "participants": participants, "course": cible,
            "evenement_id": f"{_date_pmu(jour)}-R{cible['reunion']}C{cible['course']}"}


def collecter_prochaine(jour: date | None = None, ouvrir=None,
                        maintenant: datetime | None = None) -> list[Releve]:
    """Rapports probables de la prochaine course non partie (participants
    + citations). C'est la collecte utile pour S3 : des instantanés
    avant départ, pas une course déjà courue."""
    return collecter_prochaine_detaille(jour, ouvrir=ouvrir,
                                        maintenant=maintenant)["releves"]


def collecter_resultat_course(jour: date | None, reunion: int, course: int,
                              ouvrir=None) -> dict:
    """Résultat officiel d'une course : arrivée + rapports définitifs.

    Rend {"arrivee": {num: place}, "definitifs": [Releve...]}.
    Lève CollecteError si l'arrivée n'est pas encore publiée.
    """
    # §C33 : lectures post-course (arrivée + rapports définitifs) —
    # aucune sensibilité « cotes live », espacement 10 s au lieu de
    # 30 s. La cadence de collecte (participants/citations en
    # fenêtre T-35) reste à DELAI_MIN_S.
    payload = get_json(url_course(jour, reunion, course, "/participants"),
                       delai_min_s=10.0, ouvrir=ouvrir)
    arrivee = parser_arrivee(payload) if isinstance(payload, dict) else {}
    if not arrivee:
        raise CollecteError("PMU : arrivée non publiée pour cette course")
    # §C33 : statut par cheval — un PARTANT sans ordreArrivee a couru
    # sans finir (perdu), un NON_PARTANT est remboursé. Sans cette
    # distinction, les détections des chevaux absents de l'arrivée
    # restaient en attente pour toujours.
    statuts = {}
    for part in (payload or {}).get("participants") or []:
        if part.get("numPmu") is not None:
            statuts[int(part["numPmu"])] = part.get("statut") or ""
    definitifs: list[Releve] = []
    try:
        payload_r = get_json(url_course(jour, reunion, course, "/rapports-definitifs"),
                             delai_min_s=10.0, ouvrir=ouvrir)
        definitifs = parser_rapports_definitifs(payload_r, jour, reunion, course)
    except CollecteError:
        pass        # l'arrivée suffit pour gagne/perdu ; le dividende est un bonus
    return {"arrivee": arrivee, "definitifs": definitifs, "statuts": statuts}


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
