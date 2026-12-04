"""Add per-display header logo column."""
import os
import sqlite3

DATABASE_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'infoboard.db')


def run():
    conn = sqlite3.connect(DATABASE_PATH)
    try:
        try:
            conn.execute("ALTER TABLE displays ADD COLUMN header_logo TEXT NOT NULL DEFAULT ''")
        except Exception:
            pass  # Column already exists

        conn.commit()
        print('Migration 0013: header_logo column added to displays')
    finally:
        conn.close()
