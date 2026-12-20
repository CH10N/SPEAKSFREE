# Beslissingen en opties

Logboek van elke afweging in dit project: wat er speelde, welke opties er waren, wat we kozen, waarom, wat er gemeten is en wat nog open staat. Bedoeld als basis voor een mogelijk commercieel product (doel: zoveel mogelijk omzet).

- Teruggezocht op 20-12-2026 uit de projectgesprekken van 17 t/m 20 december 2026. Vanaf 20-12-2026 komt elke nieuwe keuze hier onderaan bij.
- Eén regel per beslissing in het overzicht, details eronder (B-nummer).
- "Gemeten" betekent: echt gemeten op de pc (DESKTOP-CBMBGP7, RTX 4070 Laptop 8 GB, i9-13900HX, 32 GB). "Schatting" betekent: niet gemeten.
- Belangrijkste open risico over alles heen: **nog niets is getest met de echte DJI-mics aan een echte tafel**, behalve een korte live sessie op 20-12 met de HyperX als tafelmic.

## Overzicht

| # | Datum | Onderwerp | Keuze | Status |
| --- | --- | --- | --- | --- |
| B01 | 17-12 | Uitgangspunt | Eén mic per spreker, lokaal, alleen Nederlands, nooit vertalen | Staat |
| B02 | 17-12 | Werkplan | 4 stappen: GPU-test, tablet, familietest, één-klik start | Stap 3 open |
| B03 | 17-12 | Spraakmodel | Whisper large-v3-turbo Q5 op de GPU | Staat |
| B04 | 17-12 | Model geladen houden | whisper-server in plaats van whisper-cli per zin | Staat |
| B05 | 17-12 | Waar oma leest | Tablet (Android) via wifi, laptop rekent | Staat |
| B06 | 17-12 | Code-beheer | Fork CH10N/speaksfree, geen pull requests | Herzien (B27) |
| B07 | 17-12 | Overspraak v1 | Energiepoort 6 dB + tekstdedup | Vervangen (B18) |
| B08 | 17-12 | Live woorden | Grijze tekst tijdens praten, klein model apart | Staat |
| B09 | 17-12 | Vaste woorden | Local agreement: woord vast na 2× gelijk | Staat |
| B10 | 17-12 | Meedoen-melding | Focusmodus + banner na 20 s stilte | Staat |
| B11 | 17-12 | Zinnen knippen | 0,5 s voorloop, 600 ms stilte | Staat |
| B12 | 17-12 | Testen zonder DJI | Demomodus + eigen pc-mic (-MicDevice) | Staat |
| B13 | 17-12 | 6 sprekers, 1 ontvanger | 4 mics, stellen delen er een | Staat (tijdelijk) |
| B14 | 17-12 | Kerst-pc | De 4070-machine, niet de 4060-laptop | Staat |
| B15 | 17-12 | Tablet-layout | Oma-modus standaard, kerstrand optioneel | Staat |
| B16 | 17-12 | Robuustheid | Zelfherstel, nep-zin-filter, 2 ontvangers | Staat |
| B17 | 17-12 | Extra mics kopen | Advies: 2 extra DJI Mic 3-zenders | Niet besloten |
| B18 | 19-12 | Overspraak v2 | Poort per 10 ms vóór spraakdetectie | Staat, DJI-test open |
| B19 | 19-12 | Stemafdrukken | WeSpeaker lokaal, samen met luidheid | Staat |
| B20 | 19-12 | Mictips | Clip op borst, gain laag, ruisonderdrukking aan | Staat |
| B21 | 19-12 | Kerststart | Eén snelkoppeling met zelfherstel | Staat |
| B22 | 19-12 | Goedkopere mics | USB-C clipmics of 1TX+1RX-kits | Niet besloten |
| B23 | 19-12 | Meer mensen dan mics | Optioneel Tafel-kanaal | Staat |
| B24 | 20-12 | Live fixes | Tafelgrens −65 dBFS, live woorden bij lange verhalen | Staat |
| B25 | 20-12 | Minder lezen | Samenvattingsmodus met vaste regels | Staat |
| B26 | 20-12 | Lettergrootte | A−/A+ altijd zichtbaar, rechtsboven | Staat |
| B27 | 20-12 | Zonder laptop | Eerst cloud testen, dan Jetson | Loopt |
| B28 | 20-12 | Commercieel | Alles vastleggen; repo privé | Loopt |
| B29 | 20-12 | Cloudtest-gereedschap | Deepgram als meet-engine, tablet-mictest | Gebouwd, test open |
| B30 | 20-12 | Kwaliteitspoort | CI-tests op GitHub, CLAUDE.md, geen merge met rode tests | Staat |
| B31 | 20-12 | Licentie origineel | Conceptafspraak met de maker | Concept, invullen |
| B32 | 20-12 | Privé repo en `main` | Import naar privé repo, ruleset met Pro | Stappen klaar, uitvoeren |

---

## B01 Uitgangspunt (17-12)

- **Probleem:** oma (90, bijna doof) kan gesprekken niet volgen. Google Live Transcribe helpt, maar raakt de draad kwijt bij meer dan één spreker en bij rumoer.
- **Opties:** bestaande app (Live Transcribe), commerciële dienst (€1–2k per jaar), eigen app met een mic per persoon.
- **Keuze:** eigen app op basis van de bestaande SPEAKSFREE-repo: elke spreker een eigen DJI Mic 3-zender, elke spreker een eigen kleur en naam. Alles lokaal, alleen Nederlands, nooit vertalen.
- **Waarom:** een mic per persoon lost "wie zegt wat" op en geeft schone audio; lokaal is privé en kost niets per uur.
- **Commercieel:** de "mic per persoon"-aanpak is het onderscheidende punt ten opzichte van één-mic-apps.

## B02 Werkplan (17-12)

- **Opties voor de start:** repo lezen en plannen, meteen een prototype bouwen, of bestaande tools vergelijken. Gekozen: plannen.
- **Plan:** (1) GPU-test van large-turbo met fallback naar Whisper Small op de CPU, (2) tablet-weergave + overspraak + latency, (3) echte familietest, (4) één-klik start.
- **Aanpak werk:** de GPU-test op de pc en de tablet-weergave in de cloud tegelijk laten lopen. Gebruiker wil tijdens lange taken elke ~3 minuten een korte update.
- **Open:** stap 3, de echte familietest met DJI's aan tafel.

## B03 Spraakmodel (17-12)

- **Uitgangssituatie:** de repo had 8 lokale modellen gebenchmarkt. large-v3-turbo was het best (0,7% WER op de eigen opnames) maar op de CPU alleen realtime voor 1 stroom. De live app gebruikte Whisper Small Q5 (13% WER).
- **Twijfel gebruiker:** is een 4060 goed genoeg voor Nederlands? Bleek bij meting een RTX 4070 te zijn.
- **Opties:** large-v3-turbo op de GPU, Whisper Small op de GPU, Whisper Small op de CPU (huidig).
- **Gemeten** (100 FLEURS-zinnen, 2 sprekers tegelijk zonder pauze, worst case):

| Model | WER | Vertraging gem / 95% / max |
| --- | ---: | --- |
| large-v3-turbo, GPU | 5,7% | 0,47 / 0,67 / 0,77 s |
| Whisper Small, GPU | 19,2% | 0,68 / 1,26 / 1,49 s |
| Whisper Small, CPU | 19,1% | 3,25 / 5,05 / 5,53 s |

- 4 sprekers tegelijk: 0,64 s gemiddeld, max 1,6 s, 6,1% WER. GPU-geheugen ~5,7 GB piek.
- **Keuze:** large-v3-turbo Q5 op de GPU; fallback naar Small is niet nodig. Details in `STEP1_RESULTS.md` (projectbestanden) en `bench/`.

## B04 Model geladen houden (17-12)

- **Probleem:** de app startte per zin een nieuwe `whisper-cli`, wat ~1,8 s per zin kostte.
- **Keuze:** `whisper-server` houdt het model geladen. **Gemeten:** 0,2–0,4 s per zin. Eén gedeeld model voor 2 kanalen was even snel als twee aparte (0,47 vs 0,52 s).
- Optie `-Engine` toegevoegd om het model te kiezen (commit 86aa39b).

## B05 Waar oma leest (17-12)

- **Opties:** laptopscherm, tablet of telefoon.
- **Keuze:** groot Android-tablet; de laptop doet de spraakherkenning en serveert `/tablet` via wifi. De tablet kan alleen lezen (POST alleen vanaf de laptop zelf).
- **Gemeten/uitgezocht:** wifi kost ~10–50 ms (schatting). Eduroam en gastnetwerken blokkeren apparaten onderling; dan een hotspot gebruiken. Geen poorten op de router nodig, wel Windows-firewall "privénetwerken" toestaan.

## B06 Code-beheer (17-12)

- **Opties:** pull request naar het originele repo, privé kopie, fork.
- **Keuze gebruiker:** "geen pull request, maak een fork": github.com/CH10N/speaksfree. Al het werk staat op `main` van de fork; het originele repo (van de broer, Kiiri/Helemaalkierewiet) is niet aangeraakt.
- **Herzien op 20-12:** zie B28 (privé repo voor commercieel gebruik).

## B07 Overspraak v1 (17-12)

- **Probleem:** een mic vangt de buurman op, waardoor tekst dubbel of onder de verkeerde naam komt.
- **Keuze toen:** energiepoort (buur-mic ≥ 6 dB luider op hetzelfde moment = stuk wordt niet getranscribeerd) plus tekstdedup (zelfde woorden tegelijk op 2 kanalen: alleen de luidste houdt ze).
- **Vervangen door B18** nadat de broer overspraak het grootste probleem noemde.

## B08 Live woorden (17-12)

- **Vraag gebruiker:** oma moet de grap bijna tegelijk meekrijgen.
- **Keuze:** grijze schuine tekst tijdens het praten, bij de pauze vervangen door de definitieve zin. Eerst met hetzelfde model; daarna een **apart klein model (Whisper Small, GPU)** voor de grijze tekst terwijl turbo de definitieve zin maakt.
- **Afgewezen:** een sterker model of snellere pc; de grens zit in hoe vaak hij bijwerkt en in de pauze die hij afwacht.
- **Gemeten (2 sprekers tegelijk):** eerste grijze woorden na 0,45 s (was 0,62), bijwerken elke 0,46 s (was 0,81), GPU gemiddeld 39% bezig.

## B09 Vaste woorden (17-12)

- **Probleem:** steeds veranderende grijze tekst leest lastig.
- **Keuze (idee gebruiker, "anchorpoints"):** local agreement. Een woord dat in twee opeenvolgende tussenversies gelijk is, staat vast, wordt zwart en verschuift niet meer. Alleen de laatste 1–3 woorden blijven grijs. Geen sprongen in de layout.
- Daarbij: pagina's herladen zichzelf na een herstart van de app (commit 1c76b89).

## B10 Meedoen-melding en focus (17-12)

- **Probleem:** als iemand anders instapt, mist oma dat in alle tekst.
- **Keuze:** focusmodus (tik op wie je volgt; de rest wordt klein) en een banner "Piet doet mee" in zijn kleur als iemand na ≥ 20 s stilte begint, met trilling op Android.
- **Bekende beperking:** iemand die al zijdelings praatte en zich dan tot oma richt, geeft geen melding.

## B11 Zinnen knippen (17-12)

- **Probleem:** begin en einde van zinnen vielen weg.
- **Keuze:** 0,5 s audio vóór het begin bewaren (was 0,13 s), zin pas klaar na 600 ms stilte (was 450 ms, instelbaar), lange zinnen knippen op het stilste moment.
- **Prijs:** de definitieve zin komt ~0,15 s later; grijze tekst niet.

## B12 Testen zonder DJI (17-12)

- **Keuze:** `-Demo` speelt Nederlandse testzinnen af als sprekers; `-DemoMic` gebruikt de pc-mic als spreker; `-MicDevice` kiest de mic (anders pakte hij de webcam-mic, −51 dBFS). In de demo staat de overspraakfilter uit.
- Demovideo van 45 s gemaakt voor de broer (`oma-ondertitels-demo.mp4`).

## B13 Zes sprekers met één ontvanger (17-12)

- **Feit (DJI FAQ):** één Mic 3-ontvanger neemt max 4 zenders aan en geeft 4 losse kanalen via USB. Mic 1/2/Mini-zenders werken niet met een Mic 3-ontvanger.
- **Gemeten:** de 4070 kan 6 kanalen aan: grijze en zwarte tekst na ~0,6 s, wachtrij nooit meer dan 1 zin, GPU ~60%.
- **Opties:** (1) 4 mics, stellen delen er een (gratis), (2) tweede ontvanger + 2 zenders (~€317).
- **Keuze:** optie 1 voor nu. App ondersteunt tot 8 kanalen en `-Names`.
- **Bezit gebruiker:** 1 ontvanger, 2 zenders.

## B14 Kerst-pc (17-12)

- Eerst werd uitgegaan van een laptop met RTX 4060; de gebruiker corrigeerde: kerst draait op de **4070-machine**. Alles is daarop afgestemd.

## B15 Tablet-layout (17-12)

- **Keuze:** Oma-modus standaard op `/tablet`: alleen de laatste 3–4 zinnen, heel grote tekst, naam in kleur + kleurbalk, geen knoppen, alleen zachte fade-in. Instellingen achter lang indrukken van een hoek. QR-code op de laptop om te koppelen (lokaal gemaakt). Snelkoppeling "Oma ondertitels".
- **Kerstrand:** optie, standaard uit: smalle dennenrand en sterretje, niets achter de tekst, geen animatie.
- **Bekend:** via gewoon http mag de browser het scherm niet altijd aan houden; op de tablet "scherm uit" op nooit zetten.

## B16 Robuustheid (nacht 17→18-12)

- **Gebouwd:** zelfherstel als de ontvanger wegvalt (elke 5 s opnieuw) of whisper-server crasht; "Even geduld…" op de tablet; melding "geen signaal" per mic (batterij is niet uit te lezen via USB); filter tegen verzonnen zinnen ("Ondertiteling door…", "TV GELDERLAND 2021") en herhalingslussen; `-Receivers 2` en `-ExtraMic`; HANDLEIDING.md.
- **Gemeten:** duurtest 1 uur, 4 sprekers, 827 zinnen: 0,4 s gemiddeld, geen oplopende vertraging, geheugen 1,17→1,20 GB, GPU 4,4 GB, 0 fouten. Filter wijzigde 0 van 364 echte testzinnen.

## B17 Extra mics kopen (17-12)

- **Opties:** goedkope draadloze sets (vaak 2 mics gemengd tot 1 spoor, eigen klok per ontvanger, meer storing), extra DJI Mic 3-zenders (~€99 nieuw), complete tweede set.
- **Marktplaats-vondsten 17-12:** losse zender €65 (nieuw, Amsterdam), €70 (Makkum), €84 (winkel Alkmaar); set 2TX+RX €230 (Almere, online sinds 23-11, bod €190–200 redelijk), nieuw €259.
- **Advies:** 2 extra Mic 3-zenders. **Niet besloten**; geen verkopers benaderd.

## B18 Overspraak v2 (19-12)

- **Aanleiding:** de broer noemt overspraak het grootste probleem; gebruiker: "dit moet echt opgelost worden".
- **Keuze:** `src/bleed_gate.py`: per 10 ms per mic dempen vóór spraakdetectie en model (luidheid via de andere mics; bij klein verschil vergelijken op golfvorm). Tekstfilter knipt 3+ gekopieerde woorden uit een zin. Oude poort blijft als vangnet. Geen extra vertraging.
- **Gemeten op een nagebootste tafel** (3 echte spraakclips met vertraging en galm): tijd met de verkeerde stem 9–25 s → 0–0,5 s, eigen spraak 100% behouden; als iedereen tegelijk praat 88–93% behouden. Zwak punt: zachte prater tussen twee harde verliest ~de helft.
- **Open:** test met echte DJI's (DJI's eigen bewerking kan de golfvormvergelijking verzwakken). Meettool: `python -m src.crosstalk_eval --record 60`.

## B19 Stemafdrukken (19-12)

- **Opties naast B18:** (1) stemafdrukken, (2) mictips, (3) één-klik kerststart. Gekozen: 1 bouwen, 2 als tekst, 3 bouwen. Gebruiker: stemafdruk "top priority, make it great".
- **Keuze:** lokaal WeSpeaker-model (~25 ms per stuk), 10 s inschrijving per spreker, 2 stemmen per mic voor stelletjes, check per stuk van 1,5 s. Korte woordjes en twijfel beslist de luidheid. Schakelaar in Instellingen. Geen audio bewaard.
- **Gemeten:** nagebootste kersttafel (buren 8 dB zachter): buurman-tekst 45% → 6%, eigen spraak 90% → 96%. In de echte app bovenop B18: 25% minder tekst onder de verkeerde naam, geen eigen woorden kwijt. 109 tests groen.
- **Open:** familiestemmen lijken meer op elkaar dan teststemmen.

## B20 Mictips (19-12)

- Clip op de borst, een handbreedte onder de kin, gain laag, ruisonderdrukking aan, niet in de hand houden. Staat in de handleiding. Gratis en waarschijnlijk de grootste winst.

## B21 Kerststart (19-12)

- Snelkoppeling "Oma ondertitels (kerst)": wacht op de ontvanger, herstart zelf, laptop blijft wakker. **Gemeten:** avond van 10 min klaar in 4 s, na harde crash terug in 6,5 s, wachtrij ≤ 2.

## B22 Goedkopere mics (19-12)

- **Vraag:** meer mics, goedkoper dan ~€80 per DJI-zender.
- **Opties en oordeel:**
  - Bedrade USB-C clipmics €10–25 op een hub: elk eigen spoor, niets op te laden, maar kabels over tafel. Goede goedkope test.
  - Draadloze 1TX+1RX USB-C kits €15–40 (Boya Mini ~€20–25, Boya BY-V10 €40): elk eigen spoor; Windows-werking en storing met 5–6 sets niet getest.
  - Afgewezen: 2TX-kits (mengen tot mono), Bluetooth (Windows: één smalband-mic tegelijk), mic-array (mengt de tafel), telefoons als mic (certificaatmeldingen, scherm moet aan), tweede DJI-ontvanger (€317).
  - Audio-interface UMC404HD €98 voor 4 ingangen (één klok) als alternatief.
- **Advies:** 1 exemplaar kopen en testen. **Niet besloten.**
- **App-gaten:** identieke mics hebben dezelfde naam (`-ExtraMic` pakt de eerste); golfvormcheck werkt niet tussen losse USB-apparaten (alleen luidheid).

## B23 Tafel-kanaal (19-12)

- **Aanleiding:** test met 2 DJI's en 5–6 mensen; oma zou anders veel missen.
- **Keuze:** optionele omni-tafelmic: toont alleen wat geen zender al had (grijs onder "Tafel"), vangnet als een zender uitvalt, telt niet mee in de overspraakvergelijking. Gebruiker: "moet ook makkelijk zonder werken". Per zin de naam bij een gedeelde zender (via stemafdruk).
- **Gemeten (2 gedeelde zenders, 2 mensen zonder):** leesbaar 63% → 72%, mensen zonder zender ~35% → ~60%, geen extra verkeerde namen.
- **Aanbevolen hardware:** USB-conferentiespeaker (Jabra Speak 410/510 tweedehands €30–50, Anker PowerConf ~€80). De HyperX Cloud III S is een headset en dus een matige tafelmic.

## B24 Live fixes tijdens de test (20-12)

- Tafelmic gaf niets: stond op mute. Grens verlaagd van −55 naar −65 dBFS, met eigen schuifje.
- Grijze tekst verdween bij lange verhalen omdat de stemcheck steeds de laatste 1,5 s keurde. Nu blijft live tekst lopen na de eerste goedgekeurde woorden; de definitieve zin krijgt de volledige check.
- DJI's gaven tijdens deze test geen geluid (zenders/verbinding niet gecontroleerd).

## B25 Samenvattingsmodus (20-12)

- **Vraag:** oma hoort een deel zelf; minder lezen.
- **Opties:** vaste regels (direct, lokaal), lokaal taalmodel voor echte samenvatting (paar seconden vertraging, kan fouten maken).
- **Keuze:** vaste regels, standaard uit: losse "ja/oké/haha", stopwoorden en herhalingen weg; "nee", "niet" en namen blijven altijd.
- **Open:** echte samenvatting met lokaal taalmodel.

## B26 Lettergrootte (20-12)

- A−/A+ stonden verstopt in de Oma-modus. Nu altijd zichtbaar, rechtsboven (wens gebruiker), plus twee kleinere maten. Verborgen instellingen nu via de **linker**bovenhoek.

## B27 Zonder laptop / webapp (20-12)

- **Vraag:** oma moet zonder de laptop van de gebruiker kunnen; mics aan tablet/telefoon, latency, kosten, is een 4070 nodig?
- **Opties:**

| Optie | Kosten | Voor | Tegen |
| --- | --- | --- | --- |
| Cloud: DJI-ontvanger in de tablet, Deepgram Nova-3 | $0,0048/min per stroom, ~€0,55/u voor 2 mics, ~€30/mnd bij 2 u/dag; $200 gratis tegoed | Geen hardware | Audio gaat de deur uit, 0,2–0,5 s extra (schatting), Nederlandse kwaliteit onbekend, overspraak + stemafdruk moeten naar de browser, onbekend of Android 2 losse kanalen krijgt |
| Eigen GPU huren (RunPod 4090) | $0,89/u | | Duurder en meer gedoe |
| Laptop met RTX 4050 | €550–700 2e hands, €700–900 nieuw | App draait ongewijzigd, accu, eigen hotspot, privé | ~0,5 s per zin is een schatting |
| Mac mini M4 | ~€700 | Klein, stil | Port naar macOS, geen accu |
| Jetson Orin Nano | ~€250 | Goedkoop | large-turbo realtime niet bewezen, veel geknutsel |

- **Keuze gebruiker (20-12, 13:05):** eerst de cloud testen, daarna een Jetson. Loopt in een aparte thread: Deepgram scoren op de Nederlandse testclips en een tablet-testpagina voor 2 DJI-kanalen. Nodig van de gebruiker: oma's tablet en een gratis Deepgram-account.
- **Commercieel:** cloud = terugkerende omzet maar ook terugkerende kosten per gebruiker; lokaal kastje = hardwaremarge, geen privacyprobleem.

## B28 Commercieel product (20-12)

- **Wens gebruiker:** opties, werk en code goed bijhouden met het oog op een commercieel product, nadruk op zoveel mogelijk omzet. Vastgelegd als projectregel en in dit bestand.
- **Repo privé:** een fork van een openbaar repo kan niet privé. Advies: nieuw privé repo via GitHub *Import repository* met de URL van de fork. Nog niet gedaan.
- **Licentie (belangrijk):** het originele SPEAKSFREE-repo (eerste commits door Kiiri, 18–19 nov 2026) heeft **geen LICENSE-bestand**. Zonder licentie houdt de maker alle rechten. Voor commercieel gebruik is schriftelijke toestemming of een afspraak met de broer (maker van het origineel) nodig. Alles vanaf commit 3f1ffcf (17-12) is in dit project gemaakt.
- **Overige aandachtspunten voor verkoop:** licenties van gebruikte modellen (Whisper, WeSpeaker) en datasets (FLEURS CC-BY 4.0, LibriSpeech alleen voor testen) nalopen; privacy (nu lokaal, wordt anders bij cloud); hardware-afhankelijkheid van DJI Mic 3 (max 4 kanalen per ontvanger).

---

## Open punten (stand 20-12-2026)

1. Echte test aan tafel met DJI's: overspraak v2, stemafdrukken met familiestemmen, `crosstalk_eval --record 60`.
2. Mic-aankoop: extra DJI-zenders, clipmics of 1TX+1RX-kits (B17, B22).
3. App-fix voor identieke USB-mics en tijdsuitlijning tussen losse USB-apparaten.
4. Cloud-test (Deepgram) en daarna Jetson (B27).
5. Licentie/afspraak met de maker van het origineel en privé repo (B28).
6. Wens van de broer: zijn originele weergave als optie met een wisselknop (18-12 gevraagd, nog niet gebouwd).
7. ~~Bestaande testfouten in `tests/test_start_page.py` (QR)~~: opgelost in B30.
8. Licentieafspraak invullen en tekenen (B31). Repo privé maken en `main` beschermen (B32).

## Nieuwe beslissingen

Voeg hier nieuwe beslissingen toe als B29, B30, … met: datum, opties, keuze, waarom, metingen, open.

## B29 Cloudtest-gereedschap (20-12)

- **Uitvoering van B27, stap 1.** Geen keuze voor de cloud zelf, alleen meetgereedschap.
- **Gebouwd:**
  - `src/engines/deepgram_engine.py`: Deepgram als benchmark-engine. Offline = hele clip (nauwkeurigheid), near-live = in echte tijd streamen en per zin meten hoe lang na het eind van de spraak de tekst binnen is.
  - `config/cloud.json`: cloud-engines staan apart van `models.json` en doen alleen mee als je ze bij naam noemt (audio gaat de deur uit). Standaard het EU-endpoint (`api.eu.deepgram.com`).
  - `scripts/test-cloud.ps1`: vraagt de API-sleutel (niet opgeslagen), draait beide metingen op `dji_mini_baseline` en zet de vergelijking met large-turbo in `results/CLOUD_TEST.md` (`src/cloud_compare.py`).
  - `scripts/tablet-mictest.ps1` + `web/mictest/`: testpagina voor de tablet. Toont per kanaal het niveau en zegt of de DJI-zenders los binnenkomen of als dubbel mono. Kan 10 s meerkanaals-wav opnemen. Chrome op de tablet moet het http-adres eenmalig als veilig markeren (instructie staat op de pagina).
- **Getest:** unit tests en een nep-websocket voor de latency-meting; testpagina in Chrome met een nep-microfoon (herkent dubbel mono correct). Nog niet met een echte Deepgram-sleutel of de echte tablet.
- **Open:** sleutel + run op de pc; tablettest met de DJI-ontvanger; daarna Jetson (B27).

## B30 Kwaliteitspoort: CI, CLAUDE.md, testregel (20-12)

- **Vraag gebruiker:** snel een poort zodat er geen kapotte code op `main` komt; CI/CD nodig?; CLAUDE.md in het Engels (minder tokens).
- **Opties CI:** GitHub Actions op Ubuntu (goedkoop, snel) / op Windows (lijkt op de echte pc, maar telt 2× zo zwaar in het gratis tegoed van privé repo's) / geen CI.
- **Keuze:** GitHub Actions op Ubuntu, Python 3.11, bij elke push en pull request (`.github/workflows/ci.yml`, check `tests`). Tests hebben geen GPU, mics of modellen nodig.
- **CD:** niet nodig (lokale Windows-app, niets uit te rollen). Wel: tag `vX.Y.Z` → zip als GitHub-release (`release.yml`), handig voor latere klanten. Modellen zitten er niet in.
- **CLAUDE.md:** in het Engels (minder tokens, standaard voor Claude). Regels: app-uitvoer en `docs/` blijven Nederlands, lokaal eerst, elke beslissing hier loggen, niet mergen of pushen met rode tests, kerst-MVP eerst.
- **QR-tests:** de 2 fouten in `tests/test_start_page.py` kwamen doordat `segno` (QR-bibliotheek) ontbrak; de app laat dan alleen het adres zien. Die 2 tests worden nu overgeslagen als `segno` er niet is, en draaien wel in CI. Gemeten: 130 geslaagd met `segno`, 128 + 2 overgeslagen zonder.
- **Open:** CI als verplichte check instellen (B32).

## B31 Licentieafspraak met de maker van het origineel (20-12)

- **Waarom:** het originele SPEAKSFREE heeft geen licentie (B28); zonder afspraak mag het niet commercieel gebruikt worden.
- **Gedaan:** eenvoudig concept in `docs/LICENTIE-AFSPRAAK.md`. Open in te vullen: eigendom van het vervolgwerk en de naam, exclusief of niet, percentage van omzet of winst of een eenmalig bedrag, wat er gebeurt bij verkoop of investeerder, wensen van de maker (bijv. zijn weergave als optie, naamsvermelding).
- **Commercieel:** een getekende afspraak is nodig voor verkoop, investeerders of een bedrijf. Liefst omzetdeel met een maximum of een eenmalig bedrag, zodat het later geen rem op verkoop of overname is.
- **Let op:** geen juridisch advies; laten nakijken voor er geld mee verdiend wordt.

## B32 Privé repo en `main` beschermen (20-12)

- **Situatie:** de broer zet het origineel privé. Dan blijft de fork `CH10N/speaksfree` openbaar (losgekoppeld). Plan: via *Import repository* een nieuw privé repo, daarna de openbare fork verwijderen.
- **Bescherming:** branch-regels op een privé repo vragen GitHub Pro (gratis alleen op openbare repo's, volgens docs.github.com "About rulesets"). Opties: Pro nemen (± $4/maand) / zonder Pro: CI draait, maar de regel is alleen een afspraak.
- **Stappen:** `docs/REPO-INRICHTING.md`.
- **Open:** keuze Pro ja/nee; import uitvoeren.
