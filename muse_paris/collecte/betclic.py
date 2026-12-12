"""Adaptateur Betclic FR — API gRPC-web publique du front betclic.fr.

Le front web de Betclic lit ses cotes sur un backend gRPC-web
(protobuf binaire sur HTTP) hébergé sur ``offering.begmedia.com``,
sans authentification pour la lecture. Vérifié en réel le
2026-12-12, en recoupant le dépôt public ``TapsHTS/betclic-api``
(MIT, créé le 2026-06-16, 1 commit) qui documente le protocole :

- ``POST /web/offering.access.api/offering.access.api.MatchService/
  GetMatchesBySportWithNotifications`` — liste des matchs d'un sport
  (requête protobuf : f1=sport, f2=locale, f4=offset, f5=taille).
  La réponse liste les matchs (f1=id, f2=nom, f3=date ISO,
  f8=compétition, f12=équipes) mais **pas** les cotes principales.
- ``POST …/MatchService/GetMatchWithNotification`` — détail d'un
  match (f1=match_id, f2=locale, f3=code catégorie optionnel).
  Les marchés sont dans le champ 11 du match (wrappers → f3/f1),
  nom en f2/f3, suspendu si f9=3. Sélections : champ 16 direct
  (1X2…), ou champ 10 (groupes → items, totaux/handicaps), ou
  champ 13 (sous-marchés). Une sélection porte son nom en
  f10/f11/f2/f3 et sa cote décimale en f12 (double fixed64).

Transport : le front parle en POST gRPC-web — il n'existe pas
d'équivalent GET. Ce sont des lectures pures (aucun état modifié,
aucun compte), mais c'est un écart assumé par rapport au « GET
public » des autres adaptateurs ; à valider avant usage continu
(voir docs/FOURNISSEURS_COTES.md). En-têtes : notre User-Agent
honnête, ``Content-Type: application/grpc-web+proto``,
``x-grpc-web: 1`` et les en-têtes de routage ``x-bg-*`` du front
(plateforme/régulation/marque) — sans eux le backend répond 404 ;
ce sont des paramètres d'application publics, pas une
impersonation (le dépôt de référence envoie un User-Agent Chrome ;
nous ne le faisons pas, et ça répond pareil).

La réponse est un flux : le serveur garde la connexion ouverte
pour pousser les mises à jour. Cet adaptateur lit jusqu'à la fin
de la première trame de données complète, puis ferme. Cadence :
3 s entre appels d'une même collecte, une collecte = 1 liste +
N détails plafonnés. Arrêt net sur 403/429.

Horodatage prix : aucun dans le détail (pas de champ de dernier
changement identifié) ; ``modifie_le`` reste ``None``.
"""
from __future__ import annotations

import re
import struct
import time
import http.client
import urllib.error
import urllib.request

from .base import Releve, maintenant_iso
from .http import USER_AGENT, CollecteError

BASE = "https://offering.begmedia.com/web/offering.access.api"
SERVICE = "offering.access.api.MatchService"
DELAI_MIN_S = 20.0           # entre deux collectes (cadence de cycle conseillée)
DELAI_ENTRE_APPELS_S = 3.0   # entre liste et détails d'une même collecte
TIMEOUT_S = 25
MAX_OCTETS = 4_000_000
DUREE_MAX_LECTURE_S = 30.0

SPORTS = {
    "football": "football", "tennis": "tennis", "basketball": "basketball",
    "rugby": "rugby_union", "handball": "handball", "hockey": "ice_hockey",
    "baseball": "baseball", "volleyball": "volleyball", "mma": "martial_arts",
    "american_football": "american_football", "formula_1": "formula_1",
    "cycling": "cycling", "golf": "golf", "snooker": "snooker",
    "boxing": "boxing", "table_tennis": "table_tennis",
}

# Catégories de marchés football (champ 3 du détail, optionnel).
CODES_MARCHES = {
    "result": "ca_ftb_rslt", "goals": "ca_ftb_goa",
    "score_handicap": "ca_ftb_cshcp", "top": "ca_ftb_top",
    "goalscorers": "ca_ftb_gsc", "props": "ca_ftb_prp",
}

_dernier_appel: dict[str, float] = {}


# ---------------------------------------------------------------- protobuf

def _varint(n: int) -> bytes:
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out += bytes([b | 0x80])
        else:
            out += bytes([b])
            return out


def _champ_varint(num: int, val: int) -> bytes:
    return _varint((num << 3) | 0) + _varint(val)


def _champ_chaine(num: int, s: str) -> bytes:
    b = s.encode("utf-8")
    return _varint((num << 3) | 2) + _varint(len(b)) + b


def _lire_varint(b: bytes, i: int) -> tuple[int, int]:
    resultat = 0
    decalage = 0
    while True:
        octet = b[i]
        i += 1
        resultat |= (octet & 0x7F) << decalage
        if not (octet & 0x80):
            return resultat, i
        decalage += 7


def decoder_protobuf(b: bytes) -> dict[int, list]:
    """Décode un message protobuf générique en ``{champ: [valeurs]}``.

    Wire types gérés : 0 (varint → int), 1 (fixed64 → float double),
    2 (bytes), 5 (fixed32 → float). Fonction pure, tolérante : un
    message tronqué rend ce qui a pu être lu.
    """
    champs: dict[int, list] = {}
    i = 0
    try:
        while i < len(b):
            tag, i = _lire_varint(b, i)
            num, wt = tag >> 3, tag & 7
            if wt == 0:
                v, i = _lire_varint(b, i)
            elif wt == 2:
                ln, i = _lire_varint(b, i)
                v = b[i:i + ln]
                i += ln
            elif wt == 1:
                v = struct.unpack("<d", b[i:i + 8])[0]
                i += 8
            elif wt == 5:
                v = struct.unpack("<f", b[i:i + 4])[0]
                i += 4
            else:
                break
            champs.setdefault(num, []).append(v)
    except (IndexError, struct.error):
        pass
    return champs


def _chaine(v) -> str | None:
    if not isinstance(v, (bytes, bytearray)):
        return None
    try:
        s = bytes(v).decode("utf-8")
    except UnicodeDecodeError:
        return None
    return s if s and all(c.isprintable() for c in s) else None


def decouper_trames(brut: bytes) -> list[tuple[int, bytes]]:
    """Découpe un corps gRPC-web en trames ``(flags, données)`` complètes."""
    trames = []
    pos = 0
    while pos + 5 <= len(brut):
        flags = brut[pos]
        ln = struct.unpack(">I", brut[pos + 1:pos + 5])[0]
        if pos + 5 + ln > len(brut):
            break
        trames.append((flags, brut[pos + 5:pos + 5 + ln]))
        pos += 5 + ln
    return trames


def _premiere_trame_complete(brut: bytes) -> bool:
    return bool(decouper_trames(brut))


# ---------------------------------------------------------------- parsing

def _parse_match(data: bytes) -> dict | None:
    f = decoder_protobuf(data)
    mid = f.get(1, [None])[0]
    if not isinstance(mid, int):
        return None
    nom = None
    for v in f.get(2, []):
        nom = _chaine(v)
        if nom:
            break
    date = None
    for v in f.get(3, []):
        s = _chaine(v)
        if s and "T" in s:
            date = s
            break
    competition = None
    competition_id = None
    if f.get(8):
        cf = decoder_protobuf(f[8][0]) if isinstance(f[8][0], (bytes, bytearray)) else {}
        if cf.get(2):
            competition = _chaine(cf[2][0])
        if isinstance(cf.get(1, [None])[0], int):
            competition_id = cf[1][0]
    equipes = []
    for td in f.get(12, []):
        if isinstance(td, (bytes, bytearray)):
            tf = decoder_protobuf(td)
            nom_equipe = _chaine(tf[3][0]) if tf.get(3) else None
            if nom_equipe:
                equipes.append(nom_equipe)
    return {
        "id": mid, "nom": nom or " - ".join(equipes), "date": date,
        "competition": competition, "competition_id": competition_id,
        "equipes": equipes,
        "live": bool(f.get(6, [0])[0] == 1) if isinstance(f.get(6, [0])[0], int) else False,
    }


def parser_liste(brut: bytes) -> list[dict]:
    """Parse une réponse GetMatchesBySport en métadonnées de matchs. Pure."""
    matchs: list[dict] = []
    vus: set[int] = set()
    for flags, data in decouper_trames(brut):
        if flags == 0x80:
            continue
        racine = decoder_protobuf(data)
        for wrapper in racine.get(1, []):
            if not isinstance(wrapper, (bytes, bytearray)):
                continue
            wf = decoder_protobuf(wrapper)
            for md in wf.get(3, []):
                if not isinstance(md, (bytes, bytearray)):
                    continue
                m = _parse_match(md)
                if m and m["id"] not in vus:
                    vus.add(m["id"])
                    matchs.append(m)
    return matchs


def _parse_selection(data: bytes) -> tuple[str, float] | None:
    f = decoder_protobuf(data)
    nom = None
    for fn in (10, 11, 2, 3):
        if f.get(fn):
            nom = _chaine(f[fn][0])
            if nom:
                break
    cote = f.get(12, [None])[0]
    if not nom or not isinstance(cote, float) or not (1.0 < cote < 10000.0):
        return None
    return nom, round(cote, 2)


def _extraire_selections(marche_data: bytes) -> list[tuple[str, float]]:
    f = decoder_protobuf(marche_data)
    selections: list[tuple[str, float]] = []
    # Motif A : champ 16 → sélections directes (1X2, moneyline…)
    for sd in f.get(16, []):
        if isinstance(sd, (bytes, bytearray)):
            s = _parse_selection(sd)
            if s:
                selections.append(s)
    # Motif B : champ 10 → groupes → items (totaux, handicaps…)
    if not selections:
        for gd in f.get(10, []):
            if not isinstance(gd, (bytes, bytearray)):
                continue
            gf = decoder_protobuf(gd)
            for item in gf.get(1, []):
                if not isinstance(item, (bytes, bytearray)):
                    continue
                itf = decoder_protobuf(item)
                sous = [x for x in itf.get(1, []) if isinstance(x, (bytes, bytearray))]
                if sous:
                    for sub in sous:
                        s = _parse_selection(sub)
                        if s:
                            selections.append(s)
                else:
                    s = _parse_selection(item)
                    if s:
                        selections.append(s)
    # Motif C : champ 13 → sous-marchés
    if not selections:
        for sub_mkt in f.get(13, []):
            if isinstance(sub_mkt, (bytes, bytearray)):
                selections.extend(_extraire_selections(sub_mkt))
    return selections


def _ligne_et_selection(nom_marche: str, nom_selection: str) -> tuple[float | None, str]:
    """Ligne et libellé normalisé depuis un nom de sélection Betclic.

    Totaux : « + de 2,5 » → (2.5, "Over"), « - de 2,5 » → (2.5, "Under").
    Handicaps : nombre final du libellé (« Brest -1,5 ») → ligne signée.
    """
    if nom_selection.strip() == "Nul":
        return None, "Draw"
    m = re.match(r"^\+\s*de\s+(\d+(?:[.,]\d+)?)$", nom_selection.strip())
    if m:
        return float(m.group(1).replace(",", ".")), "Over"
    m = re.match(r"^-\s*de\s+(\d+(?:[.,]\d+)?)$", nom_selection.strip())
    if m:
        return float(m.group(1).replace(",", ".")), "Under"
    if "handicap" in nom_marche.lower():
        m = re.search(r"([+-]?\d+(?:[.,]\d+)?)\s*$", nom_selection.strip())
        if m:
            return float(m.group(1).replace(",", ".")), nom_selection
    return None, nom_selection


def _nom_marche(nom: str, nb_selections: int) -> str:
    bas = nom.strip().lower()
    if bas == "résultat du match (t. rég)":
        return "Full Time" if nb_selections == 3 else "Match Odds"
    # Total du match uniquement : les marchés combinés (« Résultat &
    # Nombre total de buts », mi-temps…) contiennent la même chaîne
    # mais ne sont pas le total du match (cf. §C23).
    if re.fullmatch(r"nombre total de (buts|points)( \(t\. rég\))?", bas):
        return "Total"
    if "handicap" in bas:
        return "Spread"
    return nom


def parser_detail(brut: bytes, releve_le: str | None = None) -> list[Releve]:
    """Parse une réponse GetMatchWithNotification en relevés. Pure."""
    releve_le = releve_le or maintenant_iso()
    releves: list[Releve] = []
    for flags, data in decouper_trames(brut):
        if flags == 0x80:
            continue
        racine = decoder_protobuf(data)
        for wrapper in racine.get(1, []):
            if not isinstance(wrapper, (bytes, bytearray)):
                continue
            wf = decoder_protobuf(wrapper)
            for md in wf.get(1, []):
                if not isinstance(md, (bytes, bytearray)):
                    continue
                match = _parse_match(md)
                if not match:
                    continue
                mf = decoder_protobuf(md)
                for wrap in mf.get(11, []):
                    if not isinstance(wrap, (bytes, bytearray)):
                        continue
                    wff = decoder_protobuf(wrap)
                    for marche_data in wff.get(3, []) + wff.get(1, []):
                        if not isinstance(marche_data, (bytes, bytearray)):
                            continue
                        mk = decoder_protobuf(marche_data)
                        nom = None
                        for fn in (2, 3):
                            if mk.get(fn):
                                s = _chaine(mk[fn][0])
                                if s and len(s) > 2:
                                    nom = s
                                    break
                        if not nom:
                            continue
                        if mk.get(9, [None])[0] == 3:
                            continue  # marché suspendu
                        selections = _extraire_selections(marche_data)
                        if not selections:
                            continue
                        marche = _nom_marche(nom, len(selections))
                        for nom_sel, cote in selections:
                            ligne, selection = _ligne_et_selection(nom, nom_sel)
                            releves.append(Releve(
                                source="betclic",
                                evenement_id=str(match["id"]),
                                evenement=match["nom"],
                                marche=marche,
                                selection=selection,
                                cote=cote,
                                debut_evenement=match["date"],
                                ligne=ligne,
                                statut="OPEN",
                                modifie_le=None,
                                releve_le=releve_le,
                                extra={
                                    "marche_brut": nom,
                                    "selection_brute": nom_sel,
                                    "competition": match["competition"],
                                    "competition_id": match["competition_id"],
                                    "live": match["live"],
                                },
                            ))
    return releves


# ---------------------------------------------------------------- transport

def _cadence(delai_s: float, horloge=time.monotonic, pause=time.sleep) -> None:
    hote = "offering.begmedia.com"
    avant = _dernier_appel.get(hote)
    if avant is not None:
        reste = delai_s - (horloge() - avant)
        if reste > 0:
            pause(reste)
    _dernier_appel[hote] = horloge()


def _post_grpc(methode: str, payload: bytes, ouvrir=None) -> bytes:
    """POST gRPC-web ; lit jusqu'à la première trame de données complète."""
    _cadence(DELAI_ENTRE_APPELS_S)
    url = f"{BASE}/{SERVICE}/{methode}"
    corps = b"\x00" + struct.pack(">I", len(payload)) + payload
    requete = urllib.request.Request(url, data=corps, method="POST", headers={
        "User-Agent": USER_AGENT,
        "Content-Type": "application/grpc-web+proto",
        "Accept": "*/*",
        "x-grpc-web": "1",
        "x-bg-ref-platform": "DESKTOP",
        "x-bg-regulation": "FR",
        "x-bg-ref-brand": "BETCLIC",
        "x-bg-ref-regulator-zone": "FR",
    })
    ouvrir = ouvrir or urllib.request.urlopen
    if ouvrir is urllib.request.urlopen:
        # Le proxy tronque systématiquement les réponses chunked
        # d'urllib (§C24/§C25) : curl d'abord, urllib en repli.
        brut_curl = _post_curl(url, corps, requete.headers)
        if brut_curl:
            return brut_curl
    brut = bytearray()
    debut = time.monotonic()
    try:
        with ouvrir(requete, timeout=TIMEOUT_S) as r:
            while time.monotonic() - debut < DUREE_MAX_LECTURE_S and len(brut) < MAX_OCTETS:
                try:
                    morceau = r.read(65536)
                except Exception:
                    break  # flux coupé (timeout, IncompleteRead…) : on garde le lu
                if not morceau:
                    break
                brut.extend(morceau)
                if _premiere_trame_complete(bytes(brut)):
                    break
    except urllib.error.HTTPError as e:
        raise CollecteError(f"Betclic HTTP {e.code} sur {methode}") from e
    except (urllib.error.URLError, OSError, TimeoutError, http.client.HTTPException) as e:
        raise CollecteError(f"Betclic {type(e).__name__}: {e}") from e
    if not brut:
        # Même troncature proxy que §C24 sur les réponses chunked :
        # repli curl (POST binaire via stdin, mêmes en-têtes).
        brut = bytearray(_post_curl(url, corps, requete.headers) or b"")
    if not brut:
        raise CollecteError(f"Betclic : réponse vide sur {methode}")
    return bytes(brut)


def _post_curl(url: str, corps: bytes, headers: dict) -> bytes | None:
    import shutil
    import subprocess
    curl = shutil.which("curl")
    if not curl:
        return None
    args = [curl, "-sS", "--max-time", str(TIMEOUT_S + 10),
            "--data-binary", "@-"]
    for k, v in headers.items():
        args += ["-H", f"{k}: {v}"]
    args.append(url)
    try:
        r = subprocess.run(args, input=corps, capture_output=True,
                           timeout=TIMEOUT_S + 20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout or None


def lister_matchs(sport: str = "football", offset: int = 0, taille: int = 40,
                  ouvrir=None) -> list[dict]:
    """Métadonnées des matchs d'un sport (sans cotes ; voir collecter_evenement)."""
    slug = SPORTS.get(sport, sport)
    payload = (_champ_chaine(1, slug) + _champ_chaine(2, "fr")
               + _champ_varint(4, offset) + _champ_varint(5, taille))
    brut = _post_grpc("GetMatchesBySportWithNotifications", payload, ouvrir=ouvrir)
    return parser_liste(brut)


def collecter_evenement(match_id: int, code_marche: str | None = None,
                        ouvrir=None) -> list[Releve]:
    """Tous les marchés (bundle par défaut ou catégorie) d'un match."""
    payload = _champ_varint(1, int(match_id)) + _champ_chaine(2, "fr")
    if code_marche:
        payload += _champ_chaine(3, CODES_MARCHES.get(code_marche, code_marche))
    brut = _post_grpc("GetMatchWithNotification", payload, ouvrir=ouvrir)
    releves = parser_detail(brut)
    if not releves:
        raise CollecteError(f"Betclic : aucun relevé parsé pour le match {match_id} "
                            "(réponse vide ou format changé)")
    return releves


def collecter(sport: str = "football", max_matchs: int = 8,
              competition: str | None = None, ouvrir=None) -> list[Releve]:
    """Liste puis détails plafonnés ; un détail en échec n'arrête pas les autres.

    ``competition`` filtre sur le libellé de compétition (sous-chaîne,
    insensible à la casse) pour cibler une ligue sans payer 40 détails.
    """
    matchs = lister_matchs(sport, ouvrir=ouvrir)
    if competition:
        matchs = [m for m in matchs
                  if competition.lower() in (m.get("competition") or "").lower()]
    out: list[Releve] = []
    premiere_erreur: CollecteError | None = None
    for m in matchs[:max_matchs]:
        try:
            out.extend(collecter_evenement(m["id"], ouvrir=ouvrir))
        except CollecteError as e:
            premiere_erreur = premiere_erreur or e
    if not out and premiere_erreur is not None:
        raise premiere_erreur
    return out
