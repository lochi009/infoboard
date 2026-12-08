"""Add browser restart schedule columns to displays table."""
import os
import sqlite3

DATABASE_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'infoboard.db')


def run():
    conn = sqlite3.connect(DATABASE_PATH)
    try:
        for sql in (
            "ALTER TABLE displays ADD COLUMN browser_restart_mode TEXT NOT NULL DEFAULT 'off'",
            "ALTER TABLE displays ADD COLUMN browser_restart_time TEXT NOT NULL DEFAULT '04:00'",
            "ALTER TABLE displays ADD COLUMN browser_restart_weekday INTEGER NOT NULL DEFAULT 6",
            "ALTER TABLE displays ADD COLUMN browser_restart_interval INTEGER NOT NULL DEFAULT 24",
        ):
            try:
                conn.execute(sql)
            except Exception:
                pass  # Column already exists

        conn.commit()
        print('Migration 0015: browser_restart columns added to displays')
    finally:
        conn.close()
