"""Afgeleide AI-portefeuilles: ze handelen op kansen die al gemaakt zijn, zonder de API.

Elke nacht geeft de AI per symbool een kans. De gewone AI-portefeuilles kopen
alleen bij een kans van 0,55 of meer; in de eerste proefnacht haalde geen enkel
symbool dat. Deze portefeuilles gebruiken dezelfde kansen anders. Ze kosten niets
extra: ze lezen wat er die nacht al in de tabel ai_besluiten staat.

* rangorde: altijd belegd in de 10 symbolen met de grootste voorsprong (kans min
  de basiskans van dat symbool), ook als die voorsprong nul of negatief is. Dit is
  de portefeuille van de hoofdvraag: zit er informatie in de RANGORDE van de AI?
* rangorde_omgekeerd: precies het spiegelbeeld, de 10 met de kleinste voorsprong.
  De controle: als de rangorde iets betekent, hoort deze het slechter te doen.
* consensus: koopt alleen wat alle bronnen (debat, enkele aanroep, Haiku) boven de
  basiskans zetten. Niet altijd belegd.
* combinatie: de rangorde van de AI en twee regels uit de literatuur, even zwaar.
  De helft van de score is de plek in de AI-rangorde, een kwart de plek op
  momentum (rendement van 12 tot 1 maand geleden) en een kwart de plek op lage
  schommeling (3 jaar). Altijd belegd in de beste 10. Voegt de AI iets toe aan
  regels, of regels aan de AI? Start later dan de rest (zie 'start' in config.yaml).
* rangorde_gemiddeld: dezelfde regels als de rangorde, maar op het GEMIDDELDE van
  de kansen van meerdere bronnen (het debat, de enkele aanroep en Haiku). Waarom:
  bij vijf keer dezelfde invoer bleek de top 10 van een enkele bron sterk te
  wisselen (experiment van november 2026: maar 3 van de 10 elke keer dezelfde). Een
  gemiddelde over drie onafhankelijke antwoorden is rustiger. Verkennend; de
  hoofdvraag blijft de gewone rangorde op een bron. Start later dan de rest.

Voor allemaal: 10% per positie, hooguit 10 posities, hooguit 2 crypto, en wisselen
alleen na de houdtijd van 14 kalenderdagen. Staat een positie dan nog in de
doelgroep, dan blijft hij (herbevestigd); anders gaat hij eruit.

Bij een gelijke voorsprong (het model geeft kansen in stappen van 0,01, dus dat
komt vaak voor) beslist de verwachting gedeeld door de dagschommeling, en daarna
de naam van het symbool. Zo is de keuze altijd dezelfde bij dezelfde kansen. Die
tweede sleutel is ook een signaal van de AI: de verwachting komt uit hetzelfde
antwoord als de kans; alleen de dagschommeling rekent de code zelf uit.

In een nacht waarin een bron niet alles kon beoordelen, wordt er niet gekocht:
dan zou de rangorde scheef zijn naar wat toevallig wel beoordeeld is.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date

from bot.ai import beslisregel
from bot.ai.analist import Beoordeling
from bot.ai.kostenprognose import GEEN_KOERS
from bot.config import is_crypto
from bot.markt import Markt
from bot.portefeuille import Portefeuille, Positie
from bot.strategieen.basis import Order
from bot.tekst import getal

RANGORDE = "rangorde"
OMGEKEERD = "rangorde_omgekeerd"
CONSENSUS = "consensus"
COMBINATIE = "combinatie"
GEMIDDELD = "rangorde_gemiddeld"
SOORTEN = (RANGORDE, OMGEKEERD, CONSENSUS, COMBINATIE, GEMIDDELD)


def afgeleide_portefeuilles(cfg: dict) -> list[dict]:
    """De afgeleide portefeuilles uit de instellingen: naam, soort en de bron(nen) van de kansen."""
    if not cfg.get("ai", {}).get("actief"):
        return []
    uit = []
    for p in cfg["ai"].get("afgeleid") or []:
        soort = str(p["soort"])
        if soort not in SOORTEN:
            raise ValueError(f"onbekende soort afgeleide portefeuille: {soort}")
        bronnen = [str(b) for b in (p.get("bronnen") or [p["bron"]])]
        uit.append({"naam": str(p["naam"]), "soort": soort, "bronnen": bronnen,
                    "start": str(p["start"]) if p.get("start") else None})
    return uit


@dataclass
class Uitkomst:
    portefeuille: str = ""
    orders: list[Order] = field(default_factory=list)
    herbevestigd: list[str] = field(default_factory=list)
    compleet: bool = True
    overgeslagen: str | None = None


def voorsprong(b: Beoordeling, regels: dict, basiskansen: dict | None) -> float:
    """De kans min de basiskans van dat symbool (de basiskans die het model zelf zag)."""
    return float(b.kans) - beslisregel.verkoopgrens(b, regels, basiskansen)


def rangschik(
    beoordelingen: dict[str, Beoordeling], regels: dict, basiskansen: dict | None, omgekeerd: bool = False
) -> list[tuple[str, float]]:
    """Alle bruikbare symbolen op volgorde: de grootste voorsprong eerst (of de kleinste, omgekeerd)."""
    teken = -1.0 if omgekeerd else 1.0
    rijen = [
        (s, round(voorsprong(b, regels, basiskansen), 6), beslisregel._verwacht_per_schommeling(b))
        for s, b in beoordelingen.items() if b.bruikbaar
    ]
    rijen.sort(key=lambda r: (-teken * r[1], -teken * r[2], r[0]))
    return [(s, v) for s, v, _ in rijen]


def _doelgroep(volgorde: list[str], max_posities: int, max_crypto: int | None) -> list[str]:
    """De eerste 'max_posities' van de volgorde, met hooguit 'max_crypto' cryptosymbolen."""
    uit: list[str] = []
    crypto = 0
    for s in volgorde:
        if len(uit) >= max_posities:
            break
        if is_crypto(s):
            if max_crypto is not None and crypto >= int(max_crypto):
                continue
            crypto += 1
        uit.append(s)
    return uit


def _houdtijd_om(positie: Positie, datum: str, dagen: int) -> bool:
    sinds = positie.bevestigd_op or positie.gekocht_op
    return (date.fromisoformat(datum) - date.fromisoformat(sinds)).days >= dagen


def _wissel(
    volgorde: list[str],
    redenen: dict[str, str],
    posities: dict[str, Positie],
    wachtende_kopen: set[str],
    wachtende_verkopen: set[str],
    datum: str,
    regels: dict,
    max_posities: int,
    kopen_toegestaan: bool,
    altijd_vol: bool,
) -> Uitkomst:
    """Het gedeelde deel: verkopen na de houdtijd, en vrije plekken vullen in de volgorde."""
    uit = Uitkomst()
    houdtijd = int(regels["houdtijd_kalenderdagen"])
    max_crypto = regels.get("max_crypto")
    doel = set(_doelgroep(volgorde, max_posities, max_crypto))

    verkocht: set[str] = set()
    for symbool, positie in posities.items():
        if symbool in wachtende_verkopen or not _houdtijd_om(positie, datum, houdtijd):
            continue
        if symbool in doel:
            uit.herbevestigd.append(symbool)
        else:
            waarom = "staat niet meer in de doelgroep" if symbool in redenen else "geen bruikbare beoordeling"
            uit.orders.append(Order(symbool=symbool, actie="VERKOOP",
                                    reden=f"houdtijd van {houdtijd} dagen om en {waarom}"))
            verkocht.add(symbool)

    if not kopen_toegestaan:
        return uit

    bezet = (set(posities) - wachtende_verkopen - verkocht) | wachtende_kopen
    vrij = max(0, max_posities - len(bezet))
    crypto = sum(1 for s in bezet if is_crypto(s))
    for symbool in volgorde:
        if vrij <= 0:
            break
        if symbool in bezet or symbool in verkocht:
            continue
        if not altijd_vol and symbool not in doel:
            continue
        if is_crypto(symbool):
            if max_crypto is not None and crypto >= int(max_crypto):
                continue
            crypto += 1
        uit.orders.append(Order(symbool=symbool, actie="KOOP", reden=redenen[symbool]))
        vrij -= 1
    return uit


def kies_rangorde(
    beoordelingen: dict[str, Beoordeling],
    posities: dict[str, Positie],
    wachtende_kopen: set[str],
    wachtende_verkopen: set[str],
    datum: str,
    regels: dict,
    max_posities: int,
    basiskansen: dict | None,
    omgekeerd: bool = False,
    kopen_toegestaan: bool = True,
) -> Uitkomst:
    """Altijd belegd in de top van de rangorde; wisselen alleen na de houdtijd."""
    rang = rangschik(beoordelingen, regels, basiskansen, omgekeerd=omgekeerd)
    volgorde = [s for s, _ in rang]
    soort = "omgekeerde rangorde" if omgekeerd else "rangorde"
    redenen = {}
    for plek, (s, v) in enumerate(rang, 1):
        b = beoordelingen[s]
        basis = beslisregel.verkoopgrens(b, regels, basiskansen)
        redenen[s] = (
            f"{soort}: plek {plek} van {len(rang)}, kans {getal(b.kans, 2)} tegen een basiskans van "
            f"{getal(basis, 2)} (verschil {getal(v, 2, teken=True)})"
        )
    return _wissel(volgorde, redenen, posities, wachtende_kopen, wachtende_verkopen, datum, regels,
                   max_posities, kopen_toegestaan, altijd_vol=True)


def kies_consensus(
    per_bron: dict[str, dict[str, Beoordeling]],
    posities: dict[str, Positie],
    wachtende_kopen: set[str],
    wachtende_verkopen: set[str],
    datum: str,
    regels: dict,
    max_posities: int,
    basiskansen: dict | None,
    kopen_toegestaan: bool = True,
) -> Uitkomst:
    """Alleen kopen wat ELKE bron boven de basiskans zet; de sterkste gemiddelde voorsprong eerst."""
    bronnen = list(per_bron)
    kandidaten: list[tuple[str, float]] = []
    for symbool in sorted(set().union(*[set(d) for d in per_bron.values()]) if per_bron else set()):
        verschillen = []
        for bron in bronnen:
            b = per_bron[bron].get(symbool)
            if b is None or not b.bruikbaar:
                break
            v = voorsprong(b, regels, basiskansen)
            if v <= 1e-9:
                break
            verschillen.append(v)
        else:
            kandidaten.append((symbool, sum(verschillen) / len(verschillen)))
    kandidaten.sort(key=lambda r: (-round(r[1], 6), r[0]))
    volgorde = [s for s, _ in kandidaten]
    redenen = {
        s: f"consensus: alle {len(bronnen)} bronnen boven de basiskans, gemiddeld {getal(v, 2, teken=True)}"
        for s, v in kandidaten
    }
    return _wissel(volgorde, redenen, posities, wachtende_kopen, wachtende_verkopen, datum, regels,
                   max_posities, kopen_toegestaan, altijd_vol=False)


def kies_rangorde_gemiddeld(
    per_bron: dict[str, dict[str, Beoordeling]],
    posities: dict[str, Positie],
    wachtende_kopen: set[str],
    wachtende_verkopen: set[str],
    datum: str,
    regels: dict,
    max_posities: int,
    basiskansen: dict | None,
    kopen_toegestaan: bool = True,
) -> Uitkomst:
    """De rangorde op het gemiddelde van de bronnen; verder precies de regels van kies_rangorde.

    Per symbool het gemiddelde van de voorsprong (kans min basiskans) over alle bronnen.
    Bij een gelijk gemiddelde beslist het gemiddelde van 'verwachting gedeeld door de
    dagschommeling', en daarna de naam. Een symbool doet alleen mee als ELKE bron er
    een bruikbare kans voor heeft.
    """
    bronnen = list(per_bron)
    rijen: list[tuple[str, float, float]] = []
    gemiddelde_kans: dict[str, float] = {}
    for symbool in sorted(set.intersection(*[set(d) for d in per_bron.values()]) if per_bron else set()):
        lijst = [per_bron[bron][symbool] for bron in bronnen]
        if not all(x.bruikbaar for x in lijst):
            continue
        v = sum(voorsprong(x, regels, basiskansen) for x in lijst) / len(lijst)
        tweede = sum(beslisregel._verwacht_per_schommeling(x) for x in lijst) / len(lijst)
        rijen.append((symbool, round(v, 6), tweede))
        gemiddelde_kans[symbool] = sum(float(x.kans) for x in lijst) / len(lijst)
    rijen.sort(key=lambda r: (-r[1], -r[2], r[0]))
    volgorde = [s for s, _, _ in rijen]
    redenen = {}
    for plek, (s, v, _) in enumerate(rijen, 1):
        los = ", ".join(f"{bron} {getal(per_bron[bron][s].kans, 2)}" for bron in bronnen)
        redenen[s] = (
            f"rangorde op het gemiddelde: plek {plek} van {len(rijen)}, gemiddelde kans "
            f"{getal(gemiddelde_kans[s], 3)} ({los}), verschil met de basiskans {getal(v, 3, teken=True)}"
        )
    return _wissel(volgorde, redenen, posities, wachtende_kopen, wachtende_verkopen, datum, regels,
                   max_posities, kopen_toegestaan, altijd_vol=True)


# ------------------------------------------------- de AI en regels samen


def regelscores(markt: Markt, symbolen: list[str], datum: str) -> dict[str, tuple[float, float]]:
    """Per symbool: het rendement van 12 tot 1 maand geleden (%), en de dagschommeling over 3 jaar (%).

    Alleen symbolen waarvoor allebei te berekenen zijn.
    """
    uit: dict[str, tuple[float, float]] = {}
    for s in symbolen:
        jaar = markt.kalender_rendement(s, datum, 365)
        maand = markt.kalender_rendement(s, datum, 30)
        schommeling = markt.kalender_schommeling(s, datum, 1095)
        if jaar is None or maand is None or schommeling is None or maand <= -100.0:
            continue
        uit[s] = (100.0 * ((1.0 + jaar / 100.0) / (1.0 + maand / 100.0) - 1.0), schommeling)
    return uit


def _punten(volgorde: list[str]) -> dict[str, float]:
    """Van een volgorde (de beste eerst) naar punten: 1 voor de beste, 0 voor de laatste."""
    n = len(volgorde)
    return {s: (1.0 if n == 1 else 1.0 - i / (n - 1)) for i, s in enumerate(volgorde)}


def kies_combinatie(
    beoordelingen: dict[str, Beoordeling],
    scores: dict[str, tuple[float, float]],
    posities: dict[str, Positie],
    wachtende_kopen: set[str],
    wachtende_verkopen: set[str],
    datum: str,
    regels: dict,
    max_posities: int,
    basiskansen: dict | None,
    kopen_toegestaan: bool = True,
) -> Uitkomst:
    """De helft AI-rangorde, een kwart momentum, een kwart lage schommeling. Altijd belegd in de beste 10."""
    mee = {s: b for s, b in beoordelingen.items() if b.bruikbaar and s in scores}
    ai = _punten([s for s, _ in rangschik(mee, regels, basiskansen)])
    momentum = _punten(sorted(mee, key=lambda s: (-scores[s][0], s)))
    rustig = _punten(sorted(mee, key=lambda s: (scores[s][1], s)))
    totaal = {s: 0.5 * ai[s] + 0.25 * momentum[s] + 0.25 * rustig[s] for s in mee}
    volgorde = sorted(mee, key=lambda s: (-round(totaal[s], 9), s))
    redenen = {
        s: (
            f"combinatie: plek {plek} van {len(volgorde)}, score {getal(totaal[s], 2)} "
            f"(AI {getal(ai[s], 2)}, momentum {getal(momentum[s], 2)}, lage schommeling {getal(rustig[s], 2)})"
        )
        for plek, s in enumerate(volgorde, 1)
    }
    return _wissel(volgorde, redenen, posities, wachtende_kopen, wachtende_verkopen, datum, regels,
                   max_posities, kopen_toegestaan, altijd_vol=True)


# ------------------------------------------------------------------ de ronde


def _lees_bron(con: sqlite3.Connection, bron: str, datum: str, symbolen: list[str]) -> tuple[dict[str, Beoordeling], bool]:
    """De beoordelingen van een bron voor deze dag, en of die bron compleet was."""
    from bot.ai.ronde import _lees_beoordeling

    uit: dict[str, Beoordeling] = {}
    compleet = True
    for symbool in symbolen:
        b = _lees_beoordeling(con, bron, symbool, datum)
        if b is None:
            compleet = False
            continue
        if b.probleem == GEEN_KOERS:
            continue  # geen koers die dag: geen beoordeling nodig, wel compleet
        if not b.bruikbaar:
            compleet = False
            continue
        uit[symbool] = b
    return uit, compleet


def werk_bij(
    con: sqlite3.Connection, cfg: dict, markt: Markt, afgeleide: dict, datum: str, symbolen: list[str],
    afbouwen: bool = False,
) -> Uitkomst:
    """Laat een afgeleide portefeuille kiezen op de kansen van deze dag. Roept de API niet aan.

    'afbouwen': de meting is voorbij en de AI beoordeelt niets meer. Alleen dan
    worden posities zonder beoordeling verkocht zodra hun houdtijd om is. Tijdens
    de meting betekent een nacht zonder beoordelingen (tegoed op, storing) dat er
    niets verandert: anders zou de portefeuille van de hoofdvraag leeglopen.
    """
    naam = afgeleide["naam"]
    kalender = (cfg.get("rapport") or {}).get("kalender_symbool", "SPY")
    if markt.heeft(kalender) and not markt.is_handelsdag(kalender, datum):
        return Uitkomst(portefeuille=naam, overgeslagen=f"{datum} was geen beursdag")
    pf = Portefeuille.uit_database(con, naam, cfg["algemeen"])
    if pf is None:
        return Uitkomst(portefeuille=naam, overgeslagen=f"portefeuille {naam} bestaat nog niet")
    if pf.gestart_op and datum < pf.gestart_op:
        return Uitkomst(portefeuille=naam, overgeslagen=f"begint pas op {pf.gestart_op}")

    regels = cfg["ai"]["beslisregel"]
    basiskansen = cfg["ai"].get("basiskansen")
    per_bron: dict[str, dict[str, Beoordeling]] = {}
    compleet = True
    for bron in afgeleide["bronnen"]:
        per_bron[bron], ok = _lees_bron(con, bron, datum, symbolen)
        compleet = compleet and ok and bool(per_bron[bron])

    if not compleet and (any(per_bron.values()) or not afbouwen):
        # Een deel is beoordeeld en een deel niet (dan is de rangorde scheef), of er is
        # tijdens de meting niets beoordeeld: vannacht niets doen. Alleen na de
        # einddatum lopen de posities hieronder af na hun houdtijd.
        return Uitkomst(portefeuille=naam, compleet=False,
                        overgeslagen="niet alle symbolen zijn beoordeeld; vannacht geen wijzigingen")

    wachtend = con.execute("SELECT symbool, actie FROM wachtrij WHERE portefeuille = ?", (naam,)).fetchall()
    gedeeld = dict(
        posities=pf.posities,
        wachtende_kopen={r["symbool"] for r in wachtend if r["actie"] == "KOOP"},
        wachtende_verkopen={r["symbool"] for r in wachtend if r["actie"] == "VERKOOP"},
        datum=datum, regels=regels, max_posities=pf.max_posities or 10,
        basiskansen=basiskansen, kopen_toegestaan=compleet,
    )
    if afgeleide["soort"] == CONSENSUS:
        keuze = kies_consensus(per_bron, **gedeeld)
    elif afgeleide["soort"] == GEMIDDELD:
        keuze = kies_rangorde_gemiddeld(per_bron, **gedeeld)
    elif afgeleide["soort"] == COMBINATIE:
        bron = per_bron[afgeleide["bronnen"][0]]
        keuze = kies_combinatie(bron, regelscores(markt, list(bron), datum), **gedeeld)
    else:
        keuze = kies_rangorde(per_bron[afgeleide["bronnen"][0]], omgekeerd=afgeleide["soort"] == OMGEKEERD, **gedeeld)

    for order in keuze.orders:
        con.execute(
            """INSERT INTO wachtrij (portefeuille, symbool, actie, reden, zekerheid, besluit_datum)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(portefeuille, symbool, actie, besluit_datum) DO NOTHING""",
            (naam, order.symbool, order.actie, order.reden[:1000], order.zekerheid, datum),
        )
    for symbool in keuze.herbevestigd:
        con.execute("UPDATE posities SET bevestigd_op=? WHERE portefeuille=? AND symbool=?", (datum, naam, symbool))
    con.commit()
    keuze.portefeuille = naam
    keuze.compleet = compleet
    return keuze
