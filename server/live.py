"""Live channels, bounded XMLTV imports and sports schedules.

Provider URLs never form public channel identities. Snapshots are replaced in one
transaction so a failed refresh cannot remove a working channel list or guide.
"""
import asyncio
import gzip
import hashlib
import io
import json
import re
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urljoin, urlsplit, quote, urlencode
from bisect import bisect_left

from bs4 import BeautifulSoup
from defusedxml.ElementTree import iterparse
from network import valid_url
from verification import probe
from guide_aliases import UK_GUIDES, NAME_ALIASES, ROW_ALIASES, uk_sports_identity
import lineup as rules
from channel_numbers import REVIEWED, BANDS, OVERFLOW
from live_packs import PACKS, pack_sources

MAX_XML = 64_000_000
# Built-in guide feeds: the market each one describes, and gap-filling priority.
# Name matches never cross markets (German "Sky Atlantic" is not the UK channel);
# FAST feeds such as Plex describe the same channel everywhere. Manual feeds: any.
GUIDE_COUNTRY = {'freeview-guide':'uk','epgpw-guide':'uk','epgtalk-guide':'uk','epgshare-uk':'uk','pluto-guide':'uk',
                 'samsung-guide':'uk','epgshare-es':'es','epgshare-de':'de','epgshare-plex':'any'}
GUIDE_PRIORITY = {'freeview-guide':0,'epgpw-guide':1,'epgtalk-guide':2,'epgshare-uk':3,'pluto-guide':4,'samsung-guide':5}
NOISE = {'tv','uk','gb','hd','sd','fhd','uhd','the','channel'}
# Catalogue and player pages that refuse non-browser clients.
BROWSER = {'user-agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'}
# Champagne directory hosts and what the proxy does with them.
DIRECTORY_STATUS = {
    'ntv.cx':'Channels imported (NTV)', 'freestreams-live.my':'Channels imported (FreeStreamsLive)',
    'streamfree.top':'Sports events imported (Streamfree)', 'strmfree.link':'Sports events imported (Streamfree)',
    'dlhd.st':'UK channels imported (DaddyLive)', 'daddylive.pk':'UK channels imported (DaddyLive)',
    'dlive.sx':'UK channels imported (DaddyLive)', 'thedaddy.pk':'UK channels imported (DaddyLive)',
    'zlive.st':'UK channels imported (zlive)', 'i.mjh.nz':'Samsung TV Plus channels and guides imported',
    'github.com':'Repository: import a published M3U / XMLTV URL',
    'streamed.pk':'Closed permanently', 'strmd.link':'Closed permanently',
    'vavoo.to':'Streams use port 8008, which the proxy cannot reach', 'huhu.to':'Streams use port 8008, which the proxy cannot reach',
    'heartivetv.pages.dev':'Blocked in the UK (HTTP 451)', 'hoofoot.ru':'Site no longer resolves', 'watchfooty.st':'Site no longer resolves',
}


def guide_name(value):
    """Ignore presentation labels, but retain regions, languages and timeshifts."""
    value = re.sub(r'\[(?:Geo-blocked|Not 24/7)\]|\((?:\d+[pi]|United Kingdom)\)', '', value, flags=re.I)
    value = re.sub(r'\b(?:HD|SD|UHD|FHD)\b', '', value, flags=re.I)
    return re.sub(r'[^\w+]', '', value.casefold())


def guide_identity(value):
    # IPTV-org uses BBCOne.uk@WalesHD; other guides use BBCOneWalesHD.uk.
    base, _, variant = value.partition('@')
    match = re.fullmatch(r'(.+)\.([a-z]{2})', base, re.I)
    if not match:return value.casefold()
    name, country = match.groups()
    if variant.upper() not in ('', 'SD', 'HD', 'UHD', 'FHD', country.upper(), 'UK', 'GB'):
        name += variant
    name = re.sub(r'(?:UHD|FHD|HD|SD)$', '', name, flags=re.I)
    return guide_name(name)+'.'+country.casefold()


def guide_tokens(value):
    """Word set ignoring order and labels: "Rakuten TV Action Movies UK" = "Action Movies - Rakuten TV"."""
    value = re.sub(r'\[[^]]*\]|\((?:\d+[pi]|United Kingdom)\)', '', value, flags=re.I)
    words = set(re.findall(r'[a-z0-9+]+', value.casefold())) - NOISE
    # One remaining word is enough when it is distinctive ("GOD TV" = "GOD Channel").
    return ' '.join(sorted(words)) if len(words) >= 2 or words and len(next(iter(words))) >= 3 else ''


def plain_name(value):
    """Display name without quality/availability labels or a trailing UK."""
    value = re.sub(r'\[[^]]*\]|\((?:\d+[pi]|United Kingdom)\)', '', value, flags=re.I).strip()
    return re.sub(r'\s+UK$', '', value)


def channel_countries(channel):
    """Markets a channel belongs to: its ID's country (Foo.us@UK is the UK feed of a US
    channel) and the playlist's country, since a UK playlist carries UK feeds."""
    countries = set()
    match = re.search(r'\.([a-z]{2})(?:@([^@]*))?$', channel.get('epg_id', ''), re.I)
    if match:
        countries.add('uk' if (match[2] or '').upper() in ('UK', 'GB') else match[1].casefold())
    if channel.get('country'):
        countries.add(str(channel['country']).casefold())
    return {'uk' if c == 'gb' else c for c in countries}


def channel_stream_identity(epg):
    # Numeric/provider-local IDs cannot safely identify another provider's channel.
    base,_,variant=epg.partition('@')
    match=re.fullmatch(r'([\w+]+)\.([a-z]{2})',base,re.I)
    if not match:return None
    name,country=match.groups();country=country.casefold()
    name=re.sub(r'(?:UHD|FHD|HD|SD)$','',name,flags=re.I)
    variant=re.sub(r'(?:UHD|FHD|HD|SD)$','',variant,flags=re.I).casefold()
    if variant==country or country=='uk' and variant=='gb':variant=''
    key=uk_sports_identity(guide_name(name)+'.'+country)
    # Sky's UK channel is branded NFL in-season and Action outside the season.
    if key=='skysportsnfl.uk':key='skysportsaction.uk'
    # Preserve market/language/region separately: Foo.us@UK is not Foo.us@SD.
    return key+('@'+guide_name(variant) if variant else '')


LANGUAGES = {'english','german','spanish','french','italian','arabic','hindi','urdu','portuguese','dutch','polish','turkish'}


def row_name(channel):
    """Guide display name, adding an IPTV-org region the name omits ("BBC One" @London -> "BBC One London")."""
    name = rules.display_name(channel['name'])
    variant = re.sub(r'(?:UHD|FHD|HD|SD)$','',channel.get('epg_id','').partition('@')[2],flags=re.I)
    if re.fullmatch(r'[A-Za-z]{3,}',variant) and variant.casefold() not in LANGUAGES and guide_name(variant) not in guide_name(name):
        name += ' '+re.sub(r'(?<=[a-z])(?=[A-Z])',' ',variant)
    return name


def identity(*parts):
    return hashlib.sha256('\0'.join(parts).encode()).hexdigest()[:24]


def xml_time(value):
    value = value.strip()
    if not re.fullmatch(r'\d{14}\s*[+-]\d{4}', value):
        raise ValueError('XMLTV times must include seconds and a timezone')
    return int(datetime.strptime(re.sub(r'\s+', '', value), '%Y%m%d%H%M%S%z').timestamp())


def parse_m3u(raw, source, base):
    text = raw.decode('utf-8-sig')
    if not text.lstrip().startswith('#EXTM3U'):
        raise ValueError('Expected an extended M3U playlist')
    channels = {}
    info = None
    headers = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('#EXTINF:'):
            attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', line))
            name = re.split(r',(?=(?:[^"]*"[^"]*")*[^"]*$)', line, maxsplit=1)
            info = (attrs, name[-1].strip()[:200])
            headers = {header:attrs[key][:2048] for key,header in
                       (('http-user-agent','user-agent'),('http-referrer','referer')) if attrs.get(key)}
        elif line.startswith('#EXTVLCOPT:'):
            key, _, value = line[11:].partition('=')
            key = {'http-user-agent':'user-agent', 'http-referrer':'referer'}.get(key)
            if key:
                headers[key] = value[:2048]
        elif line and not line.startswith('#') and info:
            attrs, name = info
            info = None
            try:
                url = valid_url(urljoin(base, line))
            except ValueError:
                continue
            # Empty tvg-id is deliberately not merged by display name.
            epg = attrs.get('tvg-id', '')[:200]
            cid = identity(source, epg or url)
            channel = channels.setdefault(cid, {
                'id':cid, 'name':name or attrs.get('tvg-name', 'Unnamed channel'),
                'epg_id':epg, 'category':attrs.get('group-title', 'General')[:100],
                'country':attrs.get('tvg-country', '')[:50],
                'language':attrs.get('tvg-language', '')[:50],
                'logo':attrs.get('tvg-logo', ''), 'streams':[]})
            if len(channel['streams']) < 12 and not any(s['url'] == url for s in channel['streams']):
                channel['streams'].append({'id':identity(source,url), 'url':url, 'headers':dict(headers)})
            if len(channels) > 20000:
                raise ValueError('Playlist exceeds 20,000 channels')
    if not channels:
        raise ValueError('Playlist contains no supported HTTP channels')
    return list(channels.values())


def xml_episode(node):
    """On-screen episode label: S14 E3, from onscreen, xmltv_ns or a Samsung "S01 E19" sub-title."""
    for item in node.findall('episode-num'):
        text = (item.text or '').strip()
        if item.get('system') == 'onscreen':
            match = re.fullmatch(r'S(\d+)\s*E(\d+)', text, re.I)
            if match:return f'S{int(match[1])} E{int(match[2])}'
            if text:return text[:40]
    for item in node.findall('episode-num'):
        if item.get('system') == 'xmltv_ns':
            parts = [p.split('/')[0].strip() for p in (item.text or '').split('.')] + ['','']
            season, episode = (int(p)+1 if p.isdigit() else None for p in parts[:2])
            if episode:return (f'S{season} ' if season else '')+f'E{episode}'
    return ''


def parse_xmltv(raw, now=None, include_channels=False):
    if raw.startswith(b'\x1f\x8b'):
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as zipped:
            raw = zipped.read(MAX_XML + 1)
    if len(raw) > MAX_XML:
        raise ValueError('Guide exceeds expanded size limit')
    now = int(time.time()) if now is None else now
    result = []
    channels = {}
    root = None
    for event, node in iterparse(io.BytesIO(raw), events=('start','end')):
        if root is None:
            root = node
            if node.tag != 'tv':
                raise ValueError('Expected an XMLTV guide')
        if event != 'end':
            continue
        if node.tag == 'channel':
            epg=node.get('id','')[:200]
            icon=next((i.get('src','') for i in node.findall('icon') if re.match(r'https?://',i.get('src',''))),'')
            if epg:channels[epg]=((node.findtext('display-name') or epg)[:200],icon[:2048])
            node.clear()
        if node.tag == 'programme':
            try:
                start, end = xml_time(node.get('start','')), xml_time(node.get('stop',''))
                channel = node.get('channel','')[:200]
                if channel and start < end and end > now - 86400 and start < now + 7*86400:
                    subtitle=(node.findtext('sub-title') or '').strip()[:300]
                    episode=xml_episode(node)
                    match=re.fullmatch(r'S(\d+)\s*E(\d+)',subtitle,re.I)
                    if match:subtitle,episode=('',episode or f'S{int(match[1])} E{int(match[2])}')
                    categories=[c.text.strip()[:100] for c in node.findall('category') if (c.text or '').strip()][:3]
                    year=re.match(r'\d{4}',(node.findtext('date') or '').strip())
                    image=next((i.get('src','') for i in node.findall('icon') if re.match(r'https?://',i.get('src',''))),'')
                    programme={'epg_id':channel, 'start':start, 'end':end,
                        'title':(node.findtext('title') or 'Untitled programme')[:300],
                        'description':(node.findtext('desc') or '')[:6000],
                        'category':(node.findtext('category') or '')[:100]}
                    # Optional extras stay absent when empty to keep the stored guide small.
                    extras={'subtitle':subtitle,'episode':episode,'categories':categories,'year':int(year[0]) if year else 0,'image':image[:2048],
                            'new':(node.find('new') is not None or node.find('premiere') is not None) and node.find('previously-shown') is None}
                    programme.update({k:v for k,v in extras.items() if v})
                    result.append(programme)
            except ValueError:
                pass
            node.clear()
            root.clear()
            if len(result) > 500000:
                raise ValueError('Guide has too many programmes')
    return (result,channels) if include_channels else result


SEEDS = [
    {'id':'ntv','name':'NTV UK sports channels','kind':'ntv','url':'https://ntv.cx','enabled':True},
    {'id':'freestreams','name':'FreeStreamsLive sports channels','kind':'freestreams','url':'https://freestreams-live.my/live-tv/','enabled':True},
    {'id':'epgtalk-guide','name':'EPGTalk UK guide (48 hours)','kind':'xmltv','url':'https://raw.githubusercontent.com/acidjesuz/EPGTalk/master/UK_lite.xml.gz','enabled':True},
    {'id':'freeview-guide','name':'Freeview UK guide','kind':'xmltv','url':'https://raw.githubusercontent.com/dp247/Freeview-EPG/master/epg.xml','enabled':True},
    {'id':'epgpw-guide','name':'EPG.pw UK guide','kind':'xmltv','url':'https://epg.pw/xmltv/epg_GB.xml.gz','enabled':True},
    {'id':'iptv-uk','name':'IPTV-org UK','kind':'m3u','url':'https://iptv-org.github.io/iptv/countries/uk.m3u','enabled':True},
    {'id':'iptv-en','name':'IPTV-org English','kind':'m3u','url':'https://iptv-org.github.io/iptv/languages/eng.m3u','enabled':False},
    {'id':'free-tv','name':'Free-TV','kind':'m3u','url':'https://raw.githubusercontent.com/Free-TV/IPTV/master/playlist.m3u8','enabled':False},
    {'id':'pluto-guide','name':'Pluto TV UK guide · i.mjh.nz','kind':'xmltv','url':'https://i.mjh.nz/PlutoTV/gb.xml.gz','enabled':True},
    # EPGShare01 publishes daily XMLTV guides. match_only keeps just the channels this
    # proxy carries, so the large FAST and other-market feeds stay small in the database.
    {'id':'epgshare-uk','name':'EPGShare01 UK guide','kind':'xmltv','url':'https://epgshare01.online/epgshare01/epg_ripper_UK1.xml.gz','enabled':True},
    {'id':'epgshare-plex','name':'EPGShare01 Plex guide','kind':'xmltv','url':'https://epgshare01.online/epgshare01/epg_ripper_PLEX1.xml.gz','enabled':True,'match_only':True},
    {'id':'epgshare-es','name':'EPGShare01 Spain guide','kind':'xmltv','url':'https://epgshare01.online/epgshare01/epg_ripper_ES1.xml.gz','enabled':True,'match_only':True},
    {'id':'epgshare-de','name':'EPGShare01 Germany guide','kind':'xmltv','url':'https://epgshare01.online/epgshare01/epg_ripper_DE1.xml.gz','enabled':True,'match_only':True},
    {'id':'samsung-guide','name':'Samsung TV Plus UK guide · i.mjh.nz','kind':'xmltv','url':'https://i.mjh.nz/SamsungTVPlus/gb.xml.gz','enabled':True},
    {'id':'streamfree','name':'Streamfree sports','kind':'streamfree','url':'https://streamfree.top','enabled':True},
    {'id':'daddylive','name':'DaddyLive UK channels','kind':'daddylive','url':'https://thedaddy.pk/24-7-channels.php','enabled':True},
    {'id':'zlive','name':'zlive UK channels','kind':'zlive','url':'https://iptv.zlive.st/channels.json','enabled':True},
    {'id':'samsung-uk','name':'Samsung TV Plus UK · i.mjh.nz','kind':'mjh','url':'https://i.mjh.nz/SamsungTVPlus/.channels.json.gz','enabled':True},
    # IPTV-org UK already carries many Pluto channels.
    {'id':'pluto-uk','name':'Pluto TV UK · i.mjh.nz','kind':'mjh','url':'https://i.mjh.nz/PlutoTV/.channels.json.gz','enabled':False},
    {'id':'footybite','name':'Footybite sports','kind':'footybite','url':'https://www.footybite.football/','enabled':True},
    {'id':'champagne-tv','name':'Champagne Live TV directory','kind':'directory','url':'https://champagne.pages.dev/movies-shows-sports/live-tv','enabled':True},
    {'id':'champagne-sports','name':'Champagne sports directory','kind':'directory','url':'https://champagne.pages.dev/movies-shows-sports/live-sports','enabled':True},
]


class Live:
    def __init__(self, store, network, providers, relay):
        self.store, self.network, self.providers, self.relay = store, network, providers, relay
        self.db = store.db
        self.lock = asyncio.Lock()
        self.task = None
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS live_sources(id TEXT PRIMARY KEY, config TEXT NOT NULL, updated REAL DEFAULT 0, attempted REAL DEFAULT 0, error TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS live_channels(id TEXT PRIMARY KEY, source TEXT NOT NULL, epg TEXT, data TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS live_channels_source ON live_channels(source);
            CREATE TABLE IF NOT EXISTS live_programmes(source TEXT, epg TEXT, start INTEGER, end INTEGER, data TEXT, PRIMARY KEY(source,epg,start));
            CREATE INDEX IF NOT EXISTS live_programmes_time ON live_programmes(epg,start,end);
            CREATE TABLE IF NOT EXISTS live_guide_channels(source TEXT, epg TEXT, name TEXT, PRIMARY KEY(source,epg));
            CREATE TABLE IF NOT EXISTS live_guide_meta(source TEXT, epg TEXT, icon TEXT, genre TEXT, PRIMARY KEY(source,epg));
            CREATE TABLE IF NOT EXISTS live_events(id TEXT PRIMARY KEY, source TEXT, start INTEGER, data TEXT);
            CREATE INDEX IF NOT EXISTS live_events_source ON live_events(source,start);
        ''')
        with self.db:
            # Streamed closed permanently in October 2026; its events would stay "live".
            if self.db.execute("SELECT 1 FROM live_sources WHERE id='streamed'").fetchone():
                for table in ('live_channels','live_programmes','live_events','live_guide_channels','live_guide_meta'):
                    self.db.execute(f"DELETE FROM {table} WHERE source='streamed'")
                self.db.execute("DELETE FROM live_sources WHERE id='streamed'")
            for item in SEEDS:
                if item['id'] in store.get('live_removed',[]):continue
                self.db.execute('INSERT OR IGNORE INTO live_sources(id,config) VALUES (?,?)',(item['id'],json.dumps(item)))
            if store.get('live_playlist_headers_version',0)<1:
                self.db.execute("UPDATE live_sources SET attempted=0 WHERE json_extract(config,'$.kind')='m3u'")
                self.db.execute('INSERT OR REPLACE INTO documents VALUES (?,?)',('live_playlist_headers_version','1'))

    def sources(self, public=True):
        result = []
        for sid, config, updated, attempted, error in self.db.execute('SELECT * FROM live_sources ORDER BY id'):
            item = json.loads(config)
            item.update(updated=updated, attempted=attempted, error=error, playback=self.store.get('live_verified:'+sid,{'status':'Playback not yet verified'}))
            if public:
                item.pop('url',None)
                item.pop('headers',None)
                item['host'] = urlsplit(json.loads(config).get('url','')).hostname
            result.append(item)
        return result

    def save_source(self, item):
        valid_url(item['url'])
        if item['kind'] not in ('m3u','xmltv'):
            raise ValueError('Manual sources must be M3U or XMLTV')
        item['id'] = item.get('id') or identity(item['kind'],item['url'])
        existing = next((s for s in self.sources(False) if s['id']==item['id']),None)
        if existing and existing['kind'] != item['kind']:
            raise ValueError('Built-in adapter type cannot be changed')
        item['enabled'] = item.get('enabled',True)
        with self.db:
            self.db.execute('INSERT INTO live_sources(id,config) VALUES (?,?) ON CONFLICT(id) DO UPDATE SET config=excluded.config,attempted=0',(item['id'],json.dumps(item)))
        return item['id']

    def source_action(self, sid, action):
        row = self.db.execute('SELECT config FROM live_sources WHERE id=?',(sid,)).fetchone()
        if not row:
            raise ValueError('Unknown source')
        with self.db:
            if action == 'remove':
                for table in ('live_channels','live_programmes','live_events','live_guide_channels','live_guide_meta'):
                    self.db.execute(f'DELETE FROM {table} WHERE source=?',(sid,))
                self.db.execute('DELETE FROM live_sources WHERE id=?',(sid,))
                # Remember removals so defaults are not reseeded after restart.
                removed = self.store.get('live_removed',[])
                self.store.put('live_removed',list(set(removed+[sid])))
            else:
                config = json.loads(row[0]); config['enabled'] = action == 'enable'
                self.db.execute('UPDATE live_sources SET config=?,attempted=0 WHERE id=?',(json.dumps(config),sid))

    def context(self):
        """Source configs, enabled ids and guide markets, re-read only after a database change."""
        revision = self.db.total_changes
        if getattr(self,'_context_revision',None) != revision:
            configs = {sid:json.loads(config) for sid,config in self.db.execute('SELECT id,config FROM live_sources')}
            self._context = {'configs':configs, 'enabled':{sid for sid,c in configs.items() if c.get('enabled')},
                             'market':{sid:c.get('market',GUIDE_COUNTRY.get(sid,'any')) for sid,c in configs.items()},
                             'priority':{sid:c.get('priority',GUIDE_PRIORITY.get(sid,6)) for sid,c in configs.items()}}
            self._context_revision = revision
        return self._context

    def enabled(self):
        return self.context()['enabled']

    def verified(self, sid, status):
        # Status writes invalidate every revision-keyed cache, so skip unchanged repeats.
        old = self.store.get('live_verified:'+sid,{})
        if old.get('status') != status or time.time()-old.get('at',0) > 600:
            self.store.put('live_verified:'+sid,{'at':time.time(),'status':status})

    def channel(self, cid):
        row = self.db.execute('SELECT source,epg,data FROM live_channels WHERE id=?',(cid,)).fetchone()
        if not row or row[0] not in self.enabled():
            raise ValueError('Channel is unavailable')
        return {**json.loads(row[2]), 'source':row[0], 'epg_id':row[1]}

    def members(self, cid):
        """Channels behind a guide row: a g: group (representative first) or one channel."""
        if not cid.startswith('g:'):return [self.channel(cid)]
        ids = self.lineup()['by_id'].get(cid)
        if not ids:raise ValueError('Channel is unavailable')
        return [self.channel(m) for m in ids]

    def row_candidates(self, channels, mappings=None):
        # A member's manual mapping replaces automatic matches for the whole row.
        mappings = self.store.get('live_mappings',{}) if mappings is None else mappings
        mapped = [c for c in channels if c['id'] in mappings] or channels
        return list(dict.fromkeys(pair for c in mapped for pair in self.guide_candidates(c)))

    def guide(self, ids, start, end):
        result = {}
        mappings = self.store.get('live_mappings',{})
        for cid in ids:
            try:
                channels = self.members(cid)
            except ValueError:
                continue
            programmes = []
            starts = []
            for source, epg in self.row_candidates(channels,mappings):
                rows = self.db.execute('SELECT data FROM live_programmes WHERE source=? AND epg=? AND start<? AND end>? ORDER BY start LIMIT 1500',(source,epg,end,start))
                for (data,) in rows:
                    programme = json.loads(data)
                    index = bisect_left(starts,programme['start'])
                    # Lower-priority feeds fill whole gaps without creating overlapping cells.
                    if index and programmes[index-1]['end'] > programme['start']:continue
                    if index < len(starts) and starts[index] < programme['end']:continue
                    # Artwork is fetched through the proxy; upstream image URLs stay here.
                    if programme.pop('image',''):programme['art'] = '/v1/live/art?'+urlencode({'source':source,'epg':epg,'start':programme['start']})
                    programme['source'] = source
                    starts.insert(index,programme['start']);programmes.insert(index,programme)
            result[cid] = programmes
        return result

    def lineup(self):
        """Guide rows: equivalent channels grouped, with Sky-style genres and permanent numbers (cached)."""
        key = (self.db.total_changes, int(time.time()//1800))
        if getattr(self,'_lineup_key',None) == key:return self._lineup
        context, listed = self.context(), self.listed()
        meta = {(source,epg):(icon,genre) for source,epg,icon,genre in self.db.execute('SELECT * FROM live_guide_meta')}
        groups = {}
        for cid,source,epg,data in self.db.execute('SELECT * FROM live_channels'):
            if source not in context['enabled']:continue
            channel = {**json.loads(data),'source':source,'epg_id':epg}
            pairs = self.guide_candidates(channel)
            kind = context['configs'].get(source,{}).get('kind','')
            country = str(channel.get('country') or '').split(';')[0].strip().casefold()
            if not country:country = next(iter(sorted(channel_countries(channel))),'uk')
            name = row_name(channel)
            ident = channel_stream_identity(epg)
            # A feed whose ID belongs to another market (5Cops.us@UK) is a FAST channel.
            market = re.search(r'\.([a-z]{2})(?:@|$)',epg,re.I)
            foreign = bool(market) and {'gb':'uk'}.get(market[1].casefold(),market[1].casefold()) != ('uk' if country == 'gb' else country)
            groups.setdefault(ROW_ALIASES.get(ident,ident) or cid,[]).append({
                'id':cid, 'name':name, 'country':'uk' if country == 'gb' else country, 'pairs':pairs,
                'genre':rules.genre(channel,next((meta[p][1] for p in pairs if meta.get(p,('',''))[1]),None),PACKS.get(country,{}).get('languages',('english',))),
                'logo':bool(channel.get('logo')) or any(meta.get(p,('',''))[0] for p in pairs), 'listed':cid in listed,
                'native':any('url' in s for s in channel.get('streams',[])), 'tier':{'m3u':0,'mjh':1}.get(kind,2),
                'fast':kind == 'mjh' or foreign or bool(re.match(r'(?:Pluto|Rakuten) TV\b',name))})
        rows = []
        for group,items in groups.items():
            items.sort(key=lambda m:(not m['listed'],not m['logo'],not m['native'],m['tier'],m['name'].casefold(),m['id']))
            first = items[0]
            if first['genre'] == 'Adult':continue
            rid = 'g:'+identity('group',group) if group != first['id'] else first['id']
            genre = first['genre'] if first['genre'] != 'Entertainment' else next((m['genre'] for m in items if m['genre'] not in ('Entertainment','Adult')),'Entertainment')
            reviewed = [REVIEWED.get(first['country'],{}).get(guide_name(m['name'])) for m in items]
            rows.append({'id':rid, 'key':group, 'name':first['name'], 'genre':genre, 'country':first['country'],
                         'logo':'/v1/live/logo/'+rid if any(m['logo'] for m in items) else '', 'members':[m['id'] for m in items],
                         'listed':any(m['listed'] for m in items), '_pairs':list(dict.fromkeys(p for m in items for p in m['pairs'])),
                         '_reviewed':min((n for n in reviewed if n),default=None), '_fast':all(m['fast'] or not m['listed'] for m in items),
                         '_rank':(not first['listed'],not first['logo'],first['tier'],first['name'].casefold(),rid)})
        numbers = self.store.get('live_numbers',{})
        changed = False
        for country in sorted({r['country'] for r in rows}):
            chosen = sorted((r for r in rows if r['country'] == country),key=lambda r:(r['_reviewed'] is None,r['_fast'],r['_rank']))
            assigned,dirty,collisions = rules.assign_numbers([{'key':r['key'],'genre':r['genre'],'fast':r['_fast'],'reviewed':r['_reviewed']} for r in chosen],
                                                             numbers.setdefault(country,{}),REVIEWED.get(country,{}),BANDS,OVERFLOW)
            for r in chosen:r['n'] = assigned[r['key']]
            changed |= dirty
        if changed:self.store.put('live_numbers',numbers)
        rows.sort(key=lambda r:(r['country'],r['n']))
        reverse = {}
        for r in rows:
            for pair in r['_pairs']:reverse.setdefault(pair,[]).append(r['id'])
        self._lineup = {'rows':[{k:v for k,v in r.items() if not k.startswith('_') and k != 'key'} for r in rows],
                        'by_id':{r['id']:r['members'] for r in rows}, 'member_row':{m:r['id'] for r in rows for m in r['members']},
                        'reverse':reverse, 'pairs':{r['id']:r['_pairs'] for r in rows}}
        # Number writes change total_changes; key the cache after them, as listed() does.
        self._lineup_key = (self.db.total_changes, int(time.time()//1800))
        return self._lineup

    def set_mapping(self, cid, epg_id, source=''):
        channel = self.members(cid)[0]
        maps = self.store.get('live_mappings',{})
        maps[channel['id']] = {'epg_id':epg_id,'source':source}
        self.store.put('live_mappings',maps)

    def logo_url(self, cid):
        """A member's playlist logo, else the matched guide channel's icon."""
        channels = self.members(cid)
        url = next((c['logo'] for c in channels if c.get('logo')),'')
        if url:return url
        for source,epg in self.row_candidates(channels):
            row = self.db.execute("SELECT icon FROM live_guide_meta WHERE source=? AND epg=? AND icon<>''",(source,epg)).fetchone()
            if row:return row[0]
        return ''

    def art_url(self, source, epg, start):
        row = self.db.execute('SELECT data FROM live_programmes WHERE source=? AND epg=? AND start=?',(source,epg,start)).fetchone()
        if not row or source not in self.enabled():raise ValueError('Artwork unavailable')
        url = json.loads(row[0]).get('image','')
        if not url:raise ValueError('Artwork unavailable')
        return url

    def search(self, query, country=''):
        """Upcoming programmes whose title matches, mapped to guide rows (seven days, at most 100)."""
        lineup = self.lineup();rows = {r['id']:r for r in lineup['rows']};now = int(time.time());found = {}
        for source,epg,start,end,data in self.titled(query,3000):
            if source not in self.enabled():continue
            for rid in lineup['reverse'].get((source,epg),()):
                row = rows[rid]
                if country and row['country'] != country or (rid,start) in found:continue
                # Confirm against the merged schedule: a higher-priority feed may own this slot.
                if not any(p['start'] == start for p in self.guide([rid],start,start+1).get(rid,[])):continue
                p = json.loads(data)
                found[(rid,start)] = {'row':rid,'n':row['n'],'name':row['name'],'title':p['title'],'episode':p.get('episode',''),
                                      'subtitle':p.get('subtitle',''),'start':start,'end':end,'live':start <= now < end}
                if len(found) >= 100:return sorted(found.values(),key=lambda r:(r['start'],r['n']))
        return sorted(found.values(),key=lambda r:(r['start'],r['n']))

    def guide_index(self):
        """Guide channels by identity, name and word set; duplicates keep the fullest schedule."""
        # Rebuild only after a database mutation, never once per channel per request.
        revision = self.db.total_changes
        if getattr(self,'_guide_revision',None) != revision:
            index = ({}, {}, {})
            counts = {(source,epg):count for source,epg,count in
                      self.db.execute('SELECT source,epg,sum(end>?) FROM live_programmes GROUP BY source,epg',(int(time.time()),))}
            self._guide_known = set(counts)
            for source,epg,name in self.db.execute('SELECT source,epg,name FROM live_guide_channels'):
                count = counts.get((source,epg),0)
                if not count:continue
                # Same normalised name within one feed is the same channel (HD/SD copies).
                for table,key in zip(index,(guide_identity(epg),guide_name(name),guide_tokens(name))):
                    if key:
                        best = table.setdefault(key,{}).get(source)
                        if not best or count > best[1]:table[key][source] = (epg,count)
            self._guide_identities,self._guide_names,self._guide_tokens = index
            self._guide_revision = revision
        return self._guide_identities,self._guide_names,self._guide_tokens

    def guide_candidates(self, channel):
        enabled = self.enabled()
        mapping = self.store.get('live_mappings',{}).get(channel['id'])
        if mapping:
            return [(source,mapping['epg_id']) for source in sorted(enabled) if not mapping.get('source') or source==mapping['source']]
        identities,names,tokens = self.guide_index()
        context = self.context()
        countries = channel_countries(channel)
        sources = sorted(enabled,key=lambda s:(context['priority'].get(s,6),s))
        market = [s for s in sources if context['market'].get(s,'any') in countries|{'any'}]
        candidates=[]
        aliases=[channel.get('guide_id'),channel['epg_id']]
        base,_,variant=channel['epg_id'].partition('@')
        if variant.upper() in ('SD','HD','UHD','FHD','UK','GB'):
            aliases.append(base)
        for epg in dict.fromkeys(aliases):
            if epg:candidates.extend((source,epg) for source in sources)
        candidates.extend((source,epg) for source,epg in UK_GUIDES.get(uk_sports_identity(guide_identity(channel['epg_id'])),()) if source in enabled)
        def matches(table,keys):
            found=[]
            for key in keys:
                for source in market:
                    if key and source in table.get(key,{}):found.append((source,table[key][source][0]))
            return found
        name = plain_name(channel['name'])
        if 'uk' in countries:
            candidates.extend(matches(names,NAME_ALIASES.get(guide_name(name),())))
        exact = matches(identities,[guide_identity(channel['epg_id'])]) + matches(names,dict.fromkeys([guide_name(channel['name']),guide_name(name)]))
        # Word-order matching only when nothing more exact exists.
        candidates.extend(exact or matches(tokens,[guide_tokens(channel['name'])]))
        # Only pairs that have programmes: aliases are tried against every enabled source.
        return [c for c in dict.fromkeys(candidates) if c in self._guide_known]

    def listed(self):
        """Channels with at least one programme in the next 24 hours (cached)."""
        now = time.time()
        key = (self.db.total_changes, int(now//1800))
        if getattr(self,'_listed_key',None) != key:
            enabled, start, result = self.enabled(), int(now), set()
            airing = set(self.db.execute('SELECT DISTINCT source,epg FROM live_programmes WHERE end>? AND start<?',(start,start+86400)))
            for cid,source,epg,data in self.db.execute('SELECT * FROM live_channels'):
                if source not in enabled:continue
                channel = {**json.loads(data),'source':source,'epg_id':epg}
                if any(pair in airing for pair in self.guide_candidates(channel)):result.add(cid)
            # Store after computing: guide_candidates may rebuild its index meanwhile.
            self._listed,self._listed_key = result,(self.db.total_changes, int(now//1800))
        return self._listed

    def matched_guide(self, sid, items, channels):
        """Keep only guide channels that match a channel this proxy carries in the feed's market."""
        country = self.context()['market'].get(sid,'any');enabled = self.enabled();wanted = set()
        for source,epg,data in self.db.execute('SELECT source,epg,data FROM live_channels'):
            if source not in enabled:continue
            channel = {**json.loads(data),'epg_id':epg}
            if country != 'any' and country not in channel_countries(channel):continue
            name = plain_name(channel['name'])
            wanted.update(k for k in (guide_identity(epg),guide_name(channel['name']),guide_name(name),guide_tokens(channel['name'])) if k)
            wanted.update(NAME_ALIASES.get(guide_name(name),()))
        kept = {epg:value for epg,value in channels.items() if wanted & {guide_identity(epg),guide_name(value[0]),guide_tokens(value[0])}}
        return [p for p in items if p['epg_id'] in kept], kept

    def channels(self, offset=0, limit=50, query='', category='', country='', language='', ids='', hidden='', order='', listings=''):
        enabled = self.enabled()
        items=[]
        # Channels without listings are hidden unless searched for, selected or requested.
        listed = None if listings == 'all' or query or ids else self.listed()
        unlisted = 0
        selected=set(ids.split(',')) if ids else None
        hidden=set(hidden.split(',')) if hidden else set()
        # Guide pairs with a matching title; the merged guide below still confirms each channel.
        titled=self.titled(query) if query else set()
        for cid,source,epg,data in self.db.execute('SELECT * FROM live_channels ORDER BY id'):
            if source not in enabled or cid in hidden or selected is not None and cid not in selected:
                continue
            item=json.loads(data)
            if category and item['category']!=category:continue
            if country and country.casefold() not in item['country'].casefold():continue
            if language and language.casefold() not in item['language'].casefold():continue
            if listed is not None and cid not in listed:
                unlisted += 1;continue
            if query and query.casefold() not in item['name'].casefold():
                if not any(pair in titled for pair in self.guide_candidates({**item,'source':source,'epg_id':epg})):continue
                programmes=self.guide([cid],int(time.time()),int(time.time())+7*86400).get(cid,[])
                if not any(query.casefold() in p['title'].casefold() for p in programmes):continue
            item.pop('streams',None)
            item['logo']='/v1/live/logo/'+cid if item.get('logo') else ''
            item.update(source=source,epg_id=epg)
            items.append(item)
        ranks={cid:index for index,cid in enumerate(order.split(',')) if cid}
        items.sort(key=lambda c:(ranks.get(c['id'],100000),c['source']!='iptv-uk',c['name'].casefold(),c['id']))
        page=items[offset:offset+limit]
        now=int(time.time())
        guide=self.guide([c['id'] for c in page],now,now+86400)
        for c in page:
            c['now']=next((p for p in guide.get(c['id'],[]) if p['start']<=now<p['end']),None)
            c['next']=next((p for p in guide.get(c['id'],[]) if p['start']>now),None)
        return {'channels':page,'total':len(items),'offset':offset,'unlisted':unlisted,'stale':any(s.get('error') for s in self.sources() if s.get('enabled'))}

    def titled(self, query, limit=None):
        """Guide pairs (or programme rows) whose title contains the query in the next seven days."""
        # SQLite LIKE already ignores ASCII case.
        now=int(time.time());pattern='%'+re.sub(r'([\\%_])',r'\\\1',query)+'%'
        rows=self.db.execute("SELECT source,epg,start,end,data FROM live_programmes WHERE end>? AND start<? AND json_extract(data,'$.title') LIKE ? ESCAPE '\\' ORDER BY start"+(' LIMIT ?' if limit else ''),
                             (now,now+7*86400,pattern)+((limit,) if limit else ()))
        return list(rows) if limit else {(source,epg) for source,epg,*_ in rows}

    def events(self, mode='today', sport='', timezone='Europe/London'):
        now=int(time.time()); enabled=self.enabled()
        zone=ZoneInfo(timezone)
        day=datetime.fromtimestamp(now,zone).replace(hour=0,minute=0,second=0,microsecond=0)
        start,end=day.timestamp(),(day+timedelta(days=1)).timestamp()
        events=[{**json.loads(row[1]),'source':row[0]} for row in self.db.execute('SELECT source,data FROM live_events ORDER BY start') if row[0] in enabled]
        # A source that has not refreshed recently cannot vouch that its events are live.
        fresh={s['id'] for s in self.sources(False) if now-s['updated']<7200}
        for e in events:e['live']=bool(e.get('live')) and e['source'] in fresh
        return [e for e in events if (not sport or e['sport']==sport) and
                (mode=='all' or mode=='live' and e.get('live') or mode=='upcoming' and e['start']>now or mode=='today' and (e['start']==0 or start<=e['start']<end))]

    async def refresh_source(self, source):
        sid, kind = source['id'], source['kind']
        def current():
            row=self.db.execute('SELECT config FROM live_sources WHERE id=?',(sid,)).fetchone()
            if not row:return False
            config=json.loads(row[0])
            return config.get('enabled') and config.get('url')==source['url'] and config.get('kind')==kind
        suffix='/streams' if kind=='streamfree' else '/api/get-channels?limit=50&offset=0&q=Sky%20Sports' if kind=='ntv' else ''
        extra={'headers':BROWSER} if kind in ('streamfree','daddylive','zlive') else {}
        raw, base = await self.network.read(source['url']+suffix,limit=MAX_XML if kind=='xmltv' else 16_000_000,**extra)
        if kind in ('m3u','freestreams','ntv','zlive','daddylive','mjh'):
            if kind=='ntv':
                tnt,_=await self.network.read(source['url']+'/api/get-channels?limit=50&offset=0&q=TNT%20Sports',limit=2_000_000)
                items=parse_ntv(raw,tnt,sid)
            elif kind in ('zlive','daddylive','mjh'):
                options={'region':source.get('region','gb'),'country':source.get('country','UK'),'language':source.get('language','English')} if kind=='mjh' else {}
                items=await asyncio.to_thread(lambda:{'zlive':parse_zlive,'daddylive':parse_daddylive,'mjh':parse_mjh}[kind](raw,sid,base,**options))
            else:
                items=await asyncio.to_thread(parse_freestreams,raw,sid,base) if kind=='freestreams' else await asyncio.to_thread(parse_m3u,raw,sid,base)
            for channel in items:
                # Country playlists rarely label their own country.
                if sid=='iptv-uk' or source.get('country'):channel['country']=channel['country'] or source.get('country','UK')
                if sid=='iptv-en':channel['language']=channel['language'] or 'English'
                for stream in channel['streams']:
                    parsed=urlsplit(stream.get('url',stream.get('embed','')))
                    if parsed.hostname=='jmp2.uk':
                        match=re.fullmatch(r'/plu-([a-f0-9]{24})\.m3u8',parsed.path)
                        if match:channel['guide_id']=match[1]
            if not current():return
            with self.db:
                self.db.execute('DELETE FROM live_channels WHERE source=?',(sid,))
                self.db.executemany('INSERT INTO live_channels VALUES (?,?,?,?)',[(c['id'],sid,c['epg_id'],json.dumps(c)) for c in items])
        elif kind == 'xmltv':
            items,channels=await asyncio.to_thread(parse_xmltv,raw,None,True)
            if not items:raise ValueError('Guide contains no current programmes')
            # A market feed may carry none of this proxy's channels today; that is not a failure.
            if source.get('match_only'):
                items,channels=await asyncio.to_thread(self.matched_guide,sid,items,channels)
            genres=rules.guide_genres(items)
            if not current():return
            with self.db:
                self.db.execute('DELETE FROM live_programmes WHERE source=?',(sid,))
                self.db.executemany('INSERT OR REPLACE INTO live_programmes VALUES (?,?,?,?,?)',[(sid,p['epg_id'],p['start'],p['end'],json.dumps(p)) for p in items])
                self.db.execute('DELETE FROM live_guide_channels WHERE source=?',(sid,))
                self.db.executemany('INSERT INTO live_guide_channels VALUES (?,?,?)',[(sid,epg,name) for epg,(name,_) in channels.items()])
                self.db.execute('DELETE FROM live_guide_meta WHERE source=?',(sid,))
                self.db.executemany('INSERT INTO live_guide_meta VALUES (?,?,?,?)',[(sid,epg,icon,genres.get(epg,'')) for epg,(_,icon) in channels.items() if icon or epg in genres])
        elif kind in ('streamfree','footybite'):
            if kind == 'streamfree':
                items=parse_streamfree(raw,sid,base)
            else:
                items=parse_footybite(raw,base)
                known={json.loads(row[0])['id']:json.loads(row[0]) for row in self.db.execute('SELECT data FROM live_events WHERE source=?',(sid,))}
                for item in items:
                    if not item['start']:item['start']=known.get(item['id'],{}).get('start',0)
                slots=asyncio.Semaphore(3)
                async def event_time(item):
                    async with slots:
                        try:
                            async with asyncio.timeout(8):
                                page,_=await self.network.read(item['page'],limit=2_000_000)
                            stamp=re.search(rb'var\s+sttime\s*=\s*[\'"](\d{10})[\'"]',page)
                            if stamp:item['start']=int(stamp[1])
                        except (ValueError,OSError,TimeoutError):pass
                # Upcoming events first. Confirm times from event pages, with a
                # bounded budget; unknown start times remain explicitly unknown.
                pending=sorted((e for e in items if not e['start']),key=lambda e:e['live'])[:16]
                await asyncio.gather(*(event_time(e) for e in pending))
            if not current():return
            with self.db:
                self.db.execute('DELETE FROM live_events WHERE source=?',(sid,))
                self.db.executemany('INSERT INTO live_events VALUES (?,?,?,?)',[(e['id'],sid,e['start'],json.dumps(e)) for e in items])
        elif kind == 'directory':
            soup=BeautifulSoup(raw,'html.parser')
            entries=[]
            for link in soup.select('a[href]'):
                # Champagne's site cards are icon links named by aria-label.
                url=urljoin(base,link['href']);name=link.get_text(' ',strip=True) or link.get('aria-label','') or link.get('title','')
                try:valid_url(url)
                except ValueError:continue
                if urlsplit(url).hostname!=urlsplit(base).hostname and name:
                    host=urlsplit(url).hostname
                    status=DIRECTORY_STATUS.get(host,'Adapter required')
                    entries.append({'name':name[:160],'host':host,'status':status})
            if current():self.store.put('live_candidates:'+sid,entries[:200])

    async def refresh(self, force=False, only=None):
        if self.lock.locked():return
        async with self.lock:
            # Channels first: match_only guides filter against the current channel list.
            for source in sorted(self.sources(False),key=lambda s:(s['kind']=='xmltv',s['id'])):
                if not source.get('enabled') or only and source['id'] not in only:continue
                period=300 if source['kind'] in ('streamfree','footybite') else 21600 if source['kind']=='xmltv' else 86400
                if not force and time.time()-source['attempted']<period:continue
                error=''
                try:
                    async with asyncio.timeout(90):await self.refresh_source(source)
                except asyncio.CancelledError:raise
                except Exception as exc:
                    # No URLs, tokens, browser paths or upstream bodies in diagnostics.
                    error='Refresh failed: '+type(exc).__name__+'. Previous data retained.'
                    if isinstance(exc,TimeoutError):error='Source timed out. Previous data retained.'
                    elif re.fullmatch(r'Upstream HTTP \d{3}',str(exc)):error=str(exc)+'. Previous data retained.'
                latest=next((s for s in self.sources(False) if s['id']==source['id']),None)
                if not latest or latest['url']!=source['url'] or not latest.get('enabled'):continue
                with self.db:
                    self.db.execute('UPDATE live_sources SET attempted=?,updated=CASE WHEN ?=\'\' THEN ? ELSE updated END,error=? WHERE id=?',
                        (time.time(),error,time.time(),error,source['id']))

    async def schedule(self):
        while True:
            await self.refresh()
            await asyncio.sleep(60)

    def start_refresh(self, only=None):
        if self.lock.locked() or self.task and not self.task.done():return False
        self.task=asyncio.create_task(self.refresh(True,only));return True

    def countries(self, counts=None):
        """Country packs and any other country present in the line-up, with guide row counts."""
        if counts is None:
            counts={}
            for row in self.lineup()['rows']:counts[row['country']]=counts.get(row['country'],0)+1
        configs=self.context()['configs'];result=[]
        for cc,pack in PACKS.items():
            primary=next((s['id'] for s in pack_sources(cc)),None)
            enabled=cc=='uk' or bool(configs.get(primary,{}).get('enabled'))
            refreshing=enabled and primary in configs and not self.db.execute('SELECT updated FROM live_sources WHERE id=?',(primary,)).fetchone()[0]
            result.append({'code':cc,'name':pack['name'],'rows':counts.get(cc,0),'pack':True,'enabled':enabled,'refreshing':bool(refreshing)})
        result+=[{'code':cc,'name':cc.upper(),'rows':n,'pack':False,'enabled':True,'refreshing':False} for cc,n in sorted(counts.items()) if cc not in PACKS]
        return result

    def set_country(self, cc, enabled):
        """Add or remove a country pack. Disabling keeps data out of view but keeps channel numbers."""
        if cc not in PACKS:raise ValueError('Unknown country')
        if cc=='uk':raise ValueError('The UK line-up is built in')
        configs=self.context()['configs'];changed=[]
        for source in pack_sources(cc):
            old=configs.get(source['id'])
            if old and old.get('pack')!=cc:
                # A built-in source the pack reuses (the German EPGShare guide): enable it, never disable it.
                if not enabled or old.get('enabled'):continue
                config={**old,'enabled':True}
            elif not enabled:
                if not old:continue
                config={**old,'enabled':False}
            else:config=source
            with self.db:
                self.db.execute('INSERT INTO live_sources(id,config) VALUES (?,?) ON CONFLICT(id) DO UPDATE SET config=excluded.config,attempted=0',(source['id'],json.dumps(config)))
            if config['enabled']:changed.append(source['id'])
        removed=self.store.get('live_removed',[])
        if enabled and set(removed)&set(changed):self.store.put('live_removed',sorted(set(removed)-set(changed)))
        if changed:self.start_refresh(set(changed))
        return changed

    async def resolve(self, target, base, excluded=(), preferred=''):
        try:
            async with asyncio.timeout(65):
                return await self._resolve(target,base,excluded,preferred)
        except TimeoutError:
            return {'stream':None,'errors':[],'message':'Provider timed out. Retry or choose another source.'}

    async def candidates(self, target):
        kind=target['kind']; key=target['id']
        if kind=='channel':
            # A g: row resolves through its representative; equivalent members join below.
            members=self.members(key);channel=members[0];sid=channel['source']; streams=channel['streams']
            if sid=='freestreams':
                streams=list(streams)
                try:
                    async with asyncio.timeout(8):
                        raw,page=await self.network.read(streams[0]['embed'],limit=2_000_000)
                        soup=BeautifulSoup(raw,'html.parser')
                        frame=soup.select_one('iframe[src]')
                        if frame:
                            initial=valid_url(urljoin(page,frame['src']))
                            raw,final=await self.network.read(initial,limit=1_000_000)
                            for alternative in parse_stream_choices(raw,final):
                                if alternative==initial:continue
                                streams.append({'id':identity(sid,page,alternative),'embed':page,'frame_url':alternative,
                                                'name':'FreeStreamsLive / alternate '+str(len(streams))})
                except (ValueError,OSError,TimeoutError):pass
            streams=[{**s,'_source':sid} for s in streams]
            key=channel_stream_identity(channel['epg_id'])
            if key:
                enabled=self.enabled();seen={s['id'] for s in streams}
                for cid,source,epg,data in self.db.execute('SELECT * FROM live_channels ORDER BY id'):
                    if cid==channel['id'] or source not in enabled or channel_stream_identity(epg)!=key:continue
                    other=json.loads(data)
                    for stream in other['streams']:
                        if stream['id'] in seen:continue
                        seen.add(stream['id'])
                        streams.append({**stream,'_source':source,'name':stream.get('name') or other['name']+' / '+source})
                # Reviewed row aliases (guide_aliases.ROW_ALIASES) are the same channel too.
                for other in members[1:]:
                    for stream in other['streams']:
                        if stream['id'] not in seen:seen.add(stream['id']);streams.append({**stream,'_source':other['source'],'name':stream.get('name') or other['name']+' / '+other['source']})
                # Try native streams before spending time opening a browser player.
                streams.sort(key=lambda s:(key=='skysportsaction.uk' and s['_source']!='ntv',
                                           'embed' in s,s['_source']!='ntv'))
        else:
            row=self.db.execute('SELECT source,data FROM live_events WHERE id=?',(key,)).fetchone()
            if not row or row[0] not in self.enabled():raise ValueError('Event is unavailable')
            sid=row[0]; event=json.loads(row[1]);streams=[]
            if sid=='streamfree':
                # Finished or withdrawn events stop resolving; that is "no stream", not a server error.
                try:streams=await self.streamfree(event)
                except (ValueError,KeyError,OSError):streams=[]
            else:
                raw,final=await self.network.read(event['page'])
                soup=BeautifulSoup(raw,'html.parser')
                for node in soup.select('table input[id^=linkk][value], iframe[src]'):
                    url=urljoin(final,node.get('src',node.get('value','')))
                    if url:
                        try:valid_url(url)
                        except ValueError:continue
                        if urlsplit(url).hostname!=urlsplit(final).hostname:
                            streams.append({'id':identity(sid,url),'embed':url})
                streams=streams[:6]
        return sid,streams

    async def options(self, target):
        async with asyncio.timeout(40):
            sid,streams=await self.candidates(target)
        return [{"id":s["id"],"name":s.get("name") or sid+" / stream "+str(i+1),"host":urlsplit(s.get("url",s.get("embed",s.get("site","")))).hostname} for i,s in enumerate(streams)]

    async def streamfree(self, event):
        """Signed HLS from the site's own player page; valid for about eight hours."""
        base,key,category=event['base'],quote(event['key'],safe=''),quote(event['category'],safe='')
        raw,_=await self.network.read(f'{base}/get-stream-key/{key}',BROWSER)
        info=json.loads(raw)
        if info.get('is_external'):
            return [{'id':identity('streamfree',event['key'],'external'),'embed':valid_url(info['external_url']),'name':'Streamfree / external'}]
        path={'origin':'/live/','externalcdn':'/live-externalcdn/'}.get(info.get('server_name'),'/live-cdn/')
        player=f'{base}/embed/{category}/{key}1080p'
        raw,final=await self.network.read(player,{**BROWSER,'referer':f'{base}/player/{category}/{key}'},limit=2_000_000)
        signed=re.search(rb'const _0x = (\{.*?\});',raw)
        if not signed:raise ValueError('Streamfree player changed')
        streams=[]
        for quality,token in sorted(json.loads(signed[1]).items(),key=lambda q:-int(re.sub(r'\D','',q[0]) or 0)):
            query=urlencode({k:token[k] for k in ('_t','_e','_n')})
            streams.append({'id':identity('streamfree',event['key'],quality),'name':'Streamfree / '+quality,
                            'url':valid_url(urljoin(final,f'{path}{key}{quality}/index.m3u8?{query}')),'headers':{**BROWSER,'referer':player}})
        return streams[:4]

    async def daddylive(self, stream):
        """Tokenised HLS from DaddyLive's player host; tokens last two minutes."""
        site,number=stream['site'],int(stream['daddy'])
        player=f'https://dembed.st/premiumtv/daddy.php?id={number}'
        try:
            raw,_=await self.network.read(f'{site}/stream/stream-{number}.php',BROWSER,limit=2_000_000)
            frame=re.search(rb'<iframe[^>]+src="(https://[^"]+premiumtv[^"]+)"',raw)
            if frame:player=valid_url(frame[1].decode())
        except (ValueError,OSError):pass
        raw,_=await self.network.read(player,{**BROWSER,'referer':site+'/'},limit=4_000_000)
        edge=re.search(rb'https://(edge\.[a-z0-9.-]+)',raw)
        if not edge:raise ValueError('DaddyLive player changed')
        origin='https://'+urlsplit(player).hostname
        headers={**BROWSER,'origin':origin,'referer':origin+'/'}
        edge=edge[1].decode()
        async def fresh():
            for attempt in range(2):
                try:
                    raw,_=await self.network.read(f'https://{edge}/api/playlist-token?slug=premium{number}',headers)
                    token=json.loads(raw)['token'];break
                except (ValueError,KeyError,OSError):
                    if attempt:raise
                    await asyncio.sleep(0.5)
            return {'url':valid_url(f'https://{edge}/premium{number}/index.m3u8?'+urlencode({'t':token})),'headers':headers,'unwrap':'png'}
        return await fresh(),fresh

    async def _resolve(self, target, base, excluded=(), preferred=''):
        sid,streams=await self.candidates(target)
        streams=sorted(streams,key=lambda s:s['id']!=preferred)
        errors=[]
        for stream in streams[:12]:
            if stream['id'] in excluded:continue
            try:
                async with asyncio.timeout(25):
                    renew,renew_every=None,240
                    if 'daddy' in stream:
                        media,renew=await self.daddylive(stream);renew_every=90
                    elif stream.get('frame_url'):
                        media=await self.providers.hosted_url(stream['embed'],frame_url=stream['frame_url'])
                    else:
                        media=await self.providers.hosted_url(stream['embed']) if 'embed' in stream else dict(stream)
                    media['live']=True
                    await probe(self.network,media)
                    media.pop('_hls_manifests',None)
                    actual_source=stream.get('_source',sid)
                    if actual_source=='ntv' and 'embed' in stream:
                        async def renew(page=stream['embed']):
                            fresh=await self.providers.hosted_url(page)
                            fresh['live']=True
                            await probe(self.network,fresh)
                            return fresh
                    result=self.relay.create(actual_source,media,base,renew=renew,renew_every=renew_every)
                    self.verified(actual_source,'Playback verified')
                    return {'stream':{**result,'live':True,'stream_id':stream['id']},'errors':errors}
            except asyncio.CancelledError:raise
            except Exception:
                errors.append({'stream_id':stream['id'],'message':'Stream unavailable or unsupported'})
        self.verified(sid,'Last playback attempt unavailable')
        return {'stream':None,'errors':errors,'message':'No playable stream is available. Try another source or retry later.'}


def parse_footybite(raw, base):
    soup=BeautifulSoup(raw,'html.parser');items={}
    for link in soup.select('a[href]'):
        title=link.get_text(' ',strip=True)
        if 'Live Streams' not in title or 'Highlights' in title:continue
        url=urljoin(base,link['href'])
        if urlsplit(url).hostname!=urlsplit(base).hostname:continue
        stamp=link.get('data-timestamp') or link.get('data-time')
        # Unknown start times stay explicitly unknown, never invented as kickoff.
        try:start=int(stamp);start=start//1000 if start>100000000000 else start
        except (TypeError,ValueError):start=0
        name=re.sub(r'(Match Started|Starts in.*?Live Streams|Live Streams|\bLive\b)','',title).strip()
        teams=[node.get_text(' ',strip=True) for node in link.select('.team-name')]
        if teams:name=' v '.join(team for team in teams if team.lower()!='live')
        header=link.find_previous(class_='league-header')
        league=header.get_text(' ',strip=True) if header else ''
        sport={'nba':'basketball','wnba':'basketball','nhl':'hockey','mlb':'baseball','nfl':'american-football',
               'ncaa':'american-football','rugby':'rugby','golf':'golf','boxing':'fight','ufc':'fight','wwe':'fight',
               'f1':'motor-sports','motogp':'motor-sports'}.get(league.lower())
        if sport is None:
            sport='football' if re.search(r'league|liga|ligue|serie|championship|premiership|mls|superlig|feminine',league,re.I) else 'Sport'
        eid=identity('footybite',url)
        items[eid]={'id':eid,'name':name[:300],'sport':sport,'league':league[:100],'start':start,'live':'Match Started' in title,'page':url}
    return list(items.values())


def parse_freestreams(raw, source, base):
    """Import named channel pages, preserving the catalogue's country boundaries."""
    soup=BeautifulSoup(raw,'html.parser');channels={}
    for group in soup.select('.dropdown'):
        label=group.select_one('.dropbtn')
        country=label.get_text(' ',strip=True).upper() if label else ''
        if country not in ('UK','ES','DE','IT'):continue
        for link in group.select('.dropdown-content a[href]'):
            name=link.get_text(' ',strip=True)
            selected=(country=='UK' and (re.fullmatch(r'TNT Sports (?:[1-9]|10)',name) or name.startswith('Sky Sports '))) or name.upper().startswith(('DAZN','ZONA DAZN'))
            if not selected:continue
            page=urljoin(base,link['href'])
            if urlsplit(page).hostname!=urlsplit(base).hostname:continue
            try:valid_url(page)
            except ValueError:continue
            name={'Sky Sports PL':'Sky Sports Premier League'}.get(name,name)
            epg=re.sub(r'[^A-Za-z0-9+]','',name)+'.'+country.lower()
            cid=identity(source,epg)
            channel=channels.setdefault(cid,{'id':cid,'name':name+('' if country=='UK' else ' ('+country+')'),
                'epg_id':epg,'category':'Sports','country':country,
                'language':{'UK':'English','ES':'Spanish','DE':'German','IT':'Italian'}[country],
                'logo':'','streams':[]})
            if len(channel['streams'])<6 and not any(s['embed']==page for s in channel['streams']):
                channel['streams'].append({'id':identity(source,page),'embed':page,'name':'FreeStreamsLive / '+name})
    if not channels:raise ValueError('Sports channel catalogue is empty or changed')
    return list(channels.values())


def parse_stream_choices(raw, base):
    choices=[]
    for link in BeautifulSoup(raw,'html.parser').select('a[href]'):
        if not re.fullmatch(r'Stream\s+\d+',link.get_text(' ',strip=True),re.I):continue
        url=urljoin(base,link['href'])
        if urlsplit(url).hostname!=urlsplit(base).hostname:continue
        try:valid_url(url)
        except ValueError:continue
        if url not in choices:choices.append(url)
    return choices[:4]


def parse_ntv(sky_raw,tnt_raw,source):
    channels={}
    for raw in (sky_raw,tnt_raw):
        feed=json.loads(raw)
        if not feed.get('success') or not isinstance(feed.get('channels'),list):raise ValueError('Invalid NTV catalogue')
        for item in feed['channels'][:100]:
            name=re.sub(r'\s+UK$','',str(item.get('channel_name',''))).strip()
            epg=re.sub(r'[^A-Za-z0-9+]','',name)+'.uk'
            # Reviewed UK identities only; similarly named German feeds are separate.
            if guide_identity(epg) not in UK_GUIDES:continue
            page=item.get('channel_url','')
            try:valid_url(page)
            except (ValueError,TypeError):continue
            cid=identity(source,epg)
            channel=channels.setdefault(cid,{'id':cid,'name':name,'epg_id':epg,'category':'Sports','country':'UK',
                'language':'English','logo':'','streams':[]})
            if len(channel['streams'])<6 and not any(s['embed']==page for s in channel['streams']):
                channel['streams'].append({'id':identity(source,page),'embed':page,'name':'NTV / '+name})
    if not channels:raise ValueError('No supported NTV channel pages')
    return list(channels.values())


def parse_streamfree(raw, source, base, now=None):
    """Fixtures plus the site's hand-made 24/7 streams (no fixture time)."""
    now=now or time.time();feed=json.loads(raw)
    if not isinstance(feed,dict) or not isinstance(feed.get('streams'),dict):raise ValueError('Invalid Streamfree catalogue')
    sports={'soccer':'football','football':'american-football','basketball':'basketball','hockey':'hockey','baseball':'baseball',
            'racing':'motor-sports','tennis':'tennis','cricket':'cricket','combat':'fight'}
    site='{0.scheme}://{0.netloc}'.format(urlsplit(base));items=[]
    for category,entries in feed['streams'].items():
        for item in (entries if isinstance(entries,list) else [])[:500]:
            key=str(item.get('stream_key') or '')
            if not re.fullmatch(r'[\w.-]{1,120}',key):continue
            always=item.get('auto_created') is False
            start=0 if always else int(item.get('match_timestamp') or 0)
            items.append({'id':identity(source,key),'name':str(item.get('name') or key)[:300],'sport':sports.get(category,'Sport'),
                          'league':str(item.get('league') or '')[:100],'start':start,'key':key,'category':str(category)[:40],'base':site,
                          'live':bool(always or start and start-900<=now<=start+4*3600)})
    if not items:raise ValueError('Streamfree catalogue is empty')
    return items


ZLIVE_UK=re.compile(r'^(?:BBC (?:One|Two|Three|Four|News)|ITV|Channel [45]\b|Sky (?:Arts|Atlantic|Cinema|Comedy|Crime|Documentaries|Kids|Max|Nature|News|One|Sci-Fi|Showcase|Witness)|Sky Sports\b|TNT Sports? \d)',re.I)


def parse_zlive(raw, source, base):
    """UK channels only; the catalogue rarely labels regions, so match reviewed names."""
    channels={}
    for item in json.loads(raw)[:2000]:
        name=re.sub(r'\s+(?:FHD|UHD|4K|HD)$','',str(item.get('name',''))).strip()
        uk=item.get('flag')=='gb' or item.get('region')=='UK' or ZLIVE_UK.match(name)
        if not uk or item.get('flag') not in ('gb','',None) or 'broken' in name.lower() or not re.fullmatch(r'[\w-]{1,80}',str(item.get('id',''))):continue
        epg=re.sub(r'[^A-Za-z0-9+]','',re.sub(r'\s+UK$','',name))+'.uk';cid=identity(source,epg)
        sport=str(item.get('sport') or '')
        channel=channels.setdefault(cid,{'id':cid,'name':name,'epg_id':epg,'country':'UK','language':'English','logo':'','streams':[],
            'category':'Kids' if sport=='Kids' else 'News' if 'News' in name and 'Sports' not in name else 'Sports' if sport or 'Sport' in name else 'Entertainment'})
        page='https://zlive.st/watch/'+item['id']
        if len(channel['streams'])<6 and not any(s['embed']==page for s in channel['streams']):
            channel['streams'].append({'id':identity(source,page),'embed':page,'name':'zlive / '+name})
    if not channels:raise ValueError('No UK zlive channels')
    return list(channels.values())


DADDY_UK=re.compile(r'\bUK\b|^(?:BBC News Channel|Sky Sports(?:\+| Main Event| Cricket| Premier League))',re.I)


def parse_daddylive(raw, source, base):
    """DaddyLive's UK channels; streams are resolved server-side by channel number."""
    soup=BeautifulSoup(raw,'html.parser');channels={}
    site='{0.scheme}://{0.netloc}'.format(urlsplit(base))
    for card in soup.select('a.card[href*="watch.php?id="]'):
        number=re.search(r'id=(\d+)',card['href']);title=card.select_one('.card__title')
        if not number or not title:continue
        name=title.get_text(' ',strip=True)
        if not DADDY_UK.search(name):continue
        name=re.sub(r'\s+(?:UK|HD)\b','',name).strip()
        name=re.sub(r'^ITV (\d)$',r'ITV\1',re.sub(r'^Sky sports',r'Sky Sports',name))
        name={'BBC News Channel':'BBC News','Sky NEWS':'Sky News','Sky MAX':'Sky Max','Sky Sports+ Plus':'Sky Sports+',
              'Sky Sports MIX':'Sky Sports Mix','Racing Tv':'Racing TV'}.get(name,name)
        epg=re.sub(r'[^A-Za-z0-9+]','',name)+'.uk';cid=identity(source,epg)
        category='Sports' if re.search(r'Sport|TNT|DAZN|Viaplay|LaLiga|Racing|MUTV',name) else 'Movies' if re.search(r'Cinema|Film4',name) else 'News' if 'News' in name else 'Entertainment'
        channel=channels.setdefault(cid,{'id':cid,'name':name,'epg_id':epg,'category':category,'country':'UK','language':'English','logo':'','streams':[]})
        if len(channel['streams'])<3:
            channel['streams'].append({'id':identity(source,number[1]),'daddy':int(number[1]),'site':site,'name':'DaddyLive / '+name})
    if not channels:raise ValueError('No UK DaddyLive channels')
    return list(channels.values())


def parse_mjh(raw, source, base, region='gb', country='UK', language='English'):
    """i.mjh.nz channel data (Samsung TV Plus, Pluto TV). DRM channels are skipped."""
    data=json.loads(gzip.decompress(raw) if raw[:2]==b'\x1f\x8b' else raw)
    slug=str(data.get('slug',''))
    if '{id}' not in slug:raise ValueError('Unsupported i.mjh.nz channel data')
    channels=[]
    for key,item in ((data.get('regions') or {}).get(region,{}).get('channels') or {}).items():
        if item.get('license_url'):continue
        url=valid_url('https://jmp2.uk/'+slug.format(id=quote(str(key),safe='')))
        channels.append({'id':identity(source,str(key)),'name':str(item.get('name') or key)[:200],'epg_id':str(key)[:200],
                         'category':str(item.get('group') or 'General')[:100],'country':country,'language':language,
                         'logo':str(item.get('logo') or ''),'streams':[{'id':identity(source,url),'url':url,'headers':{}}]})
    if not channels:raise ValueError('No channels for this region')
    return channels
