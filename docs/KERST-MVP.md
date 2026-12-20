# Kerst-MVP: oma volgt het kerstdiner

Vastgelegd 20-12-2026. Doel: oma kan bij het kerstdiner (6 sprekers + oma) alles volgen.
Status van wat getest is en wat niet staat bij elk punt.

## 1. Hoeveel microfoons, en heb je een tweede ontvanger nodig?

- De app kan **maximaal 8 kanalen** tegelijk (`MAX_CHANNELS = 8` in `src/live_app.py`).
- Eén DJI Mic 3-ontvanger neemt **maximaal 4 DJI Mic 3-zenders** (DJI FAQ). Andere DJI-zenders (Mic 1/2/Mini) koppelen niet.
- 7 eigen kanalen kan op twee manieren:
  1. 4 DJI op één ontvanger + 3 losse USB-mics (`-ExtraMic`), of
  2. twee DJI-ontvangers (`-Receivers 2`, ca. €317 extra).
- Voor kerst is 7 niet nodig: stellen delen een zender (`gedeelde zenders`, al in de app). 4 kanalen voor 6 mensen werkt.
- **Niet getest:** 4 DJI-zenders tegelijk via USB op Windows (we hebben er 2). Testen zodra ze binnen zijn.

## 2. DJI versus goedkope losse draadloze mics (eerlijk)

Niet gemeten met echte goedkope mics; dit is de technische verwachting.

| | DJI Mic 3 (extra zender) | Goedkope 1-zender-set (bv. Boya BY-V10) |
|---|---|---|
| Prijs | ca. €65–85 tweedehands, ca. €95–108 nieuw | ca. €38 nieuw (MediaMarkt, levering vanaf 22-12) |
| Aansluiting | Alle 4 via één USB-kabel | Elke set een eigen USB-C-ontvanger (poort/hub per mic) |
| Overspraakfilter | Volledig: alle kanalen delen één klok, golfvormcheck werkt | Alleen niveau-check: aparte apparaten lopen een paar ms uit elkaar |
| Windows | Bekend werkend (2 zenders) | Niet bevestigd: verkocht voor telefoons |
| Spraakkwaliteit voor Whisper | Goed | Waarschijnlijk vergelijkbaar op 20 cm van de mond |

Ruis: de app filtert vooral **overspraak** (buurman in jouw mic), niet algemeen geruis. Whisper kan zelf goed tegen bestek-geluid.
Het echte verschil zit dus in het overspraakfilter en de betrouwbaarheid, niet in geluidskwaliteit.

**Keuze voor kerst:** 2 extra DJI Mic 3-zenders (tweedehands via Marktplaats). Goedkope sets zijn plan B.
Commercieel later: een set van goedkope mics zou de productprijs flink verlagen; dat vergt eerst een echte meting (`python -m src.crosstalk_eval --record 60`).

## 3. Tablet tijdens het eten

- Naast haar bord, niet ervoor: houder met zware voet of klemarm aan de tafelrand, schuin omhoog, ca. 40–50 cm van haar ogen.
- Hele avond aan de lader. Scherm blijft aan via de app (wake lock); controleer op haar tablet en zet anders "scherm aan tijdens laden" aan.
- Spatten: screenprotector of dunne doorzichtige hoes. Oma-modus verbergt de instellingen (linkerbovenhoek), dus vette vingers veranderen niets.
- Vooraf: niet storen aan, helderheid hoog, draaien vast, lettergrootte met A+.

## 4. Microfoons die vies worden

- Zender aan de kraag of borst (ca. 20 cm onder de mond), nooit op tafel. Magneetclip gebruiken.
- Pluizige windkappen binnen weglaten: niet nodig en vangen kruimels.
- Schoonmaken: behuizing met een licht vochtig doekje, niet in het microfoongaatje.
- Niet kopen-om-terug-te-brengen: tweedehands kopen en later weer verkopen verliest weinig. Vieze of gebruikte spullen kunnen bij terugbrengen geweigerd worden.

## 5. Code-aanpassing vandaag

- `-ExtraMic` kan nu meerdere **identieke** USB-mics aan: herhaalde namen worden automatisch `Naam#1`, `Naam#2`; je mag ook zelf `Boya#2@+6` schrijven. Daarvoor koos de app twee keer hetzelfde apparaat.
- Tests: `tests/test_demo_capture.py` (7 groen).

## 6. Draaiboek tot kerst

| Dag | Wat |
|---|---|
| 20–21 dec | 2 DJI Mic 3-zenders kopen (Marktplaats ophalen of winkel). Tablethouder kopen. |
| Zodra binnen | Koppelen aan de ontvanger, 4-kanaals test op de pc, overspraakmeting 60 s met 3–4 mensen. |
| 23 dec | Generale repetitie: 30 min eten met de familie, kijken wat oma mist. |
| 24 dec | Alles laden, `Oma ondertitels (kerst)` op het bureaublad testen, checklist hieronder. |

Checklist op de avond zelf: zenders geladen en gekoppeld · ontvanger in de pc · app gestart via snelkoppeling · tablet aan de lader in de houder · elke naam kort laten praten en kijken of de kleur klopt.
