import asyncio
import html
import json
import re
from urllib.parse import urlsplit, quote
from playwright.async_api import async_playwright
from network import valid_url
import labels

# Hosted players. Templates take {tmdb}, {imdb}, {season} and {episode}; a missing "tv"
# template means films only. "click" lists selectors that start playback, "frame" loads
# players that only work embedded, "desktop" sends a desktop Chrome user agent (others,
# such as VidLink, need the default one), and "hosts" maps directory listings to the adapter.
HOSTED = {
    'rive': {'name': 'Rive', 'domain': 'www.rivestream.app', 'hosts': ['rivestream.app'],
             'movie': 'https://www.rivestream.app/embed?type=movie&id={tmdb}',
             'tv': 'https://www.rivestream.app/embed?type=tv&id={tmdb}&season={season}&episode={episode}'},
    'vidlink': {'name': 'VidLink', 'domain': 'vidlink.pro',
                'movie': 'https://vidlink.pro/movie/{tmdb}?autoplay=true',
                'tv': 'https://vidlink.pro/tv/{tmdb}/{season}/{episode}?autoplay=true'},
    'vidfast': {'name': 'VidFast', 'domain': 'vidfast.vc', 'hosts': ['vidfast.pro'],
                'movie': 'https://vidfast.vc/movie/{tmdb}?autoplay=true',
                'tv': 'https://vidfast.vc/tv/{tmdb}/{season}/{episode}?autoplay=true'},
    'movy': {'name': 'Movy', 'domain': 'www.movy.sx', 'hosts': ['movy.sx', 'www.movy.bz', 'movy.bz'],
             'movie': 'https://www.movy.sx/movie/{tmdb}?play=true',
             'tv': 'https://www.movy.sx/tv/{tmdb}/{season}/{episode}?play=true'},
    # /movie/{id} plays a trailer; the /watch routes play the title.
    'bingr': {'name': 'Bingr', 'domain': 'bingr.one',
              'movie': 'https://bingr.one/watch/movie/{tmdb}',
              'tv': 'https://bingr.one/watch/tv/{tmdb}/{season}/{episode}'},
    # ShuttleTV's own pages intermittently fail to render; its player is CineSrc.
    'cinesrc': {'name': 'ShuttleTV (CineSrc)', 'domain': 'cinesrc.st', 'hosts': ['shuttletv.su'],
                'movie': 'https://cinesrc.st/embed/movie/{tmdb}',
                'tv': 'https://cinesrc.st/embed/tv/{tmdb}?s={season}&e={episode}'},
    'meowtv': {'name': 'MeowTV', 'domain': 'meowtv.ru',
               'movie': 'https://meowtv.ru/play/movie/{tmdb}',
               'tv': 'https://meowtv.ru/play/tv/{tmdb}/{season}/{episode}'},
    # NoirX's episode backend was failing in October 2026; daily checks re-enable it.
    'noirx': {'name': 'NoirX', 'domain': 'noirx.me',
              'movie': 'https://noirx.me/watch/movie/{tmdb}',
              'tv': 'https://noirx.me/watch/tv/{tmdb}?season={season}&episode={episode}'},
    'dulo': {'name': 'Dulo', 'domain': 'dulo.mov', 'movie': 'https://dulo.mov/watch/movie/{tmdb}'},
    # PressPlayZ embeds moviesapi.to, which embeds Vidspark. Its episodes were found
    # truncated, so it is used for films only.
    'vidspark': {'name': 'PressPlayZ (Vidspark)', 'domain': 'cdn.vidspark.to', 'frame': True, 'desktop': True,
                 'hosts': ['pressplayz.to', 'pressplayz.top', 'moviesapi.to'],
                 'movie': 'https://cdn.vidspark.to/movie/{tmdb}'},
    'vixsrc': {'name': 'VixSrc', 'domain': 'vixsrc.to',
               'movie': 'https://vixsrc.to/movie/{tmdb}', 'tv': 'https://vixsrc.to/tv/{tmdb}/{season}/{episode}'},
    'vidsrcsu': {'name': 'VidSrc.su', 'domain': 'vidsrc.su', 'desktop': True,
                 'movie': 'https://vidsrc.su/movie/{tmdb}', 'tv': 'https://vidsrc.su/tv/{tmdb}/{season}/{episode}'},
    'vidrock': {'name': 'Vidrock', 'domain': 'vidrock.net',
                'movie': 'https://vidrock.net/movie/{tmdb}', 'tv': 'https://vidrock.net/tv/{tmdb}/{season}/{episode}'},
    'vidsrcto': {'name': 'VidSrc.to', 'domain': 'vidsrc.to', 'hosts': ['vidsrc.sh', 'vidsrc.me'],
                 'movie': 'https://vidsrc.to/embed/movie/{tmdb}', 'tv': 'https://vidsrc.to/embed/tv/{tmdb}/{season}/{episode}'},
    '2embed': {'name': '2Embed', 'domain': 'www.2embed.cc', 'frame': True, 'desktop': True, 'hosts': ['2embed.cc'],
               'movie': 'https://www.2embed.cc/embed/{tmdb}', 'tv': 'https://www.2embed.cc/embedtv/{tmdb}&s={season}&e={episode}'},
    # Overlook's fallback player; its backend was failing in October 2026.
    'videasy': {'name': 'Videasy', 'domain': 'player.videasy.to', 'frame': True, 'hosts': ['player.videasy.net'],
                'movie': 'https://player.videasy.to/movie/{tmdb}', 'tv': 'https://player.videasy.to/tv/{tmdb}/{season}/{episode}'},
}
# Desktop Chrome, for players that refuse headless Chromium's default user agent.
DESKTOP = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'
OPEN_FILM = 'https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8'
PLAY = '[aria-label="Play"], .vjs-big-play-button, [data-plyr="play"]'
# Trailers and video adverts, never the programme.
NOT_PROGRAMME = re.compile(r'(?:^|\.)(?:media-imdb\.com|googlevideo\.com|youtube\.com|ytimg\.com|vimeocdn\.com)$')
# Anti-automation scripts that blank the player page (Rive, Overlook).
BLOCKED_SCRIPTS = re.compile(r'disable-devtool', re.I)


def kinds(provider):
    return [kind for kind, key in (('movie', 'movie'), ('series', 'tv')) if HOSTED[provider].get(key)]


def adapter_for(url):
    host = urlsplit(url).hostname or ''
    for key, value in HOSTED.items():
        if host in (value['domain'], *value.get('hosts', [])):
            return key
    return None


def embed_url(provider, title):
    tmdb = str(title.get('tmdb_id') or '')
    if not re.fullmatch(r'\d+', tmdb):
        raise ValueError('This hosted provider needs a TMDB identifier')
    kind = 'tv' if title['type'] == 'series' else 'movie'
    season, episode = title.get('season'), title.get('episode')
    if kind == 'tv' and (season is None or not episode):
        raise ValueError('Episode information missing')
    template = HOSTED[provider].get(kind)
    if not template:
        raise ValueError('This hosted provider has no series')
    imdb = str(title.get('id', '')).split(':')[0]
    if '{imdb}' in template and not re.fullmatch(r'tt\d+', imdb):
        raise ValueError('This hosted provider needs an IMDb identifier')
    return template.format(tmdb=tmdb, imdb=imdb, season=season, episode=episode)


class Providers:
    def __init__(self, network, addons):
        self.network, self.addons = network, addons
        self.browser_lock = asyncio.Lock()
        # Separate contexts share one browser; a few players can load at once.
        self.pages = asyncio.Semaphore(4)
        self.playwright = self.browser = None

    async def close(self):
        if self.browser:
            await self.browser.close()
        if self.playwright:
            await self.playwright.stop()

    async def hosted(self, provider, title):
        recipe = HOSTED[provider]
        return await self.capture(embed_url(provider, title), clicks=recipe.get('click', ()), limit=4,
                                  frame=recipe.get('frame', False), desktop=recipe.get('desktop', False))

    async def hosted_url(self, target, frame_url=None):
        return (await self.capture(target, frame_url))[0]

    async def capture(self, target, frame_url=None, clicks=(), limit=1, frame=False, desktop=False):
        """Load a player headlessly; return up to `limit` media requests, manifests first."""
        valid_url(target)
        if frame_url:valid_url(frame_url)
        async with self.pages:
            async with self.browser_lock:
                if not self.browser or not self.browser.is_connected():
                    self.playwright = await async_playwright().start()
                    self.browser = await self.playwright.chromium.launch(args=['--disable-dev-shm-usage'])
                context = await self.browser.new_context(service_workers='block', accept_downloads=False, locale='en-GB',
                                                         **({'user_agent': DESKTOP} if desktop else {}))
            found, first = [], asyncio.Event()
            page = home = None
            async def route(request_route):
                request = request_route.request
                try:
                    valid_url(request.url)
                    if BLOCKED_SCRIPTS.search(request.url):
                        raise ValueError('Anti-automation script')
                    # Resolve each browser request through the same public-IP guard.
                    import socket
                    from network import public_ip
                    host = urlsplit(request.url).hostname
                    addresses = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
                    for address in addresses: public_ip(address[4][0])
                    # Adverts replace the player page once it has loaded.
                    if home and page and request.frame == page.main_frame and request.is_navigation_request() and host != home:
                        raise ValueError('Navigation away from the player')
                except (ValueError, OSError):
                    await request_route.abort()
                    return
                await request_route.continue_()
            await context.route('**/*', route)
            page = await context.new_page()
            # Pop-unders open extra tabs; the player never needs them.
            context.on('page', lambda extra: asyncio.ensure_future(extra.close()))
            capture_enabled = not frame_url
            async def on_response(response):
                if not capture_enabled or len(found) >= limit:return
                parts = urlsplit(response.url)
                path = parts.path.lower()
                content_type = response.headers.get('content-type', '').lower()
                if response.status in (200, 206) and (path.endswith(('.m3u8', '.mpd', '.mp4')) or 'mpegurl' in content_type or 'dash+xml' in content_type):
                    if NOT_PROGRAMME.search(parts.hostname or '') or any(f['url'] == response.url for f in found):
                        return
                    # Decoy "videos" that are really web pages (Vidrock's demo-video.mp4).
                    if path.endswith('.mp4') and ('text/html' in content_type or 'json' in content_type):
                        return
                    headers = await response.request.all_headers()
                    keep = {k:v for k,v in headers.items() if k.lower() in ('referer','origin','user-agent','cookie','authorization')}
                    if len(found) < limit:
                        found.append({'url': response.url, 'headers': keep, 'mime': content_type.split(';')[0]})
                        first.set()
            page.on('response', on_response)
            try:
                async with asyncio.timeout(45):
                    try:
                        if frame:
                            # Players that refuse to load as a page work inside a frame.
                            await page.set_content('<html><body style="margin:0"><iframe src="'+html.escape(target)+'" width="1280" height="720" '
                                                   'frameborder="0" allow="autoplay; fullscreen; encrypted-media" allowfullscreen></iframe></body></html>',
                                                   wait_until='domcontentloaded', timeout=25000)
                        else:
                            await page.goto(target, wait_until='domcontentloaded', timeout=25000)
                    except Exception:
                        if not first.is_set():
                            await page.wait_for_timeout(1000)
                    home = urlsplit(page.url).hostname or 'about:blank'
                    if frame_url:
                        capture_enabled = True
                        await page.locator('iframe').first.evaluate('(node,url)=>{node.src=url}',frame_url,timeout=5000)
                    clicked = set()
                    for _ in range(8):
                        if first.is_set():
                            break
                        body=(await page.locator('body').inner_text()).lower()
                        if 'sorry, you have been blocked' in body or 'verify you are human' in body:
                            raise ValueError('Provider requires a browser challenge or blocks this server')
                        if "couldn't find this content" in body:
                            raise ValueError('No stream for this title')
                        for frame in page.frames:
                            try:
                                for selector in clicks:
                                    button = frame.locator(selector).first
                                    if selector not in clicked and await button.count():
                                        await button.click(timeout=1500)
                                        clicked.add(selector)
                                await frame.evaluate("document.querySelectorAll('video').forEach(v=>{v.muted=true;v.play().catch(()=>{})})")
                                button = frame.locator(PLAY).first
                                if await button.count():
                                    await button.click(timeout=1000)
                            except Exception:
                                pass
                        await page.wait_for_timeout(1500)
                    await first.wait()
                    if limit > 1:
                        # Pre-roll adverts often load before the programme.
                        await page.wait_for_timeout(2500)
                    return sorted(found, key=lambda f: urlsplit(f['url']).path.lower().endswith('.mp4'))
            finally:
                await context.close()

    async def resolve(self, provider, title):
        if provider == 'open-film':
            if title['id'] not in ('bbb','open:bbb'):
                return []
            return [{'url': OPEN_FILM, 'headers': {}, 'mime': 'application/vnd.apple.mpegurl'}]
        if provider in HOSTED:
            streams = [s for s in await self.hosted(provider, title) if not labels.foreign(s)]
            # Hosted URLs are built from the requested season and episode.
            return [{**stream, 'episode': 'match'} for stream in streams] if title['type'] == 'series' else streams
        addon = next(a for a in self.addons if a['id'] == provider)
        if addon.get('language_blocked'):
            return []
        capabilities=addon.get('capabilities')
        if capabilities is not None:
            prefixes=capabilities.get(title['type'])
            if prefixes is None or (prefixes and not any(title['id'].startswith(p) for p in prefixes)):return []
        from urllib.parse import urlunsplit
        manifest_url=urlsplit(addon['manifest'])
        base=urlunsplit((manifest_url.scheme,manifest_url.netloc,manifest_url.path.removesuffix('/manifest.json'),'',''))
        def streams_url(video):
            return f'{base}/stream/{title["type"]}/{quote(video, safe="")}.json'+('?' + manifest_url.query if manifest_url.query else '')
        target = labels.episode_of(title) if title['type'] == 'series' else None
        control = labels.control_id(title['id'], *target) if target else None
        async def repeated():
            # A failed control request must not hide the requested episode's streams.
            if not control:
                return set()
            try:
                async with asyncio.timeout(10):
                    raw, _ = await self.network.read(streams_url(control))
                return {s.get('url') for s in json.loads(raw).get('streams', []) if isinstance(s, dict)}
            except Exception:
                return set()
        repeats = asyncio.create_task(repeated())
        try:
            raw, _ = await self.network.read(streams_url(title['id']))
            streams = [s for s in json.loads(raw).get('streams', [])
                       if isinstance(s, dict) and str(s.get('url', '')).startswith(('http://','https://'))
                       and not labels.foreign(s) and not labels.placeholder(s)]
            shared = await repeats if streams else set()
        finally:
            repeats.cancel()
        result = []
        for stream in streams:
            if stream['url'] in shared:
                continue
            hints = stream.get('behaviorHints', {}).get('proxyHeaders', {}).get('request', {})
            item = {'url':valid_url(stream['url']), 'headers': {k:v for k,v in hints.items() if k.lower() in ('referer','origin','user-agent','cookie','authorization')},
                    'subtitles': stream.get('subtitles', []), 'name': stream.get('name', addon['name'])}
            if target:
                item['episode'] = labels.episode_match(stream, *target)
                if item['episode'] == 'mismatch':
                    continue
            item['_claimed_height'] = labels.label_height(stream)
            result.append(item)
        # Confirmed episodes are tested first; the comparison only samples a few per provider.
        result.sort(key=lambda s: (s.get('episode') == 'unknown', -(s['_claimed_height'] or 0)))
        return result[:12]
