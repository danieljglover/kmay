"""Stream label checks: episode markers, sign-in placeholders and audio language."""
import re
import audio
from urllib.parse import unquote, urlsplit

EPISODE = [re.compile(p, re.I) for p in (
    r'(?<![a-z0-9])[st](\d{1,2})[ ._-]?e(\d{1,3})((?:[-_]?e\d{1,3})*)(?!\d)',
    r'(?<![a-z0-9])(\d{1,2})x(\d{2,3})()(?![a-z0-9])',
    r'\bseason[ ._-]*(\d{1,2})[ ._,-]*(?:episode|ep\.?)[ ._-]*(\d{1,3})()(?!\d)',
)]
PLACEHOLDER = re.compile(r'you must (?:sign|log) ?in|(?:sign|log) ?in (?:required|to (?:watch|continue|use))|'
                         r'authentication (?:is )?(?:missing|required|failed|invalid)|not configured|'
                         r'configure (?:this|the|your) add-?on|invalid (?:api )?(?:key|token)|'
                         r'(?:link|token|key|session|subscription) (?:has )?(?:expired|been revoked)', re.I)
PLACEHOLDER_FILE = re.compile(r'^(?:sign-?in|log-?in|unauthori[sz]ed|expired|configure|error)\.(?:mp4|mkv|m3u8|ts|webm)$', re.I)
# Release tags and native language names, not English words that also appear in titles.
# Portuguese/Spanish labels number episodes T03 E01 (temporada), not S03E01.
FOREIGN = re.compile(r'(?<![a-z0-9])t\d{1,2}[ ._-]?e\d{1,3}|temporada|'
                     r'vietsub|thuyết minh|lồng tiếng|lietuvi|dublado|legendado|doblado|\blatino\b|castellano|español|'
                     r'vostfr|truefrench|\bvff?\b|français|deutsch|italiano|\bita\b|polski|русск|\brus\b|türkçe|'
                     r'فارسی|\bhindi\b|\btamil\b|\btelugu\b|malayalam|kannada|bangla|sub indo', re.I)
DUB = re.compile(r'\b(?:dubbed|dubbing|audio|dub|truefrench|dublado)\b', re.I)
# ISO codes only in release-tag positions, to avoid interpreting titles as languages.
LANGUAGE_CODES = r'(?:fr|fra|fre|es|spa|de|deu|ger|it|ita|ru|rus|hi|hin|ta|tam|te|tel|pt|por|ja|jpn|ko|kor|zh|zho|chi|pl|pol|ar|ara|uk|ukr|tr|tur|nl|nld)'
FOREIGN_CODE = re.compile(r'(?:[.\[(|/]|\b(?:audio|dub)\s*[:=-]?)\s*'+LANGUAGE_CODES+r'(?=$|[.\])|/\s_-])', re.I)
ENGLISH_FLAGS = {'🇬🇧', '🇺🇸', '🇨🇦', '🇦🇺', '🇮🇪', '🇳🇿'}
# Resolution claims in labels; a measured size always wins. A bare "HD" is too vague to use.
QUALITY = [(height, re.compile(p, re.I)) for height, p in (
    (2160, r'(?<![a-z0-9])(?:2160p|4k|uhd)(?![a-z0-9])'),
    (1440, r'(?<![a-z0-9])1440p(?![a-z0-9])'),
    (1080, r'(?<![a-z0-9])(?:1080p|fhd|full[ .-]?hd)(?![a-z0-9])'),
    (720, r'(?<![a-z0-9])720p(?![a-z0-9])'),
    (480, r'(?<![a-z0-9])(?:576p|480p|360p|sd|cam|hdcam|camrip)(?![a-z0-9])'),
)]
FRAME_SIZE = re.compile(r'(?<![0-9])([1-9]\d{2,3})x([1-9]\d{2,3})(?![0-9])')


def text(stream):
    hints = stream.get('behaviorHints') or {}
    parts = [str(stream.get(k) or '') for k in ('name', 'title', 'description')] + [str(hints.get('filename') or '')]
    # Only a real file name; opaque path tokens can resemble episode markers.
    name = unquote(urlsplit(str(stream.get('url', ''))).path.rsplit('/', 1)[-1])
    if re.search(r'\.(?:mkv|mp4|avi|m4v|webm|m3u8|mpd|ts)$', name, re.I) and len(name) < 200:
        parts.append(name)
    return '\n'.join(parts)


def markers(value):
    found = set()
    for pattern in EPISODE:
        for season, episode, extra in pattern.findall(value):
            found.update((int(season), int(e)) for e in [episode, *re.findall(r'\d+', extra)])
    return found


def episode_match(stream, season, episode):
    found = markers(text(stream))
    return 'match' if (season, episode) in found else 'mismatch' if found else 'unknown'


def placeholder(stream):
    name = unquote(urlsplit(str(stream.get('url', ''))).path.rsplit('/', 1)[-1])
    return bool(PLACEHOLDER.search(text(stream)) or PLACEHOLDER_FILE.match(name))


def foreign(stream):
    if stream.get('foreign'):
        return True
    declaration = audio.declared(stream)
    if declaration is not None:
        return not declaration
    value = audio.SUBTITLES.sub(' ', text(stream))
    flags = set(re.findall('[\U0001F1E6-\U0001F1FF]{2}', value))
    if audio.ENGLISH_WORD.search(value):
        return False
    # A film title like "The French Dispatch" is not itself an audio label.
    for language in audio.FOREIGN_NAME.finditer(value):
        before, after = value[:language.start()].rstrip(' '), value[language.end():].lstrip(' ')
        if re.match(r'(?:subs?|subtitles?|cc|captions?)\b', after, re.I):
            continue
        if (DUB.search(value) or before[-1:] in '.[(|/-\n' and
                (not after or after[0] in '.])|/-\n' or re.match(r'\d{3,4}p|4k\b', after, re.I)) or not after.strip()):
            return True
    return bool(FOREIGN.search(value) or FOREIGN_CODE.search(value) or flags and not flags & ENGLISH_FLAGS)


def label_height(stream):
    """Highest resolution a stream's labels claim, or None."""
    value = text(stream)
    heights = [height for height, pattern in QUALITY if pattern.search(value)]
    # 1920x800 is a cropped 1080p encode, so the width decides as well.
    heights += [max(int(h), 1080) if int(w) >= 1800 else int(h) for w, h in FRAME_SIZE.findall(value)]
    return max(heights, default=None)


def episode_of(title):
    season, episode = title.get('season'), title.get('episode')
    if season is None or episode is None:
        parts = str(title.get('id', '')).split(':')
        if len(parts) < 3 or not (parts[-2].isdigit() and parts[-1].isdigit()):
            return None
        season, episode = int(parts[-2]), int(parts[-1])
    return season, episode


def control_id(video, season, episode):
    """Same episode number in another season: season-blind sources repeat their URLs."""
    parts = video.split(':')
    if len(parts) < 3:
        return None
    return ':'.join(parts[:-2] + [str(2 if season == 1 else 1), str(episode)])
