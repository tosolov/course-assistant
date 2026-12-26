from __future__ import annotations

import sqlite3
from datetime import datetime

from app.config import db_path, ensure_dirs


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def get_conn() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(str(db_path()), check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db() -> None:
    conn = get_conn()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS courses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                teacher TEXT DEFAULT '',
                location TEXT DEFAULT '',
                color TEXT DEFAULT '#3b82f6',
                note TEXT DEFAULT '',
                grading_json TEXT DEFAULT '[]',
                exam_json TEXT DEFAULT '{}',
                grading_source_lecture_id INTEGER NULL,
                analysis_status TEXT DEFAULT 'none',
                analysis_error TEXT DEFAULT '',
                materials_summary_md TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS course_slots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
                weekday INTEGER NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                weeks TEXT DEFAULT '[]',
                weeks_text TEXT DEFAULT '',
                location TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS lectures (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                course_id INTEGER NULL REFERENCES courses(id) ON DELETE SET NULL,
                title TEXT DEFAULT '',
                start_at TEXT NULL,
                duration_sec REAL NULL,
                start_source TEXT NULL,
                original_name TEXT NOT NULL,
                audio_path TEXT NOT NULL,
                audio_prep_status TEXT NOT NULL DEFAULT 'none',
                audio_prep_error TEXT DEFAULT '',
                audio_segments_json TEXT DEFAULT '[]',
                transcript_status TEXT NOT NULL DEFAULT 'none',
                transcript_progress REAL NOT NULL DEFAULT 0.0,
                transcript_path TEXT DEFAULT '',
                transcript_error TEXT DEFAULT '',
                analysis_status TEXT NOT NULL DEFAULT 'pending',
                summary_md TEXT DEFAULT '',
                key_points_json TEXT DEFAULT '[]',
                announcements_json TEXT DEFAULT '[]',
                analyzed_at TEXT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS materials (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
                lecture_id INTEGER NULL REFERENCES lectures(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                path TEXT NOT NULL,
                original_name TEXT NOT NULL,
                extracted_text TEXT DEFAULT '',
                text_path TEXT DEFAULT '',
                images_json TEXT DEFAULT '[]',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
                lecture_id INTEGER NULL REFERENCES lectures(id) ON DELETE SET NULL,
                title TEXT NOT NULL,
                description TEXT DEFAULT '',
                kind TEXT NOT NULL DEFAULT 'assignment',
                due_at TEXT NULL,
                due_text TEXT DEFAULT '',
                submission TEXT DEFAULT '',
                evidence TEXT DEFAULT '',
                confidence REAL DEFAULT 1.0,
                done INTEGER NOT NULL DEFAULT 0,
                user_edited INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        _ensure_column(conn, "courses", "materials_summary_md", "TEXT DEFAULT ''")
        _ensure_column(conn, "lectures", "audio_prep_status", "TEXT NOT NULL DEFAULT 'none'")
        _ensure_column(conn, "lectures", "audio_prep_error", "TEXT DEFAULT ''")
        _ensure_column(conn, "lectures", "audio_segments_json", "TEXT DEFAULT '[]'")
        _ensure_column(conn, "materials", "text_path", "TEXT DEFAULT ''")
        _ensure_column(conn, "materials", "images_json", "TEXT DEFAULT '[]'")
        conn.commit()
    finally:
        conn.close()
