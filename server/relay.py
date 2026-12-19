import asyncio
from dataclasses import dataclass, field
import re
import secrets
import time
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qsl, urlencode
import xml.etree.ElementTree as ET
from defusedxml.ElementTree import fromstring
from fastapi import HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from network import valid_url
import pngts
import audio
from verification import looks_like_media, ts_offset


@dataclass
class Session:
    provider: str
    origin: str
    headers: dict
    expires: float
    live: bool = False
    touched: dict = field(default_factory=dict)
    resources: dict = field(default_factory=dict)
    reverse: dict = field(default_factory=dict)
    hls_manifests: dict = field(default_factory=dict)
    dash_manifest: tuple | None = None
    live_manifests: dict = field(default_factory=dict)
    stream_url: str = ''
    renew: object = None
    renew_at: float = 0
    renewal: object = None
    renew_every: float = 240
    unwrap: str = ''
    encrypted: bool = False


class Relay:
    def __init__(self, network):
        self.network = network
        self.sessions = {}
        self.requests = self.bytes = 0
        self.active = 0
        self.live_retries = self.invalid_upstream = self.cached_live_manifests = 0
        self.live_renewals = self.live_renewal_failures = 0

    def renew_if_due(self, session):
        if session.live and session.renew and time.monotonic()>=session.renew_at and (session.renewal is None or session.renewal.done()):
            # Start early, keep serving the still-valid token during resolution.
            session.renew_at=time.monotonic()+15
            session.renewal=asyncio.create_task(self.renew_live(session))

    async def renew_live(self, session):
        try:
            async with asyncio.timeout(20):fresh=await session.renew()
            old=urlsplit(session.stream_url);new=urlsplit(valid_url(fresh['url']))
            if old.path!=new.path:raise ValueError('Renewal changed the stream path')
            old_query=dict(parse_qsl(old.query));new_query=dict(parse_qsl(new.query))
            def renewed(url):
                parsed=urlsplit(url)
                if parsed.netloc!=old.netloc:return url
                if not parsed.path.startswith(old.path.rsplit('/',1)[0]+'/'):return url
                # Only replace credentials inherited from this stream's URL.
                query=[(k,new_query[k] if k in new_query and old_query.get(k)==v else v) for k,v in parse_qsl(parsed.query,keep_blank_values=True)]
                return urlunsplit((new.scheme,new.netloc,parsed.path,urlencode(query),parsed.fragment))
            session.resources={rid:(fresh['url'] if url==session.stream_url else renewed(url),directory)
                               for rid,(url,directory) in session.resources.items()}
            session.reverse={key:rid for rid,key in session.resources.items()}
            session.live_manifests.clear()
            session.stream_url=fresh['url'];session.origin=new.netloc;session.headers=fresh.get('headers',{})
            session.renew_at=time.monotonic()+session.renew_every
            self.live_renewals+=1
        except asyncio.CancelledError:raise
        except Exception:
            # Keep the previous URL and retry while its token is still valid.
            session.renew_at=time.monotonic()+15;self.live_renewal_failures+=1

    def release(self, sid):
        session=self.sessions.pop(sid,None)
        if session and session.renewal and not session.renewal.done():session.renewal.cancel()

    async def close(self):
        pending=[s.renewal for s in self.sessions.values() if s.renewal and not s.renewal.done()]
        for sid in list(self.sessions):self.release(sid)
        await asyncio.gather(*pending,return_exceptions=True)

    async def open_checked(self, session, url, headers, method):
        """Never send an HTTP-200 error document to a media decoder."""
        attempts=3 if session.live and method!='HEAD' else 1
        for attempt in range(attempts):
            response=None
            try:
                async with asyncio.timeout(5 if session.live else 30):
                    response=await self.network.open(url,headers,method)
                    self.requests+=1
                    if response.status not in (200,206):
                        # DaddyLive's image CDN refuses the odd segment request; a retry succeeds.
                        if response.status in (502,503,504) or session.unwrap and response.status==403:raise ValueError('Transient upstream failure')
                        raise HTTPException(response.status if response.status in (404,410,416) else 502,'Upstream media unavailable')
                    content_type=response.headers.get('Content-Type','application/octet-stream').split(';')[0].lower()
                    final=str(response.url);path=urlsplit(final).path.lower()
                    if method=='HEAD':return response,b'',None,None,final
                    prefix=await response.content.read(1024)
                    stripped=prefix.lstrip(b'\xef\xbb\xbf \r\n\t')
                    # Real segments are often mislabelled as web pages; trust the bytes first.
                    media=looks_like_media(prefix) or ts_offset(prefix)>=0 or session.encrypted and not stripped.startswith((b'<',b'{'))
                    if not prefix or not media and ('text/html' in content_type or 'json' in content_type or stripped.lower().startswith((b'<html',b'<!doctype'))):
                        self.invalid_upstream+=1
                        raise ValueError('Upstream returned a document instead of media')
                    kind='hls' if 'mpegurl' in content_type or path.endswith('.m3u8') or stripped.startswith(b'#EXTM3U') else 'dash' if 'dash+xml' in content_type or path.endswith('.mpd') else None
                    if kind:
                        raw=bytearray(prefix)
                        async for chunk in response.content.iter_chunked(65536):
                            raw.extend(chunk)
                            if len(raw)>4_000_000:raise ValueError('Manifest too large')
                        raw=bytes(raw)
                        if kind=='hls' and not raw.decode('utf-8-sig').lstrip().startswith('#EXTM3U'):
                            self.invalid_upstream+=1;raise ValueError('Invalid HLS playlist')
                        if kind=='dash' and fromstring(raw).tag.split('}')[-1]!='MPD':
                            self.invalid_upstream+=1;raise ValueError('Invalid DASH manifest')
                        if session.live:
                            session.live_manifests[url]=(time.monotonic(),raw,kind,final)
                            if len(session.live_manifests)>32:
                                oldest=min(session.live_manifests,key=lambda k:session.live_manifests[k][0]);session.live_manifests.pop(oldest)
                        return response,b'',raw,kind,final
                    return response,prefix,None,None,final
            except HTTPException:
                if response is not None:response.close()
                raise
            except asyncio.CancelledError:
                if response is not None:response.close()
                raise
            except Exception:
                if response is not None:response.close()
                if attempt+1<attempts:
                    self.live_retries+=1;await asyncio.sleep(0.25*(attempt+1));continue
                cached=session.live_manifests.get(url)
                if session.live and cached and time.monotonic()-cached[0]<=10:
                    self.cached_live_manifests+=1
                    return None,b'',cached[1],cached[2],cached[3]
                raise HTTPException(502,'Upstream did not return playable media') from None

    def create(self, provider, stream, base, renew=None, renew_every=240):
        if not stream.get('live') and stream.get('_audio_language') != 'en':
            raise ValueError(audio.ENGLISH_REQUIRED)
        self.prune()
        if len(self.sessions) >= 64:
            raise HTTPException(429, 'Too many playback sessions. Try again later.')
        sid = secrets.token_urlsafe(24)
        self.sessions[sid] = Session(provider, urlsplit(stream['url']).netloc, stream.get('headers', {}), time.time() + 21600)
        self.sessions[sid].live = stream.get('live', False)
        self.sessions[sid].stream_url=stream['url']
        self.sessions[sid].renew=renew
        self.sessions[sid].renew_every=renew_every
        self.sessions[sid].renew_at=time.monotonic()+renew_every
        self.sessions[sid].unwrap=stream.get('unwrap','')
        self.sessions[sid].hls_manifests = {} if stream.get('live') else dict(stream.get('_hls_manifests', {}))
        self.sessions[sid].dash_manifest = stream.get('_dash_manifest')
        url = self.register(sid, stream['url'], base)
        subtitles = []
        for subtitle in stream.get('subtitles', [])[:20]:
            try:
                subtitles.append({**subtitle, 'url':self.register(sid, valid_url(subtitle['url']), base)})
            except (ValueError, KeyError):
                continue
        return {'name': stream.get('name', provider), 'provider_id': provider, 'url': url,
                **({'audio_language':'en', 'audio_verification':'speech'} if stream.get('_audio_language') == 'en' else {}),
                'mime': stream.get('mime', ''), 'subtitles': subtitles, **({'session_id':sid} if stream.get('live') else {})}

    def prune(self):
        for sid in list(self.sessions):
            if self.sessions[sid].expires<=time.time():self.release(sid)

    def register(self, sid, url, base, directory=False):
        valid_url(url)
        session = self.sessions[sid]
        key = (url, directory)
        if key not in session.reverse:
            if len(session.resources) >= 50000:
                raise ValueError('Manifest resource limit exceeded')
            rid = secrets.token_urlsafe(12)
            session.resources[rid] = key
            session.reverse[key] = rid
        rid = session.reverse[key]
        session.touched[rid] = time.time()
        if directory:
            name = ''
        else:
            name = urlsplit(url).path.rsplit('/', 1)[-1] or 'media'
            tokens = re.findall(r'\$(?:Number|Time|RepresentationID|Bandwidth)(?:%0\d+d)?\$', url)
            if tokens:
                name = 'segment-' + '-'.join(tokens) + '.m4s'
            name = re.sub(r'[^a-zA-Z0-9._$%-]', '_', name)
        return f'{base}/relay/{sid}/{rid}/{name}'

    def hls(self, raw, url, sid, base):
        if b'METHOD=AES-128' in raw or b'METHOD=SAMPLE-AES' in raw:self.sessions[sid].encrypted = True
        def mapped(value):
            return self.register(sid, urljoin(url, value), base)
        lines = []
        for line in raw.decode('utf-8-sig').splitlines():
            if line.startswith('#'):
                line = re.sub(r'URI="([^"]+)"', lambda m:'URI="' + mapped(m[1]) + '"', line)
            elif line.strip():
                line = mapped(line.strip())
            lines.append(line)
        return '\n'.join(lines).encode()

    def dash(self, raw, url, sid, base):
        root = fromstring(raw)
        namespace = root.tag.partition('}')[0].lstrip('{')
        if namespace:
            ET.register_namespace('', namespace)
        def walk(node, upstream):
            bases = [c for c in node if c.tag.split('}')[-1] == 'BaseURL']
            current = urljoin(upstream, bases[0].text or '') if bases else upstream
            for b in bases:
                resolved = urljoin(upstream, b.text or '')
                b.text = self.register(sid, resolved, base, directory=resolved.endswith('/'))
            for attr in ('media', 'initialization', 'sourceURL', 'index'):
                if attr in node.attrib:
                    node.attrib[attr] = self.register(sid, urljoin(current, node.attrib[attr]), base)
            # External manifest inclusions could bypass the relay. Reject them.
            for key in node.attrib:
                if key.endswith('}href'):
                    raise ValueError('External DASH inclusions unsupported')
            for child in node:
                if child.tag.split('}')[-1] == 'Location':
                    child.text = self.register(sid, urljoin(current, child.text or ''), base)
                elif child.tag.split('}')[-1] != 'BaseURL':
                    walk(child, current)
        walk(root, url)
        return ET.tostring(root, encoding='utf-8', xml_declaration=True)

    def target(self, session, rid, tail):
        if rid not in session.resources:
            raise HTTPException(404, 'Unknown playback resource')
        url, directory = session.resources[rid]
        if directory:
            if not tail or tail.startswith('/') or any(p in ('.', '..') for p in tail.split('/')) or ':' in tail or '\\' in tail:
                raise HTTPException(400, 'Invalid media path')
            return urljoin(url, tail)
        tokens = re.findall(r'\$(?:Number|Time|RepresentationID|Bandwidth)(?:%0\d+d)?\$', url)
        if tokens:
            filename = 'segment-' + '-'.join(tokens) + '.m4s'
            pattern = re.escape(filename)
            for token in tokens:
                pattern = pattern.replace(re.escape(token), r'([A-Za-z0-9_-]+)' if 'RepresentationID' in token else r'(\d+)')
            match = re.fullmatch(pattern, tail)
            if not match:
                raise HTTPException(400, 'Invalid DASH segment')
            for token, value in zip(tokens, match.groups()):
                url = url.replace(token, value)
        return url

    async def serve(self, sid, rid, tail, request: Request):
        session = self.sessions.get(sid)
        if not session or session.expires < time.time():
            raise HTTPException(410, 'Playback session expired. Refresh sources.')
        if rid not in session.resources:
            raise HTTPException(404, 'Unknown playback resource')
        if session.live:
            self.renew_if_due(session)
            session.expires = time.time() + 21600
            session.touched[rid] = time.time()
            if len(session.resources) > 1000:
                for old in list(session.resources):
                    if old != rid and session.touched.get(old, 0) < time.time() - 3600:
                        session.reverse.pop(session.resources.pop(old), None)
                        session.touched.pop(old, None)
        if self.active >= 24:
            raise HTTPException(429, 'Relay busy')
        self.active += 1
        response = None
        handed_off = False
        try:
            url = self.target(session, rid, tail)
            if session.dash_manifest and url == session.stream_url:
                final, raw = session.dash_manifest
                content = self.dash(raw, final, sid, str(request.base_url).rstrip('/'))
                return Response(b'' if request.method == 'HEAD' else content, media_type='application/dash+xml',
                                headers={'Cache-Control':'no-store'})
            if url in session.hls_manifests:
                base = str(request.base_url).rstrip('/')
                content = self.hls(session.hls_manifests[url].encode(),url,sid,base)
                return Response(b'' if request.method == 'HEAD' else content,media_type='application/vnd.apple.mpegurl',headers={'Cache-Control':'no-store'})
            headers = dict(session.headers)
            if urlsplit(url).netloc != session.origin:
                headers = {k:v for k,v in headers.items() if k.lower() not in ('cookie','authorization')}
            # Wrapped segments are decoded whole, so a byte range cannot apply upstream.
            if request.headers.get('range') and not session.unwrap:
                headers['Range'] = request.headers['range']
            response,prefix,raw,kind,final = await self.open_checked(session,url,headers,request.method)
            if kind:
                # Only the pinned manifests above may select VOD audio. A later
                # provider response must not replace a checked file with a new master.
                if not session.live and (kind == 'dash' or url == session.stream_url
                                         or b'#EXT-X-STREAM-INF:' in raw or b'TYPE=AUDIO' in raw):
                    raise HTTPException(502, 'Unverified playback manifest')
                base = str(request.base_url).rstrip('/')
                content = self.hls(raw,final,sid,base) if kind=='hls' else self.dash(raw,final,sid,base)
                return Response(content, media_type='application/vnd.apple.mpegurl' if kind=='hls' else 'application/dash+xml', headers={'Cache-Control':'no-store'})
            segment = not urlsplit(url).path.endswith(('.m3u8', '.mpd'))
            if session.unwrap == 'png' and (request.method == 'HEAD' and segment or prefix.startswith(pngts.SIGNATURE)):
                if request.method == 'HEAD':
                    return Response(status_code=200, media_type='video/mp2t', headers={'Cache-Control':'no-store'})
                body = bytearray(prefix)
                async for chunk in response.content.iter_chunked(65536):
                    body.extend(chunk)
                    if len(body) > 40_000_000:raise ValueError('Wrapped segment too large')
                media = await asyncio.to_thread(pngts.unwrap, bytes(body))
                self.bytes += len(media)
                return Response(media, media_type='video/mp2t', headers={'Cache-Control':'no-store'})
            outgoing = {k:v for k,v in response.headers.items() if k.lower() in ('content-type','content-length','content-range','accept-ranges','etag','last-modified')}
            outgoing['Cache-Control'] = 'no-store'
            # Drop a disguising image header in front of MPEG-TS, and correct the label.
            offset = -1 if looks_like_media(prefix) or request.headers.get('range') else ts_offset(prefix)
            if offset > 0:
                prefix = prefix[offset:]
                outgoing = {k:v for k,v in outgoing.items() if k.lower() not in ('content-length','content-range','etag')}
            label = next((v for k,v in outgoing.items() if k.lower() == 'content-type'), '')
            if not request.headers.get('range') and (offset > 0 or prefix[:1] == b'\x47' and looks_like_media(prefix)) and not label.startswith('video/'):
                outgoing = {k:v for k,v in outgoing.items() if k.lower() != 'content-type'}
                outgoing['Content-Type'] = 'video/mp2t'
            if request.method == 'HEAD':
                return Response(status_code=response.status, headers=outgoing)
            async def chunks():
                try:
                    if prefix:
                        self.bytes+=len(prefix)
                        yield prefix
                    async for chunk in response.content.iter_chunked(65536):
                        self.bytes += len(chunk)
                        yield chunk
                finally:
                    response.close()
                    self.active -= 1
            result = StreamingResponse(chunks(), status_code=response.status, headers=outgoing)
            handed_off = True
            return result
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(502, 'Upstream media request failed') from None
        finally:
            if not handed_off:
                if response is not None:
                    response.close()
                self.active -= 1
