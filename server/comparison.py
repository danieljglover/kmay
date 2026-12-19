"""Short, bounded comparisons. Results describe samples, not sustained bandwidth."""
import asyncio
import secrets
import time

import buffering
import labels
import resolution
from verification import MIN_VOD_SECONDS, looks_like_media, probe, scoped_headers, ts_offset
from discovery import safe_error

# Starting guesses for the ETA; each comparison replaces them with its own timings.
PRIORS = {'resolve': 4, 'validate': 2.5, 'sample': 1.5, 'buffer': 3}
FINISHED = ('ready', 'unavailable', 'timed_out', 'cancelled')


async def measure(network, stream, targets=None):
    if targets is None:
        targets = await probe(network, stream)
    rates, latencies, sample = [], [], None
    # Two small samples, including a later HLS segment when available.
    for url in (targets if len(targets) > 1 else targets * 2):
        async with asyncio.timeout(4):
            start = time.monotonic()
            response = await network.open(url, {**scoped_headers(stream.get('headers', {}), stream['url'], url),
                                                'Range': 'bytes=0-524287'})
            try:
                if response.status not in (200, 206):
                    raise ValueError('Sample unavailable')
                size, first, chunks = 0, None, []
                while size < 524288:
                    data = await response.content.read(min(65536, 524288-size))
                    if not data:
                        break
                    if first is None:
                        first = time.monotonic()-start
                    chunks.append(data)
                    size += len(data)
                data = b''.join(chunks)
                prefix = data[:4096]
                mime = response.headers.get('Content-Type','').lower()
                if not looks_like_media(prefix) and ts_offset(prefix) < 0 and (
                        any(t in mime for t in ('text/', 'json', 'mpegurl', 'dash+xml')) or
                        prefix.lstrip().lower().startswith((b'<html', b'<!doctype', b'#extm3u'))):
                    raise ValueError('Sample was not media')
                if size < 1024:
                    raise ValueError('Sample too small')
                rates.append(size*8/max(time.monotonic()-start, .001)/1_000_000)
                latencies.append(first*1000)
                if sample is None:
                    sample = data
            finally:
                response.close()
    # The slower sample rewards consistency; response delay breaks close ties.
    # The first sample's bytes also give the picture size.
    return {'sample_mbps': round(min(rates), 2), 'response_ms': round(max(latencies)),
            'score': min(rates)/(1+max(latencies)/1000), 'sample': sample}


async def picture(stream, sample):
    """Measured picture size first; DASH segments and encrypted HLS fall back to the manifest.
    A whole file's duration is kept too: the buffer test needs its bitrate."""
    if sample and stream.get('mime') != 'application/dash+xml':
        start = 0 if looks_like_media(sample) else max(0, ts_offset(sample))
        found = await resolution.inspect(sample[start:])
        if found:
            if found['duration'] >= MIN_VOD_SECONDS:
                stream['_duration'] = found['duration']
            return found['width'], found['height']
    return stream.get('width'), stream.get('height')


def buffer_order(result):
    """Streams that kept ahead of playback first, untested ones next, then those that buffered (least slow first)."""
    outcome = result.get('buffer')
    if outcome is None:
        return 1, 0
    return (0, 0) if outcome['passed'] else (2, -outcome.get('realtime', 0))


def settle(row, out_of_time):
    """A source whose passing streams are all below 1080p is not used for autoplay."""
    if row['working']:
        row['state'] = 'ready'
        row.pop('reason', None)
    elif row.get('_low'):
        row['state'], row['reason'] = 'unavailable', 'Only '+resolution.label(*row['_low'])
    else:
        row['state'] = 'timed_out' if out_of_time else 'unavailable'


class Comparisons:
    def __init__(self, network, providers, relay, budget=60, measure_fn=measure, test_budget=20,
                 buffer_fn=buffering.buffer_test, buffer_budget=20, buffer_limit=8):
        self.network, self.providers, self.relay = network, providers, relay
        self.budget, self.measure = budget, measure_fn
        self.test_budget = test_budget
        self.buffer_fn, self.buffer_budget, self.buffer_limit = buffer_fn, buffer_budget, buffer_limit
        self.jobs = {}

    def start(self, title, candidates, base):
        cutoff = time.monotonic()-120
        self.jobs = {k:v for k,v in self.jobs.items() if v['started'] > cutoff or not v['task'].done()}
        if sum(not j['task'].done() for j in self.jobs.values()) >= 2 or len(self.jobs) >= 32:
            raise ValueError('Comparison busy. Please retry shortly.')
        key = secrets.token_urlsafe(18)
        # Apps that ask for it get a buffer test of the top streams before the job completes. Older apps expect
        # Finish to complete at once, within their short request timeout, so they keep the old behaviour.
        job = {'started': time.monotonic(), 'state': 'running', 'phase': 'comparing', 'results': [], 'streams': None,
               'fallback': None, 'rows': [{**p, 'state': 'queued', 'tested': 0, 'working': 0} for p in candidates],
               'timings': {kind: [] for kind in PRIORS}, 'base': base, 'buffer_test': bool(title.get('buffer_test')),
               'position': title.get('start_seconds') or 0, 'buffer': [], 'verdict': None}
        self.jobs[key] = job
        job['compare'] = asyncio.create_task(self.compare(job, title))
        job['task'] = asyncio.create_task(self.run(job))
        return key

    async def run(self, job):
        try:
            await asyncio.wait([job['compare']])
            self.settle_rows(job)
            if job['buffer_test'] and job['state'] == 'running':
                await self.buffer_phase(job)
        except asyncio.CancelledError:
            job['compare'].cancel()
            await asyncio.gather(job['compare'], return_exceptions=True)
        finally:
            if job['state'] != 'cancelled':
                job['state'] = 'complete'
            job['elapsed'] = time.monotonic()-job['started']

    def settle_rows(self, job):
        for row in job['rows']:
            if row['state'] not in ('ready', 'unavailable'):
                if job['state'] == 'cancelled' and not row['working']:
                    row['state'] = 'cancelled'
                else:
                    settle(row, True)

    def ranked(self, job):
        # A larger picture beats a faster download within the same playback tier.
        return sorted(job['results'], key=lambda r: (r['tier'], r['stream'].get('episode') == 'unknown',
                                                     -resolution.quality(r['width'], r['height']),
                                                     -r['score'], r['response_ms']))

    async def buffer_phase(self, job):
        """Buffer-test the top three streams in rank order, stopping at the first that keeps ahead of playback."""
        job['phase'], top = 'buffering', []
        for result in self.ranked(job):
            if result['tier'] < 2 and all(result['stream']['url'] != r['stream']['url'] for r in top):
                top.append(result)
            if len(top) == 3:
                break
        job['buffer'] = [{'provider_id': r['provider'], 'provider_name': r['name'], 'state': 'waiting',
                          'resolution': resolution.label(r['width'], r['height'])} for r in top]
        job['buffer_deadline'] = time.monotonic()+self.buffer_budget
        for entry, result in zip(job['buffer'], top):
            left = job['buffer_deadline']-time.monotonic()
            if left < 1:
                break
            entry['state'] = 'testing'
            entry['_started'] = started = time.monotonic()
            try:
                outcome = await self.buffer_fn(self.network, result['stream'], job['position'], min(self.buffer_limit, left), entry)
            except Exception as exc:
                outcome = {'passed': False, 'realtime': 0, 'reason': safe_error(exc)}
            finally:
                job['timings']['buffer'].append(time.monotonic()-started)
            if outcome is None:
                entry.update(state='untested', reason='This stream type cannot be buffer-tested')
                continue
            for other in job['results']:
                if other['stream']['url'] == result['stream']['url']:
                    other['buffer'] = outcome
            entry.update(state='passed' if outcome['passed'] else 'failed', realtime=outcome.get('realtime', 0),
                         reason=outcome.get('reason', ''))
            if outcome['passed']:
                break
        for entry in job['buffer']:
            if entry['state'] == 'waiting':
                entry['state'] = 'skipped'
        states = [entry['state'] for entry in job['buffer']]
        job['verdict'] = ('passed' if 'passed' in states else 'failed' if 'failed' in states and 'untested' not in states
                          else 'untested' if states else None)

    async def compare(self, job, title):
        resolve_slots, probe_slots, sample_slot = asyncio.Semaphore(6), asyncio.Semaphore(4), asyncio.Semaphore(1)
        timings = job['timings']

        async def check(row):
            try:
                async with resolve_slots:
                    row['state'] = 'resolving'
                    row['_started'] = started = time.monotonic()
                    try:
                        async with asyncio.timeout(30):
                            streams = await self.providers.resolve(row['id'], title)
                    finally:
                        timings['resolve'].append(time.monotonic()-started)
                streams = [s for s in streams if not labels.foreign(s)]
                if not streams:
                    row['state'] = 'unavailable'
                    return
                # Confirmed episodes stay first; within them, labelled 1080p, then unlabelled, then lower.
                def test_order(stream):
                    height = stream.get('_claimed_height') or labels.label_height(stream)
                    return stream.get('episode') == 'unknown', resolution.tier(None, height), -(height or 0)
                streams = sorted(streams, key=test_order)[:6]
                row['state'], row['streams_total'] = 'waiting', len(streams)
                remaining = self.test_budget
                row['connected_seconds'] = round(time.monotonic()-job['started'], 1)
                # Round-robin scheduling at the sample lock lets other providers run.
                for stream in streams:
                    if remaining <= 0:
                        break
                    claimed = stream.get('_claimed_height') or labels.label_height(stream)
                    if resolution.tier(None, claimed) == 2 and any(r['tier'] == 0 for r in job['results']):
                        # A 1080p source has passed, so a stream labelled lower is not worth the sample slot.
                        row['reason'] = 'Only '+resolution.label(None, claimed)
                        row['tested'] += 1
                        continue
                    try:
                        targets = None
                        if self.measure is measure:
                            # Validate hosts concurrently; never occupy the bandwidth test slot
                            # while waiting for a manifest, audio track or blocked segment.
                            async with probe_slots:
                                row['state'] = 'validating'
                                row['_started'] = started = time.monotonic()
                                try:
                                    async with asyncio.timeout(remaining):
                                        targets = await probe(self.network, stream, full_hd=True)
                                finally:
                                    remaining -= time.monotonic()-started
                                    row['test_seconds'] = round(self.test_budget-max(0, remaining), 1)
                                    timings['validate'].append(time.monotonic()-started)
                            row['state'] = 'waiting'
                        async with sample_slot:
                            row['state'] = 'testing'
                            row['_started'] = started = time.monotonic()
                            try:
                                async with asyncio.timeout(max(0, remaining)):
                                    result = await (self.measure(self.network, stream, targets)
                                                    if self.measure is measure else self.measure(self.network, stream))
                            finally:
                                remaining -= time.monotonic()-started
                                row['test_seconds'] = round(self.test_budget-max(0, remaining), 1)
                                timings['sample'].append(time.monotonic()-started)
                        width, height = await picture(stream, result.pop('sample', None))
                        tier = resolution.tier(width, height)
                        if tier == 2:
                            row['_low'] = max(row.get('_low', (0, 0)), (width or 0, height or 0), key=lambda s: s[1])
                        else:
                            row['working'] += 1
                        job['results'].append({'provider': row['id'], 'name': row['name'], 'stream': stream,
                                               'width': width, 'height': height, 'tier': tier, **result})
                    except Exception as exc:
                        row['reason'] = 'Sample check timed out' if isinstance(exc,TimeoutError) else safe_error(exc)
                    row['tested'] += 1
                    row['state'] = 'waiting'
                settle(row, remaining <= 0)
            except Exception as exc:
                row['state'] = 'unavailable'
                row['reason'] = 'Finding video links timed out' if isinstance(exc, TimeoutError) else safe_error(exc)

        tasks = [asyncio.create_task(check(row)) for row in job['rows']]
        try:
            async with asyncio.timeout(self.budget):
                await asyncio.gather(*tasks)
        except TimeoutError:
            pass
        except asyncio.CancelledError:
            # Finish or cancel: whatever has passed so far is kept.
            pass
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.settle_rows(job)

    def eta(self, job, elapsed):
        """Seconds left: the slowest source's own work, or the queue at the one sample slot if that is longer,
        then the buffer test (usually one stream, as the first normally passes)."""
        if job['state'] != 'running':
            return 0
        def average(kind):
            values = job['timings'][kind][-12:]
            return sum(values)/len(values) if values else PRIORS[kind]
        now = time.monotonic()
        if job['phase'] == 'buffering':
            testing = [e for e in job['buffer'] if e['state'] == 'testing']
            left = max(.5, average('buffer')-(now-testing[0]['_started'])) if testing else .5
            return round(min(left, max(0, job['buffer_deadline']-now)), 1)
        buffer = average('buffer') if job['buffer_test'] else 0
        resolve, validate, sample = average('resolve'), average('validate'), average('sample')
        counts = [row['streams_total'] for row in job['rows'] if 'streams_total' in row]
        typical = sum(counts)/len(counts) if counts else 3
        queued, longest, serial = 0, 0, 0
        for row in job['rows']:
            if row['state'] in FINISHED:
                continue
            used = row.get('test_seconds', 0)+(now-row['_started'] if row['state'] in ('validating', 'testing') else 0)
            allowance = max(0, self.test_budget-used)
            if row['state'] == 'queued':
                # Six sources resolve at once; later ones wait for a free slot.
                queued += 1
                wait, pending = resolve*(1+(queued-1)//6), typical
            elif row['state'] == 'resolving':
                # A provider slower than usual is expected to take half as long again, up to its 30 s limit.
                spent = now-row['_started']
                wait, pending = max(0, min(30, max(resolve, spent*1.5))-spent), typical
            else:
                wait, pending = 0, max(0, row.get('streams_total', typical)-row['tested'])
            longest = max(longest, wait+min(allowance, pending*(validate+sample)))
            serial += min(allowance, pending*sample)
        return round(min(max(longest, serial), max(0, self.budget-elapsed))+buffer, 1)

    def relayed(self, job, results, limit):
        """Relay links for distinct working URLs, including alternates from the same provider."""
        seen, streams = set(), []
        for result in results[:limit]:
            if result['stream']['url'] in seen:
                continue
            seen.add(result['stream']['url'])
            try:
                stream = self.relay.create(result['provider'], result['stream'], job['base'])
                streams.append({**stream, 'provider_name': result['name'], 'sample_mbps': result['sample_mbps'],
                                'response_ms': result['response_ms'], 'width': result['width'], 'height': result['height'],
                                'resolution': resolution.label(result['width'], result['height'])})
            except Exception:
                continue
        return streams

    def snapshot(self, key):
        job = self.jobs[key]
        limit = self.budget+(self.buffer_budget if job['buffer_test'] else 0)
        elapsed = job.get('elapsed', min(limit, time.monotonic()-job['started']))
        results = self.ranked(job)
        playable = [r for r in results if r['tier'] < 2]
        streams, fallback = [], []
        if job['state'] == 'complete':
            if job['streams'] is None:
                job['streams'] = self.relayed(job, sorted(playable, key=buffer_order), 12)
                # Below 1080p is offered only when nothing else passed, and never played automatically.
                job['fallback'] = [] if job['streams'] else self.relayed(job, [r for r in results if r['tier'] == 2], 3)
            streams, fallback = job['streams'], job['fallback']
        best, now, rows = {}, time.monotonic(), []
        for rank, result in enumerate(results):
            best.setdefault(result['provider'], (rank, result))
        for row in job['rows']:
            public = {k: v for k, v in row.items() if not k.startswith('_')}
            if job['state'] == 'running' and row['state'] in ('validating', 'testing'):
                public['test_seconds'] = round(min(self.test_budget, row.get('test_seconds', 0)+now-row['_started']), 1)
            if row['id'] in best:
                # Rank of the source's best stream, so the app can list passed sources in winning order.
                rank, result = best[row['id']]
                public.update(rank=rank, best_resolution=resolution.label(result['width'], result['height']),
                              best_mbps=result['sample_mbps'])
            rows.append(public)
        top = playable[0] if playable else None
        result = {'id': key, 'state': job['state'], 'budget_seconds': self.budget, 'test_budget_seconds': self.test_budget,
                  'elapsed_seconds': round(elapsed, 1), 'eta_seconds': self.eta(job, elapsed),
                  'providers': rows, 'working': len(playable), 'streams': streams, 'fallback': fallback,
                  'best': {'provider_name': top['name'], 'resolution': resolution.label(top['width'], top['height']),
                           'sample_mbps': top['sample_mbps']} if top else None}
        if job['buffer_test']:
            result.update(phase=job['phase'], buffer_verdict=job['verdict'], buffer_budget_seconds=self.buffer_budget,
                          buffer_window_seconds=buffering.WINDOW, buffer_pass=buffering.PASS,
                          buffer=[{k: v for k, v in e.items() if not k.startswith('_')} for e in job['buffer']])
        return result

    async def stop(self, key, cancel=False):
        job = self.jobs[key]
        if not job['task'].done():
            if cancel:
                job['state'] = 'cancelled'
                job['compare'].cancel()
                job['task'].cancel()
                try:
                    await job['task']
                except asyncio.CancelledError:
                    pass
            else:
                # Finish comparing now. A buffer test still runs; the app keeps polling until it completes.
                job['compare'].cancel()
                await asyncio.wait([job['compare']])
                if not job['buffer_test']:
                    await job['task']
        return self.snapshot(key)

    async def close(self):
        for key in list(self.jobs):
            await self.stop(key, cancel=True)
