# Paper trading-bot

Een bot die met **nep-geld** handelt om één vraag te beantwoorden:

> Doet een strategie het beter dan simpelweg de markt kopen en vasthouden?

Er wordt nergens met echt geld gehandeld. Er zit geen koppeling met een broker
in deze code en die komt er ook niet in. Tests bewaken dat
(`tests/test_geen_echt_geld.py`): de bot leest geen enkele sleutel van een beurs
of broker (alleen die van Claude en Telegram), en de code wordt doorzocht op
bekende opdrachten om een order te plaatsen of geld te verplaatsen. Dat zoeken
op woorden is een vangnet, geen garantie; de echte garantie is dat er geen
sleutel bestaat waarmee de bot ergens geld zou kunnen bewegen.

**Dit is geen beleggingsadvies.** Wat hier uitkomt is een meting op nep-geld,
geen aanbeveling om iets te kopen of te verkopen.

---

## De hoofdvraag, vooraf vastgelegd

Wie achteraf kiest welke vergelijking telt, vindt altijd wel iets dat
"werkt". Daarom staat hier, voor de start, precies wat de meting moet
beantwoorden. Dit verandert tijdens de meting niet.

| | |
|---|---|
| **Vraag** | Zit er informatie in de **rangorde** van de AI? Doet `ai_rangorde` (altijd belegd in de 10 symbolen met de grootste voorsprong: de kans van de AI min de basiskans van dat symbool) het beter dan de gelijk verdeelde kopen-en-vasthouden-meetlat van zijn eigen 30 symbolen (`gelijk_ai`), als die meetlat **elke dag even veel belegd is** als `ai_rangorde`? |
| **Maatstaf** | Per beursdag: het rendement van `ai_rangorde` min (het belegde deel van `ai_rangorde` de dag ervoor × het rendement van de meetlat). In dollars, inclusief dividend en na kosten en slippage. Kas levert 0% op |
| **Toets** | Eenzijdig (is `ai_rangorde` beter?). De dagverschillen gaan in aaneengesloten blokken van ongeveer 10 beursdagen; op de blokgemiddelden een t-toets met (aantal blokken − 1) vrijheidsgraden |
| **Start** | maandag 23 november 2026. Deze dag ligt vast in `config.yaml` (`meting.start`), ook als de eerste nacht mislukt |
| **Duur** | 12 maanden, tot en met dinsdag 23 november 2027. Er wordt nooit verder gerekend. Daarna beoordeelt de AI niets meer |
| **Meetmomenten** | Vier, vooraf vastgelegd: na 3, 6, 9 en 12 maanden (23 februari, 23 mei, 23 augustus en 23 november 2027), elk met een eigen, strengere grens voor de p-waarde (zie hieronder). Het eerste moment met een hoger rendement en een p-waarde op of onder de grens geeft "ja", en dat blijft zo. Is dat na het vierde moment niet gebeurd, dan is het "nee" |
| **Daarnaast** | Cijfers die erbij staan maar niet de hoofdvraag zijn: het verschil met `gelijk_alle` (alle 46 symbolen), even belegd; het verschil met meetlatten van **dezelfde soort** (aandelen plus ETF's, of crypto), even belegd; en de handelskosten van `ai_rangorde` in procentpunten |

### De vier meetmomenten en hun grenzen

Wie vier keer kijkt en elke keer de grens van 0,05 gebruikt, heeft samen veel meer
dan 5% kans om door toeval een keer "ja" te zien (in een simulatie met deze toets:
meer dan 9%). Daarom is de grens per moment strenger. De methode heet
**O'Brien-Fleming** en wordt veel gebruikt bij medische studies met
tussentijdse analyses: vroeg is de grens heel streng, aan het eind bijna de
gewone 0,05. Zo kost vroeg kijken bijna niets van de kans om aan het eind een echt
verschil te vinden.

| Meetmoment | Datum | Grens voor de p-waarde (eenzijdig) |
|---|---|---|
| na 3 maanden | 23 februari 2027 | 0,00026 |
| na 6 maanden | 23 mei 2027 | 0,0071 |
| na 9 maanden | 23 augustus 2027 | 0,0226 |
| na 12 maanden | 23 november 2027 | 0,0415 |

* De grenzen horen bij vier even grote stappen en samen 5% eenzijdig (in de
  z-schaal: 1,733 × wortel(4 / nummer van het moment)). Met de toets van deze bot
  komt het in een simulatie zonder echt verschil uit op 5 tot 6% vals alarm over
  alle momenten samen. `tests/test_meting.py` controleert dat bij elke ronde.
* Een moment telt zodra de koers van die dag er is, en er wordt gerekend tot en met
  die datum, niet verder. Valt de datum in het weekend (23 mei 2027 is een
  zondag), dan is dat tot en met de laatste beursdag ervoor.
* Tussen de momenten staat er "nog niet te zeggen", ook bij een lage p-waarde.
* Na een "ja" loopt de meting gewoon door tot 23 november 2027, zodat de andere
  cijfers compleet zijn. Het antwoord verandert dan niet meer.
* De grenzen staan in `config.yaml` onder `meting.meetmomenten`; het rekenwerk in
  `bot/meting.py`.

### Waarom de rangorde, en niet `ai_analist`

`ai_analist` koopt alleen bij een kans van 0,55 of meer. In de eerste echte
proefnacht (13 november 2026, 46 symbolen) kwam geen enkele kans daar in de buurt:
de hoogste lag 0,04 boven de basiskans van het symbool. Een portefeuille die
niets koopt, kan de vraag niet beantwoorden. De koopgrens verlagen om toch trades
te krijgen zou de regels aanpassen aan de uitkomst.

`ai_rangorde` gebruikt dezelfde kansen anders: hij is altijd belegd in de 10
symbolen die de AI het hoogst boven hun basiskans zet, ook als dat verschil nul of
negatief is. De vraag is dan niet "durft de AI iets te kopen?" maar "staat wat de
AI hoger zet, er twee weken later ook beter voor?". Hij wisselt alleen na de
houdtijd van 14 dagen, heeft hooguit 2 cryptoposities, en roept de API niet aan:
hij leest de kansen die `ai_analist` die nacht al gaf. `ai_analist` zelf blijft
draaien, als verkennende portefeuille.

Een eerlijke kanttekening: het model geeft kansen in stappen van 0,01 en de
meeste liggen dicht bij de basiskans. In de proefnacht hadden 4 van de 30
symbolen een positieve voorsprong en stonden er 10 precies op nul. Bij een gelijke
voorsprong beslist daarom een tweede sleutel: de **verwachting gedeeld door de
dagschommeling**, en pas daarna de naam van het symbool. Die tweede sleutel
bepaalt dus een flink deel van de keuze.

Dat is ook een signaal van de AI, geen toeval of een regel van buitenaf. De
verwachting (het extra rendement in procenten dat het model verwacht) komt uit
hetzelfde antwoord als de kans. Alleen de dagschommeling rekent de code zelf uit,
uit de koersen van de laatste 28 dagen: delen daardoor maakt een verwachting van
1% bij een rustig aandeel zwaarder dan 1% bij een wild aandeel. Het is dezelfde
volgorde die `ai_analist` gebruikt als er meer koopkandidaten dan plekken zijn.
De hoofdvraag meet dus de rangorde van de AI als geheel: eerst de kans tegenover
de basiskans, bij een gelijke stand de verwachting per eenheid schommeling.

Waarom verder zo, en niet anders (review november 2026):

* **De eigen lijst als meetlat.** `ai_rangorde` kiest uit 30 symbolen. De eerlijke
  meetlat is dan kopen en vasthouden van precies die 30 (`gelijk_ai`). Tegenover
  alle 46 (`gelijk_alle`) zou een deel van het verschil komen door welke symbolen
  op de lijst staan, niet door de rangorde. Dat cijfer staat er wel bij.
* **Even belegd.** Een portefeuille die niet helemaal belegd is, verliest in een
  stijgende markt van een meetlat die dat wel is, ook met goede keuzes. Een
  portefeuille die half in kas zit en verder precies de markt volgt, kwam in een
  test over 2023-2026 in een derde van de perioden van drie maanden uit als
  "betekenisvol slechter". Daarom staat de meetlat elke dag even veel belegd als
  de portefeuille de dag ervoor, de rest in kas tegen 0%. `ai_rangorde` is vrijwel
  altijd vol belegd, dus daar maakt het weinig uit; voor de andere portefeuilles
  veel.
* **De toets.** De eerste opzet (een blok-bootstrap) zei bij 61 beursdagen zonder
  enig echt verschil in ongeveer 9% van de gevallen "betekenisvol", in plaats van
  5%. De toets op blokgemiddelden komt in een simulatie op ongeveer 5% uit, ook
  als goede en slechte dagen elkaar opvolgen. `tests/test_statistiek_toets.py`
  controleert dat bij elke ronde opnieuw.
* **Wat de meting kan zien.** Ook over 12 maanden moet een voordeel flink zijn om
  "ja" te halen, en op het eerste meetmoment extreem groot. Een "nee" betekent dus
  vooral: er was geen voordeel te zien dat groot genoeg is om te tellen, niet dat
  er bewezen geen is. Bij elk meetmoment staat daarom ook het verschil zelf in
  het verslag, niet alleen ja of nee.

### Spelregels voor al het andere

Alles naast de hoofdvraag is **verkennend**: de regelstrategieën, `ai_analist`,
het Haiku-controlepotje, `ai_enkel`, `ai_rangorde_omgekeerd`,
`ai_consensus`, de meetlatten SPY en BTC, de weekrapporten. Met zoveel portefeuilles haalt er door
toeval altijd wel een de grens van 0,05. Daarom, vooraf vastgelegd:

* Een portefeuille telt alleen als **winnaar** als hij zijn eigen meetlat (even
  belegd) verslaat met een p-waarde van **0,05 gedeeld door het aantal verkennende
  portefeuilles** of lager, in een afgerond kwartaal, **en** dat in een later,
  nieuw kwartaal nog een keer doet. Eén keer heet "kandidaat". De kwartalen zijn
  de periodes tussen de meetmomenten, en elk kwartaal wordt apart gemeten.
* Het aantal is het aantal actieve portefeuilles op dat moment, zonder de
  meetlatten en zonder `ai_rangorde`. Komen er portefeuilles bij, dan wordt de
  grens strenger.
* Deze lat ligt hoog: in één kwartaal zijn er ongeveer zes blokken van 10
  beursdagen. Een winnaar is dus zeldzaam, en dat is de bedoeling.
* **Kas levert 0% op**, overal: in de portefeuilles en in de even belegde meetlat.

Het dashboard en het weekrapport tonen per portefeuille "verkennend", "kandidaat"
of "winnaar", met de grens erbij. Een weekrapport is een tussenstand.

**Ook verkennend, maar vooraf vastgelegd: klopten de kansen?** Elke kans van de
AI wordt na 14 kalenderdagen gescoord tegen wat er echt gebeurde: vanaf de
openingskoers van de dag na de beslisdag (dan zou de bot kopen) tot de slotkoers
14 dagen later, met dividend, en na 0,3% kosten. Vanaf het slot rekenen zou nieuws
van na het slot, dat de AI bij de nachtronde al ziet, laten meetellen als voorspelling.
De maat is de Brier-score (lager is beter), naast twee vergelijkingen: altijd 0,5
zeggen (0,25) en altijd de basiskans achteraf zeggen (hoe vaak het in de
meetperiode zelf uitkwam; dus niet het getal uit `config.yaml` dat de AI vooraf
als anker krijgt). Pas onder die tweede lat weet de AI iets. Daarbij een tabel per kansvak
van 0,05 (hoe vaak kwam het uit?). Kansen op opeenvolgende dagen gaan over
overlappende periodes, dus er zijn minder onafhankelijke waarnemingen dan het
aantal kansen doet lijken. Dit gebeurt **apart voor twee soorten vraag**, want het
zijn verschillende vragen:

* **relatief**, voor alle symbolen behalve SPY en BTC: doet het symbool het beter
  dan zijn referentie (SPY voor aandelen en ETF's, BTC voor crypto), na kosten?
* **absoluut**, voor SPY en BTC zelf: die zijn de referentie, en tegenover
  zichzelf valt niets te voorspellen. Daar is de referentie kas: stijgt het meer
  dan de kosten?

Bij elke kans staat in de database welke soort vraag het was (`ai_besluiten.vraag`).
De twee soorten worden nooit samengevoegd tot één score.

Hoe de kansen worden beoordeeld, ligt ook vooraf vast:

* Alleen kansen van beslisdagen van 23 november 2026 tot en met 23 november 2027 tellen mee.
* **Relatief:** is de Brier-score beter dan "altijd de basiskans achteraf zeggen"? Per
  beslisdag het gemiddelde verschil, en daarop dezelfde toets op blokgemiddelden
  als bij de hoofdvraag (eenzijdig, blokken van 10 beslisdagen). Verkennend.
* **Absoluut** (SPY en BTC): alleen tonen, geen conclusie. Dat zijn twee kansen per
  dag over overlappende periodes; daar valt weinig uit af te leiden.

**Waarom ook "dezelfde soort"?** Een AI die alleen crypto koopt, wint of verliest
tegenover alle 46 symbolen vooral door de richting van crypto, niet door goed
kiezen. Daarom lopen er twee meetlatten mee, `gelijk_aandelen` (aandelen plus
ETF's) en `gelijk_crypto`, en wordt elke AI-portefeuille ook vergeleken met wat
hij zelf per soort belegd had. De hoofdvraag blijft de vergelijking met de eigen
meetlat (`gelijk_ai`), even belegd.

**Eerlijke verwachting:** de kans is groot dat het verschil aan het eind niet te
onderscheiden is van toeval. Dat is dan ook een uitkomst: het betekent dat er
geen voordeel te zien was dat groot genoeg is om te tellen.

**De opzet lag vast op 14 november 2026**, na drie reviewrondes en een
eindcontrole. Op 15 november, nog voor de start, zijn op basis van de eerste
proefnacht vier dingen bewust veranderd en hier vastgelegd: de hoofdvraag (de
rangorde in plaats van `ai_analist`), de duur (12 maanden met vier meetmomenten
in plaats van 3 maanden), de spelregels voor de verkennende portefeuilles, en de
AI-lijst (30 symbolen). De prompts, de drempels van `ai_analist` en de toets zelf
zijn niet veranderd. Vanaf de start op 23 november verandert er niets meer aan;
alleen echte fouten worden nog gerepareerd, en dat staat dan in de geschiedenis
van de repository.

**Op 17 november is de nachtronde verschoven**, na een nacht waarin de koersbron om
01:42 UTC de beursdag nog niet had: de hoofdronde begint nu om 04:00 UTC in plaats
van 00:30 UTC, er is een herkansing om 08:00 UTC, en de AI ziet nieuws tot een
vast tijdstip (04:00 UTC; daarvoor was dat het moment waarop de ronde toevallig
draaide, rond 01:40 UTC). Aan de regels van de portefeuilles en aan de toets is
daarbij niets veranderd.

**Ook op 17 november, nog voor de start:** er kwam nieuw gratis API-tegoed bij
(100 dollar, geldig tot 20 december 2026). Daarom zouden er twee verkennende
portefeuilles extra meelopen: `ai_opus` (hetzelfde debat, dezelfde 30 symbolen en
dezelfde prompt, alle rollen op Opus 5.5) en `ai_opus_rangorde` (de rangorde op
zijn kansen), met een AI-budget van $75 per maand zolang er gratis tegoed is.

**Aangepast op 18 november, nog voor de start:** `ai_opus` en `ai_opus_rangorde`
gaan toch **niet** mee in de echte meting. In de proefweek gaf Opus bijna dezelfde
kansen als de mix: op 106 gelijke symbool-dagen was de correlatie 0,95, 47 keer
was de kans precies gelijk, en in de eerste nacht kozen de twee rangordes 7 van de
10 dezelfde symbolen. Een tweede portefeuille die bijna hetzelfde doet, maakt de
grens voor een winnaar strenger zonder iets te leren. Opus wordt daarom apart
getest, buiten de meting; in de proefweek loopt hij tot het eind door. Het
AI-budget is $35 per maand (zie "Kosten"). De hoofdvraag is niet veranderd:
`ai_rangorde` op de kansen van `ai_analist`, 30 symbolen. Naast de hoofdvraag
lopen er 11 verkennende portefeuilles mee, dus de grens voor een winnaar is 0,05
gedeeld door 11.

**Tussenstanden zijn verkennend.** Weekrapporten en het dashboard tonen onderweg
p-waarden met het woord "verkennend", nooit "betekenisvol". Wie elke week kijkt en
bij het eerste lage getal conclusies trekt, maakt de toets waardeloos.

---

## Wat er nu klaar is (stap 5 van 6)

| Onderdeel | Status |
|---|---|
| Koersen ophalen (aandelen, ETF's, crypto), met dividend en splitsingen | klaar |
| De drie regelstrategieën | klaar |
| De meetlatten: SPY, BTC, en gelijk verdeeld over alle symbolen | klaar |
| De nep-broker met kosten, slippage, dividend en splitsingen | klaar |
| Backtest over het afgelopen jaar | klaar |
| Logboek in SQLite | klaar |
| Dagelijkse ronde, veilig om twee keer te draaien | klaar |
| AI-analist (Claude): een kans per symbool, de code beslist | klaar |
| Kostenmeting en maandprognose van de AI | klaar |
| Elke nacht automatisch draaien via GitHub Actions | klaar |
| Dagelijks bericht via Telegram | klaar |
| Weekrapport met conclusies van Claude | klaar |
| Challenger: een verbetering eerst toetsen, dan eerlijk testen, pas na jouw akkoord | klaar |
| Dashboard (GitHub Pages), link onder elk Telegram-bericht | klaar |

---

## Automatisch draaien: wat jij eenmalig doet

De bot draait elke nacht om **04:00 UTC** (05:00 in de winter, 06:00 in de
zomer) vanzelf op GitHub, met een herkansing om 08:00 UTC als de eerste ronde niet
kon handelen (zie "Wat er elke nacht gebeurt"). Daarvoor moet je drie dingen
eenmalig regelen.

### 1. Een Telegram-bot aanmaken

1. Open Telegram en zoek **@BotFather** (let op het blauwe vinkje).
2. Stuur `/newbot` en volg wat BotFather vraagt: eerst een naam, daarna een
   gebruikersnaam die op `bot` eindigt.
3. Je krijgt een sleutel (een lange code met een dubbele punt erin). Zet die in
   `.env`, achter `TELEGRAM_BOT_TOKEN=`. Plak hem nergens anders.
4. Zoek je nieuwe bot op in Telegram en stuur hem een berichtje, bijvoorbeeld
   `hoi`. Pas dan kan hij jouw chat vinden.
5. Draai:

```bash
.venv\Scripts\python.exe scripts\telegram_instellen.py
```

Dat zoekt je chat-id op, vraagt of het die in `.env` mag zetten, en stuurt een
testbericht.

### 2. De sleutels naar GitHub

De nachtelijke ronde draait op GitHub en kan niet bij je `.env`. De sleutels
moeten daar dus als **Secret** staan. Als `.env` helemaal is ingevuld:

```bash
.venv\Scripts\python.exe scripts\zet_github_secrets.py
```

Dat zet de drie sleutels bij de repository, met het account jort-kamphuis. De
waarden worden nergens getoond, en op GitHub kan niemand ze meer uitlezen, ook
jij niet; je kunt ze alleen vervangen.

### 3. De eerste ronde starten

Daarna draait hij elke nacht vanzelf. Wil je niet wachten, start hem dan zelf:

```bash
gh workflow run dagelijks.yml --repo jort-kamphuis/paper-trading-bot
```

Of op GitHub: tabblad **Actions**, dan **Dagelijkse ronde**, dan **Run workflow**.

### Wat er elke nacht gebeurt

1. De tests draaien. Slaagt er een niet, dan wordt er die nacht niet gehandeld
   en krijg je een melding.
2. De koersen worden opnieuw opgehaald, alleen van dagen die af zijn. Een
   aandeel dat ontbreekt, wordt nog drie keer los geprobeerd.
3. **Zijn de koersen compleet?** Ontbreekt er een symbool, mist een aandeel een
   beursdag, of halveert of verdubbelt een aandeel zonder splitsing in de data,
   dan wordt er in die ronde niet gehandeld. Je krijgt een melding; de herkansing
   van 08:00 UTC probeert het opnieuw, en anders haalt de volgende nacht de dag
   in. Liever een ronde overslaan dan stilletjes handelen op een gat of een fout.
4. De motor verwerkt dividend en splitsingen, voert de orders van gisteren uit,
   en de strategieën beslissen.
5. Was het een beursdag, dan beoordeelt de AI-analist de nieuwste dag.
6. Op zondag: het weekrapport (zie hieronder).
7. Je krijgt een kort bericht in Telegram, zonder geluid.
8. De database wordt klein gemaakt en terug in de repository gezet. Zo blijven
   de resultaten bewaard. Je ziet dat als een commit "Dagelijkse ronde".

Gaat er iets mis, dan krijg je een bericht in Telegram met een link naar het
logboek op GitHub.

### Twee rondes per nacht: de hoofdronde en de herkansing

* **De hoofdronde begint om 04:00 UTC.** De Amerikaanse beurs is dan zeven uur
  dicht (in de zomer acht), de cryptodag van gisteren sloot om 00:00 UTC, en de
  beurs gaat pas om 14:30 UTC (zomer: 13:30) weer open. GitHub start geplande
  taken vaak een uur later; dat geeft niet.
* **De herkansing begint om 08:00 UTC.** Heeft de hoofdronde alles gedaan, dan
  stopt de herkansing meteen: geen koersen, geen AI, geen bericht, geen nieuw
  dashboard, en er wordt niets bewaard. Kon de hoofdronde niet handelen (de koersen waren er nog niet), of
  is hij mislukt of nooit gestart, dan doet de herkansing de hele ronde alsnog en
  krijg je zijn bericht, met de vermelding dat het de herkansing is.
* **De AI ziet in de herkansing niet meer nieuws dan anders:** de grens ligt vast
  op 04:00 UTC.
* Een ronde die je zelf start (Run workflow) is altijd een gewone, volledige ronde.

Waarom: tot 16 november 2026 draaide de ronde om 00:30 UTC. Op 17 november had de
koersbron (Yahoo, via yfinance) om 01:42 UTC, bijna vijf uur na het sluiten van de
beurs, nog geen enkele koers van die dag. De bot handelde toen terecht niet, maar
zo'n nacht kost in de echte meting een dag van de AI.

**Het koerslog.** Elke ronde legt vast hoe laat hij de koersen ophaalde, welke
beursdag af had moeten zijn, en voor hoeveel van de 38 aandelen en fondsen die dag
er al was (`bot/koerslog.py`, tabel `koerslog`). Wanneer Yahoo een koers
publiceert, is niet te zien; wel of hij er om ongeveer 04:00 en om ongeveer 08:00
UTC was. Het proefweekverslag (`scripts/proefweek_verslag.py`) toont het log. Zo
is na een paar weken te zien of 17 november een incident was of een patroon.

### Vanaf nu lokaal alleen kijken

Zodra de meting op GitHub draait, is de database op GitHub de echte. Lokaal haal
je de laatste stand op en kijk je:

```bash
git pull
```

```bash
.venv\Scripts\python.exe scripts\stand.py --trades
```

`dagelijks.py` weigert dan lokaal te draaien. Anders zou je lokale kopie een
andere meting worden en botst het bij de volgende `git pull`. De backtest heeft
een eigen database (`data/backtest.db`) en kan dus gewoon lokaal.

---

## Het dashboard

Elke nacht, na de ronde, bouwt de bot een dashboard en zet het op GitHub Pages:

**https://jort-kamphuis.github.io/paper-trading-bot/**

De link staat ook onder elk Telegram-bericht. Het werkt op de laptop en op de
telefoon, en het verandert niets aan de portefeuilles: het laat alleen zien wat
er in de databases staat.

* **Overzicht:** de hoofdvraag met de tussenstand, de vier meetmomenten met hun
  grens en uitslag, en het aantal dagen tot het volgende meetmoment; wat de AI
  vandaag deed; de waarde van alle portefeuilles in één grafiek (de meetlatten
  gestippeld, elke lijn aan en uit te zetten); de spelregels; en een scorekaart
  per portefeuille met "hoofdvraag", "verkennend", "kandidaat" of "winnaar".
* **Kansen:** per AI-portefeuille en apart per soort vraag de Brier-score
  (tegenover 0,25) en de kalibratie in vakken van 0,05.
* **Symbolen:** de dagkoersen als kaarsen, met de lijnen die de bot echt
  gebruikt (MA50, MA200, MA5, RSI(2)), de AI-kans per dag, en waar elke
  portefeuille kocht of verkocht, met de reden. Bij elke lijn staat uitleg.
* **Vergaderzaal:** per AI-beslissing wat elke rol zei, met de nieuwskoppen.
* **Weekrapport**, **Kosten**, en bovenaan de keuze tussen de echte meting en de
  proefweek (die telt niet mee).

Het label bij de hoofdvraag blijft tussen de meetmomenten "nog niet te zeggen",
ook als de p-waarde onderweg laag is: wie elke dag kijkt en bij het eerste mooie
getal stopt, maakt de toets waardeloos.

Wat erin staat: alleen resultaten (koersen, standen, trades, beoordelingen,
rapporten, kosten). Nooit sleutels, en niets uit de tabel `instellingen`. Een
test controleert dat. De repository is openbaar, dus het dashboard ook.

Grafieken: [TradingView Lightweight Charts™](https://www.tradingview.com/),
Copyright (c) 2025 TradingView, Inc., onder de Apache License 2.0.

Zelf bouwen (lokaal, op een kopie):

```bash
.venv\Scripts\python.exe scripts\exporteer_dashboard.py --uit _site
```

---

## De proefweek (tot en met 23 november 2026)

Tot de echte meting begint, draait de bot een **proefweek**: alles wordt getest,
niets telt mee.

* **Instellingen:** `config.proefweek.yaml`, bovenop `config.yaml`. Die laatste
  verandert niet. Na de proefweek geldt vanzelf weer alleen `config.yaml`.
* **Eigen database:** `data/proefweek.db`. De echte database blijft onaangeroerd.
* **Elk Telegram-bericht** begint met `[PROEFWEEK, telt niet mee]`.
* **Vier AI-portefeuilles op de 30 symbolen van de AI-lijst** (tot en met 15
  november op alle 46), met precies de code van de echte meting:
  * `proef_ai_opus`: alles op Opus 5.5. Eerst alleen tot en met 19 november
    gepland; sinds er op 17 november nieuw gratis tegoed kwam, draait hij tot het
    eind van de proefweek mee. In de echte meting zit hij niet (besluit van 18
    november, zie "De hoofdvraag");
  * `proef_ai_mix`, `proef_ai_haiku` en `proef_ai_enkel`: dezelfde opzet als
    `ai_analist`, `ai_controle_haiku` en `ai_enkel` in de echte meting. Zo meet
    je vooraf wat die kosten.
* **Vier afgeleide portefeuilles** zonder API-kosten: `proef_ai_rangorde`,
  `proef_ai_rangorde_omgekeerd` (allebei op de kansen van `proef_ai_mix`) en
  `proef_ai_consensus` (mix, enkel en Haiku), zoals in de echte meting, plus
  `proef_ai_opus_rangorde` (op de kansen van `proef_ai_opus`, alleen in de proefweek).
* **Budget:** $90 voor de proefweek.
* **De akkoordroute als test:** zondag het weekrapport (met een testvoorstel als
  Claude niets voorstelt), woensdag 18 november een extra rapport waarin de
  proef wordt beoordeeld. Dan krijg je `/akkoord` of `/afwijzen` te zien. Een
  akkoord wordt helemaal verwerkt en gemarkeerd als proefweek.
* **19 november:** een herinnering in Telegram over de credits. Het eerdere plan
  (voor 20 november kopen) is achterhaald door het nieuwe gratis tegoed. De
  herinnering zegt nu: kopen is pas nodig voor 20 december,
  en alleen als het gratis tegoed dan niet is teruggekomen. De bot rekent erbij
  uit wat de meting kost: de gemeten kosten per symbool per dag van de
  proefnachten, maal de AI-lijst (30), maal de 252 beursdagen van de meting, plus
  de weekrapporten, ook per kwartaal en met 20% marge. Het proefweekverslag laat
  het ook zien voor 15, 30 en 46 symbolen.

Bekijken:

```bash
.venv\Scripts\python.exe scripts\stand.py --trades
```

```bash
.venv\Scripts\python.exe scripts\proefweek_verslag.py
```

Het verslag laat per AI-portefeuille zien welke kansen de AI gaf, hoe vaak die
de koopdrempels haalden, en wat een symbool per dag kost, met een maandschatting
voor 15, 30 en 46 symbolen. De lijst voor de echte meting is op 15 november
vastgelegd op 30 symbolen (zie "Wat er gevolgd wordt").

**Op 24 november schakelt de bot vanzelf om.** De ronde van 04:00 UTC die nacht
verwerkt maandag 23 november: die dag begint de echte meting (alle
portefeuilles tegelijk, met de correctie van $0,23), met de normale
instellingen, en dat meldt hij in Telegram. Wil je het eerder, dan doet dit ene
commando het (op GitHub, niet op je laptop):

```bash
.venv\Scripts\python.exe scripts\omschakelen.py
```

---

## Het weekrapport en de challenger

### Het weekrapport

Elke zondagnacht (in de ronde van 04:00 UTC) krijg je in Telegram het weekrapport.
Per strategie:

* het rendement, totaal en deze week;
* hoeveel trades er waren en welk deel winst gaf;
* de grootste daling en de Sharpe ratio;
* hoeveel van het geld gemiddeld belegd was;
* de vergelijking met de meetlatten, met een p-waarde: is het verschil al
  betekenisvol, of kan het nog geluk zijn;
* hoeveel trades er nog nodig zijn voor een harde uitspraak.

Daaronder schrijft Claude **drie conclusies** in gewone taal, op basis van alleen
die cijfers, en **hooguit één voorstel**. In de eerste weken is "het is nog te
vroeg" vaak het eerlijke antwoord, en geen voorstel ook.

Mislukt de ronde op zondag, dan komt het rapport de eerstvolgende nacht. Er wordt
nooit twee keer een rapport over dezelfde dag gemaakt (of betaald). Wil je er
een met de hand: start de workflow en kies bij **weekrapport** voor `ja`.

### De challenger

Een regel van de meting: **een lopende portefeuille wordt nooit aangepast.** Een
verbetering komt er daarom altijd als nieuwe portefeuille bij.

1. **Het voorstel.** Het mag alleen **één getal in de instellingen van één
   regelstrategie** veranderen, binnen vaste grenzen (`config.yaml`, onder
   `challenger.toegestaan`). Iets anders gooit de bot weg, en hij zegt waarom.
2. **Eerst de backtest.** Kiezen op de eerdere jaren, controleren op het laatste
   jaar: het voorstel moet het in **beide** periodes beter doen dan de huidige
   instelling. Anders start het niet.
3. **Een eerlijk paar.** Twee nieuwe portefeuilles van $1.000, op dezelfde dag:
   `..._A1` met de huidige instellingen, `..._B1` met de voorgestelde. Verder
   zijn ze gelijk.
4. **Na 8 weken** (ongeveer 40 beursdagen) vergelijkt de bot A en B over dezelfde
   dagen, met dezelfde toets als de hoofdvraag. Zijn er nog te weinig beursdagen
   voor die toets (bijvoorbeeld door feestdagen), dan loopt de proef door. Alleen als B
   **betekenisvol** beter is (hoger rendement en een p-waarde van 0,05 of lager,
   met dezelfde toets als de hoofdvraag), krijg je de vraag:

```
/akkoord 1
```

of

```
/afwijzen 1
```

   Anders stopt de proef vanzelf.
5. **Na `/akkoord`** gaat B verder als **eigen, vaste portefeuille**. Het
   origineel en `config.yaml` blijven ongewijzigd; A stopt (dat was een kopie
   van het origineel). Het staat in de tabel `wijzigingen` met de datum, en je
   krijgt een bevestiging. Zonder antwoord verandert er niets en loopt de proef
   door.

**Eerlijk over die 8 weken:** dat is statistisch nog steeds weinig. Daarom de backtest
vooraf en de eis van een betekenisvol verschil.

Hooguit één proef tegelijk. De bot reageert alleen op berichten uit jouw eigen
chat, en alleen op precies deze twee opdrachten. Telegram bewaart berichten aan
een bot ongeveer een dag; antwoord je en mist de bot de nacht erna, stuur het dan
gerust opnieuw.

**Hoe de bot je antwoord leest (aangepast op 26 november 2026).** De nachtronde
vraagt Telegram om alles wat nog niet is afgevinkt, verwerkt dat, en vinkt het
daarna pas af. Eerder vroeg de bot om berichten "vanaf mijn opgeslagen teller".
Dat kon misgaan: na een week zonder berichten geeft Telegram het volgende bericht
een willekeurig nummer, en is dat lager dan de teller, dan verdwijnt het bericht
ongezien. In de proefweek is `/akkoord 1` nooit aangekomen; of dit de oorzaak
was, is niet vastgesteld. Lukt het afvinken een keer niet, dan onthoudt de bot
welke berichten al verwerkt zijn, zodat een akkoord nooit twee keer wordt
uitgevoerd. In het logboek van de ronde staat hoeveel berichten er zijn opgehaald
(alleen aantallen).

---

## Beginnen

Je hebt Python nodig (versie 3.11 of hoger) en verder niets.

**1. De omgeving klaarzetten** (eenmalig, is al gedaan op deze computer):

```bash
python -m venv .venv
```

```bash
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**2. Koersen ophalen.** Dit haalt 3 jaar geschiedenis op voor alle 46 symbolen:

```bash
.venv\Scripts\python.exe scripts\vernieuw_data.py --jaren 3
```

**3. De dagelijkse ronde draaien.** De eerste keer begint hiermee de meting:
elke portefeuille krijgt $1.000 nep-geld.

```bash
.venv\Scripts\python.exe scripts\dagelijks.py
```

**4. Kijken hoe het ervoor staat:**

```bash
.venv\Scripts\python.exe scripts\stand.py --trades
```

**5. De backtest draaien** (mag, maar is geen bewijs; zie verderop). De eerste
keer haalt hij zijn eigen koersen op; met `--vernieuw` doet hij dat opnieuw:

```bash
.venv\Scripts\python.exe scripts\backtest.py
```

**6. De tests draaien** (doe dit na elke wijziging):

```bash
.venv\Scripts\python.exe -m pytest tests -q
```

### De dagelijkse ronde

`scripts/dagelijks.py` is het script dat elke nacht vanzelf draait. Het haalt de
nieuwste koersen op, verwerkt dividend en splitsingen, voert de orders van
gisteren uit, laat elke strategie beslissen en legt de stand vast. Je kunt het
zonder zorgen opnieuw draaien:

* **Twee keer op dezelfde dag?** Een dag die al verwerkt is, wordt
  overgeslagen. Er komen nooit dubbele trades.
* **Een paar dagen niets gedraaid?** Die dagen worden vanzelf ingehaald, in de
  goede volgorde.
* **Halverwege een storing?** Alles van één dag gaat in één keer de database in.
  Gaat het mis, dan wordt die hele dag teruggedraaid en blijft er niets half
  staan.

Opnieuw beginnen kan met `scripts\herstart_meting.py`. Dat wist alle
portefeuilles en trades, dus je bent je meting kwijt. Het vraagt eerst om
bevestiging.

---

## Hoe het werkt, in gewone taal

Alles rekent in **dollars**: de aandelen, ETF's en crypto noteren in dollars
(crypto in USDT, dat we als dollar tellen). Zo meet je de strategie, en niet de
koers van de euro. In Telegram staat het bedrag in euro's er ter informatie
achter.

Elke strategie heeft een eigen portefeuille van **$1.000 nep-geld**:

* **elke aankoop krijgt 10% van de waarde van de portefeuille** (gerekend tegen
  de slotkoersen van de beslisdag), dus hooguit **10 posities** tegelijk;
* een aankoop die nog moet worden uitgevoerd, telt al als bezette plek;
* **dividend** gaat naar de kas en telt mee in het resultaat;
* na een **splitsing** wordt het aantal stukken aangepast, zodat de waarde
  gelijk blijft.

De dagindeling is altijd dezelfde:

1. De strategie kijkt naar de koersen **tot en met vandaag** en besluit wat hij
   wil kopen of verkopen. Dat gebeurt alleen op dagen dat de Amerikaanse beurs
   open was. In het weekend handelt alleen crypto; wie dan een ranglijst maakt,
   geeft crypto een voorsprong die niets met de strategie te maken heeft.
2. De order wordt uitgevoerd op de **openingskoers van de eerstvolgende
   handelsdag** van dat symbool, met 0,05% slippage en 0,1% kosten.
3. Aan het eind van de dag wordt de waarde van de portefeuille vastgelegd.

Stap 1 en 2 staan met opzet uit elkaar. Zo kan geen enkele strategie een koers
gebruiken die hij op het moment van beslissen nog niet kon weten. Dat heet
"look-ahead" en het is de meest voorkomende manier waarop een backtest zichzelf
voor de gek houdt. `tests/test_geen_vooruitkijken.py` controleert het.

### De strategieën

Gangbare instellingen uit de literatuur, **niet** afgesteld op de backtest.

| Naam | De gedachte erachter |
|---|---|
| **Momentum** | Koop de 10 symbolen met het beste rendement over 90 kalenderdagen, gedeeld door hoe wild ze bewegen (anders wint vanzelf crypto). Verkoop zodra een naam uit de top 20 valt. |
| **Mean reversion** | De variant van Larry Connors: koop een korte, felle dip (RSI over 2 dagen onder 10), maar alleen boven het 200-daags gemiddelde. Verkoop zodra de koers boven het 5-daags gemiddelde sluit, of na 14 kalenderdagen. Hooguit 2 cryptoposities. |
| **Trend volgend** | Zolang het 50-daags gemiddelde boven het 200-daags ligt, erin; zakt het eronder, eruit. Bij te weinig plek gaan de sterkste trends voor. |
| **Meetlat SPY** | Koop op dag 1 voor het hele bedrag SPY en doe daarna niets meer. |
| **Meetlat BTC** | Hetzelfde met bitcoin. |
| **Meetlat gelijk verdeeld** | `gelijk_alle`: op dag 1 het bedrag gelijk verdeeld over alle symbolen, daarna niets meer. Volgt de AI een kleinere lijst, dan ook `gelijk_ai` over die lijst. Per soort: `gelijk_aandelen` (aandelen plus ETF's) en `gelijk_crypto`, over de symbolen waaruit de AI kiest. |

De meetlatten hebben geen grens van 10 posities en geen 10%-regel: die zetten
alles in een keer in.

### Wat er gevolgd wordt

De regelstrategieën volgen **46 symbolen**: 30 grote aandelen, 8 indexfondsen
(ETF's) en 8 cryptoparen. Die lange lijst is er met een reden: hoe meer trades,
hoe sneller je kunt zien of een resultaat echt is of toeval.

De AI volgt **30 van die 46** (`ai_watchlist` in `config.yaml`). De lijst ligt
vast voor de start en verandert tijdens de meting niet. Hij is gekozen op
spreiding, niet op wat het in de proefweek goed deed:

| Groep | Symbolen |
|---|---|
| Technologie en chips (5) | AAPL, MSFT, NVDA, ASML, TSM |
| Internet en media (3) | GOOGL, META, NFLX |
| Winkels en auto's (3) | AMZN, TSLA, HD |
| Dagelijkse boodschappen (3) | WMT, KO, PG |
| Banken en betalen (2) | JPM, V |
| Gezondheid (3) | UNH, JNJ, NVO |
| Energie (1) | XOM |
| Indexfondsen (6) | SPY (grote Amerikaanse bedrijven), IWM (kleine), VEA (ontwikkelde landen buiten de VS), EEM (opkomende landen), GLD (goud), XLE (energie) |
| Crypto (4) | BTC/USDT, ETH/USDT, SOL/USDT, XRP/USDT |

* **20 aandelen** uit alle sectoren van de lange lijst, waarvan drie niet-Amerikaans
  (ASML, TSM, NVO). Afgevallen zijn tien aandelen uit sectoren die al goed
  vertegenwoordigd zijn: AVGO, AMD, ORCL, CRM, SAP, SHOP, MA, BAC, COST en PEP.
* **6 indexfondsen** die elk iets anders volgen. QQQ en XLF vallen af: die
  overlappen sterk met de technologie- en bankaandelen die al op de lijst staan.
* **4 cryptomunten.** De AI mag hooguit 2 cryptoposities hebben en cryptomunten
  bewegen sterk samen, dus meer munten voegt weinig toe. BTC en ETH, plus SOL en
  XRP; dat het die twee zijn en niet BNB, ADA, DOGE of LTC is een keuze vooraf,
  niet op resultaten.

De drie regelstrategieën draaien ook op de AI-lijst (`momentum_ai`, enzovoort),
zodat je de AI kunt vergelijken met regels op dezelfde symbolen. `gelijk_ai`
(deze 30, gelijk verdeeld, kopen en vasthouden) is de meetlat van de AI.

Alles staat in `config.yaml`.

### Alleen afgesloten dagen

De bot gebruikt alleen koersen van dagen die echt afgelopen zijn. Een aandelendag
is af om 17:00 in New York (een uur na sluiting), een cryptodag om middernacht
UTC. Een dag die nog bezig is, heeft als "slotkoers" gewoon de koers van dat
moment; daarop beslissen zou betekenen dat je op een halve dag handelt. Zo'n dag
wordt niet opgehaald, en als hij er toch staat, wordt hij weggehaald.

---

## De extra portefeuilles (vanaf 30 november 2026)

Naast de meting van de hoofdvraag lopen er regels en meetlatten uit de
literatuur mee. Ze zijn allemaal **verkennend** en vallen onder de spelregels
hierboven. Ze beginnen samen: de beslisdag is maandag 30 november 2026 (de
laatste beursdag van de maand), de eerste trades zijn op 1 december. Dat ze een
week later beginnen dan de rest kost de maandregels niets: die beslissen toch
alleen op de laatste beursdag van de maand.

De instellingen zijn de standaard uit de bron en zijn niet afgesteld op een
backtest. Alles staat in `config.yaml` onder `extra`; de code in
`bot/strategieen/extra.py`.

### De regels

| Portefeuille | Regel | Bron | Vergeleken met |
|---|---|---|---|
| `trend_10mnd_spy` | Laatste beursdag van de maand: staat SPY boven het gemiddelde van de laatste 10 maandslotkoersen, dan 100% SPY; anders kas | Faber 2007 | `benchmark_spy`, ruw |
| `trend_5_klassen` | Dezelfde regel, apart voor vijf klassen van elk 20%: Amerikaanse aandelen (SPY), buitenlandse aandelen (VEA), obligaties (IEF), vastgoed (VNQ), grondstoffen (DBC) | Faber 2007 | `vijf_klassen_vast`, ruw |
| `crypto_trend` | Laatste beursdag van de week: BTC en ETH elk 50%, vasthouden als het rendement over de afgelopen 7 dagen positief was, anders kas | naar Liu en Tsyvinski 2021 | `btc_eth_vast`, ruw |
| `momentum_12_1` | Laatste beursdag van de maand: de 10 van de 30 aandelen met het hoogste rendement van 12 maanden geleden tot 1 maand geleden; 10% per positie | Fama en French (naar Jegadeesh en Titman 1993) | `aandelen_vast`, even belegd |
| `lage_schommeling` | Laatste beursdag van de maand: de 10 van de 30 aandelen met de laagste schommeling over de afgelopen 3 jaar; 10% per positie | Blitz en van Vliet 2007 | `aandelen_vast`, even belegd |
| `ai_plus_regels` | Op de 30 symbolen van de AI: de helft van de score is de plek in de AI-rangorde, een kwart de plek op momentum (12 tot 1 maand), een kwart de plek op lage schommeling (3 jaar). Altijd de beste 10, hooguit 2 crypto, wisselen na 14 dagen | eigen combinatie | `gelijk_ai`, even belegd |

Waar de bot afwijkt van de bron, of zelf iets heeft ingevuld:

* **`crypto_trend` is onze eigen vertaling.** De bron beschrijft dat een goede week
  bij crypto vaak wordt gevolgd door goede weken (1 tot 4 weken). Een kant-en-klare
  handelsregel staat er niet in. Dat het venster 7 dagen is, de drempel nul en het
  ritme wekelijks, hebben wij gekozen.
* **De top 10 van 30.** De bronnen voor momentum en lage schommeling nemen het
  beste deel van alle aandelen (de beste 30%, of het laagste tiende). Hier is het
  de beste 10 van 30 grote aandelen. Op zo'n kleine lijst is het effect naar
  verwachting zwakker.
* **Koersen zonder dividend.** De signalen (gemiddelde, rendement, schommeling)
  rekenen met slotkoersen. Het dividend zelf komt wel gewoon in de kas.
* **Fondsen in plaats van indexen.** Faber rekent met indexen; de bot met fondsen
  die ze volgen. VEA volgt ontwikkelde landen buiten de VS, IEF Amerikaanse
  staatsobligaties van 7 tot 10 jaar, DBC een brede grondstoffenindex.
* **Niet opnieuw wegen.** `trend_5_klassen` koopt een klasse voor 20% van de waarde
  op dat moment en verschuift daarna niet meer.

**Ruw of even belegd.** De andere portefeuilles worden met hun meetlat vergeleken
terwijl die meetlat elke dag even veel belegd is (zie de hoofdvraag). Voor de drie
trendregels klopt dat niet: die kiezen juist WANNEER ze belegd zijn. "Even belegd"
streept precies dat weg, en dan is het verschil altijd nul. Zij worden daarom ruw
vergeleken met kopen en vasthouden van hetzelfde.

### De meetlatten

Een keer kopen en vasthouden, zonder herwegen (de nep-broker verkoopt alleen hele
posities, en in 12 maanden schuift een verdeling weinig).

| Meetlat | Wat | Waarom |
|---|---|---|
| `kas_staatspapier` | 100% BIL, Amerikaans staatspapier van 1 tot 3 maanden | Wat kas echt oplevert. In de portefeuilles levert kas 0% op; dit is de eerlijke ondergrens |
| `zestig_veertig` | 60% SPY, 40% AGG (Amerikaanse obligaties, breed) | De gangbare standaardportefeuille |
| `fonds_momentum`, `fonds_lage_schommeling`, `fonds_kwaliteit`, `fonds_waarde` | 100% in MTUM, USMV, QUAL of VLUE | Wat iedereen kant-en-klaar kan kopen. Verslaan onze regels dit niet, dan is zelf bouwen zinloos |
| `vijf_klassen_vast`, `btc_eth_vast`, `aandelen_vast` | De vijf klassen elk 20%; BTC en ETH elk 50%; de 30 aandelen gelijk verdeeld | De kopen-en-vasthouden-tegenhanger van elke regel hierboven |

Meetlatten tellen niet mee in het aantal van de spelregels. Met de vijf regels,
`ai_plus_regels` en `ai_rangorde_gemiddeld` erbij zijn er 18 verkennende
portefeuilles; de grens voor een winnaar is dan 0,05 gedeeld door 18 (tot 30
november: 11).

### Een eigen lijst die de rest niet raakt

De negen fondsen die alleen hier worden gebruikt (BIL, AGG, IEF, VNQ, DBC, MTUM,
USMV, QUAL, VLUE) staan in een aparte lijst (`extra.symbolen`). Ze horen niet bij
de 46 symbolen: de regelstrategieën, de meetlatten, de AI en de koerscontrole
zien ze niet.

* `tests/test_extra.py` bewijst dat de bestaande portefeuilles met en zonder deze
  lijst precies dezelfde orders, trades en waarden geven.
* Ontbreekt de koers van een extra fonds, dan wacht alleen de portefeuille die dat
  fonds nodig heeft; de volgende ronde haalt hij het in. De rest handelt gewoon.
  (Ontbreekt een koers uit de gewone lijst, dan handelt niemand: dat blijft zo.)
* Wachten duurt niet eeuwig: loopt een fonds 3 beursdagen achter, dan gaat de
  portefeuille verder en wordt de positie gesloten tegen de laatste slotkoers,
  dezelfde regel als voor een verdwenen aandeel.
* De extra portefeuilles staan in de proefweek uit.
* In het weekrapport krijgen ze een regel elk: naam, rendement en het verschil met
  hun eigen meetlat. De details staan op het dashboard.

### De willekeurige controle

Geen portefeuilles, maar een berekening achteraf (`bot/willekeurig.py`). Bij elk
meetmoment laat de bot 1.000 gelote portefeuilles de periode doorlopen met precies
de regels van `ai_rangorde` (10 symbolen van de AI-lijst, hooguit 2 crypto,
wisselen na 14 dagen, dezelfde kosten), alleen met een gelote rangorde. De uitkomst
zegt welk deel van die portefeuilles het slechter deed dan `ai_rangorde`, en gaat
mee in het Telegram-bericht.

Een gelote rangorde verandert elke nacht helemaal, die van de AI niet. De gelote
portefeuilles wisselen daardoor vaker en betalen meer kosten. Daarom staat de
uitkomst er twee keer: met en zonder kosten voor de gelote portefeuilles. Het
eerlijke getal ligt daartussen. Verkennend; de toets van de hoofdvraag blijft de
vergelijking met `gelijk_ai`.

Zelf uitrekenen kan ook, op een kopie met koersen: zie
`scripts/willekeurige_controle.py`.

### Wat bewust niet is gebouwd

Uit het voorstel met 17 regelportefeuilles zijn er 6 geschrapt: een tweede
trendregel op de 8 indexfondsen (zelfde idee als `trend_5_klassen`), dual momentum
(alleen bronnen uit de tweede hand), de hoogste koers van 52 weken (op 30 grote
aandelen bijna hetzelfde als momentum), wegen op schommeling en een schommeldoel
voor SPY (de bron werkt met hefboom; zonder hefboom is het een andere strategie),
en de maandwissel (de handelskosten kunnen het effect opeten).

### Bronnen

Van deze bronnen zijn samenvattingen en de pagina's hieronder gelezen, niet de
volledige artikelen.

* Faber, "A Quantitative Approach to Tactical Asset Allocation" (2007):
  https://papers.ssrn.com/abstract=962461
* Fama en French, de momentumfactor op basis van het rendement van maand 2 tot
  en met 12 terug:
  https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/Data_Library/det_mom_factor.html
* Blitz en van Vliet, "The Volatility Effect: Lower Risk without Lower Return"
  (2007): https://papers.ssrn.com/abstract=980865
* Liu en Tsyvinski, "Risks and Returns of Cryptocurrency" (2021):
  https://www.nber.org/system/files/working_papers/w24877/w24877.pdf

---

## De AI-analist

### Wat de AI doet, en wat niet

De AI **beslist niets**. Hij geeft per symbool, elke beursdag:

* een **kans** (0 tot 1) dat het symbool het de komende 14 kalenderdagen beter
  doet dan zijn referentie (SPY voor aandelen en ETF's, BTC voor crypto), na
  ongeveer 0,3% kosten. Voor SPY en BTC zelf is de referentie **kas**: de kans
  dat ze meer stijgen dan die kosten;
* een **verwacht extra rendement** in procenten tegenover die referentie (bij
  kas: het verwachte rendement zelf).

De vraag staat in elk bericht aan het model uitgeschreven. De beslisregel
hieronder is voor beide soorten vraag dezelfde.

Wat er gekocht en verkocht wordt, beslist de **code**, met regels die voor de
start vastliggen (`config.yaml`, onder `ai.beslisregel`):

* **Kopen** bij een kans van 0,55 of meer **en** een verwacht extra rendement
  van 0,5% of meer. Eerst worden alle symbolen beoordeeld, daarna gaan de hoogste
  kansen voor. Zo wint niet het symbool dat toevallig vooraan in de lijst staat.
  Bij een gelijke kans telt de verwachting gedeeld door de dagschommeling, anders
  wint altijd het beweeglijkste symbool.
* **Hooguit 2 cryptoposities** tegelijk, net als bij mean reversion.
* **Verkopen** als de kans **onder de basiskans van dat symbool** zakt: 0,46 voor
  een aandeel of ETF, 0,38 voor een altcoin, 0,53 voor SPY en 0,45 voor bitcoin.
  Precies op de basiskans is vasthouden. De basiskans is wat de AI hoort te zeggen
  als hij niets bijzonders ziet, dus "geen mening" betekent vasthouden en niet
  verkopen. (Met een vaste grens van 0,50 zou elk aandeel eruit gaan zodra de AI
  geen mening meer had, telkens voor 0,3% kosten.)
* **Ook verkopen** na 14 kalenderdagen, tenzij het symbool dan opnieuw aan de
  koopregel voldoet (dan begint de houdtijd opnieuw).
* **Niet kopen** in een nacht waarin niet alles beoordeeld kon worden (budget op,
  fouten, of een antwoord dat ook na één herkansing onbruikbaar bleef): dan zou de
  keuze scheef zijn.

Waarom zo? In de eerste proefronde koos de oude opzet, waarin de AI zelf
KOOP/VERKOOP/NIETS zei, alle 144 keer "niets". Zo meet je niets. Nu wordt elke
kans bewaard, ook als er niets gebeurt, en scoort de bot hem na 14 dagen
(`bot/ai/kalibratie.py`, vanaf de opening waarop hij zou kopen). Het weekrapport en het
proefweekverslag laten de uitkomst zien, per AI-portefeuille en per soort vraag.

**Wat de AI als anker krijgt.** In elke vraag staat de periode precies (van de
opening na de beslisdag tot het slot 14 dagen later) en de **basiskans**: hoe vaak
het antwoord de afgelopen twee jaar "ja" was. Dat is niet 0,5. Gemeten met de
scoorfunctie van de bot zelf: een aandeel of ETF verslaat SPY na kosten in 46% van
de gevallen, een altcoin verslaat bitcoin in 38%, SPY stijgt meer dan de kosten in
53%, bitcoin in 45% (`config.yaml`, `ai.basiskansen`). Weet de AI niets
bijzonders, dan hoort hij die basiskans te geven.

### Wie wat doet

De kengetallen rekent de **code** zelf uit, uit de koersen tot en met de
beslisdag: rendement over 7, 28, 90 en 180 kalenderdagen (ook tegenover de
referentie), schommeling, afstand tot het jaarhoogste, de koers tegenover het
200-daags gemiddelde, RSI, volume, de stand van de markt, en de datum van de
volgende kwartaalcijfers. Daar zit geen model tussen dat cijfers verkeerd kan
lezen.

| Rol | Doet | Model |
|---|---|---|
| Nieuwsanalist | leest de koppen en zoekt vooral naar risico's en gebeurtenissen | Claude Haiku 5.5 |
| Bull | het sterkste eerlijke argument voor | Claude Sonnet 5.5 |
| Bear | het sterkste eerlijke argument ertegen | Claude Sonnet 5.5 |
| Risk manager (in de prompt: de voorspeller) | weegt alles en geeft de kans en het verwachte extra rendement | Claude Sonnet 5.5 |

Bull, bear en risk manager zien ook zelf de nieuwskoppen, niet alleen de
samenvatting. Alles wordt bewaard in de tabel `ai_besluiten`: de kengetallen,
wat elke rol zei, en **welke nieuwskoppen de AI zag, met hun publicatietijd**.

### Acht AI-portefeuilles

Drie vragen de AI elke nacht om kansen (en kosten dus API-geld):

* **`ai_analist`**: zoals hierboven. Levert de kansen voor de hoofdvraag, en
  handelt zelf volgens de beslisregel (kopen vanaf 0,55). Verkennend.
* **`ai_controle_haiku`**: precies hetzelfde, maar alles op het goedkoopste
  model. Is het duurdere model zijn geld waard?
* **`ai_enkel`**: een enkele aanroep (Sonnet) die alles zelf afweegt, zonder
  debat. Voegt het debat iets toe?

Een portefeuille op Opus 5.5 (`ai_opus`) zit er niet bij: in de proefweek gaf
Opus bijna dezelfde kansen als de mix, tegen ongeveer $0,065 per symbool per dag
in plaats van $0,025. Opus wordt apart getest, buiten de meting.

Vijf zijn **afgeleid**: ze handelen op de kansen die er die nacht al zijn en
roepen de API niet aan (`bot/ai/afgeleid.py`). Voor alle vijf: 10% per positie,
hooguit 10 posities, hooguit 2 crypto, en wisselen alleen na de houdtijd van 14
kalenderdagen.

* **`ai_rangorde`**: de portefeuille van de hoofdvraag. Altijd belegd in de 10
  symbolen met de grootste voorsprong (kans van `ai_analist` min de basiskans van
  het symbool), ook bij een voorsprong van nul of negatief. Na de houdtijd blijft
  een positie als hij nog bij de beste 10 hoort; anders gaat hij eruit en komt de
  hoogste op de lijst die er nog niet in zit ervoor in de plaats.
* **`ai_rangorde_omgekeerd`**: de controle. Precies het spiegelbeeld: de 10 met de
  kleinste voorsprong. Als de rangorde iets betekent, hoort deze het slechter te
  doen dan `ai_rangorde`.
* **`ai_consensus`**: koopt alleen wat `ai_analist`, `ai_enkel` en
  `ai_controle_haiku` alle drie boven de basiskans zetten (precies op de
  basiskans telt niet). Niet altijd belegd.
* **`ai_plus_regels`** (vanaf 30 november): de AI-rangorde en twee regels samen,
  even zwaar. Zie "De extra portefeuilles".
* **`ai_rangorde_gemiddeld`** (vanaf 30 november, eerste trades op 1 december):
  dezelfde regels als `ai_rangorde`, maar op het gemiddelde van de kansen van
  `ai_analist`, `ai_enkel` en `ai_controle_haiku`. Toegevoegd op 20 november 2026,
  nadat een experiment liet zien dat de top 10 van een enkele bron sterk wisselt
  bij precies dezelfde invoer: van vijf herhalingen op 16 november zaten maar 3
  symbolen elke keer in de top 10. Een gemiddelde over drie antwoorden hoort
  rustiger te zijn. Verkennend, en gratis: de drie bronnen draaien toch al. De
  hoofdvraag blijft `ai_rangorde` op de kansen van `ai_analist` alleen.

In een nacht waarin een bron niet alle symbolen kon beoordelen, doen de afgeleide
portefeuilles niets: de rangorde zou dan scheef zijn naar wat toevallig wel
beoordeeld is. Wordt een bijportefeuille overgeslagen om het budget, dan wacht
`ai_consensus` tot alle drie de bronnen er weer zijn.

### Regels die de bot zelf afdwingt

Een instructie aan een model is een verzoek. Deze dingen zijn regels in de code:

* De beslisregel hierboven, de 10%-regel en de grens van 10 posities.
* Een kans buiten 0 tot 1, of een antwoord dat afgekapt, geweigerd of
  onleesbaar is, telt niet. De reden komt in het logboek.
* Een geweigerde vraag wordt niet stil naar een ander model doorgestuurd. Dan
  zou je analist midden in de meting ongemerkt iemand anders worden.

### Geen nieuws uit de toekomst

De AI-analist ziet alleen koppen die vóór het moment van uitvoeren zijn
gepubliceerd (crypto: middernacht UTC, aandelen: uiterlijk de opening van de
volgende beursdag). Daarbovenop geldt een **vaste grens: 04:00 UTC** op de dag van
de ronde (`ai.nieuwsgrens_utc` in `config.yaml`). Zo ziet de AI elke nacht even
veel nieuws, ook als GitHub de ronde een uur later start, en ook in de herkansing
van 08:00 UTC. yfinance geeft alleen de nieuwste berichten per symbool en
er is geen nieuwsgeschiedenis. Daarom:

* doet de AI-analist **niet mee in de backtest**;
* beoordeelt hij bij het inhalen van gemiste dagen **alleen de nieuwste dag**.
  Een beoordeling van drie dagen geleden met het nieuws van vandaag zou
  vooruitkijken zijn.

### Kosten

Het budget staat in `config.yaml` op **$35 per maand**, met en zonder gratis
tegoed. Automatisch opwaarderen staat uit: het tegoed
zelf is de noodrem. Is het tegoed op, dan meldt de bot dat in Telegram; in zo'n
nacht doen de afgeleide portefeuilles niets. De afgeleide portefeuilles kosten zelf
niets extra.

**Het gratis tegoed.** Anthropic gaf twee keer 100 dollar gratis tegoed: op 13
november (geldig tot 20 november) en op 17 november (geldig tot 20 december 2026).
Of dat elke maand terugkomt, is niet bekend. De bot kan het saldo niet zelf
opvragen; wat hij weet, staat in `config.yaml` onder `tegoed`, met de hand
overgenomen uit de console.

* Het budget is $35 per maand, of er nu gratis tegoed is of niet. Verloopt het
  laatste bekende tegoed zonder dat er nieuw is ingevoerd, dan verandert er aan de
  meting niets, maar je betaalt vanaf dan zelf. Je krijgt daar een melding van in
  Telegram.
* De regeling van 17 november bestaat nog in de code (`bot/tegoed.py`), voor als er
  later een dure portefeuille bij komt: staat `max_usd_per_maand` hoger dan
  `zonder_gratis_tegoed_usd`, dan geldt het hogere bedrag alleen zolang er gratis
  tegoed is, en een portefeuille met `alleen_met_gratis_tegoed` stopt als het
  tegoed verlopen is. Op dit moment zijn beide bedragen $35 en heeft geen enkele
  portefeuille die instelling.
* Vijf dagen voor het verlopen stuurt de bot een herinnering: kijk in de console
  of er nieuw tegoed is. Zo ja, dan komt er een regel bij in `config.yaml`. Zo
  nee, dan is credits kopen pas dan nodig.
* Het weekrapport laat zien welk tegoed er bekend is, wanneer het verloopt, wat
  de bot sindsdien heeft geboekt en wat er naar schatting over is. Dat is een
  schatting: de bot telt alleen zijn eigen uitgaven in deze database.

Twee weken voor het meetmoment van 23 februari, 23 mei en 23 augustus 2027 stuurt
de bot daarnaast een herinnering om het tegoed voor het volgende kwartaal te
controleren, met het bedrag uit de kosten die dan echt gemeten zijn, plus 20% marge.

Het budget telt per maand, en december heeft de meeste AI-nachten (22). Wordt het
in een maand krap, dan stoppen eerst de bijportefeuilles (`ai_enkel` en het
Haiku-potje): de bot houdt genoeg over om `ai_analist`, die de kansen voor de
hoofdvraag levert, de maand te laten afmaken. Na de einddatum (23 november 2027)
beoordeelt de AI niets meer; de posities lopen dan af na hun houdtijd.

* **Nooit twee keer betalen.** Een beoordeling die al bestaat, wordt niet opnieuw
  gevraagd. Draait het script twee keer op een dag, dan kost de tweede keer niets.
* **Elke aanroep wordt geboekt** in de tabel `ai_kosten`, met de prijzen uit
  `config.yaml`.
* **Alleen op beursdagen.** In het weekend en op feestdagen kost de AI niets.

Wat een dag echt kost:

```bash
.venv\Scripts\python.exe scripts\ai_kosten.py
```

Past het niet binnen het budget, dan stelt het script aanpassingen voor (minder
symbolen, de controleportefeuille of `ai_enkel` uit), met wat elk scheelt. Het
verandert zelf niets. Raakt het budget onverhoopt toch op, dan koopt de AI niets
nieuws meer tot de volgende maand; posities worden na hun houdtijd door de code
verkocht, en de andere strategieën lopen gewoon door.

### De sleutel

Maak een API-key aan in de Anthropic-console en zet hem in `.env`, achter
`ANTHROPIC_API_KEY=`. Dat bestand staat in `.gitignore` en gaat nooit naar
GitHub. Plak de sleutel nergens anders, ook niet in een chat. Zonder sleutel
slaat de dagronde de AI-analist over en draait de rest gewoon.

---

## Eerlijk zijn over wat dit wel en niet zegt

### Een backtest bewijst niets

De backtest kijkt achteruit met regels die we nu hebben gekozen. Dat ziet er
bijna altijd mooier uit dan wat je vooruit haalt. Hij staat hier voor andere
dingen: controleren of de motor goed rekent, zien hoeveel trades een strategie
ongeveer maakt, en de slechtste voorstellen van de challenger tegenhouden.
**De echte test begint op de startdag van de meting.**

### "Betekenisvol" of nog gewoon geluk (verkennend)

Twee manieren, allebei verkennend:

* **Per strategie:** het resultaat in dollars van elke afgeronde trade, met een
  "bootstrap" (10.000 keer opnieuw trekken uit wat er gebeurd is). Dit zegt alleen
  of de trades samen boven nul uitkwamen, niet of de strategie de meetlat versloeg:
  in een stijgende markt haalt ook willekeurig kopen dit vaak.
* **Tegenover een meetlat:** de dagelijkse verschillen in rendement, in
  **blokken van ongeveer 10 beursdagen**, met een t-toets op de blokgemiddelden
  (zie de hoofdvraag). Goede dagen komen vaak achter elkaar; wie
  losse dagen trekt, lijkt zekerder dan hij is.

Daarnaast rekent de bot uit **hoeveel trades er nog nodig zijn** voor een harde
uitspraak. Dat getal valt vaak tegen: als het verschil klein is ten opzichte van
de schommeling, heb je heel veel waarnemingen nodig. Wees daar niet door
ontmoedigd, maar wees er ook niet blind voor.

### De meetlatten

SPY en BTC zetten alles in één symbool. `gelijk_alle` (en `gelijk_ai`) koopt en
houdt vast over dezelfde symbolen waaruit de strategieën en de AI kiezen: wint een
strategie daar niet van, dan voegde het kiezen niets toe.

Maar `gelijk_alle` zit altijd helemaal in de markt, en de strategieën en de AI
niet: zij hebben vaak geld in kas. In een stijgende markt is dat een nadeel dat
niets met hun keuzes te maken heeft, in een dalende markt een voordeel. Daarom
staat elke portefeuille ook tegenover `gelijk_alle` **even belegd**: elke dag
evenveel in de markt als die portefeuille de dag ervoor. Dat verschil meet het
kiezen; de ruwe vergelijking meet het kiezen plus hoeveel kas er stond. De
hoofdvraag gebruikt de even belegde vergelijking.

### Vereenvoudigingen in de nep-broker

* **Fractionele stukken.** De bot koopt voor precies het bedrag dat hij wil, ook
  als dat 0,065 aandeel is. Bij een echte broker kan dat lang niet altijd.
* **USDT telt als dollar.** Die wijkt in de praktijk een fractie af; dat verschil
  negeren we.
* **Dividend zonder belasting.** Dividend gaat bruto naar de kas, op de
  ex-dividenddatum. Er wordt geen dividend- of vermogensbelasting gerekend.
* **Vaste kosten.** 0,1% per trade en 0,05% slippage, voor alles gelijk. Een
  echte broker rekent per product anders.

### Hoe risico wordt gemeten

De Sharpe ratio en de grootste daling worden gerekend op één gemeenschappelijke
kalender: de dagen dat de Amerikaanse beurs open was. Anders zou een portefeuille
met crypto (die altijd handelt) niet eerlijk te vergelijken zijn met een
portefeuille vol aandelen (die in het weekend stilstaat). Cryptobewegingen in het
weekend gaan niet verloren; die zitten in de stap van vrijdag naar maandag.

---

## Waar alles staat

```
paper-trading-bot/
├── config.yaml              alle instellingen en de watchlists
├── config.proefweek.yaml    de instellingen van de proefweek (bovenop config.yaml)
├── .env.example             voorbeeld voor je sleutels (.env gaat nooit in git)
├── requirements.txt
├── .github/workflows/
│   └── dagelijks.yml        de nachtelijke ronde op GitHub
├── data/
│   ├── trading.db           de echte database (in git, bijgewerkt door GitHub)
│   ├── proefweek.db         de proefweek (in git)
│   └── backtest.db          de backtest, met eigen koersen (niet in git)
├── bot/
│   ├── config.py            instellingen inlezen
│   ├── modus.py             proefweek of echte meting
│   ├── omschakelen.py       van de proefweek naar de echte meting
│   ├── database.py          de tabellen
│   ├── markt.py             koershistorie, zonder vooruitkijken
│   ├── indicatoren.py       RSI en gemiddeldes
│   ├── portefeuille.py      de nep-broker
│   ├── motor.py             laat alles dag na dag draaien
│   ├── statistiek.py        rendement, risico en "is dit al iets?"
│   ├── opzet.py             zet alle strategieën klaar
│   ├── overzicht.py         teksten over de stand, ook het Telegram-bericht
│   ├── tekst.py             Nederlandse notatie van getallen en datums
│   ├── telegram.py          berichten naar Telegram, en je antwoorden lezen
│   ├── volledigheid.py      zijn de koersen compleet genoeg om te handelen?
│   ├── koerslog.py          waren de koersen er al toen de ronde ze ophaalde?
│   ├── tegoed.py            het gratis API-tegoed en het budget dat ervan afhangt
│   ├── rapport.py           de cijfers van het weekrapport
│   ├── meting.py            de meetmomenten van de hoofdvraag en de spelregels
│   ├── willekeurig.py       de willekeurige controle (een berekening, geen portefeuilles)
│   ├── weekrapport.py       het hele weekrapport
│   ├── challenger.py        een verbetering eerlijk testen, en je akkoord
│   ├── challenger_toets.py  de backtest die een voorstel eerst moet halen
│   ├── dashboard.py       de export voor het dashboard (alleen resultaten)
│   ├── data/                koersen, wisselkoers, nieuws en kwartaalcijfers
│   ├── strategieen/         de strategieën en de meetlatten (extra.py: de extra portefeuilles)
│   └── ai/                  de AI-analist
│       ├── kenmerken.py     de kengetallen die de code zelf uitrekent
│       ├── rollen.py        de rollen: instructies en antwoordvorm
│       ├── analist.py       de kans per symbool (debat of enkel)
│       ├── beslisregel.py   de code die beslist wat er gekocht en verkocht wordt
│       ├── ronde.py         de dagelijkse ronde van de AI
│       ├── afgeleid.py      rangorde, omgekeerd en consensus (zonder de API)
│       ├── client.py        de verbinding met de Claude-API
│       ├── budget.py        de budgetbewaking
│       ├── kostenprognose.py  past het in een maand?
│       ├── kalibratie.py    klopten de kansen? (Brier-score per soort vraag)
│       └── weekoordeel.py   de drie conclusies en het voorstel
├── site/                    het dashboard: index.html, app.js, style.css
├── scripts/
│   ├── vernieuw_data.py     koersen ophalen
│   ├── dagelijks.py         de dagelijkse ronde
│   ├── stand.py             laat zien hoe het ervoor staat
│   ├── ai_kosten.py         wat de AI echt kost
│   ├── proefweek_verslag.py wat de AI in de proefweek deed
│   ├── willekeurige_controle.py  de willekeurige controle zelf uitrekenen (op een kopie)
│   ├── exporteer_dashboard.py  het dashboard bouwen (door GitHub, elke nacht)
│   ├── omschakelen.py       nu omschakelen naar de echte meting (via GitHub)
│   ├── backtest.py          de backtest
│   ├── herstart_meting.py   opnieuw beginnen (wist alles)
│   ├── telegram_instellen.py  chat-id vinden en testbericht sturen
│   ├── zet_github_secrets.py  sleutels uit .env naar GitHub Secrets
│   ├── slank_maken.py       database klein maken voor git (door GitHub)
│   └── meld_fout.py         foutmelding naar Telegram (door GitHub)
└── tests/                   500 tests
```

### Op de lijst

* **December 2026: de groei van de database.** `data/trading.db` staat in git en
  groeit met elke AI-nacht: naar schatting ongeveer 0,7 MB per nacht bij 30
  symbolen, dus ruim 170 MB in een jaar. GitHub weigert bestanden boven 100 MB.
  Bij een meting van 12 maanden moet dit dus in de eerste maanden opgelost zijn,
  bijvoorbeeld door de lange teksten per beoordeling apart of ingepakt op te
  slaan. Te beslissen en te bouwen in december.
* **December 2026: de willekeurige controle op het dashboard.** De uitkomst staat nu
  alleen in het Telegram-bericht van het meetmoment en in de database. Samen met
  de database-groei oppakken; het eerste meetmoment is pas 23 februari 2027.

### Wanneer begint de meting

De eerste ronde van een meting onthoudt de startdatum. Die wordt gezet op de
laatste dag dat de Amerikaanse beurs open was, en niet zomaar op vandaag. Anders
zou de meting kunnen beginnen op een dag dat alleen crypto handelde, en gingen
de aandelenstrategieën en de meetlat SPY een dag later van start dan de rest. Nu
beginnen ze allemaal tegelijk.

---

## Veiligheid

* **Sleutels staan nooit in de code.** Lokaal in `.env` (die staat in
  `.gitignore`), op GitHub in Secrets.
* **Deze repository is openbaar.** Iedereen kan de code en de nep-resultaten
  zien. Je sleutels zijn niet zichtbaar, want die staan er niet in. Zet er dus
  ook nooit iets persoonlijks in.
* **ccxt wordt zonder sleutels gebruikt**, dus alleen voor publieke koersen.
  Een test controleert dat er alleen leesopdrachten in staan.
* **De bot leest alleen de sleutels voor Claude en Telegram.** Een test valt om
  zodra er ergens een andere sleutel wordt gelezen, bijvoorbeeld een van een
  beurs of broker.
* **De Claude-sleutel gaat niet door de code van de bot.** De officiële
  bibliotheek van Anthropic leest hem zelf uit de omgeving, zodat hij nergens in
  een logregel of foutmelding kan belanden.
* **De AI kost alleen geld op de echte database of de proefweek.** Draai je de
  ronde op een kopie (`--db`), dan slaat de bot de AI over. Anders betaal je voor
  besluiten in een bestand dat je weggooit. Wil je het toch: `--ai-op-kopie`.
* **Opnieuw beginnen wist geen kosten.** `herstart_meting.py` wist de meting,
  maar de AI-kosten van de maand blijven staan, want die zijn echt betaald. Kosten
  die buiten de bot om zijn gemaakt, boek je met `--boek-usd` en `--reden`.
* **Vaste versies.** `requirements.txt` legt de versie van elk pakket vast,
  zodat een update halverwege de meting niet ongemerkt iets verandert.
* **De Telegram-sleutel zit in elk internetadres van Telegram.** Een
  foutmelding van de verbinding noemt dat adres vaak letterlijk, en de
  logboeken van deze openbare repository zijn ook openbaar. De bot haalt de
  sleutel daarom uit elke foutmelding voordat die wordt getoond.
* **Crypto via Kraken**, met OKX en Binance als terugval. Kraken heeft alle 8
  paren en bedient ook de VS, waar de GitHub-servers staan. Welke beurs een koers
  leverde, staat per koers in de kolom `bron`.
