"""Tests voor de gecombineerde portefeuille (ai_plus_regels) en de willekeurige controle.

* ai_plus_regels: de helft de AI-rangorde, een kwart momentum, een kwart lage
  schommeling. Altijd de beste 10, dezelfde wisselregels als ai_rangorde.
* De willekeurige controle is een berekening achteraf: geen portefeuilles in de
  database, geen orders, geen API.
"""

from __future__ import annotations

import copy
import json
from datetime import date

import numpy as np
import pytest

from bot import config as conf
from bot import database, meting, rapport, willekeurig
from bot.ai import afgeleid
from bot.ai import ronde as ronde_mod
from bot.ai.analist import Beoordeling
from bot.markt import Markt
from bot.portefeuille import nieuwe_portefeuille
from tests.conftest import INSTELLINGEN, maak_df, werkdagen

ECHT = conf.laad()
REGELS = ECHT["ai"]["beslisregel"]
BASIS = ECHT["ai"]["basiskansen"]
DAGEN = [d for d in werkdagen(900, start="2023-11-01") if d <= "2026-12-11"]
DAG = "2026-12-04"
SYMBOLEN = [f"S{i:02d}" for i in range(12)]


def b(symbool: str, kans: float, datum: str = DAG) -> Beoordeling:
    return Beoordeling(symbool=symbool, datum=datum, referentie="", kans=kans, verwacht_pct=0.0,
                       stappen={"kenmerken": {"basiskans": 0.46, "schommeling_per_dag_28d_pct": 1.0}})


def _markt() -> Markt:
    """Twaalf aandelen. S00 stijgt het hardst en is het wildst; S11 staat stil en is het rustigst."""
    data = {"SPY": maak_df([100.0] * len(DAGEN), DAGEN)}
    for i, s in enumerate(SYMBOLEN):
        rng = np.random.default_rng(i)
        groei = 1.0 + (11 - i) * 0.0002
        ruis = rng.normal(0, 0.004 * (12 - i), len(DAGEN))
        data[s] = maak_df(list(100.0 * np.cumprod(groei + ruis - ruis.mean())), DAGEN)
    return Markt(data)


# ------------------------------------------------------------ de combinatie


def test_regelscores_momentum_van_twaalf_tot_een_maand_en_schommeling_over_drie_jaar():
    dagen = DAGEN
    koers = [100.0] * len(dagen)
    i_jaar = max(i for i, d in enumerate(dagen) if d <= "2025-12-04")
    i_maand = max(i for i, d in enumerate(dagen) if d <= "2026-11-04")
    for i in range(len(dagen)):
        koers[i] = 100.0 if i <= i_jaar else (150.0 if i <= i_maand else 300.0)
    markt = Markt({"AAA": maak_df(koers, dagen), "KORT": maak_df([100.0] * 50, dagen[-50:])})
    scores = afgeleid.regelscores(markt, ["AAA", "KORT", "WEG"], DAG)
    assert set(scores) == {"AAA"}, "zonder een jaar geschiedenis geen score"
    assert scores["AAA"][0] == pytest.approx(50.0), "de verdubbeling van de laatste maand telt niet mee"
    assert scores["AAA"][1] > 0


def test_punten_van_een_tot_nul():
    assert afgeleid._punten(["a", "b", "c"]) == {"a": 1.0, "b": 0.5, "c": 0.0}
    assert afgeleid._punten(["a"]) == {"a": 1.0} and afgeleid._punten([]) == {}


def _kies(beoordelingen, scores, posities=None, **extra):
    return afgeleid.kies_combinatie({x.symbool: x for x in beoordelingen}, scores, posities or {}, set(), set(),
                                    DAG, REGELS, 10, BASIS, **extra)


def test_de_combinatie_weegt_de_ai_en_de_regels_even_zwaar():
    # Vier symbolen. De AI zet ze A, B, C, D; momentum D, C, B, A; lage schommeling A, B, C, D.
    lijst = [b("A", 0.60), b("B", 0.55), b("C", 0.50), b("D", 0.45)]
    scores = {"A": (1.0, 1.0), "B": (2.0, 2.0), "C": (3.0, 3.0), "D": (4.0, 4.0)}
    uit = _kies(lijst, scores)
    # A: 0,5*1 + 0,25*0 + 0,25*1 = 0,75.  D: 0,5*0 + 0,25*1 + 0,25*0 = 0,25.  B: 0,50 (1/3, 2/3, 2/3).  C: 0,50.
    assert [o.symbool for o in uit.orders] == ["A", "B", "C", "D"]
    assert "score 0,75 (AI 1,00, momentum 0,00, lage schommeling 1,00)" in uit.orders[0].reden
    assert "score 0,25" in uit.orders[3].reden

    # Draai de AI om: nu wint D het van A, alleen door de AI.
    om = [b("A", 0.45), b("B", 0.50), b("C", 0.55), b("D", 0.60)]
    assert [o.symbool for o in _kies(om, scores).orders][0] == "D"
    # De regels kunnen de AI overstemmen: de AI zet B boven C, maar C is op beide regels de beste en B de slechtste.
    regels_voor_c = {"A": (2.0, 2.0), "B": (1.0, 4.0), "C": (4.0, 1.0), "D": (3.0, 3.0)}
    volgorde = [o.symbool for o in _kies(lijst, regels_voor_c).orders]
    assert volgorde.index("C") < volgorde.index("B")


def test_de_combinatie_is_altijd_vol_en_slaat_over_wat_geen_regelscore_heeft():
    lijst = [b(s, 0.40) for s in SYMBOLEN] + [b("NIEUW", 0.90)]
    scores = {s: (float(i), float(i)) for i, s in enumerate(SYMBOLEN)}
    uit = _kies(lijst, scores)
    assert len(uit.orders) == 10 and "NIEUW" not in [o.symbool for o in uit.orders]
    assert _kies(lijst, scores, kopen_toegestaan=False).orders == []


def _beoordeel(con, datum, kansen):
    for s, kans in kansen.items():
        ronde_mod._bewaar_beoordeling(con, "ai_analist", b(s, kans, datum), nieuws_tot="x", horizon=14)
    con.commit()


COMBI = {"naam": "ai_plus_regels", "soort": "combinatie", "bronnen": ["ai_analist"], "start": "2026-11-30"}


def test_de_combinatie_begint_op_zijn_eigen_startdag(con, cfg_min):
    cfg = copy.deepcopy(cfg_min)
    markt = _markt()
    nieuwe_portefeuille("ai_plus_regels", "ai_plus_regels", INSTELLINGEN, gestart_op="2026-11-30").bewaar(con)
    con.commit()
    for datum in ("2026-11-27", "2026-11-30"):
        _beoordeel(con, datum, {s: 0.40 + 0.01 * i for i, s in enumerate(SYMBOLEN)})

    voor = afgeleid.werk_bij(con, cfg, markt, COMBI, "2026-11-27", SYMBOLEN)
    assert voor.overgeslagen == "begint pas op 2026-11-30" and voor.orders == []
    op = afgeleid.werk_bij(con, cfg, markt, COMBI, "2026-11-30", SYMBOLEN)
    assert op.compleet and len([o for o in op.orders if o.actie == "KOOP"]) == 10
    rijen = con.execute("SELECT symbool, reden FROM wachtrij WHERE portefeuille='ai_plus_regels' ORDER BY id").fetchall()
    assert len(rijen) == 10 and all(r["reden"].startswith("combinatie: plek ") for r in rijen)
    assert con.execute("SELECT COUNT(*) n FROM ai_kosten").fetchone()["n"] == 0, "geen API"


def test_de_combinatie_staat_pas_in_de_motor_vanaf_zijn_startdag(con, cfg_min):
    from bot.opzet import bouw_motor

    cfg = copy.deepcopy(cfg_min)
    cfg["ai_watchlist"] = list(SYMBOLEN)
    vol = _markt()
    kort = Markt({s: vol.tot_en_met(s, "2026-11-27") for s in vol.symbolen})
    namen = lambda motor: {d.portefeuille.naam for d in motor.deelnemers}  # noqa: E731
    assert "ai_plus_regels" not in namen(bouw_motor(con, cfg, kort, None, begin="2026-11-23", met_ai=True))
    assert {"ai_rangorde", "ai_consensus"} <= namen(bouw_motor(con, cfg, kort, None, begin="2026-11-23", met_ai=True))
    motor = bouw_motor(con, cfg, vol, None, begin="2026-11-23", met_ai=True)
    combi = [d.portefeuille for d in motor.deelnemers if d.portefeuille.naam == "ai_plus_regels"]
    assert combi and combi[0].gestart_op == "2026-11-30"
    rang = [d.portefeuille for d in motor.deelnemers if d.portefeuille.naam == "ai_rangorde"]
    assert rang[0].gestart_op == "2026-11-23"


def test_de_proefweek_heeft_geen_combinatie_en_geen_extra_portefeuilles():
    from datetime import datetime, timezone

    from bot import modus

    proef = modus.laad(nu=datetime(2026, 11, 17, 0, 30, tzinfo=timezone.utc), overlay=modus.lees_proefweek(),
                       omgeschakeld=False)
    assert not {"ai_plus_regels", "ai_rangorde_gemiddeld"} & {p["naam"] for p in afgeleid.afgeleide_portefeuilles(proef)}
    # De extra portefeuilles: de nachtronde zet ze in de proefweek uit (scripts/dagelijks.py).
    bron = (conf.PROJECT / "scripts" / "dagelijks.py").read_text(encoding="utf-8")
    assert 'met_extra=cfg.get("modus") != "proefweek"' in bron


# ------------------------------------------------ de willekeurige controle


VAN, TOT = "2026-09-01", "2026-12-04"


@pytest.fixture(scope="module")
def controle():
    cfg = copy.deepcopy(ECHT)
    cfg["algemeen"] = dict(INSTELLINGEN)
    return willekeurig.simuleer(_markt(), cfg, SYMBOLEN, VAN, TOT, aantal=40), cfg


def test_de_controle_geeft_bij_dezelfde_koersen_dezelfde_uitkomst(controle):
    c, cfg = controle
    opnieuw = willekeurig.simuleer(_markt(), cfg, SYMBOLEN, VAN, TOT, aantal=5)
    assert opnieuw.rendementen_pct == c.rendementen_pct[:5]
    assert c.aantal == 40 and len(set(round(r, 6) for r in c.rendementen_pct)) > 20, "echt verschillende lotingen"


def test_kosten_drukken_het_rendement_van_elke_gelote_portefeuille(controle):
    c, _ = controle
    assert all(z > m for m, z in zip(c.rendementen_pct, c.rendementen_zonder_kosten_pct))
    # Tien posities kopen kost minstens 0,15% van de inleg (kosten en slippage).
    assert min(z - m for m, z in zip(c.rendementen_pct, c.rendementen_zonder_kosten_pct)) > 0.1


def test_de_plek_in_de_verdeling(controle):
    c, _ = controle
    assert c.plek(1e9) == 1.0 and c.plek(-1e9) == 0.0
    assert c.plek(c.mediaan()) == pytest.approx(0.5, abs=0.03)
    leeg = willekeurig.Controle("a", "b", 0, [], [])
    assert leeg.plek(1.0) == 0.0 and leeg.mediaan() == 0.0
    assert "te weinig koersen" in willekeurig.als_tekst(leeg, "ai_rangorde", 1.0)


def test_een_gelote_portefeuille_volgt_de_regels_van_de_rangorde(controle):
    """Altijd vol belegd, en zonder kosten en met vlakke koersen blijft de waarde precies gelijk."""
    _, cfg = controle
    dagen = [d for d in DAGEN if VAN <= d <= TOT]
    vlak = Markt({s: maak_df([100.0] * len(DAGEN), DAGEN) for s in SYMBOLEN + ["SPY"]})
    c = willekeurig.simuleer(vlak, cfg, SYMBOLEN, VAN, TOT, aantal=3)
    assert c.rendementen_zonder_kosten_pct == pytest.approx([0.0, 0.0, 0.0], abs=1e-9)
    # Met kosten: minstens de eerste tien aankopen, en de wissels na elke 14 dagen.
    assert all(-5.0 < r < -0.14 for r in c.rendementen_pct), c.rendementen_pct
    assert len(dagen) > 60


def test_de_tekst_noemt_beide_kanten(controle):
    c, _ = controle
    tekst = willekeurig.als_tekst(c, "ai_rangorde", c.mediaan() + 100.0)
    assert "40 gelote portefeuilles" in tekst and "verkennend" in tekst
    assert "beter dan 100% van de gelote portefeuilles na kosten" in tekst and "tussen die twee" in tekst
    assert "nog te weinig dagstanden" in willekeurig.als_tekst(c, "ai_rangorde", None)


def test_bij_een_meetmoment_een_keer_en_alleen_in_de_echte_meting(con, cfg_min):
    cfg = copy.deepcopy(cfg_min)
    cfg["modus"] = "echt"
    cfg["ai_watchlist"] = list(SYMBOLEN)
    cfg["meting"]["start"] = VAN
    cfg["meting"]["meetmomenten"] = [{"datum": "2026-11-20", "grens_p": 0.01}, {"datum": "2027-02-23", "grens_p": 0.04}]
    markt = _markt()
    for i, d in enumerate([x for x in DAGEN if VAN <= x <= TOT]):
        con.execute("INSERT INTO waarde (portefeuille, datum, kas_usd, posities_usd, totaal_usd) VALUES (?,?,?,?,?)",
                    ("ai_rangorde", d, 0.0, 1000.0 + i, 1000.0 + i))
    con.commit()

    assert willekeurig.bij_meetmoment(con, cfg, markt, "2026-11-19", aantal=5) is None, "het moment is nog niet bereikt"
    proef = dict(cfg, modus="proefweek")
    assert willekeurig.bij_meetmoment(con, proef, markt, TOT, aantal=5) is None
    tekst = willekeurig.bij_meetmoment(con, cfg, markt, TOT, aantal=5)
    assert "5 gelote portefeuilles" in tekst and f"({VAN} tot en met 2026-11-20" in tekst
    bewaard = json.loads(database.lees_instelling(con, "willekeurige_controle_2026-11-20"))
    assert bewaard["aantal"] == 5 and bewaard["tot"] == "2026-11-20" and bewaard["portefeuille"] == "ai_rangorde"
    stappen = len([x for x in DAGEN if VAN <= x <= "2026-11-20"]) - 1
    assert bewaard["rendement_pct"] == pytest.approx(100.0 * stappen / 1000.0), "gerekend tot het meetmoment, niet verder"
    assert willekeurig.bij_meetmoment(con, cfg, markt, TOT, aantal=5) is None, "niet elke nacht opnieuw"
    # De controle maakt geen portefeuilles, orders of kosten aan.
    for tabel in ("portefeuilles", "trades", "wachtrij", "ai_kosten", "ai_besluiten"):
        assert con.execute(f"SELECT COUNT(*) n FROM {tabel}").fetchone()["n"] == 0, tabel


# ---------------------- de spelregels: trendregels ruw, de rest even belegd


def test_een_trendregel_wordt_ruw_vergeleken_met_kopen_en_vasthouden(con):
    """trend_10mnd_spy zit de helft van de tijd in kas terwijl SPY daalt. 'Even belegd' zou dat wegstrepen."""
    dagen = werkdagen(80, start="2026-11-30")
    spy = trend = 1000.0
    for i, d in enumerate(dagen):
        if i:
            r = -0.004 if i > 40 else 0.002
            spy *= 1 + r
            trend *= 1 + (0.0 if i > 40 else r)          # na dag 40 in kas
        for naam, w, belegd in (("benchmark_spy", spy, 1.0), ("trend_10mnd_spy", trend, 0.0 if i >= 40 else 1.0)):
            con.execute("INSERT INTO waarde (portefeuille, datum, kas_usd, posities_usd, totaal_usd) VALUES (?,?,?,?,?)",
                        (naam, d, w * (1 - belegd), w * belegd, w))
    for naam in ("benchmark_spy", "trend_10mnd_spy"):
        nieuwe_portefeuille(naam, naam, INSTELLINGEN, gestart_op=dagen[0]).bewaar(con)
    con.commit()

    assert rapport.is_ruw("trend_10mnd_spy") and not rapport.is_ruw("momentum_12_1") and not rapport.is_ruw("momentum")
    assert rapport.eigen_meetlat("trend_10mnd_spy", set(), {"benchmark_spy", "gelijk_alle"}) == "benchmark_spy"
    assert rapport.eigen_meetlat("momentum_12_1", set(), {"aandelen_vast", "gelijk_alle"}) == "aandelen_vast"
    assert rapport.eigen_meetlat("momentum_12_1", set(), {"gelijk_alle"}) == "gelijk_alle", "zonder zijn meetlat: de gewone"
    assert rapport.eigen_meetlat("kas_staatspapier", set(), {"gelijk_alle"}) is None, "is zelf een meetlat"

    ruw = rapport.vergelijk_met_meetlat(con, "trend_10mnd_spy", "benchmark_spy", dagen[-1], dagen)
    even = rapport.vergelijk_even_belegd(con, "trend_10mnd_spy", "benchmark_spy", dagen[-1], dagen)
    assert ruw.verschil_pp > 10.0, "de winst van op tijd uitstappen"
    assert even.verschil_pp == pytest.approx(0.0, abs=1e-6), "even belegd ziet die winst niet"

    cfg = copy.deepcopy(ECHT)
    cfg["meting"]["start"] = dagen[0]
    v = meting.verkennend(con, cfg, dagen[-1], dagen, "ai_rangorde", set())
    assert set(v["portefeuilles"]) == {"trend_10mnd_spy"}
    assert v["portefeuilles"]["trend_10mnd_spy"]["meetlat"] == "benchmark_spy"
    eerste = rapport.vergelijk_met_meetlat(con, "trend_10mnd_spy", "benchmark_spy", "2027-02-23", dagen, van=dagen[0])
    assert v["portefeuilles"]["trend_10mnd_spy"]["periodes"][0]["verschil_pp"] == pytest.approx(eerste.verschil_pp)
    assert eerste.verschil_pp > 1.0


def test_de_extra_meetlatten_tellen_niet_mee_als_verkennend():
    assert {"kas_staatspapier", "zestig_veertig", "fonds_momentum", "fonds_lage_schommeling", "fonds_kwaliteit",
            "fonds_waarde", "vijf_klassen_vast", "btc_eth_vast", "aandelen_vast"} == set(rapport.EXTRA_MEETLATTEN)
    assert set(rapport.EXTRA_MEETLATTEN) <= set(rapport.MEETLATTEN)
    assert {"trend_10mnd_spy", "trend_5_klassen", "crypto_trend", "momentum_12_1", "lage_schommeling"} == \
        set(rapport.EXTRA_NAMEN) - set(rapport.MEETLATTEN)


def test_de_startdag_van_extra_en_combinatie_is_dezelfde():
    assert str(ECHT["extra"]["start"]) == "2026-11-30"
    combi = [p for p in ECHT["ai"]["afgeleid"] if p["naam"] == "ai_plus_regels"][0]
    assert str(combi["start"]) == str(ECHT["extra"]["start"])
    assert date.fromisoformat(str(ECHT["extra"]["start"])) > date.fromisoformat(str(ECHT["meting"]["start"]))


# ------------------------------------- het weekrapport: een regel per extra


def test_het_weekrapport_geeft_de_extra_portefeuilles_een_regel_elk(con):
    dagen = werkdagen(30, start="2026-11-30")
    groei = {"momentum": 0.001, "gelijk_alle": 0.0005, "benchmark_spy": 0.0008, "trend_10mnd_spy": 0.0004,
             "momentum_12_1": 0.002, "aandelen_vast": 0.001, "kas_staatspapier": 0.0001, "crypto_trend": 0.003}
    for naam, g in groei.items():
        nieuwe_portefeuille(naam, naam, INSTELLINGEN, gestart_op=dagen[0]).bewaar(con)
        for i, d in enumerate(dagen):
            w = 1000.0 * (1 + g) ** i
            con.execute("INSERT INTO waarde (portefeuille, datum, kas_usd, posities_usd, totaal_usd) VALUES (?,?,?,?,?)",
                        (naam, d, 0.0, w, w))
    for d in dagen:
        database.bewaar_koersen(con, [{"symbool": "SPY", "datum": d, "open": 1.0, "hoog": 1.0, "laag": 1.0,
                                       "slot": 1.0, "volume": 1.0, "valuta": "USD", "bron": "test"}])
    con.commit()

    cijfers = rapport.alle_kerncijfers(con, ECHT, dagen[-1])
    per = {k.portefeuille: k for k in cijfers}
    assert per["trend_10mnd_spy"].extra and per["kas_staatspapier"].extra and not per["momentum"].extra
    assert per["trend_10mnd_spy"].vergelijkingen == [] and per["trend_10mnd_spy"].eigen.tegen == "benchmark_spy"
    assert per["momentum"].vergelijkingen, "de gewone portefeuilles houden hun volledige blok"

    tekst = rapport.cijfers_als_tekst(cijfers, dagen[-1], dagen[0])
    regels = tekst.splitlines()
    kop = regels.index("Extra portefeuilles (verkennend, een regel elk; de details staan op het dashboard):")
    extra = regels[kop + 1:kop + 6]
    # Zijn eigen meetlat (btc_eth_vast) is er hier niet: dan de gewone meetlat, nog steeds ruw.
    assert extra[0] == "  crypto_trend: rendement +9,1%, tegen gelijk_alle (kopen en vasthouden) +7,6 procentpunt"
    assert extra[1] == "  momentum_12_1: rendement +6,0%, tegen aandelen_vast (even belegd) +3,0 procentpunt"
    assert extra[2] == "  trend_10mnd_spy: rendement +1,2%, tegen benchmark_spy (kopen en vasthouden) -1,2 procentpunt"
    assert extra[3] == "  aandelen_vast: rendement +2,9% (meetlat)" and extra[4] == "  kas_staatspapier: rendement +0,3% (meetlat)"
    # Elke extra portefeuille staat er precies een keer in, en nergens als los blok.
    for naam in ("trend_10mnd_spy", "momentum_12_1", "kas_staatspapier", "aandelen_vast", "crypto_trend"):
        assert sum(1 for r in regels if r.strip().startswith(naam)) == 1, naam
    # De gewone portefeuilles en meetlatten staan er nog volledig in.
    assert "momentum" in regels and "  tegen SPY:" in tekst and "benchmark_spy" in regels


def test_met_alles_erbij_zijn_er_achttien_verkennende_portefeuilles():
    """Zonder ai_opus (besluit van 18 november 2026): 11 tot 30 november, daarna 18. De grens is 0,05 gedeeld door dat aantal.

    De telling van 11 na een hele ronde staat in tests/test_tegoed.py; hier de optelsom uit de instellingen.
    """
    regels = [n for n in ("momentum", "mean_reversion", "trend") if ECHT["strategieen"][n]["actief"]]
    assert ECHT["strategieen"]["ook_op_ai_lijst"] is True
    ai = [p["naam"] for p in ECHT["ai"]["portefeuilles"]]
    hoofd = ECHT["meting"]["ai_portefeuille"]
    afgeleiden = [p["naam"] for p in ECHT["ai"]["afgeleid"] if p["naam"] != hoofd]
    extra = [p["naam"] for p in ECHT["extra"]["portefeuilles"] if p["naam"] not in rapport.MEETLATTEN]
    assert not any("opus" in n for n in ai + afgeleiden)
    later = {p["naam"] for p in ECHT["ai"]["afgeleid"] if p.get("start")}
    assert later == {"ai_plus_regels", "ai_rangorde_gemiddeld"}
    voor_30_november = 2 * len(regels) + len(ai) + len([n for n in afgeleiden if n not in later])
    assert voor_30_november == 11
    assert voor_30_november + len(extra) + len(later) == 18
