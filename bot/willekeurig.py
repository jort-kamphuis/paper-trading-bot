"""Willekeurige controleportefeuilles: hoe goed doet toeval het met dezelfde regels?

Dit zijn geen echte portefeuilles. Het is een berekening achteraf, bij de
meetmomenten of op verzoek (scripts/willekeurige_controle.py). Ze staan niet in de
database en handelen niet mee.

Elke willekeurige portefeuille volgt precies de regels van ai_rangorde: altijd
belegd in 10 symbolen van de AI-lijst, 10% per positie, hooguit 2 crypto, wisselen
alleen na de houdtijd van 14 kalenderdagen, kopen en verkopen tegen de
openingskoers van de volgende handelsdag, met dezelfde kosten en slippage en met
dividend. Het enige verschil: de rangorde is elke nacht geloot in plaats van door
de AI gemaakt. Staat ai_rangorde hoog in die verdeling, dan deed de rangorde van de
AI het beter dan loten.

Verkennend. De toets van de hoofdvraag is en blijft de vergelijking met gelijk_ai
op de meetmomenten (bot/meting.py). Een kanttekening: een gelote rangorde verandert
elke nacht helemaal, die van de AI niet. De willekeurige portefeuilles wisselen
daardoor vaker en betalen meer kosten; daarom staat de uitkomst er ook zonder
kosten bij.
"""

from __future__ import annotations

import json
import random
import sqlite3
from dataclasses import dataclass

from bot.ai import afgeleid
from bot.ai.analist import Beoordeling
from bot.markt import Markt
from bot.portefeuille import nieuwe_portefeuille

ZAAD = 20261123  # vast, zodat dezelfde koersen altijd dezelfde uitkomst geven


@dataclass
class Controle:
    van: str
    tot: str
    aantal: int
    rendementen_pct: list[float]          # na kosten
    rendementen_zonder_kosten_pct: list[float]

    def plek(self, rendement_pct: float, zonder_kosten: bool = False) -> float:
        """Het deel (0 tot 1) van de willekeurige portefeuilles dat het slechter deed dan dit rendement."""
        lijst = self.rendementen_zonder_kosten_pct if zonder_kosten else self.rendementen_pct
        return sum(1 for r in lijst if r < rendement_pct) / len(lijst) if lijst else 0.0

    def mediaan(self, zonder_kosten: bool = False) -> float:
        lijst = sorted(self.rendementen_zonder_kosten_pct if zonder_kosten else self.rendementen_pct)
        n = len(lijst)
        return 0.0 if not n else (lijst[n // 2] if n % 2 else 0.5 * (lijst[n // 2 - 1] + lijst[n // 2]))


def _een_portefeuille(
    markt: Markt, cfg: dict, symbolen: list[str], dagen: list[str], beursdagen: set[str],
    slot_per_dag: dict[str, dict[str, float]], rng: random.Random, kosten: bool,
) -> float:
    """Het eindrendement (%) van een portefeuille die elke nacht een gelote rangorde volgt."""
    inst = dict(cfg["algemeen"])
    if not kosten:
        inst["kosten_pct"], inst["slippage_pct"] = 0.0, 0.0
    pf = nieuwe_portefeuille("willekeurig", "willekeurig", inst, gestart_op=dagen[0])
    regels = cfg["ai"]["beslisregel"]
    houdtijd = int(regels["houdtijd_kalenderdagen"])
    max_posities = int(inst.get("max_posities", 10))
    wachtrij: list[tuple[str, str, str]] = []  # (symbool, actie, besluitdag)

    for dag in dagen:
        # 1. dividend, dan de orders van eerder (verkopen eerst), zoals de motor.
        for symbool, positie in list(pf.posities.items()):
            bar = markt.bar(symbool, dag)
            if bar is not None and bar.dividend and bar.dividend > 0 and positie.gekocht_op < dag:
                pf.ontvang_dividend(symbool, bar.dividend, dag)
        blijft: list[tuple[str, str, str]] = []
        # De waarde waarop een aankoop wordt gebaseerd: tegen de koersen van de
        # beslisdag, bepaald voordat er vandaag iets is uitgevoerd (zoals de motor).
        waarde_op = {b: pf.totale_waarde(slot_per_dag[b]) for b in {w[2] for w in wachtrij}}
        for symbool, actie, besluit in sorted(wachtrij, key=lambda w: 0 if w[1] == "VERKOOP" else 1):
            bar = markt.bar(symbool, dag)
            if dag <= besluit or bar is None:
                blijft.append((symbool, actie, besluit))
                continue
            if actie == "VERKOOP":
                pf.verkoop(symbool=symbool, datum=dag, besluit_datum=besluit, open_koers=bar.open,
                           valuta=bar.valuta, eurusd=0.0)
            else:
                pf.koop(symbool=symbool, datum=dag, besluit_datum=besluit, open_koers=bar.open,
                        valuta=bar.valuta, eurusd=0.0, bedrag_usd=waarde_op[besluit] * pf.positie_pct / 100.0)
        wachtrij = blijft

        # 2. beslissen, alleen op beursdagen: een gelote rangorde, dezelfde wisselregels.
        if dag not in beursdagen:
            continue
        kopen = {s for s, a, _ in wachtrij if a == "KOOP"}
        verkopen = {s for s, a, _ in wachtrij if a == "VERKOOP"}
        vol = len((set(pf.posities) - verkopen) | kopen) >= max_posities
        om = any(afgeleid._houdtijd_om(p, dag, houdtijd) for s, p in pf.posities.items() if s not in verkopen)
        if vol and not om:
            continue  # niets te doen: scheelt het loten
        loting = {
            s: Beoordeling(symbool=s, datum=dag, referentie="", kans=rng.random(), verwacht_pct=0.0,
                           stappen={"kenmerken": {"basiskans": 0.0}})
            for s in symbolen if markt.bar(s, dag) is not None
        }
        keuze = afgeleid.kies_rangorde(loting, pf.posities, kopen, verkopen, dag, regels, max_posities, None)
        for symbool in keuze.herbevestigd:
            pf.posities[symbool].bevestigd_op = dag
        wachtrij += [(o.symbool, o.actie, dag) for o in keuze.orders]

    start = float(inst["start_kapitaal_usd"])
    return 100.0 * (pf.totale_waarde(slot_per_dag[dagen[-1]]) / start - 1.0)


def simuleer(markt: Markt, cfg: dict, symbolen: list[str], van: str, tot: str, aantal: int = 1000,
             zaad: int = ZAAD) -> Controle:
    """Laat 'aantal' willekeurige portefeuilles de periode doorlopen, met en zonder kosten."""
    kalender = (cfg.get("rapport") or {}).get("kalender_symbool", "SPY")
    aanwezig = [s for s in symbolen if markt.heeft(s)]
    dagen = [d for d in markt.datums if van <= d <= tot]
    if len(dagen) < 2 or len(aanwezig) < 2:
        return Controle(van, tot, 0, [], [])
    beursdagen = set(markt.handelsdagen_van(kalender)) if markt.heeft(kalender) else set(dagen)
    slot_per_dag = {d: markt.slotkoersen_usd(d) for d in dagen}
    met, zonder = [], []
    for i in range(aantal):
        # Dezelfde loting met en zonder kosten, zodat alleen de kosten verschillen.
        met.append(_een_portefeuille(markt, cfg, aanwezig, dagen, beursdagen, slot_per_dag,
                                     random.Random(zaad + i), kosten=True))
        zonder.append(_een_portefeuille(markt, cfg, aanwezig, dagen, beursdagen, slot_per_dag,
                                        random.Random(zaad + i), kosten=False))
    return Controle(van, tot, aantal, met, zonder)


def rendement_van(con: sqlite3.Connection, pf: str, van: str, tot: str) -> float | None:
    """Het rendement (%) van een echte portefeuille over de periode, uit de dagstanden."""
    rijen = con.execute(
        "SELECT totaal_usd FROM waarde WHERE portefeuille = ? AND datum >= ? AND datum <= ? ORDER BY datum",
        (pf, van, tot),
    ).fetchall()
    if len(rijen) < 2 or not rijen[0]["totaal_usd"]:
        return None
    return 100.0 * (rijen[-1]["totaal_usd"] / rijen[0]["totaal_usd"] - 1.0)


def als_tekst(c: Controle, pf: str, rendement_pct: float | None) -> str:
    from bot.tekst import getal

    if not c.aantal:
        return "Willekeurige controle: te weinig koersen om iets uit te rekenen."
    kop = (
        f"Willekeurige controle ({c.van} tot en met {c.tot}, verkennend): {getal(c.aantal, 0)} gelote "
        f"portefeuilles met dezelfde regels als {pf}. Mediaan {getal(c.mediaan(), 1, teken=True)}% na kosten, "
        f"{getal(c.mediaan(zonder_kosten=True), 1, teken=True)}% zonder kosten."
    )
    if rendement_pct is None:
        return kop + f" Van {pf} zijn er nog te weinig dagstanden."
    return kop + (
        f" {pf} haalde {getal(rendement_pct, 1, teken=True)}%: beter dan "
        f"{getal(100 * c.plek(rendement_pct), 0)}% van de gelote portefeuilles na kosten, en dan "
        f"{getal(100 * c.plek(rendement_pct, zonder_kosten=True), 0)}% als de gelote geen kosten betalen. "
        f"De gelote portefeuilles wisselen vaker, dus het eerlijke getal ligt tussen die twee."
    )


# ---------------------------------------------- bij een meetmoment (nachtronde)


def bij_meetmoment(con: sqlite3.Connection, cfg: dict, markt: Markt, tot: str, aantal: int = 1000) -> str | None:
    """Reken de controle uit zodra een meetmoment bereikt is. Een keer per moment; geeft de tekst terug.

    Alleen in de echte meting. De uitkomst wordt bewaard (tabel instellingen), zodat
    hij niet elke nacht opnieuw wordt uitgerekend en later nog te lezen is.
    """
    from bot import database, meting
    from bot.opzet import ai_symbolen

    if cfg.get("modus") != "echt":
        return None
    m = cfg.get("meting") or {}
    pf, start = str(m.get("ai_portefeuille", "ai_rangorde")), str(m.get("start") or "")
    for moment in meting.momenten(cfg):
        datum = moment["datum"]
        sleutel = f"willekeurige_controle_{datum}"
        if tot < datum or database.lees_instelling(con, sleutel) is not None:
            continue
        c = simuleer(markt, cfg, ai_symbolen(cfg, markt), start, datum, aantal=aantal)
        rendement = rendement_van(con, pf, start, datum)
        tekst = als_tekst(c, pf, rendement)
        database.zet_instelling(con, sleutel, json.dumps({
            "van": c.van, "tot": c.tot, "aantal": c.aantal, "portefeuille": pf, "rendement_pct": rendement,
            "mediaan_pct": c.mediaan() if c.aantal else None,
            "mediaan_zonder_kosten_pct": c.mediaan(zonder_kosten=True) if c.aantal else None,
            "plek": c.plek(rendement) if c.aantal and rendement is not None else None,
            "plek_zonder_kosten": c.plek(rendement, zonder_kosten=True) if c.aantal and rendement is not None else None,
            "tekst": tekst,
        }, ensure_ascii=False))
        return tekst
    return None
