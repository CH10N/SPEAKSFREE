# Repo privé maken en `main` beschermen

Stand 20-12-2026. Snelle opzet, na kerst herzien.

## 1. Origineel van de broer privé

- Als de broer `Helemaalkierewiet/SPEAKSFREE` privé zet, wordt de openbare fork `CH10N/speaksfree` losgekoppeld en **blijft die openbaar**. Privé zetten van het origineel maakt onze code dus niet privé.
- Laat hem ook nakijken: geen sleutels of wachtwoorden in de geschiedenis, en wie er schrijfrechten heeft.

## 2. Eigen privé repo maken

1. github.com → **+** → **Import repository**. Bron: `https://github.com/CH10N/speaksfree`. Naam bijv. `speaksfree-pro`, kies **Private**.
2. Controleer dat alle branches en de map `.github/workflows` er staan.
3. Lokaal de koppeling omzetten (in `C:\Users\House\Documents\Claude\speaksfree-tablet`):
   ```
   git remote set-url origin https://github.com/CH10N/<nieuwe-naam>.git
   git fetch origin
   ```
4. Geef Claude toegang tot het nieuwe repo (Claude GitHub-app → repo toevoegen) en zet het in de projectinstellingen.
5. Pas als het nieuwe repo werkt: oude openbare fork `CH10N/speaksfree` verwijderen (Settings → Danger Zone → Delete) of eerst archiveren. Let op: wat al openbaar was, kan door anderen gekopieerd zijn.

## 3. `main` beschermen

- **Let op, kosten:** op een gratis GitHub-account werken branch-regels (rulesets en branch protection) alleen op openbare repo's. Voor een privé repo is **GitHub Pro** nodig (ongeveer $4 per maand). Zonder Pro draait CI wel, maar dwingt GitHub niets af; dan is het een afspraak (zie `CLAUDE.md`).
- Met Pro: repo → **Settings → Rules → Rulesets → New branch ruleset**:
  1. Naam `main`, Enforcement **Active**.
  2. Target branches: **Include default branch**.
  3. Aanvinken: **Restrict deletions**, **Block force pushes**.
  4. **Require a pull request before merging** (required approvals 0, omdat je alleen werkt).
  5. **Require status checks to pass** → **Add checks** → kies `tests` (verschijnt pas nadat CI één keer heeft gedraaid). Vink **Require branches to be up to date** aan.
  6. Bypass list: leeg laten, of jezelf toevoegen voor noodgevallen.
  7. **Create**.
- Werkwijze daarna: werk op een branch, open een pull request, merge als `tests` groen is.

## 4. CI/CD

- **CI:** `.github/workflows/ci.yml` draait de tests bij elke push en pull request (Ubuntu, Python 3.11). Gratis tegoed privé: 2000 minuten per maand; een run duurt een paar minuten.
- **CD:** niet nodig, het is een lokale Windows-app. Een tag `v0.1.0` pushen maakt een zip als GitHub-release (`release.yml`).
