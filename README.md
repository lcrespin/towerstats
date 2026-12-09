# TowerStats

Stats TowerFall Ascension : photos de soirée envoyées par le mod et historique de la Google Sheet (CSV publié), stockés dans SQLite.

## Fonctionnalités

- Sessions corrigées (minuit, today/total, modes Head Hunters / Respawn 3)
- Saisons + vue carrière, filtres (dates, groupe, session, mode)
- Classements : % victoires, Elo session, Elo match, K/D, groupes
- Live session, archives détaillées, records, fiches de combat
- Courbes d'évolution (scores, win rate, Elo)

## Données

- La feuille Google « TowerFallStat » est lue **en lecture seule** via son CSV publié.
- towerstats a sa propre base SQLite : un journal brut (jamais modifié) de chaque photo reçue,
  par le mod (`POST /api/snapshots`, signé) ou par l'import de la feuille, et des tables dérivées
  recalculables (`python -m src.cli rebuild`).
- Contrat avec le mod : `docs/ingest-contract.md`. Règles en vigueur : « v2 », qui reproduit
  le site lu depuis la feuille, avec chaque mode de jeu affiché à part (règle R3).
- `TOWERSTATS_SOURCE=csv|sqlite` choisit la source des pages (`csv` par défaut) ;
  `python -m src.cli compare` vérifie que les deux donnent le même résultat.

## Test en local

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q                 # tout (environ 1 min)
.\.venv\Scripts\python.exe -m pytest -q -m "not slow"   # rapide
```

Site sur la base locale :

```powershell
$env:TOWERSTATS_DB = "instance\towerstats.db"
.\.venv\Scripts\python.exe -m src.cli import-sheet
$env:TOWERSTATS_SOURCE = "sqlite"
.\.venv\Scripts\python.exe -m flask --app main:app run --port 8080
```

Ou `./run_local.sh` (bash) ; `functions-framework --target=display_stats --port=8080` reste possible.

## Déploiement

VPS derrière Caddy, Gunicorn et systemd : voir `docs/deploy-vps.md` et `deploy/`.
L'ancienne entrée Cloud Run (`display_stats`, functions-framework) est gardée pour l'instant :
`gcloud run deploy towerstats-git --source . --region europe-west1 --allow-unauthenticated`.

Après un changement de classes Tailwind : `scripts/build_tailwind.ps1` (génère `static/css/tailwind.css`).

## Structure

```
towerstats/
├── src/
│   ├── config.py           # Joueurs, couleurs, modes, URLs
│   ├── data_manager.py     # Fetch / filter / correct CSV
│   ├── db.py, ingest.py    # SQLite (journal, dérivées), ingestion commune
│   ├── snapshot_validation.py, signing.py, ingest_api.py  # POST /api/snapshots
│   ├── sheet_import.py, derive.py, store.py  # import feuille, règles v2, lecture
│   ├── cli.py, parity.py   # outils (clés, import, compare) et non-régression
│   ├── stats_manager.py    # Classements et payload template
│   ├── elo.py              # Elo session et Elo match
│   ├── page.py             # Contexte homepage
│   ├── seasons.py          # Saisons et HUD
│   ├── combat_profiles.py  # Badges / courbe soirée
│   ├── session_*.py        # Faits, archives, records
│   ├── live_session.py     # Session en cours
│   ├── messages.py         # Messages win/lose
│   ├── taglines.py         # Sous-titres
│   └── main.py             # Flask
├── main.py                 # Entrée Gunicorn / Cloud Run
├── templates/
├── static/                 # css, js, images
├── tests/
└── scripts/
```

## Configuration

URLs CSV et joueurs dans `src/config.py` (`CSV_URL`, `MESSAGES_CSV_URL`, `PLAYER_TO_COLOR`).
