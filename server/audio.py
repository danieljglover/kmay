"""Language evidence for films and episodes. A source label never verifies a track."""
import re

ENGLISH_REQUIRED = 'No verified English audio'
ENGLISH = re.compile(r'(?:en|eng)(?:[-_][a-z0-9]{2,8})*|english', re.I)
ENGLISH_NAME = re.compile(r'^(?:english|eng|en)(?:$|[ .(\[\-])', re.I)
# English subtitles, captions and release flags are not evidence about the soundtrack.
SUBTITLES = re.compile(
    r'\b(?:english|eng|en)[ ._-]+(?:sub(?:bed|titles?)?s?|cc|captions?|srt)\b|'
    r'\b(?:sub(?:titles?)?s?|cc|captions?)[ .:_-]+(?:english|eng|en)\b', re.I)
FOREIGN_NAME = re.compile(
    r'\b(?:french|fran[cç]ais|spanish|espa[nñ]ol|castellano|latino|portuguese|portugu[eê]s|'
    r'russian|german|deutsch|italian|italiano|telugu|hindi|korean|arabic|persian|vietnamese|'
    r'turkish|japanese|chinese|mandarin|tamil|polish|dutch|ukrainian|bengali|kannada|malayalam)\b', re.I)
ENGLISH_WORD = re.compile(r'\b(?:english|eng|en[-_]gb|en[-_]us)\b', re.I)


def english(tag):
    return isinstance(tag, str) and bool(ENGLISH.fullmatch(tag.strip()))


def english_track(language, name=''):
    """A conflicting language code takes precedence over a display name."""
    if SUBTITLES.search(name) or FOREIGN_NAME.search(name):
        return False
    if language:
        return english(language)
    return bool(ENGLISH_NAME.match(name.strip()))


def preference(language, name='', default=False):
    """Prefer main programme audio, then British English, then the source default."""
    alternate = bool(re.search(r'\b(commentary|description|descriptive|described|ad)\b', name, re.I))
    return alternate, str(language).lower().replace('_','-') != 'en-gb', not default


def declared(item):
    """True, False or None for English, explicitly other, or unspecified/multi."""
    for key in ('audioLanguages','audio_languages','audioLanguage','audio_language','languages','language','lang'):
        value = item.get(key)
        if not value:
            continue
        values = value if isinstance(value, (list, tuple)) else [value]
        tags = [part.lower().strip() for v in values
                for part in re.split(r'[,;/+|]', str(v)) if part.strip()]
        if any(english(tag) or english_track('',tag) for tag in tags):
            return True
        if any(tag not in ('mul','multi','multilingual','und','unknown','zxx') for tag in tags):
            return False
    return None


def require_single_track(languages):
    """Only one track can be tied to the sampled dialogue in a muxed file."""
    if len(languages) != 1:
        raise ValueError(ENGLISH_REQUIRED)
    tag = (languages[0] or '').strip().lower()
    if tag not in ('', 'und') and not english(tag):
        raise ValueError(ENGLISH_REQUIRED)
