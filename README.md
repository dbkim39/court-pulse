# Court Pulse

Private, client-side encrypted NBA box-score tracker and free-agent trend feed powered by **GitHub Actions** and **GitHub Pages**.

## How It Works

1. **Daily Pipeline (`scripts/build_feed.py`)** runs every morning via GitHub Actions:
   - Incrementally syncs NBA box scores, 14-day upcoming schedules, and injury statuses from ESPN's public JSON API.
   - Pulls live league rosters and standings from the official Fantrax `fxea` API (using `apiKey` in a `POST` JSON body — never in URLs or logs).
   - Computes configurable fantasy points (`7D`, `14D`, `3G`, `Season`), trend deltas, minutes surges, and semi-weekly period projections.
   - Encrypts the entire JSON payload with **AES-256-GCM** (`PBKDF2-HMAC-SHA256`, 210,000 iterations, random salt + IV per build) and writes only `docs/data/feed.enc.json`.
2. **Static Frontend (`docs/`)** decrypts `feed.enc.json` purely in your browser using the Web Crypto API. Zero plaintext league data is committed to git.

## Setup

### 1. Add GitHub Actions Secrets
Go to **Settings → Secrets and variables → Actions → New repository secret**:

| Secret | Required | Purpose |
|---|---|---|
| `SITE_PASSCODE` | **Yes** | Passcode used to encrypt/decrypt the daily feed |
| `FANTRAX_API_KEY` | Optional* | Free single-league API key from `fantrax.com/developer` |
| `FANTRAX_LEAGUE_ID` | Optional* | Your Fantrax league ID from the league URL |
| `LEAGUE_CONFIG_JSON` | Optional | Custom scoring weights, team filter, and season start date |

*\*Without Fantrax secrets, the site still runs and lets you drag-and-drop a Fantrax CSV export locally in the browser to filter rostered players.*

#### Example `LEAGUE_CONFIG_JSON`
```json
{
  "seasonStart": "2026-10-20",
  "myTeam": "Your Team Name",
  "scoring": {
    "pts": 1.0,
    "reb": 1.2,
    "ast": 1.5,
    "stl": 3.0,
    "blk": 3.0,
    "to": -1.0,
    "fgm": 0.0,
    "fga": 0.0,
    "ftm": 0.0,
    "fta": 0.0,
    "tpm": 0.5
  }
}
```

### 2. Enable GitHub Pages
Go to **Settings → Pages**:
- **Source:** Deploy from a branch
- **Branch:** `main`, Folder: `/docs`

*(Note: GitHub Pages on private repos requires GitHub Pro. Because all feed data is AES-256-GCM encrypted and all secrets stay in GitHub Actions Secrets, the repo can also be switched to public safely for free GitHub Pages.)*

### 3. Run Initial Sync
Go to **Actions → Daily Feed Update → Run workflow** to backfill the season and publish the first encrypted `docs/data/feed.enc.json`.
