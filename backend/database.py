import json
import os
import sqlite3

DB_NAME = os.environ.get("DB_PATH", "loans.db")


def get_connection():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_connection()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            gender TEXT,
            married TEXT,
            dependents TEXT,
            education TEXT,
            self_employed TEXT,
            applicant_income REAL,
            coapplicant_income REAL,
            loan_amount REAL,
            loan_amount_term REAL,
            credit_history REAL,
            property_area TEXT,
            decision TEXT,
            confidence REAL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS officers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            hashed_password TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            at TEXT DEFAULT CURRENT_TIMESTAMP,
            actor TEXT,
            action TEXT NOT NULL,
            application_id INTEGER,
            details TEXT
        )
    """)

    existing = [r["name"] for r in conn.execute("PRAGMA table_info(applications)").fetchall()]
    new_columns = {
        "officer_decision": "TEXT",
        "reviewed_by": "TEXT",
        "reviewed_at": "TEXT",
        "status": "TEXT DEFAULT 'Pending Approval'",
        "recommendation": "TEXT",
        "reasons": "TEXT",
        "summary": "TEXT",
        "submitted_by": "TEXT",
        "override_reason": "TEXT",
        "applicant_name": "TEXT",
    }
    for name, ddl in new_columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE applications ADD COLUMN {name} {ddl}")

    conn.execute(
        "UPDATE applications SET status = officer_decision "
        "WHERE officer_decision IS NOT NULL AND status = 'Pending Approval'"
    )

    conn.commit()
    conn.close()


def log_audit(conn, actor, action, application_id=None, details=None):
    """Append-only record of who did what. Caller commits with its own transaction."""
    conn.execute(
        "INSERT INTO audit_log (actor, action, application_id, details) VALUES (?, ?, ?, ?)",
        (actor, action, application_id, json.dumps(details) if details else None),
    )
