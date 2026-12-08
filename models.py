import sqlite3
import os
from datetime import datetime
from contextlib import contextmanager

DATABASE_PATH = 'infoboard.db'


@contextmanager
def get_db():
    """Context manager for database connections."""
    conn = sqlite3.connect(DATABASE_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA synchronous=NORMAL')
    conn.execute('PRAGMA busy_timeout=5000')
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    """Initialize the database with required tables and migrate legacy data."""
    with get_db() as conn:
        # WAL mode minimizes SD card write amplification compared to rollback journals
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS displays (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                slug TEXT NOT NULL UNIQUE,
                width INTEGER NOT NULL DEFAULT 1920,
                height INTEGER NOT NULL DEFAULT 1080,
                selected_media_id INTEGER NOT NULL DEFAULT 0,
                cycle_interval INTEGER NOT NULL DEFAULT 10,
                background_color TEXT NOT NULL DEFAULT '#ffffff',
                progress_indicator TEXT NOT NULL DEFAULT 'countdown',
                video_fit TEXT NOT NULL DEFAULT 'contain'
            )
        ''')

        # Migrate: add video_fit column if upgrading from older schema
        try:
            conn.execute("ALTER TABLE displays ADD COLUMN video_fit TEXT NOT NULL DEFAULT 'contain'")
        except Exception:
            pass  # Column already exists

        # Migrate: add ambient_bg column if upgrading from older schema
        try:
            conn.execute("ALTER TABLE displays ADD COLUMN ambient_bg INTEGER NOT NULL DEFAULT 1")
        except Exception:
            pass  # Column already exists

        # Migrate: add layout_preset column if upgrading from older schema
        try:
            conn.execute("ALTER TABLE displays ADD COLUMN layout_preset TEXT NOT NULL DEFAULT 'fullscreen'")
        except Exception:
            pass  # Column already exists

        # Migrate: add cec_device column if upgrading from older schema
        try:
            conn.execute("ALTER TABLE displays ADD COLUMN cec_device TEXT NOT NULL DEFAULT ''")
        except Exception:
            pass  # Column already exists

        # Migrate: add power_schedule_paused_from/until columns if upgrading from older schema
        try:
            conn.execute("ALTER TABLE displays ADD COLUMN power_schedule_paused_until TEXT NOT NULL DEFAULT ''")
        except Exception:
            pass  # Column already exists

        try:
            conn.execute("ALTER TABLE displays ADD COLUMN power_schedule_paused_from TEXT NOT NULL DEFAULT ''")
        except Exception:
            pass  # Column already exists

        conn.execute('''
            CREATE UNIQUE INDEX IF NOT EXISTS idx_displays_cec_device
            ON displays(cec_device)
            WHERE cec_device != ''
        ''')

        # Migrate: add burn-in protection columns if upgrading from older schema
        try:
            conn.execute("ALTER TABLE displays ADD COLUMN burn_in_mode TEXT NOT NULL DEFAULT 'off'")
        except Exception:
            pass  # Column already exists

        try:
            conn.execute("ALTER TABLE displays ADD COLUMN burn_in_interval INTEGER NOT NULL DEFAULT 60")
        except Exception:
            pass  # Column already exists

        # Migrate: add header & ticker columns if upgrading from older schema
        for _col_sql in (
            "ALTER TABLE displays ADD COLUMN header_enabled INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE displays ADD COLUMN header_title TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE displays ADD COLUMN header_show_clock INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE displays ADD COLUMN header_logo TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE displays ADD COLUMN ticker_enabled INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE displays ADD COLUMN ticker_speed INTEGER NOT NULL DEFAULT 60",
            "ALTER TABLE displays ADD COLUMN browser_restart_mode TEXT NOT NULL DEFAULT 'off'",
            "ALTER TABLE displays ADD COLUMN browser_restart_time TEXT NOT NULL DEFAULT '04:00'",
            "ALTER TABLE displays ADD COLUMN browser_restart_weekday INTEGER NOT NULL DEFAULT 6",
            "ALTER TABLE displays ADD COLUMN browser_restart_interval INTEGER NOT NULL DEFAULT 24",
        ):
            try:
                conn.execute(_col_sql)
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

        conn.execute('''
            CREATE TABLE IF NOT EXISTS media_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                content_type TEXT NOT NULL,
                filename TEXT,
                original_name TEXT NOT NULL,
                url TEXT,
                upload_date TIMESTAMP NOT NULL,
                file_size INTEGER NOT NULL DEFAULT 0,
                scale_to_fit INTEGER NOT NULL DEFAULT 0,
                user_id INTEGER NOT NULL DEFAULT 0,
                protected INTEGER NOT NULL DEFAULT 0
            )
        ''')

        # Migrate: add scale_to_fit column if upgrading from older schema
        try:
            conn.execute("ALTER TABLE media_items ADD COLUMN scale_to_fit INTEGER NOT NULL DEFAULT 0")
        except Exception:
            pass  # Column already exists

        # Migrate: add protected column if upgrading from older schema
        try:
            conn.execute("ALTER TABLE media_items ADD COLUMN protected INTEGER NOT NULL DEFAULT 0")
        except Exception:
            pass  # Column already exists

        conn.execute('''
            CREATE TABLE IF NOT EXISTS pdf_renders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                media_id INTEGER NOT NULL,
                display_id INTEGER NOT NULL,
                page_number INTEGER NOT NULL,
                render_filename TEXT NOT NULL,
                UNIQUE(media_id, display_id, page_number)
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS pdf_spread_renders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                media_id INTEGER NOT NULL,
                display_id INTEGER NOT NULL,
                spread_type TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                render_filename TEXT NOT NULL,
                UNIQUE(media_id, display_id, spread_type, page_number)
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS gallery_images (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                media_id INTEGER NOT NULL,
                filename TEXT NOT NULL,
                original_name TEXT NOT NULL,
                file_size INTEGER NOT NULL DEFAULT 0,
                position INTEGER NOT NULL DEFAULT 0
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS playlist_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                display_id INTEGER NOT NULL,
                media_id INTEGER NOT NULL,
                duration INTEGER NOT NULL DEFAULT 10,
                position INTEGER NOT NULL DEFAULT 0
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS zones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                display_id INTEGER NOT NULL,
                zone_index INTEGER NOT NULL,
                selected_media_id INTEGER NOT NULL DEFAULT 0,
                cycle_interval INTEGER NOT NULL DEFAULT 10,
                UNIQUE(display_id, zone_index),
                FOREIGN KEY (display_id) REFERENCES displays(id)
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS zone_playlist_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                zone_id INTEGER NOT NULL,
                media_id INTEGER NOT NULL,
                duration INTEGER NOT NULL DEFAULT 10,
                position INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (zone_id) REFERENCES zones(id)
            )
        ''')

        # Migrate: add spread_mode to playlist tables if upgrading
        try:
            conn.execute("ALTER TABLE playlist_items ADD COLUMN spread_mode TEXT NOT NULL DEFAULT 'none'")
        except Exception:
            pass  # Column already exists
        try:
            conn.execute("ALTER TABLE zone_playlist_items ADD COLUMN spread_mode TEXT NOT NULL DEFAULT 'none'")
        except Exception:
            pass  # Column already exists

        # Multi-user tables
        conn.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                display_name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                created_at TIMESTAMP NOT NULL
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS display_schedules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                display_id INTEGER NOT NULL,
                weekday INTEGER NOT NULL,
                user_id INTEGER NOT NULL DEFAULT 0,
                UNIQUE(display_id, weekday),
                FOREIGN KEY (display_id) REFERENCES displays(id)
            )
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

        conn.execute('''
            CREATE TABLE IF NOT EXISTS user_zone_permissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                display_id INTEGER NOT NULL,
                zone_index INTEGER NOT NULL,
                UNIQUE(user_id, display_id, zone_index),
                FOREIGN KEY (user_id) REFERENCES users(id),
                FOREIGN KEY (display_id) REFERENCES displays(id)
            )
        ''')

        for table in ('media_items', 'playlist_items', 'zone_playlist_items'):
            try:
                conn.execute(f'ALTER TABLE {table} ADD COLUMN user_id INTEGER NOT NULL DEFAULT 0')
            except Exception:
                pass  # Column already exists

        # Global settings (auto-cleanup only; display settings live in displays table)
        conn.execute('''
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        ''')
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('auto_cleanup_enabled', 'true')")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('auto_cleanup_days', '180')")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('log_retention_days', '30')")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('log_flush_interval_sec', '60')")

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

        # --- Migrate legacy pdf_files table if present ---
        legacy_table = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='pdf_files'"
        ).fetchone()

        if legacy_table:
            migrated = conn.execute(
                "SELECT COUNT(*) FROM media_items WHERE content_type = 'pdf'"
            ).fetchone()[0]

            if migrated == 0:
                old_pdfs = conn.execute(
                    'SELECT * FROM pdf_files ORDER BY upload_date ASC'
                ).fetchall()
                for pdf in old_pdfs:
                    conn.execute(
                        '''INSERT OR IGNORE INTO media_items
                           (content_type, filename, original_name, upload_date, file_size)
                           VALUES (?, ?, ?, ?, ?)''',
                        ('pdf', pdf['filename'], pdf['original_name'],
                         pdf['upload_date'], pdf['file_size'])
                    )

        # --- Create default display if none exist ---
        if conn.execute('SELECT COUNT(*) FROM displays').fetchone()[0] == 0:
            # Pull legacy per-display settings if available
            def _legacy(key, default):
                row = conn.execute(
                    'SELECT value FROM settings WHERE key = ?', (key,)
                ).fetchone()
                return row['value'] if row else default

            cycle_interval = int(_legacy('cycle_interval', '10'))
            background_color = _legacy('background_color', '#ffffff')
            progress_indicator = _legacy('progress_indicator', 'progress')

            # Map legacy selected_pdf_id → media_item id
            selected_media_id = 0
            old_sel_id = int(_legacy('selected_pdf_id', '0'))
            if old_sel_id > 0 and legacy_table:
                old_pdf = conn.execute(
                    'SELECT filename FROM pdf_files WHERE id = ?', (old_sel_id,)
                ).fetchone()
                if old_pdf:
                    media = conn.execute(
                        'SELECT id FROM media_items WHERE filename = ?',
                        (old_pdf['filename'],)
                    ).fetchone()
                    if media:
                        selected_media_id = media['id']

            conn.execute(
                '''INSERT INTO displays
                   (name, slug, width, height, selected_media_id,
                    cycle_interval, background_color, progress_indicator)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                ('Standard', 'default', 1920, 1080, selected_media_id,
                 cycle_interval, background_color, progress_indicator)
            )


# ---------- global settings ----------

def get_setting(key, default=None):
    with get_db() as conn:
        result = conn.execute(
            'SELECT value FROM settings WHERE key = ?', (key,)
        ).fetchone()
        return result['value'] if result else default


def set_setting(key, value):
    with get_db() as conn:
        conn.execute(
            'INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)',
            (key, str(value))
        )


def set_settings_batch(settings_map):
    """Persist multiple settings in a single SQLite transaction."""
    if not settings_map:
        return
    rows = [(str(k), str(v)) for k, v in settings_map.items()]
    with get_db() as conn:
        conn.executemany(
            'INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)',
            rows,
        )


# ---------- displays ----------

def get_all_displays():
    with get_db() as conn:
        return conn.execute('SELECT * FROM displays ORDER BY id').fetchall()


def get_display(display_id):
    with get_db() as conn:
        return conn.execute(
            'SELECT * FROM displays WHERE id = ?', (display_id,)
        ).fetchone()


def get_display_by_slug(slug):
    with get_db() as conn:
        return conn.execute(
            'SELECT * FROM displays WHERE slug = ?', (slug,)
        ).fetchone()


def create_display(name, slug, width, height):
    with get_db() as conn:
        conn.execute(
            "INSERT INTO displays (name, slug, width, height, progress_indicator) "
            "VALUES (?, ?, ?, ?, 'countdown')",
            (name, slug, width, height)
        )
        return conn.execute('SELECT last_insert_rowid()').fetchone()[0]


def update_display(display_id, **kwargs):
    allowed = {'name', 'width', 'height', 'selected_media_id',
               'cycle_interval', 'background_color', 'progress_indicator', 'video_fit', 'ambient_bg',
               'layout_preset', 'cec_device', 'power_schedule_paused_from', 'power_schedule_paused_until',
               'burn_in_mode', 'burn_in_interval',
               'browser_restart_mode', 'browser_restart_time',
               'browser_restart_weekday', 'browser_restart_interval',
               'header_enabled', 'header_title', 'header_show_clock', 'header_logo',
               'ticker_enabled', 'ticker_speed'}
    fields = [(k, v) for k, v in kwargs.items() if k in allowed and v is not None]
    if not fields:
        return
    set_clause = ', '.join(f'{k} = ?' for k, _ in fields)
    values = [v for _, v in fields] + [display_id]
    with get_db() as conn:
        conn.execute(f'UPDATE displays SET {set_clause} WHERE id = ?', values)
        if 'cycle_interval' in kwargs and kwargs['cycle_interval'] is not None:
            conn.execute(
                'UPDATE zones SET cycle_interval = ? WHERE display_id = ?',
                (kwargs['cycle_interval'], display_id)
            )


def delete_display(display_id):
    with get_db() as conn:
        conn.execute('DELETE FROM display_schedules WHERE display_id = ?', (display_id,))
        conn.execute('DELETE FROM display_power_schedules WHERE display_id = ?', (display_id,))
        conn.execute('DELETE FROM display_tickers WHERE display_id = ?', (display_id,))
        conn.execute('DELETE FROM user_zone_permissions WHERE display_id = ?', (display_id,))
        conn.execute('DELETE FROM playlist_items WHERE display_id = ?', (display_id,))
        zone_ids = [r['id'] for r in conn.execute(
            'SELECT id FROM zones WHERE display_id = ?', (display_id,)
        ).fetchall()]
        for zone_id in zone_ids:
            conn.execute('DELETE FROM zone_playlist_items WHERE zone_id = ?', (zone_id,))
        conn.execute('DELETE FROM zones WHERE display_id = ?', (display_id,))
        conn.execute('DELETE FROM displays WHERE id = ?', (display_id,))


# ---------- media items ----------

def add_media(content_type, original_name, filename=None, url=None, file_size=0, scale_to_fit=False, user_id=0):
    with get_db() as conn:
        conn.execute(
            '''INSERT INTO media_items
               (content_type, filename, original_name, url, upload_date, file_size, scale_to_fit, user_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
            (content_type, filename, original_name, url, datetime.now(), file_size, 1 if scale_to_fit else 0, user_id)
        )
        return conn.execute('SELECT last_insert_rowid()').fetchone()[0]


def get_media(media_id):
    with get_db() as conn:
        return conn.execute(
            'SELECT * FROM media_items WHERE id = ?', (media_id,)
        ).fetchone()


_MEDIA_SORT_COLUMNS = {
    'name': 'm.original_name COLLATE NOCASE',
    'type': 'm.content_type',
    'owner': 'owner_name COLLATE NOCASE',
    'date': 'm.upload_date',
    'size': 'm.file_size',
}


def _build_media_where(user_id=None, search=None, content_type=None, protected=None, include_shared=False, usage=None):
    clauses = []
    params = []
    if user_id is not None:
        if include_shared and user_id > 0:
            clauses.append('m.user_id IN (?, -1)')
            params.append(user_id)
        else:
            clauses.append('m.user_id = ?')
            params.append(user_id)
    if search:
        clauses.append('LOWER(m.original_name) LIKE ?')
        params.append(f'%{search.lower()}%')
    if content_type:
        clauses.append('m.content_type = ?')
        params.append(content_type)
    if protected is not None:
        clauses.append('COALESCE(m.protected, 0) = ?')
        params.append(1 if protected else 0)
    if usage == 'active':
        clauses.append(
            '(EXISTS (SELECT 1 FROM playlist_items pi WHERE pi.media_id = m.id) '
            'OR EXISTS (SELECT 1 FROM zone_playlist_items zpi WHERE zpi.media_id = m.id))'
        )
    elif usage == 'unused':
        clauses.append(
            '(NOT EXISTS (SELECT 1 FROM playlist_items pi WHERE pi.media_id = m.id) '
            'AND NOT EXISTS (SELECT 1 FROM zone_playlist_items zpi WHERE zpi.media_id = m.id))'
        )
    where = ('WHERE ' + ' AND '.join(clauses)) if clauses else ''
    return where, params


def get_all_media(limit=None, offset=0, user_id=None, search=None, content_type=None,
                  protected=None, sort_by='date', sort_dir='desc', include_shared=False, usage=None):
    where, params = _build_media_where(
        user_id=user_id, search=search, content_type=content_type,
        protected=protected, include_shared=include_shared, usage=usage
    )
    sort_col = _MEDIA_SORT_COLUMNS.get(sort_by, _MEDIA_SORT_COLUMNS['date'])
    direction = 'ASC' if str(sort_dir).lower() == 'asc' else 'DESC'
    with get_db() as conn:
        sql = f'''SELECT m.*,
                         CASE
                             WHEN m.user_id = -1 THEN 'Alle'
                             WHEN m.user_id = 0 THEN 'Admin'
                             ELSE COALESCE(u.display_name, 'Admin')
                         END AS owner_name
                  FROM media_items m
                  LEFT JOIN users u ON m.user_id = u.id
                  {where}
                  ORDER BY {sort_col} {direction}, m.id DESC'''
        if limit:
            sql += ' LIMIT ? OFFSET ?'
            params.extend([limit, offset])
        return conn.execute(sql, params).fetchall()


def get_url_media_by_url(url):
    """Return the media_item with content_type='url' matching this URL, or None."""
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM media_items WHERE content_type = 'url' AND url = ?", (url,)
        ).fetchone()


def get_all_pdf_media():
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM media_items WHERE content_type = 'pdf'"
        ).fetchall()


def get_media_count(user_id=None, search=None, content_type=None, protected=None, include_shared=False, usage=None):
    where, params = _build_media_where(
        user_id=user_id, search=search, content_type=content_type,
        protected=protected, include_shared=include_shared, usage=usage
    )
    with get_db() as conn:
        return conn.execute(
            f'SELECT COUNT(*) FROM media_items m {where}', params
        ).fetchone()[0]


def get_media_usage_counts():
    """Return {media_id: count} of playlist & zone-playlist entries referencing each media item."""
    counts = {}
    with get_db() as conn:
        for table in ('playlist_items', 'zone_playlist_items'):
            rows = conn.execute(
                f'SELECT media_id, COUNT(*) AS cnt FROM {table} GROUP BY media_id'
            ).fetchall()
            for r in rows:
                counts[r['media_id']] = counts.get(r['media_id'], 0) + r['cnt']
    return counts


def get_newest_media(user_id=None):
    with get_db() as conn:
        if user_id is not None:
            return conn.execute(
                'SELECT * FROM media_items WHERE user_id = ? ORDER BY upload_date DESC LIMIT 1',
                (user_id,)
            ).fetchone()
        return conn.execute(
            'SELECT * FROM media_items ORDER BY upload_date DESC LIMIT 1'
        ).fetchone()


def update_media_scale_to_fit(media_id, scale_to_fit):
    with get_db() as conn:
        conn.execute(
            'UPDATE media_items SET scale_to_fit = ? WHERE id = ?',
            (1 if scale_to_fit else 0, media_id)
        )


def update_media_url(media_id, url):
    with get_db() as conn:
        conn.execute('UPDATE media_items SET url = ? WHERE id = ?', (url, media_id))


def update_media_name(media_id, new_name):
    with get_db() as conn:
        conn.execute(
            'UPDATE media_items SET original_name = ? WHERE id = ?',
            (new_name, media_id)
        )


def update_media_owner(media_id, user_id):
    with get_db() as conn:
        conn.execute(
            'UPDATE media_items SET user_id = ? WHERE id = ?',
            (user_id, media_id)
        )


def set_media_protected(media_id, protected):
    with get_db() as conn:
        conn.execute(
            'UPDATE media_items SET protected = ? WHERE id = ?',
            (1 if protected else 0, media_id)
        )


def _delete_media_in_conn(conn, media_id):
    """Delete a media item within an existing DB connection. Returns cleanup dict or None."""
    item = conn.execute(
        'SELECT * FROM media_items WHERE id = ?', (media_id,)
    ).fetchone()
    if not item:
        return None

    renders = conn.execute(
        'SELECT display_id, render_filename FROM pdf_renders WHERE media_id = ?',
        (media_id,)
    ).fetchall()

    spread_renders = conn.execute(
        'SELECT display_id, render_filename FROM pdf_spread_renders WHERE media_id = ?',
        (media_id,)
    ).fetchall()

    gallery_images = []
    if item['content_type'] == 'gallery':
        gallery_images = conn.execute(
            'SELECT filename FROM gallery_images WHERE media_id = ?', (media_id,)
        ).fetchall()
        conn.execute('DELETE FROM gallery_images WHERE media_id = ?', (media_id,))

    conn.execute('DELETE FROM pdf_renders WHERE media_id = ?', (media_id,))
    conn.execute('DELETE FROM pdf_spread_renders WHERE media_id = ?', (media_id,))
    conn.execute('DELETE FROM playlist_items WHERE media_id = ?', (media_id,))
    conn.execute('DELETE FROM zone_playlist_items WHERE media_id = ?', (media_id,))
    conn.execute('DELETE FROM media_items WHERE id = ?', (media_id,))
    conn.execute(
        'UPDATE displays SET selected_media_id = 0 WHERE selected_media_id = ?',
        (media_id,)
    )
    conn.execute(
        'UPDATE zones SET selected_media_id = 0 WHERE selected_media_id = ?',
        (media_id,)
    )

    return {
        'filename': item['filename'],
        'renders': (
            [(r['display_id'], r['render_filename']) for r in renders] +
            [(r['display_id'], r['render_filename']) for r in spread_renders]
        ),
        'gallery_images': [r['filename'] for r in gallery_images],
    }


def delete_media(media_id):
    """Delete a media item. Returns dict {filename, renders} for filesystem cleanup."""
    with get_db() as conn:
        return _delete_media_in_conn(conn, media_id)


# ---------- pdf renders ----------

def get_pdf_page_count(media_id, display_id):
    with get_db() as conn:
        return conn.execute(
            'SELECT COUNT(*) FROM pdf_renders WHERE media_id = ? AND display_id = ?',
            (media_id, display_id)
        ).fetchone()[0]


def get_all_pdf_page_counts():
    """Return {media_id: page_count} for all rendered PDFs (display-agnostic)."""
    with get_db() as conn:
        rows = conn.execute(
            '''SELECT media_id,
                      COUNT(*) / COUNT(DISTINCT display_id) AS cnt
               FROM pdf_renders
               GROUP BY media_id'''
        ).fetchall()
    return {r['media_id']: r['cnt'] for r in rows}


def add_pdf_render(media_id, display_id, page_number, render_filename):
    with get_db() as conn:
        conn.execute(
            '''INSERT OR REPLACE INTO pdf_renders
               (media_id, display_id, page_number, render_filename)
               VALUES (?, ?, ?, ?)''',
            (media_id, display_id, page_number, render_filename)
        )


def add_pdf_renders_batch(media_id, display_id, page_entries):
    """Insert multiple pdf_renders rows in a single transaction.
    `page_entries` is an iterable of (page_number, render_filename)."""
    rows = [(media_id, display_id, page_num, fname) for page_num, fname in page_entries]
    if not rows:
        return
    with get_db() as conn:
        conn.executemany(
            '''INSERT OR REPLACE INTO pdf_renders
               (media_id, display_id, page_number, render_filename)
               VALUES (?, ?, ?, ?)''',
            rows,
        )


def get_pdf_renders(media_id, display_id):
    with get_db() as conn:
        return conn.execute(
            '''SELECT * FROM pdf_renders
               WHERE media_id = ? AND display_id = ?
               ORDER BY page_number''',
            (media_id, display_id)
        ).fetchall()


def delete_pdf_renders(media_id, display_id):
    """Delete renders for a media+display pair. Returns list of render filenames."""
    with get_db() as conn:
        renders = conn.execute(
            '''SELECT render_filename FROM pdf_renders
               WHERE media_id = ? AND display_id = ?''',
            (media_id, display_id)
        ).fetchall()
        conn.execute(
            'DELETE FROM pdf_renders WHERE media_id = ? AND display_id = ?',
            (media_id, display_id)
        )
        return [r['render_filename'] for r in renders]


def delete_pdf_renders_for_display(display_id):
    """Delete all renders for a display. Returns list of render filenames."""
    with get_db() as conn:
        renders = conn.execute(
            'SELECT render_filename FROM pdf_renders WHERE display_id = ?',
            (display_id,)
        ).fetchall()
        conn.execute('DELETE FROM pdf_renders WHERE display_id = ?', (display_id,))
        return [r['render_filename'] for r in renders]


# ---------- pdf spread renders ----------

def add_pdf_spread_render(media_id, display_id, spread_type, page_number, render_filename):
    with get_db() as conn:
        conn.execute(
            '''INSERT OR REPLACE INTO pdf_spread_renders
               (media_id, display_id, spread_type, page_number, render_filename)
               VALUES (?, ?, ?, ?, ?)''',
            (media_id, display_id, spread_type, page_number, render_filename)
        )


def add_pdf_spread_renders_batch(media_id, display_id, spread_entries):
    """Insert multiple pdf_spread_renders rows in a single transaction.
    `spread_entries` is an iterable of (spread_type, page_number, render_filename)."""
    rows = [
        (media_id, display_id, spread_type, page_num, fname)
        for spread_type, page_num, fname in spread_entries
    ]
    if not rows:
        return
    with get_db() as conn:
        conn.executemany(
            '''INSERT OR REPLACE INTO pdf_spread_renders
               (media_id, display_id, spread_type, page_number, render_filename)
               VALUES (?, ?, ?, ?, ?)''',
            rows,
        )


def delete_pdf_spread_renders_by_type(media_id, display_id, spread_type):
    """Delete spread renders of one spread_type for a media+display pair. Returns filenames."""
    with get_db() as conn:
        rows = conn.execute(
            '''SELECT render_filename FROM pdf_spread_renders
               WHERE media_id = ? AND display_id = ? AND spread_type = ?''',
            (media_id, display_id, spread_type)
        ).fetchall()
        if rows:
            conn.execute(
                '''DELETE FROM pdf_spread_renders
                   WHERE media_id = ? AND display_id = ? AND spread_type = ?''',
                (media_id, display_id, spread_type)
            )
        return [r['render_filename'] for r in rows]


def get_pdf_spread_renders(media_id, display_id, spread_type):
    with get_db() as conn:
        return conn.execute(
            '''SELECT * FROM pdf_spread_renders
               WHERE media_id = ? AND display_id = ? AND spread_type = ?
               ORDER BY page_number''',
            (media_id, display_id, spread_type)
        ).fetchall()


def delete_pdf_spread_renders(media_id, display_id):
    """Delete spread renders for a media+display pair. Returns list of filenames."""
    with get_db() as conn:
        rows = conn.execute(
            'SELECT render_filename FROM pdf_spread_renders WHERE media_id = ? AND display_id = ?',
            (media_id, display_id)
        ).fetchall()
        conn.execute(
            'DELETE FROM pdf_spread_renders WHERE media_id = ? AND display_id = ?',
            (media_id, display_id)
        )
        return [r['render_filename'] for r in rows]


def delete_pdf_spread_renders_for_display(display_id):
    """Delete all spread renders for a display. Returns list of filenames."""
    with get_db() as conn:
        rows = conn.execute(
            'SELECT render_filename FROM pdf_spread_renders WHERE display_id = ?',
            (display_id,)
        ).fetchall()
        conn.execute('DELETE FROM pdf_spread_renders WHERE display_id = ?', (display_id,))
        return [r['render_filename'] for r in rows]


# ---------- cleanup ----------

def cleanup_old_media(upload_folder):
    """Delete file-based media items older than the configured threshold."""
    from datetime import timedelta

    if get_setting('auto_cleanup_enabled', 'true').lower() != 'true':
        return 0

    cleanup_days = int(get_setting('auto_cleanup_days', '180'))
    cutoff_date = datetime.now() - timedelta(days=cleanup_days)

    with get_db() as conn:
        # Collect all actively-selected media IDs across displays and playlists
        active_ids = set()
        displays = conn.execute('SELECT id, selected_media_id FROM displays').fetchall()
        for d in displays:
            sid = d['selected_media_id']
            if sid == 0:
                newest = conn.execute(
                    'SELECT id FROM media_items WHERE user_id = 0 ORDER BY upload_date DESC LIMIT 1'
                ).fetchone()
                if newest:
                    active_ids.add(newest['id'])
            else:
                active_ids.add(sid)

        for row in conn.execute('SELECT DISTINCT media_id FROM playlist_items').fetchall():
            active_ids.add(row['media_id'])
        for row in conn.execute('SELECT DISTINCT media_id FROM zone_playlist_items').fetchall():
            active_ids.add(row['media_id'])

        if active_ids:
            placeholders = ','.join('?' * len(active_ids))
            old_items = conn.execute(
                f'''SELECT * FROM media_items
                    WHERE upload_date < ?
                    AND filename IS NOT NULL
                    AND COALESCE(protected, 0) = 0
                    AND id NOT IN ({placeholders})''',
                [cutoff_date, *active_ids]
            ).fetchall()
        else:
            old_items = conn.execute(
                '''SELECT * FROM media_items
                   WHERE upload_date < ?
                   AND filename IS NOT NULL
                   AND COALESCE(protected, 0) = 0''',
                (cutoff_date,)
            ).fetchall()

        deleted_count = 0
        for item in old_items:
            renders = conn.execute(
                'SELECT display_id, render_filename FROM pdf_renders WHERE media_id = ?',
                (item['id'],)
            ).fetchall()
            conn.execute('DELETE FROM pdf_renders WHERE media_id = ?', (item['id'],))
            conn.execute('DELETE FROM media_items WHERE id = ?', (item['id'],))

            filepath = os.path.join(upload_folder, item['filename'])
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                    deleted_count += 1
                except OSError:
                    pass

            for r in renders:
                render_path = os.path.join('renders', str(r['display_id']), r['render_filename'])
                if os.path.exists(render_path):
                    try:
                        os.remove(render_path)
                    except OSError:
                        pass

        return deleted_count


# ---------- playlists ----------

def get_playlist_items(display_id, user_id=0):
    """Return ordered playlist items joined with media info."""
    with get_db() as conn:
        return conn.execute(
            '''SELECT pi.id, pi.display_id, pi.media_id, pi.duration, pi.position, pi.spread_mode, pi.user_id,
                      m.content_type, m.original_name, m.filename, m.url, m.scale_to_fit
               FROM playlist_items pi
               JOIN media_items m ON pi.media_id = m.id
               WHERE pi.display_id = ? AND pi.user_id = ?
               ORDER BY pi.position''',
            (display_id, user_id)
        ).fetchall()


def add_playlist_item(display_id, media_id, duration, user_id=0):
    with get_db() as conn:
        max_pos = conn.execute(
            'SELECT COALESCE(MAX(position), 0) FROM playlist_items WHERE display_id = ? AND user_id = ?',
            (display_id, user_id)
        ).fetchone()[0]
        conn.execute(
            'INSERT INTO playlist_items (display_id, media_id, duration, position, user_id) VALUES (?, ?, ?, ?, ?)',
            (display_id, media_id, duration, max_pos + 1, user_id)
        )
        return conn.execute('SELECT last_insert_rowid()').fetchone()[0]


def remove_playlist_item(item_id, display_id, user_id=0):
    with get_db() as conn:
        conn.execute(
            'DELETE FROM playlist_items WHERE id = ? AND display_id = ? AND user_id = ?',
            (item_id, display_id, user_id)
        )
        # Repack positions to stay gapless
        items = conn.execute(
            'SELECT id FROM playlist_items WHERE display_id = ? AND user_id = ? ORDER BY position',
            (display_id, user_id)
        ).fetchall()
        for i, row in enumerate(items, 1):
            conn.execute('UPDATE playlist_items SET position = ? WHERE id = ?', (i, row['id']))


def update_playlist_item_duration(item_id, display_id, duration, user_id=0):
    with get_db() as conn:
        conn.execute(
            'UPDATE playlist_items SET duration = ? WHERE id = ? AND display_id = ? AND user_id = ?',
            (duration, item_id, display_id, user_id)
        )


def update_playlist_item_spread_mode(item_id, display_id, spread_mode, user_id=0):
    with get_db() as conn:
        conn.execute(
            'UPDATE playlist_items SET spread_mode = ? WHERE id = ? AND display_id = ? AND user_id = ?',
            (spread_mode, item_id, display_id, user_id)
        )


def reorder_playlist_items(display_id, ordered_ids, user_id=0):
    """Set positions from an ordered list of item IDs."""
    with get_db() as conn:
        for i, item_id in enumerate(ordered_ids, 1):
            conn.execute(
                'UPDATE playlist_items SET position = ? WHERE id = ? AND display_id = ? AND user_id = ?',
                (i, item_id, display_id, user_id)
            )


def move_playlist_item(item_id, display_id, direction, user_id=0):
    """Swap item with its neighbour. direction: -1 = up, +1 = down."""
    with get_db() as conn:
        items = conn.execute(
            'SELECT id, position FROM playlist_items WHERE display_id = ? AND user_id = ? ORDER BY position',
            (display_id, user_id)
        ).fetchall()
        ids = [row['id'] for row in items]
        if item_id not in ids:
            return
        idx = ids.index(item_id)
        swap_idx = idx + direction
        if swap_idx < 0 or swap_idx >= len(ids):
            return
        pos_a = items[idx]['position']
        pos_b = items[swap_idx]['position']
        conn.execute('UPDATE playlist_items SET position = ? WHERE id = ?', (pos_b, ids[idx]))
        conn.execute('UPDATE playlist_items SET position = ? WHERE id = ?', (pos_a, ids[swap_idx]))


# ---------- galleries ----------

def add_gallery(name, user_id=0):
    with get_db() as conn:
        conn.execute(
            'INSERT INTO media_items (content_type, original_name, upload_date, file_size, user_id) VALUES (?, ?, ?, ?, ?)',
            ('gallery', name, datetime.now(), 0, user_id)
        )
        return conn.execute('SELECT last_insert_rowid()').fetchone()[0]


def get_gallery_images(media_id):
    with get_db() as conn:
        return conn.execute(
            'SELECT * FROM gallery_images WHERE media_id = ? ORDER BY position',
            (media_id,)
        ).fetchall()


def add_gallery_image(media_id, filename, original_name, file_size):
    with get_db() as conn:
        max_pos = conn.execute(
            'SELECT COALESCE(MAX(position), 0) FROM gallery_images WHERE media_id = ?',
            (media_id,)
        ).fetchone()[0]
        conn.execute(
            'INSERT INTO gallery_images (media_id, filename, original_name, file_size, position) VALUES (?, ?, ?, ?, ?)',
            (media_id, filename, original_name, file_size, max_pos + 1)
        )
        return conn.execute('SELECT last_insert_rowid()').fetchone()[0]


def remove_gallery_image(image_id, media_id):
    """Delete one image from a gallery. Returns filename for filesystem cleanup, or None."""
    with get_db() as conn:
        row = conn.execute(
            'SELECT filename FROM gallery_images WHERE id = ? AND media_id = ?',
            (image_id, media_id)
        ).fetchone()
        if not row:
            return None
        conn.execute(
            'DELETE FROM gallery_images WHERE id = ? AND media_id = ?',
            (image_id, media_id)
        )
        items = conn.execute(
            'SELECT id FROM gallery_images WHERE media_id = ? ORDER BY position',
            (media_id,)
        ).fetchall()
        for i, r in enumerate(items, 1):
            conn.execute('UPDATE gallery_images SET position = ? WHERE id = ?', (i, r['id']))
        return row['filename']


def reorder_gallery_images(media_id, ordered_ids):
    with get_db() as conn:
        for i, image_id in enumerate(ordered_ids, 1):
            conn.execute(
                'UPDATE gallery_images SET position = ? WHERE id = ? AND media_id = ?',
                (i, image_id, media_id)
            )


# ---------- zones ----------

def get_zones_for_display(display_id):
    with get_db() as conn:
        return conn.execute(
            'SELECT * FROM zones WHERE display_id = ? ORDER BY zone_index',
            (display_id,)
        ).fetchall()


def get_zone(zone_id):
    with get_db() as conn:
        return conn.execute('SELECT * FROM zones WHERE id = ?', (zone_id,)).fetchone()


def get_zone_by_display_and_index(display_id, zone_index):
    with get_db() as conn:
        return conn.execute(
            'SELECT * FROM zones WHERE display_id = ? AND zone_index = ?',
            (display_id, zone_index)
        ).fetchone()


def create_zone(display_id, zone_index):
    with get_db() as conn:
        disp = conn.execute(
            'SELECT cycle_interval FROM displays WHERE id = ?', (display_id,)
        ).fetchone()
        cycle_interval = disp['cycle_interval'] if (disp and disp['cycle_interval']) else 10
        conn.execute(
            'INSERT OR IGNORE INTO zones (display_id, zone_index, cycle_interval) VALUES (?, ?, ?)',
            (display_id, zone_index, cycle_interval)
        )
        return conn.execute(
            'SELECT id FROM zones WHERE display_id = ? AND zone_index = ?',
            (display_id, zone_index)
        ).fetchone()['id']


def delete_zone(zone_id):
    with get_db() as conn:
        conn.execute('DELETE FROM zone_playlist_items WHERE zone_id = ?', (zone_id,))
        conn.execute('DELETE FROM zones WHERE id = ?', (zone_id,))


def update_zone_settings(zone_id, selected_media_id, cycle_interval):
    with get_db() as conn:
        conn.execute(
            'UPDATE zones SET selected_media_id = ?, cycle_interval = ? WHERE id = ?',
            (selected_media_id, cycle_interval, zone_id)
        )


def get_zone_playlist_items(zone_id, user_id=0):
    with get_db() as conn:
        return conn.execute(
            '''SELECT zpi.id, zpi.zone_id, zpi.media_id, zpi.duration, zpi.position, zpi.spread_mode, zpi.user_id,
                      m.content_type, m.original_name, m.filename, m.url, m.scale_to_fit
               FROM zone_playlist_items zpi
               JOIN media_items m ON zpi.media_id = m.id
               WHERE zpi.zone_id = ? AND zpi.user_id = ?
               ORDER BY zpi.position''',
            (zone_id, user_id)
        ).fetchall()


def add_zone_playlist_item(zone_id, media_id, duration, user_id=0):
    with get_db() as conn:
        max_pos = conn.execute(
            'SELECT COALESCE(MAX(position), 0) FROM zone_playlist_items WHERE zone_id = ? AND user_id = ?',
            (zone_id, user_id)
        ).fetchone()[0]
        conn.execute(
            'INSERT INTO zone_playlist_items (zone_id, media_id, duration, position, user_id) VALUES (?, ?, ?, ?, ?)',
            (zone_id, media_id, duration, max_pos + 1, user_id)
        )
        return conn.execute('SELECT last_insert_rowid()').fetchone()[0]


def remove_zone_playlist_item(item_id, zone_id, user_id=0):
    with get_db() as conn:
        conn.execute(
            'DELETE FROM zone_playlist_items WHERE id = ? AND zone_id = ? AND user_id = ?',
            (item_id, zone_id, user_id)
        )
        items = conn.execute(
            'SELECT id FROM zone_playlist_items WHERE zone_id = ? AND user_id = ? ORDER BY position',
            (zone_id, user_id)
        ).fetchall()
        for i, row in enumerate(items, 1):
            conn.execute('UPDATE zone_playlist_items SET position = ? WHERE id = ?', (i, row['id']))


def update_zone_playlist_item_duration(item_id, zone_id, duration, user_id=0):
    with get_db() as conn:
        conn.execute(
            'UPDATE zone_playlist_items SET duration = ? WHERE id = ? AND zone_id = ? AND user_id = ?',
            (duration, item_id, zone_id, user_id)
        )


def update_zone_playlist_item_spread_mode(item_id, zone_id, spread_mode, user_id=0):
    with get_db() as conn:
        conn.execute(
            'UPDATE zone_playlist_items SET spread_mode = ? WHERE id = ? AND zone_id = ? AND user_id = ?',
            (spread_mode, item_id, zone_id, user_id)
        )


def reorder_zone_playlist_items(zone_id, ordered_ids, user_id=0):
    with get_db() as conn:
        for i, item_id in enumerate(ordered_ids, 1):
            conn.execute(
                'UPDATE zone_playlist_items SET position = ? WHERE id = ? AND zone_id = ? AND user_id = ?',
                (i, item_id, zone_id, user_id)
            )


# ---------- users ----------

def get_all_users():
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE role != 'admin' ORDER BY display_name COLLATE NOCASE, id"
        ).fetchall()


def get_user(user_id):
    with get_db() as conn:
        return conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()


def get_user_by_username(username):
    with get_db() as conn:
        return conn.execute(
            'SELECT * FROM users WHERE LOWER(username) = LOWER(?)', (username,)
        ).fetchone()


def create_user(username, password_hash, display_name, role='user'):
    with get_db() as conn:
        conn.execute(
            'INSERT INTO users (username, password_hash, display_name, role, created_at) VALUES (?, ?, ?, ?, ?)',
            (username, password_hash, display_name, role, datetime.now())
        )
        return conn.execute('SELECT last_insert_rowid()').fetchone()[0]


def update_user(user_id, username=None, display_name=None, password_hash=None):
    fields = []
    values = []
    if username is not None:
        fields.append('username = ?')
        values.append(username)
    if display_name is not None:
        fields.append('display_name = ?')
        values.append(display_name)
    if password_hash is not None:
        fields.append('password_hash = ?')
        values.append(password_hash)
    if not fields:
        return
    values.append(user_id)
    with get_db() as conn:
        conn.execute(f"UPDATE users SET {', '.join(fields)} WHERE id = ?", values)


def delete_user(user_id):
    """Delete a user, reset their schedules, and delete their media items.
    Returns list of media cleanup dicts for physical file removal."""
    cleanups = []
    with get_db() as conn:
        conn.execute('DELETE FROM user_zone_permissions WHERE user_id = ?', (user_id,))
        conn.execute('UPDATE display_schedules SET user_id = 0 WHERE user_id = ?', (user_id,))
        conn.execute('DELETE FROM display_tickers WHERE user_id = ?', (user_id,))
        conn.execute('DELETE FROM playlist_items WHERE user_id = ?', (user_id,))
        conn.execute('DELETE FROM zone_playlist_items WHERE user_id = ?', (user_id,))
        media_rows = conn.execute(
            'SELECT id FROM media_items WHERE user_id = ?', (user_id,)
        ).fetchall()
        for row in media_rows:
            res = _delete_media_in_conn(conn, row['id'])
            if res:
                cleanups.append(res)
        conn.execute('DELETE FROM users WHERE id = ?', (user_id,))
    return cleanups


# ---------- display schedules ----------

def get_display_schedule(display_id):
    """Return {weekday (0..6): user_id} for a display (defaults to 0 = Admin)."""
    schedule = {wd: 0 for wd in range(7)}
    with get_db() as conn:
        rows = conn.execute(
            'SELECT weekday, user_id FROM display_schedules WHERE display_id = ?',
            (display_id,)
        ).fetchall()
        for r in rows:
            if 0 <= r['weekday'] <= 6:
                schedule[r['weekday']] = r['user_id']
    return schedule


def get_scheduled_user_for_display(display_id, weekday):
    with get_db() as conn:
        row = conn.execute(
            'SELECT user_id FROM display_schedules WHERE display_id = ? AND weekday = ?',
            (display_id, weekday)
        ).fetchone()
        return row['user_id'] if row else 0


def set_display_schedule(display_id, weekday, user_id):
    with get_db() as conn:
        conn.execute(
            '''INSERT INTO display_schedules (display_id, weekday, user_id)
               VALUES (?, ?, ?)
               ON CONFLICT(display_id, weekday) DO UPDATE SET user_id = excluded.user_id''',
            (display_id, weekday, user_id)
        )


def set_display_schedule_batch(display_id, weekday_user_map):
    """Save multiple weekday schedule assignments for a display in one transaction."""
    rows = [(display_id, int(wd), int(uid)) for wd, uid in weekday_user_map.items()]
    if not rows:
        return
    with get_db() as conn:
        conn.executemany(
            '''INSERT INTO display_schedules (display_id, weekday, user_id)
               VALUES (?, ?, ?)
               ON CONFLICT(display_id, weekday) DO UPDATE SET user_id = excluded.user_id''',
            rows,
        )


def get_user_weekdays_for_display(user_id, display_id):
    with get_db() as conn:
        rows = conn.execute(
            'SELECT weekday FROM display_schedules WHERE display_id = ? AND user_id = ? ORDER BY weekday',
            (display_id, user_id)
        ).fetchall()
        return [r['weekday'] for r in rows]


# ---------- user zone permissions ----------

def get_user_zone_permissions(user_id, display_id):
    """Return set of permitted zone_index ints for a user on a display."""
    with get_db() as conn:
        rows = conn.execute(
            'SELECT zone_index FROM user_zone_permissions WHERE user_id = ? AND display_id = ?',
            (user_id, display_id)
        ).fetchall()
        return {r['zone_index'] for r in rows}


def has_user_zone_permission(user_id, display_id, zone_index):
    with get_db() as conn:
        row = conn.execute(
            'SELECT 1 FROM user_zone_permissions WHERE user_id = ? AND display_id = ? AND zone_index = ?',
            (user_id, display_id, zone_index)
        ).fetchone()
        return row is not None


def set_user_zone_permissions(user_id, display_id, zone_indices):
    with get_db() as conn:
        conn.execute(
            'DELETE FROM user_zone_permissions WHERE user_id = ? AND display_id = ?',
            (user_id, display_id)
        )
        for zi in zone_indices:
            conn.execute(
                'INSERT OR IGNORE INTO user_zone_permissions (user_id, display_id, zone_index) VALUES (?, ?, ?)',
                (user_id, display_id, int(zi))
            )


# ---------- display CEC power schedules ----------

def get_display_by_cec_device(cec_device, exclude_display_id=None):
    """Return a display row that already uses `cec_device`, or None."""
    if not cec_device:
        return None
    with get_db() as conn:
        if exclude_display_id is not None:
            return conn.execute(
                'SELECT * FROM displays WHERE cec_device = ? AND id != ?',
                (cec_device, exclude_display_id)
            ).fetchone()
        return conn.execute(
            'SELECT * FROM displays WHERE cec_device = ?',
            (cec_device,)
        ).fetchone()


def get_display_power_schedule(display_id):
    """Return {weekday (0..6): {'power_on_time': str|None, 'power_off_time': str|None}}."""
    schedule = {
        wd: {'power_on_time': None, 'power_off_time': None}
        for wd in range(7)
    }
    with get_db() as conn:
        rows = conn.execute(
            '''SELECT weekday, power_on_time, power_off_time
               FROM display_power_schedules
               WHERE display_id = ?''',
            (display_id,)
        ).fetchall()
        for r in rows:
            if 0 <= r['weekday'] <= 6:
                schedule[r['weekday']] = {
                    'power_on_time': r['power_on_time'],
                    'power_off_time': r['power_off_time'],
                }
    return schedule


def set_display_power_schedule(display_id, weekday, power_on_time, power_off_time):
    with get_db() as conn:
        conn.execute(
            '''INSERT INTO display_power_schedules (display_id, weekday, power_on_time, power_off_time)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(display_id, weekday) DO UPDATE SET
                   power_on_time = excluded.power_on_time,
                   power_off_time = excluded.power_off_time''',
            (display_id, weekday, power_on_time, power_off_time)
        )


def set_display_power_schedule_batch(display_id, weekday_times_map):
    """Save multiple weekday CEC power times for a display in one transaction.
    `weekday_times_map` is {weekday: (power_on_time, power_off_time)}."""
    rows = [
        (display_id, int(wd), on_time, off_time)
        for wd, (on_time, off_time) in weekday_times_map.items()
    ]
    if not rows:
        return
    with get_db() as conn:
        conn.executemany(
            '''INSERT INTO display_power_schedules (display_id, weekday, power_on_time, power_off_time)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(display_id, weekday) DO UPDATE SET
                   power_on_time = excluded.power_on_time,
                   power_off_time = excluded.power_off_time''',
            rows,
        )


# ---------- display tickers ----------

def get_display_ticker(display_id, user_id=0):
    """Return ticker text for (display_id, user_id), or empty string."""
    with get_db() as conn:
        row = conn.execute(
            'SELECT text FROM display_tickers WHERE display_id = ? AND user_id = ?',
            (display_id, user_id)
        ).fetchone()
        return (row['text'] or '') if row else ''


def set_display_ticker(display_id, user_id, text):
    """Insert/update ticker text for (display_id, user_id); delete if empty."""
    cleaned = (text or '').strip()
    with get_db() as conn:
        if not cleaned:
            conn.execute(
                'DELETE FROM display_tickers WHERE display_id = ? AND user_id = ?',
                (display_id, user_id)
            )
        else:
            conn.execute(
                '''INSERT INTO display_tickers (display_id, user_id, text, updated_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(display_id, user_id) DO UPDATE SET
                       text = excluded.text,
                       updated_at = excluded.updated_at''',
                (display_id, user_id, cleaned, datetime.now())
            )


def get_all_display_tickers(display_id):
    """Return {user_id: text} for all non-empty tickers of a display."""
    with get_db() as conn:
        rows = conn.execute(
            'SELECT user_id, text FROM display_tickers WHERE display_id = ?',
            (display_id,)
        ).fetchall()
        return {r['user_id']: (r['text'] or '') for r in rows if (r['text'] or '').strip()}


# ---------- activity logs ----------

def insert_activity_logs_batch(entries):
    """Insert a batch of activity log dicts in a single SQLite transaction."""
    if not entries:
        return 0
    rows = [
        (
            e.get('created_at') or datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            e.get('category', 'system'),
            e.get('action', ''),
            e.get('actor', 'System'),
            e.get('actor_user_id'),
            e.get('target', ''),
            e.get('details', ''),
            e.get('ip', ''),
            e.get('level', 'info'),
        )
        for e in entries
    ]
    with get_db() as conn:
        conn.executemany(
            '''INSERT INTO activity_logs
               (created_at, category, action, actor, actor_user_id, target, details, ip, level)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            rows,
        )
    return len(rows)


def _build_activity_log_where(category=None, level=None, search=None, days=None, since=None):
    from datetime import timedelta
    clauses = []
    params = []
    if category:
        clauses.append('category = ?')
        params.append(category)
    if level:
        clauses.append('level = ?')
        params.append(level)
    if since:
        clauses.append('created_at >= ?')
        params.append(since)
    elif days and int(days) > 0:
        cutoff = (datetime.now() - timedelta(days=int(days))).strftime('%Y-%m-%d %H:%M:%S')
        clauses.append('created_at >= ?')
        params.append(cutoff)
    if search:
        like = f'%{search.lower()}%'
        clauses.append(
            '(LOWER(actor) LIKE ? OR LOWER(action) LIKE ? OR LOWER(target) LIKE ? '
            'OR LOWER(details) LIKE ? OR LOWER(ip) LIKE ?)'
        )
        params.extend([like, like, like, like, like])
    where = ('WHERE ' + ' AND '.join(clauses)) if clauses else ''
    return where, params


def get_activity_logs(limit=50, offset=0, category=None, level=None, search=None, days=None, since=None):
    where, params = _build_activity_log_where(
        category=category, level=level, search=search, days=days, since=since
    )
    with get_db() as conn:
        sql = f'''SELECT * FROM activity_logs
                  {where}
                  ORDER BY created_at DESC, id DESC
                  LIMIT ? OFFSET ?'''
        return conn.execute(sql, [*params, int(limit), int(offset)]).fetchall()


def get_activity_logs_count(category=None, level=None, search=None, days=None, since=None):
    where, params = _build_activity_log_where(
        category=category, level=level, search=search, days=days, since=since
    )
    with get_db() as conn:
        return conn.execute(f'SELECT COUNT(*) FROM activity_logs {where}', params).fetchone()[0]


def purge_old_activity_logs(retention_days):
    """Delete activity logs older than retention_days. Returns deleted row count.
    Checks existence first to avoid starting a write transaction when nothing is expired."""
    from datetime import timedelta
    days = max(1, int(retention_days))
    cutoff = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d %H:%M:%S')
    with get_db() as conn:
        has_expired = conn.execute(
            'SELECT 1 FROM activity_logs WHERE created_at < ? LIMIT 1', (cutoff,)
        ).fetchone()
        if not has_expired:
            return 0
        cur = conn.execute('DELETE FROM activity_logs WHERE created_at < ?', (cutoff,))
        return cur.rowcount or 0


def clear_activity_logs():
    """Delete all stored activity log rows."""
    with get_db() as conn:
        cur = conn.execute('DELETE FROM activity_logs')
        return cur.rowcount or 0



