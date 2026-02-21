"""
S&P 500 Corporate Governance — FastAPI Backend
"""

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

import re
import unicodedata

from db import get_db, close_db, DB_PATH


# ---------------------------------------------------------------------------
# Name-matching helpers for dynamic CIK lookup (no extra dependencies)
# ---------------------------------------------------------------------------

def _simple_norm(name: str) -> str:
    """Normalise a raw name string the same way the ETL pipeline does."""
    name = unicodedata.normalize("NFKD", name)
    name = name.encode("ascii", "ignore").decode()
    name = name.lower()
    name = re.sub(r"\b(jr|sr|ii|iii|iv|phd|md|esq|cpa)\b\.?", "", name)
    name = re.sub(r"[^a-z\s]", "", name)
    # Remove isolated single-letter tokens (middle initials like "d", "c")
    name = re.sub(r"\b[a-z]\b", "", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    dp = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev = dp[:]
        dp[0] = i
        for j, cb in enumerate(b, 1):
            dp[j] = min(dp[j - 1] + 1, prev[j] + 1, prev[j - 1] + (0 if ca == cb else 1))
    return dp[-1]


async def _find_cik_for_director(db, person_id: int, name_normalized: str) -> str | None:
    """
    Dynamically look up the SEC CIK for a director by matching their last name
    against insider_transactions for companies they sit on.
    Caches the result in persons.reporting_owner_cik on success.
    """
    parts = (name_normalized or "").strip().split()
    last_name = parts[-1] if parts else ""
    if len(last_name) < 3:
        return None

    async with db.execute(
        "SELECT DISTINCT ticker FROM director_appearances WHERE person_id = ? AND is_current = 1",
        (person_id,),
    ) as cur:
        tickers = [r["ticker"] for r in await cur.fetchall()]

    for ticker in tickers:
        async with db.execute(
            """
            SELECT DISTINCT reporting_owner_cik, reporting_owner_name
            FROM insider_transactions
            WHERE issuer_ticker = ?
              AND (is_director = 1 OR is_officer = 1)
              AND LOWER(reporting_owner_name) LIKE ?
            LIMIT 30
            """,
            (ticker, f"%{last_name}%"),
        ) as cur:
            candidates = [row_to_dict(r) for r in await cur.fetchall()]

        if not candidates:
            continue

        def _sort_name(n: str) -> str:
            # Sort tokens alphabetically so "gorsky alex" == "alex gorsky"
            return " ".join(sorted(n.split()))

        best_cik, best_score = None, 999
        for c in candidates:
            norm = _simple_norm(c["reporting_owner_name"] or "")
            score = _levenshtein(_sort_name(norm), _sort_name(name_normalized or ""))
            if score < best_score:
                best_score, best_cik = score, c["reporting_owner_cik"]

        if best_cik and best_score <= 4:
            await db.execute(
                "UPDATE persons SET reporting_owner_cik = ?, match_confidence = 'dynamic' WHERE person_id = ?",
                (best_cik, person_id),
            )
            await db.commit()
            return best_cik

    return None

# ---------------------------------------------------------------------------
# Startup / shutdown
# ---------------------------------------------------------------------------
_companies_cache: list[dict] | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not DB_PATH.exists():
        raise RuntimeError(f"Database not found at {DB_PATH}. Run pipeline/process.py first.")
    await _warm_companies_cache()
    yield
    await close_db()


app = FastAPI(title="S&P 500 Governance API", version="1.0.0", lifespan=lifespan)

_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5173",
    # Add your Vercel URL here after the first deploy, e.g.:
    # "https://member-lys.vercel.app",
]

# Also accept any origins listed in the CORS_ORIGINS env var (comma-separated)
import os as _os
for _o in _os.environ.get("CORS_ORIGINS", "").split(","):
    if _o.strip():
        _CORS_ORIGINS.append(_o.strip())

app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_methods=["GET"],
    allow_headers=["*"],
)


async def _warm_companies_cache() -> None:
    global _companies_cache
    db = await get_db()
    async with db.execute(
        "SELECT cik, ticker, name, sector, industry, exchange, location FROM companies ORDER BY ticker"
    ) as cur:
        rows = await cur.fetchall()
    _companies_cache = [dict(r) for r in rows]


def row_to_dict(row) -> dict:
    return dict(row)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/companies")
async def list_companies() -> list[dict]:
    if _companies_cache is None:
        await _warm_companies_cache()
    return _companies_cache  # type: ignore


@app.get("/api/companies/{ticker}")
async def get_company(ticker: str) -> dict[str, Any]:
    """Company details + current board (from most recent SEC filing only)."""
    ticker = ticker.upper()
    db = await get_db()

    async with db.execute("SELECT * FROM companies WHERE ticker = ?", (ticker,)) as cur:
        company_row = await cur.fetchone()
    if not company_row:
        raise HTTPException(status_code=404, detail=f"Company '{ticker}' not found.")

    company = row_to_dict(company_row)

    # Use MAX(filed_at) so we get exactly the most recent filing's board — no duplicates
    async with db.execute(
        "SELECT MAX(filed_at) AS latest FROM director_appearances WHERE ticker = ?", (ticker,)
    ) as cur:
        row = await cur.fetchone()
    latest_filing = row["latest"] if row else None

    board = []
    if latest_filing:
        async with db.execute(
            """
            SELECT
                da.id,
                da.person_id,
                p.name_normalized,
                da.name_original,
                da.position,
                da.age,
                da.board_class,
                da.first_elected,
                da.is_independent,
                da.committees,
                da.filed_at,
                da.is_current,
                p.reporting_owner_cik,
                p.match_confidence
            FROM director_appearances da
            JOIN persons p ON p.person_id = da.person_id
            WHERE da.ticker = ? AND da.filed_at = ?
            ORDER BY da.name_original
            """,
            (ticker, latest_filing),
        ) as cur:
            board = [row_to_dict(r) for r in await cur.fetchall()]

    async with db.execute(
        """
        SELECT person_name, change_type, departure_type, positions, effective_date, filed_at
        FROM personnel_changes
        WHERE ticker = ?
        ORDER BY filed_at DESC
        LIMIT 20
        """,
        (ticker,),
    ) as cur:
        changes = [row_to_dict(r) for r in await cur.fetchall()]

    return {**company, "board": board, "board_as_of": latest_filing, "personnel_changes": changes}


@app.get("/api/companies/{ticker}/prices")
async def get_company_prices(ticker: str) -> list[tuple[str, float]]:
    ticker = ticker.upper()
    db = await get_db()
    async with db.execute(
        "SELECT date, price FROM daily_prices WHERE ticker = ? ORDER BY date", (ticker,)
    ) as cur:
        rows = await cur.fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail=f"No price data for '{ticker}'.")
    return [(r["date"], r["price"]) for r in rows]


@app.get("/api/companies/{ticker}/network")
async def get_company_network(ticker: str) -> dict:
    """
    Board member network graph.
    Nodes: focal company + directors + their other current-seat companies.
    Links: director <-> company edges.
    Companies colored by sector.
    """
    ticker = ticker.upper()
    db = await get_db()

    async with db.execute("SELECT name, sector FROM companies WHERE ticker = ?", (ticker,)) as cur:
        focal_row = await cur.fetchone()
    if not focal_row:
        raise HTTPException(status_code=404, detail=f"'{ticker}' not found.")

    focal = row_to_dict(focal_row)

    # Latest board for focal company
    async with db.execute(
        "SELECT MAX(filed_at) AS latest FROM director_appearances WHERE ticker = ?", (ticker,)
    ) as cur:
        row = await cur.fetchone()
    latest = row["latest"] if row else None

    if not latest:
        return {"nodes": [], "links": []}

    async with db.execute(
        """
        SELECT DISTINCT da.person_id, da.name_original, p.name_normalized
        FROM director_appearances da
        JOIN persons p ON p.person_id = da.person_id
        WHERE da.ticker = ? AND da.filed_at = ?
        """,
        (ticker, latest),
    ) as cur:
        directors = [row_to_dict(r) for r in await cur.fetchall()]

    nodes: dict[str, dict] = {}
    links: list[dict] = []

    nodes[ticker] = {
        "id": ticker, "type": "company",
        "label": focal["name"], "sector": focal["sector"], "ticker": ticker,
    }

    for d in directors:
        person_id = d["person_id"]
        dir_id = f"p_{person_id}"
        raw_name = (d["name_original"] or d["name_normalized"] or "").strip()
        display_name = " ".join(w.capitalize() for w in raw_name.lower().split())

        nodes[dir_id] = {
            "id": dir_id, "type": "director",
            "label": display_name, "person_id": person_id,
        }
        links.append({"source": dir_id, "target": ticker})

        # Other current seats (is_current = 1 from ETL, or latest per company)
        async with db.execute(
            """
            SELECT DISTINCT da.ticker, c.name, c.sector
            FROM director_appearances da
            LEFT JOIN companies c ON c.ticker = da.ticker
            WHERE da.person_id = ? AND da.is_current = 1 AND da.ticker != ?
            """,
            (person_id, ticker),
        ) as cur:
            other_seats = [row_to_dict(r) for r in await cur.fetchall()]

        for seat in other_seats:
            st = seat["ticker"]
            if not st:
                continue
            if st not in nodes:
                nodes[st] = {
                    "id": st, "type": "company",
                    "label": seat["name"] or st, "sector": seat["sector"], "ticker": st,
                }
            links.append({"source": dir_id, "target": st})

    return {"nodes": list(nodes.values()), "links": links}


@app.get("/api/directors/{person_id}")
async def get_director(person_id: int) -> dict[str, Any]:
    db = await get_db()

    async with db.execute("SELECT * FROM persons WHERE person_id = ?", (person_id,)) as cur:
        person_row = await cur.fetchone()
    if not person_row:
        raise HTTPException(status_code=404, detail=f"Person {person_id} not found.")

    person = row_to_dict(person_row)

    async with db.execute(
        """
        SELECT
            da.id, da.company_cik, da.ticker, da.name_original, da.position,
            da.age, da.board_class, da.first_elected, da.is_independent,
            da.committees, da.filed_at, da.is_current,
            c.name AS company_name, c.sector
        FROM director_appearances da
        LEFT JOIN companies c ON c.cik = da.company_cik
        WHERE da.person_id = ?
        ORDER BY da.is_current DESC, da.filed_at DESC
        """,
        (person_id,),
    ) as cur:
        appearances = [row_to_dict(r) for r in await cur.fetchall()]

    return {**person, "appearances": appearances}


@app.get("/api/directors/{person_id}/prices")
async def get_director_prices(person_id: int) -> dict[str, Any]:
    """
    Prices and board join dates for all current seats.
    Returns { prices: { ticker: [[date, price]] }, tenures: { ticker: first_elected } }
    """
    db = await get_db()

    async with db.execute(
        """
        SELECT DISTINCT da.ticker, da.first_elected
        FROM director_appearances da
        WHERE da.person_id = ? AND da.is_current = 1
        """,
        (person_id,),
    ) as cur:
        seat_rows = [row_to_dict(r) for r in await cur.fetchall()]

    if not seat_rows:
        return {"prices": {}, "tenures": {}}

    tenures = {r["ticker"]: r["first_elected"] for r in seat_rows}
    prices: dict[str, list] = {}
    for r in seat_rows:
        t = r["ticker"]
        async with db.execute(
            "SELECT date, price FROM daily_prices WHERE ticker = ? ORDER BY date", (t,)
        ) as cur:
            rows = await cur.fetchall()
        if rows:
            prices[t] = [(row["date"], row["price"]) for row in rows]

    return {"prices": prices, "tenures": tenures}


@app.get("/api/directors/{person_id}/transactions")
async def get_director_transactions(
    person_id: int,
    page: int = Query(0, ge=0),
    page_size: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    db = await get_db()

    async with db.execute(
        "SELECT reporting_owner_cik, name_normalized FROM persons WHERE person_id = ?", (person_id,)
    ) as cur:
        person_row = await cur.fetchone()

    if not person_row:
        return {"total": 0, "page": page, "page_size": page_size, "transactions": []}

    owner_cik = person_row["reporting_owner_cik"]

    # Dynamic CIK lookup if not already resolved
    if not owner_cik:
        owner_cik = await _find_cik_for_director(db, person_id, person_row["name_normalized"] or "")

    if not owner_cik:
        return {"total": 0, "page": page, "page_size": page_size, "transactions": []}

    offset = page * page_size

    async with db.execute(
        "SELECT COUNT(*) as cnt FROM insider_transactions WHERE reporting_owner_cik = ?", (owner_cik,)
    ) as cur:
        total = (await cur.fetchone())["cnt"]

    async with db.execute(
        """
        SELECT id, reporting_owner_name, issuer_cik, issuer_ticker,
               transaction_date, filed_at, form_type, transaction_code,
               security_title, shares, price_per_share, acquired_disposed,
               is_director, is_officer, officer_title, accession_no
        FROM insider_transactions
        WHERE reporting_owner_cik = ?
        ORDER BY transaction_date DESC, filed_at DESC
        LIMIT ? OFFSET ?
        """,
        (owner_cik, page_size, offset),
    ) as cur:
        transactions = [row_to_dict(r) for r in await cur.fetchall()]

    return {"total": total, "page": page, "page_size": page_size, "transactions": transactions}


@app.get("/api/search")
async def search(q: str = Query("", min_length=1)) -> list[dict]:
    if _companies_cache is None:
        await _warm_companies_cache()
    query = q.lower().strip()
    results = []
    for company in _companies_cache:  # type: ignore
        name = (company.get("name") or "").lower()
        tick = (company.get("ticker") or "").lower()
        if query in tick or query in name:
            results.append(company)
        if len(results) >= 20:
            break
    return results


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "db": str(DB_PATH)}
