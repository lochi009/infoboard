"""YouTube URL detection and embed parameter helpers."""
import re
from urllib.parse import urlparse, parse_qs


def make_youtube_embed_with_params(video_id, controls=False, cc=False, cc_lang='', rel=False, vq='hd1080'):
    """Build a YouTube embed URL with the specified player parameters."""
    params = [
        'autoplay=1',
        'mute=1',
        'loop=1',
        f'playlist={video_id}',
        f'controls={1 if controls else 0}',
        f'rel={1 if rel else 0}',
        f'vq={vq}',
    ]
    if cc:
        params.append('cc_load_policy=1')
        if cc_lang:
            params.append(f'cc_lang_pref={cc_lang}')
    return f'https://www.youtube.com/embed/{video_id}?' + '&'.join(params)


def make_youtube_embed(url):
    """Convert any YouTube URL into an autoplay muted loop embed URL."""
    m = re.search(
        r'(?:youtube\.com/watch\?(?:.*&)?v=|youtu\.be/|youtube\.com/embed/|youtube\.com/shorts/)([A-Za-z0-9_-]{11})',
        url
    )
    if m:
        return make_youtube_embed_with_params(m.group(1))
    return url


def parse_youtube_params(embed_url):
    """Extract current embed options from a stored YouTube embed URL."""
    try:
        params = parse_qs(urlparse(embed_url).query)
        return {
            'controls': params.get('controls', ['0'])[0] == '1',
            'cc':       'cc_load_policy' in params,
            'cc_lang':  params.get('cc_lang_pref', [''])[0],
            'rel':      params.get('rel', ['0'])[0] == '1',
            'vq':       params.get('vq', ['hd1080'])[0],
        }
    except Exception:
        return {'controls': False, 'cc': False, 'cc_lang': '', 'rel': False, 'vq': 'hd1080'}


def detect_url_content_type(url):
    """Detect content type for a URL entry."""
    if re.search(r'youtube\.com|youtu\.be', url, re.IGNORECASE):
        return 'youtube'
    return 'url'
