# CLAUDE.md — S&P 500 Corporate Governance App

Bloomberg-style dark-theme app to visualize S&P 500 board governance, director cross-memberships, insider trading, and stock performance (2009–2025).

---

## Project Structure

```
member-lys/
├── sp500_*.csv              # Source data (5 files, up to 3 GB) — do not commit
├── governance.db            # Generated SQLite (~500 MB) — run pipeline first, do not commit
├── pipeline/
│   ├── process.py           # ETL: DuckDB streaming + pandas → SQLite
│   └── requirements.txt     # duckdb, pandas, python-Levenshtein, tqdm
├── backend/
│   ├── main.py              # FastAPI REST API (7 endpoints)
│   ├── db.py                # aiosqlite async connection (single persistent connection)
│   └── requirements.txt     # fastapi, aiosqlite, uvicorn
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
    │       └── TransactionsTable.jsx  # Paginated insider trades (50/page)
    ├── package.json
    ├── vite.config.js         # Proxies /api → localhost:8000
    ├── tailwind.config.js
    └── index.html
```

---

## Commands

### 1. Run ETL pipeline (one-time, ~20–40 min)
```bash
cd member-lys
pip install -r pipeline/requirements.txt
python pipeline/process.py
```
Generates `governance.db`. Must exist before starting backend.

### 2. Start backend
```bash
cd member-lys/backend
pip install -r requirements.txt
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```
Runs at http://localhost:8000. Health check: http://localhost:8000/health

### 3. Start frontend
```bash
cd member-lys/frontend
npm install
npm run dev
```
Runs at http://localhost:5173. Vite proxies `/api/*` → backend automatically.

---

## Tech Stack

| Layer | Tech |
|-------|------|
| ETL | Python 3.12 + DuckDB 1.2 (streaming) + pandas (personnel CSV) |
| Database | SQLite (WAL mode) — `governance.db` |
| Backend | FastAPI 0.115 + aiosqlite 0.20 |
| Frontend | React 19 + Vite 6 + Tailwind CSS 3 + Recharts 2 + React Router 7 |

---

## API Endpoints

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/companies` | 503 companies, cached in memory at startup |
| GET | `/api/companies/{ticker}` | Company + current board + 20 recent personnel changes |
| GET | `/api/companies/{ticker}/prices` | `[(date, price)]` tuples |
| GET | `/api/directors/{person_id}` | Profile + all appearances (current + historical) |
| GET | `/api/directors/{person_id}/prices` | `{ ticker: [(date, price)] }` multi-company |
| GET | `/api/directors/{person_id}/transactions` | Paginated (`?page=0&page_size=50`) |
| GET | `/api/search?q=` | Up to 20 fuzzy matches (client-side filter over cache) |
| GET | `/health` | `{"status": "ok", "db": "..."}` |

---

## Database Schema

### `companies` (503 rows)
Source: `sp500_with_paid_metadata.csv` (columns: `cik, ticker, name, sector, industry, sic, exchange, location`)

### `persons`
Unique directors resolved by name normalization. `reporting_owner_cik` matched via SEC insider trading CIK lookup. `match_confidence`: `exact | fuzzy | unmatched`.

### `director_appearances` (~109K rows)
Source: `sp500_historical_directors.csv`
Actual CSV columns: `Ticker, Filed_At, Form_Type, Name, Position, Age, Class, First_Elected, Is_Independent, Committees, Qualifications`
`is_current = 1` set on the most recent `Filed_At` per (person, company) pair.

### `insider_transactions` (~2.1M rows)
Source: `sp500_insider_trading_2009_2025.csv` — filtered to `Record_Type = 'Transaction'` (not 'Trade')
Key actual columns: `id, reportingOwner_name, reportingOwner_cik, issuer_cik, issuer_tradingSymbol, transaction_transactionDate, filedAt, transaction_coding_formType, transaction_coding_code, transaction_securityTitle, transaction_amounts_shares, transaction_amounts_pricePerShare, transaction_amounts_acquiredDisposedCode, reportingOwner_relationship_isDirector, reportingOwner_relationship_isOfficer, reportingOwner_relationship_officerTitle, accessionNo`

### `personnel_changes`
Source: `sp500_all_fields_item502.csv` — read with pandas (complex CSV quoting)
Actual CSV columns: `id, accessionNo, filedAt, periodOfReport, formType, cik, ticker, companyName, personnelChange_type, personnelChange_departureType, personnelChange_effectiveDate, personnelChange_positions, personnelChange_reason, personnelChange_person_name, personnelChange_person_age, personnelChange_person_background`

### `daily_prices` (~2M rows)
Source: `sp500_daily_prices_2009_2025.csv` (columns: `date, Ticker, Price`)
PRIMARY KEY: `(date, ticker)`

---

## Name Normalization (for director CIK matching)
Applied to all director names and insider trading owner names:
1. Unicode → ASCII (strip accents)
2. Lowercase
3. Strip suffixes: jr, sr, ii, iii, iv, esq, phd, md, cpa, mba, cfa, jd, llm, lld
4. Strip punctuation
5. Remove lone single-letter words (middle initials)
6. Collapse whitespace

CIK match: exact first, then Levenshtein ≤ 2 fuzzy fallback.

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
- Director transactions require a matched `reporting_owner_cik`; actual match rate ~1% — most directors in `sp500_historical_directors.csv` didn't file Form 4 as isDirector=True. The `insider_transactions` table still has 586K trade rows accessible by `reporting_owner_cik` directly; the person→CIK link is the weak point
- `is_current` in `director_appearances` reflects latest SEC filing, not necessarily today's board
