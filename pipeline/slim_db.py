"""
pipeline/slim_db.py

Drops the insider_transactions table (2.1 M rows, ~200 MB) from governance.db
and runs VACUUM to physically reclaim disk space.

The backend will hereafter fetch transactions live from the SEC API using the
pre-computed reporting_owner_cik stored in the persons table.

Run order:
  1. python pipeline/process.py
  2. python pipeline/extract_person_ciks.py  ← must run BEFORE this
  3. python pipeline/slim_db.py              ← this script
"""

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "governance.db"


def main() -> None:
    print("=" * 60)
    print("Slim DB  (slim_db.py)")
    print("=" * 60)

    if not DB_PATH.exists():
        print(f"ERROR: {DB_PATH} not found.")
        raise SystemExit(1)

    # Safety check: person_ciks must already exist
    conn = sqlite3.connect(str(DB_PATH))
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "person_ciks" not in tables:
        conn.close()
        print("ERROR: person_ciks table not found.")
        print("Run pipeline/extract_person_ciks.py first.")
        raise SystemExit(1)

    pc_count = conn.execute("SELECT COUNT(*) FROM person_ciks").fetchone()[0]
    if pc_count == 0:
        conn.close()
        print("ERROR: person_ciks table is empty. Run extract_person_ciks.py first.")
        raise SystemExit(1)

    size_before = DB_PATH.stat().st_size / (1024 ** 2)
    print(f"\nDB size before VACUUM : {size_before:.1f} MB")

    if "insider_transactions" in tables:
        it_count = conn.execute("SELECT COUNT(*) FROM insider_transactions").fetchone()[0]
        print(f"Dropping insider_transactions ({it_count:,} rows)...")
        conn.execute("DROP TABLE insider_transactions")
        conn.commit()
        print("  Dropped.")
    else:
        print("  insider_transactions already absent — skipping drop.")

    conn.close()

    # VACUUM must run outside any transaction; re-open the connection
    print("Running VACUUM (reclaims space — may take a few minutes)...")
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("VACUUM")
    conn.close()

    size_after = DB_PATH.stat().st_size / (1024 ** 2)
    print(f"\nDB size after VACUUM  : {size_after:.1f} MB")
    print(f"Space reclaimed       : {size_before - size_after:.1f} MB")
    print("\nDone! The backend will now call the SEC API for insider transactions.")


if __name__ == "__main__":
    main()
