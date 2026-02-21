"""
S&P 500 Corporate Governance ETL Pipeline
Reads 5 CSVs → populates governance.db (SQLite)
Uses DuckDB for fast streaming of large files (3 GB insider trading CSV)
"""

import sqlite3
import unicodedata
import re
import json
import sys
import ast
from pathlib import Path
from tqdm import tqdm

import duckdb
import pandas as pd
from Levenshtein import distance as levenshtein_distance

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).parent.parent

CSV_COMPANIES  = BASE_DIR / "sp500_with_paid_metadata.csv"
CSV_DIRECTORS  = BASE_DIR / "sp500_historical_directors.csv"
CSV_INSIDER    = BASE_DIR / "sp500_insider_trading_2009_2025.csv"
CSV_PERSONNEL  = BASE_DIR / "sp500_all_fields_item502.csv"
CSV_PRICES     = BASE_DIR / "sp500_daily_prices_2009_2025.csv"
DB_PATH        = BASE_DIR / "governance.db"

BATCH_SIZE = 10_000

# ---------------------------------------------------------------------------
# Name normalization
# ---------------------------------------------------------------------------
_SUFFIXES  = re.compile(r"\b(jr|sr|ii|iii|iv|esq|phd|md|cpa|mba|cfa|jd|llm|lld)\b", re.I)
_MID_INIT  = re.compile(r"\b[a-z]\b")   # lone single letters
_PUNCT     = re.compile(r"[^a-z0-9 ]")
_SPACE     = re.compile(r"\s+")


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
# Schema
# ---------------------------------------------------------------------------
SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS companies (
    cik        TEXT PRIMARY KEY,
    ticker     TEXT UNIQUE NOT NULL,
    name       TEXT NOT NULL,
    sector     TEXT,
    industry   TEXT,
    sic_code   TEXT,
    exchange   TEXT,
    location   TEXT
);

CREATE TABLE IF NOT EXISTS persons (
    person_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name_normalized      TEXT NOT NULL UNIQUE,
    reporting_owner_cik  TEXT,
    match_confidence     TEXT
);

CREATE TABLE IF NOT EXISTS director_appearances (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id      INTEGER NOT NULL REFERENCES persons(person_id),
    company_cik    TEXT    NOT NULL REFERENCES companies(cik),
    ticker         TEXT    NOT NULL,
    name_original  TEXT,
    position       TEXT,
    age            INTEGER,
    board_class    TEXT,
    first_elected  TEXT,
    is_independent BOOLEAN,
    committees     TEXT,
    filed_at       TIMESTAMP,
    is_current     BOOLEAN DEFAULT 0
);

CREATE TABLE IF NOT EXISTS insider_transactions (
    id                   TEXT PRIMARY KEY,
    reporting_owner_cik  TEXT NOT NULL,
    reporting_owner_name TEXT,
    issuer_cik           TEXT,
    issuer_ticker        TEXT,
    transaction_date     DATE,
    filed_at             TIMESTAMP,
    form_type            TEXT,
    transaction_code     TEXT,
    security_title       TEXT,
    shares               REAL,
    price_per_share      REAL,
    acquired_disposed    TEXT,
    is_director          BOOLEAN,
    is_officer           BOOLEAN,
    officer_title        TEXT,
    accession_no         TEXT
);

CREATE TABLE IF NOT EXISTS personnel_changes (
    id                TEXT PRIMARY KEY,
    cik               TEXT,
    ticker            TEXT,
    company_name      TEXT,
    filed_at          TIMESTAMP,
    period_of_report  DATE,
    change_type       TEXT,
    departure_type    TEXT,
    effective_date    DATE,
    person_name       TEXT,
    positions         TEXT,
    reason            TEXT,
    person_age        INTEGER,
    person_background TEXT
);

CREATE TABLE IF NOT EXISTS daily_prices (
    date   DATE NOT NULL,
    ticker TEXT NOT NULL,
    price  REAL NOT NULL,
    PRIMARY KEY (date, ticker)
);
"""

INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_da_person      ON director_appearances(person_id);
CREATE INDEX IF NOT EXISTS idx_da_company     ON director_appearances(company_cik);
CREATE INDEX IF NOT EXISTS idx_da_ticker      ON director_appearances(ticker);
CREATE INDEX IF NOT EXISTS idx_da_filed_at    ON director_appearances(filed_at);
CREATE INDEX IF NOT EXISTS idx_it_owner_cik   ON insider_transactions(reporting_owner_cik);
CREATE INDEX IF NOT EXISTS idx_it_ticker_dt   ON insider_transactions(issuer_ticker, transaction_date);
CREATE INDEX IF NOT EXISTS idx_pc_ticker      ON personnel_changes(ticker);
CREATE INDEX IF NOT EXISTS idx_pc_person      ON personnel_changes(person_name);
CREATE INDEX IF NOT EXISTS idx_dp_ticker_date ON daily_prices(ticker, date);
CREATE INDEX IF NOT EXISTS idx_persons_norm   ON persons(name_normalized);
"""


# ---------------------------------------------------------------------------
# Step 1 — Companies
# ---------------------------------------------------------------------------
def load_companies(conn: sqlite3.Connection, duck: duckdb.DuckDBPyConnection) -> dict[str, str]:
    """Returns ticker → cik mapping."""
    print("\n[Step 1] Loading companies...")

    # Actual columns: #,Company,Symbol,Weight,Price,Chg,% Chg,name,ticker,cik,cusip,
    #                 exchange,isDelisted,category,sector,industry,sic,sicSector,
    #                 sicIndustry,famaSector,famaIndustry,currency,location,id
    rows = duck.execute(f"""
        SELECT
            CAST(cik AS TEXT)  AS cik,
            ticker             AS ticker,
            name               AS name,
            sector             AS sector,
            industry           AS industry,
            CAST(sic AS TEXT)  AS sic_code,
            exchange           AS exchange,
            location           AS location
        FROM read_csv_auto('{CSV_COMPANIES}', header=true, ignore_errors=true)
        WHERE cik IS NOT NULL AND ticker IS NOT NULL AND name IS NOT NULL
    """).fetchall()

    conn.executemany(
        "INSERT OR REPLACE INTO companies (cik, ticker, name, sector, industry, sic_code, exchange, location) VALUES (?,?,?,?,?,?,?,?)",
        rows,
    )
    conn.commit()

    ticker_to_cik = {str(r[1]).upper(): str(r[0]) for r in rows}
    print(f"  Inserted {len(rows)} companies.")
    return ticker_to_cik


# ---------------------------------------------------------------------------
# Step 2 — Directors
# ---------------------------------------------------------------------------
def load_directors(conn: sqlite3.Connection, duck: duckdb.DuckDBPyConnection, ticker_to_cik: dict) -> None:
    print("\n[Step 2] Loading directors...")

    # Actual columns: Ticker,Filed_At,Form_Type,Name,Position,Age,Class,
    #                 First_Elected,Is_Independent,Committees,Qualifications
    rows = duck.execute(f"""
        SELECT
            Ticker,
            Filed_At,
            Name,
            Position,
            Age,
            Class,
            First_Elected,
            Is_Independent,
            Committees
        FROM read_csv_auto('{CSV_DIRECTORS}', header=true, ignore_errors=true, null_padding=true)
        WHERE Name IS NOT NULL AND Ticker IS NOT NULL
    """).fetchall()

    print(f"  Read {len(rows):,} director rows.")

    # Collect all unique normalized names first
    name_to_id: dict[str, int] = {}
    for pid, n in conn.execute("SELECT person_id, name_normalized FROM persons"):
        name_to_id[n] = pid

    unique_names = set()
    for ticker, filed_at, name_raw, *_ in rows:
        norm = normalize_name(name_raw)
        if norm and norm not in name_to_id:
            unique_names.add(norm)

    if unique_names:
        cur = conn.cursor()
        for norm in unique_names:
            cur.execute(
                "INSERT OR IGNORE INTO persons (name_normalized, match_confidence) VALUES (?, 'unmatched')",
                (norm,),
            )
        conn.commit()
        for pid, n in conn.execute("SELECT person_id, name_normalized FROM persons"):
            name_to_id[n] = pid
        print(f"  Inserted {len(unique_names)} new persons. Total: {len(name_to_id):,}")

    # Build appearances
    appearances = []
    latest_tracker: dict[tuple, tuple] = {}  # (person_id, company_cik) → (idx, filed_str)

    for ticker, filed_at, name_raw, position, age, board_class, first_elected, is_independent, committees in rows:
        norm = normalize_name(name_raw)
        if not norm:
            continue
        company_cik = ticker_to_cik.get(str(ticker).upper())
        if not company_cik:
            continue
        person_id = name_to_id.get(norm)
        if not person_id:
            continue

        age_int = None
        try:
            age_int = int(float(str(age))) if age and str(age).strip() not in ("", "nan") else None
        except (ValueError, TypeError):
            pass

        indep = None
        if is_independent is not None and str(is_independent).strip().lower() not in ("", "nan", "none"):
            indep = str(is_independent).strip().lower() in ("true", "1", "yes", "t")

        filed_str = str(filed_at) if filed_at else ""

        appearance = (
            person_id,
            company_cik,
            str(ticker).upper(),
            name_raw,
            position,
            age_int,
            board_class,
            first_elected,
            indep,
            committees,
            filed_str or None,
            0,  # is_current placeholder
        )
        idx = len(appearances)
        appearances.append(list(appearance))

        key = (person_id, company_cik)
        if key not in latest_tracker or filed_str > latest_tracker[key][1]:
            latest_tracker[key] = (idx, filed_str)

    # Mark is_current
    for idx, _ in latest_tracker.values():
        appearances[idx][11] = 1

    conn.executemany(
        """INSERT INTO director_appearances
           (person_id, company_cik, ticker, name_original, position, age, board_class,
            first_elected, is_independent, committees, filed_at, is_current)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        [tuple(a) for a in appearances],
    )
    conn.commit()
    print(f"  Inserted {len(appearances):,} director appearances.")


# ---------------------------------------------------------------------------
# Step 3 — CIK Matching
# ---------------------------------------------------------------------------
def match_ciks(conn: sqlite3.Connection, duck: duckdb.DuckDBPyConnection) -> None:
    print("\n[Step 3] Matching director names -> SEC CIKs (streaming 3 GB file)...")

    # Actual columns: reportingOwner_name, reportingOwner_cik, issuer_cik,
    #                 reportingOwner_relationship_isDirector
    try:
        match_rows = duck.execute(f"""
            SELECT DISTINCT
                reportingOwner_name AS owner_name,
                CAST(reportingOwner_cik AS TEXT) AS owner_cik,
                CAST(issuer_cik AS TEXT) AS issuer_cik
            FROM read_csv_auto('{CSV_INSIDER}', header=true, ignore_errors=true)
            WHERE reportingOwner_cik IS NOT NULL
              AND reportingOwner_name IS NOT NULL
              AND (
                  reportingOwner_relationship_isDirector = true
                  OR reportingOwner_relationship_isTenPercentOwner = true
              )
        """).fetchall()
    except Exception as e:
        print(f"  Warning: CIK matching failed: {e}")
        return

    print(f"  Found {len(match_rows):,} distinct director CIK records.")

    # Build lookups
    exact_by_name_company: dict[tuple, str] = {}
    exact_by_name: dict[str, str] = {}

    for owner_name, owner_cik, issuer_cik in match_rows:
        norm = normalize_name(owner_name)
        if not norm or not owner_cik:
            continue
        if issuer_cik:
            exact_by_name_company[(norm, str(issuer_cik))] = owner_cik
        if norm not in exact_by_name:
            exact_by_name[norm] = owner_cik

    persons = conn.execute("SELECT person_id, name_normalized FROM persons WHERE reporting_owner_cik IS NULL").fetchall()
    print(f"  Attempting to match {len(persons):,} persons...")

    fuzzy_candidates = list(exact_by_name.keys())
    exact_ct = fuzzy_ct = 0
    updates = []

    for person_id, norm in tqdm(persons, desc="  CIK matching", unit="person"):
        if norm in exact_by_name:
            updates.append(("exact", exact_by_name[norm], person_id))
            exact_ct += 1
            continue

        best_cik, best_dist = None, 3
        for candidate in fuzzy_candidates:
            if abs(len(norm) - len(candidate)) > 3:
                continue
            d = levenshtein_distance(norm, candidate)
            if d < best_dist:
                best_dist = d
                best_cik = exact_by_name[candidate]
                if d == 0:
                    break

        if best_cik and best_dist <= 2:
            updates.append(("fuzzy", best_cik, person_id))
            fuzzy_ct += 1

    conn.executemany(
        "UPDATE persons SET match_confidence=?, reporting_owner_cik=? WHERE person_id=?",
        updates,
    )
    conn.commit()

    total = len(persons)
    print(f"  Exact={exact_ct:,}  Fuzzy={fuzzy_ct:,}  Unmatched={total-exact_ct-fuzzy_ct:,}")
    if total:
        print(f"  Match rate: {(exact_ct + fuzzy_ct) / total * 100:.1f}%")


# ---------------------------------------------------------------------------
# Step 4 — Insider Transactions (streaming)
# ---------------------------------------------------------------------------
def load_insider_transactions(conn: sqlite3.Connection, duck: duckdb.DuckDBPyConnection) -> None:
    print("\n[Step 4] Loading insider transactions (3 GB, streaming)...")

    # Actual column names from CSV:
    #   id, reportingOwner_name, reportingOwner_cik, issuer_cik, issuer_tradingSymbol,
    #   transaction_transactionDate, filedAt, transaction_coding_formType,
    #   transaction_coding_code, transaction_securityTitle,
    #   transaction_amounts_shares, transaction_amounts_pricePerShare,
    #   transaction_amounts_acquiredDisposedCode,
    #   reportingOwner_relationship_isDirector, reportingOwner_relationship_isOfficer,
    #   reportingOwner_relationship_officerTitle, accessionNo, Record_Type

    total_inserted = 0
    try:
        result = duck.execute(f"""
            SELECT
                id                                        AS id,
                CAST(reportingOwner_cik AS TEXT)          AS reporting_owner_cik,
                reportingOwner_name                       AS reporting_owner_name,
                CAST(issuer_cik AS TEXT)                  AS issuer_cik,
                issuer_tradingSymbol                      AS issuer_ticker,
                CAST(transaction_transactionDate AS VARCHAR) AS transaction_date,
                CAST(filedAt AS VARCHAR)                  AS filed_at,
                transaction_coding_formType               AS form_type,
                transaction_coding_code                   AS transaction_code,
                transaction_securityTitle                 AS security_title,
                transaction_amounts_shares                AS shares,
                transaction_amounts_pricePerShare         AS price_per_share,
                transaction_amounts_acquiredDisposedCode  AS acquired_disposed,
                reportingOwner_relationship_isDirector    AS is_director,
                reportingOwner_relationship_isOfficer     AS is_officer,
                reportingOwner_relationship_officerTitle  AS officer_title,
                accessionNo                               AS accession_no
            FROM read_csv_auto('{CSV_INSIDER}', header=true, ignore_errors=true)
            WHERE Record_Type = 'Transaction'
              AND reportingOwner_cik IS NOT NULL
        """)

        batch = result.fetchmany(BATCH_SIZE)
        while batch:
            rows_to_insert = []
            for i, row in enumerate(batch):
                row_id = str(row[0]) if row[0] else f"auto_{total_inserted + i}"
                rows_to_insert.append((
                    row_id,
                    str(row[1]) if row[1] else None,
                    row[2],
                    str(row[3]) if row[3] else None,
                    row[4],
                    str(row[5])[:10] if row[5] else None,   # date only
                    str(row[6]) if row[6] else None,
                    row[7],
                    row[8],
                    row[9],
                    float(row[10]) if row[10] is not None else None,
                    float(row[11]) if row[11] is not None else None,
                    row[12],
                    bool(row[13]) if row[13] is not None else None,
                    bool(row[14]) if row[14] is not None else None,
                    row[15],
                    row[16],
                ))
            conn.executemany(
                """INSERT OR IGNORE INTO insider_transactions
                   (id, reporting_owner_cik, reporting_owner_name, issuer_cik, issuer_ticker,
                    transaction_date, filed_at, form_type, transaction_code, security_title,
                    shares, price_per_share, acquired_disposed, is_director, is_officer,
                    officer_title, accession_no)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                rows_to_insert,
            )
            conn.commit()
            total_inserted += len(batch)
            print(f"  ...{total_inserted:,} rows inserted", end="\r")
            batch = result.fetchmany(BATCH_SIZE)
    except Exception as e:
        print(f"\n  Error: {e}")
        import traceback; traceback.print_exc()

    print(f"\n  Inserted {total_inserted:,} insider transactions.")


# ---------------------------------------------------------------------------
# Step 5 — Personnel Changes (pandas — DuckDB struggles with complex quoting)
# ---------------------------------------------------------------------------
def load_personnel_changes(conn: sqlite3.Connection) -> None:
    print("\n[Step 5] Loading personnel changes (8-K data, using pandas)...")

    # Actual columns: id,accessionNo,filedAt,periodOfReport,formType,cik,ticker,
    #   companyName,items,item502_keyComponents,personnelChange_type,
    #   personnelChange_departureType,personnelChange_effectiveDate,
    #   personnelChange_positions,personnelChange_reason,personnelChange_person_name,
    #   personnelChange_person_age,personnelChange_person_background,...
    try:
        df = pd.read_csv(str(CSV_PERSONNEL), dtype=str, low_memory=False, on_bad_lines='skip')
    except Exception as e:
        print(f"  Error reading personnel CSV: {e}")
        return

    print(f"  Read {len(df):,} rows.")

    # Filter to rows with an actual change type (appointment or departure only)
    if "personnelChange_type" in df.columns:
        df = df[df["personnelChange_type"].isin(["appointment", "departure"])]
    print(f"  {len(df):,} rows after filtering to real events.")

    def parse_positions(val):
        if pd.isna(val) or not str(val).strip():
            return None
        try:
            parsed = ast.literal_eval(str(val))
            return json.dumps(parsed if isinstance(parsed, list) else [str(parsed)])
        except Exception:
            return json.dumps([str(val)])

    records = []
    seen_ids = set()
    for _, row in df.iterrows():
        row_id = str(row.get("id", "")).strip()
        if not row_id or row_id in seen_ids:
            row_id = f"{row.get('accessionNo', '')}_{len(seen_ids)}"
        seen_ids.add(row_id)

        age_raw = row.get("personnelChange_person_age")
        age = None
        try:
            age = int(float(str(age_raw))) if age_raw and str(age_raw) not in ("nan", "") else None
        except (ValueError, TypeError):
            pass

        records.append((
            row_id,
            str(row.get("cik", "") or "").strip() or None,
            str(row.get("ticker", "") or "").strip().upper() or None,
            row.get("companyName"),
            row.get("filedAt"),
            row.get("periodOfReport"),
            str(row.get("personnelChange_type", "") or "").strip() or None,
            row.get("personnelChange_departureType"),
            row.get("personnelChange_effectiveDate"),
            row.get("personnelChange_person_name"),
            parse_positions(row.get("personnelChange_positions")),
            row.get("personnelChange_reason"),
            age,
            row.get("personnelChange_person_background"),
        ))

    conn.executemany(
        """INSERT OR IGNORE INTO personnel_changes
           (id, cik, ticker, company_name, filed_at, period_of_report, change_type,
            departure_type, effective_date, person_name, positions, reason, person_age, person_background)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        records,
    )
    conn.commit()
    print(f"  Inserted {len(records):,} personnel change records.")


# ---------------------------------------------------------------------------
# Step 6 — Daily Prices (2M rows)
# ---------------------------------------------------------------------------
def load_daily_prices(conn: sqlite3.Connection, duck: duckdb.DuckDBPyConnection) -> None:
    print("\n[Step 6] Loading daily prices (2M rows, streaming)...")

    # Actual columns: date, Ticker, Price
    total_inserted = 0
    try:
        result = duck.execute(f"""
            SELECT
                CAST(date AS VARCHAR)       AS date,
                Ticker                      AS ticker,
                ROUND(CAST(Price AS DOUBLE), 4) AS price
            FROM read_csv_auto('{CSV_PRICES}', header=true, ignore_errors=true)
            WHERE date IS NOT NULL AND Ticker IS NOT NULL AND Price IS NOT NULL
        """)
        batch = result.fetchmany(BATCH_SIZE)
        while batch:
            conn.executemany(
                "INSERT OR IGNORE INTO daily_prices (date, ticker, price) VALUES (?,?,?)",
                batch,
            )
            conn.commit()
            total_inserted += len(batch)
            print(f"  ...{total_inserted:,} rows inserted", end="\r")
            batch = result.fetchmany(BATCH_SIZE)
    except Exception as e:
        print(f"\n  Error: {e}")
        import traceback; traceback.print_exc()

    print(f"\n  Inserted {total_inserted:,} price rows.")


# ---------------------------------------------------------------------------
# Step 7 — Finalize
# ---------------------------------------------------------------------------
def finalize(conn: sqlite3.Connection) -> None:
    print("\n[Step 7] Creating indexes and optimizing...")
    conn.executescript(INDEX_SQL)
    conn.execute("PRAGMA optimize")
    conn.commit()

    print("\n=== Database Summary ===")
    for table in ["companies", "persons", "director_appearances",
                  "insider_transactions", "personnel_changes", "daily_prices"]:
        count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table:30s}: {count:>10,} rows")

    matched = conn.execute("SELECT COUNT(*) FROM persons WHERE reporting_owner_cik IS NOT NULL").fetchone()[0]
    total_p = conn.execute("SELECT COUNT(*) FROM persons").fetchone()[0]
    if total_p:
        print(f"\n  CIK match rate: {matched}/{total_p} ({matched/total_p*100:.1f}%)")
    print(f"\n  Database: {DB_PATH}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    print("=" * 60)
    print("S&P 500 Corporate Governance ETL Pipeline")
    print("=" * 60)

    for f in [CSV_COMPANIES, CSV_DIRECTORS, CSV_INSIDER, CSV_PERSONNEL, CSV_PRICES]:
        if not f.exists():
            print(f"ERROR: Missing source file: {f}")
            sys.exit(1)

    if DB_PATH.exists():
        print(f"Removing existing database: {DB_PATH}")
        DB_PATH.unlink()

    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-64000")  # 64 MB

    duck = duckdb.connect(":memory:")

    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
        print("  Schema created.")

        ticker_to_cik = load_companies(conn, duck)
        load_directors(conn, duck, ticker_to_cik)
        match_ciks(conn, duck)
        load_insider_transactions(conn, duck)
        load_personnel_changes(conn)
        load_daily_prices(conn, duck)
        finalize(conn)
    except Exception as e:
        print(f"\nFATAL ERROR: {e}")
        import traceback; traceback.print_exc()
        sys.exit(1)
    finally:
        conn.close()
        duck.close()

    print("\nPipeline complete!")


if __name__ == "__main__":
    main()
