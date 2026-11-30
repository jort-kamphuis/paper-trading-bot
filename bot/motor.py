"""De motor: laat de strategieën dag na dag hun werk doen.

De regel die alles eerlijk houdt: een strategie beslist op basis van de data
tot en met dag T, en de trade wordt uitgevoerd op de openingskoers van de
eerstvolgende handelsdag. Zo kan geen enkele strategie een koers gebruiken die
op het moment van beslissen nog niet bekend was.

Dezelfde motor draait de backtest en de echte dagelijkse ronde. Dat is met
opzet: zo kan de backtest niet per ongeluk andere regels hanteren.

Twee dingen maken hem bestand tegen het echte leven:
* De wachtrij met orders staat in de database. Het dagelijkse script stopt
  tussen gisteren en vandaag, en een besluit van gisteren moet dat overleven.
* Een dag die al verwerkt is, wordt overgeslagen. Draait het script per
  ongeluk twee keer, dan komen er geen dubbele trades.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta

from bot import database
from bot.markt import Markt
from bot.portefeuille import Portefeuille, nieuwe_portefeuille
from bot.strategieen.basis import DagContext, Order, Strategie

# Een order die na zoveel kalenderdagen nog niet is uitgevoerd, vervalt.
# Zonder deze grens zou een order uit het verre verleden ineens kunnen afgaan.
ORDER_VERVALT_NA_DAGEN = 5


@dataclass
class WachtendeOrder:
    order: Order
    besluit_datum: str


@dataclass
class Deelnemer:
    """Een strategie met zijn portefeuille en de symbolen die hij volgt."""

    strategie: Strategie
    portefeuille: Portefeuille
    symbolen: list[str]
    wachtrij: list[WachtendeOrder] = field(default_factory=list)
    # Alleen voor de extra portefeuilles: fondsen buiten de gewone lijst die deze
    # portefeuille nodig heeft. Ontbreekt daar op een beursdag een koers, dan wacht
    # deze portefeuille (en alleen deze) tot de koers er is.
    vereist: list[str] = field(default_factory=list)


class Motor:
    def __init__(self, con: sqlite3.Connection, cfg: dict, markt: Markt, wisselkoers):
        self.con = con
        self.cfg = cfg
        self.markt = markt
        # Alleen nog voor de weergave in euro's; gerekend wordt in dollars.
        self.wisselkoers = wisselkoers
        self.deelnemers: list[Deelnemer] = []
        self.overgeslagen_dagen = 0
        # Dingen die niet klopten en gemeld moeten worden (bijvoorbeeld een
        # splitsing die niet te plaatsen was).
        self.problemen: list[str] = []
        self.kalender_symbool = (cfg.get("rapport") or {}).get("kalender_symbool", "SPY")
        # Extra portefeuilles die in deze ronde op een koers wachten (zie _wacht_op_koers).
        self.wachtend: dict[str, str] = {}

    # ---------- opzetten ----------

    def voeg_toe(
        self, strategie: Strategie, symbolen: list[str], gestart_op: str | None = None,
        vereist: list[str] | None = None,
    ) -> Deelnemer:
        """Zet een strategie klaar met zijn portefeuille en zijn wachtrij."""
        instellingen = self.cfg["algemeen"]
        naam = strategie.naam
        pf = Portefeuille.uit_database(self.con, naam, instellingen)
        if pf is None:
            pf = nieuwe_portefeuille(
                naam,
                getattr(strategie, "soort", strategie.naam),
                instellingen,
                gestart_op,
                variant=getattr(strategie, "variant", "standaard"),
            )
            pf.bewaar(self.con)
            self.con.commit()
        # De meetlatten hebben geen grens op het aantal posities; de rest wel.
        pf.max_posities = getattr(strategie, "max_posities", pf.max_posities)
        deelnemer = Deelnemer(strategie=strategie, portefeuille=pf, symbolen=list(symbolen),
                              vereist=list(vereist or []))
        deelnemer.wachtrij = self._lees_wachtrij(naam)
        self.deelnemers.append(deelnemer)
        return deelnemer

    # ---------- wachtrij in de database ----------

    def _lees_wachtrij(self, portefeuille: str) -> list[WachtendeOrder]:
        rijen = self.con.execute(
            "SELECT * FROM wachtrij WHERE portefeuille = ? ORDER BY id", (portefeuille,)
        ).fetchall()
        return [
            WachtendeOrder(
                order=Order(
                    symbool=r["symbool"],
                    actie=r["actie"],
                    reden=r["reden"] or "",
                    zekerheid=r["zekerheid"],
                    gewicht=r["gewicht"],
                ),
                besluit_datum=r["besluit_datum"],
            )
            for r in rijen
        ]

    def _zet_in_wachtrij(self, portefeuille: str, wachtend: WachtendeOrder) -> None:
        self.con.execute(
            """INSERT INTO wachtrij (portefeuille, symbool, actie, reden, zekerheid, besluit_datum, gewicht)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(portefeuille, symbool, actie, besluit_datum) DO NOTHING""",
            (
                portefeuille,
                wachtend.order.symbool,
                wachtend.order.actie,
                wachtend.order.reden,
                wachtend.order.zekerheid,
                wachtend.besluit_datum,
                wachtend.order.gewicht,
            ),
        )

    def _haal_uit_wachtrij(self, portefeuille: str, wachtend: WachtendeOrder) -> None:
        """Haal een order weg op zijn eigen kenmerken, niet op een rijnummer.

        Die vier kolommen zijn samen uniek. Een rijnummer van de database zou
        hier gevaarlijk zijn: als een invoegpoging niets doet omdat de order al
        bestond, geeft de database het nummer van een eerdere rij terug, en dan
        zou je de verkeerde order wissen.
        """
        self.con.execute(
            """DELETE FROM wachtrij
               WHERE portefeuille = ? AND symbool = ? AND actie = ? AND besluit_datum = ?""",
            (portefeuille, wachtend.order.symbool, wachtend.order.actie, wachtend.besluit_datum),
        )

    # ---------- een dag draaien ----------

    def draai_dag(self, datum: str, stil: bool = True) -> None:
        """Doe alles voor een dag: eerst uitvoeren, dan waarderen, dan beslissen.

        Alles van deze dag gaat in een keer de database in. Gaat er iets mis,
        dan is er niets half gedaan.
        """
        koersen_usd = self.markt.slotkoersen_usd(datum)

        try:
            for deelnemer in self.deelnemers:
                naam = deelnemer.portefeuille.naam
                begin = deelnemer.portefeuille.gestart_op
                if begin and datum < begin:
                    # Deze portefeuille bestond toen nog niet, bijvoorbeeld een
                    # challenger die later is gestart. Niet met terugwerkende
                    # kracht laten meedoen.
                    continue
                if database.dag_is_verwerkt(self.con, naam, datum):
                    self.overgeslagen_dagen += 1
                    continue
                if deelnemer.vereist and self._wacht_op_koers(deelnemer, datum):
                    continue
                # Eerst dividend en splitsingen, dan pas de orders: wie op de
                # ochtend van de ex-datum verkoopt, had het aandeel ervoor nog,
                # en een verkoop na een splitsing gaat over het nieuwe aantal.
                self._sluit_verdwenen(deelnemer, datum)
                self._verwerk_uitkeringen(deelnemer, datum)
                self._voer_wachtrij_uit(deelnemer, datum, stil=stil)
                deelnemer.portefeuille.bewaar_waarde(self.con, datum, koersen_usd)
                self._beslis(deelnemer, datum)
                database.markeer_dag_verwerkt(self.con, naam, datum)
            self.con.commit()
        except Exception:
            # De database gaat terug naar het begin van de dag. De
            # portefeuilles in het geheugen weten daar niets van, dus die
            # lezen we opnieuw in. Anders zou een strategie die vandaag al
            # "gekocht" had met een verkeerde kas verder rekenen.
            self.con.rollback()
            self._herstel_na_storing()
            raise

    def _wacht_op_koers(self, deelnemer: Deelnemer, datum: str) -> bool:
        """Moet deze extra portefeuille wachten omdat een eigen fonds vandaag geen koers heeft?

        De gewone lijst wordt vooraf gecontroleerd (bot/volledigheid.py): ontbreekt
        daar iets, dan handelt niemand. De fondsen van de extra portefeuilles vallen
        daar bewust buiten. Hier geldt daarom per portefeuille: ontbreekt op een
        beursdag de koers van een eigen fonds omdat de koersen van dat fonds nog
        niet zo ver zijn, dan wordt deze dag (en alles erna) voor deze portefeuille
        niet verwerkt. De volgende ronde haalt het in.

        Wachten doet hij niet eeuwig. Heeft het fonds al een latere koers, dan komt
        de ontbrekende dag niet meer: verder met de laatst bekende koers. En loopt
        het fonds al zoveel beursdagen achter als de grens voor een verdwenen
        aandeel, dan gaat de portefeuille verder zonder (een positie wordt gesloten).
        """
        from bot import volledigheid

        naam = deelnemer.portefeuille.naam
        if naam in self.wachtend:
            return True  # een eerdere dag ontbrak al: de dagen erna niet in de verkeerde volgorde verwerken
        if not self.markt.heeft(self.kalender_symbool) or not self.markt.is_handelsdag(self.kalender_symbool, datum):
            return False
        grens = volledigheid.verdwenen_grens(self.cfg)
        laatste_beursdag = self.markt.handelsdagen_van(self.kalender_symbool)[-1]
        for symbool in deelnemer.vereist:
            if self.markt.bar(symbool, datum) is not None:
                continue
            eigen = self.markt.handelsdagen_van(symbool)
            if eigen and eigen[-1] > datum:
                continue  # er is al een latere koers: deze dag komt niet meer
            gemist = (
                volledigheid.gemiste_beursdagen(self.markt, symbool, laatste_beursdag, self.kalender_symbool)
                if eigen else 0
            )
            if gemist < grens:
                self.wachtend[naam] = f"{naam}: geen koers voor {symbool} op {datum}; deze portefeuille wacht"
                return True
        return False

    def _herstel_na_storing(self) -> None:
        """Lees alle portefeuilles en wachtrijen opnieuw uit de database."""
        instellingen = self.cfg["algemeen"]
        for deelnemer in self.deelnemers:
            naam = deelnemer.portefeuille.naam
            opnieuw = Portefeuille.uit_database(self.con, naam, instellingen)
            if opnieuw is not None:
                deelnemer.portefeuille = opnieuw
            else:
                deelnemer.portefeuille.nieuwe_trades.clear()
            deelnemer.wachtrij = self._lees_wachtrij(naam)

    def _sluit_verdwenen(self, deelnemer: Deelnemer, datum: str) -> None:
        """Verkoop een aandeel dat al een paar beursdagen geen koers meer heeft.

        Vooraf vastgelegde regel (config.yaml, beurskalender.verdwenen_na_beursdagen):
        een aandeel dat van de beurs is gehaald of langdurig is stilgelegd, wordt
        verkocht tegen de laatste bekende slotkoers. Zonder deze regel blijft zo'n
        positie eeuwig op een oude koers staan en blokkeert hij de handel.
        Alleen op beursdagen, en nooit voor crypto (die handelt elke dag).
        """
        from bot import volledigheid
        from bot.config import is_crypto

        if not self.markt.heeft(self.kalender_symbool) or not self.markt.is_handelsdag(self.kalender_symbool, datum):
            return
        grens = volledigheid.verdwenen_grens(self.cfg)
        pf = deelnemer.portefeuille
        eurusd = self.wisselkoers.op(datum) if self.wisselkoers is not None else 0.0
        for symbool in list(pf.posities):
            if is_crypto(symbool):
                continue
            if volledigheid.gemiste_beursdagen(self.markt, symbool, datum, self.kalender_symbool) < grens:
                continue
            laatste = self.markt.slot_op_of_voor(symbool, datum)
            if not laatste:
                continue
            laatste_dag = self.markt.tot_en_met(symbool, datum).index[-1]
            pf.verkoop(
                symbool=symbool, datum=datum, besluit_datum=datum, open_koers=laatste, valuta="USD",
                eurusd=eurusd,
                reden=f"geen koers meer sinds {laatste_dag} ({grens} beursdagen): verkocht tegen de laatste slotkoers",
            )
            self.problemen.append(f"{pf.naam} {symbool}: geen koers meer sinds {laatste_dag}, positie gesloten")

    def _verwerk_uitkeringen(self, deelnemer: Deelnemer, datum: str) -> None:
        """Dividend in de kas, en na een splitsing het aantal stukken bijwerken.

        Een splitsing is lastig, omdat Yahoo oude koersen achteraf aanpast.
        Wie voor de splitsing kocht, kocht tegen de oude (onaangepaste) prijs
        en heeft dus het oude aantal stukken: dat moet met de factor omhoog.
        Maar in een backtest is alle geschiedenis al aangepast, en is het aantal
        stukken al goed. Het verschil zie je aan de koopprijs: is die ongeveer
        de factor hoger dan de aangepaste openingskoers van die dag, dan is er
        tegen de oude prijs gekocht. Is het geen van beide, dan klopt er iets
        niet en melden we het.
        """
        pf = deelnemer.portefeuille
        for symbool, positie in list(pf.posities.items()):
            bar = self.markt.bar(symbool, datum)
            if bar is None:
                continue
            if bar.splitsing and bar.splitsing > 0 and bar.splitsing != 1 and positie.gekocht_op < datum:
                factor = bar.splitsing
                dan = self.markt.bar(symbool, positie.gekocht_op)
                if not positie.koopprijs or dan is None or dan.open <= 0:
                    pf.pas_splitsing_toe(symbool, factor, datum)
                else:
                    verhouding = positie.koopprijs / dan.open
                    if abs(verhouding / factor - 1.0) < 0.25:
                        pf.pas_splitsing_toe(symbool, factor, datum)
                    elif abs(verhouding - 1.0) < 0.25:
                        pass  # al tegen de aangepaste prijs gekocht (backtest)
                    else:
                        self.problemen.append(
                            f"{pf.naam} {symbool}: splitsing {factor:g} op {datum}, maar de "
                            f"koopprijs past bij geen van beide; niet verwerkt"
                        )
            if bar.dividend and bar.dividend > 0 and positie.gekocht_op < datum:
                pf.ontvang_dividend(symbool, bar.dividend, datum)

    def _voer_wachtrij_uit(self, deelnemer: Deelnemer, datum: str, stil: bool) -> None:
        """Voer de orders uit die vandaag aan de beurt zijn."""
        pf = deelnemer.portefeuille
        eurusd = self.wisselkoers.op(datum) if self.wisselkoers is not None else 0.0
        overblijvend: list[WachtendeOrder] = []

        # Verkopen eerst, zodat het geld weer beschikbaar is om te kopen.
        # De waarde waarop de aankoopbedragen worden gebaseerd: een keer per beslisdag,
        # voor er iets wordt uitgevoerd. Anders krijgt elk volgend symbool iets minder
        # (de kosten van de vorige aankoop gaan er dan steeds af).
        waarde_op = {
            d: pf.totale_waarde(self.markt.slotkoersen_usd(d))
            for d in {w.besluit_datum for w in deelnemer.wachtrij}
        }
        wachtrij = sorted(
            deelnemer.wachtrij, key=lambda w: 0 if w.order.actie == "VERKOOP" else 1
        )

        for wachtend in wachtrij:
            order = wachtend.order
            if datum <= wachtend.besluit_datum:
                overblijvend.append(wachtend)
                continue

            if self._order_verlopen(wachtend, datum):
                if not stil:
                    print(f"    order vervallen: {order.actie} {order.symbool}")
                self._haal_uit_wachtrij(pf.naam, wachtend)
                continue

            bar = self.markt.bar(order.symbool, datum)
            if bar is None:
                # Beurs dicht voor dit symbool; morgen opnieuw proberen.
                overblijvend.append(wachtend)
                continue

            if order.actie == "KOOP":
                # Elke aankoop krijgt een vast deel van de waarde van de
                # portefeuille, gewaardeerd tegen de koersen van de beslisdag
                # (die waren bekend). Standaard 10%; de meetlatten geven zelf
                # een gewicht mee (alles in een keer, of gelijk verdeeld).
                gewicht = order.gewicht if order.gewicht is not None else pf.positie_pct / 100.0
                waarde = waarde_op[wachtend.besluit_datum]
                bedrag = gewicht * waarde
                if order.gewicht is not None:
                    # De meetlatten kopen alles in een keer. Houd de kosten er vooraf
                    # af, anders krijgen de laatste symbolen minder (de kas raakt op).
                    bedrag = bedrag / (1.0 + pf.kosten_pct / 100.0)
                pf.koop(
                    symbool=order.symbool,
                    datum=datum,
                    besluit_datum=wachtend.besluit_datum,
                    open_koers=bar.open,
                    valuta=bar.valuta,
                    eurusd=eurusd,
                    reden=order.reden,
                    zekerheid=order.zekerheid,
                    bedrag_usd=bedrag,
                )
            else:
                pf.verkoop(
                    symbool=order.symbool,
                    datum=datum,
                    besluit_datum=wachtend.besluit_datum,
                    open_koers=bar.open,
                    valuta=bar.valuta,
                    eurusd=eurusd,
                    reden=order.reden,
                    zekerheid=order.zekerheid,
                )
            # Uitgevoerd of niet mogelijk (bijvoorbeeld te weinig kas): in
            # beide gevallen is deze order afgehandeld.
            self._haal_uit_wachtrij(pf.naam, wachtend)

        deelnemer.wachtrij = overblijvend
        pf.bewaar(self.con)

    @staticmethod
    def _order_verlopen(wachtend: WachtendeOrder, datum: str) -> bool:
        grens = date.fromisoformat(wachtend.besluit_datum) + timedelta(
            days=ORDER_VERVALT_NA_DAGEN
        )
        return date.fromisoformat(datum) > grens

    def is_beursdag(self, datum: str) -> bool:
        """Was de Amerikaanse beurs open? Zonder SPY in de data (tests) telt elke dag."""
        if not self.markt.heeft(self.kalender_symbool):
            return True
        return self.markt.is_handelsdag(self.kalender_symbool, datum)

    def _beslis(self, deelnemer: Deelnemer, datum: str) -> None:
        """Laat de strategie beslissen op basis van de data tot en met vandaag.

        Alleen op beursdagen. In het weekend handelt alleen crypto; wie dan een
        ranglijst maakt en plekken vult, geeft crypto een voorsprong die niets
        met de strategie te maken heeft. Orders gaan wel gewoon af op de
        eerstvolgende koers, voor crypto dus ook in het weekend.
        """
        strategie = deelnemer.strategie
        beursdag = self.is_beursdag(datum)
        if getattr(strategie, "alleen_beursdagen", True) and not beursdag:
            return
        pf = deelnemer.portefeuille
        strategie.dag = DagContext(
            datum=datum,
            is_beursdag=beursdag,
            wachtende_kopen={w.order.symbool for w in deelnemer.wachtrij if w.order.actie == "KOOP"},
            wachtende_verkopen={w.order.symbool for w in deelnemer.wachtrij if w.order.actie == "VERKOOP"},
            kas_usd=pf.kas_usd,
            waarde_usd=pf.totale_waarde(self.markt.slotkoersen_usd(datum)),
            max_posities=pf.max_posities,
        )
        orders = strategie.besluit(
            datum=datum,
            markt=self.markt,
            symbolen=deelnemer.symbolen,
            posities=dict(deelnemer.portefeuille.posities),
        )
        al_in_wachtrij = {(w.order.symbool, w.order.actie) for w in deelnemer.wachtrij}
        for order in orders:
            if (order.symbool, order.actie) in al_in_wachtrij:
                continue
            wachtend = WachtendeOrder(order=order, besluit_datum=datum)
            self._zet_in_wachtrij(deelnemer.portefeuille.naam, wachtend)
            deelnemer.wachtrij.append(wachtend)
            al_in_wachtrij.add((order.symbool, order.actie))

    # ---------- een reeks dagen draaien ----------

    def draai_periode(self, van: str, tot: str, stil: bool = True) -> int:
        """Draai alle handelsdagen tussen 'van' en 'tot' (beide inbegrepen)."""
        dagen = [d for d in self.markt.datums if van <= d <= tot]
        for i, datum in enumerate(dagen, 1):
            self.draai_dag(datum, stil=stil)
            if not stil and (i % 50 == 0 or i == len(dagen)):
                print(f"  {i}/{len(dagen)} dagen ({datum})")
        return len(dagen)

    def openstaande_orders(self) -> list[tuple[str, WachtendeOrder]]:
        """Alles wat nog moet worden uitgevoerd, voor het overzicht."""
        uit: list[tuple[str, WachtendeOrder]] = []
        for deelnemer in self.deelnemers:
            for wachtend in deelnemer.wachtrij:
                uit.append((deelnemer.portefeuille.naam, wachtend))
        return uit
