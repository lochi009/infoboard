"""Add per-display header/clock settings and multi-user ticker support."""
import os
import sqlite3

DATABASE_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'infoboard.db')


def run():
    conn = sqlite3.connect(DATABASE_PATH)
    try:
        for col_sql in (
            "ALTER TABLE displays ADD COLUMN header_enabled INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE displays ADD COLUMN header_title TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE displays ADD COLUMN header_show_clock INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE displays ADD COLUMN ticker_enabled INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE displays ADD COLUMN ticker_speed INTEGER NOT NULL DEFAULT 60",
        ):
            try:
                conn.execute(col_sql)
            except Exception:
                pass  # Column already exists

        conn.execute('''
            CREATE TABLE IF NOT EXISTS display_tickers (
                display_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL DEFAULT 0,
                text TEXT NOT NULL DEFAULT '',
                updated_at TIMESTAMP,
                PRIMARY KEY (display_id, user_id),
                FOREIGN KEY (display_id) REFERENCES displays(id) ON DELETE CASCADE
            )
        ''')

        conn.commit()
        print('Migration 0010: header/clock settings and display_tickers table added')
    finally:
        conn.close()
