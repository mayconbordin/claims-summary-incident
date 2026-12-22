"""Daily claims pipeline. The orchestrator calls run_batch(conn, path) once per daily file
(and retries it if the run times out), so run_batch must be idempotent."""
import csv
import sqlite3
from pathlib import Path

from pipeline.quality import check_quality

MODELS = Path(__file__).parent / "models"


def create_tables(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS raw_claims (
            event_id INTEGER, claim_id TEXT, policy_id TEXT, loss_date TEXT,
            state TEXT, incurred_amount REAL, updated_at TEXT
        );
        CREATE UNIQUE INDEX IF NOT EXISTS raw_claims_event_id ON raw_claims (event_id);
        CREATE TABLE IF NOT EXISTS daily_summary (
            loss_date TEXT, state TEXT, claim_count INTEGER, total_incurred REAL
        );
    """)


def load_batch(conn: sqlite3.Connection, path) -> list[dict]:
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    # An event already loaded (e.g. by a run that timed out and was retried) is skipped.
    conn.executemany(
        "INSERT OR IGNORE INTO raw_claims VALUES (:event_id, :claim_id, :policy_id, :loss_date, :state, :incurred_amount, :updated_at)",
        rows,
    )
    return rows


def run_model(conn: sqlite3.Connection, name: str) -> None:
    # Statement by statement (not executescript, which would commit mid-run).
    lines = (MODELS / f"{name}.sql").read_text().splitlines()
    sql = "\n".join(line for line in lines if not line.lstrip().startswith("--"))
    for statement in sql.split(";"):
        if statement.strip():
            conn.execute(statement)


def run_batch(conn: sqlite3.Connection, path) -> None:
    create_tables(conn)
    # One transaction: if the run fails or times out, readers never see a half-built summary.
    conn.execute("BEGIN")
    try:
        load_batch(conn, path)
        run_model(conn, "claims_latest")
        run_model(conn, "daily_summary")
        # Publish only if the quality checks pass; otherwise the previous summary stays as it was.
        problems = check_quality(conn)
        if problems:
            raise RuntimeError("quality checks failed: " + "; ".join(problems))
    except BaseException:
        conn.rollback()
        raise
    conn.commit()
