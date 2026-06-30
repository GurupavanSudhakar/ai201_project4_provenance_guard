import sqlite3
import uuid
import json
from datetime import datetime, timezone

DB_PATH = "provenance.db"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS submissions (
            content_id   TEXT PRIMARY KEY,
            creator_id   TEXT NOT NULL,
            text         TEXT NOT NULL,
            attribution  TEXT NOT NULL,
            confidence   REAL NOT NULL,
            llm_score    REAL NOT NULL,
            stylo_score  REAL NOT NULL,
            discourse_score REAL,
            label        TEXT NOT NULL,
            status       TEXT NOT NULL DEFAULT 'classified',
            verified     INTEGER NOT NULL DEFAULT 0,
            content_type TEXT NOT NULL DEFAULT 'text',
            timestamp    TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS audit_log (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            content_id   TEXT NOT NULL,
            event_type   TEXT NOT NULL,
            data         TEXT NOT NULL,
            timestamp    TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS certificates (
            cert_id      TEXT PRIMARY KEY,
            content_id   TEXT NOT NULL,
            creator_id   TEXT NOT NULL,
            attestation  TEXT NOT NULL,
            issued_at    TEXT NOT NULL
        );
    """)
    conn.commit()
    conn.close()


def new_content_id():
    return str(uuid.uuid4())


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def save_submission(content_id, creator_id, text, attribution, confidence,
                    llm_score, stylo_score, label, content_type="text",
                    discourse_score=None):
    conn = get_db()
    conn.execute(
        """INSERT INTO submissions
           (content_id, creator_id, text, attribution, confidence,
            llm_score, stylo_score, discourse_score, label, status, content_type, timestamp)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'classified', ?, ?)""",
        (content_id, creator_id, text, attribution, confidence,
         llm_score, stylo_score, discourse_score, label, content_type, now_iso())
    )
    conn.commit()
    conn.close()


def log_event(content_id, event_type, data: dict):
    conn = get_db()
    conn.execute(
        "INSERT INTO audit_log (content_id, event_type, data, timestamp) VALUES (?, ?, ?, ?)",
        (content_id, event_type, json.dumps(data), now_iso())
    )
    conn.commit()
    conn.close()


def get_submission(content_id):
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM submissions WHERE content_id = ?", (content_id,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def update_status(content_id, status):
    conn = get_db()
    conn.execute(
        "UPDATE submissions SET status = ? WHERE content_id = ?",
        (status, content_id)
    )
    conn.commit()
    conn.close()


def update_verified(content_id):
    conn = get_db()
    conn.execute(
        "UPDATE submissions SET verified = 1 WHERE content_id = ?",
        (content_id,)
    )
    conn.commit()
    conn.close()


def save_certificate(cert_id, content_id, creator_id, attestation):
    conn = get_db()
    conn.execute(
        "INSERT INTO certificates (cert_id, content_id, creator_id, attestation, issued_at) VALUES (?, ?, ?, ?, ?)",
        (cert_id, content_id, creator_id, attestation, now_iso())
    )
    conn.commit()
    conn.close()


def get_log(limit=20):
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    entries = []
    for row in rows:
        entry = dict(row)
        entry["data"] = json.loads(entry["data"])
        entries.append(entry)
    return entries


def get_analytics():
    conn = get_db()
    total = conn.execute("SELECT COUNT(*) FROM submissions").fetchone()[0]
    ai_count = conn.execute(
        "SELECT COUNT(*) FROM submissions WHERE attribution = 'likely_ai'"
    ).fetchone()[0]
    human_count = conn.execute(
        "SELECT COUNT(*) FROM submissions WHERE attribution = 'likely_human'"
    ).fetchone()[0]
    uncertain_count = conn.execute(
        "SELECT COUNT(*) FROM submissions WHERE attribution = 'uncertain'"
    ).fetchone()[0]
    appeal_total = conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE event_type = 'appeal'"
    ).fetchone()[0]
    avg_conf_row = conn.execute(
        "SELECT AVG(confidence) FROM submissions"
    ).fetchone()[0]
    conn.close()
    appeal_rate = round(appeal_total / total, 3) if total > 0 else 0.0
    return {
        "total_submissions": total,
        "ai_count": ai_count,
        "human_count": human_count,
        "uncertain_count": uncertain_count,
        "total_appeals": appeal_total,
        "appeal_rate": appeal_rate,
        "avg_confidence": round(avg_conf_row, 3) if avg_conf_row is not None else 0.0,
    }
