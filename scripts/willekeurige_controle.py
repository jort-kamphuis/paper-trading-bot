"""Willekeurige controleportefeuilles uitrekenen (verkennend, verandert niets).

Laat zien waar ai_rangorde staat tussen portefeuilles die dezelfde regels volgen
met een gelote rangorde. Zie bot/willekeurig.py.

De databases in git bevatten geen koersen (die worden elke nacht opnieuw
opgehaald). Werk daarom op een kopie en haal daar eerst de koersen op:

    copy data\\trading.db kopie.db
    .venv\\Scripts\\python.exe scripts\\vernieuw_data.py --db kopie.db
    .venv\\Scripts\\python.exe scripts\\willekeurige_controle.py --db kopie.db
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot import config as conf  # noqa: E402
from bot import database, willekeurig  # noqa: E402
from bot.markt import Markt  # noqa: E402
from bot.opzet import ai_symbolen  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description="Willekeurige controleportefeuilles (verkennend)")
    p.add_argument("--db", required=True, help="een database MET koersen (een kopie, zie hierboven)")
    p.add_argument("--aantal", type=int, default=1000)
    p.add_argument("--van", default=None, help="standaard de startdag van de meting")
    p.add_argument("--tot", default=None, help="standaard de laatste dag met koersen (of de einddatum)")
    p.add_argument("--portefeuille", default=None, help="standaard de portefeuille van de hoofdvraag")
    args = p.parse_args()

    cfg = conf.laad()
    con = database.verbind(args.db)
    markt = Markt.uit_database(con)
    symbolen = ai_symbolen(cfg, markt)
    if len(symbolen) < 10:
        print(f"Te weinig koersen in {args.db}: {len(symbolen)} van de {len(cfg['ai_watchlist'])} AI-symbolen. "
              f"Haal ze eerst op met scripts/vernieuw_data.py --db {args.db}")
        return 1
    m = cfg.get("meting") or {}
    van = args.van or str(m["start"])
    tot = min(args.tot or markt.datums[-1], str(m["einde"]), markt.datums[-1])
    pf = args.portefeuille or str(m.get("ai_portefeuille", "ai_rangorde"))

    print(f"{args.aantal} gelote portefeuilles over {len(symbolen)} symbolen, {van} tot en met {tot}...")
    c = willekeurig.simuleer(markt, cfg, symbolen, van, tot, aantal=args.aantal)
    print()
    print(willekeurig.als_tekst(c, pf, willekeurig.rendement_van(con, pf, van, tot)))
    print("\nNep-geld. Dit is een berekening; er is niets gekocht of veranderd.")
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
