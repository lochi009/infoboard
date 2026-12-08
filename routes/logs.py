"""Admin activity log API and management routes."""
from datetime import datetime, timedelta
import math
from flask import flash, jsonify, redirect, request, url_for
from core import admin_required, app, log_action
from models import (
    clear_activity_logs, get_activity_logs, get_activity_logs_count,
    purge_old_activity_logs, set_settings_batch,
)
from services.activity_log import LOG_CATEGORIES, log_writer


@app.route('/api/admin/logs')
@admin_required
def api_admin_logs():
    """Return combined buffered (RAM) + persisted (SQLite) activity logs for admins."""
    category = (request.args.get('category') or '').strip()
    if category not in LOG_CATEGORIES:
        category = ''
    level = (request.args.get('level') or '').strip()
    if level not in ('info', 'warning', 'error'):
        level = ''
    search = (request.args.get('q') or '').strip()
    page = max(1, request.args.get('page', 1, type=int))
    per_page = min(200, max(10, request.args.get('per_page', 50, type=int)))

    status = log_writer.get_status()
    retention_days = status['retention_days']
    now_dt = datetime.now()
    retention_cutoff_str = (now_dt - timedelta(days=retention_days)).strftime('%Y-%m-%d %H:%M:%S')

    days_param = (request.args.get('days') or '').strip().lower()
    if days_param in ('today', '0'):
        cutoff_str = max(retention_cutoff_str, now_dt.strftime('%Y-%m-%d 00:00:00'))
    elif days_param:
        try:
            req_days = max(1, min(retention_days, int(days_param)))
            cutoff_str = (now_dt - timedelta(days=req_days)).strftime('%Y-%m-%d %H:%M:%S')
        except ValueError:
            cutoff_str = retention_cutoff_str
    else:
        cutoff_str = retention_cutoff_str

    # Filter buffered (not-yet-flushed) entries in RAM so admin sees actions immediately
    q_low = search.lower()
    buffered = []
    for entry in reversed(log_writer.get_buffered_entries()):
        if entry['created_at'] < cutoff_str:
            continue
        if category and entry['category'] != category:
            continue
        if level and entry['level'] != level:
            continue
        if q_low:
            hay = ' '.join([
                entry.get('actor', ''),
                entry.get('action', ''),
                entry.get('target', ''),
                entry.get('details', ''),
                entry.get('ip', ''),
            ]).lower()
            if q_low not in hay:
                continue
        buffered.append({**entry, 'buffered': True})

    db_total = get_activity_logs_count(
        category=category or None,
        level=level or None,
        search=search or None,
        since=cutoff_str,
    )
    total = len(buffered) + db_total
    total_pages = max(1, math.ceil(total / per_page)) if total else 1
    if page > total_pages:
        page = total_pages
    start = (page - 1) * per_page
    end = start + per_page

    page_entries = []
    if start < len(buffered):
        page_entries.extend(buffered[start:min(end, len(buffered))])
    remaining = per_page - len(page_entries)
    if remaining > 0:
        db_offset = max(0, start - len(buffered))
        rows = get_activity_logs(
            limit=remaining,
            offset=db_offset,
            category=category or None,
            level=level or None,
            search=search or None,
            since=cutoff_str,
        )
        for r in rows:
            page_entries.append({
                'id': r['id'],
                'created_at': r['created_at'],
                'category': r['category'],
                'action': r['action'],
                'actor': r['actor'],
                'actor_user_id': r['actor_user_id'],
                'target': r['target'],
                'details': r['details'],
                'ip': r['ip'],
                'level': r['level'],
                'buffered': False,
            })

    return jsonify({
        'ok': True,
        'entries': page_entries,
        'page': page,
        'per_page': per_page,
        'total': total,
        'total_pages': total_pages,
        'categories': LOG_CATEGORIES,
        'status': status,
    })


@app.route('/admin/logs/settings', methods=['POST'])
@admin_required
def update_log_settings():
    retention_days = request.form.get('log_retention_days', type=int)
    flush_interval = request.form.get('log_flush_interval_sec', type=int)
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    if not retention_days or retention_days < 1 or retention_days > 365:
        if is_ajax:
            return jsonify({'ok': False, 'error': 'Aufbewahrungszeitraum muss zwischen 1 und 365 Tagen liegen.'}), 400
        flash('Aufbewahrungszeitraum muss zwischen 1 und 365 Tagen liegen.', 'error')
        return redirect(url_for('admin'))

    if not flush_interval or flush_interval < 10 or flush_interval > 3600:
        if is_ajax:
            return jsonify({'ok': False, 'error': 'Schreibintervall muss zwischen 10 und 3600 Sekunden liegen.'}), 400
        flash('Schreibintervall muss zwischen 10 und 3600 Sekunden liegen.', 'error')
        return redirect(url_for('admin'))

    set_settings_batch({
        'log_retention_days': retention_days,
        'log_flush_interval_sec': flush_interval,
    })
    log_writer.reload_settings()
    purged = purge_old_activity_logs(retention_days)
    log_action(
        'system',
        'log_settings_update',
        details=f'Aufbewahrung: {retention_days} Tage, Schreibintervall: {flush_interval} s' + (f' ({purged} ältere Einträge bereinigt)' if purged else ''),
        target='Log-Einstellungen',
    )
    if is_ajax:
        return jsonify({'ok': True, 'purged': purged, 'status': log_writer.get_status()})
    flash('Log-Einstellungen gespeichert', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/logs/flush', methods=['POST'])
@admin_required
def flush_logs_now():
    written = log_writer.flush(force_purge=True)
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'ok': True, 'written': written, 'status': log_writer.get_status()})
    flash(f'{written} Log-Eintrag/Einträge auf SD-Karte geschrieben', 'success')
    return redirect(url_for('admin'))


@app.route('/admin/logs/clear', methods=['POST'])
@admin_required
def clear_logs_route():
    log_writer.clear_buffer()
    deleted = clear_activity_logs()
    log_action('system', 'logs_cleared', details=f'Protokoll geleert ({deleted} gespeicherte Einträge entfernt)', target='Logs', level='warning')
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'ok': True, 'deleted': deleted, 'status': log_writer.get_status()})
    flash('Logs geleert', 'success')
    return redirect(url_for('admin'))
