"""Main /admin dashboard view."""
from datetime import datetime
from flask import render_template, request
from flask_login import current_user, login_required
from cec_control import (
    CEC_DEVICE_LABELS, CEC_DEVICE_OPTIONS, format_cec_device_label, get_detected_cec_devices,
    get_next_power_times, is_cec_available, probe_cec_devices,
)
from core import (
    APP_VERSION, LAYOUT_PRESETS, WEEKDAYS, WEEKDAYS_SHORT, _build_display_preview_slots,
    _format_display_heartbeat, app, cec_scheduler, get_thumbnail_url,
)
from models import (
    get_all_displays, get_all_media, get_all_pdf_page_counts, get_all_users,
    get_display_power_schedule, get_display_schedule, get_display_ticker,
    get_gallery_images, get_media, get_media_count, get_media_usage_counts,
    get_newest_media, get_pdf_page_count, get_playlist_items, get_scheduled_user_for_display,
    get_setting, get_user_weekdays_for_display, get_user_zone_permissions,
    get_zone_playlist_items, get_zones_for_display,
)
from routes.public import _effective_ticker_text, _next_preview_date
from services.activity_log import LOG_CATEGORIES, log_writer
from services.youtube import parse_youtube_params


@app.route('/admin')
@login_required
def admin():
    page = max(1, request.args.get('page', 1, type=int))
    per_page = request.args.get('per_page', 15, type=int)
    if per_page not in (15, 30, 50):
        per_page = 15

    is_admin = current_user.is_admin
    displays = get_all_displays()

    media_q = request.args.get('media_q', '').strip()
    media_type = request.args.get('media_type', '').strip()
    if media_type not in ('pdf', 'image', 'gallery', 'video', 'youtube', 'url'):
        media_type = ''
    media_protected = request.args.get('media_protected', '').strip()
    if media_protected not in ('0', '1'):
        media_protected = ''
    protected_flag = True if media_protected == '1' else (False if media_protected == '0' else None)
    media_usage = request.args.get('media_usage', '').strip()
    if media_usage not in ('active', 'unused'):
        media_usage = ''

    valid_sorts = ('name', 'type', 'owner', 'date', 'size') if is_admin else ('name', 'type', 'date', 'size')
    media_sort = request.args.get('media_sort', 'date').strip()
    if media_sort not in valid_sorts:
        media_sort = 'date'
    media_dir = 'asc' if request.args.get('media_dir', 'desc').strip().lower() == 'asc' else 'desc'

    today_weekday = datetime.now().weekday()
    default_today_user_id = 0

    if is_admin:
        users = get_all_users()
        users_by_id = {u['id']: u for u in users}
        if displays:
            scheduled_today = get_scheduled_user_for_display(displays[0]['id'], today_weekday)
            if scheduled_today in users_by_id:
                default_today_user_id = scheduled_today
        if 'view_user' in request.args:
            view_user_id = request.args.get('view_user', 0, type=int)
            if view_user_id not in users_by_id:
                view_user_id = 0
        else:
            view_user_id = default_today_user_id
        target_user_id = view_user_id

        media_owner = request.args.get('media_owner', '').strip()
        if media_owner == '-1':
            media_filter_user_id = -1
        elif media_owner == '0':
            media_filter_user_id = 0
        elif media_owner.isdigit() and int(media_owner) in users_by_id:
            media_filter_user_id = int(media_owner)
        else:
            media_owner = ''
            media_filter_user_id = None

        total_media_unfiltered = get_media_count()
        total_media = get_media_count(
            user_id=media_filter_user_id, search=media_q,
            content_type=media_type or None, protected=protected_flag,
            usage=media_usage or None
        )
        total_pages = max(1, (total_media + per_page - 1) // per_page) if total_media else 0
        if total_pages and page > total_pages:
            page = total_pages
        offset = (page - 1) * per_page
        media_list = get_all_media(
            limit=per_page, offset=offset, user_id=media_filter_user_id,
            search=media_q, content_type=media_type or None,
            protected=protected_flag, sort_by=media_sort, sort_dir=media_dir,
            usage=media_usage or None
        )
        all_media = get_all_media(user_id=target_user_id, include_shared=True) if target_user_id > 0 else get_all_media()
    else:
        users = []
        users_by_id = {}
        view_user_id = current_user.db_id
        target_user_id = current_user.db_id
        media_owner = ''

        total_media_unfiltered = get_media_count(user_id=current_user.db_id, include_shared=True)
        total_media = get_media_count(
            user_id=current_user.db_id, search=media_q,
            content_type=media_type or None, protected=protected_flag, include_shared=True,
            usage=media_usage or None
        )
        total_pages = max(1, (total_media + per_page - 1) // per_page) if total_media else 0
        if total_pages and page > total_pages:
            page = total_pages
        offset = (page - 1) * per_page
        media_list = get_all_media(
            limit=per_page, offset=offset, user_id=current_user.db_id,
            search=media_q, content_type=media_type or None,
            protected=protected_flag, sort_by=media_sort, sort_dir=media_dir,
            include_shared=True, usage=media_usage or None
        )
        all_media = get_all_media(user_id=current_user.db_id, include_shared=True)

    media_filters_active = bool(media_q or media_type or media_owner or media_protected or media_usage)

    # For each display, resolve what's currently showing (Admin fallback)
    display_current = {}
    for d in displays:
        sid = d['selected_media_id']
        display_current[d['id']] = get_newest_media(user_id=0) if sid == 0 else get_media(sid)

    auto_cleanup_enabled = get_setting('auto_cleanup_enabled', 'true')
    auto_cleanup_days = int(get_setting('auto_cleanup_days', '180'))

    display_schedules = {d['id']: get_display_schedule(d['id']) for d in displays}
    display_power_schedules = {d['id']: get_display_power_schedule(d['id']) for d in displays}
    display_power_next = {
        d['id']: get_next_power_times(
            display_power_schedules[d['id']],
            paused_until=d['power_schedule_paused_until'],
            paused_from=d['power_schedule_paused_from'] if 'power_schedule_paused_from' in d.keys() else '',
        )
        for d in displays
    }
    display_power_statuses = cec_scheduler.get_power_statuses()
    display_heartbeats = {d['id']: _format_display_heartbeat(d['id']) for d in displays}
    cec_device_owners = {d['cec_device']: d for d in displays if d['cec_device']}
    now_dt = datetime.now()
    server_time_str = now_dt.strftime('%H:%M')
    today_iso = now_dt.strftime('%Y-%m-%d')
    user_zone_perms = {
        u['id']: {d['id']: get_user_zone_permissions(u['id'], d['id']) for d in displays}
        for u in users
    }

    target_zone_perms = {}
    for d in displays:
        if target_user_id > 0:
            target_zone_perms[d['id']] = get_user_zone_permissions(target_user_id, d['id'])
        else:
            zone_cnt = LAYOUT_PRESETS.get(d['layout_preset'] or 'fullscreen', {'zones': 1})['zones']
            target_zone_perms[d['id']] = set(range(zone_cnt))

    user_display_weekdays = {
        d['id']: get_user_weekdays_for_display(target_user_id, d['id']) if target_user_id > 0 else []
        for d in displays
    }

    display_playlists = {
        d['id']: get_playlist_items(d['id'], user_id=target_user_id)
        for d in displays
    }

    display_tickers = {
        d['id']: get_display_ticker(d['id'], target_user_id)
        for d in displays
    }
    display_admin_tickers = {
        d['id']: get_display_ticker(d['id'], 0)
        for d in displays
    }
    display_effective_tickers = {
        d['id']: _effective_ticker_text(d)
        for d in displays
    }

    youtube_params = {
        item['id']: parse_youtube_params(item['url'])
        for item in media_list
        if item['content_type'] == 'youtube' and item['url']
    }

    pdf_media_page_counts = get_all_pdf_page_counts()  # {media_id: page_count} for media library
    media_usage_counts = get_media_usage_counts()      # {media_id: playlist_entry_count}

    gallery_source = get_all_media() if is_admin else all_media
    gallery_images_map = {
        item['id']: get_gallery_images(item['id'])
        for item in gallery_source
        if item['content_type'] == 'gallery'
    }
    gallery_image_counts = {mid: len(imgs) for mid, imgs in gallery_images_map.items()}

    display_thumbnails = {}
    for d in displays:
        if 0 in target_zone_perms[d['id']]:
            playlist = display_playlists[d['id']]
            if playlist:
                first_media = get_media(playlist[0]['media_id'])
                thumb = get_thumbnail_url(first_media, d['id'], gallery_images_map)
            elif target_user_id == 0:
                thumb = get_thumbnail_url(display_current.get(d['id']), d['id'], gallery_images_map)
            else:
                thumb = None
        else:
            thumb = None
        display_thumbnails[d['id']] = thumb

    display_zones = {d['id']: get_zones_for_display(d['id']) for d in displays}
    zone_playlists = {}
    for d in displays:
        for zone in display_zones[d['id']]:
            zone_playlists[zone['id']] = get_zone_playlist_items(zone['id'], user_id=target_user_id)

    pdf_page_counts = {}
    for d in displays:
        counts = {
            pi['media_id']: get_pdf_page_count(pi['media_id'], d['id'])
            for pi in display_playlists[d['id']]
            if pi['content_type'] == 'pdf'
        }
        for zone in display_zones[d['id']]:
            for pi in zone_playlists[zone['id']]:
                if pi['content_type'] == 'pdf' and pi['media_id'] not in counts:
                    counts[pi['media_id']] = get_pdf_page_count(pi['media_id'], d['id'])
        pdf_page_counts[d['id']] = counts

    zone_thumbnails = {}
    for d in displays:
        for zone in display_zones[d['id']]:
            if zone['zone_index'] in target_zone_perms[d['id']]:
                zpl = zone_playlists.get(zone['id'], [])
                if zpl:
                    first_media = get_media(zpl[0]['media_id'])
                    zone_thumbnails[zone['id']] = get_thumbnail_url(first_media, d['id'], gallery_images_map)
                else:
                    zone_thumbnails[zone['id']] = None
            else:
                zone_thumbnails[zone['id']] = None

    display_preview_labels = {}
    display_preview_start_weekday = {}
    for d in displays:
        next_date = _next_preview_date(
            display_schedules[d['id']],
            display_power_schedules[d['id']],
            target_user_id,
        )
        if next_date:
            wd_idx, wd_name, date_str = next_date
            display_preview_labels[d['id']] = f'Vorschau für {wd_name}, den {date_str}'
            display_preview_start_weekday[d['id']] = wd_idx
        else:
            display_preview_labels[d['id']] = 'Vorschau (kein Tag zugewiesen)'
            display_preview_start_weekday[d['id']] = None

    display_preview_slots = {
        d['id']: _build_display_preview_slots(
            d,
            target_user_id,
            zones=display_zones[d['id']],
            display_playlist=display_playlists[d['id']],
            zone_playlists=zone_playlists,
            permitted=target_zone_perms[d['id']],
            current_media=display_current.get(d['id']),
            gallery_images_map=gallery_images_map,
        )
        for d in displays
    }

    default_thumb_display_id = displays[0]['id'] if displays else 0
    media_thumbnails = {}
    for item in all_media:
        media_thumbnails[item['id']] = get_thumbnail_url(item, default_thumb_display_id, gallery_images_map)
    for item in media_list:
        if item['id'] not in media_thumbnails:
            media_thumbnails[item['id']] = get_thumbnail_url(item, default_thumb_display_id, gallery_images_map)
    for d in displays:
        for pi in display_playlists[d['id']]:
            if pi['media_id'] not in media_thumbnails:
                media_thumbnails[pi['media_id']] = get_thumbnail_url(get_media(pi['media_id']), d['id'], gallery_images_map)
        for zone in display_zones[d['id']]:
            for pi in zone_playlists[zone['id']]:
                if pi['media_id'] not in media_thumbnails:
                    media_thumbnails[pi['media_id']] = get_thumbnail_url(get_media(pi['media_id']), d['id'], gallery_images_map)

    picker_media = [
        {
            'id': item['id'],
            'name': item['original_name'],
            'content_type': item['content_type'],
            'thumb': media_thumbnails.get(item['id']),
            'shared': item['user_id'] == -1,
            'page_count': pdf_media_page_counts.get(item['id'], 0) if item['content_type'] == 'pdf' else 0,
            'image_count': gallery_image_counts.get(item['id'], 0) if item['content_type'] == 'gallery' else 0,
        }
        for item in all_media
    ]

    return render_template(
        'admin.html',
        is_admin=is_admin,
        users=users,
        users_by_id=users_by_id,
        view_user_id=view_user_id,
        default_today_user_id=default_today_user_id,
        target_user_id=target_user_id,
        weekdays=WEEKDAYS,
        weekdays_short=WEEKDAYS_SHORT,
        today_weekday=today_weekday,
        today_iso=today_iso,
        server_time_str=server_time_str,
        display_schedules=display_schedules,
        display_power_schedules=display_power_schedules,
        display_power_next=display_power_next,
        display_power_statuses=display_power_statuses,
        display_heartbeats=display_heartbeats,
        cec_device_options=CEC_DEVICE_OPTIONS,
        cec_device_labels=CEC_DEVICE_LABELS,
        cec_device_owners=cec_device_owners,
        cec_available=is_cec_available(),
        cec_detected_devices=get_detected_cec_devices(),
        cec_device_probe=probe_cec_devices() if is_admin else {},
        cec_last_events=cec_scheduler.get_last_events(),
        user_zone_perms=user_zone_perms,
        target_zone_perms=target_zone_perms,
        user_display_weekdays=user_display_weekdays,
        displays=displays,
        display_current=display_current,
        display_playlists=display_playlists,
        display_thumbnails=display_thumbnails,
        media_thumbnails=media_thumbnails,
        picker_media=picker_media,
        all_media=all_media,
        media_list=media_list,
        page=page,
        per_page=per_page,
        total_pages=total_pages,
        total_media=total_media,
        total_media_unfiltered=total_media_unfiltered,
        media_q=media_q,
        media_type=media_type,
        media_owner=media_owner,
        media_protected=media_protected,
        media_usage=media_usage,
        media_sort=media_sort,
        media_dir=media_dir,
        media_filters_active=media_filters_active,
        auto_cleanup_enabled=auto_cleanup_enabled,
        auto_cleanup_days=auto_cleanup_days,
        youtube_params=youtube_params,
        gallery_images_map=gallery_images_map,
        gallery_image_counts=gallery_image_counts,
        pdf_page_counts=pdf_page_counts,
        pdf_media_page_counts=pdf_media_page_counts,
        media_usage_counts=media_usage_counts,
        layout_presets=LAYOUT_PRESETS,
        display_zones=display_zones,
        zone_playlists=zone_playlists,
        zone_thumbnails=zone_thumbnails,
        display_preview_slots=display_preview_slots,
        display_preview_labels=display_preview_labels,
        display_preview_start_weekday=display_preview_start_weekday,
        display_tickers=display_tickers,
        display_admin_tickers=display_admin_tickers,
        display_effective_tickers=display_effective_tickers,
        log_status=log_writer.get_status() if is_admin else None,
        log_categories=LOG_CATEGORIES,
        app_version=APP_VERSION,
    )
