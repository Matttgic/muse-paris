"""Correspondance des événements entre sources (Kambi/PMU ↔ Polymarket).

Un même match n'a pas le même nom selon la source : « PSG - Paris FC »
côté Kambi, « Paris Saint-Germain FC vs. Paris FC » côté Polymarket ;
« Manchester City - Chelsea » vs « Manchester City FC vs. Chelsea FC ».
Sans appariement fiable, comparer une cote PMU à une probabilité
Polymarket n'a aucun sens — et une erreur d'appariement fabrique de
fausses « values » (d'où le plafond EV de S1).

Méthode (fonctions pures, testables) :
1. Normalisation des noms d'équipes : accents, casse, ponctuation,
   suffixes de forme juridique (FC, CF, SC…), alias connus (PSG…).
2. Extraction des deux équipes depuis le nom d'événement (« A - B »,
   « A vs. B », préfixes de tournoi et suffixes « - More Markets »
   retirés).
3. Score d'équipe : égalité normalisée, inclusion de jetons, puis
   similarité de séquence (difflib). Score d'événement = moyenne des
   deux équipes, dans les deux ordres (domicile/extérieur peut différer).
4. Contrainte temporelle : débuts à ±30 min (pour Polymarket, l'heure
   du match est la fin du marché `extra["fin"]`, pas la date de création
   du marché portée par `debut_evenement`).
5. Appariement glouton par confiance décroissante, sans réutilisation.
   Seuil de confiance 0,75 : en dessous, on préfère ne pas apparier
   plutôt que d'apparier faux.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from difflib import SequenceMatcher

from .collecte.base import Releve

# Formes juridiques / suffixes sans valeur distinctive.
_MOTS_VIDES = {
    "fc", "cf", "sc", "ac", "as", "us", "rc", "cd", "sd", "ca", "ec",
    "fk", "sk", "if", "bk", "afc", "cfc", "the", "de", "du", "la", "le",
    "club", "football", "futbol", "calcio",
    # Basket : mots génériques présents d'un côté seulement
    "basket", "basketball", "basquet", "baloncesto", "pallacanestro",
    "bc", "cb", "kk",
}

# Alias : forme normalisée courte -> forme canonique.
ALIAS = {
    "psg": "paris saint germain",
    "paris sg": "paris saint germain",
    "om": "marseille",
    "ol": "lyon",
    "man city": "manchester city",
    "man utd": "manchester united",
    "man united": "manchester united",
    "spurs": "tottenham",
    "tottenham hotspur": "tottenham",
    "atleti": "atletico madrid",
    "atletico": "atletico madrid",
    "barca": "barcelona",
    "inter": "internazionale",
    "inter milan": "internazionale",
    "milan": "milan",
    "bayern": "bayern munich",
    "dortmund": "borussia dortmund",
    "bvb": "borussia dortmund",
    "gladbach": "borussia monchengladbach",
    "wolves": "wolverhampton",
    "wolverhampton wanderers": "wolverhampton",
    "newcastle": "newcastle united",
    "west ham": "west ham united",
    "leeds": "leeds united",
    "brighton": "brighton hove albion",
    "psv": "psv eindhoven",
    "ajax": "ajax amsterdam",
    "porto": "porto",
    "benfica": "benfica",
    "sporting": "sporting cp",
    "celtic": "celtic",
    "rangers": "rangers",
    "lafc": "los angeles",
    "la galaxy": "los angeles galaxy",
    "nycfc": "new york city",
    "ny red bulls": "new york red bulls",
    "red bulls": "new york red bulls",
}


def normaliser_nom(nom: str) -> str:
    """Nom d'équipe normalisé : sans accents/casse/ponctuation, alias résolus."""
    s = unicodedata.normalize("NFKD", nom or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower().replace("&", " and ")
    s = re.sub(r"\((?:w|women|f)\)", " women ", s)       # (W) = féminin
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    jetons = [j for j in s.split() if j not in _MOTS_VIDES]
    s = " ".join(jetons)
    return ALIAS.get(s, s)


def extraire_equipes(nom_evenement: str) -> tuple[str, str] | None:
    """(équipe A, équipe B) depuis un nom d'événement, ou None si illisible.

    Gère « A - B » (Kambi), « A vs. B » / « A vs B » (Polymarket),
    préfixes de tournoi (« Dota 2: A vs B », « EPL: … ») et suffixes
    (« - More Markets », « (BO3) - DreamLeague… »).
    """
    s = (nom_evenement or "").strip()
    s = re.sub(r"\s*-\s*More Markets\s*$", "", s, flags=re.I)
    s = re.sub(r"\s*\((?:BO\d|Best of \d)\)\s*(-.*)?$", "", s, flags=re.I)
    if ":" in s:                                    # préfixe tournoi/sport
        avant, _, apres = s.partition(":")
        if " vs" in apres.lower() or " - " in apres:
            s = apres.strip()
    m = re.split(r"\s+vs\.?\s+", s, flags=re.I)
    if len(m) != 2:
        m = re.split(r"\s+[-–—]\s+", s)
    if len(m) != 2:
        return None
    a, b = m[0].strip(), m[1].strip()
    # Suffixe de tournoi après la 2e équipe : « B - DreamLeague Playoffs »
    b = re.split(r"\s+[-–—]\s+", b)[0].strip() if " vs" in s.lower() else b
    if not a or not b:
        return None
    return a, b


def score_equipe(a: str, b: str) -> float:
    """Similarité [0, 1] entre deux noms d'équipe (déjà bruts)."""
    na, nb = normaliser_nom(a), normaliser_nom(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ja, jb = set(na.split()), set(nb.split())
    if ja <= jb or jb <= ja:
        # Inclusion : un jeton d'écart = sponsor probable (« GeVi
        # Napoli » vs « Napoli ») -> fort. Deux jetons d'écart ou plus
        # = autre club probable (« Paris » ⊂ « Paris Saint Germain » :
        # Paris FC n'est pas le PSG) -> faible, l'adversaire et
        # l'horaire ne doivent pas suffire à apparier.
        ecart = len(ja ^ jb)
        return 0.85 if ecart <= 1 else 0.45
    jaccard = len(ja & jb) / len(ja | jb)
    seq = SequenceMatcher(None, na, nb).ratio()
    score = max(jaccard, 0.85 * seq)
    # Jeton distinctif partagé (ville/club, >= 6 lettres) : les noms
    # sponsorisés (« Happy Casa Brindisi » vs « New Basket Brindisi »)
    # partagent le jeton qui compte. Le seuil de 6 lettres exclut les
    # homonymes courts (« Paris » : PSG vs Paris FC reste sous le seuil
    # d'appariement grâce à l'adversaire et à l'horaire).
    if any(len(j) >= 6 for j in ja & jb):
        score = max(score, 0.85)
    return score


def heure_evenement(releve: Releve) -> datetime | None:
    """Heure de début réelle du match.

    Polymarket : `debut_evenement` est la création du marché ; l'heure du
    match est portée par `extra["fin"]` (fin du marché = coup d'envoi).
    """
    brut = None
    if releve.source.startswith("polymarket"):
        brut = releve.extra.get("fin") or releve.debut_evenement
    else:
        brut = releve.debut_evenement
    if not brut:
        return None
    try:
        return datetime.fromisoformat(str(brut).replace("Z", "+00:00"))
    except ValueError:
        return None


@dataclass(frozen=True)
class Appariement:
    evenement_a: str          # evenement_id source A
    evenement_b: str          # evenement_id source B
    nom_a: str
    nom_b: str
    confiance: float          # [0, 1]
    inverse: bool             # domicile/extérieur inversés entre A et B
    ecart_minutes: float | None


@dataclass
class ResultatCorrespondance:
    appariements: list[Appariement]
    non_apparies_a: list[str]     # evenement_id
    non_apparies_b: list[str]


def _par_evenement(releves: list[Releve]) -> dict[str, list[Releve]]:
    out: dict[str, list[Releve]] = {}
    for r in releves:
        out.setdefault(r.evenement_id, []).append(r)
    return out


def score_evenements(nom_a: str, nom_b: str) -> tuple[float, bool]:
    """(confiance, inverse) entre deux noms d'événements."""
    ea, eb = extraire_equipes(nom_a), extraire_equipes(nom_b)
    if ea is None or eb is None:
        return 0.0, False
    direct = (score_equipe(ea[0], eb[0]) + score_equipe(ea[1], eb[1])) / 2
    inverse = (score_equipe(ea[0], eb[1]) + score_equipe(ea[1], eb[0])) / 2
    if inverse > direct:
        return inverse, True
    return direct, False


def _jetons_evenement(nom: str) -> set[str]:
    """Jetons normalisés des deux équipes (pour le pré-filtre d'appariement)."""
    equipes = extraire_equipes(nom)
    if equipes is None:
        return set()
    jetons: set[str] = set()
    for equipe in equipes:
        jetons.update(normaliser_nom(equipe).split())
    return jetons


def _peut_apparier(jetons_a: set[str], jetons_b: set[str]) -> bool:
    """Pré-filtre : un jeton commun, ou un préfixe de 4 lettres commun.

    Évite le produit cartésien complet (257 × 400 événements × difflib
    à chaque passage) sans changer les scores : un appariement à
    confiance >= 0,75 exige au moins une équipe très proche, donc un
    jeton ou un préfixe partagé. Les paires écartées ici n'auraient
    pas passé le seuil de toute façon.
    """
    if jetons_a & jetons_b:
        return True
    prefixes_b = {j[:4] for j in jetons_b if len(j) >= 4}
    return any(j[:4] in prefixes_b for j in jetons_a if len(j) >= 4)


def apparier(releves_a: list[Releve], releves_b: list[Releve],
             confiance_min: float = 0.75,
             tolerance: timedelta = timedelta(minutes=30)) -> ResultatCorrespondance:
    """Apparie les événements de deux sources. Glouton, sans réutilisation."""
    par_a, par_b = _par_evenement(releves_a), _par_evenement(releves_b)
    jetons_b = {id_b: _jetons_evenement(rel_b[0].evenement)
                for id_b, rel_b in par_b.items()}
    candidats: list[Appariement] = []
    for id_a, rel_a in par_a.items():
        nom_a = rel_a[0].evenement
        heure_a = heure_evenement(rel_a[0])
        jetons_a = _jetons_evenement(nom_a)
        for id_b, rel_b in par_b.items():
            if not _peut_apparier(jetons_a, jetons_b[id_b]):
                continue
            nom_b = rel_b[0].evenement
            confiance, inverse = score_evenements(nom_a, nom_b)
            if confiance < confiance_min:
                continue
            heure_b = heure_evenement(rel_b[0])
            ecart = None
            if heure_a is not None and heure_b is not None:
                ecart = abs((heure_a - heure_b).total_seconds()) / 60.0
                if ecart > tolerance.total_seconds() / 60.0:
                    continue
                # Pénalité douce : un écart d'heure réduit la confiance.
                confiance *= 1.0 - 0.10 * (ecart / (tolerance.total_seconds() / 60.0))
            candidats.append(Appariement(id_a, id_b, nom_a, nom_b,
                                         round(confiance, 4), inverse, ecart))
    candidats.sort(key=lambda c: -c.confiance)
    pris_a: set[str] = set()
    pris_b: set[str] = set()
    retenus: list[Appariement] = []
    for c in candidats:
        if c.evenement_a in pris_a or c.evenement_b in pris_b:
            continue
        pris_a.add(c.evenement_a)
        pris_b.add(c.evenement_b)
        retenus.append(c)
    return ResultatCorrespondance(
        appariements=retenus,
        non_apparies_a=sorted(set(par_a) - pris_a),
        non_apparies_b=sorted(set(par_b) - pris_b),
    )
