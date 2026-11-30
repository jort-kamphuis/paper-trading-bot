"""De dagelijkse ronde. Dit script draait elke nacht vanzelf op GitHub.

Wat het doet:
1. De nieuwste koersen ophalen (alleen dagen die echt af zijn).
2. De orders van gisteren uitvoeren op de openingskoers.
3. Elke strategie laten beslissen op basis van de data tot en met vandaag.
4. De AI-analist laten nadenken over de nieuwste dag.
5. De stand vastleggen en, met --telegram, een kort bericht sturen.

Het is veilig om dit script twee keer op dezelfde dag te draaien: een dag die
al verwerkt is, wordt overgeslagen, en de AI wordt niet twee keer betaald. Is
er een paar dagen niets gedraaid, dan worden die dagen vanzelf ingehaald.

Draait de meting op GitHub, dan weigert dit script lokaal te draaien. Anders
zou je lokale kopie van de database een andere meting worden dan die op
GitHub. Wil je het toch, gebruik dan --lokaal.

Gebruik:
    python scripts/dagelijks.py
    python scripts/dagelijks.py --geen-data     # koersen niet opnieuw ophalen
    python scripts/dagelijks.py --telegram      # bericht sturen
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import traceback
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot import config as conf
from bot import database, overzicht
from bot.data.wisselkoers import Wisselkoers
from bot.markt import Markt
from bot.opzet import SLEUTEL_START, bouw_motor
from bot.tekst import dollar

# Onder deze sleutel onthoudt de database dat de meting op GitHub draait.
SLEUTEL_GITHUB = "draait_op_github"


def _op_github() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true"


def _ai_mag(args) -> bool:
    """De AI kost echt geld. Dat mag alleen op de echte database.

    Draait iemand de ronde op een kopie (om iets uit te proberen), dan slaat de
    bot de AI over. Anders betaal je voor besluiten in een bestand dat je
    daarna weggooit, en weet de budgetteller van de echte meting er niets van.
    """
    if args.db is None or args.ai_op_kopie:
        return True
    # De echte database, of tijdens de proefweek de proefweekdatabase.
    from bot import modus

    toegestaan = {conf.DB_PAD.resolve()}
    overlay = modus.lees_proefweek()
    if overlay and "proefweek" in overlay:
        toegestaan.add((conf.PROJECT / overlay["proefweek"]["database"]).resolve())
    return Path(args.db).resolve() in toegestaan


def _haal_data_op(jaren: float, waarschuwingen: list[str], db: str | None = None) -> bool:
    """Roep het ophaalscript aan, voor dezelfde database. Geeft False als dat misgaat."""
    script = Path(__file__).resolve().parent / "vernieuw_data.py"
    opdracht = [sys.executable, str(script), "--jaren", str(jaren)]
    if db:
        opdracht += ["--db", str(db)]
    uitkomst = subprocess.run(
        opdracht,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if uitkomst.returncode != 0:
        print("Het ophalen van koersen is misgegaan:")
        print(uitkomst.stdout[-2000:])
        print(uitkomst.stderr[-2000:])
        return False
    for regel in uitkomst.stdout.splitlines():
        if "LET OP" in regel:
            waarschuwingen.append(regel.strip())
        if "LET OP" in regel or "opgeslagen" in regel or " via " in regel or "herkansing" in regel:
            print(f"  {regel.strip()}")
    # Wat yfinance en ccxt zelf melden, komt op een apart kanaal. Bij problemen
    # tonen we dat, anders weet je niet waarom iets ontbrak.
    if waarschuwingen and uitkomst.stderr.strip():
        print("  Meldingen van de koersbronnen:")
        for regel in uitkomst.stderr.strip().splitlines()[-15:]:
            print(f"    {regel}")
    return True


def _meting_voorbij(cfg: dict, datum: str) -> bool:
    """Is deze beslisdag na de einddatum van de echte meting? (In de proefweek nooit.)"""
    einde = (cfg.get("meting") or {}).get("einde")
    return cfg.get("modus") == "echt" and bool(einde) and datum > str(einde)


def _ai_ronde(
    con, cfg: dict, markt: Markt, datum: str, nieuw_nieuws: bool, ingehaald: int
) -> list[str]:
    """Laat de AI-portefeuilles nadenken over de nieuwste dag.

    Geeft een paar korte regels terug voor het dagbericht. Gaat er hier iets mis
    (geen sleutel, budget op, API onbereikbaar), dan stopt alleen de AI. De rest
    van de bot heeft zijn werk dan al gedaan.
    """
    from bot.ai.budget import Budget
    from bot.ai.kostenprognose import als_tekst, maak_prognose
    from bot.ai.ronde import ai_portefeuilles, denk_na, maak_client
    from bot.data import kwartaalcijfers
    from bot.data import nieuws as mod_nieuws
    from bot.opzet import ai_symbolen

    portefeuilles = ai_portefeuilles(cfg)
    if not portefeuilles:
        return []

    print("\nAI-analist")
    print("-" * 60)
    kalender = cfg["rapport"]["kalender_symbool"]
    if markt.heeft(kalender) and not markt.is_handelsdag(kalender, datum):
        print(f"{datum} was geen beursdag: de AI beslist alleen op beursdagen.")
        return []

    bericht: list[str] = []
    if ingehaald > 1:
        tekst = (
            f"Er zijn {ingehaald} dagen ingehaald. De AI-analist beslist alleen over de "
            f"nieuwste ({datum}): het nieuws van eerdere dagen is niet meer op te halen."
        )
        print(tekst)
        bericht.append(tekst)

    try:
        import anthropic  # noqa: F401
    except ImportError:
        print("Overgeslagen: het pakket 'anthropic' is niet geïnstalleerd.")
        return ["AI-analist overgeslagen: pakket anthropic ontbreekt."]
    if not conf.sleutel("ANTHROPIC_API_KEY"):
        print("Overgeslagen: geen ANTHROPIC_API_KEY gevonden (zie .env.example).")
        return ["AI-analist overgeslagen: geen API-key."]

    budget = Budget(con, cfg)
    symbolen = ai_symbolen(cfg, markt)
    if nieuw_nieuws:
        aantal = mod_nieuws.vernieuw(con, symbolen)
        print(f"{aantal} nieuwskoppen opgehaald voor {len(symbolen)} symbolen.")
        aandelen = [s for s in conf.laad()["watchlist"]["aandelen"] if s in symbolen]
        # Opgeslagen met de beslisdag als datum: dit is wat er bekend was voordat het
        # besluit over die dag werd uitgevoerd (anders ziet de AI het pas een dag later).
        from datetime import date as _date

        n = kwartaalcijfers.vernieuw(con, aandelen, vandaag=_date.fromisoformat(datum))
        print(f"Datum van de volgende kwartaalcijfers bekend voor {n} van {len(aandelen)} aandelen.")

    client = maak_client(con, cfg)
    # Een vaste grens voor het nieuws, gelijk voor alle portefeuilles en ook in de
    # herkansing: de AI ziet nooit later nieuws dan in een gewone nacht.
    from bot.ai.ronde import vaste_nieuwsgrens

    nieuws_tot = vaste_nieuwsgrens(cfg)
    print(f"De AI ziet nieuws tot {nieuws_tot[:16].replace('T', ' ')} UTC.")
    kosten_vandaag = 0.0
    meting = cfg.get("meting") or {}
    # De portefeuille die de kansen voor de hoofdvraag levert (en dus API-geld kost).
    hoofd = meting.get("proef_ai_bron" if cfg.get("modus") == "proefweek" else "ai_bron", "ai_analist")
    echt = cfg.get("modus") == "echt"
    # Na de einddatum beoordeelt de AI niets meer (dat kost alleen nog geld en telt
    # niet mee). Posities lopen af: de code verkoopt ze na hun houdtijd.
    voorbij = _meting_voorbij(cfg, datum)
    if voorbij:
        print(f"De meting liep tot en met {meting['einde']}: de AI beoordeelt niets meer.")
        bericht.append(f"AI gestopt: de meting liep tot en met {meting['einde']}.")
    from datetime import datetime as _dt
    from datetime import timezone as _tz

    from bot import tegoed

    vandaag_tegoed = _dt.now(_tz.utc).date()
    for p in portefeuilles:
        naam = p["naam"]
        print(f"\n  {naam} ({p['soort']}" + (f", alles op {p['model']})" if p["model"] else ")"))
        te_beoordelen = [] if voorbij else symbolen
        if not voorbij and not tegoed.mag_draaien(cfg, p, vandaag_tegoed):
            # Deze portefeuille draait alleen op gratis tegoed ('alleen_met_gratis_tegoed').
            # Dat is volgens config.yaml verlopen: niet beoordelen, niets betalen.
            te_beoordelen = []
            tekst = f"{naam} overgeslagen: er is volgens config.yaml geen geldig gratis tegoed."
            print(f"    {tekst}")
            bericht.append(tekst)
        elif echt and not voorbij and naam != hoofd:
            # Reserve voor de hoofdvraag: een bijportefeuille draait alleen als er
            # daarna genoeg budget over is om de hoofd-AI de maand te laten afmaken.
            reserve = budget.reserve_voor(hoofd, datum, cfg)
            if budget.resterend() - budget.nachtkosten(naam) < reserve:
                te_beoordelen = []
                tekst = (f"{naam} overgeslagen: het budget ({dollar(budget.resterend(), 2)} over) is nodig om "
                         f"{hoofd} de maand te laten afmaken (reserve {dollar(reserve, 2)}).")
                print(f"    {tekst}")
                bericht.append(tekst)
        uitkomst = denk_na(
            con, cfg, client, markt, naam, datum, te_beoordelen,
            model_override=p["model"], soort=p["soort"], nieuws_tot=nieuws_tot,
        )
        kosten_vandaag += uitkomst.kosten_usd
        bruikbaar = sum(1 for b in uitkomst.beoordelingen.values() if b.bruikbaar)
        kopen = sum(1 for o in uitkomst.orders if o.actie == "KOOP")
        verkopen = sum(1 for o in uitkomst.orders if o.actie == "VERKOOP")
        if uitkomst.al_gedaan:
            print(f"    {uitkomst.al_gedaan} symbolen waren vandaag al beoordeeld; niet opnieuw betaald.")
        print(
            f"    {bruikbaar} van {len(symbolen)} beoordeeld, {kopen} kopen, {verkopen} verkopen, "
            f"{len(uitkomst.herbevestigd)} herbevestigd, kosten {dollar(uitkomst.kosten_usd, 4)}"
        )
        if uitkomst.fouten:
            bericht.append(f"{naam}: {len(uitkomst.fouten)} fout(en), bijv. {uitkomst.fouten[0][:120]}")
        if uitkomst.gestopt:
            print(f"    GESTOPT: {uitkomst.gestopt}")
            if uitkomst.tegoed_op:
                bericht.insert(0, "LET OP: het API-tegoed is op. Zet credits bij in de Anthropic-console; "
                                  "tot dan koopt de AI niets nieuws.")
            bericht.append(f"{naam} gestopt (geen nieuwe aankopen): {uitkomst.gestopt[:200]}")
        elif uitkomst.onbruikbaar:
            bericht.append(f"{naam}: {len(uitkomst.onbruikbaar)} symbolen zonder bruikbare kans, "
                           f"dus vannacht geen aankopen ({', '.join(uitkomst.onbruikbaar[:5])})")

    # ---- de afgeleide portefeuilles: zelfde kansen, geen API ----
    from bot.ai import afgeleid

    for a in afgeleid.afgeleide_portefeuilles(cfg):
        keuze = afgeleid.werk_bij(con, cfg, markt, a, datum, symbolen, afbouwen=voorbij)
        kopen = sum(1 for o in keuze.orders if o.actie == "KOOP")
        verkopen = sum(1 for o in keuze.orders if o.actie == "VERKOOP")
        if keuze.overgeslagen:
            print(f"\n  {a['naam']} ({a['soort']}): {keuze.overgeslagen}")
        else:
            print(f"\n  {a['naam']} ({a['soort']}, kansen van {', '.join(a['bronnen'])}): "
                  f"{kopen} kopen, {verkopen} verkopen, {len(keuze.herbevestigd)} herbevestigd, geen API-kosten")

    print()
    print(budget.samenvatting())
    if cfg.get("modus") == "proefweek":
        # In de proefweek is de vraag wat de echte meting straks kost.
        bericht.append(
            f"AI-kosten vandaag {dollar(kosten_vandaag, 2)}, proefweek tot nu toe "
            f"{dollar(budget.uitgegeven(), 2)} van {dollar(budget.max_usd, 2)}."
        )
        schatting = _schatting_echte_meting(con)
        if schatting:
            print(schatting)
            bericht.append(schatting)
        return bericht

    prognose = maak_prognose(con, cfg)
    print()
    print(als_tekst(prognose))
    regel = f"AI-kosten vandaag {dollar(kosten_vandaag, 2)}, deze maand {dollar(budget.uitgegeven(), 2)} van {dollar(budget.max_usd, 2)}."
    if prognose.maand_usd is not None:
        oordeel = "past" if prognose.past else "PAST NIET"
        regel += f" Verwachting: {dollar(prognose.maand_usd, 2)}/maand ({oordeel}, {prognose.rondes} ronde(s) gemeten)."
    bericht.append(regel)
    return bericht


def _proef_als_echt(normaal: dict) -> tuple[str, ...]:
    """De proefportefeuilles waarvan de tegenhanger in de echte meting zit (config.yaml).

    proef_ai_opus hoort daar sinds 18 november 2026 niet meer bij: ai_opus zit niet in
    de echte meting, dus zijn kosten tellen niet mee in de schatting.
    """
    from bot.ai.kostenprognose import PROEF_NAAR_ECHT

    echt = {str(p["naam"]) for p in normaal["ai"]["portefeuilles"]}
    return tuple(proef for proef, naam in PROEF_NAAR_ECHT.items() if naam in echt)


def _schatting_echte_meting(con) -> str | None:
    """Wat de echte meting per maand kost, gemeten aan de proefportefeuilles.

    Gerekend met de gewone instellingen (de AI-lijst uit config.yaml), want zo
    draait de echte meting straks.
    """
    from bot.ai.kostenprognose import maak_prognose

    normaal = conf.laad()
    p = maak_prognose(con, normaal)
    delen = {n: p.per_portefeuille[n] for n in _proef_als_echt(normaal) if n in p.per_portefeuille}
    if "proef_ai_mix" not in delen:
        return None
    rapport = 0.0
    for regel in p.uitleg:
        if regel.startswith("weekrapport:"):
            try:
                rapport = float(regel.rsplit("$", 1)[1].split()[0])
            except (IndexError, ValueError):
                rapport = 0.0
    totaal = sum(delen.values()) + rapport
    budget = float(normaal["ai"]["budget"]["max_usd_per_maand"])
    oordeel = "past" if totaal <= budget else "PAST NIET"
    n = len(normaal.get("ai_watchlist", []))
    uitsplitsing = ", ".join(f"{k.replace('proef_', '')} {dollar(v, 2)}" for k, v in delen.items())
    return (
        f"Echte meting ({n} symbolen) naar schatting {dollar(totaal, 2)} per maand "
        f"({uitsplitsing}) tegen een budget van {dollar(budget, 2)}: {oordeel}. "
        f"Gemeten over {p.rondes} ronde(s)."
    )


# De nummers van berichten die al verwerkt zijn, maar die we bij Telegram nog niet
# konden afvinken (de verbinding viel weg). Zo wordt een /akkoord nooit twee keer
# uitgevoerd. Leeg zodra het afvinken gelukt is.
SLEUTEL_TELEGRAM_GEZIEN = "telegram_gezien"
# Hierin zet de ronde een beschrijving van een goedgekeurde wijziging, zodat
# GitHub Actions die in het commitbericht kan zetten. Staat in .gitignore.
WIJZIGING_BESTAND = conf.PROJECT / ".wijziging.txt"


def _verwerk_antwoorden(con, datum: str, droog: bool = False) -> list[str]:
    """Lees je /akkoord en /afwijzen uit Telegram en voer ze uit.

    Alleen berichten uit jouw eigen chat tellen, en alleen die twee opdrachten.
    Al het andere wordt genegeerd. Geeft de antwoorden terug die de bot stuurt.
    """
    from bot import challenger, telegram

    if not telegram.is_ingesteld():
        return []
    token = conf.sleutel("TELEGRAM_BOT_TOKEN")
    chat = conf.sleutel("TELEGRAM_CHAT_ID")
    try:
        # Zonder teller: zie de uitleg bij telegram.lees_berichten.
        berichten, volgende, ontvangen = telegram.lees_berichten(token, chat)
    except telegram.TelegramFout as fout:
        print(f"Telegram-berichten lezen lukte niet: {fout}")
        return []
    try:
        al_gezien = {int(n) for n in json.loads(database.lees_instelling(con, SLEUTEL_TELEGRAM_GEZIEN) or "[]")}
    except (ValueError, TypeError):
        al_gezien = set()
    nieuw = [b for b in berichten if b["nummer"] not in al_gezien]
    opdrachten = sum(1 for b in nieuw if challenger.lees_opdracht(b["tekst"]) is not None)
    # Alleen aantallen: dit logboek is openbaar.
    print(
        f"Telegram: {ontvangen} bericht(en) opgehaald, {len(berichten)} uit jouw chat, "
        f"{len(berichten) - len(nieuw)} al eerder verwerkt, {opdrachten} opdracht(en)."
    )

    antwoorden: list[str] = []
    wijzigingen: list[str] = []
    for bericht in nieuw:
        opdracht = challenger.lees_opdracht(bericht["tekst"])
        if opdracht is None:
            continue
        actie, nummer = opdracht
        antwoord = challenger.verwerk(
            con, conf.CONFIG_PAD, actie, nummer, wanneer=bericht["wanneer"], datum=datum,
            droog=droog,
        )
        print(f"Telegram: /{actie} {nummer} -> {antwoord}")
        antwoorden.append(antwoord)
        if actie == "akkoord" and antwoord.startswith("Akkoord verwerkt"):
            wijzigingen.append(antwoord)

    # Pas NA het verwerken afvinken bij Telegram. Lukt dat niet, dan komen dezelfde
    # berichten de volgende ronde terug; we onthouden hun nummers en slaan ze dan over.
    if volgende is not None:
        try:
            telegram.bevestig(token, volgende)
            gezien: list[int] = []
        except telegram.TelegramFout as fout:
            print(f"Telegram-berichten afvinken lukte niet (ze worden de volgende ronde overgeslagen): {fout}")
            gezien = sorted(b["nummer"] for b in berichten)
        database.zet_instelling(con, SLEUTEL_TELEGRAM_GEZIEN, json.dumps(gezien))
    if wijzigingen:
        WIJZIGING_BESTAND.write_text("\n".join(wijzigingen) + "\n", encoding="utf-8")
    return antwoorden


def _weigert_lokaal(con, args) -> bool:
    """True als deze database op GitHub draait en we hier niet lokaal mogen schrijven."""
    if _op_github():
        database.zet_instelling(con, SLEUTEL_GITHUB, "ja")
        return False
    return database.lees_instelling(con, SLEUTEL_GITHUB) == "ja" and not args.lokaal


LOKAAL_UITLEG = (
    "\nDeze meting draait op GitHub. Een lokale ronde zou je kopie van de\n"
    "database een andere meting maken dan die op GitHub, en dan botst het\n"
    "bij de volgende 'git pull'.\n\n"
    "Wil je de laatste stand zien? Haal hem op met 'git pull' en gebruik\n"
    "scripts/stand.py. Weet je zeker dat je lokaal wilt draaien, gebruik\n"
    "dan --lokaal."
)


# Dit bestand schrijft een herkansing die niets hoefde te doen (zie de workflow).
OVERGESLAGEN_BESTAND = ".ronde_overgeslagen"


def sleutel_ronde(dag) -> str:
    """Onder deze sleutel onthoudt de bot of de ronde van een UTC-dag compleet is afgerond."""
    return f"ronde_klaar_{dag.isoformat()}"


def ronde(args) -> tuple[int, str | None]:
    """De ronde zelf. Geeft de afsluitcode en het dagbericht voor Telegram."""
    from datetime import datetime, timezone

    from bot import modus, omschakelen

    vandaag_utc = datetime.now(timezone.utc).date()
    waarschuwingen: list[str] = []
    args.berichten = []  # extra berichten voor Telegram (weekrapport, vragen)
    args.overgeslagen = False  # een herkansing die niets hoefde te doen
    voor_aan: list[str] = []  # regels bovenaan het dagbericht
    herkansing = getattr(args, "herkansing", "nee") == "ja"

    print(f"Dagelijkse ronde, {date.today().isoformat()} (UTC {vandaag_utc.isoformat()})")
    print("=" * 60)

    # ---- 0. van de proefweek naar de echte meting ----
    # Alleen in de gewone opstelling (zonder --db): vanzelf na de proefweek, of
    # als je het zelf vraagt met --omschakelen ja.
    overlay = modus.lees_proefweek()
    if args.db is None:
        con_echt = database.verbind(conf.DB_PAD)
        if args.omschakelen == "ja" or omschakelen.is_nodig(con_echt, overlay, vandaag_utc):
            if _weigert_lokaal(con_echt, args):
                print(LOKAAL_UITLEG)
                con_echt.close()
                return 2, None
            con_proef = None
            if overlay and "proefweek" in overlay:
                con_proef = database.verbind(conf.PROJECT / overlay["proefweek"]["database"])
            melding = omschakelen.voer_uit(con_echt, con_proef, overlay, vandaag_utc)
            if con_proef is not None:
                con_proef.close()
            print("\n" + melding)
            voor_aan.append(melding)
        con_echt.close()

    cfg = modus.laad()
    db = args.db or str(modus.database_pad(cfg))
    args.label = cfg.get("label", "")
    print(f"Modus: {cfg['modus']}, database: {Path(db).name}")
    con = database.verbind(db)

    # ---- 0b. lokaal of op GitHub? ----
    if _weigert_lokaal(con, args):
        print(LOKAAL_UITLEG)
        con.close()
        return 2, None

    # ---- 0b2. de herkansing: alleen als de eerste ronde niet compleet was ----
    # De tweede geplande ronde van de nacht (rond 08:00 UTC). Heeft de eerste alles
    # gedaan, dan gebeurt hier niets: geen koersen, geen AI, geen bericht. Heeft de
    # eerste niet gehandeld (de koersen waren er nog niet) of is hij mislukt, dan is
    # dit een gewone, volledige ronde.
    if herkansing:
        if database.lees_instelling(con, sleutel_ronde(vandaag_utc)) == "klaar":
            print("\nHerkansing: de eerste ronde van vandaag is compleet afgerond. Niets te doen.")
            args.overgeslagen = True
            con.close()
            return 0, None
        print("\nHerkansing: de eerste ronde van vandaag is niet compleet afgerond. Deze ronde doet alles alsnog.")
        voor_aan.append("Dit is de herkansing: de eerste ronde van vannacht heeft niet gehandeld of is mislukt.")

    # ---- 0c. je antwoorden uit Telegram ----
    antwoorden: list[str] = []
    if args.telegram:
        laatste = con.execute("SELECT MAX(datum) d FROM waarde").fetchone()["d"]
        antwoorden = _verwerk_antwoorden(
            con, laatste or date.today().isoformat(),
            droog=bool(cfg["challenger"].get("droogtest")),
        )
        if antwoorden:
            cfg = modus.laad()  # een akkoord kan een instelling hebben veranderd

    # ---- 0d. een herinnering op een vaste dag (proefweek) ----
    herinnering = (cfg.get("proefweek") or {}).get("herinnering") if cfg["modus"] == "proefweek" else None
    if herinnering and str(herinnering["datum"]) == vandaag_utc.isoformat():
        sleutel = f"herinnering_{herinnering['datum']}"
        if database.lees_instelling(con, sleutel) is None:
            tekst = str(herinnering["tekst"]).strip()
            # Het bedrag voor de hele meting, uit de gemeten kosten van de proefnachten
            # en de AI-lijst zoals die nu in config.yaml staat (de gekozen lijst).
            from bot.ai import kostenprognose

            normaal = conf.laad()
            bedrag = kostenprognose.bedrag_hele_meting(con, normaal)
            marge = float(herinnering.get("marge_pct", 20))
            tekst += "\n\n" + kostenprognose.bedrag_als_tekst(bedrag, normaal, marge_pct=marge)
            args.berichten.append(tekst)
            database.zet_instelling(con, sleutel, "verstuurd")
            print(f"\nHerinnering klaargezet: {tekst[:80]}...")

    # ---- 0e. credits voor het volgende kwartaal (echte meting) ----
    from bot import meting as _meting

    kwartaal = _meting.credits_herinnering(con, cfg, vandaag_utc)
    if kwartaal:
        args.berichten.append(kwartaal)
        print(f"\nHerinnering klaargezet: {kwartaal[:80]}...")

    # ---- 0f. het gratis tegoed: verloopt het bijna, of is het verlopen? ----
    from bot import tegoed as _tegoed

    over_tegoed = _tegoed.melding(con, cfg, vandaag_utc)
    if over_tegoed:
        con.commit()
        args.berichten.append(over_tegoed)
        print(f"\nMelding over het gratis tegoed klaargezet: {over_tegoed[:80]}...")

    # ---- 1. koersen ----
    if args.geen_data:
        print("\nKoersen ophalen overgeslagen.")
    else:
        print("\nKoersen ophalen...")
        if not _haal_data_op(args.jaren, waarschuwingen, db=db):
            con.close()
            return 1, None
        # Het koerslog: was de laatste beursdag er al op dit tijdstip? (bot/koerslog.py)
        from bot import koerslog

        soort_ronde = "herkansing" if herkansing else ("hoofd" if getattr(args, "gepland", "nee") == "ja" else "handmatig")
        gelogd = koerslog.leg_vast(con, cfg, soort_ronde)
        if gelogd:
            print(f"  Koerslog: {koerslog.als_regel(gelogd)}")
            if gelogd["aanwezig"] < gelogd["verwacht"]:
                waarschuwingen.append(f"Koerslog: {koerslog.als_regel(gelogd)}")

    markt = Markt.uit_database(con)
    if not markt.datums:
        print("Geen koersen in de database. Draai eerst: python scripts/vernieuw_data.py")
        con.close()
        return 1, None
    wk = Wisselkoers.uit_database(con)
    if len(wk) == 0:
        print("Geen wisselkoersen in de database.")
        con.close()
        return 1, None

    laatste_koersdag = markt.datums[-1]
    tot = min(args.tot or laatste_koersdag, laatste_koersdag)

    # ---- 2. startdatum van de meting ----
    start = database.lees_instelling(con, SLEUTEL_START)
    if args.start:
        start = args.start
        database.zet_instelling(con, SLEUTEL_START, start)
        print(f"\nStartdatum van de meting gezet op {start}.")
    elif start is None:
        # Begin op een dag dat de aandelenbeurs open was. Anders zou de meting
        # beginnen op een dag waarop alleen crypto handelde, en starten de
        # aandelenstrategieën en de meetlat SPY een dag later dan de rest.
        kalender_symbool = cfg["rapport"]["kalender_symbool"]
        beursdagen = [d for d in markt.handelsdagen_van(kalender_symbool) if d <= tot]
        start = beursdagen[-1] if beursdagen else tot
        database.zet_instelling(con, SLEUTEL_START, start)
        print(f"\nEerste ronde. De meting begint op {start},")
        print(f"de laatste dag dat {kalender_symbool} handelde, zodat alle")
        print("portefeuilles op hetzelfde moment van start gaan.")
        print("Elke portefeuille begint met 1.000 dollar nep-geld.")
    else:
        print(f"\nDe meting loopt sinds {start}.")

    # ---- 3. de motor ----
    motor = bouw_motor(
        con, cfg, markt, wk, begin=start, stil=False,
        met_ai=bool(cfg.get("ai", {}).get("actief")),
        met_challengers=True,
        # De extra portefeuilles horen bij de echte meting, niet bij de proefweek.
        met_extra=cfg.get("modus") != "proefweek",
    )
    print(f"{len(motor.deelnemers)} portefeuilles.")
    for tekst in getattr(motor, "extra_overgeslagen", []):
        waarschuwingen.append(f"LET OP: {tekst}")

    # Begin bij de oudste dag die nog niet voor iedereen af is. Een portefeuille
    # die nog nooit gedraaid heeft (zoals een nieuwe challenger) begint op zijn
    # eigen startdag, niet op de start van de hele meting.
    laatst_gedaan = [
        database.laatste_verwerkte_dag(con, d.portefeuille.naam) or d.portefeuille.gestart_op or start
        for d in motor.deelnemers
    ]
    vanaf = min(laatst_gedaan) if laatst_gedaan else start
    vanaf = max(vanaf, start)

    te_doen = [d for d in markt.datums if vanaf <= d <= tot]
    print(f"Te verwerken: {vanaf} tot en met {tot} ({len(te_doen)} dagen in de data).")
    # Hoeveel BEURSdagen echt nieuw zijn (nog door geen enkele portefeuille verwerkt).
    # De lijst hierboven begint bij de laatst verwerkte dag, dus die telt niet mee;
    # weekenddagen ook niet, want daarop beslist de AI toch niet.
    kalender_dagen = set(markt.handelsdagen_van(cfg["rapport"]["kalender_symbool"]))
    al_gedaan = max(
        (database.laatste_verwerkte_dag(con, d.portefeuille.naam) or "" for d in motor.deelnemers), default=""
    )
    nieuwe_dagen = sum(1 for d in te_doen if d > al_gedaan and d in kalender_dagen)

    # ---- 3b. zijn de koersen compleet? ----
    from bot import volledigheid

    problemen = volledigheid.controleer(markt, cfg, te_doen)
    if problemen:
        print("\nDE KOERSEN ZIJN NIET COMPLEET. Vannacht wordt er niet gehandeld:")
        for p in problemen:
            print(f"  {p}")
        if herkansing:
            vervolg = ("Ook de herkansing kon niet handelen. De ronde van morgen haalt deze dag(en) vanzelf in, "
                       "met complete koersen.")
        elif getattr(args, "gepland", "nee") == "ja":
            vervolg = ("De herkansing van rond 08:00 UTC probeert het vannacht nog een keer. Lukt dat ook niet, "
                       "dan haalt de ronde van morgen het vanzelf in.")
        else:
            vervolg = "De volgende ronde haalt deze dag(en) vanzelf in, met complete koersen."
        print(f"{vervolg}\nBlijft een symbool wegvallen, haal het dan uit config.yaml.")
        tekst = overzicht.telegram_dagbericht(
            con,
            tot,
            extra=[
                *voor_aan,
                "Vannacht NIET gehandeld: de koersen zijn niet compleet.",
                *[f"  {p}" for p in problemen[:8]],
                *[f"  {w}" for w in waarschuwingen if w.startswith("Koerslog:")],
                f"{vervolg} Blijft een symbool wegvallen, haal het dan uit config.yaml.",
            ],
        )
        # Niet 'klaar': de herkansing moet het vannacht opnieuw proberen.
        database.zet_instelling(con, sleutel_ronde(vandaag_utc), "niet gehandeld: koersen niet compleet")
        con.commit()
        con.close()
        return 0, tekst

    # ---- 4. draaien ----
    if te_doen:
        motor.draai_periode(vanaf, tot, stil=True)
        if motor.overgeslagen_dagen:
            print(f"{motor.overgeslagen_dagen} dagstanden waren al verwerkt en overgeslagen.")
        for tekst in motor.wachtend.values():
            print(f"  {tekst}")
            waarschuwingen.append(f"LET OP: {tekst}")
    else:
        print("Geen nieuwe koersdag voor de motor.")

    # ---- 4b. kansen van de AI scoren waarvan de horizon voorbij is ----
    # Kost niets (alleen koersen). Nu, omdat alle koersen er nu zijn; na de
    # ronde wordt de database klein gemaakt.
    from bot.ai import kalibratie

    gescoord = kalibratie.scoor(con, markt, cfg)
    if gescoord:
        print(f"{gescoord} kansen van de AI gescoord tegen wat er echt gebeurde.")

    # ---- 4c. bij een meetmoment: de willekeurige controle (verkennend) ----
    # Een berekening, geen portefeuilles. Nu, omdat alle koersen er nu zijn.
    from bot import willekeurig

    # Verkennend bijwerk: gaat hier iets mis, dan mag de rest van de nacht (de AI) er
    # niet onder lijden. Duurt bij het laatste meetmoment ruim tien minuten.
    try:
        controle = willekeurig.bij_meetmoment(con, cfg, markt, tot)
    except Exception as fout:  # noqa: BLE001
        con.rollback()
        controle = None
        print(f"Willekeurige controle mislukt ({type(fout).__name__}: {fout}); de ronde gaat door.")
        waarschuwingen.append(f"LET OP: de willekeurige controle is mislukt ({type(fout).__name__}).")
    if controle:
        print(f"\n{controle}")
        args.berichten.append(controle)

    # ---- 5. de AI-analist ----
    ai_regels: list[str] = []
    if not args.geen_ai and not _ai_mag(args):
        print(
            "\nAI-analist overgeslagen: dit is niet de echte database. De AI kost echt geld;\n"
            "gebruik --ai-op-kopie als je dat hier toch wilt."
        )
        ai_regels = ["AI-analist overgeslagen (niet de echte database)."]
    elif not args.geen_ai:
        ai_regels = _ai_ronde(
            con, cfg, markt, tot, nieuw_nieuws=not args.geen_data, ingehaald=nieuwe_dagen
        )

    # ---- 6. het weekrapport ----
    from bot import weekrapport

    extra_dag = (cfg.get("proefweek") or {}).get("extra_weekrapport_op") if cfg["modus"] == "proefweek" else None
    extra_rapport = bool(extra_dag) and str(extra_dag) == vandaag_utc.isoformat()
    if args.weekrapport == "ja" or (
        args.weekrapport == "auto" and (extra_rapport or weekrapport.is_nodig(con, cfg, tot))
    ):
        print("\nWeekrapport")
        print("-" * 60)
        client = None
        if conf.sleutel("ANTHROPIC_API_KEY") and not args.geen_ai and _ai_mag(args):
            from bot.ai.ronde import maak_client

            client = maak_client(con, cfg)
        week = weekrapport.maak(con, cfg, tot, client=client)
        if week.al_gemaakt:
            print(f"Er was al een weekrapport over {tot}; niet opnieuw gemaakt (en niet opnieuw betaald).")
        else:
            print(week.tekst)
            args.berichten.append(week.tekst)
            args.berichten.extend(week.extra_berichten)

    # ---- 7. het dagbericht ----
    print("\n" + "=" * 60)
    print(overzicht.dagbericht(con, tot))
    print("=" * 60)

    extra = list(voor_aan) + list(antwoorden) + list(ai_regels)
    if waarschuwingen:
        extra.append("Let op bij het ophalen van koersen:")
        extra.extend(f"  {w}" for w in waarschuwingen[:5])
    telegram_tekst = overzicht.telegram_dagbericht(con, tot, extra=extra)

    # De ronde van deze UTC-dag is compleet: de herkansing hoeft niets meer te doen.
    database.zet_instelling(con, sleutel_ronde(vandaag_utc), "klaar")
    con.commit()
    con.close()
    return 0, telegram_tekst


def main() -> int:
    p = argparse.ArgumentParser(description="De dagelijkse ronde van de bot")
    p.add_argument("--geen-data", action="store_true", help="koersen niet ophalen")
    p.add_argument("--jaren", type=float, default=3.0, help="hoeveel geschiedenis ophalen (MA200 en de backtest-eis hebben dit nodig)")
    p.add_argument("--tot", default=None, help="tot en met deze datum (JJJJ-MM-DD)")
    p.add_argument("--db", default=None, help="pad naar de database")
    p.add_argument("--start", default=None, help="startdatum van de meting vastleggen")
    p.add_argument("--geen-ai", action="store_true", help="de AI-analist overslaan")
    p.add_argument("--telegram", action="store_true", help="een bericht sturen")
    p.add_argument("--lokaal", action="store_true", help="ook lokaal draaien als de meting op GitHub loopt")
    p.add_argument(
        "--ai-op-kopie", action="store_true",
        help="de AI ook laten draaien (en betalen) als --db naar een kopie wijst",
    )
    p.add_argument(
        "--weekrapport", choices=["auto", "ja", "nee"], default="auto",
        help="auto: alleen op de rapportdag uit config.yaml",
    )
    p.add_argument(
        "--omschakelen", choices=["auto", "ja"], default="auto",
        help="ja: nu van de proefweek naar de echte meting (gebeurt anders vanzelf)",
    )
    p.add_argument(
        "--herkansing", choices=["ja", "nee"], default="nee",
        help="ja: de tweede geplande ronde van de nacht; doet alleen iets als de eerste niet compleet was",
    )
    p.add_argument(
        "--gepland", choices=["ja", "nee"], default="nee",
        help="ja: gestart door de planning van GitHub (voor het koerslog), niet met de hand",
    )
    args = p.parse_args()
    args.label = ""

    from bot import telegram

    def label(tekst: str) -> str:
        return f"{args.label}\n{tekst}" if args.label else tekst

    try:
        code, tekst = ronde(args)
    except Exception as fout:
        traceback.print_exc()
        if args.telegram and telegram.is_ingesteld():
            try:
                telegram.stuur(label(
                    "Paper trading: de dagelijkse ronde is mislukt.\n\n"
                    f"{type(fout).__name__}: {str(fout)[:500]}\n\n"
                    "De database is niet half bijgewerkt: elke dag gaat in een keer of "
                    "niet. Kijk in de logboeken van GitHub Actions voor details."
                ))
            except telegram.TelegramFout as tfout:
                print(f"Ook de foutmelding naar Telegram lukte niet: {tfout}")
        return 1

    # Een herkansing die niets hoefde te doen: geen bericht (de eerste ronde heeft het
    # zijne al gestuurd), en een briefje voor de workflow, zodat die geen dashboard
    # bouwt uit een database zonder koersen.
    briefje = conf.PROJECT / OVERGESLAGEN_BESTAND
    briefje.unlink(missing_ok=True)
    if getattr(args, "overgeslagen", False):
        if args.db is None:
            briefje.write_text("De herkansing hoefde niets te doen.\n", encoding="utf-8")
        return 0

    if args.telegram:
        if not telegram.is_ingesteld():
            print("\nTelegram overgeslagen: TELEGRAM_BOT_TOKEN of TELEGRAM_CHAT_ID ontbreekt.")
        elif code != 0 or tekst is None:
            try:
                telegram.stuur(label(f"Paper trading: de dagelijkse ronde stopte (code {code}). Zie de logboeken."))
            except telegram.TelegramFout as tfout:
                print(f"Telegram lukte niet: {tfout}")
        else:
            for bericht in [tekst, *getattr(args, "berichten", [])]:
                try:
                    delen = telegram.stuur(label(bericht), stil=True)
                    print(f"\nTelegram: bericht verstuurd ({delen} deel/delen).")
                except telegram.TelegramFout as tfout:
                    print(f"\nTelegram lukte niet: {tfout}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
