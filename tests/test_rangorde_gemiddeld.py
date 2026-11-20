"""Tests voor ai_rangorde_gemiddeld: de rangorde op het gemiddelde van drie bronnen.

Toegevoegd op 20 november 2026. Aanleiding: bij vijf keer dezelfde invoer wisselde de
top 10 van een enkele bron sterk. Deze portefeuille gebruikt dezelfde regels als
ai_rangorde (10 posities van 10%, hooguit 2 crypto, houdtijd van 14 dagen, altijd
belegd), maar op het gemiddelde van de kansen van ai_analist, ai_enkel en
ai_controle_haiku. Gratis (geen API), verkennend, en de hoofdvraag verandert niet.
"""

from __future__ import annotations

import copy

import pytest

from bot import config as conf
from bot.ai import afgeleid
from bot.ai import ronde as ronde_mod
from bot.portefeuille import nieuwe_portefeuille
from tests.conftest import INSTELLINGEN, maak_markt, werkdagen
from tests.test_afgeleid import AANDELEN, BASIS, DAG, REGELS, b, gekocht, positie, verkocht

ECHT = conf.laad()
BRONNEN = ["ai_analist", "ai_enkel", "ai_controle_haiku"]
GEMIDDELD = {"naam": "ai_rangorde_gemiddeld", "soort": "rangorde_gemiddeld", "bronnen": BRONNEN, "start": "2026-11-30"}
SYMBOLEN = [f"S{i:02d}" for i in range(14)]


def kies(per_bron: dict[str, list], posities=None, kopen=(), verkopen=(), **extra):
    return afgeleid.kies_rangorde_gemiddeld(
        {bron: {x.symbool: x for x in lijst} for bron, lijst in per_bron.items()},
        posities or {}, set(kopen), set(verkopen), DAG, REGELS, 10, BASIS, **extra)


def drie(kansen: dict[str, tuple[float, float, float]], **kw) -> dict[str, list]:
    """Per symbool de kans van elk van de drie bronnen."""
    return {bron: [b(s, k[i], **kw) for s, k in kansen.items()] for i, bron in enumerate(BRONNEN)}


# ------------------------------------------------------------- de keuze zelf


def test_de_instellingen_en_de_hoofdvraag():
    p = [x for x in ECHT["ai"]["afgeleid"] if x["naam"] == "ai_rangorde_gemiddeld"][0]
    assert p == {"naam": "ai_rangorde_gemiddeld", "soort": "rangorde_gemiddeld",
                 "bronnen": ["ai_analist", "ai_enkel", "ai_controle_haiku"], "start": "2026-11-30"}
    assert str(p["start"]) == str(ECHT["extra"]["start"]), "begint samen met de extra portefeuilles"
    # De hoofdvraag is niet veranderd: ai_rangorde op de kansen van ai_analist alleen.
    assert ECHT["meting"]["ai_portefeuille"] == "ai_rangorde" and ECHT["meting"]["ai_bron"] == "ai_analist"
    rangorde = [x for x in ECHT["ai"]["afgeleid"] if x["naam"] == "ai_rangorde"][0]
    assert rangorde == {"naam": "ai_rangorde", "soort": "rangorde", "bron": "ai_analist"}
    # De drie bronnen zijn echte AI-portefeuilles die er al waren: geen extra aanroepen.
    assert set(p["bronnen"]) == {x["naam"] for x in ECHT["ai"]["portefeuilles"]}


def test_het_gemiddelde_beslist_niet_een_enkele_bron():
    """A00 is bij het debat de hoogste, maar de andere twee zetten hem laag: gemiddeld valt hij buiten de 10."""
    kansen = {s: (0.46, 0.46, 0.46) for s in AANDELEN[:12]}
    kansen["A00"] = (0.54, 0.38, 0.38)     # gemiddeld 0,433: de laagste
    kansen["A01"] = (0.44, 0.50, 0.50)     # gemiddeld 0,480: de hoogste
    uit = kies(drie(kansen))
    enkel_debat = afgeleid.kies_rangorde({x.symbool: x for x in drie(kansen)["ai_analist"]}, {}, set(), set(),
                                         DAG, REGELS, 10, BASIS)
    assert gekocht(enkel_debat)[0] == "A00", "de gewone rangorde op het debat zet A00 bovenaan"
    assert gekocht(uit)[0] == "A01" and "A00" not in gekocht(uit)
    assert len(gekocht(uit)) == 10 and not verkocht(uit), "altijd vol, net als ai_rangorde"
    reden = [o.reden for o in uit.orders if o.symbool == "A01"][0]
    assert reden.startswith("rangorde op het gemiddelde: plek 1 van 12, gemiddelde kans 0,480 ")
    assert "ai_analist 0,44, ai_enkel 0,50, ai_controle_haiku 0,50" in reden and "verschil met de basiskans +0,020" in reden


def test_op_voorsprong_dus_met_de_basiskans_van_elk_symbool():
    """Crypto heeft een lagere basiskans: 0,42 voor crypto (basis 0,38) gaat voor 0,47 voor een aandeel (basis 0,46)."""
    kansen = {s: (0.47, 0.47, 0.47) for s in AANDELEN[:11]}
    kansen["SOL/USDT"] = (0.42, 0.42, 0.42)
    assert gekocht(kies(drie(kansen)))[0] == "SOL/USDT"


def test_gelijk_gemiddelde_dan_gemiddelde_verwachting_per_schommeling_dan_naam():
    per_bron = {
        "ai_analist": [b("A00", 0.46, verwacht=0.2), b("A01", 0.47, verwacht=1.0), b("A02", 0.46, verwacht=0.2)],
        "ai_enkel": [b("A00", 0.47, verwacht=0.2), b("A01", 0.46, verwacht=1.0), b("A02", 0.47, verwacht=0.2)],
        "ai_controle_haiku": [b("A00", 0.46, verwacht=0.2), b("A01", 0.46, verwacht=1.0), b("A02", 0.46, verwacht=0.2)],
    }
    # Alle drie gemiddeld 0,4633. A01 heeft de hoogste verwachting; A00 en A02 zijn verder gelijk: de naam beslist.
    assert gekocht(kies(per_bron)) == ["A01", "A00", "A02"]


def test_een_symbool_doet_alleen_mee_als_elke_bron_een_bruikbare_kans_heeft():
    kansen = {s: (0.46, 0.46, 0.46) for s in AANDELEN[:12]}
    per_bron = drie(kansen)
    per_bron["ai_enkel"] = [x for x in per_bron["ai_enkel"] if x.symbool != "A03"]           # ontbreekt bij een bron
    per_bron["ai_controle_haiku"][4] = b("A04", 0.0, probleem="antwoord afgekapt")            # onbruikbaar bij een bron
    uit = kies(per_bron)
    assert len(gekocht(uit)) == 10 and not {"A03", "A04"} & set(gekocht(uit))


def test_dezelfde_regels_als_de_rangorde_crypto_houdtijd_en_wachtende_orders():
    kansen = {s: (0.46, 0.46, 0.46) for s in AANDELEN[:12]}
    for i, s in enumerate(("BTC/USDT", "ETH/USDT", "SOL/USDT", "XRP/USDT")):
        kansen[s] = (0.60 - 0.01 * i,) * 3
    uit = kies(drie(kansen))
    # BTC heeft een hogere basiskans (0,45) dan de andere crypto (0,38): ETH en SOL hebben de grootste voorsprong.
    assert [s for s in gekocht(uit) if "/" in s] == ["ETH/USDT", "SOL/USDT"], "hooguit 2 crypto"
    assert len(gekocht(uit)) == 10

    # Binnen de houdtijd wordt niet gewisseld; erna gaat eruit wat niet meer in de top 10 staat.
    laag = {s: (0.46, 0.46, 0.46) for s in AANDELEN[:12]}
    laag["A11"] = (0.30, 0.30, 0.30)
    vers = {"A11": positie("A11", "2027-01-10")}
    assert not verkocht(kies(drie(laag), posities=vers)) and len(gekocht(kies(drie(laag), posities=vers))) == 9
    oud = {"A11": positie("A11", "2026-12-20")}
    na = kies(drie(laag), posities=oud)
    assert verkocht(na) == ["A11"] and len(gekocht(na)) == 10
    # Staat hij na de houdtijd nog in de top 10, dan blijft hij (herbevestigd).
    hoog = dict(laag, A11=(0.60, 0.60, 0.60))
    assert kies(drie(hoog), posities=oud).herbevestigd == ["A11"]
    # Een wachtende koop telt als bezette plek; zonder toestemming om te kopen gebeurt er niets.
    assert len(gekocht(kies(drie(kansen), kopen={"A05"}))) == 9
    assert not gekocht(kies(drie(kansen), kopen_toegestaan=False))


# ------------------------------------------------------- de ronde, met de database


@pytest.fixture
def cfg(cfg_min):
    c = copy.deepcopy(cfg_min)
    c["ai_watchlist"] = list(SYMBOLEN)
    return c


def _markt(laatste: str = "2026-11-30"):
    dagen = [d for d in werkdagen(800, start="2025-01-01") if d <= laatste][-60:]
    assert dagen[-1] == laatste
    return maak_markt({s: [100.0 + i * 0.1 for i in range(len(dagen))] for s in SYMBOLEN + ["SPY"]}, dagen)


def _beoordeel(con, bron: str, datum: str, kansen: dict[str, float | None]):
    for s, kans in kansen.items():
        x = b(s, kans or 0.0, datum=datum, probleem=None if kans is not None else "antwoord afgekapt")
        ronde_mod._bewaar_beoordeling(con, bron, x, nieuws_tot="x", horizon=14)
    con.commit()


def _wachtrij(con):
    return [r["symbool"] for r in con.execute(
        "SELECT symbool FROM wachtrij WHERE portefeuille = 'ai_rangorde_gemiddeld' AND actie = 'KOOP' ORDER BY id")]


def test_begint_op_zijn_eigen_startdag_en_gebruikt_de_api_niet(con, cfg):
    markt = _markt()
    nieuwe_portefeuille("ai_rangorde_gemiddeld", "ai_rangorde_gemiddeld", INSTELLINGEN, gestart_op="2026-11-30").bewaar(con)
    con.commit()
    for datum in ("2026-11-27", "2026-11-30"):
        _beoordeel(con, "ai_analist", datum, {s: 0.40 + 0.01 * i for i, s in enumerate(SYMBOLEN)})
        _beoordeel(con, "ai_enkel", datum, {s: 0.53 - 0.01 * i for i, s in enumerate(SYMBOLEN)})
        _beoordeel(con, "ai_controle_haiku", datum, {s: 0.46 + (0.03 if s == "S03" else 0.0) for s in SYMBOLEN})

    voor = afgeleid.werk_bij(con, cfg, markt, GEMIDDELD, "2026-11-27", SYMBOLEN)
    assert voor.overgeslagen == "begint pas op 2026-11-30" and voor.orders == []
    op = afgeleid.werk_bij(con, cfg, markt, GEMIDDELD, "2026-11-30", SYMBOLEN)
    assert op.compleet and len(_wachtrij(con)) == 10
    # Het debat en de enkele aanroep heffen elkaar precies op; alleen Haiku's voorkeur voor S03 blijft over.
    assert _wachtrij(con)[0] == "S03"
    assert con.execute("SELECT COUNT(*) n FROM ai_kosten").fetchone()["n"] == 0, "geen API"
    assert {r["portefeuille"] for r in con.execute("SELECT DISTINCT portefeuille FROM ai_besluiten")} == set(BRONNEN)
    # Twee keer op dezelfde dag geeft geen dubbele orders.
    afgeleid.werk_bij(con, cfg, markt, GEMIDDELD, "2026-11-30", SYMBOLEN)
    assert len(_wachtrij(con)) == 10


def test_wacht_tot_alle_drie_de_bronnen_compleet_zijn(con, cfg):
    markt = _markt()
    nieuwe_portefeuille("ai_rangorde_gemiddeld", "ai_rangorde_gemiddeld", INSTELLINGEN, gestart_op="2026-11-30").bewaar(con)
    con.commit()
    kansen = {s: 0.46 for s in SYMBOLEN}
    _beoordeel(con, "ai_analist", "2026-11-30", kansen)
    _beoordeel(con, "ai_enkel", "2026-11-30", kansen)
    # Haiku ontbreekt nog helemaal: niets doen.
    uit = afgeleid.werk_bij(con, cfg, markt, GEMIDDELD, "2026-11-30", SYMBOLEN)
    assert not uit.compleet and uit.overgeslagen == "niet alle symbolen zijn beoordeeld; vannacht geen wijzigingen"
    # Haiku kon een symbool niet beoordelen: nog steeds niets doen (anders is de rangorde scheef).
    _beoordeel(con, "ai_controle_haiku", "2026-11-30", dict(kansen, S05=None))
    assert not afgeleid.werk_bij(con, cfg, markt, GEMIDDELD, "2026-11-30", SYMBOLEN).compleet
    assert _wachtrij(con) == []


def test_staat_pas_in_de_motor_vanaf_zijn_startdag(con, cfg):
    from bot.markt import Markt
    from bot.opzet import bouw_motor

    vol = _markt()
    kort = Markt({s: vol.tot_en_met(s, "2026-11-27") for s in vol.symbolen})
    namen = lambda motor: {d.portefeuille.naam for d in motor.deelnemers}  # noqa: E731
    eerder = namen(bouw_motor(con, cfg, kort, None, begin="2026-11-23", met_ai=True))
    assert "ai_rangorde_gemiddeld" not in eerder and "ai_rangorde" in eerder
    motor = bouw_motor(con, cfg, vol, None, begin="2026-11-23", met_ai=True)
    pf = [d.portefeuille for d in motor.deelnemers if d.portefeuille.naam == "ai_rangorde_gemiddeld"]
    assert pf and pf[0].gestart_op == "2026-11-30" and pf[0].kas_usd == INSTELLINGEN["start_kapitaal_usd"]


def test_hij_meet_zich_met_gelijk_ai_en_telt_als_verkennend():
    from bot import rapport

    ai = {p["naam"] for p in ECHT["ai"]["portefeuilles"]} | {p["naam"] for p in ECHT["ai"]["afgeleid"]}
    assert rapport.eigen_meetlat("ai_rangorde_gemiddeld", ai, {"gelijk_ai", "gelijk_alle"}) == "gelijk_ai"
    assert "ai_rangorde_gemiddeld" not in rapport.MEETLATTEN
