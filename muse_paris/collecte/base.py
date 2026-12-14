"""Format commun des relevés de cotes collectés.

Chaque adaptateur produit des ``Releve`` : une cote observée à un instant,
avec son horodatage de réception et, quand la source le fournit,
l'horodatage du dernier changement côté source. C'est ce format qui
alimente ensuite l'archive de cotes et, après correspondance des marchés,
le journal paper (``muse_paris/journal.py``).

Qualité des données (audit pré-lancement, CRITIQUE.md §C20) : ce qui
entre dans l'archive y reste des semaines et sert aux clôtures et à S2.
L'écriture filtre donc les relevés aberrants (cote non finie ou hors
bornes, horodatages illisibles, sélection vide) en les journalisant
comme rejets plutôt qu'en les laissant contaminer l'archive ou planter
le passage. Les relevés inchangés depuis le passage précédent ne sont
pas réécrits (déduplication par état) : sans cela l'archive grossissait
de ~13 000 lignes par passage, presque toutes identiques.
"""
from __future__ import annotations

import json
import sys
import math
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Bornes de sanité d'une cote décimale. Le haut couvre les rapports
# turf extrêmes et les prix Polymarket extrêmes (prix 0,01 -> cote 100) ;
# au-delà, c'est une erreur de parsing, pas un marché.
COTE_MIN = 1.0
COTE_MAX = 10_000.0


def maintenant_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_iso(brut) -> datetime | None:
    if not brut:
        return None
    try:
        return datetime.fromisoformat(str(brut).replace("Z", "+00:00"))
    except ValueError:
        return None


@dataclass(slots=True)
class Releve:
    """Une cote observée chez une source, à un instant donné."""

    source: str                      # ex. "kambi:svenskaspel", "polymarket", "pmu"
    evenement_id: str
    evenement: str                   # ex. "Martin Landaluce - Rei Sakamoto"
    marche: str                      # ex. "Match Odds", "Total Games", "turf:simple_gagnant"
    selection: str                   # ex. "Martin Landaluce", "Over", "cheval:7"
    cote: float                      # cote décimale (> 1) ou rapport probable turf
    debut_evenement: str | None = None
    ligne: float | None = None       # handicap / total (ex. 23.5)
    statut: str = "OPEN"
    modifie_le: str | None = None    # horodatage source du dernier changement
    releve_le: str = field(default_factory=maintenant_iso)
    extra: dict = field(default_factory=dict)  # champs source utiles (ids, masse…)

    def motif_rejet(self) -> str | None:
        """Motif de rejet de sanité, ou None si le relevé est sain.

        Fonction pure : sert au filtrage avant écriture (rejets
        journalisés) et à ``valider`` (dernier rempart).
        """
        if not isinstance(self.cote, (int, float)) or isinstance(self.cote, bool) \
                or not math.isfinite(self.cote):
            return f"cote non finie : {self.cote!r}"
        if not COTE_MIN < self.cote <= COTE_MAX:
            return f"cote hors bornes ({COTE_MIN}, {COTE_MAX}] : {self.cote}"
        if not self.source or not self.evenement_id:
            return "source ou evenement_id manquant"
        if not (self.evenement or "").strip():
            return "nom d'événement vide"
        if not (self.selection or "").strip():
            return "sélection vide"
        if not (self.marche or "").strip():
            return "marché vide"
        if self.debut_evenement is not None and _parse_iso(self.debut_evenement) is None:
            return f"debut_evenement illisible : {self.debut_evenement!r}"
        if _parse_iso(self.releve_le) is None:
            return f"releve_le illisible : {self.releve_le!r}"
        if self.ligne is not None and (not isinstance(self.ligne, (int, float))
                                       or not math.isfinite(self.ligne)):
            return f"ligne non finie : {self.ligne!r}"
        return None

    def valider(self) -> None:
        motif = self.motif_rejet()
        if motif is not None:
            raise ValueError(motif)


def filtrer_releves(releves: list[Releve]) -> tuple[list[Releve], list[dict]]:
    """Sépare relevés sains et rejets journalisables (motif + relevé)."""
    valides: list[Releve] = []
    rejets: list[dict] = []
    for r in releves:
        motif = r.motif_rejet()
        if motif is None:
            valides.append(r)
        else:
            rejets.append({"motif": motif, "releve": asdict(r)})
    return valides, rejets


def _cle_etat(r: Releve) -> str:
    return "|".join((r.source, r.evenement_id, r.marche, r.selection,
                     "" if r.ligne is None else f"{r.ligne:g}"))


def _valeur_etat(r: Releve) -> list:
    """Ce qui, s'il change, justifie un nouveau relevé dans l'archive.

    La cote et le statut, plus les champs extra qui portent une
    information de mesure : score live (résultats), masse de pool
    (dérive turf). ``modifie_le`` et la liquidité sont exclus : ils
    bougent sans que le prix bouge.
    """
    return [r.cote, r.statut, r.extra.get("score_dom"), r.extra.get("score_ext"),
            r.extra.get("masse_centimes"), r.extra.get("minute")]


def _chemin_etat(chemin: Path) -> Path:
    return chemin.with_suffix(".etat.json")


def _lire_etat(chemin: Path) -> dict:
    try:
        data = json.loads(_chemin_etat(chemin).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _ecrire_etat(chemin: Path, etat: dict) -> None:
    cible = _chemin_etat(chemin)
    tmp = cible.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(json.dumps(etat, ensure_ascii=False))
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(cible)


def ecrire_releves_stats(releves: list[Releve], chemin: str | Path,
                         dedupe: bool = True) -> dict:
    """Écrit les relevés sains et nouveaux dans l'archive JSONL.

    Rend {ecrits, doublons, rejets} : les rejets sont des dicts
    journalisables (motif + relevé), à charge de l'appelant de les
    consigner. Ordre crash-safe : archive appendue et fsyncée AVANT
    l'état de déduplication — un crash entre les deux réécrira quelques
    doublons au passage suivant (inoffensif), jamais l'inverse.
    """
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    valides, rejets = filtrer_releves(releves)
    etat = _lire_etat(chemin) if dedupe else {}
    a_ecrire: list[Releve] = []
    doublons = 0
    for r in valides:
        cle = _cle_etat(r)
        valeur = _valeur_etat(r)
        if dedupe and etat.get(cle) == valeur:
            doublons += 1
            continue
        etat[cle] = valeur
        a_ecrire.append(r)
    if a_ecrire:
        with chemin.open("a", encoding="utf-8") as f:
            for r in a_ecrire:
                f.write(json.dumps(asdict(r), ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        if dedupe:
            _ecrire_etat(chemin, etat)
    return {"ecrits": len(a_ecrire), "doublons": doublons, "rejets": rejets}


def ecrire_releves(releves: list[Releve], chemin: str | Path) -> int:
    """Ajoute des relevés à une archive JSONL. Rend le nombre écrit."""
    return ecrire_releves_stats(releves, chemin)["ecrits"]


_RE_RELEVE_LE = re.compile(rb'"releve_le":\s*"([^"]+)"')
_RE_EVENEMENT_ID = re.compile(rb'"evenement_id":\s*"([^"]+)"')


def lire_releves(chemin: str | Path, fenetre_jours: float | None = None,
                 maintenant: datetime | None = None) -> list[Releve]:
    """Lit une archive de relevés, tolérante aux lignes corrompues.

    Une ligne tronquée (crash en pleine écriture) ou illisible est
    sautée, jamais fatale : l'archive ne doit pas devenir illisible
    pour toujours à cause d'un passage interrompu. Avec
    ``fenetre_jours``, seules les lignes récentes sont parsées (le
    pré-filtrage par ``releve_le`` évite de parser des semaines
    d'archive à chaque passage) ; les clôtures et S2 n'ont besoin que
    de la fenêtre récente.
    """
    chemin = Path(chemin)
    if not chemin.exists():
        return []
    seuil = None
    if fenetre_jours is not None:
        maintenant = maintenant or datetime.now(timezone.utc)
        seuil = (maintenant - timedelta(days=fenetre_jours)).isoformat(timespec="seconds")
    out: list[Releve] = []
    with chemin.open("rb") as f:  # §C32 : flux, pas read_bytes()
        for ligne in f:
            r = _parser_ligne(ligne, seuil)
            if r is not None:
                out.append(r)
    return out


_CHAMPS_RELEVE = set(Releve.__dataclass_fields__)


def _parser_ligne(ligne: bytes, seuil: str | None = None) -> Releve | None:
    if not ligne.strip():
        return None
    if seuil is not None:
        m = _RE_RELEVE_LE.search(ligne)
        if m and m.group(1).decode("utf-8", "replace") < seuil:
            return None
    try:
        data = json.loads(ligne)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    try:
        # §C32 : interner les chaînes très répétées (source, marché,
        # statut, événement) — à 600 000 relevés/jour, les copies
        # dominaient l'empreinte mémoire du cache.
        for champ in ("source", "marche", "statut", "evenement_id",
                      "evenement", "selection", "releve_le",
                      "debut_evenement"):
            if isinstance(data.get(champ), str):
                data[champ] = sys.intern(data[champ])
        return Releve(**{k: v for k, v in data.items() if k in _CHAMPS_RELEVE})
    except (TypeError, ValueError):
        return None


def lire_releves_cibles(chemin: str | Path,
                        evenement_ids: set[str],
                        debuts: dict[str, str] | None = None) -> list[Releve]:
    """Relevés des seuls événements demandés, en flux (§C32).

    Équivalent exact, pour les clôtures et les résultats, à charger
    toute l'archive puis filtrer par événement : les consommateurs
    (capturer_clotures, capturer_clotures_reference,
    resultats_depuis_archive) ne regardent que ces événements-là.

    Avec ``debuts`` (evenement_id -> début ISO), réduction en plus :
    ne garder, par (source, événement, marché, sélection, ligne),
    que le dernier relevé au plus tard au début — c'est exactement
    ce que les captures de clôture sélectionnent — plus le dernier
    relevé porteur d'un score par événement (résultats Kambi).
    Mémoire bornée par les événements en attente, pas par l'archive.
    """
    chemin = Path(chemin)
    if not evenement_ids or not chemin.exists():
        return []
    ids_b = {eid.encode() for eid in evenement_ids}
    if debuts is None:
        out: list[Releve] = []
        with chemin.open("rb") as f:
            for ligne in f:
                m = _RE_EVENEMENT_ID.search(ligne)
                if m is None or m.group(1) not in ids_b:
                    continue
                r = _parser_ligne(ligne)
                if r is not None and r.evenement_id in evenement_ids:
                    out.append(r)
        return out
    derniers: dict[tuple, Releve] = {}
    scores: dict[str, Releve] = {}
    with chemin.open("rb") as f:
        for ligne in f:
            m = _RE_EVENEMENT_ID.search(ligne)
            if m is None or m.group(1) not in ids_b:
                continue
            r = _parser_ligne(ligne)
            if r is None or r.evenement_id not in evenement_ids:
                continue
            debut = debuts.get(r.evenement_id)
            if debut is not None and r.releve_le > debut:
                # après le début : seul un score live peut encore servir
                if r.extra.get("score_dom") is not None:
                    actuel = scores.get(r.evenement_id)
                    if actuel is None or actuel.releve_le < r.releve_le:
                        scores[r.evenement_id] = r
                continue
            cle = (r.source, r.evenement_id, r.marche, r.selection,
                   r.ligne)
            actuel = derniers.get(cle)
            if actuel is None or actuel.releve_le <= r.releve_le:
                derniers[cle] = r
            if r.extra.get("score_dom") is not None:
                actuel_s = scores.get(r.evenement_id)
                if actuel_s is None or actuel_s.releve_le < r.releve_le:
                    scores[r.evenement_id] = r
    out = list(derniers.values())
    vus = {id(r) for r in out}
    out.extend(r for r in scores.values() if id(r) not in vus)
    return out


def _liberer_memoire() -> None:
    """Rend au système les arènes libérées après un gros parsing.

    Sans cela, l'allocateur conserve les blocs des dicts JSON
    transitoires et le RSS reste au pic du chargement (§C32).
    """
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass


def graines_avant(chemin: str | Path, seuil_iso: str,
                  cles: set[tuple]) -> list[Releve]:
    """Dernier relevé de chaque clé avant ``seuil_iso``, en flux (§C32).

    Graine d'état cumulatif pour S2 : avec un cache mémoire de 12 h,
    un prix inchangé depuis plus de 12 h disparaîtrait de la série ;
    ce passage en flux retrouve le vrai dernier relevé, exactement
    comme le calcul sur archive complète (égalité d'horodatage : le
    dernier écrit gagne, comme le tri stable du plein).
    """
    chemin = Path(chemin)
    if not cles or not chemin.exists():
        return []
    graines: dict[tuple, Releve] = {}
    with chemin.open("rb") as f:
        for ligne in f:
            m = _RE_RELEVE_LE.search(ligne)
            if m is None or m.group(1).decode("utf-8", "replace") >= seuil_iso:
                continue
            r = _parser_ligne(ligne)
            if r is None:
                continue
            cle = (r.source, r.evenement_id, r.marche, r.selection,
                   r.ligne)
            if cle not in cles:
                continue
            actuel = graines.get(cle)
            if actuel is None or actuel.releve_le <= r.releve_le:
                graines[cle] = r
    return list(graines.values())


class CacheArchive:
    """Lecture incrémentale de l'archive (§C30).

    L'archive est append-only entre compactages : relire et re-parser
    des centaines de milliers de lignes à chaque passage coûtait
    ~67 s (mesuré 2026-12-13, 780 000 relevés). Le cache ne parse que
    les octets ajoutés depuis la lecture précédente ; un compactage
    (inode ou taille rétrécie) ou toute anomalie force une relecture
    complète. Le cache vit en mémoire du processus lanceur : un
    redémarrage repart d'une lecture complète, sans état disque.
    Seules les lignes complètes (terminées par \n) sont consommées :
    une écriture en cours n'est jamais parsée à moitié.
    """

    def __init__(self) -> None:
        self._inode: int | None = None
        self._offset = 0
        self._releves: list[Releve] = []

    def lire(self, chemin: str | Path, fenetre_jours: float | None = None,
             maintenant: datetime | None = None) -> list[Releve]:
        chemin = Path(chemin)
        if not chemin.exists():
            self._inode, self._offset, self._releves = None, 0, []
            return []
        st = chemin.stat()
        if st.st_ino != self._inode or st.st_size < self._offset:
            self._inode, self._offset, self._releves = st.st_ino, 0, []
        maintenant = maintenant or datetime.now(timezone.utc)
        seuil = None
        if fenetre_jours is not None:
            seuil = (maintenant - timedelta(days=fenetre_jours)).isoformat(
                timespec="seconds")
        if st.st_size > self._offset:
            # §C32 : lecture en flux ligne par ligne (l'ancien
            # f.read() + splitlines() doublait le fichier en RAM et
            # parsait tout avant d'élaguer). Seules les lignes
            # complètes sont consommées ; le seuil écarte les vieux
            # relevés sans les matérialiser.
            with chemin.open("rb") as f:
                f.seek(self._offset)
                for ligne in f:
                    if not ligne.endswith(b"\n"):
                        break  # écriture en cours : ne pas consommer
                    self._offset += len(ligne)
                    r = _parser_ligne(ligne, seuil)
                    if r is not None:
                        self._releves.append(r)
            _liberer_memoire()
        if fenetre_jours is None:
            return list(self._releves)
        # Élagage mémoire : ne garder que la fenêtre (l'archive disque
        # reste la source de vérité, relue si la fenêtre s'élargit).
        self._releves = [r for r in self._releves if r.releve_le >= seuil]
        return list(self._releves)


def compacter_archive(chemin: str | Path, jours: float = 5.0) -> dict:
    """Réécrit l'archive en ne gardant que les ``jours`` derniers jours.

    §C32 : les relevés PMU sont conservés sans limite d'âge — la
    rétention S3 du rapport se calcule sur l'historique complet des
    courses comptées, et ils représentent ~0,1 % du volume. Les
    relevés sportifs de plus de 5 jours ne servent plus à rien
    (clôtures et résultats se rattachent dans les heures qui suivent
    l'événement ; S2 travaille sur 6 h).

    Réécriture atomique (fichier temporaire + renommage) : un crash
    pendant le compactage laisse l'archive d'origine intacte. Les
    lignes illisibles ou sans horodatage sont écartées (elles ne
    servent déjà à rien : les lecteurs les ignorent). Rend
    {avant, apres, octets_avant, octets_apres}.
    """
    chemin = Path(chemin)
    if not chemin.exists():
        return {"avant": 0, "apres": 0, "octets_avant": 0, "octets_apres": 0}
    seuil = (datetime.now(timezone.utc) - timedelta(days=jours)).isoformat(
        timespec="seconds")
    octets_avant = chemin.stat().st_size
    tmp = chemin.with_suffix(".tmp")
    avant = apres = 0
    with chemin.open(encoding="utf-8") as src, \
            tmp.open("w", encoding="utf-8") as dst:
        for ligne in src:
            avant += 1
            try:
                d = json.loads(ligne)
            except json.JSONDecodeError:
                continue
            if (d.get("source") or "").startswith("pmu") or \
                    (d.get("releve_le") or "") >= seuil:
                dst.write(ligne if ligne.endswith("\n") else ligne + "\n")
                apres += 1
    tmp.replace(chemin)
    return {"avant": avant, "apres": apres,
            "octets_avant": octets_avant,
            "octets_apres": chemin.stat().st_size}
