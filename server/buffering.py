"""Buffer test for the comparison's top streams: download video the way the player will and compare it with real time.

The comparison's speed samples come from segments its own checks fetched moments before, which a CDN may then serve
from cache. A host can look fast there and still deliver uncached segments slower than they play, so the player
keeps stopping to buffer. So this test reads untouched segments from two places: where playback starts, and a
point later in the video that nobody is likely to have fetched recently (a retry after buffering re-reads the start).
"""
import asyncio
import time
from verification import scoped_headers

PASS = 1.5        # video must arrive at least 1.5x faster than it plays
WINDOW = 24       # seconds of video to fetch in all, split between the two places
SEGMENTS = 3      # per place
SKIP_BYTES = 8_000_000   # a progressive file's first bytes were sampled already


async def buffer_test(network, stream, start=0, limit=8, report=None):
    """Seconds of video delivered per second of download ("realtime", the slower of the two places), or None for a
    format it can't test (DASH). `report` gets the seconds of video fetched so far, for the app's progress meter."""
    report = {} if report is None else report
    report['seconds'] = 0
    if stream.get('_timeline'):
        return await segmented(network, stream, start, limit, report)
    if stream.get('mime'):
        return None
    return await progressive(network, stream, start, limit, report)


def later(start, length):
    """A point well past the start, where a retry after buffering won't have warmed the cache; None if too short."""
    point = start+max(120, (length-start)*.4)
    return point if length and point < length-30 else None


async def measure(places, limit, report, fetch):
    """Run `fetch` at each place within the shared limit; the slower place decides."""
    began, verdicts = time.monotonic(), []
    for index, (where, target) in enumerate(places):
        share = (limit-(time.monotonic()-began))/(len(places)-index)
        started, progress, reason = time.monotonic(), {'media': 0.0}, ''
        try:
            async with asyncio.timeout(max(.1, share)):
                await fetch(target, progress, report)
        except TimeoutError:
            pass
        except ValueError as exc:
            reason = f'{exc}{where}'
        wall = time.monotonic()-started
        realtime = round(progress['media']/max(wall, .05), 2)
        if not reason and realtime < PASS:
            reason = f'Video arrives at {realtime:.1f}× playing speed{where}'
        verdicts.append({'passed': not reason, 'realtime': realtime, 'reason': reason})
        if reason:
            break
    worst = min(verdicts, key=lambda v: (v['passed'], v['realtime']))
    return {**worst, 'seconds': report['seconds'], 'wall': round(time.monotonic()-began, 1)}


async def read(response, progress, cap):
    """Read a body, counting bytes as they arrive so a timeout still knows how far it got."""
    while progress['bytes'] < cap:
        data = await response.content.read(65536)
        if not data:
            break
        progress['bytes'] += len(data)


async def segmented(network, stream, start, limit, report):
    timeline, warm = stream['_timeline'], set(stream.get('_warm', ()))
    length = sum(seconds for _, seconds in timeline)

    def segments(at):
        elapsed, first = 0.0, len(timeline)
        for index, (_, seconds) in enumerate(timeline):
            if elapsed+seconds > at:
                first = index
                break
            elapsed += seconds
        return [(url, seconds) for url, seconds in timeline[first:] if url not in warm][:SEGMENTS]

    async def fetch(window, progress, report):
        current = {'bytes': 0, 'total': 0, 'seconds': 0}
        try:
            for url, seconds in window:
                current.update(bytes=0, total=0, seconds=seconds)
                response = await network.open(url, scoped_headers(stream.get('headers', {}), stream['url'], url))
                try:
                    if response.status not in (200, 206):
                        raise ValueError(f'Segment unavailable (HTTP {response.status})')
                    length = response.headers.get('Content-Length', '')
                    current['total'] = int(length) if length.isdigit() else 0
                    await read(response, current, 60_000_000)
                finally:
                    response.close()
                progress['media'] += seconds
                report['seconds'] = round(report['seconds']+seconds, 1)
        except asyncio.CancelledError:
            # Out of time mid-segment: credit the part that arrived.
            if current['total']:
                progress['media'] += current['seconds']*min(1, current['bytes']/current['total'])
            raise

    places = [('', segments(start))]
    point = later(start, length)
    if point is not None:
        places.append((' later in the video', segments(point)))
    places = [(where, window) for where, window in places if window]
    if not places:
        return None
    return await measure(places, limit, report, fetch)


async def progressive(network, stream, start, limit, report):
    size, duration = stream.get('_size'), stream.get('_duration')
    # Bitrate from the file's size and length; without them, a typical rate for its picture size.
    bitrate = size*8/duration if size and duration else (20_000_000 if (stream.get('height') or 0) >= 2000 else 8_000_000)
    wanted = int(bitrate/8*WINDOW/2)

    def offset(at):
        value = int(size*min(at/duration, .95)) if size and duration and at else 0
        return max(value, SKIP_BYTES) if not size or size > 2*SKIP_BYTES else value

    async def fetch(at, progress, report):
        url, current = stream['url'], {'bytes': 0}
        try:
            response = await network.open(url, {**scoped_headers(stream.get('headers', {}), url, url), 'Range': f'bytes={offset(at)}-'})
            try:
                if response.status not in (200, 206):
                    raise ValueError(f'Video unavailable (HTTP {response.status})')
                await read(response, current, wanted)
            finally:
                response.close()
        finally:
            progress['media'] = current['bytes']*8/bitrate
            report['seconds'] = round(report['seconds']+progress['media'], 1)

    places = [('', start)]
    point = later(start, duration) if size and duration else None
    if point is not None:
        places.append((' later in the video', point))
    return await measure(places, limit, report, fetch)
