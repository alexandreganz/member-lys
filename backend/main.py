"""
S&P 500 Corporate Governance — FastAPI Backend
"""

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

import re
import unicodedata
import os

import httpx

from db import get_db, close_db, DB_PATH


# ---------------------------------------------------------------------------
# SEC API config
# ---------------------------------------------------------------------------
SEC_API_KEY  = os.environ.get("SEC_API_KEY", "")
SEC_API_URL  = "https://api.sec-api.io/insider-trading"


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
    name = re.sub(r"\b[a-z]\b", "", name)   # remove lone single-letter initials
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
    Runtime fallback: look up the SEC CIK for a director by matching their
    last name against the person_ciks table (2025 Form-4 filers, grouped by
    company).  Much more reliable than the old global search because we
    constrain candidates to companies the director actually sits on.

    Caches the result in persons.reporting_owner_cik on success.
    """
    parts = (name_normalized or "").strip().split()
    last_name = parts[-1] if parts else ""
    if len(last_name) < 3:
        return None

    # Companies this director is associated with
    async with db.execute(
        "SELECT DISTINCT ticker FROM director_appearances WHERE person_id = ? AND is_current = 1",
        (person_id,),
    ) as cur:
        tickers = [r["ticker"] for r in await cur.fetchall()]

    for ticker in tickers:
        async with db.execute(
            """
            SELECT DISTINCT reporting_owner_cik, reporting_owner_name, name_normalized
            FROM person_ciks
            WHERE issuer_ticker = ?
              AND LOWER(reporting_owner_name) LIKE ?
            LIMIT 30
            """,
            (ticker, f"%{last_name}%"),
        ) as cur:
            candidates = [row_to_dict(r) for r in await cur.fetchall()]

        if not candidates:
            continue

        best_cik, best_score = None, 999
        for c in candidates:
            # Prefer pre-computed normalised name; fall back to on-the-fly normalisation
            norm = c.get("name_normalized") or _simple_norm(c["reporting_owner_name"] or "")
            score = _levenshtein(norm, name_normalized or "")
            if score < best_score:
                best_score, best_cik = score, c["reporting_owner_cik"]

        if best_cik and best_score <= 3:
            await db.execute(
                "UPDATE persons SET reporting_owner_cik = ?, match_confidence = 'dynamic' WHERE person_id = ?",
                (best_cik, person_id),
            )
            await db.commit()
            return best_cik

    return None


# ---------------------------------------------------------------------------
# SEC API — live transaction fetch
# ---------------------------------------------------------------------------

async def _fetch_sec_transactions(owner_cik: str, page: int, page_size: int) -> dict[str, Any]:
    """
    Call the SEC API insider-trading endpoint and normalise the response.

    The API returns one object per Form 4 *filing*, each containing nested
    nonDerivativeTable.transactions[] and derivativeTable.transactions[].
    We unnest those into a flat list matching the shape the frontend expects.
    """
    if not SEC_API_KEY:
        return {
            "total": 0, "page": page, "page_size": page_size,
            "transactions": [],
            "error": "SEC_API_KEY env var not set",
        }

    payload = {
        "query": f"reportingOwner.cik:{owner_cik}",
        "from": str(page * page_size),
        "size": str(min(page_size, 50)),   # API max is 50
    }

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            SEC_API_URL,
            json=payload,
            headers={"Authorization": SEC_API_KEY},
        )
        resp.raise_for_status()
        data = resp.json()

    # total is { "value": N, "relation": "eq" }
    total_raw = data.get("total", 0)
    total = total_raw.get("value", 0) if isinstance(total_raw, dict) else int(total_raw)

    transactions = []
    # Each item in "transactions" is a Form 4 filing; unnest the actual rows
    for filing in data.get("transactions", []):
        issuer = filing.get("issuer", {}) or {}
        owner  = filing.get("reportingOwner", {}) or {}
        rel    = (owner.get("relationship", {}) or {})

        base = {
            "reporting_owner_name": owner.get("name", ""),
            "issuer_cik":           issuer.get("cik", ""),
            "issuer_ticker":        issuer.get("tradingSymbol", ""),
            "issuer_name":          issuer.get("name", ""),
            "filed_at":             filing.get("filedAt", ""),
            "form_type":            filing.get("documentType", ""),
            "is_director":          rel.get("isDirector", False),
            "is_officer":           rel.get("isOfficer", False),
            "officer_title":        rel.get("officerTitle", ""),
            "accession_no":         filing.get("accessionNo", ""),
        }

        nd = (filing.get("nonDerivativeTable") or {}).get("transactions") or []
        dv = (filing.get("derivativeTable") or {}).get("transactions") or []

        for i, tx in enumerate(nd + dv):
            amounts = tx.get("amounts", {}) or {}
            coding  = tx.get("coding", {}) or {}
            transactions.append({
                **base,
                "id":               f"{filing.get('id', '')}_{i}",
                "transaction_date": tx.get("transactionDate", ""),
                "transaction_code": coding.get("code", ""),
                "security_title":   tx.get("securityTitle", ""),
                "shares":           amounts.get("shares"),
                "price_per_share":  amounts.get("pricePerShare"),
                "acquired_disposed": amounts.get("acquiredDisposedCode", ""),
            })

    return {"total": total, "page": page, "page_size": page_size, "transactions": transactions}


# ---------------------------------------------------------------------------
# Startup / shutdown
# ---------------------------------------------------------------------------
_companies_cache: list[dict] | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    if DB_PATH.exists():
        await _warm_companies_cache()
    else:
        # DB not yet uploaded to the volume — start anyway so health checks pass.
        # API endpoints will return 503 until the DB is present and the app restarts.
        print(f"WARNING: DB not found at {DB_PATH}. Upload governance.db to /data/ and restart.")
    yield
    await close_db()


app = FastAPI(title="S&P 500 Governance API", version="1.0.0", lifespan=lifespan)

_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5173",
]

for _o in os.environ.get("CORS_ORIGINS", "").split(","):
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
    if not DB_PATH.exists():
        raise HTTPException(status_code=503, detail="Database not yet available. Upload governance.db to /data/.")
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
    page_size: int = Query(50, ge=1, le=50),
) -> dict[str, Any]:
    """
    Returns insider transactions for a director sourced live from the SEC API.
    Transactions include filings for ALL companies (not just S&P 500) because
    we look up by the director's unique CIK, not by company.
    """
    db = await get_db()

    async with db.execute(
        "SELECT reporting_owner_cik, name_normalized FROM persons WHERE person_id = ?",
        (person_id,),
    ) as cur:
        person_row = await cur.fetchone()

    if not person_row:
        return {"total": 0, "page": page, "page_size": page_size, "transactions": []}

    owner_cik = person_row["reporting_owner_cik"]

    # Runtime fallback: try to resolve CIK via person_ciks table if not pre-computed
    if not owner_cik:
        owner_cik = await _find_cik_for_director(
            db, person_id, person_row["name_normalized"] or ""
        )

    if not owner_cik:
        return {"total": 0, "page": page, "page_size": page_size, "transactions": []}

    try:
        return await _fetch_sec_transactions(owner_cik, page, page_size)
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=502, detail=f"SEC API error: {e.response.status_code}")
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="SEC API timeout")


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
