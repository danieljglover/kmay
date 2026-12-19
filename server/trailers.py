"""Trailers for the app's billboard: IMDb's own trailer videos, 1080p first and never below 720p.
A pick is only offered once a sample shows a real picture of that size and an audio track."""
import asyncio
import json
import re
import time
from collections import OrderedDict
from urllib.parse import urlsplit, parse_qs
from fastapi import HTTPException
from fastapi.responses import Response, StreamingResponse
import resolution
from verification import looks_like_media

GRAPHQL = 'https://graphql.imdb.com/'
QUERY = ('query($id:ID!){title(id:$id){primaryVideos(first:20){edges{node{id name{value} contentType{displayName{value}} '
         'runtime{value} playbackURLs{videoDefinition videoMimeType url}}}}}}')
# IMDb's web client name; the API refuses anonymous requests without one.
HEADERS = {'Content-Type': 'application/json', 'User-Agent': 'Mozilla/5.0', 'x-imdb-client-name': 'imdb-web-next-localized'}
QUALITIES = {'DEF_1080p': '1080p', 'DEF_720p': '720p'}
LANGUAGES = (r'german|french|spanish|italian|japanese|korean|portuguese|brazilian|hindi|tamil|telugu|russian|polish|turkish|'
             r'chinese|mandarin|cantonese|thai|arabic|dutch|swedish|danish|norwegian|finnish|latino|castellano')
# A language named in brackets or as "French trailer"; a title such as "The French Dispatch" is not a marker.
FOREIGN = re.compile(rf'\([^)]*\b(?:{LANGUAGES})\b[^)]*\)|\b(?:{LANGUAGES})\s+(?:trailer|teaser|version|dub)|\bdubbed\b', re.I)
LESSER = re.compile(r'\bcharacters?\b|\btv spot\b|\brecap\b|\bfeaturette\b|\bbehind\b|\bteaser\b|'
                    r'\((?:australia|canada|india|new zealand|latin america)\)', re.I)
SAMPLE = 524288
FOUND_SECONDS, MISSING_SECONDS, FAILED_SECONDS = 12*3600, 24*3600, 300


def candidates(data):
    """Each trailer file worth trying, best first: English before a named foreign language, 1080p before 720p,
    a main trailer before teasers, spots and regional cuts, then IMDb's own order."""
    edges = ((((data or {}).get('data') or {}).get('title') or {}).get('primaryVideos') or {}).get('edges') or []
    options = []
    for order, edge in enumerate(edges):
        node = (edge or {}).get('node') or {}
        if ((node.get('contentType') or {}).get('displayName') or {}).get('value') != 'Trailer':
            continue
        seconds = (node.get('runtime') or {}).get('value') or 0
        if not re.fullmatch(r'vi\d{1,12}', node.get('id') or '') or not 20 <= seconds <= 300:
            continue
        files = {QUALITIES[p['videoDefinition']]: p['url'] for p in node.get('playbackURLs') or []
                 if p.get('videoMimeType') == 'MP4' and p.get('videoDefinition') in QUALITIES and p.get('url')}
        name = ((node.get('name') or {}).get('value') or '').strip()
        foreign = bool(FOREIGN.search(name)) and 'english' not in name.lower()
        for quality, url in files.items():
            options.append({'id': node['id'], 'name': name, 'seconds': seconds, 'quality': quality, 'url': url,
                            'files': files, 'rank': (foreign, quality != '1080p', bool(LESSER.search(name)), order)})
    return sorted(options, key=lambda o: o['rank'])


def expires(url):
    """When a signed CDN link stops working; links without one are refreshed with the cache."""
    try:
        return int(parse_qs(urlsplit(url).query)['Expires'][0])
    except (KeyError, ValueError, IndexError):
        return time.time() + FOUND_SECONDS


class Trailers:
    def __init__(self, network):
        self.network = network
        self.cache = OrderedDict()
        self.videos = {}
        self.pending = {}
        self.lookups = asyncio.Semaphore(4)
        self.active = 0

    def fresh(self, entry):
        age = time.time() - entry['at']
        if entry.get('failed'):
            return age < FAILED_SECONDS
        if not entry['pick']:
            return age < MISSING_SECONDS
        return age < FOUND_SECONDS and time.time() < entry['expires'] - 3600

    async def find(self, imdb_id, refresh=False):
        """The verified pick for a title, or None. Concurrent requests for one title share a lookup."""
        entry = self.cache.get(imdb_id)
        if entry and not refresh and self.fresh(entry):
            self.cache.move_to_end(imdb_id)
            return entry['pick']
        task = self.pending.get(imdb_id)
        if task is None:
            task = self.pending[imdb_id] = asyncio.create_task(self.lookup(imdb_id))
            task.add_done_callback(lambda _: self.pending.pop(imdb_id, None))
        return await asyncio.shield(task)

    async def lookup(self, imdb_id):
        async with self.lookups:
            try:
                async with asyncio.timeout(20):
                    pick = await self.choose(imdb_id)
                entry = {'at': time.time(), 'pick': pick, 'expires': expires(pick['url']) if pick else 0}
            except Exception:
                # IMDb unreachable: try again soon rather than hide the trailer for a day.
                pick, entry = None, {'at': time.time(), 'pick': None, 'expires': 0, 'failed': True}
        self.cache[imdb_id] = entry
        self.cache.move_to_end(imdb_id)
        if pick:
            self.videos[pick['id']] = imdb_id
        while len(self.cache) > 500:
            key, old = self.cache.popitem(last=False)
            if old['pick'] and self.videos.get(old['pick']['id']) == key:
                self.videos.pop(old['pick']['id'])
        return pick

    async def choose(self, imdb_id):
        async with asyncio.timeout(8):
            raw, _ = await self.network.read(GRAPHQL, HEADERS, limit=2_000_000,
                                             data=json.dumps({'query': QUERY, 'variables': {'id': imdb_id}}))
        for option in candidates(json.loads(raw))[:3]:
            found = await self.sample(option['url'])
            if not found or not found['audio'] or resolution.label(found['width'], found['height']) in ('', 'SD'):
                continue
            quality = resolution.label(found['width'], found['height'])
            # Lower-memory devices may take the 720p encode of the same trailer.
            variants = {q: url for q, url in option['files'].items() if q == option['quality'] or q == '720p'}
            return {'id': option['id'], 'name': option['name'], 'seconds': option['seconds'], 'quality': quality,
                    'width': found['width'], 'height': found['height'], 'audio': True,
                    'url': option['url'], 'variants': variants, 'default': option['quality']}
        return None

    async def sample(self, url):
        """Picture size and audio from the file's first 512 KB; the index of these files comes first."""
        try:
            async with asyncio.timeout(8):
                response = await self.network.open(url, {'Range': f'bytes=0-{SAMPLE-1}'})
                try:
                    if response.status not in (200, 206):
                        return None
                    data = bytearray()
                    async for chunk in response.content.iter_chunked(65536):
                        data.extend(chunk)
                        if len(data) >= SAMPLE:
                            break
                finally:
                    response.close()
        except Exception:
            return None
        if not looks_like_media(bytes(data[:1024])):
            return None
        return await resolution.inspect(bytes(data[:SAMPLE]), timeout=5)

    def public(self, pick):
        if not pick:
            return {'available': False}
        variants = {q: f'/v1/trailers/media/{pick["id"]}/{q}.mp4' for q in pick['variants']}
        return {'available': True, 'id': pick['id'], 'name': pick['name'], 'seconds': pick['seconds'],
                'quality': pick['quality'], 'width': pick['width'], 'height': pick['height'], 'audio': True,
                'mime': 'video/mp4', 'url': variants[pick['default']], 'variants': variants}

    async def target(self, video_id, quality, refresh=False):
        imdb_id = self.videos.get(video_id)
        if not imdb_id:
            raise HTTPException(404, 'Unknown trailer')
        pick = await self.find(imdb_id, refresh)
        if not pick or pick['id'] != video_id or quality not in pick['variants']:
            raise HTTPException(404, 'Trailer no longer available')
        return pick['variants'][quality]

    async def stream(self, video_id, quality, request):
        """Serve a trailer chosen by this proxy, never a URL the client supplies, with byte ranges for seeking."""
        if self.active >= 6:
            raise HTTPException(429, 'Trailer relay busy')
        self.active += 1
        response = None
        handed_off = False
        try:
            headers = {'Range': request.headers['range']} if request.headers.get('range') else {}
            # A signed link that stopped working early: look the title up again once.
            for attempt in range(2):
                url = await self.target(video_id, quality, refresh=attempt > 0)
                async with asyncio.timeout(15):
                    response = await self.network.open(url, headers, request.method)
                if response.status in (200, 206):
                    break
                response.close()
                response = None
            if response is None:
                raise HTTPException(502, 'Upstream trailer unavailable')
            outgoing = {k: v for k, v in response.headers.items()
                        if k.lower() in ('content-type', 'content-length', 'content-range', 'accept-ranges', 'etag', 'last-modified')}
            outgoing['Cache-Control'] = 'no-store'
            if request.method == 'HEAD':
                return Response(status_code=response.status, headers=outgoing)
            prefix = await response.content.read(1024)
            starts = not request.headers.get('range') or re.match(r'bytes=0-', request.headers['range'])
            content_type = response.headers.get('Content-Type', '').lower()
            if not prefix or starts and not looks_like_media(prefix) or 'html' in content_type or 'json' in content_type:
                raise HTTPException(502, 'Upstream returned a document instead of media')
            async def chunks(upstream=response):
                try:
                    yield prefix
                    async for chunk in upstream.content.iter_chunked(65536):
                        yield chunk
                finally:
                    upstream.close()
                    self.active -= 1
            result = StreamingResponse(chunks(), status_code=response.status, headers=outgoing)
            handed_off = True
            return result
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(502, 'Upstream trailer request failed') from None
        finally:
            if not handed_off:
                if response is not None:
                    response.close()
                self.active -= 1
