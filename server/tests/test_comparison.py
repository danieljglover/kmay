import asyncio
import json
import pytest
from comparison import Comparisons, measure


class Providers:
    def __init__(self):
        self.cancelled = False

    async def resolve(self, key, title):
        if key == 'slow':
            try:
                await asyncio.sleep(60)
            finally:
                self.cancelled = True
        return [{'url': 'https://secret.example/'+key, 'name': key}]


class Relay:
    def create(self, key, stream, base):
        return {'provider_id': key, 'url': base+'/relay/'+key}


async def sample(network, stream):
    if stream['name'] == 'bad':
        raise ValueError('Broken segment')
    score = 20 if stream['name'] == 'fast' else 5
    return {'score': score, 'sample_mbps': score, 'response_ms': 100}


def candidates(*names):
    return [{'id': name, 'name': name} for name in names]


def test_resolution_and_queue_wait_do_not_consume_source_test_allowance():
    async def run():
        class DelayedProviders(Providers):
            async def resolve(self, key, title):
                await asyncio.sleep(.08)
                return await super().resolve(key, title)
        async def delayed_sample(network, stream):
            await asyncio.sleep(.08)
            return await sample(network, stream)
        jobs = Comparisons(None, DelayedProviders(), Relay(), budget=1,
                           test_budget=.12, measure_fn=delayed_sample)
        key = jobs.start({}, candidates('good', 'fast', 'third'), 'http://proxy')
        await jobs.jobs[key]['task']
        result = jobs.snapshot(key)
        assert result['working'] == 3
        assert all(row['state'] == 'ready' for row in result['providers'])
        assert result['elapsed_seconds'] >= .3
        assert all(row['test_seconds'] <= .12 for row in result['providers'])
    asyncio.run(run())


def test_connected_source_has_its_own_deadline():
    async def run():
        async def stalled_sample(network, stream):
            await asyncio.sleep(10)
        jobs = Comparisons(None, Providers(), Relay(), budget=1,
                           test_budget=.03, measure_fn=stalled_sample)
        key = jobs.start({}, candidates('good'), 'http://proxy')
        await jobs.jobs[key]['task']
        result = jobs.snapshot(key)
        assert result['providers'][0]['state'] == 'timed_out'
        assert result['elapsed_seconds'] < .5 and result['working'] == 0
    asyncio.run(run())


def test_deadline_ranking_redaction_and_fallback():
    async def run():
        providers = Providers()
        jobs = Comparisons(None, providers, Relay(), budget=.05, measure_fn=sample)
        key = jobs.start({}, candidates('good', 'fast', 'bad', 'slow'), 'http://proxy')
        await jobs.jobs[key]['task']
        result = jobs.snapshot(key)
        assert result['state'] == 'complete'
        assert [s['provider_id'] for s in result['streams']] == ['fast', 'good']
        assert result['providers'][-1]['state'] == 'timed_out'
        assert result['providers'][2]['state'] == 'unavailable'
        assert providers.cancelled
        assert 'secret.example' not in json.dumps(result)
        assert jobs.snapshot(key)['streams'] is result['streams']
    asyncio.run(run())


@pytest.mark.parametrize('immediate', [False, True])
def test_cancel_never_returns_playback(immediate):
    async def run():
        jobs = Comparisons(None, Providers(), Relay(), measure_fn=sample)
        key = jobs.start({}, candidates('slow'), 'http://proxy')
        if not immediate:
            await asyncio.sleep(.01)
        result = await jobs.stop(key, cancel=True)
        assert result['state'] == 'cancelled' and result['streams'] == []
        assert jobs.jobs[key]['task'].done()
    asyncio.run(run())


def test_finish_uses_partial_result_and_cancels_pending_work():
    async def run():
        providers = Providers()
        jobs = Comparisons(None, providers, Relay(), measure_fn=sample)
        key = jobs.start({}, candidates('fast', 'slow'), 'http://proxy')
        await asyncio.sleep(.01)
        assert jobs.snapshot(key)['working'] == 1
        result = await jobs.stop(key)
        assert result['state'] == 'complete' and result['streams'][0]['provider_id'] == 'fast'
        assert providers.cancelled
    asyncio.run(run())


def test_empty_and_concurrency_limit():
    async def run():
        jobs = Comparisons(None, Providers(), Relay(), measure_fn=sample)
        key = jobs.start({}, [], 'http://proxy')
        await jobs.jobs[key]['task']
        assert jobs.snapshot(key)['state'] == 'complete'
        assert jobs.snapshot(key)['streams'] == []
        jobs.start({}, candidates('slow'), 'http://proxy')
        jobs.start({}, candidates('slow'), 'http://proxy')
        with pytest.raises(ValueError):
            jobs.start({}, candidates('slow'), 'http://proxy')
        await jobs.close()
    asyncio.run(run())


def test_series_ranking_excludes_foreign_even_when_episode_matches():
    async def run():
        tags = {'fast': {'episode': 'unknown'}, 'good': {'episode': 'match', 'foreign': True}, 'third': {'episode': 'match'}}
        class Tagged(Providers):
            async def resolve(self, key, title):
                return [{**stream, **tags[key]} for stream in await super().resolve(key, title)]
        jobs = Comparisons(None, Tagged(), Relay(), budget=1, measure_fn=sample)
        key = jobs.start({}, candidates('fast', 'good', 'third'), 'http://proxy')
        await jobs.jobs[key]['task']
        assert [s['provider_id'] for s in jobs.snapshot(key)['streams']] == ['third', 'fast']
    asyncio.run(run())


def test_measure_limits_bytes_and_closes_failed_response(monkeypatch):
    import comparison
    class Response:
        status = 206
        headers = {'Content-Type': 'video/mp2t'}
        def __init__(self):self.content=self;self.read_bytes=0;self.closed=False
        async def read(self, count):self.read_bytes+=count;return b'x'*count
        def close(self):self.closed=True
    class Network:
        def __init__(self):self.responses=[]
        async def open(self, url, headers):
            assert headers['Range']=='bytes=0-524287'
            r=Response();self.responses.append(r);return r
    async def fake_probe(network, stream):return [stream['url']]
    monkeypatch.setattr(comparison, 'probe', fake_probe)
    async def run():
        network=Network()
        result=await measure(network, {'url':'https://media.example/video'})
        assert result['score']>0 and len(network.responses)==2
        assert all(r.read_bytes==524288 and r.closed for r in network.responses)
        Response.headers={'Content-Type':'text/html'}
        with pytest.raises(ValueError):await measure(network, {'url':'https://media.example/video'})
        assert network.responses[-1].closed
    asyncio.run(run())

class Sized(Providers):
    """Streams carry the picture size their manifest advertised; None means unknown."""
    sizes = {'hd': (1920, 1080), 'scope': (1920, 800), 'unknown': (None, None), 'low': (1280, 720), 'sd': (720, 576)}
    async def resolve(self, key, title):
        width, height = self.sizes[key]
        return [{**stream, 'width': width, 'height': height} for stream in await super().resolve(key, title)]


async def sized_sample(network, stream):
    # The lower-quality streams are the fastest, so only the 1080p rule keeps them out.
    score = {'low': 50, 'sd': 40, 'unknown': 10}.get(stream['name'], 5)
    return {'score': score, 'sample_mbps': score, 'response_ms': 100}


def test_1080p_ranks_first_and_lower_quality_is_never_autoplayed():
    async def run():
        jobs = Comparisons(None, Sized(), Relay(), budget=1, measure_fn=sized_sample)
        key = jobs.start({}, candidates('low', 'unknown', 'scope', 'hd'), 'http://proxy')
        await jobs.jobs[key]['task']
        result = jobs.snapshot(key)
        assert [s['provider_id'] for s in result['streams']] == ['scope', 'hd', 'unknown']
        assert [s['resolution'] for s in result['streams']] == ['1080p', '1080p', '']
        assert result['fallback'] == [] and result['working'] == 3
        assert result['best'] == {'provider_name': 'scope', 'resolution': '1080p', 'sample_mbps': 5}
        low = result['providers'][0]
        assert low['state'] == 'unavailable' and low['reason'] == 'Only 720p' and low['best_resolution'] == '720p'
        assert not any(k.startswith('_') for row in result['providers'] for k in row)
        assert [row['rank'] for row in result['providers']] == [3, 2, 0, 1]
    asyncio.run(run())


def test_lower_quality_is_offered_only_when_nothing_reaches_1080p():
    async def run():
        jobs = Comparisons(None, Sized(), Relay(), budget=1, measure_fn=sized_sample)
        key = jobs.start({}, candidates('sd', 'low'), 'http://proxy')
        assert jobs.snapshot(key)['best'] is None
        await jobs.jobs[key]['task']
        result = jobs.snapshot(key)
        assert result['streams'] == [] and result['working'] == 0
        assert [(s['provider_id'], s['resolution']) for s in result['fallback']] == [('low', '720p'), ('sd', 'SD')]
        assert [row['reason'] for row in result['providers']] == ['Only SD', 'Only 720p']
    asyncio.run(run())


def test_streams_labelled_below_1080p_are_skipped_once_1080p_has_passed():
    async def run():
        tested = []
        class Labelled(Providers):
            async def resolve(self, key, title):
                if key == 'hd':
                    return [{'url': 'https://media.example/hd', 'name': 'hd', 'width': 1920, 'height': 1080}]
                await asyncio.sleep(.05)
                return [{'url': 'https://media.example/a', 'name': 'Film 720p'},
                        {'url': 'https://media.example/b', 'name': 'Film 1080p'}]
        async def counted(network, stream):
            tested.append(stream['name'])
            return {'score': 1, 'sample_mbps': 1, 'response_ms': 100}
        jobs = Comparisons(None, Labelled(), Relay(), budget=1, measure_fn=counted)
        key = jobs.start({}, candidates('hd', 'labelled'), 'http://proxy')
        await jobs.jobs[key]['task']
        row = jobs.snapshot(key)['providers'][1]
        # The 1080p label is tested first and the 720p one is never sampled.
        assert tested == ['hd', 'Film 1080p'] and row['tested'] == 2
        assert row['state'] == 'ready' and 'reason' not in row
    asyncio.run(run())


def test_eta_counts_down_within_the_budget():
    async def run():
        class Three(Providers):
            async def resolve(self, key, title):
                await asyncio.sleep(.05)
                return [{'url': f'https://media.example/{key}{i}', 'name': key} for i in range(3)]
        async def paced(network, stream):
            await asyncio.sleep(.03)
            return {'score': 1, 'sample_mbps': 1, 'response_ms': 100}
        jobs = Comparisons(None, Three(), Relay(), budget=2, measure_fn=paced)
        key = jobs.start({}, candidates(*'abcdefgh'), 'http://proxy')
        first = jobs.snapshot(key)
        # Before anything has been timed, the priors are used and the budget caps the estimate.
        assert first['eta_seconds'] == 2.0
        await asyncio.sleep(.15)
        middle = jobs.snapshot(key)
        assert 0 < middle['eta_seconds'] <= 2-middle['elapsed_seconds']+.05
        assert any(row['state'] in ('waiting', 'testing') for row in middle['providers'])
        await jobs.jobs[key]['task']
        done = jobs.snapshot(key)
        assert done['eta_seconds'] == 0 and done['working'] == 24
    asyncio.run(run())


def test_eta_follows_this_comparisons_own_timings():
    jobs = Comparisons(None, Providers(), Relay(), budget=60, measure_fn=sample)
    now = __import__('time').monotonic()
    job = {'state': 'running', 'phase': 'comparing', 'buffer_test': False, 'timings': {'resolve': [1], 'validate': [1], 'sample': [2], 'buffer': []},
           'rows': [{'state': 'waiting', 'streams_total': 3, 'tested': 1, 'test_seconds': 2},
                    {'state': 'testing', 'streams_total': 2, 'tested': 0, 'test_seconds': 0, '_started': now},
                    {'state': 'queued', 'tested': 0}, {'state': 'ready', 'tested': 4}]}
    # Rows: 2 streams x 3 s = 6; 2 x 3 = 6; queued 1 + 2.5 x 3 = 8.5. The one sample slot needs 4 + 4 + 5 = 13 s.
    assert jobs.eta(job, 10) == 13
    assert jobs.eta(job, 50) == 10
    assert jobs.eta({**job, 'state': 'complete'}, 10) == 0
    # An app that asked for a buffer test also waits for it: about 3 s before any have been timed.
    assert jobs.eta({**job, 'buffer_test': True}, 10) == 16


def buffered(outcomes):
    """A buffer test that returns a canned outcome per stream name and records the order it was asked in."""
    asked = []
    async def test(network, stream, start, limit, report):
        asked.append((stream['name'], start))
        outcome = outcomes.get(stream['name'])
        if outcome is not None:
            report['seconds'] = outcome.get('seconds', 20)
        return outcome
    return test, asked


async def ranked_sample(network, stream):
    score = {'fast': 30, 'good': 20, 'third': 10, 'fourth': 5}[stream['name']]
    return {'score': score, 'sample_mbps': score, 'response_ms': 100}


def test_buffer_test_skips_a_host_that_cannot_keep_up():
    async def run():
        test, asked = buffered({'fast': {'passed': False, 'realtime': .6, 'reason': 'Video arrives at 0.6× playing speed'},
                                'good': {'passed': True, 'realtime': 3.1, 'reason': ''}})
        jobs = Comparisons(None, Providers(), Relay(), budget=1, measure_fn=ranked_sample, buffer_fn=test)
        key = jobs.start({'buffer_test': True, 'start_seconds': 89}, candidates('third', 'fast', 'good', 'fourth'), 'http://proxy')
        await jobs.jobs[key]['task']
        result = jobs.snapshot(key)
        # The first stream buffered, the second passed, so the third was never needed.
        assert asked == [('fast', 89), ('good', 89)]
        assert [s['provider_id'] for s in result['streams']] == ['good', 'third', 'fourth', 'fast']
        assert [(e['provider_name'], e['state']) for e in result['buffer']] == [('fast', 'failed'), ('good', 'passed'), ('third', 'skipped')]
        assert result['buffer_verdict'] == 'passed' and result['buffer'][1]['realtime'] == 3.1 and result['phase'] == 'buffering'
        assert not any(k.startswith('_') for e in result['buffer'] for k in e)
    asyncio.run(run())


def test_when_every_tested_host_buffers_the_least_slow_leads_and_the_app_is_told():
    async def run():
        test, asked = buffered({name: {'passed': False, 'realtime': speed, 'reason': 'slow'}
                                for name, speed in (('fast', .4), ('good', .9), ('third', .7))})
        jobs = Comparisons(None, Providers(), Relay(), budget=1, measure_fn=ranked_sample, buffer_fn=test)
        key = jobs.start({'buffer_test': True}, candidates('fast', 'good', 'third', 'fourth'), 'http://proxy')
        await jobs.jobs[key]['task']
        result = jobs.snapshot(key)
        assert len(asked) == 3 and result['buffer_verdict'] == 'failed'
        assert [s['provider_id'] for s in result['streams']] == ['fourth', 'good', 'third', 'fast']
    asyncio.run(run())


def test_streams_that_cannot_be_tested_keep_their_place():
    async def run():
        test, asked = buffered({})
        jobs = Comparisons(None, Providers(), Relay(), budget=1, measure_fn=ranked_sample, buffer_fn=test)
        key = jobs.start({'buffer_test': True}, candidates('fast', 'good'), 'http://proxy')
        await jobs.jobs[key]['task']
        result = jobs.snapshot(key)
        assert result['buffer_verdict'] == 'untested' and [s['provider_id'] for s in result['streams']] == ['fast', 'good']
    asyncio.run(run())


def test_older_apps_get_no_buffer_test():
    async def run():
        test, asked = buffered({})
        jobs = Comparisons(None, Providers(), Relay(), budget=1, measure_fn=ranked_sample, buffer_fn=test)
        key = jobs.start({}, candidates('fast'), 'http://proxy')
        await jobs.jobs[key]['task']
        assert asked == [] and 'buffer' not in jobs.snapshot(key)
    asyncio.run(run())


def test_finish_moves_on_to_the_buffer_test_and_the_app_polls_for_the_result():
    async def run():
        async def slow_test(network, stream, start, limit, report):
            await asyncio.sleep(.1)
            return {'passed': True, 'realtime': 2, 'reason': ''}
        providers = Providers()
        jobs = Comparisons(None, providers, Relay(), measure_fn=sample, buffer_fn=slow_test)
        key = jobs.start({'buffer_test': True}, candidates('fast', 'slow'), 'http://proxy')
        await asyncio.sleep(.01)
        result = await jobs.stop(key)
        # Finish returns at once, within the app's short request timeout, while the buffer test runs.
        assert result['state'] == 'running' and providers.cancelled
        assert result['buffer'][0]['state'] == 'testing' and 0 < result['eta_seconds'] <= 20
        await jobs.jobs[key]['task']
        result = jobs.snapshot(key)
        assert result['state'] == 'complete' and result['streams'][0]['provider_id'] == 'fast' and result['buffer_verdict'] == 'passed'
    asyncio.run(run())


def test_cancel_during_the_buffer_test_returns_nothing():
    async def run():
        async def stuck(network, stream, start, limit, report):
            await asyncio.sleep(10)
        jobs = Comparisons(None, Providers(), Relay(), budget=.05, measure_fn=sample, buffer_fn=stuck)
        key = jobs.start({'buffer_test': True}, candidates('fast'), 'http://proxy')
        await asyncio.sleep(.1)
        assert jobs.snapshot(key)['phase'] == 'buffering'
        result = await jobs.stop(key, cancel=True)
        assert result['state'] == 'cancelled' and result['streams'] == []
    asyncio.run(run())
