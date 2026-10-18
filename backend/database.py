import sqlite3

DB_NAME = "loans.db"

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

    existing_columns = [
        row["name"] for row in conn.execute("PRAGMA table_info(applications)").fetchall()
    ]
    if "officer_decision" not in existing_columns:
        conn.execute("ALTER TABLE applications ADD COLUMN officer_decision TEXT")
    if "reviewed_by" not in existing_columns:
        conn.execute("ALTER TABLE applications ADD COLUMN reviewed_by TEXT")
    if "reviewed_at" not in existing_columns:
        conn.execute("ALTER TABLE applications ADD COLUMN reviewed_at TEXT")

    conn.commit()
    conn.close()