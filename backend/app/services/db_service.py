"""SQLite database service — persistent storage for test cases and run results."""

import sqlite3
import json
import uuid
import os
from datetime import datetime, timezone

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "data", "teststudio.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    """Create tables if they don't exist."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS test_cases (
            id              TEXT PRIMARY KEY,
            name            TEXT NOT NULL,
            description     TEXT DEFAULT '',
            instance_id     TEXT NOT NULL,
            flow_id         TEXT NOT NULL,
            flow_name       TEXT DEFAULT '',
            channel         TEXT DEFAULT 'VOICE_CALL',
            source_phone    TEXT DEFAULT '',
            priority        TEXT DEFAULT 'P2',
            test_type       TEXT DEFAULT 'happy_path',
            source          TEXT DEFAULT 'manual',
            observations    TEXT NOT NULL,
            status          TEXT DEFAULT 'draft',
            comments        TEXT DEFAULT '[]',
            created_at      TEXT NOT NULL,
            updated_at      TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS test_runs (
            id                  TEXT PRIMARY KEY,
            test_case_id        TEXT NOT NULL,
            test_case_name      TEXT DEFAULT '',
            instance_id         TEXT NOT NULL,
            flow_name           TEXT DEFAULT '',
            source              TEXT DEFAULT '',
            status              TEXT DEFAULT 'pending',
            observations_passed INTEGER DEFAULT 0,
            observations_failed INTEGER DEFAULT 0,
            total_observations  INTEGER DEFAULT 0,
            records             TEXT DEFAULT '[]',
            duration_ms         INTEGER DEFAULT 0,
            error_message       TEXT DEFAULT '',
            started_at          TEXT,
            completed_at        TEXT,
            created_at          TEXT NOT NULL,
            FOREIGN KEY (test_case_id) REFERENCES test_cases(id) ON DELETE CASCADE
        );
    """)
    conn.commit()
    conn.close()


def _now():
    return datetime.now(timezone.utc).isoformat()


# ---- Test Cases CRUD ----

def save_test_cases(cases: list[dict]) -> list[dict]:
    """Bulk save test cases. Returns list of saved cases with IDs."""
    conn = get_db()
    results = []
    now = _now()
    for case in cases:
        tc_id = case.get("id", str(uuid.uuid4()))
        observations = case.get("observations", [])
        if isinstance(observations, list):
            observations = json.dumps(observations)
        conn.execute(
            """INSERT INTO test_cases (id, name, description, instance_id, flow_id, flow_name,
               channel, source_phone, priority, test_type, source, observations, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (tc_id, case.get("name", ""), case.get("description", ""),
             case.get("instance_id", ""), case.get("flow_id", ""), case.get("flow_name", ""),
             case.get("channel", "VOICE_CALL"), case.get("source_phone", ""),
             case.get("priority", "P2"),
             case.get("test_type", "happy_path"), case.get("source", "manual"),
             observations, case.get("status", "draft"), now, now)
        )
        results.append({"id": tc_id, "name": case.get("name", ""), "status": "saved"})
    conn.commit()
    conn.close()
    return results


def get_test_cases(flow_id: str = None, source: str = None, status: str = None, instance_id: str = None) -> list[dict]:
    """List test cases with optional filters."""
    conn = get_db()
    query = "SELECT * FROM test_cases WHERE 1=1"
    params = []
    if flow_id:
        query += " AND flow_id = ?"
        params.append(flow_id)
    if source:
        query += " AND source = ?"
        params.append(source)
    if status:
        query += " AND status = ?"
        params.append(status)
    if instance_id:
        query += " AND instance_id = ?"
        params.append(instance_id)
    query += " ORDER BY updated_at DESC"
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [_row_to_dict(r) for r in rows]


def get_test_case(tc_id: str) -> dict | None:
    conn = get_db()
    row = conn.execute("SELECT * FROM test_cases WHERE id = ?", (tc_id,)).fetchone()
    conn.close()
    return _row_to_dict(row) if row else None


def update_test_case(tc_id: str, data: dict) -> dict | None:
    conn = get_db()
    existing = conn.execute("SELECT * FROM test_cases WHERE id = ?", (tc_id,)).fetchone()
    if not existing:
        conn.close()
        return None
    observations = data.get("observations")
    if observations and isinstance(observations, list):
        observations = json.dumps(observations)
    elif observations is None:
        observations = existing["observations"]
    conn.execute(
        """UPDATE test_cases SET name=?, description=?, priority=?, test_type=?,
           observations=?, status=?, updated_at=? WHERE id=?""",
        (data.get("name", existing["name"]), data.get("description", existing["description"]),
         data.get("priority", existing["priority"]), data.get("test_type", existing["test_type"]),
         observations, data.get("status", existing["status"]), _now(), tc_id)
    )
    conn.commit()
    row = conn.execute("SELECT * FROM test_cases WHERE id = ?", (tc_id,)).fetchone()
    conn.close()
    return _row_to_dict(row) if row else None


def add_comment(tc_id: str, text: str, author: str = "User") -> dict | None:
    """Add a comment to a test case."""
    conn = get_db()
    row = conn.execute("SELECT comments FROM test_cases WHERE id = ?", (tc_id,)).fetchone()
    if not row:
        conn.close()
        return None
    comments = json.loads(row["comments"] or "[]")
    comment = {"id": str(uuid.uuid4()), "text": text, "author": author, "created_at": _now()}
    comments.append(comment)
    conn.execute("UPDATE test_cases SET comments=?, updated_at=? WHERE id=?", (json.dumps(comments), _now(), tc_id))
    conn.commit()
    conn.close()
    return comment


def delete_test_case_local(tc_id: str) -> bool:
    conn = get_db()
    conn.execute("DELETE FROM test_cases WHERE id = ?", (tc_id,))
    conn.commit()
    conn.close()
    return True


# ---- Test Runs ----

def save_test_run(run: dict) -> dict:
    conn = get_db()
    run_id = run.get("id", str(uuid.uuid4()))
    records = run.get("records", [])
    if isinstance(records, list):
        records = json.dumps(records, default=str)
    conn.execute(
        """INSERT INTO test_runs (id, test_case_id, test_case_name, instance_id, flow_name,
           source, status, observations_passed, observations_failed, total_observations,
           records, duration_ms, error_message, started_at, completed_at, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (run_id, run.get("test_case_id", ""), run.get("test_case_name", ""),
         run.get("instance_id", ""), run.get("flow_name", ""), run.get("source", ""),
         run.get("status", "pending"), run.get("observations_passed", 0),
         run.get("observations_failed", 0), run.get("total_observations", 0),
         records, run.get("duration_ms", 0), run.get("error_message", ""),
         run.get("started_at"), run.get("completed_at"), _now())
    )
    conn.commit()
    conn.close()
    return {"id": run_id, "status": run.get("status", "pending")}


def update_test_run(run_id: str, data: dict):
    """Update a test run with results."""
    conn = get_db()
    records = data.get("records")
    if records and isinstance(records, list):
        records = json.dumps(records, default=str)
    elif records is None:
        records = "[]"

    conn.execute(
        """UPDATE test_runs SET status=?, observations_passed=?, observations_failed=?,
           total_observations=?, records=?, duration_ms=?, error_message=?, completed_at=?
           WHERE id=?""",
        (data.get("status", ""), data.get("observations_passed", 0),
         data.get("observations_failed", 0), data.get("total_observations", 0),
         records if isinstance(records, str) else json.dumps(records or []),
         data.get("duration_ms", 0), data.get("error_message", ""),
         data.get("completed_at"), run_id)
    )
    conn.commit()
    conn.close()


def get_test_runs(test_case_id: str = None, status: str = None, limit: int = 50) -> list[dict]:
    conn = get_db()
    query = "SELECT * FROM test_runs WHERE 1=1"
    params = []
    if test_case_id:
        query += " AND test_case_id = ?"
        params.append(test_case_id)
    if status:
        query += " AND status = ?"
        params.append(status)
    query += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [_row_to_dict(r) for r in rows]


def get_test_run(run_id: str) -> dict | None:
    conn = get_db()
    row = conn.execute("SELECT * FROM test_runs WHERE id = ?", (run_id,)).fetchone()
    conn.close()
    return _row_to_dict(row) if row else None


# ---- Dashboard Stats ----

def get_dashboard_stats() -> dict:
    conn = get_db()
    total_cases = conn.execute("SELECT COUNT(*) FROM test_cases").fetchone()[0]
    total_runs = conn.execute("SELECT COUNT(*) FROM test_runs").fetchone()[0]

    passed = conn.execute("SELECT COUNT(*) FROM test_runs WHERE status = 'passed'").fetchone()[0]
    failed = conn.execute("SELECT COUNT(*) FROM test_runs WHERE status = 'failed'").fetchone()[0]
    errors = conn.execute("SELECT COUNT(*) FROM test_runs WHERE status = 'error'").fetchone()[0]

    pass_rate = round((passed / total_runs * 100), 1) if total_runs > 0 else 0

    # Runs today
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    runs_today = conn.execute("SELECT COUNT(*) FROM test_runs WHERE created_at LIKE ?", (f"{today}%",)).fetchone()[0]

    # By source
    by_source = {}
    for row in conn.execute("SELECT source, COUNT(*) as cnt FROM test_cases GROUP BY source").fetchall():
        by_source[row["source"]] = row["cnt"]

    # Recent runs (last 10)
    recent = conn.execute(
        "SELECT * FROM test_runs ORDER BY created_at DESC LIMIT 10"
    ).fetchall()

    conn.close()
    return {
        "total_test_cases": total_cases,
        "total_runs": total_runs,
        "pass_rate": pass_rate,
        "runs_today": runs_today,
        "by_status": {"passed": passed, "failed": failed, "error": errors},
        "by_source": by_source,
        "recent_runs": [_row_to_dict(r) for r in recent],
    }


def _row_to_dict(row) -> dict:
    """Convert sqlite3.Row to dict, parsing JSON fields."""
    d = dict(row)
    for key in ("observations", "records"):
        if key in d and isinstance(d[key], str):
            try:
                d[key] = json.loads(d[key])
            except (json.JSONDecodeError, TypeError):
                pass
    return d
