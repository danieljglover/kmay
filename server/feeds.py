"""Source-specific directory parsers. Published manifests remain unmodified internally."""
import hashlib
import audio
import json
import re
from urllib.parse import urljoin, urlsplit
from bs4 import BeautifulSoup
from network import valid_url
from providers import adapter_for

COMMUNITY = 'https://stremio-addons.net/api/manifest.json'
ELFHOSTED = 'https://stremio-addons-guide.elfhosted.com/'
FMHY_BACKUP = 'https://raw.githubusercontent.com/wiki/fmhy/FMHY/Streaming.md'
IGNORE = {'reddit.com','www.reddit.com','github.com','discord.com','discord.gg','youtube.com','www.youtube.com'}


def addon_id(url):
    return 'addon-' + hashlib.sha256(url.encode()).hexdigest()[:16]


def candidate(url, name, source, manifest=None):
    url = valid_url(url)
    p = urlsplit(url)
    return {'id':addon_id(manifest) if manifest else p.hostname,'name':str(name)[:160],
            'url':f'{p.scheme}://{p.netloc}','manifest':manifest,'adapter':adapter_for(url),'origin':source}


def parse_links(html, source):
    soup = BeautifulSoup(html, 'html.parser')
    root = soup.select_one('.wiki-page-content, .md, main, article') or soup
    links = {}
    for a in root.select('a[href]'):
        url = urljoin(source, a['href'].replace('stremio://','https://',1))
        try:
            valid_url(url)
            p = urlsplit(url)
            if p.hostname == urlsplit(source).hostname or p.hostname in IGNORE:continue
            name = a.get_text(' ',strip=True)
            if not name:continue
            item = candidate(url,name,source,url if p.path.endswith('/manifest.json') else None)
            heading = a.find_previous('h2')
            if heading:item['section'] = heading.get_text(' ',strip=True)[:120]
            links[item['id']] = item
        except (ValueError,TypeError):continue
    return list(links.values())


def parse_markdown(raw, source):
    links = {}
    for name,url in re.findall(r'\[([^\]]+)\]\((https?://[^\s)]+)\)',raw.decode('utf-8-sig')):
        try:
            if urlsplit(url).hostname in IGNORE:continue
            item=candidate(url,name,source,url if urlsplit(url).path.endswith('/manifest.json') else None)
            links[item['id']]=item
        except ValueError:continue
    return list(links.values())


def parse_catalog(raw, source):
    data=json.loads(raw)
    if not isinstance(data,dict) or not isinstance(data.get('addons'),list):raise ValueError('Invalid add-on catalog')
    items={}
    for entry in data['addons'][:5000]:
        if not isinstance(entry,dict):continue
        manifest=entry.get('manifest',{})
        if not isinstance(manifest,dict):continue
        url=entry.get('transportUrl','')
        try:
            if not urlsplit(url).path.endswith('/manifest.json'):continue
            item=candidate(url,manifest.get('name','Unnamed add-on'),source,url)
            item['description']=str(manifest.get('description',''))[:4000]
            item['eligibility_hint']=eligibility(manifest)[0]
            item['language_priority']=0 if eligibility(manifest)[1]=='Playback verification pending' else 1
            items[item['id']]=item
        except (ValueError,TypeError):continue
    return list(items.values())


def stream_types(manifest):
    result={}
    for resource in manifest.get('resources',[]):
        if resource=='stream':resource={'name':'stream','types':manifest.get('types',[]),'idPrefixes':manifest.get('idPrefixes',[])}
        if not isinstance(resource,dict) or resource.get('name')!='stream':continue
        prefixes=resource.get('idPrefixes',manifest.get('idPrefixes',[]))
        if prefixes and not any('tt0137523'.startswith(p) or p.startswith('tt') for p in prefixes if isinstance(p,str)):continue
        for kind in resource.get('types',manifest.get('types',[])):
            if kind in ('movie','series'):result[kind]=prefixes
    return result


def eligibility(manifest):
    if not isinstance(manifest,dict) or not manifest.get('id') or not manifest.get('name'):return 'invalid_manifest','Missing add-on identity'
    if manifest.get('behaviorHints',{}).get('configurationRequired'):return 'configuration_required','Configure this add-on manually'
    text=' '.join(str(manifest.get(k,'')) for k in ('name','description','languages','language')).lower()
    if re.search(r'porn|hentai|\b(nsfw|xxx|adult)\b',text):return 'out_of_scope','Adult catalog'
    if not stream_types(manifest):return 'incompatible','No movie/series stream resource for IMDb identifiers'
    language = audio.declared(manifest)
    description = audio.SUBTITLES.sub(' ',text)
    if language is False or (language is None and not audio.ENGLISH_WORD.search(description)
                             and audio.FOREIGN_NAME.search(description)):
        return 'language_pending','Declared audio does not include English'
    if language is None and not audio.ENGLISH_WORD.search(description):
        return 'queued','Language unspecified. Check audio metadata first'
    return 'queued','Playback verification pending'


# Listed streaming websites checked from the proxy that cannot be adapters (October 2026).
SITE_STATUS={**{host:('unavailable','Blocked in the UK (HTTP 451)') for host in
                ('popcornmovies.ac','flixer.gd','aether.bar','nepu.io','bstsrs.in')},
             'bingebox.to':('unavailable','Refuses this server (HTTP 403)'),
             'overlook.cx':('unavailable','Video segments are blocked by Cloudflare for this server'),
             'primewire.nexus':('incompatible','Mirror list; its player links file hosts behind a browser challenge'),
             'ww.yesmovies.ag':('incompatible','Search-only website without film/series identifiers')}


def site_status(url):
    return SITE_STATUS.get(urlsplit(url).hostname or '')


def section_status(section):
    """Directory sections that can never be a streaming adapter."""
    value=(section or '').lower()
    if 'documentar' in value:return 'incompatible','Separate documentary catalogue, not matched to film/series identifiers'
    if 'torrent' in value or 'p2p' in value:return 'incompatible','Torrent site; playback needs a paid debrid service'
    if 'download' in value or 'ddl' in value:return 'incompatible','Download site, not a streaming player'
    if 'tracking' in value or 'media server' in value:return 'out_of_scope','Tracking or media-server software'
    return None


def public_candidate(item):
    # Configured manifest paths may contain credentials; expose only safe metadata.
    return {k:v for k,v in item.items() if k not in ('manifest','description')}
