import sqlite3
import os
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Dict, Any

DB_PATH = os.path.join(os.getenv("DATABASE_DIR", "/data"), "app.db")

def get_connection():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    """Creates database tables if they do not exist."""
    with get_connection() as conn:
        cursor = conn.cursor()
        
        # Streamers table
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS streamers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            record_next INTEGER DEFAULT 0,
            status TEXT DEFAULT 'Offline',
            current_title TEXT DEFAULT ''
        )
        """)
        
        # Schedule windows table (FR-1.2)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS schedules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            streamer_id INTEGER NOT NULL,
            day_of_week INTEGER NOT NULL, -- 0=Monday, 6=Sunday
            start_time TEXT NOT NULL,     -- '18:00'
            end_time TEXT NOT NULL,       -- '20:00'
            FOREIGN KEY (streamer_id) REFERENCES streamers (id) ON DELETE CASCADE
        )
        """)
        
        # System settings (e.g., OAuth Token)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """)

        # Recorded streams table
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS recordings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            streamer_id INTEGER NOT NULL,
            filename TEXT NOT NULL,
            file_path TEXT UNIQUE NOT NULL,
            title TEXT NOT NULL,
            recorded_at TEXT NOT NULL,   -- 'YYYY-MM-DD'
            duration_seconds REAL,
            file_size_bytes INTEGER,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            deleted_at TEXT,
            FOREIGN KEY (streamer_id) REFERENCES streamers (id) ON DELETE CASCADE
        )
        """)

        # Migration: add soft-delete column to databases created before it existed
        cursor.execute("PRAGMA table_info(recordings)")
        existing_columns = {row[1] for row in cursor.fetchall()}
        if "deleted_at" not in existing_columns:
            cursor.execute("ALTER TABLE recordings ADD COLUMN deleted_at TEXT")

        conn.commit()

# --- Streamer CRUD ---

def get_all_streamers() -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        rows = cursor.execute("SELECT * FROM streamers").fetchall()
        return [dict(row) for row in rows]

def add_streamer(username: str) -> bool:
    clean_username = username.strip().lower()
    try:
        with get_connection() as conn:
            conn.execute("INSERT INTO streamers (username) VALUES (?)", (clean_username,))
            conn.commit()
            return True
    except sqlite3.IntegrityError:
        return False

def delete_streamer(streamer_id: int):
    with get_connection() as conn:
        conn.execute("DELETE FROM streamers WHERE id = ?", (streamer_id,))
        conn.commit()

def toggle_record_next(streamer_id: int, state: bool):
    with get_connection() as conn:
        conn.execute(
            "UPDATE streamers SET record_next = ? WHERE id = ?", 
            (1 if state else 0, streamer_id)
        )
        conn.commit()

def update_streamer_status(username: str, status: str, title: str = ""):
    with get_connection() as conn:
        conn.execute(
            "UPDATE streamers SET status = ?, current_title = ? WHERE username = ?",
            (status, title, username.lower())
        )
        conn.commit()

# --- Schedule CRUD ---

def add_schedule(streamer_id: int, day_of_week: int, start_time: str, end_time: str):
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO schedules (streamer_id, day_of_week, start_time, end_time) VALUES (?, ?, ?, ?)",
            (streamer_id, day_of_week, start_time, end_time)
        )
        conn.commit()

def get_schedules_for_streamer(streamer_id: int) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        rows = cursor.execute(
            "SELECT * FROM schedules WHERE streamer_id = ?", (streamer_id,)
        ).fetchall()
        return [dict(row) for row in rows]

def delete_schedule(schedule_id: int):
    with get_connection() as conn:
        conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
        conn.commit()

# --- Recordings CRUD ---

def insert_recording(streamer_id: int, filename: str, file_path: str, title: str,
                     recorded_at: str, duration_seconds: float, file_size_bytes: int):
    with get_connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO recordings "
            "(streamer_id, filename, file_path, title, recorded_at, duration_seconds, file_size_bytes) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (streamer_id, filename, file_path, title, recorded_at, duration_seconds, file_size_bytes)
        )
        conn.commit()

def get_recordings_for_streamer(streamer_id: int) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        rows = cursor.execute(
            "SELECT * FROM recordings WHERE streamer_id = ? AND deleted_at IS NULL "
            "ORDER BY recorded_at DESC, id DESC",
            (streamer_id,)
        ).fetchall()
        return [dict(row) for row in rows]

def soft_delete_recording(recording_id: int) -> bool:
    """Marks a recording as deleted without removing its file. Returns True if the row was updated."""
    deleted_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE recordings SET deleted_at = ? WHERE id = ? AND deleted_at IS NULL",
            (deleted_at, recording_id)
        )
        conn.commit()
        return cursor.rowcount > 0

def get_expired_soft_deleted_recordings(retention_hours: int = 24) -> List[Dict[str, Any]]:
    """Returns recordings whose soft-delete grace period has elapsed."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=retention_hours)).isoformat()
    with get_connection() as conn:
        cursor = conn.cursor()
        rows = cursor.execute(
            "SELECT * FROM recordings WHERE deleted_at IS NOT NULL AND deleted_at <= ?",
            (cutoff,)
        ).fetchall()
        return [dict(row) for row in rows]

def hard_delete_recording(recording_id: int):
    with get_connection() as conn:
        conn.execute("DELETE FROM recordings WHERE id = ?", (recording_id,))
        conn.commit()

def get_recording(recording_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        row = cursor.execute("SELECT * FROM recordings WHERE id = ?", (recording_id,)).fetchone()
        return dict(row) if row else None

def get_all_recordings() -> List[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.cursor()
        rows = cursor.execute("SELECT * FROM recordings").fetchall()
        return [dict(row) for row in rows]

# --- Settings ---

def set_setting(key: str, value: str):
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value)
        )
        conn.commit()

def get_setting(key: str) -> Optional[str]:
    with get_connection() as conn:
        cursor = conn.cursor()
        row = cursor.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None