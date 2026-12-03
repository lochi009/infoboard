"""Add power_schedule_paused_until column to displays table."""
import os
import sqlite3

DATABASE_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'infoboard.db')


def run():
    conn = sqlite3.connect(DATABASE_PATH)
    try:
        try:
            conn.execute(
                "ALTER TABLE displays ADD COLUMN power_schedule_paused_until TEXT NOT NULL DEFAULT ''"
            )
        except Exception:
            pass  # Column already exists

        conn.commit()
        print('Migration 0011: power_schedule_paused_until column added to displays')
    finally:
        conn.close()
