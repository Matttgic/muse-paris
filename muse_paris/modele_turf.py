"""S3 — Modèle probabiliste turf homemade (probabilités de victoire).

Objectif : produire, pour chaque partant d'une course, une probabilité
de victoire calibrée, comparable au rapport probable Simple Gagnant à
T-2. Le signal S3 (strategies.signal_turf_pool) prend si l'EV modèle
dépasse 10 % (marge argent tardif).

Features réellement exposées par l'API PMU (vérifié le 2026-12-12,
voir collecte/pmu.extraire_participants) : musique, âge, sexe,
courses/victoires/places, gains (centimes), œillères, déferré,
driverChange, placeCorde, handicapPoids/Distance, indicateurInedit.
Absent : terrain, état de piste, historique détaillé, ratings. Le
modèle est donc volontairement simple et son ambition limitée :

1. **Score de forme** depuis la musique (places récentes pondérées,
   décroissance 0,85 par performance ; disqualifications comptées 0).
2. **Taux de victoire/place** lissés (a priori +1 victoire / +4 courses).
3. **Gains par course** (log), gains année en cours.
4. Ajustements prudents : âge (pic 4-6 ans), œillères (petit +),
   changement de driver (petit - : incertitude), corde intérieure au
   galop (petit +), handicap poids relatif (plus léger = +), inédit (-).

Les features sont standardisées **dans la course** (z-scores), combinées
linéairement (poids pré-enregistrés ci-dessous), puis passées en softmax
avec un paramètre de netteté ``beta``. La probabilité finale mélange le
modèle et le pool : log p ∝ alpha·log(p_pool déviggé) +
(1-alpha)·log(p_modèle), alpha = 0,7 pré-enregistré. Le pool PMU agrège
beaucoup d'information ; un modèle qui l'ignore complètement trouverait
surtout de fausses EV. Le mélange force le modèle à ne signaler que des
écarts où ses features contredisent fortement le pool.

Calibration : ``beta`` et ``alpha`` sont ajustables par grille sur un
jeu de courses terminées (``ajuster``), jugés en log-loss/Brier
**hors échantillon** (split temporel). La calibration initiale
(2026-12-12, courses des 4 derniers jours, correction anti-fuite des
compteurs post-course) est documentée dans docs/CRITIQUE.md §S3 et
docs/STRATEGIES.md. Aucune promesse : si la log-loss du modèle ne bat
pas celle du pool seul hors échantillon, S3 ne doit pas parier — le
rapport le dira.

Tout est fonction pure sur les dicts de ``extraire_participants``.
"""
from __future__ import annotations

import math
import re
import statistics

# Poids appris par logit conditionnel (apprendre_poids, L2=0,05) sur
# 98 courses terminées des 2026-12-09..11, corrections anti-fuite
# appliquées ; beta/alpha choisis sur le même train. Évaluation hors
# échantillon (32 courses du 2026-12-12) : mélange log-loss 1,398 vs
# pool seul 1,549 ; modèle seul 1,978 (le pool reste meilleur seul —
# le modèle n'apporte qu'en mélange). Détail : docs/STRATEGIES.md §S3.
# Changer ces poids = nouvelle version du modèle = compteur S3 relancé.
POIDS = {
    "forme": 0.9616,
    "taux_victoire": -0.3235,
    "taux_place": -0.0500,
    "gains_par_course": 0.0015,
    "gains_annee": -1.0707,
    "age": 0.3823,
    "oeilleres": -0.1684,
    "driver_change": 0.3189,
    "corde": 0.0793,
    "poids": -0.2810,
    "inedit": 0.3793,
}
BETA_DEFAUT = 3.0
ALPHA_POOL_DEFAUT = 0.70
DECROISSANCE_MUSIQUE = 0.85

# Lettres de discipline dans la musique : a attelé, m monté, p plat,
# h haies, s steeple, c cross. Codes d'incident : D distancé, T tombé,
# A arrêté, R rétrogradé, 0 = 10e et au-delà.
_RE_PERF = re.compile(r"(\d+|D|T|A|R)([a-z])?")


def parser_musique(musique: str | None) -> list[tuple[int | None, str]]:
    """Musique -> [(place ou None si incident, discipline)] récente d'abord.

    « 8aDa7aDm4m(25) » -> [(8,'a'), (None,'a'), (7,'a'), (None,'m'), (4,'m')].
    Le marqueur d'année « (25) » et tout ce qui suit sont ignorés
    (performances de l'année précédente, poids faible de toute façon).
    """
    if not musique:
        return []
    s = str(musique).split("(")[0]
    out: list[tuple[int | None, str]] = []
    for m in _RE_PERF.finditer(s):
        code, discipline = m.group(1), m.group(2) or ""
        if code.isdigit():
            place = int(code)
            out.append((place if place > 0 else 11, discipline))  # 0 = 10e+
        else:
            out.append((None, discipline))
    return out


def score_forme(musique: str | None, discipline: str | None = None) -> float:
    """Score de forme : points de places récentes, décroissance géométrique.

    Points d'une performance : max(0, 7 - place) (victoire 6, 2e 5, …,
    7e+ 0 ; incident 0). Si ``discipline`` est fournie (lettre musique),
    les performances d'autres disciplines comptent moitié.
    """
    perfs = parser_musique(musique)
    total = 0.0
    for i, (place, disc) in enumerate(perfs):
        points = max(0.0, 7.0 - place) if place is not None else 0.0
        if discipline and disc and disc != discipline:
            points *= 0.5
        total += points * (DECROISSANCE_MUSIQUE ** i)
    return total


def _features_brutes(p: dict, discipline_musique: str | None = None) -> dict[str, float]:
    courses = p.get("courses") or 0
    victoires = p.get("victoires") or 0
    places = (p.get("places") or 0) + (p.get("places2") or 0) + (p.get("places3") or 0)
    gains = p.get("gains_carriere") or 0
    gains_annee = p.get("gains_annee") or 0
    age = p.get("age")
    oeilleres = str(p.get("oeilleres") or "")
    corde = p.get("place_corde")
    return {
        "forme": score_forme(p.get("musique"), discipline_musique),
        "taux_victoire": (victoires + 1.0) / (courses + 4.0),
        "taux_place": (places + victoires + 2.0) / (courses + 4.0),
        "gains_par_course": math.log1p(gains / max(courses, 1)) if gains else 0.0,
        "gains_annee": math.log1p(gains_annee) if gains_annee else 0.0,
        "age": -abs(age - 5) if isinstance(age, (int, float)) else 0.0,
        "oeilleres": 1.0 if oeilleres and "SANS" not in oeilleres else 0.0,
        "driver_change": 1.0 if p.get("driver_change") else 0.0,
        "corde": (1.0 / corde) if isinstance(corde, (int, float)) and corde > 0 else 0.0,
        "poids": -(p.get("handicap_poids") or 0) / 10.0,   # plus léger = mieux
        "inedit": 1.0 if p.get("inedit") else 0.0,
    }


def _zscores(valeurs: list[float]) -> list[float]:
    if len(valeurs) < 2:
        return [0.0] * len(valeurs)
    mu = statistics.fmean(valeurs)
    sd = statistics.pstdev(valeurs)
    if sd <= 1e-12:
        return [0.0] * len(valeurs)
    return [(v - mu) / sd for v in valeurs]


def _matrice_z(participants: list[dict],
               discipline_musique: str | None = None) -> list[dict[str, float]]:
    """Features standardisées dans la course, par cheval."""
    brutes = [_features_brutes(p, discipline_musique) for p in participants]
    zs = {cle: _zscores([b[cle] for b in brutes]) for cle in POIDS}
    return [{cle: zs[cle][i] for cle in POIDS} for i in range(len(participants))]


def scores(participants: list[dict], discipline_musique: str | None = None,
           poids: dict[str, float] | None = None) -> list[float]:
    """Score linéaire par cheval (features standardisées dans la course)."""
    if not participants:
        return []
    poids = POIDS if poids is None else poids
    return [sum(poids[cle] * z[cle] for cle in poids)
            for z in _matrice_z(participants, discipline_musique)]


def probabilites_modele(participants: list[dict], beta: float = BETA_DEFAUT,
                        discipline_musique: str | None = None,
                        poids: dict[str, float] | None = None) -> list[float]:
    """Probabilités de victoire du modèle seul (softmax des scores)."""
    sc = scores(participants, discipline_musique, poids)
    if not sc:
        return []
    mx = max(sc)
    exps = [math.exp(beta * (s - mx)) for s in sc]
    total = sum(exps)
    return [e / total for e in exps]


def apprendre_poids(courses: list[dict], iterations: int = 300,
                    pas: float = 0.5, l2: float = 0.05) -> dict[str, float]:
    """Apprend les poids par logit conditionnel (McFadden), descente de gradient.

    Maximise la log-vraisemblance du gagnant sous softmax(w·z), avec
    régularisation L2. Départ à zéro (pas aux poids d'expert : on veut
    savoir ce que les données disent seules). ``courses`` au format
    d'``evaluer``. Pure Python, déterministe.
    """
    matrices = [(_matrice_z(c["participants"], c.get("discipline_musique")),
                 c["gagnant"]) for c in courses]
    cles = list(POIDS)
    w = {cle: 0.0 for cle in cles}
    n = max(len(matrices), 1)
    for _ in range(iterations):
        grad = {cle: 0.0 for cle in cles}
        for z, gagnant in matrices:
            sc = [sum(w[cle] * zi[cle] for cle in cles) for zi in z]
            mx = max(sc)
            exps = [math.exp(s - mx) for s in sc]
            total = sum(exps)
            probs = [e / total for e in exps]
            for cle in cles:
                attendu = sum(p * zi[cle] for p, zi in zip(probs, z))
                grad[cle] += (z[gagnant][cle] - attendu) / n
        for cle in cles:
            w[cle] += pas * (grad[cle] - l2 * w[cle])
    return {cle: round(w[cle], 4) for cle in cles}


def probabilites_pool(rapports: list[float]) -> list[float]:
    """Probabilités implicites du pool, déviggées proportionnellement."""
    q = [1.0 / r if r and r > 1.0 else 0.0 for r in rapports]
    total = sum(q)
    if total <= 0:
        n = len(rapports)
        return [1.0 / n] * n if n else []
    return [x / total for x in q]


def probabilites(participants: list[dict], rapports: list[float],
                 beta: float = BETA_DEFAUT, alpha: float = ALPHA_POOL_DEFAUT,
                 discipline_musique: str | None = None,
                 poids: dict[str, float] | None = None) -> list[float]:
    """Probabilités finales : mélange log-linéaire modèle/pool.

    alpha = poids du pool. alpha=1 -> pool seul (aucune EV possible
    contre le pool déviggé) ; alpha=0 -> modèle seul.
    """
    p_mod = probabilites_modele(participants, beta, discipline_musique, poids)
    p_pool = probabilites_pool(rapports)
    if not p_mod:
        return []
    melange = []
    for pm, pp in zip(p_mod, p_pool):
        melange.append(math.exp(alpha * math.log(max(pp, 1e-12))
                                + (1.0 - alpha) * math.log(max(pm, 1e-12))))
    total = sum(melange)
    return [x / total for x in melange]


# ---------- calibration ----------

def log_loss(probabilites_courses: list[list[float]], gagnants: list[int]) -> float:
    """Log-loss moyenne (par course) : -log(p du gagnant). Plus bas = mieux."""
    if not probabilites_courses:
        return float("nan")
    return statistics.fmean(
        -math.log(max(probs[g], 1e-12))
        for probs, g in zip(probabilites_courses, gagnants))


def brier(probabilites_courses: list[list[float]], gagnants: list[int]) -> float:
    """Score de Brier multiclasse moyen : somme (p_i - y_i)^2 par course."""
    if not probabilites_courses:
        return float("nan")
    return statistics.fmean(
        sum((p - (1.0 if i == g else 0.0)) ** 2 for i, p in enumerate(probs))
        for probs, g in zip(probabilites_courses, gagnants))


def calibration_par_tranches(probabilites_courses: list[list[float]],
                             gagnants: list[int],
                             bornes: tuple[float, ...] = (0.0, 0.05, 0.10, 0.20, 0.35, 1.0)) -> list[dict]:
    """Fréquence observée vs probabilité prédite, par tranche de p."""
    out = []
    for lo, hi in zip(bornes, bornes[1:]):
        n = gagne = 0
        somme_p = 0.0
        for probs, g in zip(probabilites_courses, gagnants):
            for i, p in enumerate(probs):
                if lo <= p < hi:
                    n += 1
                    somme_p += p
                    gagne += 1 if i == g else 0
        out.append({"tranche": f"[{lo:.2f}, {hi:.2f})", "n": n,
                    "p_moyenne": round(somme_p / n, 4) if n else None,
                    "frequence": round(gagne / n, 4) if n else None})
    return out


def evaluer(courses: list[dict], beta: float = BETA_DEFAUT,
            alpha: float = ALPHA_POOL_DEFAUT,
            poids: dict[str, float] | None = None) -> dict:
    """Évalue modèle, pool seul et mélange sur des courses terminées.

    ``courses`` : [{"participants": [features...], "rapports": [...],
    "gagnant": indice, "discipline_musique": lettre ou None}].
    Rend log-loss/Brier des trois variantes + calibration du mélange.
    """
    if not courses:
        return {"n_courses": 0}
    gagnants = [c["gagnant"] for c in courses]
    variantes = {
        "modele": [probabilites_modele(c["participants"], beta,
                                       c.get("discipline_musique"), poids) for c in courses],
        "pool": [probabilites_pool(c["rapports"]) for c in courses],
        "melange": [probabilites(c["participants"], c["rapports"], beta, alpha,
                                 c.get("discipline_musique"), poids) for c in courses],
    }
    out: dict = {"n_courses": len(courses), "beta": beta, "alpha": alpha}
    for nom, probs in variantes.items():
        out[nom] = {"log_loss": round(log_loss(probs, gagnants), 4),
                    "brier": round(brier(probs, gagnants), 4)}
    out["calibration_melange"] = calibration_par_tranches(variantes["melange"], gagnants)
    # Référence naïve : probabilité uniforme
    uniformes = [[1.0 / len(c["participants"])] * len(c["participants"]) for c in courses]
    out["uniforme"] = {"log_loss": round(log_loss(uniformes, gagnants), 4),
                       "brier": round(brier(uniformes, gagnants), 4)}
    return out


def ajuster(courses_train: list[dict], courses_test: list[dict],
            betas: tuple[float, ...] = (0.5, 0.75, 1.0, 1.5, 2.0, 3.0),
            alphas: tuple[float, ...] = (0.5, 0.6, 0.7, 0.8, 0.9),
            poids: dict[str, float] | None = None) -> dict:
    """Grille beta×alpha minimisant la log-loss train ; verdict sur test.

    Le split doit être temporel (train = courses anciennes, test =
    récentes) : ajuster sur le test serait une fuite.
    """
    gagnants_tr = [c["gagnant"] for c in courses_train]
    meilleur = None
    for beta in betas:
        for alpha in alphas:
            probs = [probabilites(c["participants"], c["rapports"], beta, alpha,
                                  c.get("discipline_musique"), poids) for c in courses_train]
            ll = log_loss(probs, gagnants_tr)
            if meilleur is None or ll < meilleur[0]:
                meilleur = (ll, beta, alpha)
    _, beta, alpha = meilleur
    return {"beta": beta, "alpha": alpha,
            "train": evaluer(courses_train, beta, alpha, poids),
            "test": evaluer(courses_test, beta, alpha, poids),
            "test_defaut": evaluer(courses_test, BETA_DEFAUT, ALPHA_POOL_DEFAUT)}
