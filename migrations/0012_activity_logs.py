"""Add activity_logs table and default log settings."""
import os
import sqlite3

DATABASE_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'infoboard.db')


def run():
    conn = sqlite3.connect(DATABASE_PATH)
    try:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS activity_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                category TEXT NOT NULL,
                action TEXT NOT NULL,
                actor TEXT NOT NULL,
                actor_user_id INTEGER,
                target TEXT NOT NULL DEFAULT '',
                details TEXT NOT NULL DEFAULT '',
                ip TEXT NOT NULL DEFAULT '',
                level TEXT NOT NULL DEFAULT 'info'
            )
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_activity_logs_created_at
            ON activity_logs(created_at DESC)
        ''')
        conn.execute('''
            CREATE INDEX IF NOT EXISTS idx_activity_logs_category
            ON activity_logs(category)
        ''')
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('log_retention_days', '30')")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('log_flush_interval_sec', '60')")
        conn.commit()
        print('Migration 0012: activity_logs table and default log settings added')
    finally:
        conn.close()
