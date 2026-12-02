"""Add CEC HDMI device assignment and daily power schedules per display."""
import os
import sqlite3

DATABASE_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'infoboard.db')


def run():
    conn = sqlite3.connect(DATABASE_PATH)
    try:
        try:
            conn.execute("ALTER TABLE displays ADD COLUMN cec_device TEXT NOT NULL DEFAULT ''")
        except Exception:
            pass  # Column already exists

        conn.execute('''
            CREATE UNIQUE INDEX IF NOT EXISTS idx_displays_cec_device
            ON displays(cec_device)
            WHERE cec_device != ''
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS display_power_schedules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                display_id INTEGER NOT NULL,
                weekday INTEGER NOT NULL,
                power_on_time TEXT,
                power_off_time TEXT,
                UNIQUE(display_id, weekday),
                FOREIGN KEY (display_id) REFERENCES displays(id)
            )
        ''')

        conn.commit()
        print('Migration 0007: CEC device column, unique index, and display_power_schedules table created')
    finally:
        conn.close()
