# CLAUDE.md — S&P 500 Corporate Governance App

Bloomberg-style dark-theme app to visualize S&P 500 board governance, director cross-memberships, insider trading, and stock performance (2009–2025).

---

## Project Structure

```
member-lys/
├── sp500_*.csv              # Source data (5 files, up to 3 GB) — do not commit
├── governance.db            # Generated SQLite (~174 MB after slimming) — do not commit
├── pipeline/
│   ├── process.py           # ETL: DuckDB streaming + pandas → SQLite (run once, ~20-40 min)
│   ├── extract_person_ciks.py  # CIK enrichment: builds person_ciks table, 31% match rate
│   ├── slim_db.py           # Drops insider_transactions (~200 MB), runs VACUUM
│   └── requirements.txt     # duckdb, pandas, python-Levenshtein, tqdm
├── backend/
│   ├── main.py              # FastAPI REST API (8 endpoints + SEC API live transactions)
│   ├── db.py                # aiosqlite async connection — DB_PATH from env var
│   ├── requirements.txt     # fastapi, aiosqlite, uvicorn, httpx
│   ├── Dockerfile           # For Fly.io deployment
│   ├── fly.toml             # Fly.io config (app: member-lys-api, region: lhr)
│   └── .env.example         # Copy to .env and fill SEC_API_KEY
└── frontend/
    ├── src/
    │   ├── App.jsx           # React Router: Home / CompanyDashboard / DirectorProfile
    │   ├── pages/
    │   │   ├── Home.jsx               # Company typeahead search + stats
    │   │   ├── CompanyDashboard.jsx   # Board table, price chart, personnel changes
    │   │   └── DirectorProfile.jsx    # Board seats, multi-price overlay, transactions
    │   └── components/
    │       ├── PriceChart.jsx         # Single-ticker Recharts LineChart (downsampled)
    │       ├── MultiPriceChart.jsx    # Multi-ticker overlay with tenure shading
    │       ├── BoardMemberList.jsx    # Responsive table with clickable director links
    │       └── TransactionsTable.jsx  # Paginated insider trades (50/page, live SEC API)
    ├── vercel.json            # Rewrites /api/* → https://member-lys-api.fly.dev
    ├── package.json
    ├── vite.config.js         # Proxies /api → localhost:8000 (dev only)
    ├── tailwind.config.js
    └── index.html
```

---

## Pipeline Run Order (one-time setup)

```bash
cd member-lys

# Step 1 — Build governance.db from raw CSVs (~20-40 min)
pip install -r pipeline/requirements.txt
python pipeline/process.py

# Step 2 — Build person_ciks table + improve CIK match rate (31% vs original 1%)
python pipeline/extract_person_ciks.py

# Step 3 — Drop insider_transactions table, VACUUM (~174 MB result)
python pipeline/slim_db.py
```

After these three steps, `governance.db` contains:
- `companies` (500 rows)
- `persons` (17,872 rows — 31% have a resolved SEC CIK)
- `person_ciks` (9,650 rows — unique Form-4 filer CIKs per company for 2025)
- `director_appearances` (108,944 rows)
- `personnel_changes` (722 rows)
- `daily_prices` (2,009,892 rows)

Insider transactions are no longer stored locally — fetched live from sec-api.io.

---

## Local Development

### Backend
```bash
cd member-lys/backend
pip install -r requirements.txt

# Set SEC API key (required for insider transaction endpoint)
export SEC_API_KEY="your_key_here"

uvicorn main:app --reload --host 0.0.0.0 --port 8000
```
Runs at http://localhost:8000. Health check: http://localhost:8000/health

### Frontend
```bash
cd member-lys/frontend
npm install
npm run dev
```
Runs at http://localhost:5173. Vite proxies `/api/*` → `localhost:8000` automatically.

---

## Deployment (Production)

| Layer | Service | URL |
|-------|---------|-----|
| Frontend | Vercel (free) | https://board-governance.vercel.app |
| Backend | Fly.io (shared-cpu-1x 256MB, lhr) | https://member-lys-api.fly.dev |
| DB volume | Fly.io 1GB persistent volume | mounted at /data/governance.db |

### Re-deploying backend
```bash
cd member-lys/backend
flyctl deploy --app member-lys-api
```

### Re-deploying frontend
```bash
cd member-lys/frontend
npx vercel --prod
```

### Uploading a new governance.db to Fly.io
```bash
# Must use PowerShell to avoid Git Bash path mangling
powershell.exe -Command "flyctl ssh sftp put 'C:\path\to\governance.db' '/data/governance.db' --app member-lys-api"
flyctl machine restart <machine-id> --app member-lys-api
```

### Fly.io secrets
```bash
flyctl secrets set SEC_API_KEY="..."
flyctl secrets set CORS_ORIGINS="https://board-governance.vercel.app"
```

---

## Tech Stack

| Layer | Tech |
|-------|------|
| ETL | Python 3.12 + DuckDB 1.2 (streaming) + pandas (personnel CSV) |
| Database | SQLite WAL — `governance.db` (~174 MB, no insider_transactions) |
| Backend | FastAPI 0.115 + aiosqlite 0.20 + httpx 0.27 |
| Insider Transactions | sec-api.io REST API (live, by reportingOwner CIK) |
| Frontend | React 19 + Vite 6 + Tailwind CSS 3 + Recharts 2 + React Router 7 |

---

## API Endpoints

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/companies` | 500 companies, cached in memory at startup |
| GET | `/api/companies/{ticker}` | Company + current board + 20 recent personnel changes |
| GET | `/api/companies/{ticker}/prices` | `[(date, price)]` tuples |
| GET | `/api/companies/{ticker}/network` | Board network graph (nodes + links) |
| GET | `/api/directors/{person_id}` | Profile + all appearances (current + historical) |
| GET | `/api/directors/{person_id}/prices` | `{ ticker: [(date, price)] }` multi-company |
| GET | `/api/directors/{person_id}/transactions` | Live from SEC API, paginated (`?page=0&page_size=50`) |
| GET | `/api/search?q=` | Up to 20 fuzzy matches (client-side filter over cache) |
| GET | `/health` | `{"status": "ok", "db": "..."}` |

---

## Database Schema

### `companies` (500 rows)
Source: `sp500_with_paid_metadata.csv`

### `persons` (17,872 rows)
Unique directors resolved by name normalization.
- `reporting_owner_cik` — SEC Form-4 filer CIK (31% match rate after `extract_person_ciks.py`)
- `match_confidence` — `exact | fuzzy | dynamic | unmatched`

### `person_ciks` (9,650 rows)  ← NEW
Built by `extract_person_ciks.py` from 2025 insider_transactions data.
Unique `(reporting_owner_cik, issuer_cik)` pairs. Used for:
1. Pre-computing director→CIK mappings (company-context-aware name matching)
2. Runtime fallback CIK lookup in `_find_cik_for_director()`

### `director_appearances` (108,944 rows)
Source: `sp500_historical_directors.csv`
`is_current = 1` on the most recent `Filed_At` per (person, company) pair.

### `personnel_changes` (722 rows)
Source: `sp500_all_fields_item502.csv` — pandas with `on_bad_lines='skip'`

### `daily_prices` (2,009,892 rows)
Source: `sp500_daily_prices_2009_2025.csv`
PRIMARY KEY: `(date, ticker)`

### ~~`insider_transactions`~~ — DROPPED
Was 586K rows (~200 MB). Now fetched live from sec-api.io using director's CIK.
The SEC API response structure: one object per Form 4 filing, with transactions
nested in `nonDerivativeTable.transactions[]` and `derivativeTable.transactions[]`.

---

## CIK Matching (Director → SEC Identity)

The key challenge: `director_appearances` has names only; insider transactions need a CIK.

### Strategy (pipeline/extract_person_ciks.py)
1. Extract unique `(reporting_owner_cik, issuer_cik)` pairs from 2025 Form-4 filings
2. For each unmatched director, compare their name only against filers for the **same company**
3. Sort name tokens before Levenshtein (`"andrea jung"` == `"jung andrea"`) — fixes LASTNAME FIRSTNAME format in SEC filings
4. Threshold: distance ≤ 2 for exact/fuzzy match

**Result: 31.2% match rate (5,571/17,872) vs 1.1% before**

### Runtime fallback (backend/main.py `_find_cik_for_director`)
For directors not pre-matched, the backend queries `person_ciks` at request time using last-name LIKE filter + Levenshtein on the same-company constraint.

---

## Name Normalization
Applied to all director names and Form-4 owner names:
1. Unicode → ASCII (strip accents)
2. Lowercase
3. Strip suffixes: jr, sr, ii, iii, iv, esq, phd, md, cpa, mba, cfa, jd, llm, lld
4. Strip punctuation
5. Remove lone single-letter words (middle initials)
6. Collapse whitespace
7. **Sort tokens alphabetically before comparing** (handles LAST FIRST vs FIRST LAST)

---

## Design System (Bloomberg-style dark theme)
```
Background:  #0a0a0a
Cards:       #1a1a1a
Borders:     #2a2a2a
Accent cyan: #00d4ff
Text:        #f5f5f5
Muted:       #888888
Green:       #00c85a  (buys, independent)
Red:         #ff3b30  (sales)
Blue:        #4b9eff  (grants)
Monospace:   JetBrains Mono (numbers, tickers, dates)
```

---

## Known Quirks
- Personnel CSV has complex quoting and malformed lines — use pandas with `on_bad_lines='skip'`
- Price chart downsamples to ~500 points client-side for Recharts performance
- 69% of directors remain unmatched to a CIK (no Form-4 filing found for their companies in 2025). The runtime fallback in `_find_cik_for_director` may resolve some at query time.
- `is_current` in `director_appearances` reflects latest SEC filing, not necessarily today's board
- SEC API returns one object per Form 4 *filing*; each filing contains nested `nonDerivativeTable.transactions[]` and `derivativeTable.transactions[]` arrays — the backend unnests these into flat rows
- Fly.io `flyctl ssh sftp put` path mangling on Windows Git Bash: always run via `powershell.exe -Command` to avoid `/data/` being converted to a Windows path
