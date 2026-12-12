"""Démo de bout en bout sur données synthétiques (aucune donnée réelle).

Lance : python demo.py
Montre la chaîne complète : devig -> signal -> Kelly -> journal -> CLV ->
backtest -> Monte Carlo. Les chiffres sont fictifs et ne prouvent rien :
ils vérifient que la plomberie fonctionne.
"""
from muse_paris import backtest, devig, kelly, strategies
from muse_paris.journal import Detection, Journal

BANKROLL = 1000.0

# Un marché fictif : Pinnacle [1.95, 3.60, 4.10], un book FR à 2.15 sur le domicile
cotes_pinnacle = [1.95, 3.60, 4.10]
p = devig.devig(cotes_pinnacle, "shin")
print(f"Pinnacle {cotes_pinnacle} -> probabilités justes {[round(x, 4) for x in p]}")
print(f"Marge Pinnacle : {devig.marge(cotes_pinnacle):.2%}")

cote_book = 2.15
decision = strategies.signal_value(cote_book, p[0])
print(f"Book FR à {cote_book} : EV {decision.ev:+.2%} -> "
      f"{'PRIS' if decision.prise else 'REJETÉ (' + decision.motif + ')'}")

mise = kelly.mise(cote_book, p[0], BANKROLL)
print(f"Mise Kelly 1/8 plafonnée : {mise:.2f} €")

journal = Journal("data/journal_demo.jsonl")
journal.ajouter(Detection(
    strategie="S1", evenement="foot:exemple", marche="1X2", selection="domicile",
    cote_prise=cote_book, p_reference=p[0], cote_reference=cotes_pinnacle[0],
    prise=decision.prise, motif_rejet=decision.motif, mise_paper=mise,
    cotes_cloture=[1.90, 3.70, 4.30], indice_cloture=0, resultat="gagne",
))
journal.ajouter(Detection(
    strategie="S1", evenement="foot:exemple2", marche="1X2", selection="nul",
    cote_prise=3.40, p_reference=p[1], prise=False,
    motif_rejet="EV insuffisante",
))

print("\nBilan journal :", journal.bilan("S1"))
print("Backtest :", backtest.rejouer(journal.lire(), BANKROLL))

print("\nMonte Carlo (hypothèse : EV +4 %, 3 paris/jour, mise 10 €) :")
print(backtest.monte_carlo(3.0, 0.04, 2.05, bankroll=BANKROLL, trajectoires=500))
print("\nRappel : l'EV ci-dessus est une hypothèse, pas une mesure.")
