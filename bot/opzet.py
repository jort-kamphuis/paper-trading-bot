"""Zet de motor op met alle strategieën en hun portefeuilles.

Dit staat apart zodat de backtest, de dagelijkse ronde en het overzicht
gegarandeerd met dezelfde opstelling werken.

De portefeuilles van de echte meting:
* momentum, mean_reversion, trend: de regels op alle symbolen;
* momentum_ai, mean_reversion_ai, trend_ai: dezelfde regels op de AI-lijst
  (alleen als de AI niet alle symbolen volgt);
* benchmark_spy, benchmark_btc: alles in een keer in SPY of BTC;
* gelijk_alle (en gelijk_ai): gelijk verdeeld kopen en vasthouden;
* ai_analist, ai_controle_haiku, ai_enkel: de AI;
* challengers: lopende proeven en aangenomen verbeteringen.
"""

from __future__ import annotations

import copy
import sqlite3

from bot import config as conf
from bot.markt import Markt
from bot.motor import Motor
from bot.strategieen import MeanReversion, Momentum, TrendVolgend, maak_strategieen
from bot.strategieen.benchmarks import GelijkVerdeeld, KoopEnHoud

# Onder deze sleutel onthoudt de bot wanneer de echte meting begon.
SLEUTEL_START = "start_datum"

SOORTEN = {"momentum": Momentum, "mean_reversion": MeanReversion, "trend": TrendVolgend}


def ai_symbolen(cfg: dict, markt: Markt) -> list[str]:
    return [s for s in cfg.get("ai_watchlist", []) if markt.heeft(s)]


def ai_volgt_alles(cfg: dict) -> bool:
    return set(cfg.get("ai_watchlist", [])) >= set(conf.alle_symbolen(cfg))


def bouw_motor(
    con: sqlite3.Connection,
    cfg: dict,
    markt: Markt,
    wisselkoers,
    begin: str,
    stil: bool = True,
    met_ai: bool = False,
    met_challengers: bool = False,
    met_extra: bool | str = False,
) -> Motor:
    """Maak de motor met alle regelstrategieën en de meetlatten.

    met_ai staat standaard uit. De backtest mag de AI-analist nooit meenemen:
    het nieuws van toen is niet meer op te halen, dus elke AI-beslissing over
    het verleden zou gebaseerd zijn op nieuws van later.
    """
    motor = Motor(con, cfg, markt, wisselkoers)

    symbolen = conf.alle_symbolen(cfg)
    aanwezig = [s for s in symbolen if markt.heeft(s)]
    ontbreekt = [s for s in symbolen if not markt.heeft(s)]
    if ontbreekt and not stil:
        print(f"Geen koersen voor: {ontbreekt}")
    ai_lijst = ai_symbolen(cfg, markt)
    deellijst = bool(ai_lijst) and not ai_volgt_alles(cfg)

    # ---- de regels ----
    for strategie in maak_strategieen(cfg):
        motor.voeg_toe(strategie, aanwezig, gestart_op=begin)
    if deellijst and cfg["strategieen"].get("ook_op_ai_lijst"):
        for strategie in maak_strategieen(cfg):
            strategie.soort = strategie.naam
            strategie.naam = f"{strategie.naam}_ai"
            motor.voeg_toe(strategie, ai_lijst, gestart_op=begin)

    # ---- de meetlatten ----
    meetlat = cfg["strategieen"]["benchmarks"]
    if meetlat["actief"]:
        for symbool in meetlat["posities"]:
            if markt.heeft(symbool):
                motor.voeg_toe(KoopEnHoud(symbool), [symbool], gestart_op=begin)
            elif not stil:
                print(f"Meetlat {symbool} overgeslagen: geen koersen")
        if meetlat.get("gelijk_verdeeld"):
            motor.voeg_toe(GelijkVerdeeld("gelijk_alle", aanwezig), aanwezig, gestart_op=begin)
            if deellijst:
                motor.voeg_toe(GelijkVerdeeld("gelijk_ai", ai_lijst), ai_lijst, gestart_op=begin)
            # Per soort, over de symbolen waaruit de AI kiest: aandelen plus ETF's, en
            # crypto. Zo is te zien of een voorsprong komt door het kiezen binnen een
            # soort, of alleen door een voorkeur voor crypto of juist voor aandelen.
            from bot.config import is_crypto

            per_soort = {
                "gelijk_aandelen": [s for s in (ai_lijst or aanwezig) if not is_crypto(s)],
                "gelijk_crypto": [s for s in (ai_lijst or aanwezig) if is_crypto(s)],
            }
            for naam, lijst in per_soort.items():
                if lijst:
                    motor.voeg_toe(GelijkVerdeeld(naam, lijst), lijst, gestart_op=begin)

    # ---- de AI ----
    if met_ai:
        from bot.ai.ronde import ai_portefeuilles
        from bot.strategieen.ai_analist import AIStrategie

        for p in ai_portefeuilles(cfg):
            motor.voeg_toe(
                AIStrategie(p["naam"], model_override=p.get("model"), soort=p.get("soort", "debat")),
                ai_lijst,
                gestart_op=begin,
            )
        # Afgeleide portefeuilles: ze handelen op de kansen hierboven, zonder de API
        # (bot/ai/afgeleid.py). In de motor zijn het gewone portefeuilles.
        from bot.ai.afgeleid import afgeleide_portefeuilles

        for p in afgeleide_portefeuilles(cfg):
            # Een afgeleide met een eigen startdag (de combinatie) bestaat pas vanaf die dag.
            start = max(begin, p["start"]) if p.get("start") else begin
            if p.get("start") and (not markt.datums or markt.datums[-1] < start):
                continue
            motor.voeg_toe(AIStrategie(p["naam"], soort=p["soort"]), ai_lijst, gestart_op=start)

    # ---- de extra portefeuilles ----
    # Ze komen achteraan en krijgen hun eigen lijst mee; wat hierboven staat, verandert
    # er niet door. met_extra=True: vanaf de startdag uit config.yaml (de dagelijkse
    # ronde). Een datum: vanaf die dag (de backtest, als controle op bouwfouten).
    if met_extra:
        voeg_extra_toe(motor, cfg, markt, begin=begin if met_extra is True else str(met_extra),
                       vanaf_config=met_extra is True, stil=stil)

    # ---- challengers ----
    if met_challengers:
        # Een lopende proef draait als paar: A (huidig) en B (voorstel), met de
        # instellingen zoals die bij de start zijn vastgelegd. Een aangenomen
        # verbetering draait door als eigen portefeuille.
        from bot.challenger import strategieen_voor

        for strategie, portefeuille, instellingen, gestart_op in strategieen_voor(con):
            soort = SOORTEN.get(strategie)
            if soort is None:
                continue
            exemplaar = soort(copy.deepcopy(instellingen))
            exemplaar.naam = portefeuille
            exemplaar.soort = strategie
            exemplaar.variant = "challenger"
            motor.voeg_toe(exemplaar, aanwezig, gestart_op=gestart_op)

    return motor


def voeg_extra_toe(motor: Motor, cfg: dict, markt: Markt, begin: str, vanaf_config: bool, stil: bool = True) -> list[str]:
    """Zet de extra portefeuilles in de motor. Geeft terug wat is overgeslagen, en waarom."""
    from bot.strategieen import extra

    inst = extra.instellingen(cfg)
    overgeslagen: list[str] = []
    if not inst.get("actief"):
        return overgeslagen
    start = str(inst["start"]) if vanaf_config else begin
    start = max(start, begin)
    if not markt.datums or markt.datums[-1] < start:
        return overgeslagen  # de startdag is nog niet bereikt: nog geen portefeuilles aanmaken
    eigen = set(conf.extra_symbolen(cfg))
    for p in extra.portefeuilles(cfg):
        nodig = extra.nodig(cfg, p)
        lijst = [s for s in nodig if markt.heeft(s)]
        vast_lijstje = p.get("lijst") != "aandelen"  # een rangorde over de aandelen kan zonder een enkel aandeel
        mist = [s for s in nodig if not markt.heeft(s)] if vast_lijstje else []
        if mist or not lijst:
            tekst = f"{p['naam']} overgeslagen: geen koersen voor {', '.join(mist) or 'zijn symbolen'}"
            overgeslagen.append(tekst)
            if not stil:
                print(tekst)
            continue
        motor.voeg_toe(extra.maak(cfg, p), lijst, gestart_op=start, vereist=[s for s in nodig if s in eigen])
    motor.extra_overgeslagen = overgeslagen
    return overgeslagen
