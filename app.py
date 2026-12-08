"""Infoboard WSGI entry point.

Wires together the shared application core (`core.py`), background services
(`services/`), and route modules (`routes/`), and starts Waitress when run directly.
"""
from config import config
from core import (  # noqa: F401
    ALLOWED_EXTENSIONS,
    APP_VERSION,
    COOKIE_HIDE_CSS_FILE,
    HEARTBEAT_ONLINE_THRESHOLD_SEC,
    LAYOUT_PRESETS,
    LOG_CATEGORIES,
    LOGO_EXTENSIONS,
    MAX_LOGO_SIZE_BYTES,
    PROXY_SCALE_JS,
    RENDERS_FOLDER,
    WEEKDAYS,
    WEEKDAYS_SHORT,
    User,
    _build_display_preview_slots,
    _can_access_media,
    _delete_media_files,
    _delete_upload_file,
    _display_heartbeats,
    _format_display_heartbeat,
    _heartbeat_lock,
    _manual_browser_restart_tokens,
    _manual_screen_wash_tokens,
    _record_display_heartbeat,
    _resolve_playlist_user_id,
    admin_required,
    app,
    cec_scheduler,
    get_renders_folder,
    get_thumbnail_url,
    log_action,
    log_writer,
    login_manager,
    verify_password,
)
from models import get_all_displays
from services.pdf_renderer import (  # noqa: F401
    ensure_pdf_spreads as _ensure_pdf_spreads,
    render_jobs,
    render_pdf_background as _render_pdf_background,
    render_pdf_for_all_displays,
    render_pdf_for_display,
)
from services.youtube import (  # noqa: F401
    detect_url_content_type,
    make_youtube_embed,
    make_youtube_embed_with_params,
    parse_youtube_params,
)

# Register all route modules onto `app` (preserving all Flask endpoint names)
import routes  # noqa: E402, F401

if __name__ == '__main__':
    from waitress import serve

    log_writer.start()
    cec_scheduler.start()
    print(f'Starting Infoboard on {config.host}:{config.port}')
    print(f'Admin: http://{config.host}:{config.port}/admin')
    for d in get_all_displays():
        print(f'Display "{d["name"]}": http://{config.host}:{config.port}/display/{d["slug"]}')
    serve(app, host=config.host, port=config.port)
