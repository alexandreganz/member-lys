"""
pipeline/extract_person_ciks.py

Two-phase CIK enrichment:

Phase 1 — Build person_ciks table
  Extracts unique (reporting_owner_cik, issuer_cik) pairs from the
  existing insider_transactions table for the year 2025.
  Storing the reporter's name lets us do name-matching in Phase 2.

Phase 2 — Company-context-aware director matching
  For each director in `persons` that still lacks a CIK, we look only
  at Form-4 filers who filed for the *same company* the director sits on.
  This dramatically reduces false positives compared to the original global
  name-matching approach in process.py.

Run order:
  1. python pipeline/process.py          (builds governance.db with insider_transactions)
  2. python pipeline/extract_person_ciks.py  ← this script
  3. python pipeline/slim_db.py          (drops insider_transactions, VACUUMs)
"""

import sqlite3
import unicodedata
import re
from pathlib import Path

from tqdm import tqdm

try:
    from Levenshtein import distance as levenshtein_distance
except ImportError:
    def levenshtein_distance(a: str, b: str) -> int:  # type: ignore[misc]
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


DB_PATH = Path(__file__).parent.parent / "governance.db"

# Maximum Levenshtein distance to accept as a match
MAX_DISTANCE = 2

# ---------------------------------------------------------------------------
# Name normalisation (mirrors process.py)
# ---------------------------------------------------------------------------
_SUFFIXES = re.compile(r"\b(jr|sr|ii|iii|iv|esq|phd|md|cpa|mba|cfa|jd|llm|lld)\b", re.I)
_MID_INIT = re.compile(r"\b[a-z]\b")
_PUNCT    = re.compile(r"[^a-z0-9 ]")
_SPACE    = re.compile(r"\s+")


def normalize_name(name) -> str | None:
    if not name or not str(name).strip() or str(name).lower() in ("nan", "none", ""):
        return None
    s = unicodedata.normalize("NFKD", str(name))
    s = s.encode("ascii", "ignore").decode("ascii")
    s = s.lower()
    s = _SUFFIXES.sub("", s)
    s = _PUNCT.sub(" ", s)
    s = _MID_INIT.sub(" ", s)
    s = _SPACE.sub(" ", s).strip()
    return s or None


# ---------------------------------------------------------------------------
# Phase 1 — Build person_ciks
# ---------------------------------------------------------------------------
def build_person_ciks(conn: sqlite3.Connection) -> None:
    print("[1/3] Building person_ciks from 2025 insider_transactions...")

    # Check insider_transactions exists
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "insider_transactions" not in tables:
        print("  ERROR: insider_transactions table not found. Run process.py first.")
        raise SystemExit(1)

    conn.execute("DROP TABLE IF EXISTS person_ciks")
    conn.execute("""
        CREATE TABLE person_ciks (
            reporting_owner_cik  TEXT NOT NULL,
            issuer_cik           TEXT,
            issuer_ticker        TEXT,
            reporting_owner_name TEXT,
            name_normalized      TEXT,
            tx_count             INTEGER DEFAULT 1,
            PRIMARY KEY (reporting_owner_cik, issuer_cik)
        )
    """)

    # Aggregate: one row per (owner, company) for 2025.
    # MAX() picks an arbitrary but stable name when there are multiple spellings.
    conn.execute("""
        INSERT INTO person_ciks
               (reporting_owner_cik, issuer_cik, issuer_ticker, reporting_owner_name, tx_count)
        SELECT
            reporting_owner_cik,
            issuer_cik,
            MAX(issuer_ticker)        AS issuer_ticker,
            MAX(reporting_owner_name) AS reporting_owner_name,
            COUNT(*)                  AS tx_count
        FROM insider_transactions
        WHERE strftime('%Y', transaction_date) = '2025'
          AND reporting_owner_cik IS NOT NULL
          AND reporting_owner_cik != ''
        GROUP BY reporting_owner_cik, issuer_cik
    """)
    conn.commit()

    count = conn.execute("SELECT COUNT(*) FROM person_ciks").fetchone()[0]
    print(f"  Inserted {count:,} person_cik rows (unique owner+company pairs for 2025).")

    # Normalise names in Python (SQLite can't replicate the full logic)
    rows = conn.execute(
        "SELECT reporting_owner_cik, issuer_cik, reporting_owner_name FROM person_ciks"
    ).fetchall()
    updates = [
        (normalize_name(name), cik, icik)
        for cik, icik, name in rows
    ]
    conn.executemany(
        "UPDATE person_ciks SET name_normalized=? WHERE reporting_owner_cik=? AND issuer_cik=?",
        updates,
    )

    conn.execute("CREATE INDEX IF NOT EXISTS idx_pciks_ticker ON person_ciks(issuer_ticker)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pciks_owner  ON person_ciks(reporting_owner_cik)")
    conn.commit()
    print(f"  Normalised {len(updates):,} names and created indexes.")


# ---------------------------------------------------------------------------
# Phase 2 — Company-context-aware matching
# ---------------------------------------------------------------------------
def match_directors_to_ciks(conn: sqlite3.Connection) -> None:
    print("\n[2/3] Company-context-aware CIK matching...")

    # Unmatched persons only (don't overwrite existing matches)
    unmatched = conn.execute("""
        SELECT person_id, name_normalized
        FROM persons
        WHERE reporting_owner_cik IS NULL
          AND name_normalized IS NOT NULL
    """).fetchall()
    print(f"  {len(unmatched):,} persons still need a CIK.")

    if not unmatched:
        print("  Nothing to do.")
        return

    # Pre-load person_ciks into memory grouped by ticker for fast lookups
    # Structure: { ticker -> [(name_normalized, reporting_owner_cik), ...] }
    ticker_candidates: dict[str, list[tuple[str, str]]] = {}
    for row in conn.execute("""
        SELECT issuer_ticker, name_normalized, reporting_owner_cik
        FROM person_ciks
        WHERE issuer_ticker IS NOT NULL
          AND name_normalized IS NOT NULL
          AND reporting_owner_cik IS NOT NULL
    """):
        ticker = row[0]
        if ticker not in ticker_candidates:
            ticker_candidates[ticker] = []
        ticker_candidates[ticker].append((row[1], row[2]))

    print(f"  Loaded candidates for {len(ticker_candidates):,} tickers.")

    exact_ct = fuzzy_ct = skip_ct = 0
    updates: list[tuple[str, str, int]] = []

    for person_id, person_norm in tqdm(unmatched, desc="  Matching", unit="person"):
        # Directors often sit on more than one board; check all their companies
        tickers = [
            r[0] for r in conn.execute(
                "SELECT DISTINCT ticker FROM director_appearances WHERE person_id = ?",
                (person_id,),
            ).fetchall()
        ]

        # Sort tokens so "andrea jung" == "jung andrea" (SEC filings use LAST FIRST)
        person_sorted = " ".join(sorted(person_norm.split()))

        best_cik: str | None = None
        best_dist = MAX_DISTANCE + 1

        for ticker in tickers:
            candidates = ticker_candidates.get(ticker, [])
            for cand_norm, cand_cik in candidates:
                cand_sorted = " ".join(sorted(cand_norm.split()))
                # Quick length pre-filter to skip hopeless comparisons
                if abs(len(person_sorted) - len(cand_sorted)) > MAX_DISTANCE:
                    continue
                dist = levenshtein_distance(person_sorted, cand_sorted)
                if dist < best_dist:
                    best_dist = dist
                    best_cik = cand_cik
                    if dist == 0:
                        break           # exact — no need to keep looking
            if best_dist == 0:
                break                   # exact match found across companies

        if best_cik is None:
            skip_ct += 1
            continue

        confidence = "exact" if best_dist == 0 else "fuzzy"
        if best_dist == 0:
            exact_ct += 1
        else:
            fuzzy_ct += 1
        updates.append((confidence, best_cik, person_id))

    if updates:
        conn.executemany(
            "UPDATE persons SET match_confidence=?, reporting_owner_cik=? WHERE person_id=?",
            updates,
        )
        conn.commit()

    total = len(unmatched)
    print(f"  Results -> Exact: {exact_ct:,}  Fuzzy: {fuzzy_ct:,}  Still unmatched: {skip_ct:,}")
    if total:
        print(f"  Match rate (newly resolved): {(exact_ct + fuzzy_ct) / total * 100:.1f}%")


# ---------------------------------------------------------------------------
# Phase 3 — Stats
# ---------------------------------------------------------------------------
def print_stats(conn: sqlite3.Connection) -> None:
    print("\n[3/3] Final persons table stats:")
    total   = conn.execute("SELECT COUNT(*) FROM persons").fetchone()[0]
    matched = conn.execute(
        "SELECT COUNT(*) FROM persons WHERE reporting_owner_cik IS NOT NULL"
    ).fetchone()[0]
    print(f"  Total persons  : {total:,}")
    if total:
        print(f"  With CIK       : {matched:,}  ({matched / total * 100:.1f}%)")

    print("\n  Breakdown by match_confidence:")
    for conf, cnt in conn.execute("""
        SELECT COALESCE(match_confidence, 'NULL'), COUNT(*)
        FROM persons
        GROUP BY match_confidence
        ORDER BY COUNT(*) DESC
    """):
        print(f"    {conf:15s}: {cnt:,}")

    pc_count = conn.execute("SELECT COUNT(*) FROM person_ciks").fetchone()[0]
    print(f"\n  person_ciks rows: {pc_count:,}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    print("=" * 60)
    print("Person CIK Enrichment  (extract_person_ciks.py)")
    print("=" * 60)

    if not DB_PATH.exists():
        print(f"ERROR: {DB_PATH} not found. Run pipeline/process.py first.")
        raise SystemExit(1)

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-128000")   # 128 MB page cache

    try:
        build_person_ciks(conn)
        match_directors_to_ciks(conn)
        print_stats(conn)
    finally:
        conn.close()

    print("\nDone! Next step: python pipeline/slim_db.py")


if __name__ == "__main__":
    main()
