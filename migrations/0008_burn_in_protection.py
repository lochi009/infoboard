"""Add per-display burn-in protection mode and screen-wash interval."""
import os
import sqlite3

DATABASE_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'infoboard.db')


def run():
    conn = sqlite3.connect(DATABASE_PATH)
    try:
        try:
            conn.execute("ALTER TABLE displays ADD COLUMN burn_in_mode TEXT NOT NULL DEFAULT 'off'")
        except Exception:
            pass  # Column already exists

        try:
            conn.execute("ALTER TABLE displays ADD COLUMN burn_in_interval INTEGER NOT NULL DEFAULT 60")
        except Exception:
            pass  # Column already exists

        conn.commit()
        print('Migration 0008: burn_in_mode and burn_in_interval columns added to displays')
    finally:
        conn.close()
