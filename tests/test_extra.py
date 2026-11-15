"""Tests voor de extra portefeuilles (bot/strategieen/extra.py) en hun aparte symbolenlijst.

Het belangrijkste eerst: de bestaande portefeuilles mogen er niets van merken. Met
en zonder de extra fondsen en de extra portefeuilles geven ze precies dezelfde
orders, trades en waarden. En ontbreekt de koers van een extra fonds, dan wacht
alleen de portefeuille die dat fonds nodig heeft.
"""

from __future__ import annotations

import copy
from datetime import date

import numpy as np
import pytest

from bot import config as conf
from bot import volledigheid
from bot.markt import Markt
from bot.opzet import bouw_motor
from bot.portefeuille import Positie
from bot.strategieen import extra
from bot.strategieen.basis import DagContext
from tests.conftest import INSTELLINGEN, maak_df, werkdagen

ECHT = conf.laad()
DAGEN = [d for d in werkdagen(430, start="2025-05-01") if d <= "2026-12-04"]
EXTRA = conf.extra_symbolen(ECHT)
GEWOON = conf.alle_symbolen(ECHT)


def _koersen(symbolen: list[str], zaad: int = 1) -> dict[str, list[float]]:
    """Voor elk symbool een eigen, vaste wandeling. Hetzelfde symbool krijgt altijd dezelfde koersen."""
    uit = {}
    for s in symbolen:
        rng = np.random.default_rng(abs(hash_vast(s)) + zaad)
        uit[s] = list(100.0 * np.cumprod(1.0 + rng.normal(0.0004, 0.012, len(DAGEN))))
    return uit


def hash_vast(tekst: str) -> int:
    return sum((i + 1) * ord(c) for i, c in enumerate(tekst))


def _markt(symbolen: list[str], zonder: dict[str, list[str]] | None = None) -> Markt:
    """Een markt op werkdagen. 'zonder': per symbool de dagen waarop de koers ontbreekt."""
    data = {}
    for s, k in _koersen(symbolen).items():
        df = maak_df(k, DAGEN)
        if zonder and s in zonder:
            df = df.drop(index=[d for d in zonder[s] if d in df.index])
        data[s] = df
    return Markt(data)


def _cfg() -> dict:
    c = copy.deepcopy(ECHT)
    c["algemeen"] = dict(INSTELLINGEN)
    c["extra"]["start"] = "2026-10-30"   # de laatste beursdag van oktober, binnen de testkoersen
    return c


@pytest.fixture
def cfg():
    return _cfg()


VAN = "2026-10-19"
TOT = DAGEN[-1]


@pytest.fixture(scope="module")
def volle_ronde():
    """Een hele ronde met alle portefeuilles, een keer gedraaid voor de tests die alleen kijken."""
    con = _nieuwe_con()
    motor = _draai(con, _cfg(), _markt(GEWOON + EXTRA), met_extra=True)
    yield con, motor
    con.close()


def _draai(con, cfg, markt, met_extra):
    motor = bouw_motor(con, cfg, markt, None, begin=VAN, met_extra=met_extra)
    motor.draai_periode(VAN, TOT)
    return motor


def _alles_van(con, namen: set[str]) -> dict:
    """Alles wat de motor voor deze portefeuilles heeft vastgelegd, zonder rijnummers en tijdstempels."""
    uit = {}
    vragen = {
        "trades": "SELECT portefeuille, symbool, actie, besluit_datum, datum, prijs_usd, aantal, bedrag_usd, "
                  "kosten_usd, reden, resultaat_usd FROM trades ORDER BY portefeuille, datum, symbool, actie",
        "waarde": "SELECT portefeuille, datum, kas_usd, posities_usd, totaal_usd FROM waarde ORDER BY portefeuille, datum",
        "wachtrij": "SELECT portefeuille, symbool, actie, reden, besluit_datum, gewicht FROM wachtrij "
                    "ORDER BY portefeuille, besluit_datum, symbool, actie",
        "posities": "SELECT portefeuille, symbool, aantal, kostprijs_usd, gekocht_op FROM posities ORDER BY portefeuille, symbool",
        "portefeuilles": "SELECT naam, kas_usd, gestart_op FROM portefeuilles ORDER BY naam",
    }
    for tabel, vraag in vragen.items():
        sleutel = "naam" if tabel == "portefeuilles" else "portefeuille"
        uit[tabel] = [tuple(r) for r in con.execute(vraag) if r[sleutel] in namen]
    return uit


def _nieuwe_con():
    from bot import database

    return database.verbind(":memory:")


# ------------------------------- 1. de bestaande portefeuilles merken er niets van


def test_bestaande_portefeuilles_geven_precies_dezelfde_orders_met_en_zonder_de_extra_lijst(cfg, volle_ronde):
    zonder_extra = copy.deepcopy(cfg)
    del zonder_extra["extra"]

    con_a = _nieuwe_con()
    motor_a = _draai(con_a, zonder_extra, _markt(GEWOON), met_extra=False)
    con_b, motor_b = volle_ronde

    bestaand = {d.portefeuille.naam for d in motor_a.deelnemers}
    alle = {d.portefeuille.naam for d in motor_b.deelnemers}
    nieuw = alle - bestaand
    assert {"momentum", "mean_reversion", "trend", "momentum_ai", "gelijk_alle", "gelijk_ai",
            "benchmark_spy", "benchmark_btc", "gelijk_aandelen", "gelijk_crypto"} <= bestaand
    assert nieuw == {str(p["naam"]) for p in cfg["extra"]["portefeuilles"]} and len(nieuw) == 14

    a, b = _alles_van(con_a, bestaand), _alles_van(con_b, bestaand)
    for tabel in a:
        assert a[tabel] == b[tabel], f"{tabel}: de bestaande portefeuilles zijn veranderd door de extra lijst"
    assert len(a["trades"]) > 100, "de vergelijking moet over echte trades gaan"
    # En de extra portefeuilles hebben zelf wel gehandeld.
    assert len(_alles_van(con_b, nieuw)["trades"]) > 20


def test_de_extra_fondsen_staan_niet_in_de_gewone_lijst():
    assert EXTRA == ["BIL", "AGG", "IEF", "VNQ", "DBC", "MTUM", "USMV", "QUAL", "VLUE"]
    assert not set(EXTRA) & set(GEWOON)
    assert not set(EXTRA) & set(ECHT["ai_watchlist"])
    assert len(GEWOON) == 46


def test_de_koerscontrole_ziet_de_extra_fondsen_niet(cfg):
    """Een extra fonds zonder koersen houdt de handel van de gewone portefeuilles niet tegen."""
    markt = _markt(GEWOON + EXTRA, zonder={"BIL": DAGEN[-5:], "MTUM": DAGEN})
    assert volledigheid.controleer(markt, cfg, DAGEN[-10:]) == volledigheid.controleer(_markt(GEWOON), cfg, DAGEN[-10:])


# ------------------------------- 2. een ontbrekende koers raakt alleen wie hem nodig heeft


def test_een_ontbrekende_koers_laat_alleen_die_portefeuille_wachten(cfg):
    gat = DAGEN[-2:]     # de koersen van BIL lopen twee beursdagen achter
    # De vergelijking: dezelfde twee rondes, maar met alle koersen.
    con_vol = _nieuwe_con()
    for van, tot in ((VAN, gat[0]), (DAGEN[-3], TOT)):
        bouw_motor(con_vol, cfg, _markt(GEWOON + EXTRA), None, begin=VAN, met_extra=True).draai_periode(van, tot)
    con_gat = _nieuwe_con()
    markt_gat = _markt(GEWOON + EXTRA, zonder={"BIL": gat})

    # De ronde tot en met de eerste dag van het gat.
    motor = bouw_motor(con_gat, cfg, markt_gat, None, begin=VAN, met_extra=True)
    motor.draai_periode(VAN, gat[0])
    assert list(motor.wachtend) == ["kas_staatspapier"]
    assert "geen koers voor BIL" in motor.wachtend["kas_staatspapier"]
    laatste = lambda naam: con_gat.execute(  # noqa: E731
        "SELECT MAX(datum) d FROM waarde WHERE portefeuille = ?", (naam,)).fetchone()["d"]
    assert laatste("kas_staatspapier") == DAGEN[-3], "de dag zonder koers is niet verwerkt"
    assert laatste("zestig_veertig") == gat[0] and laatste("momentum") == gat[0], "de rest gaat gewoon door"

    # De volgende ronde, nog steeds zonder BIL: hij wacht nog, de rest gaat door.
    motor = bouw_motor(con_gat, cfg, markt_gat, None, begin=VAN, met_extra=True)
    motor.draai_periode(DAGEN[-3], TOT)
    assert laatste("kas_staatspapier") == DAGEN[-3], "twee beursdagen achter: nog wachten"
    anderen = {d.portefeuille.naam for d in motor.deelnemers} - {"kas_staatspapier"}
    a, b = _alles_van(con_vol, anderen), _alles_van(con_gat, anderen)
    for tabel in a:
        assert a[tabel] == b[tabel], f"{tabel}: de andere portefeuilles zijn geraakt door het gat van BIL"

    # De koersen komen alsnog: de portefeuille haalt de gemiste dagen in en is weer gelijk aan de volle ronde.
    motor = bouw_motor(con_gat, cfg, _markt(GEWOON + EXTRA), None, begin=VAN, met_extra=True)
    motor.draai_periode(DAGEN[-3], TOT)
    assert motor.wachtend == {} and laatste("kas_staatspapier") == TOT
    a, b = _alles_van(con_vol, {"kas_staatspapier"}), _alles_van(con_gat, {"kas_staatspapier"})
    for tabel in ("trades", "waarde", "posities"):
        assert a[tabel] == b[tabel], tabel


def test_een_gat_met_een_latere_koers_laat_de_portefeuille_niet_wachten(cfg):
    """Een dag die het fonds oversloeg terwijl er daarna weer koersen zijn, komt niet meer: gewoon verder."""
    con = _nieuwe_con()
    motor = bouw_motor(con, cfg, _markt(GEWOON + EXTRA, zonder={"BIL": [DAGEN[-4]]}), None, begin=VAN, met_extra=True)
    motor.draai_periode(VAN, TOT)
    assert motor.wachtend == {}
    assert con.execute("SELECT MAX(datum) d FROM waarde WHERE portefeuille='kas_staatspapier'").fetchone()["d"] == TOT


def test_na_drie_beursdagen_zonder_koers_gaat_de_portefeuille_verder(cfg):
    """Een fonds dat verdwijnt, houdt zijn portefeuille niet eeuwig vast: de positie wordt gesloten."""
    con = _nieuwe_con()
    markt = _markt(GEWOON + EXTRA, zonder={"BIL": DAGEN[-6:]})
    motor = bouw_motor(con, cfg, markt, None, begin=VAN, met_extra=True)
    motor.draai_periode(VAN, TOT)
    assert motor.wachtend == {}, "zes beursdagen achter is geen wachten meer: het fonds telt als verdwenen"
    assert con.execute("SELECT MAX(datum) d FROM waarde WHERE portefeuille='kas_staatspapier'").fetchone()["d"] == TOT
    assert con.execute("SELECT COUNT(*) n FROM posities WHERE portefeuille='kas_staatspapier'").fetchone()["n"] == 0
    assert any("BIL" in p and "positie gesloten" in p for p in motor.problemen)


def test_een_extra_fonds_zonder_enige_koers_slaat_alleen_zijn_portefeuilles_over(cfg):
    con = _nieuwe_con()
    markt = _markt(GEWOON + [s for s in EXTRA if s != "IEF"])
    motor = bouw_motor(con, cfg, markt, None, begin=VAN, met_extra=True)
    namen = {d.portefeuille.naam for d in motor.deelnemers}
    assert "trend_5_klassen" not in namen and "vijf_klassen_vast" not in namen
    assert {"trend_10mnd_spy", "kas_staatspapier", "momentum_12_1", "momentum", "gelijk_alle"} <= namen
    assert sorted(t.split(" ")[0] for t in motor.extra_overgeslagen) == ["trend_5_klassen", "vijf_klassen_vast"]
    assert all("IEF" in t for t in motor.extra_overgeslagen)


def test_voor_de_startdag_bestaan_de_extra_portefeuilles_nog_niet(cfg_min):
    """Met de echte startdag (30 november 2026) en koersen tot 27 november: nog niets aanmaken."""
    con = _nieuwe_con()
    kort = Markt({s: maak_df(k, DAGEN)[:"2026-11-27"] for s, k in _koersen(GEWOON + EXTRA).items()})
    motor = bouw_motor(con, cfg_min, kort, None, begin="2026-11-23", met_extra=True)
    assert not {d.portefeuille.naam for d in motor.deelnemers} & {str(p["naam"]) for p in cfg_min["extra"]["portefeuilles"]}
    # Zodra de koers van 30 november er is, komen ze erbij, met die dag als startdag.
    con = _nieuwe_con()
    motor = bouw_motor(con, cfg_min, _markt(GEWOON + EXTRA), None, begin="2026-11-23", met_extra=True)
    extra_pf = [d.portefeuille for d in motor.deelnemers if d.portefeuille.naam == "trend_10mnd_spy"]
    assert extra_pf and extra_pf[0].gestart_op == "2026-11-30"
    motor.draai_periode("2026-11-23", "2026-12-04")
    eerste = con.execute("SELECT MIN(datum) d FROM waarde WHERE portefeuille='trend_10mnd_spy'").fetchone()["d"]
    assert eerste == "2026-11-30"
    assert con.execute("SELECT MIN(datum) d FROM trades WHERE portefeuille='kas_staatspapier'").fetchone()["d"] == "2026-12-01"


def test_de_backtest_start_de_extra_portefeuilles_op_zijn_eigen_begin(cfg_min):
    con = _nieuwe_con()
    motor = bouw_motor(con, cfg_min, _markt(GEWOON + EXTRA), None, begin="2026-06-01", met_extra="2026-06-01")
    assert {d.portefeuille.gestart_op for d in motor.deelnemers} == {"2026-06-01"}


# --------------------------------------------------------------- de instellingen


def test_de_instellingen_van_de_extra_portefeuilles():
    pfs = {str(p["naam"]): p for p in extra.portefeuilles(ECHT)}
    assert list(pfs) == [
        "trend_10mnd_spy", "trend_5_klassen", "crypto_trend", "momentum_12_1", "lage_schommeling",
        "kas_staatspapier", "zestig_veertig", "fonds_momentum", "fonds_lage_schommeling", "fonds_kwaliteit",
        "fonds_waarde", "vijf_klassen_vast", "btc_eth_vast", "aandelen_vast"]
    assert all(p["soort"] in extra.SOORTEN for p in pfs.values())
    # De standaard uit de bronnen.
    assert pfs["trend_10mnd_spy"]["maanden"] == 10 and pfs["trend_5_klassen"]["maanden"] == 10
    assert pfs["trend_5_klassen"]["symbolen"] == ["SPY", "VEA", "IEF", "VNQ", "DBC"]
    assert pfs["momentum_12_1"]["top"] == 10 and pfs["lage_schommeling"]["terugblik_dagen"] == 1095
    assert pfs["zestig_veertig"]["gewichten"] == {"SPY": 0.6, "AGG": 0.4}
    # Elke regel heeft een meetlat die bestaat, en die meetlat is kopen en vasthouden.
    meetlatten = set(extra.meetlat_namen(ECHT))
    for naam in ("trend_5_klassen", "crypto_trend", "momentum_12_1", "lage_schommeling"):
        assert pfs[naam]["meetlat"] in meetlatten
    assert extra.eigen_meetlat(ECHT, "trend_10mnd_spy") == ("benchmark_spy", True)
    assert extra.eigen_meetlat(ECHT, "momentum_12_1") == ("aandelen_vast", False)
    assert extra.eigen_meetlat(ECHT, "kas_staatspapier") is None and extra.eigen_meetlat(ECHT, "momentum") is None
    # Alles wat gebruikt wordt, staat in een van de twee lijsten.
    for p in pfs.values():
        assert set(extra.nodig(ECHT, p)) <= set(GEWOON) | set(EXTRA), p["naam"]
        extra.maak(ECHT, p)
    assert len(extra.nodig(ECHT, pfs["aandelen_vast"])) == 30


def test_de_startdag_is_de_laatste_beursdag_van_november():
    start = str(ECHT["extra"]["start"])
    assert start == "2026-11-30" and date.fromisoformat(start).weekday() == 0
    markt = Markt({"SPY": maak_df([100.0] * len(DAGEN), DAGEN)[:start]})
    assert extra.is_laatste_beursdag(markt, ECHT, start)


def test_gewichten_moeten_samen_een_zijn():
    with pytest.raises(ValueError):
        extra.VasteVerdeling("x", {"SPY": 0.6, "AGG": 0.3}, ECHT)
    with pytest.raises(ValueError):
        extra.maak(ECHT, {"naam": "x", "soort": "gokken"})


# ------------------------------------------------- de laatste beursdag van de maand


def _spy_tot(laatste: str) -> Markt:
    dagen = [d for d in werkdagen(700, start="2025-06-02") if d <= laatste]
    return Markt({"SPY": maak_df([100.0] * len(dagen), dagen)})


def test_laatste_beursdag_volgens_de_data_als_er_latere_dagen_zijn():
    markt = _spy_tot("2026-12-31")
    assert extra.is_laatste_beursdag(markt, ECHT, "2026-10-30")       # vrijdag; 31 oktober is een zaterdag
    assert not extra.is_laatste_beursdag(markt, ECHT, "2026-10-29")
    assert not extra.is_laatste_beursdag(markt, ECHT, "2026-11-02")
    assert not extra.is_laatste_beursdag(markt, ECHT, "2026-10-31"), "geen beursdag"
    assert extra.is_laatste_beursdag(markt, ECHT, "2026-10-30", per="week")
    assert not extra.is_laatste_beursdag(markt, ECHT, "2026-10-29", per="week")


def test_laatste_beursdag_volgens_de_kalender_voor_de_nieuwste_dag():
    """De nieuwste dag heeft nog geen opvolger in de data: dan beslist de beurskalender."""
    assert extra.is_laatste_beursdag(_spy_tot("2026-11-30"), ECHT, "2026-11-30")
    assert not extra.is_laatste_beursdag(_spy_tot("2026-11-27"), ECHT, "2026-11-27"), "maandag 30 november komt nog"
    # 31 mei 2027 is Memorial Day: vrijdag 28 mei is dan de laatste beursdag van de maand.
    assert "2027-05-31" in {str(x) for x in ECHT["beurskalender"]["feestdagen"][2027]}
    assert extra.is_laatste_beursdag(_spy_tot("2027-05-28"), ECHT, "2027-05-28")
    # Goede Vrijdag 2027 (26 maart): donderdag is de laatste beursdag van de week.
    assert "2027-03-26" in {str(x) for x in ECHT["beurskalender"]["feestdagen"][2027]}
    assert extra.is_laatste_beursdag(_spy_tot("2027-03-25"), ECHT, "2027-03-25", per="week")
    assert not extra.is_laatste_beursdag(_spy_tot("2027-03-24"), ECHT, "2027-03-24", per="week")


def test_maandsloten_kijken_nooit_verder_dan_de_dag_zelf():
    dagen = werkdagen(100, start="2026-01-01")
    markt = Markt({"AAA": maak_df([float(i) for i in range(100)], dagen)})
    sloten = extra.maandsloten(markt, "AAA", "2026-03-10")
    assert sloten == [21.0, 41.0, float(dagen.index("2026-03-10"))]
    assert extra.maandsloten(markt, "ZZZ", "2026-03-10") == []


# ------------------------------------------------------------------- de regels


MAANDEIND = "2026-10-30"


def _maandmarkt(reeksen: dict[str, list[float]]) -> Markt:
    """Koersen per MAAND (de laatste is oktober 2026), uitgesmeerd over de werkdagen van die maand."""
    dagen = [d for d in werkdagen(700, start="2025-01-01") if d <= MAANDEIND]
    maanden = sorted({d[:7] for d in dagen})
    data = {}
    for s, per_maand in reeksen.items():
        waarde = dict(zip(maanden[-len(per_maand):], per_maand))
        eigen = [d for d in dagen if d[:7] in waarde]
        data[s] = maak_df([waarde[d[:7]] for d in eigen], eigen)
    data["SPY"] = data.get("SPY", maak_df([100.0] * len(dagen), dagen))
    return Markt(data)


def _met_dag(strategie, datum=MAANDEIND, kopen=(), verkopen=()):
    strategie.dag = DagContext(datum=datum, wachtende_kopen=set(kopen), wachtende_verkopen=set(verkopen))
    return strategie


def _pos(*symbolen) -> dict[str, Positie]:
    return {s: Positie(s, 1.0, 100.0, "2026-01-05", koopprijs=100.0) for s in symbolen}


def test_trend_maand_boven_het_gemiddelde_van_tien_maanden():
    stijgt = [100.0 + i for i in range(12)]          # laatste 111, gemiddelde van 10 maanden 106,5
    daalt = [120.0 - i for i in range(12)]
    markt = _maandmarkt({"SPY": stijgt, "VEA": daalt})
    trend = _met_dag(extra.TrendMaand("t", ["SPY", "VEA"], 10, ECHT))

    orders = trend.besluit(MAANDEIND, markt, ["SPY", "VEA"], {})
    assert [(o.symbool, o.actie, o.gewicht) for o in orders] == [("SPY", "KOOP", 0.5)]
    assert "boven het gemiddelde van 10 maanden (106,50)" in orders[0].reden

    orders = trend.besluit(MAANDEIND, markt, ["SPY", "VEA"], _pos("SPY", "VEA"))
    assert [(o.symbool, o.actie) for o in orders] == [("VEA", "VERKOOP")], "SPY blijft, VEA naar kas"

    # Alleen op de laatste beursdag van de maand.
    assert _met_dag(trend, "2026-10-29").besluit("2026-10-29", markt, ["SPY", "VEA"], _pos("VEA")) == []


def test_trend_maand_precies_op_het_gemiddelde_is_niet_erboven_en_te_weinig_geschiedenis_is_geen_signaal():
    markt = _maandmarkt({"SPY": [100.0] * 12, "VEA": [100.0 + i for i in range(9)]})
    trend = _met_dag(extra.TrendMaand("t", ["SPY", "VEA"], 10, ECHT))
    assert trend.besluit(MAANDEIND, markt, ["SPY", "VEA"], {}) == []


def test_trend_week_koopt_na_een_positieve_week():
    dagen = [d for d in werkdagen(700, start="2025-06-02") if d <= MAANDEIND]
    op = [100.0 + 0.5 * i for i in range(len(dagen))]
    neer = [300.0 - 0.5 * i for i in range(len(dagen))]
    markt = Markt({"SPY": maak_df([100.0] * len(dagen), dagen), "BTC/USDT": maak_df(op, dagen),
                   "ETH/USDT": maak_df(neer, dagen)})
    week = _met_dag(extra.TrendWeek("c", ["BTC/USDT", "ETH/USDT"], 7, ECHT))
    orders = week.besluit(MAANDEIND, markt, [], _pos("ETH/USDT"))    # 30 oktober 2026 is een vrijdag
    assert [(o.symbool, o.actie, o.gewicht) for o in orders] == [("ETH/USDT", "VERKOOP", None), ("BTC/USDT", "KOOP", 0.5)]
    assert _met_dag(week, "2026-10-28").besluit("2026-10-28", markt, [], {}) == [], "alleen op de laatste beursdag van de week"


def test_momentum_12_1_slaat_de_laatste_maand_over():
    vlak = [100.0] * 14
    reeksen = {f"V{i:02d}": vlak for i in range(11)}
    reeksen["VROEG"] = [100.0, 100.0] + [150.0] * 12          # steeg 12 maanden geleden, daarna vlak
    reeksen["LAAT"] = [100.0] * 13 + [200.0]                  # steeg alleen in de laatste maand: telt niet mee
    reeksen["ZAKT"] = [100.0] * 12 + [80.0, 80.0]
    markt = _maandmarkt(reeksen)
    mom = _met_dag(extra.Momentum12_1("m", 10, ECHT))
    symbolen = [s for s in reeksen]
    orders = mom.besluit(MAANDEIND, markt, symbolen, {})
    gekocht = [o.symbool for o in orders]
    assert gekocht[0] == "VROEG" and len(gekocht) == 10 and all(o.gewicht is None for o in orders)
    assert "ZAKT" not in gekocht
    assert "rendement van 12 tot 1 maand geleden +50,0%" in orders[0].reden
    assert mom._score(markt, "LAAT", MAANDEIND) == pytest.approx(0.0)

    # Wat niet meer bij de beste 10 hoort, gaat eruit; de plek gaat naar wie er nog niet in zit.
    orders = mom.besluit(MAANDEIND, markt, symbolen, _pos("ZAKT", "VROEG"))
    assert [(o.symbool, o.actie) for o in orders][0] == ("ZAKT", "VERKOOP")
    assert len([o for o in orders if o.actie == "KOOP"]) == 9 and "VROEG" not in [o.symbool for o in orders]


def test_momentum_12_1_doet_niets_zonder_dertien_maanden_geschiedenis():
    markt = _maandmarkt({f"V{i:02d}": [100.0 + i] * 12 for i in range(12)})
    mom = _met_dag(extra.Momentum12_1("m", 10, ECHT))
    assert mom.besluit(MAANDEIND, markt, [f"V{i:02d}" for i in range(12)], _pos("V00")) == []


def test_lage_schommeling_kiest_de_rustigste():
    dagen = [d for d in werkdagen(700, start="2025-01-01") if d <= MAANDEIND]
    rng = np.random.default_rng(5)
    data = {"SPY": maak_df([100.0] * len(dagen), dagen)}
    for i in range(14):
        data[f"S{i:02d}"] = maak_df(list(100.0 * np.cumprod(1.0 + rng.normal(0, 0.002 * (i + 1), len(dagen)))), dagen)
    markt = Markt(data)
    laag = _met_dag(extra.LageSchommeling("l", 10, 1095, ECHT))
    orders = laag.besluit(MAANDEIND, markt, [f"S{i:02d}" for i in range(14)], {})
    assert [o.symbool for o in orders] == [f"S{i:02d}" for i in range(10)]
    assert "schommeling per dag" in orders[0].reden and "over 3 jaar" in orders[0].reden


def test_vaste_verdeling_koopt_een_keer_alles_tegelijk():
    dagen = werkdagen(30, start="2026-10-01")
    vol = Markt({"SPY": maak_df([100.0] * 30, dagen), "AGG": maak_df([50.0] * 30, dagen)})
    vast = _met_dag(extra.VasteVerdeling("zestig_veertig", {"SPY": 0.6, "AGG": 0.4}, ECHT), dagen[5])
    orders = vast.besluit(dagen[5], vol, ["SPY", "AGG"], {})
    assert [(o.symbool, o.actie, o.gewicht) for o in orders] == [("SPY", "KOOP", 0.6), ("AGG", "KOOP", 0.4)]
    assert "60% SPY, 40% AGG" in orders[0].reden
    # Daarna nooit meer.
    assert vast.besluit(dagen[6], vol, ["SPY", "AGG"], _pos("SPY", "AGG")) == []
    assert _met_dag(vast, dagen[6], kopen={"SPY"}).besluit(dagen[6], vol, ["SPY", "AGG"], {}) == []
    # Heeft een van de twee vandaag geen koers, dan nog even wachten: alles in een keer.
    half = Markt({"SPY": maak_df([100.0] * 30, dagen), "AGG": maak_df([50.0] * 29, dagen[1:])})
    assert _met_dag(vast, dagen[0]).besluit(dagen[0], half, ["SPY", "AGG"], {}) == []


# ------------------------------------------------------- door de gewone motor


def test_de_extra_portefeuilles_handelen_volgens_hun_eigen_regels(volle_ronde):
    con, _ = volle_ronde

    def trades(naam):
        return con.execute("SELECT * FROM trades WHERE portefeuille = ? ORDER BY datum, id", (naam,)).fetchall()

    start_waarde = float(INSTELLINGEN["start_kapitaal_usd"])
    # De meetlatten: een keer kopen, op de eerste beursdag na de startdag (30 oktober in deze test).
    for naam, aantal in (("kas_staatspapier", 1), ("zestig_veertig", 2), ("fonds_waarde", 1),
                         ("vijf_klassen_vast", 5), ("btc_eth_vast", 2), ("aandelen_vast", 30)):
        t = trades(naam)
        assert len(t) == aantal and {x["actie"] for x in t} == {"KOOP"} and {x["datum"] for x in t} == {"2026-11-02"}, naam
        assert sum(x["bedrag_usd"] + x["kosten_usd"] for x in t) == pytest.approx(start_waarde, abs=0.5), naam
    zv = {x["symbool"]: x["bedrag_usd"] for x in trades("zestig_veertig")}
    assert zv["SPY"] / (zv["SPY"] + zv["AGG"]) == pytest.approx(0.6, abs=1e-6)

    # De maandregels beslissen alleen op de laatste beursdag van de maand.
    maandeinden = {"2026-10-30", "2026-11-30", "2026-12-31"}
    for naam in ("trend_10mnd_spy", "trend_5_klassen", "momentum_12_1", "lage_schommeling"):
        assert {x["besluit_datum"] for x in trades(naam)} <= maandeinden, naam
    # De rangordes zitten na de eerste maand vol: 10 posities van elk 10%.
    for naam in ("momentum_12_1", "lage_schommeling"):
        eerste = [x for x in trades(naam) if x["datum"] == "2026-11-02"]
        assert len(eerste) == 10 and all(x["bedrag_usd"] == pytest.approx(100.0, rel=0.02) for x in eerste), naam
        assert {x["symbool"] for x in trades(naam)} <= set(ECHT["watchlist"]["aandelen"])
    # trend_5_klassen: nooit meer dan een vijfde per klasse.
    assert all(x["bedrag_usd"] <= 0.2 * 1.6 * start_waarde for x in trades("trend_5_klassen") if x["actie"] == "KOOP")
    assert {x["symbool"] for x in trades("trend_5_klassen")} <= {"SPY", "VEA", "IEF", "VNQ", "DBC"}
    # crypto_trend beslist op de laatste beursdag van de week.
    for x in trades("crypto_trend"):
        assert date.fromisoformat(x["besluit_datum"]).weekday() in (3, 4), "vrijdag, of donderdag voor een vrije vrijdag"
