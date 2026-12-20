# Ondertitels voor oma: handleiding voor de familie

Met dit systeem kan oma meelezen wat er aan tafel gezegd wordt. Iedereen die
praat draagt een klein DJI-microfoontje. De laptop zet de spraak om in tekst,
en die tekst verschijnt groot op de tablet bij oma. Alles blijft op de laptop:
er gaat niets naar internet.

## Wat heb je nodig

- De laptop (met de grote NVIDIA-videokaart), met de oplader erin.
- De DJI-ontvanger (het blokje met de USB-stekker) en de zenders (de
  clipjes). Laad ze een paar uur van tevoren op in het oplaaddoosje.
- De tablet van oma, met de oplader erin.
- Wifi waar de laptop en de tablet allebei op zitten.

## Starten (5 minuten)

1. **Zet de zenders aan** en klip ze op: ongeveer een hand onder de kin, op
   de kleding (zie *Microfoon goed opzetten* hieronder). Eén zender per persoon.
2. **Steek de DJI-ontvanger in de laptop.** Leg hem midden op tafel of
   ergens waar alle zenders binnen een paar meter zijn.
3. **Dubbelklik op "Oma ondertitels"** op het bureaublad van de laptop
   (of "Oma ondertitels (kerst)" voor de kerstrand). Er opent een zwart
   venster: **laat dat open**. Sluiten = ondertitels uit.
4. **Wees de eerste 5 seconden even stil.** De laptop meet dan hoe stil het
   is in de kamer.
5. Op de laptop verschijnt een scherm met een **QR-code**. Open op de tablet
   de camera (of Google Lens), richt op de code en tik op de link. Of typ het
   adres dat eronder staat in Chrome op de tablet.
6. **Tik één keer op het scherm van de tablet.** Dan gaat hij op volledig
   scherm. Klaar!

De eerste keer vraagt Windows misschien of het programma op het netwerk mag.
Kies dan **Privénetwerken** en **Toegang toestaan**.

## Microfoon goed opzetten (het grootste verschil, en gratis)

Hoe beter elk microfoontje alleen de eigen stem hoort, hoe minder tekst er bij
de verkeerde naam verschijnt. Dit helpt meer dan welke instelling ook:

- **Op de borst, een hand onder de kin**, midden op de kleding. Niet op de
  schouder, niet op de kraag aan de kant van de buurman.
- **Niet vasthouden en niet aanraken.** Geen sjaal, ketting of haar ertegen:
  dat geruis wordt "spraak".
- **Gain laag** op de DJI-ontvanger. Een lage versterking hoort vooral wie
  vlakbij is; de buurman valt weg. Te zacht is de tekst niet meer goed: kies
  de laagste stand waarbij je eigen stem in het Gespreksscherm nog duidelijk
  uitslaat. Zet *automatische gain* (Adaptive gain) uit.
- **Ruisonderdrukking aan** (noise cancelling), op de lage/basisstand. Dat
  kan op de ontvanger of in de DJI Mimo-app, per zender of voor alle zenders
  tegelijk. Staat standaard uit.
- **Iets uit elkaar zitten** helpt ook: elke 20 cm extra tussen twee zenders
  scheelt merkbaar.

## Stem leren (eenmalig, 10 seconden per persoon)

De laptop kan iedere stem leren herkennen. Daarna verschijnt op een microfoon
alleen tekst die bij die stem past; wat de microfoon van de buurman opvangt,
verdwijnt. Er wordt geen opname bewaard, alleen een rijtje getallen per stem,
en alles blijft op de laptop.

1. Open op de laptop het Gespreksscherm (onder de QR-code: "Naar de bediening
   op deze laptop").
2. Klik op de kaart van een zender op **Stem leren (10 s)**.
3. De persoon met die zender praat gewoon 10 seconden, bijvoorbeeld over wat
   er op tafel staat. De anderen zijn even stil. Het balkje loopt vol.
4. Er staat "**Stem geleerd**". Volgende persoon.

Delen twee mensen een zender (een stel), klik dan daarna op **+ 2e stem** en
laat de tweede persoon ook 10 seconden praten. De laptop onthoudt de stemmen
voor de volgende keer. Andere zender gekregen? Klik op **Opnieuw**.

Aan- of uitzetten: in het Gespreksscherm onder **Instellingen** →
**Stemafdrukken**. Zonder geleerde stem werkt alles gewoon zoals eerst.

## Meer mensen dan zenders: zender delen en de tafelmicrofoon

**Zender delen.** Twee mensen die naast elkaar zitten kunnen één zender delen.
Klip hem dan tussen hen in (bv. aan de stoelleuning of op tafel, tussen de
twee borden). Leer daarna bij die zender **beide stemmen**: *Stem leren* voor
de eerste, *+ 2e stem* voor de tweede. De laptop zet dan per zin de juiste
naam erboven. Geef de zender in het naamvak een naam als "Pa/Ma".

**Tafelmicrofoon (optioneel).** Een extra microfoon midden op tafel hoort
iedereen, ook wie geen zender heeft. Van die microfoon verschijnt alleen wat
géén zender al liet zien, onder de naam **Tafel**. Valt een zender weg (leeg,
uit bereik), dan komt die persoon via de tafel door, en als zijn stem geleerd
is staat de naam erbij, bv. "Opa (tafel)".

- Welke microfoon: liefst een **rondom-microfoon** (omni) of een
  vergader-speakerphone (bv. Jabra Speak of Anker PowerConf). Thuis kan de
  **webcam** midden op tafel ook. Een headset-microfoon (zoals de HyperX
  Cloud) is gericht op één mond en werkt slecht als tafelmicrofoon.
- Starten: maak eenmalig een snelkoppeling met de naam van de microfoon,
  bijvoorbeeld voor de webcam (in PowerShell, in de map van de app):
  `scripts\maak-snelkoppeling.ps1 -Kerst -TafelMic "WebCamera@+10"`
  (`@+10` maakt een zachte microfoon 10 dB luider).
- Zit de tafelmicrofoon er niet in, dan start alles gewoon zonder; op de
  laptop staat dan een melding.

## Wat oma ziet

- Alleen de laatste paar zinnen, heel groot.
- Boven elke zin de **naam** van wie praat, in zijn of haar eigen kleur,
  met een dikke kleurbalk ernaast.
- Grijze schuine woorden zijn nog "aan het luisteren"; ze worden zwart zodra
  de zin af is.
- Begint iemand te praten die een tijd stil was, dan staat bovenaan rustig
  "**[naam] praat nu ook mee**".

### Samenvattingsmodus (minder lezen)

Hoort oma een deel zelf? Zet dan op de laptop bij **Instellingen** het vinkje
**Samenvattingsmodus op de tablet** aan. De tablet toont dan een kortere versie
van elke zin: "eh", "zeg maar", "weet je", "gewoon", aanloopjes als "ja, nou"
en herhaalde woorden gaan weg, en losse "ja", "oké" of "haha" verschijnen niet
meer. "Nee", "niet" en namen blijven altijd staan, dus de betekenis verandert
niet. De keuze blijft bewaard, ook na herstarten. Het laptopscherm toont nog
alles.

## Instellingen op de tablet

**Letters kleiner of groter:** tik rechtsonder op **A−** of **A+**. Die twee
knoppen staan altijd in beeld (ook in de kerstversie) en de tablet onthoudt de
grootte.

Verder staan er bewust geen knoppen in beeld. **Houd de rechterbovenhoek 2 tellen
ingedrukt** (er verschijnt een cirkeltje). Dan kun je:

- **A− / A+**: letters kleiner of groter.
- **Donker / Licht**: donkere achtergrond, fijn als de kamer donker is.
- **Kerst aan/uit**: een rustige dennenrand bovenaan.
- **Wie volgen**: tik op namen om alleen die personen groot te tonen.
  Niemand gekozen = iedereen.
- **Volledig scherm**.

Tik op **Klaar** om het weer te sluiten.

**Tip:** zet op de tablet bij Instellingen → Scherm → "Time-out scherm" op
de langste stand (of "nooit"), zodat het scherm niet vanzelf uitgaat.

## Namen van de microfoons

De laptop onthoudt de namen van de vorige keer. Aanpassen kan op de laptop:
klik onder de QR-code op "Naar de bediening op deze laptop". In dat
Gespreksscherm staat per microfoon een naamvak. Typ de naam; hij wordt
vanzelf bewaard. De tablet neemt het meteen
over. **Zender 1 hoort bij naam 1**, enzovoort. Tip: plak een stickertje met
de naam op elke zender.

## Als er iets misgaat

| Wat zie je | Wat doe je |
|---|---|
| Op de tablet staat "**Even geduld…**" | Even wachten. De laptop herstelt zichzelf (microfoon of spraakherkenning). Duurt het langer dan een minuut: kijk of de DJI-ontvanger nog in de laptop zit. |
| "**Even geduld… de laptop is even niet bereikbaar**" | Zit de tablet nog op hetzelfde wifi? Is het zwarte venster op de laptop nog open? Zo niet: dubbelklik weer op "Oma ondertitels". |
| De tekst van één persoon komt niet | Staat die zender aan en is hij opgeladen? Op de laptop staat bij die microfoon "**Geen signaal**" als de zender uit is of te ver weg. |
| Tekst bij de verkeerde naam | Zenders verwisseld? Ruil de zenders om, of pas de namen aan op de laptop. Hebben mensen van zender geruild, klik dan op die kaarten op **Opnieuw** (stem leren). |
| Dezelfde zin staat twee keer, bij twee namen | De buurman komt door. Zie *Microfoon goed opzetten*, en leer de stemmen (*Stem leren*). |
| Iemands tekst valt soms weg | Klik bij die zender op **Opnieuw** en laat de persoon 10 seconden praten zoals aan tafel (niet fluisteren of roepen). Helpt het niet, zet **Stemafdrukken** uit onder Instellingen. |
| Er komt tekst terwijl niemand praat | Op de laptop in het Gespreksscherm onder **Instellingen** op "Opnieuw kalibreren (3 s)" klikken, terwijl iedereen even stil is. |
| De QR-code werkt niet / de tablet vindt de laptop niet | Sommige netwerken (zoals eduroam of gast-wifi) laten apparaten niet met elkaar praten. Zet dan op je telefoon een **hotspot** aan en verbind laptop én tablet daarmee. Of op de laptop: Instellingen → Netwerk en internet → **Mobiele hotspot** aan, en verbind de tablet daarmee. Start daarna "Oma ondertitels" opnieuw. |
| Alles hangt | Sluit het zwarte venster en dubbelklik weer op "Oma ondertitels". De tablet laadt vanzelf opnieuw. |

## Goed om te weten

- **Eén persoon tegelijk** werkt het best, maar door elkaar praten gaat ook:
  iedere zender heeft zijn eigen kanaal.
- De spraakherkenning is goed, maar niet perfect. Namen en rare woorden gaan
  soms mis. Duidelijk praten richting je eigen microfoontje helpt het meest.
- Eén DJI-ontvanger kan **4 zenders** aan. Met een tweede ontvanger kunnen er
  tot 8 mensen mee; start dan met `oma-ondertitels.ps1 -Receivers 2`.
- Stoppen: sluit het zwarte venster op de laptop. Zet de zenders terug in het
  oplaaddoosje.
