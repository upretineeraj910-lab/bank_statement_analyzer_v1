"""SQLite persistence layer for bank statements and transactions."""
from __future__ import annotations

import hashlib
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "bank_statement.db")


def get_db_conn(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def init_db(db_path: str = DB_PATH) -> None:
    conn = sqlite3.connect(db_path, timeout=30.0)
    c = conn.cursor()
    c.execute("PRAGMA journal_mode=WAL;")
    c.execute("PRAGMA busy_timeout=5000;")
    c.execute("""
    CREATE TABLE IF NOT EXISTS statements (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id TEXT DEFAULT '',
        bank TEXT,
        borrower_name TEXT,
        account_no TEXT,
        branch TEXT,
        sol_id TEXT,
        ifsc TEXT,
        cust_id TEXT,
        email TEXT,
        mobile TEXT,
        account_type TEXT,
        period TEXT,
        opening_balance REAL,
        closing_balance REAL,
        total_withdrawals REAL,
        total_deposits REAL,
        abb REAL,
        reconciled INTEGER DEFAULT 1,
        filename TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    c.execute("PRAGMA table_info(statements)")
    stmt_cols = [col[1] for col in c.fetchall()]
    if "session_id" not in stmt_cols:
        c.execute("ALTER TABLE statements ADD COLUMN session_id TEXT DEFAULT ''")

    c.execute("PRAGMA table_info(transactions)")
    cols = [col[1] for col in c.fetchall()]
    if not cols:
        c.execute("""
        CREATE TABLE transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT DEFAULT '',
            bank TEXT,
            account_no TEXT,
            txn_date TEXT,
            iso_date TEXT,
            narration TEXT,
            debit REAL,
            credit REAL,
            balance REAL,
            category TEXT,
            sub_category TEXT
        )
        """)
    else:
        if "session_id" not in cols:
            c.execute("ALTER TABLE transactions ADD COLUMN session_id TEXT DEFAULT ''")
        if "account_no" not in cols:
            c.execute("ALTER TABLE transactions ADD COLUMN account_no TEXT")
        if "iso_date" not in cols:
            c.execute("ALTER TABLE transactions ADD COLUMN iso_date TEXT")
        if "sub_category" not in cols:
            c.execute("ALTER TABLE transactions ADD COLUMN sub_category TEXT")

    c.execute("CREATE INDEX IF NOT EXISTS idx_statements_session ON statements(session_id)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_transactions_session ON transactions(session_id)")

    conn.commit()
    conn.close()


def clear_db(db_path: str = DB_PATH, session_id: str | None = None) -> None:
    init_db(db_path)
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.execute("PRAGMA busy_timeout=5000;")
    c = conn.cursor()
    if session_id is not None:
        c.execute("DELETE FROM transactions WHERE session_id = ?", (session_id,))
        c.execute("DELETE FROM statements WHERE session_id = ?", (session_id,))
    else:
        c.execute("DELETE FROM transactions")
        c.execute("DELETE FROM statements")
    conn.commit()
    conn.close()


def save_statement_to_db(records, metadata, insights=None, filename=None, session_id: str = "") -> None:
    init_db()
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.execute("PRAGMA busy_timeout=5000;")
    c = conn.cursor()

    acc = (metadata.get("account_no") or "").strip()
    if not acc:
        seed = (filename or "") + str(len(records)) + (records[0].get("txn_date", "") if records else "")
        acc = "UNK-" + hashlib.md5(seed.encode()).hexdigest()[:8].upper()
        metadata["account_no"] = acc
    for r in records:
        r["account_no"] = acc
    c.execute("DELETE FROM statements WHERE session_id = ?", (session_id,))
    c.execute("DELETE FROM transactions WHERE session_id = ?", (session_id,))

    abb_val = insights.get("abb_metrics", {}).get("overall_abb", 0.0) if insights else 0.0
    c.execute("""
    INSERT INTO statements (
        session_id, bank, borrower_name, account_no, branch, sol_id, ifsc, cust_id, email, mobile,
        account_type, period, opening_balance, closing_balance, total_withdrawals,
        total_deposits, abb, reconciled, filename
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        session_id,
        metadata.get("bank", ""),
        metadata.get("borrower_name", ""),
        metadata.get("account_no", ""),
        metadata.get("branch", ""),
        metadata.get("sol_id", ""),
        metadata.get("ifsc", ""),
        metadata.get("cust_id", ""),
        metadata.get("email", ""),
        metadata.get("mobile", ""),
        metadata.get("account_type", ""),
        metadata.get("period", ""),
        metadata.get("opening_balance", 0.0),
        metadata.get("closing_balance", 0.0),
        metadata.get("total_withdrawals", 0.0),
        metadata.get("total_deposits", 0.0),
        abb_val,
        1 if (insights and insights.get("reconciliation", {}).get("is_reconciled", True)) else 0,
        filename or metadata.get("bank", "statement.pdf"),
    ))

    tx_tuples = [
        (
            session_id,
            r.get("bank", ""),
            r.get("account_no", ""),
            r.get("txn_date", ""),
            r.get("iso_date", ""),
            r.get("narration", ""),
            r.get("debit", 0.0),
            r.get("credit", 0.0),
            r.get("balance", 0.0),
            r.get("category", "GENERAL"),
            r.get("clean_entity") or r.get("sub_category", ""),
        )
        for r in records
    ]

    c.executemany("""
    INSERT INTO transactions (
        session_id, bank, account_no, txn_date, iso_date, narration, debit, credit, balance, category, sub_category
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, tx_tuples)

    conn.commit()
    conn.close()
