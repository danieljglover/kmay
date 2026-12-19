"""Policy tests do not need model weights or a network connection."""
import asyncio
import io
import os
from pathlib import Path
import sys
import wave

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import speech
import speech_model
import verification
from test_english_playback import BASE, Media, files, hls, rendition, variant, DASH


@pytest.mark.parametrize('guesses,success', [
    ([('en', .99), ('en', .94)], True),
    ([('en', .99), ('es', .91), ('en', .97)], False),
    ([('en', .99), ('fr', .52)], False),
    ([None, ('en', .99), None, ('en', .91)], True),
    ([None] * 4, False),
    ([('en', .40)] * 4, False),
    ([('en', .99)], False),
])
def test_requires_two_confident_english_windows_and_no_confident_dub(guesses, success):
    votes = speech.Evidence()
    try:
        accepted = any(votes.observe(guess) for guess in guesses)
    except ValueError as error:
        assert 'English' in str(error)
        accepted = False
    assert accepted == success


def test_silence_and_brief_speech_do_not_reach_whisper(monkeypatch):
    monkeypatch.setattr(speech, 'model', lambda: pytest.fail('insufficient speech reached Whisper'))
    assert speech.classify(np.zeros(160000, dtype=np.float32)) is None
    assert speech.classify(np.ones(16000, dtype=np.float32)) is None


def test_missing_weights_do_not_download_a_model_or_guess_english(tmp_path, monkeypatch):
    monkeypatch.setattr(speech_model, 'DIRECTORY', tmp_path)
    speech.model.cache_clear()
    with pytest.raises(ValueError, match='unavailable'):
        speech.model()
    assert not list(tmp_path.iterdir())


def test_decoder_resamples_audio_and_rejects_playlists():
    output = io.BytesIO()
    with wave.open(output, 'wb') as f:
        f.setparams((2,2,48000,0,'NONE',''))
        f.writeframes(bytes(48000 * 2 * 2 * 4))
    samples = speech.decode(output.getvalue())
    assert samples.dtype == np.float32 and 63900 <= len(samples) <= 64000
    with pytest.raises(ValueError, match='English'):
        speech.decode(b'#EXTM3U\n#EXTINF:99,\nhttps://example.com/audio.aac\n')


def english_playlist(prefix):
    return ('#EXTM3U\n'+''.join(f'#EXTINF:10,\n{prefix}{i}.ts\n' for i in range(60))+'#EXT-X-ENDLIST\n').encode()


@pytest.mark.asyncio
async def test_english_tagged_dub_and_wrong_language_default_cannot_reach_video(monkeypatch):
    master = hls(rendition('es','Spanish',default='YES'), rendition('en-GB','British'),variant())
    data = files(master)
    data['British.m3u8'] = english_playlist('dub')
    network = Media(data)
    monkeypatch.setattr(speech, 'decode', lambda data: data)
    monkeypatch.setattr(speech, 'classify', lambda samples, fragments: ('es', .99))
    stream = {'url':BASE+'master.m3u8','audioLanguage':'en','_audio_language':'en'}
    with pytest.raises(ValueError,match='English'):
        await verification.probe(network, stream)
    assert '_audio_language' not in stream
    assert not {'Spanish.m3u8','film.m3u8'}.intersection(network.calls)
    assert all(response.closed for response in network.responses)


@pytest.mark.asyncio
async def test_english_tagged_audio_checks_later_dialogue_and_pins_only_the_passing_track(monkeypatch):
    master = hls(rendition('en-GB','British'), rendition('en-US','American'), variant())
    data = files(master)
    for name in ('British','American'):
        data[name+'.m3u8'] = english_playlist(name)
        for i in range(60):
            data[name+str(i)+'.ts'] = bytes([i])+name.encode()
    network = Media(data)
    seen = []
    def detector(clip, fragments):
        assert clip[0] >= 5
        seen.append(clip)
        if b'British' in clip:
            return ('de', .99)
        return None if len(seen) == 2 else ('en', .97)
    monkeypatch.setattr(speech, 'decode', lambda data: data)
    monkeypatch.setattr(speech, 'classify', detector)
    stream = {'url':BASE+'master.m3u8'}
    await verification.probe(network, stream)
    assert len(set(seen)) == 4
    assert stream['_audio_language'] == 'en'
    assert 'American.m3u8' in stream['_hls_manifests'][stream['url']]
    assert 'British.m3u8' not in stream['_hls_manifests'][stream['url']]
    assert stream['_hls_manifests'][BASE+'American.m3u8'].count('#EXTINF:') == 60


@pytest.mark.asyncio
async def test_no_tag_bypasses_insufficient_speech_or_failed_detector(monkeypatch):
    data = files(hls(rendition('en','English'),variant()))
    data['English.m3u8'] = english_playlist('music')
    monkeypatch.setattr(speech, 'decode', lambda data: data)
    for guess in [None, ('en', .35), ('fr', .999)]:
        monkeypatch.setattr(speech, 'classify', lambda clip, fragments: guess)
        network = Media(data)
        with pytest.raises(ValueError, match='English'):
            await verification.probe(network, {'url':BASE+'master.m3u8','name':'English'})
        assert 'film.m3u8' not in network.calls
        assert len(set(path for path in network.calls if path.startswith('music'))) <= 6


@pytest.mark.asyncio
async def test_dash_dub_rejected_before_video_and_before_relay(monkeypatch):
    data = DASH.replace(b'media="english-',b'timescale="1" duration="10" media="english-').replace(
        b'<Period>',b'<Period duration="PT600S">')
    network = Media({'film.mpd':data})
    monkeypatch.setattr(speech, 'decode', lambda data: data)
    monkeypatch.setattr(speech, 'classify', lambda clip, fragments: ('fr',.99))
    stream = {'url':BASE+'film.mpd'}
    with pytest.raises(ValueError,match='English'):
        await verification.probe(network,stream)
    assert '_dash_manifest' not in stream and '_audio_language' not in stream
    assert not any(s.startswith(('video-','french')) for s in network.calls)
    assert any(s.startswith('english-') and s not in ('english-init.m4s','english-1.m4s') for s in network.calls)


@pytest.mark.asyncio
async def test_unsupported_encrypted_audio_fails_closed(monkeypatch):
    data = files(hls(rendition('en','English'),variant()))
    data['English.m3u8'] = english_playlist('encrypted').replace(
        b'#EXTM3U\n',b'#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="key"\n')
    network = Media(data)
    with pytest.raises(ValueError,match='English'):
        await verification.probe(network, {'url':BASE+'master.m3u8'})
    assert 'key' not in network.calls and 'film.m3u8' not in network.calls


@pytest.mark.asyncio
async def test_partial_and_repeated_windows_cannot_count_twice(monkeypatch):
    monkeypatch.setattr(speech, 'decode', lambda data: data)
    monkeypatch.setattr(speech, 'classify', lambda clip, fragments: ('en',.99))
    network = Media()
    with pytest.raises(ValueError,match='English'):
        await speech.verify_segments(network,{'url':BASE+'film.m3u8'},[[BASE+'one.ts']]*4)
    assert network.calls.count('one.ts') <= 1

class SeekableMedia(Media):
    async def open(self,url,headers,method='GET'):
        response = await super().open(url,headers,method)
        start, end = map(int, headers['Range'][6:].split('-'))
        size = len(response.data)
        end = min(end, size-1)
        response.data = response.data[start:end+1]
        response.headers['Content-Range'] = f'bytes {start}-{end}/{size}'
        response.status = 206
        return response


@pytest.mark.asyncio
@pytest.mark.parametrize('language,guess,passes', [
    ('eng','fr',False), ('spa','en',False), ('und','en',True), ('eng','en',True), ('eng',None,False)])
async def test_file_uses_real_seekable_samples_and_never_trusts_metadata(tmp_path,monkeypatch,language,guess,passes):
    import subprocess
    path = tmp_path/'film.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=size=320x180:rate=1:d=250',
                    '-f','lavfi','-i','sine=frequency=330:sample_rate=24000:duration=250',
                    '-metadata:s:a:0','language='+language,'-c:v','libx264','-c:a','aac',str(path)],check=True)
    calls = []
    def predict(samples, fragments):
        assert 4.9*speech.RATE <= len(samples) <= 5*speech.RATE
        calls.append(True)
        return (guess,.98) if guess else None
    monkeypatch.setattr(speech, 'classify', predict)
    network = SeekableMedia({'film.mp4':path.read_bytes()})
    stream = {'url':BASE+'film.mp4','_size':path.stat().st_size}
    if passes:
        await speech.verify_file(network,stream,stream['url'])
        assert (stream['width'],stream['height']) == (320,180)
        assert len(calls)==2
        # Both halves of a single location must never supply both votes.
        monkeypatch.setattr(speech,'positions',lambda _: (.5,))
        calls.clear()
        with pytest.raises(ValueError,match='English'):
            await speech.verify_file(network,stream,stream['url'])
        assert len(calls)==1
    else:
        with pytest.raises(ValueError,match='English'):
            await speech.verify_file(network,stream,stream['url'])
        if language=='spa':
            assert not calls
    assert all(response.closed for response in network.responses)


@pytest.mark.asyncio
async def test_cancelled_file_read_releases_network_request():
    started,closed = asyncio.Event(),asyncio.Event()
    class Stalled:
        async def open(self,url,headers):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                closed.set()
    job=asyncio.create_task(speech.verify_file(Stalled(), {'url':BASE+'a','_size':99999999}, BASE+'a'))
    await asyncio.wait_for(started.wait(), 2)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    await asyncio.wait_for(closed.wait(), 2)


def test_language_detection_uses_short_windows_and_no_transcript(monkeypatch):
    import faster_whisper.vad
    class Engine:
        def feature_extractor(self, samples):
            assert len(samples) == 8*speech.RATE
            return np.ones((80,800),dtype=np.float32)
        def encode(self, features):
            assert features.shape == (80,1200)
            return features
        def detect_language(self, encoded):
            return [[('<|en|>',.943),('<|fr|>',.03)]]
    engine = Engine()
    engine.model = engine
    monkeypatch.setattr(speech,'model',lambda:engine)
    monkeypatch.setattr(faster_whisper.vad,'get_speech_timestamps',
                        lambda *a,**kw:[{'start':0,'end':8*speech.RATE}])
    assert speech.classify(np.ones(speech.RATE*10,dtype=np.float32))==('en',.943)


@pytest.mark.asyncio
async def test_cancelled_inference_does_not_delay_other_providers(monkeypatch):
    import threading
    started,unblock=threading.Event(),threading.Event()
    seen = []
    def predict(samples, fragments):
        seen.append(samples[0])
        if samples[0]==1:
            started.set()
            unblock.wait(3)
        return ('en',.93)
    monkeypatch.setattr(speech,'classify',predict)
    task=asyncio.create_task(speech.identify(np.array([1.])))
    try:
        assert await asyncio.to_thread(started.wait,1)
        queued=asyncio.create_task(speech.identify(np.array([2.])))
        await asyncio.sleep(0)
        queued.cancel()
        with pytest.raises(asyncio.CancelledError):
            await queued
    finally:
        unblock.set()
        await task
    assert await speech.identify(np.array([3.]))==('en',.93)
    assert seen==[1,3]


@pytest.mark.asyncio
async def test_failed_audio_playlist_shared_by_multiple_resolutions_is_checked_once(monkeypatch):
    data=files(hls(rendition('en','English'),variant('UHD',size='3840x2160'),variant()))
    data['English.m3u8']=english_playlist('wrong')
    network=Media(data)
    monkeypatch.setattr(speech, 'decode', lambda data: data)
    monkeypatch.setattr(speech, 'classify', lambda clip, fragments: ('es',.98))
    with pytest.raises(ValueError,match='English'):
        await verification.probe(network,{'url':BASE+'master.m3u8'})
    assert network.calls.count('English.m3u8')==1


@pytest.mark.asyncio
async def test_rejected_muxed_variant_does_not_inflate_fallback_quality(monkeypatch):
    master=hls(rendition('en','English'),
               '#EXT-X-STREAM-INF:RESOLUTION=3840x2160,BANDWIDTH=8000000\nUHD.m3u8\n',variant())
    data=files(master)
    data['English.m3u8']=english_playlist('correct')
    data['UHD.m3u8']=english_playlist('bad')
    async def muxed(network,stream,target):
        stream.update(width=3840,height=2160)
    async def verify(network,stream,windows,init):
        if 'bad' in windows[0][0]:
            raise ValueError('No verified English audio')
    monkeypatch.setattr(verification,'verify_muxed',muxed)
    monkeypatch.setattr(speech,'verify_segments',verify)
    stream={'url':BASE+'master.m3u8'}
    await verification.probe(Media(data),stream)
    assert (stream['width'],stream['height'])==(1920,1080)


def test_windows_vary_by_source_and_stay_clear_of_titles_and_credits():
    a, b = 'https://first.example/film', 'https://second.example/film'
    positions = speech.positions(a)
    assert positions == speech.positions(a+'?session=abc')
    assert positions != speech.positions(b)
    assert len(positions) == 6 and min(positions) >= .1 and max(positions) <= .9
    starts = sorted(round(p * 240) for p in positions)
    assert all(y-x > speech.WINDOW_SECONDS for x,y in zip(starts, starts[1:]))
    timeline = [(f'{i}.ts', 5) for i in range(240)]
    assert verification.sample_windows(timeline,a) != verification.sample_windows(timeline,b)


@pytest.mark.asyncio
async def test_short_lines_combine_on_one_track_and_are_consumed_once(monkeypatch):
    import faster_whisper.vad
    spoken = []
    def language(samples):
        spoken.append(set(np.unique(samples)))
        return ('en',.96)
    monkeypatch.setattr(speech, 'language', language)
    monkeypatch.setattr(faster_whisper.vad, 'get_speech_timestamps',
                        lambda samples, **kw: [{'start':0, 'end':int(1.6*speech.RATE)}] if samples[0] else [])
    monkeypatch.setattr(speech, 'decode', lambda data: np.full(10*speech.RATE, data[0], dtype=np.float32))
    files = {f'{i}.ts':bytes([i]) for i in range(5)}
    windows = [[BASE+f'{i}.ts'] for i in (1,0,2,3,4)]
    stream = {'url':BASE+'film.m3u8'}
    with pytest.raises(ValueError,match='English'):
        await speech.verify_segments(Media(files),stream,windows[:-1])
    assert spoken==[{1,2}]
    with pytest.raises(ValueError,match='English'):
        await speech.verify_segments(Media(files),stream,[windows[-1]])
    assert spoken==[{1,2}]
    await speech.verify_segments(Media(files),stream,windows)
    assert spoken==[{1,2},{1,2},{3,4}]


@pytest.mark.asyncio
async def test_failed_range_stops_decoder_without_repeating_provider_requests():
    class Broken:
        remaining, requests = speech.MAX_BYTES, speech.MAX_REQUESTS
        calls = 0
        async def fetch(self, *args):
            self.calls += 1
            raise ValueError('Audio segment unavailable')
    budget = Broken()
    reader = speech.RangeReader(budget, BASE+'film.mp4', 1024)
    assert await asyncio.to_thread(reader.read, 100) == b''
    assert reader.closed
    assert await asyncio.to_thread(reader.read, 100) == b''
    assert budget.calls == 1


@pytest.mark.asyncio
async def test_range_reader_uses_small_header_and_larger_sequential_reads():
    class Ranges:
        remaining, requests = speech.MAX_BYTES, speech.MAX_REQUESTS
        calls = []
        async def fetch(self, url, size, position):
            self.calls.append((position, size))
            return b'x'*size
    budget = Ranges()
    reader = speech.RangeReader(budget, BASE+'film.mp4', 10**9)
    assert len(await asyncio.to_thread(reader.read, 32768)) == 32768
    reader.seek(100_000_000)
    for _ in range(64):
        assert len(await asyncio.to_thread(reader.read, 32768)) == 32768
    assert budget.calls == [(0, 128*1024), (100_000_000, 2*1024*1024)]
    reader.close()
