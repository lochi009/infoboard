"""SD-card-friendly RAM-buffered activity log writer."""
import atexit
from collections import deque
from datetime import datetime
import threading
import time

from models import (
    get_setting,
    insert_activity_logs_batch,
    purge_old_activity_logs,
)

LOG_FLUSH_MAX_BUFFER = 200
LOG_PURGE_INTERVAL_SEC = 86400  # Purge expired rows at most once per day
LOG_CATEGORIES = {
    'auth': 'Anmeldung',
    'display': 'Displays',
    'playlist': 'Playlists',
    'media': 'Medien',
    'user': 'Benutzer',
    'cec': 'HDMI-CEC',
    'system': 'System',
}


class ActivityLogWriter:
    """Buffers activity log entries in RAM and flushes them in batches via a polling thread
    to minimize SD card wear on Raspberry Pi deployments."""

    def __init__(self):
        self._buffer = deque()
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread = None
        self._last_flush_at = None
        self._last_flush_count = 0
        self._last_purge_ts = 0.0
        self._flush_interval_sec = 60
        self._retention_days = 30

    def reload_settings(self):
        try:
            days = int(get_setting('log_retention_days', '30'))
            self._retention_days = max(1, min(365, days))
        except (TypeError, ValueError):
            self._retention_days = 30
        try:
            interval = int(get_setting('log_flush_interval_sec', '60'))
            self._flush_interval_sec = max(10, min(3600, interval))
        except (TypeError, ValueError):
            self._flush_interval_sec = 60
        self._wake_event.set()

    def start(self):
        self.reload_settings()
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name='activity-log-writer',
                daemon=True,
            )
            self._thread.start()

    def stop(self):
        self._stop_event.set()
        self._wake_event.set()
        self.flush(force_purge=False)

    def log(self, category, action, actor='System', actor_user_id=None,
            target='', details='', ip='', level='info'):
        entry = {
            'created_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'category': category if category in LOG_CATEGORIES else 'system',
            'action': str(action or '')[:120],
            'actor': str(actor or 'System')[:120],
            'actor_user_id': actor_user_id,
            'target': str(target or '')[:200],
            'details': str(details or '')[:600],
            'ip': str(ip or '')[:64],
            'level': level if level in ('info', 'warning', 'error') else 'info',
        }
        should_flush = False
        with self._lock:
            self._buffer.append(entry)
            if len(self._buffer) >= LOG_FLUSH_MAX_BUFFER:
                should_flush = True
        if should_flush:
            self._wake_event.set()

    def get_buffered_entries(self):
        with self._lock:
            return list(self._buffer)

    def clear_buffer(self):
        with self._lock:
            self._buffer.clear()

    def flush(self, force_purge=False):
        with self._lock:
            if not self._buffer:
                batch = []
            else:
                batch = list(self._buffer)
                self._buffer.clear()

        written = 0
        if batch:
            try:
                written = insert_activity_logs_batch(batch)
                self._last_flush_at = datetime.now().strftime('%d.%m.%Y %H:%M:%S')
                self._last_flush_count = written
            except Exception as exc:
                # Re-queue entries at the front so they are not lost on transient error
                with self._lock:
                    for item in reversed(batch):
                        self._buffer.appendleft(item)
                print(f'[Logs] Fehler beim Schreiben des Log-Puffers: {exc}')
                return 0

        now_ts = time.time()
        if force_purge or (now_ts - self._last_purge_ts >= LOG_PURGE_INTERVAL_SEC):
            try:
                purge_old_activity_logs(self._retention_days)
                self._last_purge_ts = now_ts
            except Exception as exc:
                print(f'[Logs] Fehler beim Bereinigen alter Logs: {exc}')

        return written

    def get_status(self):
        with self._lock:
            buf_len = len(self._buffer)
        return {
            'buffered_count': buf_len,
            'last_flush_at': self._last_flush_at or '',
            'last_flush_count': self._last_flush_count,
            'flush_interval_sec': self._flush_interval_sec,
            'retention_days': self._retention_days,
        }

    def _run_loop(self):
        while not self._stop_event.is_set():
            wait_sec = max(10, self._flush_interval_sec)
            self._wake_event.wait(timeout=wait_sec)
            self._wake_event.clear()
            if self._stop_event.is_set():
                break
            self.flush(force_purge=False)


log_writer = ActivityLogWriter()
atexit.register(log_writer.stop)
