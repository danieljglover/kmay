"""TV guide line-up rules: display names, Sky-style genres and permanent channel numbers.

Pure functions; live.Live.lineup() supplies channels, guide data and stored numbers.
"""
import re
from collections import Counter

GENRES = ['Entertainment','Movies','Sports','News','Documentaries','Kids','Music','Lifestyle','Shopping','Religious','International']
# A channel tagged with several categories takes the most specific one.
PRIORITY = ['Kids','News','Sports','Movies','Music','Shopping','Religious','Documentaries','Lifestyle','Entertainment']
# IPTV-org categories, Samsung TV Plus groups and XMLTV programme categories. None = no signal.
TOKENS = {
    'kids':'Kids','children':'Kids','animation':'Animation','cartoons':'Kids','cartoon':'Kids','family kids':'Kids',
    'news':'News','business':'News','legislative':'News','weather':'News','news & opinion':'News','current affairs':'News',
    'sport':'Sports','sports':'Sports','football':'Sports','motorsport':'Sports',
    'movie':'Movies','movies':'Movies','film':'Movies','films':'Movies',
    'music':'Music','music & ambient':'Music',
    'shop':'Shopping','shopping':'Shopping',
    'religious':'Religious','religion':'Religious','faith':'Religious',
    'documentary':'Documentaries','documentaries':'Documentaries','nature':'Documentaries','science':'Documentaries',
    'education':'Documentaries','history':'Documentaries','factual':'Documentaries',
    'lifestyle':'Lifestyle','cooking':'Lifestyle','food':'Lifestyle','food & travel':'Lifestyle','travel':'Lifestyle',
    'outdoor':'Lifestyle','auto':'Lifestyle','relax':'Lifestyle','culture':'Lifestyle','home':'Lifestyle',
    'entertainment':'Entertainment','comedy':'Entertainment','reality':'Entertainment','crime':'Entertainment',
    'tv series':'Entertainment','classic':'Entertainment','family':'Entertainment','drama':'Entertainment',
    'series':None,'general':None,'undefined':None,
}
ADULT = {'xxx','adult'}
# Strong name signals for channels whose category is missing or generic.
NAMES = [
    ('Kids',r'\b(cbbc|cbeebies|nick ?jr|nickelodeon|nicktoons|cartoon|boomerang|cartoonito|disney j|baby ?tv|tiny ?pop|pop up|teletubbies|moonbug|kids|toons|pocoyo|baby shark)\b'),
    ('News',r'\bnews\b|\b(parliament|cnbc|bloomberg|cnn|euronews|france 24|reuters|al jazeera|talktv|dw)\b'),
    ('Sports',r'\b(sports?|tnt sports|dazn|eurosport|premier sports|viaplay sports|laliga|racing tv|mutv|lfc tv|golf|tennis|fifa\+|rugby|wrestling|poker)\b'),
    ('Movies',r'\b(cinema|film4|films?|movies?|moviesphere)\b'),
    ('Music',r'\b(mtv|music|now \d0|now rock|vevo|xite|clubland|kiss|hits|trace|totalmusic)\b'),
    ('Shopping',r'\b(qvc|ideal world|jewellery|gems tv|tjc|shop|tv warehouse)\b'),
    ('Religious',r'\b(god tv|faith|gospel|revelation|islam|loveworld|tbn|miracle|sanskar|bakthi|mta\d)\b'),
    ('Documentaries',r'\b(discovery|nat ?geo|history|nature|documentar\w*|wildlife|planet|earth)\b|\bwild\b(?! at)'),
]
# International entertainment (Sky's 700s) that UK playlists label "General".
INTERNATIONAL = r'\b(bangla|tamil|punjab|panjab|bharat|hindi|urdu|zee|star ?plus|star vijay|sony|colors|utsav|hum|geo tv|arabi[ac]|persian|pashto|iran|mbc|kanal|hellenic|akaal|sangat|garshom|aathavan|ibc|channel s|dunya|kanshi|noor|safeer|iqra|atn|hala|anand|brit asia|ptc|b4u|aaj tak|ndtv|al hiwar|der tv)\b'


def display_name(name):
    """Name without quality or availability labels: "BBC Three HD (720p) [Geo-blocked]" -> "BBC Three"."""
    name = re.sub(r'\[[^]]*\]|\((?:\d+[pi]|United Kingdom|Germany)\)', '', name, flags=re.I).strip()
    name = re.sub(r'\s+(?:UK|GB)$', '', re.sub(r'\s+(?:F?HD|UHD|SD|4K)$', '', name, flags=re.I)).strip()
    return re.sub(r'\s{2,}', ' ', name) or 'Unnamed channel'


def tokens_genre(values):
    """The most specific genre among category tokens, or None."""
    found = set()
    for value in values:
        for token in re.split(r'[;,/|]', str(value or '')):
            token = token.strip().casefold()
            if token in ADULT:return 'Adult'
            found.add(TOKENS.get(token))
    # Animation is Kids only when nothing else describes it ("Animation;Comedy" is South Park).
    if 'Animation' in found and not found-{'Animation','Kids',None}:found.add('Kids')
    return next((g for g in PRIORITY if g in found), None)


def genre(channel, guide_genre=None, languages=('english',)):
    """Sky-style genre: playlist category, then the guide's dominant genre, then strong name signals."""
    name = display_name(channel.get('name','')).casefold()
    tagged = tokens_genre([channel.get('category','')])
    if tagged == 'Adult':return tagged
    named = next((g for g,pattern in NAMES if re.search(pattern, name)), None)
    result = tagged or named or guide_genre or 'Entertainment'
    language = str(channel.get('language') or '').casefold()
    foreign = language and not any(l in language for l in languages)
    if result == 'Entertainment' and (foreign or re.search(INTERNATIONAL, name)):return 'International'
    return result


def guide_genres(programmes):
    """Each guide channel's genre when at least half of its categorised programmes agree."""
    votes = {}
    for p in programmes:
        found = tokens_genre(p.get('categories') or [p.get('category','')])
        if found and found != 'Adult':votes.setdefault(p['epg_id'],Counter())[found] += 1
    return {epg:top for epg,count in votes.items() for top,n in [count.most_common(1)[0]] if n*2 >= sum(count.values())}


def assign_numbers(rows, state, reviewed, bands, overflow=5000):
    """Permanent numbers for one country.

    rows: dicts with key, genre, fast and reviewed (number or None), in priority order.
    state: {'numbers':{key:n}, 'retired':[n]}, updated in place. Numbers are never reused:
    a channel keeps its number while absent, and a reviewed number never displaces another key.
    Returns ({key:n}, changed, collisions).
    """
    numbers, retired = state.setdefault('numbers',{}), state.setdefault('retired',[])
    holders = {n:key for key,n in numbers.items()}
    reserved = set(reviewed.values()) | set(retired)
    result, changed, collisions = {}, False, []
    for row in rows:
        n = row.get('reviewed')
        if n is None or holders.get(n, row['key']) != row['key'] or n in result.values():
            if n is not None and holders.get(n, row['key']) != row['key']:collisions.append((row['key'],n))
            continue
        old = numbers.get(row['key'])
        if old != n:
            if old is not None:retired.append(old)
            numbers[row['key']] = n; holders[n] = row['key']; changed = True
        result[row['key']] = n
    for row in rows:
        if row['key'] not in result and row['key'] in numbers:result[row['key']] = numbers[row['key']]
    used = set(holders) | reserved
    for row in rows:
        if row['key'] in result:continue
        ranges = bands.get(row['genre'], bands['Entertainment'])
        if row.get('fast'):ranges = [r for r in ranges if r[0] >= 1000] or ranges
        n = next((n for low,high in ranges for n in range(low,high+1) if n not in used), None)
        if n is None:n = next(n for n in range(overflow, overflow+1_000_000) if n not in used)
        numbers[row['key']] = result[row['key']] = n; used.add(n); holders[n] = row['key']; changed = True
    return result, changed, collisions
