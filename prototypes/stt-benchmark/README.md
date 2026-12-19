# Lokaal Nederlands STT-benchmarkprototype

Dit prototype neemt één vaste Nederlandse testset op en vergelijkt die lokaal met
acht routes: Vosk Small, LGraph en Full NL; Whisper Base Q5, Small Q5 en Large v3
Turbo Q5; NVIDIA Dutch FastConformer; en NVIDIA Parakeet TDT 0.6B v3 INT8.
De Whisper-routes gebruiken Silero VAD 6.2. De NVIDIA-modellen draaien via ONNX
Runtime op de CPU, zodat dezelfde 1/2/4-streamtest mogelijk blijft.

## Live DJI Mic 3-prototype

### Eerst: vier kanalen afzonderlijk controleren

Start de losse browsermeter zonder transcriptie:

```powershell
.\scripts\run-dji-channel-meter.ps1
```

Open `http://127.0.0.1:8766` en klik op **Start meting**. Een kleine lokale helper
opent **Wireless Mic Rx** via RAW WASAPI, vóór de Windows- en browser-
audioverbeteringen. De pagina toont alleen RMS-volume, piek en kanaalovereenkomst.
Audio wordt niet opgenomen, opgeslagen of verstuurd. Deze meter is de geïsoleerde
basis voor de latere transcriptieroute.

Verbind de DJI Mic 3-ontvanger via USB. De app ondersteunt **S (Stereo)** met twee
USB-kanalen en **Q (Quadraphonic)** met vier USB-kanalen. Gebruik bij een Windows-
endpoint dat Stereo als dubbel mono aanbiedt de Q-modus; TX1 en TX2 worden dan uit
de eerste twee afzonderlijke USB-kanalen verwerkt. Klik na iedere moduswijziging op
**Microfoon opnieuw verbinden**. Start vervolgens:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\run-dji-live.ps1
```

Het lokale gespreksscherm opent op `http://127.0.0.1:8765`. Whisper Small Q5
wordt met `language=nl` en zonder vertaalmodus gestart; daardoor kan de automatische
taaldetectie niet onbedoeld naar Engels omschakelen. De invoer gebruikt dezelfde
native RAW WASAPI-route als de vierkanaalsmeter, zodat Windows TX1 en TX2 niet meer
naar dubbel mono samenvoegt. Korte spraakfragmenten van beide kanalen gaan via één
inferencewachtrij. De audio wordt alleen tijdelijk in
`results/tmp/live` geplaatst en direct na transcriptie verwijderd. Namen, kleuren,
microfoonniveaus, stilteduur, start/pauze en een mono/stereo-waarschuwing staan in
de interface.

Bij het starten meet ieder zenderkanaal eerst drie seconden zelfstandig de
kamerruis. Blijf in die periode stil. De adaptieve spraakgrens wordt daarna per
zender op 12 dB boven die ruis gezet. Spraak moet 120 ms
boven de grens blijven voordat transcriptie start. Een lagere stopgrens voorkomt
flapperen en na standaard 450 ms stilte wordt het fragment verwerkt. De app
behoudt 250 ms audio van vóór de start, zodat de eerste klank niet wordt
afgekapt. Via **Instellingen → Opnieuw kalibreren** kan de meting opnieuw worden
uitgevoerd wanneer de kamer of microfoonpositie verandert.

Daarnaast heeft het instellingenscherm een vaste **minimale spraaksterkte** in
dBFS. Een fragment wordt alleen gestart wanneer het zowel boven de automatisch
gemeten ruisgrens als boven deze vaste grens komt. De standaardwaarde is
`-35 dBFS`; richting `-20 dBFS` is strenger. Bekende copyrightregels die Whisper
uit bijna-stilte kan verzinnen, zoals `(C) TV GELDERLAND 2021`, worden niet meer
in het gesprek getoond.

Het wijzigt geen mobiele app en uploadt geen audio. Whisper staat in de configuratie
en adapter hard op Nederlands (`-l nl`), en de vertaaloptie `-tr` wordt nooit
meegegeven. Vier toekomstige microfoonkanalen worden gesimuleerd met afzonderlijke
workerprocessen en dus met een eigen modelcontext per worker.

### Snel model op een NVIDIA-GPU

Met de CUDA-build van whisper.cpp in `models/whisper.cpp/bin` haalt Large v3 Turbo
twee (en zelfs vier) gelijktijdige Nederlandse kanalen ruim bij: ongeveer 0,5 s
vertraging na het einde van een zin en circa drie keer minder woordfouten dan
Whisper Small. Kies het model met `-Engine`:

```powershell
.\scripts\run-dji-live.ps1 -Tablet -Engine whisper-large-v3-turbo-q5
```

De app houdt het model nu geladen tussen zinnen via `whisper-server` (alleen op
`127.0.0.1`). Daardoor kost een zin ongeveer 0,3 s in plaats van 1,5 tot 2 s.
Ontbreekt `whisper-server.exe` naast `whisper-cli.exe`, dan valt de app terug op de
oude werkwijze; die is ook te forceren met `python -m src.live_app --cold-model`.

**Snellere live woorden.** Naast een groot Whisper-model start de app automatisch
Whisper Small (ook geladen, greedy decoding) alleen voor de grijze live woorden, op een
eigen thread. Turbo blijft de definitieve zwarte zin maken. Gemeten op een RTX 4070
met twee sprekers die tegelijk praten: de eerste grijze tekst na 0,45 s (eerst 0,62 s),
daarna elke 0,46 s bijgewerkt (eerst 0,81 s). De zwarte zin blijft even snel (0,47 s na
de pauze), de GPU is gemiddeld 39% bezig en gebruikt ongeveer 0,5 GB extra geheugen.
Uitzetten kan met `python -m src.live_app --live-words-engine none`.

### Meer sprekers (tot 8 kanalen)

Eén DJI Mic 3-ontvanger levert in **Q**-modus vier losse USB-kanalen (vier zenders).
De app gebruikt alle kanalen die de ontvanger geeft, tot 8, met elk een eigen kleur.
Geef namen mee bij het starten; de app onthoudt ze in `config/speakers.local.json`
(niet in git):

```powershell
.\scripts\run-dji-live.ps1 -Tablet -Engine whisper-large-v3-turbo-q5 -Names "Chion,Pa,Ma,Opa"
```

Loadtest met zes sprekers die als aan tafel door elkaar praten (RTX 4070):

```powershell
.\.venv\Scripts\python.exe -m src.live_app --engine whisper-large-v3-turbo-q5 --demo recordings\demo --demo-speakers 6
```

Gemeten: eerste grijze woorden na 0,6 s, de zwarte zin 0,6 s na de pauze, wachtrij
nooit meer dan 1 zin, GPU gemiddeld ongeveer 60%.

**Rustige live woorden.** Een woord wordt vastgezet zodra twee leesbeurten na elkaar
het erover eens zijn. Vastgezette woorden staan in gewone inkt en veranderen of
verschuiven niet meer; alleen de laatste onzekere woorden staan grijs en schuin. Bij
de definitieve zin blijven de vastgezette woorden staan (`display_text`), zodat de
regel op de tablet niet verspringt. De tablet scrolt niet meer mee als iemand terug
heeft gescrold om iets na te lezen.

### Twee ontvangers of extra USB-microfoons

Eén DJI-ontvanger geeft maximaal 4 zenders. Voor meer mensen kunnen
meerdere apparaten tegelijk; de app ziet ze als één grote microfoon
(ontvanger 1 eerst, dan ontvanger 2, dan extra mics):

```powershell
.\scripts\oma-ondertitels.ps1 -Receivers 2
.\scripts\oma-ondertitels.ps1 -ExtraMic "Rode@+6"
```

`-ExtraMic` kiest een gewone USB-microfoon op (een deel van) de naam;
`@+6` maakt een zachte goedkope mic 6 dB luider. Elk kanaal meet bij de
start zijn eigen ruisniveau, dus een rumoerige mic krijgt vanzelf een
hogere grens. Een apparaat dat wegvalt wordt met stilte aangevuld, zodat
de rest doorloopt, en de app verbindt het daarna vanzelf opnieuw. Testen
zonder hardware: `python -m src.live_app --demo recordings\demo
--demo-speakers 6 --demo-devices 2`.

### Demo zonder DJI

Zonder ontvanger kun je het scherm toch testen:

```powershell
# Opnamen uit recordings\demo spelen als spreker 1 en 2 om de beurt
.\scripts\run-dji-live.ps1 -Tablet -Engine whisper-large-v3-turbo-q5 -Demo

# Jij praat zelf via de gewone pc-microfoon als spreker 1, de opnamen zijn spreker 2
.\scripts\run-dji-live.ps1 -Tablet -Engine whisper-large-v3-turbo-q5 -DemoMic -Demo

# Alleen de pc-microfoon
.\scripts\run-dji-live.ps1 -Tablet -Engine whisper-large-v3-turbo-q5 -DemoMic
```

Zet in `recordings\demo` (genegeerd door git) een paar Nederlandse WAV-bestanden met
één spreker per bestand, of geef een andere map met `-DemoFolder`. Er wordt niets
opgenomen of opgeslagen. Wees de eerste vier seconden stil voor de ruismeting.

### Eén klik: Oma ondertitels

Voor de familie: zie [HANDLEIDING.md](HANDLEIDING.md) (starten, tablet koppelen, namen, wat te doen bij problemen).

Eén keer uitvoeren zet een snelkoppeling "Oma ondertitels" op het bureaublad:

```powershell
.\scripts\maak-snelkoppeling.ps1
```

Dubbelklikken start de app met het snelle GPU-model (large-v3-turbo), maakt het
leesscherm bereikbaar via wifi en opent op de laptop een startscherm met het
tablet-adres groot en een QR-code (lokaal gemaakt met `segno`, zonder
internetdienst). De namen van de vorige keer worden onthouden. Testen zonder
DJI: `.\scripts\oma-ondertitels.ps1 -Demo` of `-DemoMic`.

Kerst: `.\scripts\maak-snelkoppeling.ps1 -Kerst` maakt een tweede snelkoppeling
"Oma ondertitels (kerst)". Dan zet de QR-code een rustige dennenrand bovenaan
en een klein stilstaand sterretje aan. Er staat niets achter de tekst en er
beweegt niets. Aan of uit zetten kan ook in de verborgen instellingen.

Het leesscherm staat standaard in Oma-modus: alleen de laatste paar zinnen,
heel groot, met per spreker een grote naam in de eigen kleur en een dikke
kleurbalk. Er staan geen knoppen in beeld en er beweegt niets behalve een
zachte fade-in. De eerste tik zet volledig scherm aan. Instellingen (letters,
licht/donker, wie volgen, volledig scherm): houd de rechterbovenhoek 2 tellen
ingedrukt (op een laptop: toets `i`). Het scherm aan houden lukt via `http`
niet altijd; zet dan op de tablet "scherm uit" op nooit.

### Leesscherm op de tablet

De laptop doet de spraakherkenning; de tablet toont alleen de tekst, heel groot,
iedere spreker in een eigen kleur. Start de app met `-Tablet`:

```powershell
.\scripts\run-dji-live.ps1 -Tablet
```

Het venster toont dan een regel `Tablet (zelfde wifi): http://192.168.x.x:8765/tablet`.
Open dat adres in de browser van de tablet (zelfde wifi als de laptop) en tik op
**⛶** voor volledig scherm. Sta bij de eerste start in de Windows-firewall
**Privénetwerken** toe. Met **A−/A+** wordt de tekst kleiner of groter en met
**Donker** wisselt het scherm naar witte letters op zwart; de tablet onthoudt dat.
Bovenaan licht de naam op van wie er op dat moment praat. Zet het automatisch
uitschakelen van het tabletscherm op *nooit* of op een lange tijd.

De tablet kan alleen lezen. Pauzeren, namen wijzigen en instellingen kan alleen op
de laptop zelf (`http://127.0.0.1:8765`). Zonder `-Tablet` blijft alles zoals
voorheen alleen op de laptop bereikbaar.

**Live woorden.** Terwijl iemand praat, staat wat hij zegt al in grijze schuine
letters op de tablet. Bij de pauze wordt het de definitieve zin in zwart. Dit werkt
met ieder model: de app laat het geladen model ongeveer elke 0,7 s het lopende
fragment opnieuw lezen, alleen als er geen afgeronde zin wacht. Het kost dus extra
rekenkracht; zet het uit onder **Instellingen → Live woorden op de tablet** als de
laptop het niet bijhoudt.

**Volgen.** Tik bovenaan op de namen van de mensen met wie oma praat (er komt een ✓).
Hun tekst blijft groot; wat anderen zeggen wordt klein en lichter. Niemand gekozen
betekent: iedereen groot.

**Meedoen.** Begint iemand te praten die 20 s of langer stil was, dan verschijnt
bovenaan groot "*Naam* doet mee" in zijn kleur, en trilt de tablet als die dat kan
(Android; iPad niet). Tik op de melding om die persoon meteen te volgen.

### Overspraakfilter

Een dasspeldmicrofoon hoort de buurman ook, alleen zachter. Zonder filter komt
diens zin op het scherm in de verkeerde kleur, of midden in je eigen zin. Het
filter (standaard aan, uit te zetten onder **Instellingen**) werkt in drie lagen:

1. **Per moment (elke 10 ms), vóór spraakdetectie en model.** Is een andere zender
   op dat moment duidelijk luider, dan is wat deze microfoon hoort de buurman en
   wordt dat stukje 40 dB gedempt. Zitten mensen zo dicht bij elkaar dat het
   niveauverschil klein is, dan vergelijkt het filter de golfvorm zelf: overspraak
   is hetzelfde geluid een paar milliseconden later, eigen spraak niet. De stem van
   de buurman opent zo geen zin meer op jouw microfoon en komt ook niet meer in je
   eigen zin terecht. Geen extra vertraging. (`src/bleed_gate.py`)
2. **Per zin (geluid):** een fragment dat na stap 1 nog steeds veel zachter is dan
   een andere zender die tegelijk sprak, gaat niet naar het model.
3. **Per zin (tekst):** leveren twee zenders in overlappende tijd dezelfde woorden
   op, dan blijft alleen de tekst van de luidste zender staan. Staat er in een
   langere zin een stuk van drie of meer woorden van de buurman, dan wordt alleen
   dat stuk eruit gehaald.

Praten twee mensen echt tegelijk, dan blijven beide zinnen staan: ieder is op de
eigen microfoon ongeveer even luid als de ander. Onder **Instellingen** staat
hoeveel er is weggefilterd. De modelcode is niet aangepast.

**Gemeten** met drie echte spraakopnames op een nagebootste tafel (ieder een eigen
microfoon, lek naar de buren met vertraging en kamergalm, 48 kHz). "Verkeerde stem"
is de tijd dat een microfoon de buurman luid genoeg hoort om er tekst van te maken
terwijl de drager zwijgt:

| Opstelling | Verkeerde stem, om de beurt praten | Eigen spraak behouden | Allemaal tegelijk: eigen spraak behouden |
| --- | --- | --- | --- |
| Ruim, 1 m (−12 dB) | 9,4 s → 0,0 s | 100 % | 93 % |
| Dicht, 60 cm (−8 dB) | 19,3 s → 0,0 s | 100 % | 91 % |
| Schouder aan schouder (−5 dB) | 24,7 s → 0,5 s | 100 % | 88 % |
| Dicht, harde en zachte stemmen | 16,1 s → 0,0 s | 100 % | 92 % |

Zwakke plek: praten drie mensen tegelijk en zit een zachte prater tussen twee luide,
dan gaat van die zachte stem ongeveer de helft verloren. Dat is een nagebootste
tafel; de DJI-zenders bewerken het geluid zelf ook, dus controleer het met een
eigen opname:

```powershell
# 1. Neem een minuut op van de DJI-ontvanger waarin iedereen om de beurt en door
#    elkaar praat (live app eerst sluiten), en laat het filter erop los:
.\.venv\Scripts\python.exe -m src.crosstalk_eval --record 60
# 2. Dezelfde meting als in de tabel, met eigen losse stemopnames:
.\.venv\Scripts\python.exe -m src.crosstalk_eval --simulate a.wav b.wav c.wav
```

De eerste opdracht schrijft `recordings\overspraak-test.wav` en
`recordings\overspraak-test-gefilterd.wav` en toont per kanaal hoeveel is
gedempt. Luister een kanaal terug: je hoort alleen nog de drager van die zender.

## Wat er al staat

- microfoonlijst, toestemmingscontrole, niveaumeter en clippingwaarschuwing;
- opname als 16-kHz mono 16-bit PCM-WAV;
- één gedeelde Vosk-codepad voor Small en LGraph;
- `whisper.cpp` Base Q5-adapter met Nederlands/transcriptiemodus;
- ongewijzigde offline benchmarkinput, warm-up en drie meetruns;
- concurrency 1, 2 en 4 met clusterbrede CPU/RSS-meting;
- aparte bijna-live baseline: Vosk in 200-ms-blokken, Whisper in niet-overlappende
  vensters van 5 seconden;
- WER, CER, weglatingen, kritieke-woordenrecall, stiltehallucinaties, Engelse
  insluipsels en eenvoudige leesbaarheidsvelden;
- JSON en CSV per run plus een gegenereerd Markdownrapport;
- unit-tests voor audioformaat, normalisatie, foutmeting en aggregatie.

## Alles met één script uitvoeren

Vanuit deze map voert dit commando installatie, modelcontrole, de offline
1/2/4-streammatrix, de bijna-live test en het rapport uit:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\run-all-benchmarks.ps1
```

Een korte technische controle zonder de lange bijna-live test:

```powershell
.\scripts\run-all-benchmarks.ps1 -Quick
```

Na een succesvolle installatie kun je downloads overslaan met `-SkipSetup`. Met
`-SkipNearLive` voer je wel alle kwaliteit- en vier-streamtests uit, maar niet de
realtime afgespeelde latencytest.

## 1. Python 3.11 installeren

Gebruik 64-bit Python 3.11. Controleer daarna:

```powershell
py -3.11 --version
```

Maak vanuit deze map de geïsoleerde omgeving:

```powershell
py -3.11 -m venv .venv
Set-ExecutionPolicy -Scope Process Bypass
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Alle Python-afhankelijkheden zijn exact vastgezet in `requirements.txt`. De
benchmark meldt een waarschuwing als een andere Python-minorversie actief is.

## 2. Exacte modellen en runtime eenmalig ophalen

```powershell
.\scripts\setup-models.ps1
python -m src.verify --hashes
```

Het script hergebruikt bestaande downloads en schrijft na afloop
`models/manifest.local.json` met uiteindelijke bron-URL, upstreamversie/commit,
bestandsgrootte, lokale locatie en zelf berekende SHA-256. Dit lokale manifest,
de downloads en uitgepakte modellen worden niet gecommit.

Vastgezette bronnen:

- Vosk Small en LGraph: het officiële [Vosk-modeloverzicht](https://alphacephei.com/vosk/models);
- Vosk API 0.3.45: [officiële Vosk-repository](https://github.com/alphacep/vosk-api);
- `whisper.cpp` runtime `b5454`, commit `d1be6fd`: [officiële releases](https://github.com/ggml-org/whisper.cpp/releases);
- meertalig `ggml-base-q5_1.bin`: de in het plan vastgezette [Hugging Face-commit](https://huggingface.co/ggerganov/whisper.cpp/blob/f281eb45af861ab5e5297d23694b7d46e090c02c/ggml-base-q5_1.bin).

LGraph is `CC-BY-NC-SA` en mag niet automatisch als commerciële productkeuze
worden behandeld. Het rapport past die licentiebeperking toe na de technische
vergelijking.

## 3. Microfoon controleren en testset opnemen

```powershell
python -m src.capture --list-devices
python -m src.capture --session baseline --name short_yes_01 --duration 5 `
  --speaker adult-a --category short-answer --critical-word ja --consent
```

Zonder `--consent` start geen opname. Zonder `--reference` vraagt de CLI na de
opname om de letterlijk uitgesproken tekst. Privé-audio en referenties komen in
genegeerde mappen:

```text
recordings/baseline/*.wav
references/private/baseline/*.txt
references/private/baseline/manifest.json
```

Volg [references/TESTSET.md](references/TESTSET.md) voor de categorieën, stilteclip,
kritieke woorden, twee sprekers en de gewenste 15–25 minuten. Luister alle clips
na en corrigeer de handmatige referenties vóór de benchmark. Gebruik per bestand
één spreker.

## 4. Rooktest

Deze stap laat alle routes exact dezelfde eerste WAV verwerken:

```powershell
python -m src.smoke --manifest references/private/baseline/manifest.json
```

Een lege stilteclip is geen geschikte rooktest; kies desnoods expliciet een
spraakclip met `--clip care_01`.

## 5. Eerlijke offline benchmark

Voer de hoofdmeting aan netvoeding uit met hetzelfde energieprofiel en zonder zware
achtergrondtaken:

```powershell
python -m src.benchmark --manifest references/private/baseline/manifest.json --concurrency 1 --repetitions 3
python -m src.benchmark --manifest references/private/baseline/manifest.json --concurrency 2 --repetitions 3
python -m src.benchmark --manifest references/private/baseline/manifest.json --concurrency 4 --repetitions 3
```

Iedere worker laadt een eigen model en voert eerst één ongemeten warm-up uit. Bij
Whisper wordt het aantal threads per worker automatisch begrensd tot ongeveer het
aantal logische cores gedeeld door de concurrency. De gemeten transcripties
bevatten koude model-laadtijd waar de runtime die rapporteert; Vosk-laadtijd wordt
apart rond de modelconstructie gemeten.

## 6. Aparte bijna-live baseline

```powershell
python -m src.benchmark --manifest references/private/baseline/manifest.json `
  --mode near-live --concurrency 1 --repetitions 3
```

Deze cijfers blijven gescheiden van offline throughput. Vosk registreert de eerste
gewijzigde partial en de uiteindelijke tekst. Whisper wacht per venster op vijf
seconden audio, transcribeert het venster en publiceert dat als definitief. De
vensters overlappen niet, zodat de baseline geen dubbele overlapwoorden kan maken.
Een later getunede vensterstrategie hoort in nieuwe resultaten en mag deze baseline
niet overschrijven.

## 7. Rapport genereren

```powershell
python -m src.report
```

Het rapport gebruikt per opnamesessie en per engine/mode/concurrency de nieuwste
run. Kies een sessie om te voorkomen dat laptop- en DJI-opnamen worden gemengd:

```powershell
python -m src.report --session dji_mini_baseline `
  --output results/ALL_MODELS_DJI_MINI_BASELINE_REPORT.md
```

Het schrijft:

- `results/BENCHMARK_REPORT.md`;
- `results/benchmark-results.csv`;
- ongewijzigde JSON/CSV per run in `results/raw/`.

De beslissing past eerst harde grenzen uit `config/benchmark.json` toe. Alleen
daarna wordt de richtweging 50% kwaliteit, 25% vier-streamdoorvoer, 15% bijna-live
latency en 10% resources gebruikt. Ruwe cijfers blijven altijd zichtbaar.

## Tests en schone installatiecontrole

De kern-tests hebben geen modeldownload of microfoon nodig:

```powershell
python -m unittest discover -s tests -v
python -m src.system_info
python -m src.verify --hashes
```

Voor een schone controle verwijder je alleen de lokale `.venv`, maak je die opnieuw
met de commando’s uit stap 1 en voer je tests, `src.verify` en `src.smoke` opnieuw
uit. Modellen hoeven niet opnieuw te worden gedownload.

## Meetdefinities en aandachtspunten

- `RTF = verwerkingstijd / audiolengte`; elke langdurige stream moet `< 1,0` zijn.
- CPU kan boven 100% uitkomen omdat het verbruik over alle logische cores wordt
  opgeteld; fysieke en logische core-aantallen staan in elk resultaat.
- Getallen worden voor WER/CER naar Nederlandse woorden genormaliseerd;
  interpunctie en hoofdletters tellen niet mee in de kern-WER.
- CPU/RSS van Whisper omvat het gestarte `whisper-cli`-proces; clusterwaarden bij
  concurrency omvatten parent en alle workers/afstammelingen.
- De vier-workerproef test compute, niet de opnamebetrouwbaarheid van een echte
  vierkanaals ontvanger.
- Energieverbruik wordt niet verzonnen wanneer Windows geen betrouwbare meting
  biedt; netvoeding en het actieve energieprofiel worden waar mogelijk vastgelegd.

