"""Picture size for the comparison's 1080p minimum: manifest attributes first, then ffprobe on a sample."""
import asyncio
import json
import re
import shutil

FFPROBE = shutil.which('ffprobe')


def full_hd(width, height):
    """1080p, counting cropped scope encodes (1920x800) and anamorphic 1440x1080."""
    return (width or 0) >= 1800 or (height or 0) >= 1000


def tier(width, height):
    """0 = confirmed 1080p or better, 1 = unknown, 2 = below 1080p."""
    if not width and not height:
        return 1
    return 0 if full_hd(width, height) else 2


def quality(width, height):
    """Comparable picture classes. Treat cropped scope films like their uncropped peers."""
    return {'4K': 2160, '1440p': 1440, '1080p': 1080, '720p': 720, 'SD': 480, '': 0}[label(width, height)]


def label(width, height):
    width, height = width or 0, height or 0
    if not width and not height:
        return ''
    if height >= 2000 or width >= 3600:
        return '4K'
    if height >= 1400 or width >= 2400:
        return '1440p'
    if full_hd(width, height):
        return '1080p'
    return '720p' if height >= 700 or width >= 1200 else 'SD'


def parse(value):
    """HLS RESOLUTION attribute, such as 1920x1080."""
    match = re.fullmatch(r'\s*(\d{2,5})x(\d{2,5})\s*', value or '')
    return (int(match[1]), int(match[2])) if match else (None, None)


def dash_size(root):
    """Largest video size an MPD advertises; the player adapts up to it."""
    def number(node, *names):
        value = next((node.get(n) for n in names if node.get(n)), '')
        return int(value) if value.isdigit() else 0
    sizes = [(number(n, 'width', 'maxWidth'), number(n, 'height', 'maxHeight')) for n in root.iter()
             if n.tag.split('}')[-1] in ('Representation', 'AdaptationSet')]
    width, height = max(sizes, key=lambda s: (s[1], s[0]), default=(0, 0))
    return (width, height) if width or height else (None, None)


async def inspect(data, timeout=3):
    """Picture size, whether there is an audio track and, from a file's header, its duration in seconds;
    None when ffprobe can't tell."""
    if not FFPROBE or not data:
        return None
    try:
        process = await asyncio.create_subprocess_exec(
            FFPROBE, '-v', 'error', '-protocol_whitelist', 'pipe',
            '-show_entries', 'stream=codec_type,width,height:stream_tags=language:format=duration',
            '-of', 'json', '-i', 'pipe:0',
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    except OSError:
        return None
    try:
        async with asyncio.timeout(timeout):
            output, _ = await process.communicate(data)
    except TimeoutError:
        return None
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    try:
        found = json.loads(output or b'{}')
        streams = found.get('streams') or []
        video = next((s for s in streams if s.get('codec_type', 'video') == 'video' and s.get('width')), {})
        width, height = int(video.get('width') or 0), int(video.get('height') or 0)
        languages = [(s.get('tags') or {}).get('language') for s in streams if s.get('codec_type') == 'audio']
        duration = float((found.get('format') or {}).get('duration') or 0)
    except (ValueError, TypeError, AttributeError):
        return None
    if not width or not height:
        return None
    return {'width': width, 'height': height, 'duration': duration, 'audio': bool(languages), 'audio_languages': languages}


async def from_sample(data, timeout=3):
    """Width and height of the first video track in a media sample, or None when ffprobe can't tell."""
    found = await inspect(data, timeout)
    return (found['width'], found['height']) if found else None
