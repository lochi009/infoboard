"""Server-side PDF pre-rendering and on-demand spread generation (pdftoppm + Pillow)."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import glob as glob_module
import math
import os
import re
import shutil
import subprocess
import threading
import uuid

from PIL import Image as PilImage

from config import config
from models import (
    add_pdf_renders_batch,
    add_pdf_spread_renders_batch,
    cleanup_old_media,
    delete_pdf_renders,
    delete_pdf_spread_renders,
    delete_pdf_spread_renders_by_type,
    get_all_displays,
    get_pdf_renders,
    get_pdf_spread_renders,
)

RENDERS_FOLDER = os.environ.get('INFOBOARD_RENDERS', 'renders')

# In-memory render job state: {media_id: {'status': 'rendering'|'done'|'error',
#                                          'done': int, 'total': int, 'errors': []}}
render_jobs = {}

_CPU_WORKERS = max(
    1,
    int(config.render_workers) if config.render_workers else min(2, os.cpu_count() or 1),
)
_RENDER_FORMAT = config.render_format
_RENDER_QUALITY = config.render_quality
_RENDER_EXT = 'jpg' if _RENDER_FORMAT == 'jpeg' else 'png'

_spread_locks = {}
_spread_locks_guard = threading.Lock()


def _dpi_for_display(width, height):
    """Calculate a suitable render DPI for a given display resolution."""
    dpi = round(max(width, height) / 7)
    return max(100, min(300, dpi))


def _pdf_page_count(filepath):
    """Return page count via pdfinfo, or None if unavailable."""
    try:
        result = subprocess.run(
            ['pdfinfo', filepath], capture_output=True, text=True, timeout=10
        )
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                if line.startswith('Pages:'):
                    return int(line.split(':', 1)[1].strip())
    except (FileNotFoundError, ValueError, OSError):
        pass
    return None


def _render_pdf_chunk(filepath, dpi, first_page, last_page, prefix_path):
    """Run pdftoppm for a page range. Returns sorted list of output paths."""
    if _RENDER_FORMAT == 'jpeg':
        fmt_args = ['-jpeg', '-jpegopt', f'quality={_RENDER_QUALITY}']
    else:
        fmt_args = ['-png']
    try:
        result = subprocess.run(
            ['pdftoppm', '-r', str(dpi),
             '-f', str(first_page), '-l', str(last_page),
             *fmt_args, filepath, prefix_path],
            capture_output=True, text=True, timeout=120
        )
    except FileNotFoundError:
        raise RuntimeError(
            'pdftoppm nicht gefunden. Bitte poppler-utils installieren: '
            'sudo apt install poppler-utils'
        )
    if result.returncode != 0:
        raise RuntimeError(f'pdftoppm Fehler: {result.stderr.strip()}')
    ext = _RENDER_EXT
    return sorted(
        glob_module.glob(f'{prefix_path}-*.{ext}'),
        key=lambda p: int(re.search(rf'-(\d+)\.{ext}$', p).group(1))
    )


def _find_same_dpi_renders(media_id, dpi, exclude_display_id):
    """Return (display_id, renders) from any other display at the same DPI, or (None, [])."""
    for d in get_all_displays():
        if d['id'] == exclude_display_id:
            continue
        if _dpi_for_display(d['width'], d['height']) == dpi:
            renders = get_pdf_renders(media_id, d['id'])
            if renders:
                return d['id'], renders
    return None, []


def render_pdf_for_display(filepath, media_id, display, renders_folder=None):
    """Pre-render all pages of a PDF for one display (spreads are generated on-demand). Returns page count."""
    base_renders = renders_folder or RENDERS_FOLDER
    display_id = display['id']
    render_dir = os.path.join(base_renders, str(display_id))
    os.makedirs(render_dir, exist_ok=True)

    # Remove stale single-page and spread renders for this media+display
    old_renders = delete_pdf_renders(media_id, display_id) + delete_pdf_spread_renders(media_id, display_id)
    for fname in old_renders:
        old_path = os.path.join(render_dir, fname)
        if os.path.exists(old_path):
            try:
                os.remove(old_path)
            except OSError:
                pass

    dpi = _dpi_for_display(display['width'], display['height'])

    # Fast path: copy renders from another display at the same DPI
    src_display_id, existing = _find_same_dpi_renders(media_id, dpi, display_id)
    if existing:
        src_dir = os.path.join(base_renders, str(src_display_id))

        def _copy_renders(records, spread_type=None):
            """Copy a list of render records to render_dir. Returns False if any file missing."""
            if not records:
                return True
            new_prefix = str(uuid.uuid4())
            copied = []
            for i, r in enumerate(records, 1):
                src = os.path.join(src_dir, r['render_filename'])
                if not os.path.exists(src):
                    return False
                ext = os.path.splitext(r['render_filename'])[1] or f'.{_RENDER_EXT}'
                dst_fname = f'{new_prefix}-{i}{ext}'
                shutil.copy2(src, os.path.join(render_dir, dst_fname))
                copied.append((i, dst_fname))
            if spread_type:
                add_pdf_spread_renders_batch(
                    media_id, display_id,
                    [(spread_type, i, dst_fname) for i, dst_fname in copied],
                )
            else:
                add_pdf_renders_batch(media_id, display_id, copied)
            return True

        src_spreads_paired = get_pdf_spread_renders(media_id, src_display_id, 'paired')
        src_spreads_book   = get_pdf_spread_renders(media_id, src_display_id, 'book')

        if (_copy_renders(existing) and
                _copy_renders(src_spreads_paired, 'paired') and
                _copy_renders(src_spreads_book, 'book')):
            return len(existing)

        # Something was missing — clean up partial state and fall through to full render
        delete_pdf_renders(media_id, display_id)
        delete_pdf_spread_renders(media_id, display_id)

    page_count = _pdf_page_count(filepath)
    workers = min(page_count, _CPU_WORKERS) if page_count else 1

    if workers > 1:
        chunk_size = math.ceil(page_count / workers)
        chunks = [
            (w * chunk_size + 1, min((w + 1) * chunk_size, page_count))
            for w in range(workers)
            if w * chunk_size + 1 <= page_count
        ]
        prefixes = [os.path.join(render_dir, str(uuid.uuid4())) for _ in chunks]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(_render_pdf_chunk, filepath, dpi, f, l, p): idx
                for idx, ((f, l), p) in enumerate(zip(chunks, prefixes))
            }
            chunk_results = [None] * len(chunks)
            for future in as_completed(futures):
                chunk_results[futures[future]] = future.result()  # raises on error
        pages = [path for chunk in chunk_results for path in chunk]
    else:
        pages = _render_pdf_chunk(filepath, dpi, 1, page_count or 99999,
                                   os.path.join(render_dir, str(uuid.uuid4())))

    if not pages:
        raise RuntimeError('pdftoppm hat keine Seiten ausgegeben — ist die PDF-Datei gültig?')

    add_pdf_renders_batch(
        media_id, display_id,
        [(i, os.path.basename(page_path)) for i, page_path in enumerate(pages, 1)],
    )
    return len(pages)


def _stitch_spread(left_path, right_path, output_path):
    """Stitch two page images side-by-side. right_path may be None (lone page on left)."""
    left = PilImage.open(left_path).convert('RGB')
    w, h = left.size
    trim = 1 if w > 2 else 0
    if trim:
        left = left.crop((0, 0, w - trim, h))
    lw = left.size[0]
    if right_path:
        right = PilImage.open(right_path).convert('RGB')
        rw, rh = right.size
        if trim and rw > 2:
            right = right.crop((trim, 0, rw, rh))
        canvas = PilImage.new('RGB', (lw + right.size[0], max(h, rh)), (255, 255, 255))
        canvas.paste(left, (0, 0))
        canvas.paste(right, (lw, 0))
    else:
        canvas = PilImage.new('RGB', (lw * 2, h), (255, 255, 255))
        canvas.paste(left, (0, 0))
    if _RENDER_FORMAT == 'jpeg':
        canvas.save(output_path, 'JPEG', quality=_RENDER_QUALITY, optimize=True)
    else:
        canvas.save(output_path, 'PNG')


def ensure_pdf_spreads(media_id, display_id, spread_type, renders_folder=None):
    """Generate spread renders of `spread_type` ('paired' or 'book') on-demand from single pages.
    Returns list of pdf_spread_renders rows (or empty list if single pages are unavailable)."""
    if spread_type not in ('paired', 'book'):
        return []

    base_renders = renders_folder or RENDERS_FOLDER
    lock_key = (media_id, display_id, spread_type)
    with _spread_locks_guard:
        lock = _spread_locks.setdefault(lock_key, threading.Lock())

    with lock:
        existing = get_pdf_spread_renders(media_id, display_id, spread_type)
        render_dir = os.path.join(base_renders, str(display_id))
        if existing and all(os.path.exists(os.path.join(render_dir, r['render_filename'])) for r in existing):
            return existing

        single_renders = get_pdf_renders(media_id, display_id)
        if not single_renders:
            return []

        pages = [os.path.join(render_dir, r['render_filename']) for r in single_renders]
        if not all(os.path.exists(p) for p in pages):
            return []

        os.makedirs(render_dir, exist_ok=True)
        old = delete_pdf_spread_renders_by_type(media_id, display_id, spread_type)
        for fname in old:
            p = os.path.join(render_dir, fname)
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass

        n = len(pages)
        tasks = []
        prefix = str(uuid.uuid4())
        ext = _RENDER_EXT

        if spread_type == 'paired':
            i, num = 0, 1
            while i < n:
                out = os.path.join(render_dir, f'{prefix}-{num}.{ext}')
                tasks.append((pages[i], pages[i + 1] if i + 1 < n else None, out, num))
                num += 1
                i += 2
        else:  # 'book'
            tasks.append((pages[0], None, os.path.join(render_dir, f'{prefix}-1.{ext}'), 1))
            i, num = 1, 2
            while i < n:
                out = os.path.join(render_dir, f'{prefix}-{num}.{ext}')
                tasks.append((pages[i], pages[i + 1] if i + 1 < n else None, out, num))
                num += 1
                i += 2

        with ThreadPoolExecutor(max_workers=_CPU_WORKERS) as pool:
            futures = [pool.submit(_stitch_spread, left, right, out) for left, right, out, _ in tasks]
            for f in as_completed(futures):
                f.result()

        add_pdf_spread_renders_batch(
            media_id, display_id,
            [(spread_type, num, os.path.basename(out)) for _, _, out, num in tasks],
        )
        return get_pdf_spread_renders(media_id, display_id, spread_type)


def render_pdf_background(filepath, media_id, displays, upload_folder, renders_folder=None):
    render_jobs[media_id] = {'status': 'rendering', 'done': 0, 'total': len(displays), 'errors': []}
    for display in displays:
        try:
            render_pdf_for_display(filepath, media_id, display, renders_folder=renders_folder)
        except RuntimeError as e:
            render_jobs[media_id]['errors'].append(f'{display["name"]}: {e}')
        render_jobs[media_id]['done'] += 1
    render_jobs[media_id]['status'] = 'done'
    cleanup_old_media(upload_folder)


def render_pdf_for_all_displays(filepath, media_id, renders_folder=None):
    """Render a PDF for every existing display. Returns dict {display_id: page_count or error}."""
    results = {}
    for display in get_all_displays():
        try:
            results[display['id']] = render_pdf_for_display(filepath, media_id, display, renders_folder=renders_folder)
        except RuntimeError as e:
            results[display['id']] = str(e)
    return results
