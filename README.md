# S&P 500 Corporate Governance App

Bloomberg-style dark-theme visualization of S&P 500 board governance, director cross-memberships, insider trading, and stock performance (2009–2025).

## Quick Start

### Step 1 — Run the ETL pipeline (one-time, ~20–40 min)
```bash
cd member-lys
pip install -r pipeline/requirements.txt
python pipeline/process.py
```
Outputs `governance.db` (~500 MB SQLite file).

### Step 2 — Start the API backend
```bash
pip install -r backend/requirements.txt
cd backend
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```
API available at http://localhost:8000

### Step 3 — Start the frontend
```bash
cd frontend
npm install
npm run dev
```
App available at http://localhost:5173

---

## Architecture

```
member-lys/
├── sp500_*.csv              # Source data (5 files, up to 3 GB)
├── governance.db            # Generated SQLite (run pipeline first)
├── pipeline/
│   ├── process.py           # ETL: DuckDB streaming → SQLite
│   └── requirements.txt
├── backend/
│   ├── main.py              # FastAPI REST API
│   ├── db.py                # aiosqlite async connection
│   └── requirements.txt
└── frontend/
    ├── src/
    │   ├── pages/           # Home, CompanyDashboard, DirectorProfile
    │   └── components/      # PriceChart, MultiPriceChart, BoardMemberList, TransactionsTable
    └── package.json
```

## API Endpoints

| Endpoint | Description |
|----------|-------------|
| `GET /api/companies` | All 503 companies (cached at startup) |
| `GET /api/companies/{ticker}` | Company + current board + personnel changes |
| `GET /api/companies/{ticker}/prices` | Full price history |
| `GET /api/directors/{person_id}` | Director profile + all board seats |
| `GET /api/directors/{person_id}/prices` | Multi-company price overlay |
| `GET /api/directors/{person_id}/transactions` | Paginated insider trades |
| `GET /api/search?q=` | Fuzzy company search |

## Tech Stack

- **ETL**: Python + DuckDB (streams 3 GB CSV without RAM issues)
- **Database**: SQLite (WAL mode) — `governance.db`
- **Backend**: FastAPI + aiosqlite
- **Frontend**: React 19 + Vite 7 + Tailwind CSS + Recharts
