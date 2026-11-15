"""De extra portefeuilles: regels en meetlatten uit de literatuur (start 30 november 2026).

Ze staan los van de meting van de hoofdvraag en zijn allemaal verkennend. De
instellingen zijn de standaard uit de bron, niet afgesteld op een backtest. Wat er
loopt en met welke instelling, staat in config.yaml onder 'extra'.

Regels:
* trend_maand   (Faber 2007): op de laatste beursdag van de maand, per
  beleggingsklasse: staat de koers boven het gemiddelde van de laatste 10
  maandslotkoersen, dan vasthouden; anders kas. Elke klasse een gelijk deel.
* trend_week    (naar Liu en Tsyvinski 2021): op de laatste beursdag van de week,
  per munt: was het rendement van de afgelopen 7 dagen positief, dan vasthouden;
  anders kas. De bron beschrijft het verband, niet deze handelsregel: dat het
  venster 7 dagen is en de drempel nul, is onze eigen vertaling.
* momentum_12_1 (de standaard van Fama en French, naar Jegadeesh en Titman 1993):
  op de laatste beursdag van de maand de 10 aandelen met het hoogste rendement
  van 12 maanden geleden tot 1 maand geleden (de laatste maand telt niet mee).
* lage_schommeling (Blitz en van Vliet 2007): op de laatste beursdag van de maand
  de 10 aandelen met de laagste schommeling over de afgelopen 3 jaar.

Meetlatten:
* vast: een keer kopen in een vaste verdeling en vasthouden (staatspapier, 60/40,
  een factorfonds, of de kopen-en-vasthouden-tegenhanger van een regel).

Een extra portefeuille mag de rest nooit hinderen. Fondsen die alleen hier worden
gebruikt, staan in een eigen lijst (extra.symbolen). Ontbreekt daar een koers, dan
wacht alleen de portefeuille die dat fonds nodig heeft (zie bot/motor.py).
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date, timedelta

from bot.markt import Markt
from bot.portefeuille import Positie
from bot.strategieen.basis import Order, Strategie
from bot.tekst import getal

SOORTEN = ("vast", "trend_maand", "trend_week", "momentum_12_1", "lage_schommeling")


# ------------------------------------------------------------- de kalender


def _beurs_open(cfg: dict, dag: date) -> bool:
    """Is de NYSE die dag open volgens de kalender in config.yaml? Zonder kalender voor dat jaar: elke weekdag."""
    if dag.weekday() >= 5:
        return False
    feestdagen = ((cfg.get("beurskalender") or {}).get("feestdagen") or {})
    lijst = feestdagen.get(dag.year, feestdagen.get(str(dag.year)))
    return lijst is None or dag.isoformat() not in {str(x) for x in lijst}


def _periode(dag: str, per: str) -> tuple:
    d = date.fromisoformat(dag)
    if per == "week":
        return tuple(d.isocalendar()[:2])
    return (d.year, d.month)


def is_laatste_beursdag(markt: Markt, cfg: dict, datum: str, per: str = "maand") -> bool:
    """Is 'datum' de laatste beursdag van zijn maand (of week)?

    Staat er in de data al een latere beursdag (bij het inhalen van gemiste dagen,
    of in de backtest), dan beslist die. Voor de nieuwste dag beslist de
    beurskalender uit config.yaml: komt er in dezelfde maand nog een dag dat de
    beurs open is? Dit kijkt alleen naar datums, nooit naar een koers van later.
    """
    kalender = (cfg.get("rapport") or {}).get("kalender_symbool", "SPY")
    dagen = markt.handelsdagen_van(kalender) if markt.heeft(kalender) else list(markt.datums)
    if datum not in dagen:
        return False
    plek = bisect_right(dagen, datum)
    if plek < len(dagen):
        return _periode(dagen[plek], per) != _periode(datum, per)
    dag = date.fromisoformat(datum) + timedelta(days=1)
    while _periode(dag.isoformat(), per) == _periode(datum, per):
        if _beurs_open(cfg, dag):
            return False
        dag += timedelta(days=1)
    return True


def maandsloten(markt: Markt, symbool: str, datum: str) -> list[float]:
    """De laatste slotkoers van elke kalendermaand tot en met 'datum', oud naar nieuw."""
    if not markt.heeft(symbool):
        return []
    deel = markt.tot_en_met(symbool, datum)
    if deel is None or len(deel) == 0:
        return []
    per_maand: dict[str, float] = {}
    for dag, slot in zip(deel.index, deel["slot"]):
        per_maand[str(dag)[:7]] = float(slot)
    return [per_maand[m] for m in sorted(per_maand)]


# ---------------------------------------------------------------- basis


class Extra(Strategie):
    """Wat de extra portefeuilles delen: een naam, de beurskalender en hun eigen startdag."""

    soort = "extra"

    def __init__(self, naam: str, instellingen: dict, cfg: dict):
        super().__init__(instellingen)
        self.naam = naam
        self.cfg = cfg

    def _wacht(self, kopen: bool = True) -> set[str]:
        if self.dag is None:
            return set()
        return self.dag.wachtende_kopen if kopen else self.dag.wachtende_verkopen


class VasteVerdeling(Extra):
    """Een keer kopen in een vaste verdeling en vasthouden. Een meetlat."""

    soort = "vast"
    max_posities = None

    def __init__(self, naam: str, gewichten: dict[str, float], cfg: dict):
        super().__init__(naam, {}, cfg)
        totaal = sum(float(g) for g in gewichten.values())
        if not gewichten or abs(totaal - 1.0) > 1e-6:
            raise ValueError(f"{naam}: de gewichten moeten samen 1 zijn (nu {totaal})")
        self.gewichten = {str(s): float(g) for s, g in gewichten.items()}

    def besluit(self, datum: str, markt: Markt, symbolen: list[str], posities: dict[str, Positie]) -> list[Order]:
        if posities or self._wacht():
            return []  # al gekocht (of onderweg): niets meer doen
        if not all(markt.bar(s, datum) is not None for s in self.gewichten):
            return []  # alles in een keer kopen, of nog even wachten
        tekst = ", ".join(f"{getal(100 * g, 0)}% {s}" for s, g in self.gewichten.items())
        return [
            Order(symbool=s, actie="KOOP", reden=f"vaste verdeling ({tekst}), kopen en vasthouden", gewicht=g)
            for s, g in self.gewichten.items()
        ]


class _Doelgroep(Extra):
    """Regels die op een vast moment een doelgroep kiezen: wat erin hoort blijft of komt, de rest gaat eruit."""

    per = "maand"

    def _doel(self, datum: str, markt: Markt, symbolen: list[str]) -> dict[str, str] | None:
        """De symbolen die erin horen, met de reden. None = vandaag geen oordeel (niets doen)."""
        raise NotImplementedError

    def _gewicht(self) -> float | None:
        return None

    def besluit(self, datum: str, markt: Markt, symbolen: list[str], posities: dict[str, Positie]) -> list[Order]:
        if not is_laatste_beursdag(markt, self.cfg, datum, self.per):
            return []
        doel = self._doel(datum, markt, symbolen)
        if doel is None:
            return []
        orders: list[Order] = []
        verkocht: set[str] = set()
        for symbool in posities:
            if symbool in doel or symbool in self._wacht(kopen=False):
                continue
            orders.append(Order(symbool=symbool, actie="VERKOOP", reden=self._waarom_eruit(symbool)))
            verkocht.add(symbool)
        bezet = self.bezet(posities)
        vrij = self.vrije_plekken(posities, na_verkopen=verkocht) if self.max_posities is not None else len(doel)
        for symbool, reden in doel.items():
            if vrij <= 0:
                break
            if symbool in bezet:
                continue
            orders.append(Order(symbool=symbool, actie="KOOP", reden=reden, gewicht=self._gewicht()))
            vrij -= 1
        return orders

    def _waarom_eruit(self, symbool: str) -> str:
        return "hoort niet meer bij de doelgroep"


class TrendMaand(_Doelgroep):
    """Faber: boven het gemiddelde van de laatste 10 maandslotkoersen vasthouden, anders kas."""

    soort = "trend_maand"
    max_posities = None

    def __init__(self, naam: str, klassen: list[str], maanden: int, cfg: dict):
        super().__init__(naam, {"maanden": int(maanden)}, cfg)
        self.klassen = list(klassen)
        self.maanden = int(maanden)

    def _gewicht(self) -> float:
        return 1.0 / len(self.klassen)

    def _doel(self, datum: str, markt: Markt, symbolen: list[str]) -> dict[str, str]:
        doel: dict[str, str] = {}
        for symbool in self.klassen:
            sloten = maandsloten(markt, symbool, datum)
            if len(sloten) < self.maanden or markt.bar(symbool, datum) is None:
                continue  # te weinig geschiedenis of vandaag geen koers: geen signaal, dus niet erin
            gemiddelde = sum(sloten[-self.maanden:]) / self.maanden
            if sloten[-1] > gemiddelde:
                doel[symbool] = (
                    f"maandslot {getal(sloten[-1], 2)} boven het gemiddelde van {self.maanden} maanden "
                    f"({getal(gemiddelde, 2)}): {getal(100 * self._gewicht(), 0)}% erin"
                )
        return doel

    def _waarom_eruit(self, symbool: str) -> str:
        return f"maandslot niet meer boven het gemiddelde van {self.maanden} maanden: naar kas"


class TrendWeek(_Doelgroep):
    """Crypto: na een positieve week vasthouden, anders kas. Wekelijks."""

    soort = "trend_week"
    max_posities = None
    per = "week"

    def __init__(self, naam: str, munten: list[str], terugblik_dagen: int, cfg: dict):
        super().__init__(naam, {"terugblik_dagen": int(terugblik_dagen)}, cfg)
        self.munten = list(munten)
        self.terugblik = int(terugblik_dagen)

    def _gewicht(self) -> float:
        return 1.0 / len(self.munten)

    def _doel(self, datum: str, markt: Markt, symbolen: list[str]) -> dict[str, str]:
        doel: dict[str, str] = {}
        for symbool in self.munten:
            rendement = markt.kalender_rendement(symbool, datum, self.terugblik)
            if rendement is not None and rendement > 0 and markt.bar(symbool, datum) is not None:
                doel[symbool] = (
                    f"rendement over {self.terugblik} dagen {getal(rendement, 1, teken=True)}%: "
                    f"{getal(100 * self._gewicht(), 0)}% erin"
                )
        return doel

    def _waarom_eruit(self, symbool: str) -> str:
        return f"rendement over {self.terugblik} dagen niet positief: naar kas"


class _Rangorde(_Doelgroep):
    """De beste 'top' van een lijst aandelen, gewone 10% per positie, maandelijks."""

    def __init__(self, naam: str, top: int, instellingen: dict, cfg: dict):
        super().__init__(naam, instellingen, cfg)
        self.top = int(top)
        self.max_posities = int(top)

    def _score(self, markt: Markt, symbool: str, datum: str) -> float | None:
        raise NotImplementedError

    def _tekst(self, score: float) -> str:
        raise NotImplementedError

    def _doel(self, datum: str, markt: Markt, symbolen: list[str]) -> dict[str, str] | None:
        scores = []
        for symbool in symbolen:
            if markt.bar(symbool, datum) is None:
                continue
            score = self._score(markt, symbool, datum)
            if score is not None:
                scores.append((symbool, score))
        if len(scores) < self.top:
            return None  # te weinig om een rangorde te maken: deze maand niets doen
        scores.sort(key=lambda x: (-x[1], x[0]))
        return {
            s: f"plek {i} van {len(scores)}: {self._tekst(score)}"
            for i, (s, score) in enumerate(scores[: self.top], 1)
        }

    def _waarom_eruit(self, symbool: str) -> str:
        return f"hoort niet meer bij de beste {self.top}"


class Momentum12_1(_Rangorde):
    soort = "momentum_12_1"

    def __init__(self, naam: str, top: int, cfg: dict):
        super().__init__(naam, top, {"top": int(top)}, cfg)

    def _score(self, markt: Markt, symbool: str, datum: str) -> float | None:
        sloten = maandsloten(markt, symbool, datum)
        # sloten[-1] is deze maand; [-2] is een maand geleden; [-13] is twaalf maanden daarvoor.
        if len(sloten) < 13 or sloten[-13] <= 0:
            return None
        return 100.0 * (sloten[-2] / sloten[-13] - 1.0)

    def _tekst(self, score: float) -> str:
        return f"rendement van 12 tot 1 maand geleden {getal(score, 1, teken=True)}%"


class LageSchommeling(_Rangorde):
    soort = "lage_schommeling"

    def __init__(self, naam: str, top: int, terugblik_dagen: int, cfg: dict):
        super().__init__(naam, top, {"top": int(top), "terugblik_dagen": int(terugblik_dagen)}, cfg)
        self.terugblik = int(terugblik_dagen)

    def _score(self, markt: Markt, symbool: str, datum: str) -> float | None:
        schommeling = markt.kalender_schommeling(symbool, datum, self.terugblik)
        deel = markt.tot_en_met(symbool, datum)
        # Minstens een jaar aan koersen: anders is 'drie jaar' een te groot woord.
        if schommeling is None or deel is None or len(deel) < 250:
            return None
        return -schommeling  # hoe lager de schommeling, hoe hoger de score

    def _tekst(self, score: float) -> str:
        return f"schommeling per dag {getal(-score, 2)}% over {round(self.terugblik / 365)} jaar"


# ------------------------------------------------------------ uit config


def instellingen(cfg: dict) -> dict:
    return cfg.get("extra") or {}


def portefeuilles(cfg: dict) -> list[dict]:
    return list(instellingen(cfg).get("portefeuilles") or [])


def meetlat_namen(cfg: dict) -> tuple[str, ...]:
    """De extra portefeuilles die zelf een meetlat zijn (kopen en vasthouden)."""
    return tuple(str(p["naam"]) for p in portefeuilles(cfg) if p.get("soort") == "vast")


def eigen_meetlat(cfg: dict, naam: str) -> tuple[str, bool] | None:
    """De meetlat van een extra regelportefeuille, en of de vergelijking ruw is (niet 'even belegd').

    Ruw voor de regels die kiezen WANNEER ze belegd zijn (trend): 'even belegd'
    haalt juist dat weg, en dan blijft er niets te meten over.
    """
    for p in portefeuilles(cfg):
        if str(p["naam"]) == naam and p.get("meetlat"):
            return str(p["meetlat"]), str(p.get("vergelijking", "even_belegd")) == "ruw"
    return None


def nodig(cfg: dict, p: dict) -> list[str]:
    """Alle symbolen die deze portefeuille gebruikt."""
    if p.get("lijst") == "aandelen":
        return [str(s) for s in cfg["watchlist"]["aandelen"]]
    if p["soort"] == "vast":
        return [str(s) for s in p["gewichten"]]
    return [str(s) for s in p["symbolen"]]


def maak(cfg: dict, p: dict) -> Extra:
    naam, soort = str(p["naam"]), str(p["soort"])
    if soort == "vast":
        if p.get("lijst") == "aandelen":
            lijst = nodig(cfg, p)
            return VasteVerdeling(naam, {s: 1.0 / len(lijst) for s in lijst}, cfg)
        return VasteVerdeling(naam, p["gewichten"], cfg)
    if soort == "trend_maand":
        return TrendMaand(naam, p["symbolen"], int(p["maanden"]), cfg)
    if soort == "trend_week":
        return TrendWeek(naam, p["symbolen"], int(p["terugblik_dagen"]), cfg)
    if soort == "momentum_12_1":
        return Momentum12_1(naam, int(p["top"]), cfg)
    if soort == "lage_schommeling":
        return LageSchommeling(naam, int(p["top"]), int(p["terugblik_dagen"]), cfg)
    raise ValueError(f"onbekende soort extra portefeuille: {soort}")
