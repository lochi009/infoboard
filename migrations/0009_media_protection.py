"""Add protected flag to media_items to prevent automatic cleanup deletion."""
import os
import sqlite3

DATABASE_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'infoboard.db')


def run():
    conn = sqlite3.connect(DATABASE_PATH)
    try:
        try:
            conn.execute('ALTER TABLE media_items ADD COLUMN protected INTEGER NOT NULL DEFAULT 0')
        except Exception:
            pass  # Column already exists

        conn.commit()
        print('Migration 0009: protected column added to media_items')
    finally:
        conn.close()
