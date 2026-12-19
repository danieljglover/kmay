"""End-to-end VOD checks with synthetic manifests and local media only."""
import asyncio
import json
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import unquote, urlsplit

import pytest
from fastapi import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from comparison import Comparisons
from feeds import eligibility
from providers import Providers
from relay import Relay
from verification import probe

BASE = 'https://media.example/'
HAPPY = {'type': 'movie', 'id': 'tt0116483', 'tmdb_id': '9614'}
CATCHING_FIRE = {'type': 'movie', 'id': 'tt1951264', 'tmdb_id': '101299'}
ADDON = {'id': 'addon-test', 'name': 'Test', 'manifest': BASE+'manifest.json'}
REQUEST = Request({'type':'http', 'method':'GET', 'scheme':'http', 'server':('proxy',80), 'path':'/relay', 'headers':[]})


class Response:
    def __init__(self, url, data, status=200):
        self.url, self.data, self.status = url, data, status
        self.content, self.closed = self, False
        self.headers = {'Content-Type': 'application/octet-stream'}

    async def read(self, count):
        chunk, self.data = self.data[:count], self.data[count:]
        return chunk

    def close(self):
        self.closed = True


class Media:
    def __init__(self, files=None, failures=()):
        self.files = files or {}
        self.failures = failures
        self.calls, self.responses = [], []

    async def read(self, url, *args, **kwargs):
        path = unquote(urlsplit(url).path[1:])
        self.calls.append(path)
        return self.files[path], url

    async def open(self, url, headers, method='GET'):
        path = unquote(urlsplit(url).path[1:])
        self.calls.append(path)
        data = self.files.get(path, (b'G'+bytes(187))*32)
        response = Response(url, data, 403 if path in self.failures else 200)
        self.responses.append(response)
        return response


def playlist(name):
    return f'#EXTM3U\n#EXTINF:300,\n{name}.ts\n#EXT-X-ENDLIST\n'.encode()


def rendition(lang, name, group='dub', default='NO'):
    return (f'#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="{group}",NAME="{name}",LANGUAGE="{lang}",'
            f'DEFAULT={default},AUTOSELECT={default},URI="{name}.m3u8"\n')


def variant(name='film', group='dub', size='1920x1080', bandwidth=4000000):
    return f'#EXT-X-STREAM-INF:BANDWIDTH={bandwidth},RESOLUTION={size},AUDIO="{group}"\n{name}.m3u8\n'


def hls(*lines):
    return ('#EXTM3U\n'+''.join(lines)).encode()


def files(master):
    return {'master.m3u8': master, **{name+'.m3u8': playlist(name) for name in
             ('film','French','English','British','American','Hindi','UHD','Spanish','backup')}}


async def relayed(network, stream):
    relay = Relay(network)
    result = relay.create('test', stream, 'http://proxy')
    sid, rid, tail = urlsplit(result['url']).path.split('/')[2:]
    response = await relay.serve(sid, rid, tail, REQUEST)
    assert response.status_code == 200
    assert BASE.encode() not in response.body
    return result, response.body.decode()


@pytest.mark.asyncio
@pytest.mark.parametrize('lang', ['en-GB','en_US','eng','English','EN','en-AU'])
async def test_english_hls_is_the_only_default_even_if_foreign_was_default(lang, english_dialogue):
    master = hls(rendition('fr', 'French', default='YES'), rendition(lang, 'English'),
                 '#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="s",NAME="French",LANGUAGE="fr",URI="subs.vtt"\n',
                 variant())
    network, stream = Media(files(master)), {'url':BASE+'master.m3u8'}
    await probe(network, stream)
    assert 'French.m3u8' not in network.calls
    assert 'English.ts' in network.calls
    result, manifest = await relayed(network, stream)
    assert result['audio_language'] == 'en'
    assert 'French.m3u8' not in manifest and 'English.m3u8' in manifest
    assert 'subs.vtt' in manifest
    assert 'DEFAULT=YES' in manifest and 'AUTOSELECT=YES' in manifest


@pytest.mark.asyncio
@pytest.mark.parametrize('lang,name', [('fr','French'),('uk','English'),('und','Unknown'),('es','English'),('mul','Multi')])
async def test_ineligible_audio_never_spends_a_segment_or_sample_slot(lang, name):
    master = hls(rendition(lang, name, default='YES'), variant())
    network = Media(files(master))
    with pytest.raises(ValueError, match='English'):
        await probe(network, {'url':BASE+'master.m3u8', 'name':'English subtitles'})
    assert set(network.calls) == {'master.m3u8'}


@pytest.mark.asyncio
async def test_happy_gilmore_skips_non_english_4k_and_retries_another_english_track(english_dialogue):
    master = hls(rendition('hi', 'Hindi', 'hi', 'YES'), rendition('en-US', 'American', default='YES'),
                 rendition('en-GB','British'), variant('UHD','hi','3840x2160',9500000), variant())
    data = files(master)
    data['stream/movie/'+HAPPY['id']+'.json'] = json.dumps({'streams':[
        {'url': BASE+'dub.mp4', 'title':'Happy Gilmore 4K', 'audioLanguage':'hi', 'subtitles':[{'lang':'eng'}]},
        {'url': BASE+'master.m3u8', 'name':'Happy Gilmore'}]}).encode()
    network = Media(data, failures=['British.ts'])
    jobs = Comparisons(network, Providers(network, [ADDON]), Relay(network))
    key = jobs.start(HAPPY, [{'id':ADDON['id'],'name':'Test'}], 'http://proxy')
    await jobs.jobs[key]['task']
    result = jobs.snapshot(key)
    assert result['working'] == 1 and result['streams'][0]['resolution'] == '1080p'
    assert result['streams'][0]['audio_language'] == 'en' and not result['fallback']
    assert not {'dub.mp4','Hindi.m3u8','UHD.m3u8'}.intersection(network.calls)
    assert network.calls.index('British.ts') < network.calls.index('American.ts')
    assert all(r.closed for r in network.responses)


@pytest.mark.asyncio
async def test_catching_fire_foreign_only_cannot_win_or_be_an_alternative():
    master = hls(rendition('es','Spanish',default='YES'), variant(size='1280x720'))
    data = files(master)
    data['stream/movie/'+CATCHING_FIRE['id']+'.json'] = json.dumps({'streams':[
        {'url':BASE+'master.m3u8', 'name':'Catching Fire MULTI English subs'}]}).encode()
    network = Media(data)
    jobs = Comparisons(network, Providers(network, [ADDON]), Relay(network))
    key = jobs.start({**CATCHING_FIRE, 'buffer_test':True}, [{'id':ADDON['id'],'name':'Test'}], 'http://proxy')
    await jobs.jobs[key]['task']
    result = jobs.snapshot(key)
    assert result['streams'] == result['fallback'] == result['buffer'] == []
    assert result['working'] == 0 and result['best'] is None
    assert 'English' in result['providers'][0]['reason']
    assert not any(p.endswith('.ts') for p in network.calls)


@pytest.mark.asyncio
async def test_quality_is_ranked_before_bandwidth_among_verified_english_variants(english_dialogue):
    master = hls(rendition('eng','English'), variant(bandwidth=9500000), variant('UHD','dub','3840x1600',5000000))
    network, stream = Media(files(master)), {'url':BASE+'master.m3u8'}
    await probe(network, stream, full_hd=True)
    assert (stream['width'],stream['height']) == (3840,1600)
    assert 'film.m3u8' not in network.calls and 'UHD.ts' in network.calls


@pytest.mark.asyncio
async def test_language_filter_is_applied_before_provider_result_limits():
    raw = [{'url':BASE+f'{i}.mp4', 'language':'fr', 'name':'MULTI', 'title':'English subtitles'} for i in range(14)]
    raw += [{'url':BASE+'hindi.mp4','description':'Hindi dubbed, English subtitles'},
            {'url':BASE+'other.mp4','behaviorHints':{'filename':'Catching.Fire.1080p.RUS.mkv'}},
            {'url':BASE+'best.m3u8','audioLanguages':['fr','en-GB'],'title':'2160p'}]
    network = Media({'stream/movie/'+CATCHING_FIRE['id']+'.json':json.dumps({'streams':raw}).encode()})
    streams = await Providers(network,[ADDON]).resolve(ADDON['id'],CATCHING_FIRE)
    assert [s['url'] for s in streams] == [BASE+'best.m3u8']


def test_declared_foreign_languages_beat_english_subtitle_or_multi_claims():
    manifest = {'id':'id','name':'Multilingual','resources':['stream'],'types':['movie']}
    for language in ('uk','ja','spa','fr-CA','ru','hi','de'):
        assert eligibility({**manifest,'languages':[language],'description':'English subtitles'})[0] == 'language_pending'
    assert eligibility({**manifest,'languages':['de','en-GB']})[0] == 'queued'


@pytest.mark.asyncio
@pytest.mark.skipif(not shutil.which('ffprobe') or not shutil.which('ffmpeg'), reason='Requires ffmpeg and ffprobe')
@pytest.mark.parametrize('langs,accepted', [(('eng',), True), (('spa',),False), (('fra','eng'),False), (('und',),False)])
@pytest.mark.parametrize('mux', ['mp4','mpegts'])
async def test_muxed_media_requires_unambiguous_container_audio(tmp_path, langs, accepted, mux):
    clip = tmp_path/'clip'
    args = ['ffmpeg', '-v', 'error', '-f','lavfi','-i','color=black:s=360x240:d=1',
            '-f','lavfi','-i','sine=d=1','-map','0:v']
    for _ in langs:
        args.extend(['-map','1:a'])
    for i, lang in enumerate(langs):
        args.extend([f'-metadata:s:a:{i}', 'language='+lang])
    if mux=='mp4':
        args.extend(['-movflags','+faststart'])
    subprocess.run([*args,'-c:a','aac','-c:v','libx264','-f',mux,str(clip)],check=True)
    data = clip.read_bytes()
    path = 'mux.m3u8' if mux=='mpegts' else 'film.mp4'
    network = Media({'film.mp4':data,'mux.m3u8':playlist('mux'),'mux.ts':data})
    stream = {'url':BASE+path, 'name':'English', 'subtitles':[{'lang':'eng'}]}
    # Even an English language tag on a tone cannot stand in for spoken dialogue.
    from resolution import inspect
    import audio
    info = await inspect(data)
    if accepted or langs == ('und',):
        audio.require_single_track(info['audio_languages'])
    else:
        with pytest.raises(ValueError, match='English'):
            audio.require_single_track(info['audio_languages'])
    with pytest.raises(ValueError, match='English'):
        await probe(network, stream)
    assert all(r.closed for r in network.responses)


DASH = b'''<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"><Period>
<AdaptationSet contentType="audio" lang="fr"><Representation id="fr"><BaseURL>french.m4s</BaseURL></Representation></AdaptationSet>
<AdaptationSet mimeType="video/mp4"><SegmentTemplate media="video-$RepresentationID$-$Number$.m4s"/>
<Representation id="low" width="1280" height="720"/><Representation id="high" width="1920" height="1080"/></AdaptationSet>
<AdaptationSet mimeType="audio/mp4" lang="en-GB"><SegmentTemplate media="english-$Number$.m4s" initialization="english-init.m4s"/>
<Representation id="en" bandwidth="128000"/></AdaptationSet>
<AdaptationSet contentType="text" lang="es"><Representation id="sub"><BaseURL>spanish.vtt</BaseURL></Representation></AdaptationSet>
</Period></MPD>'''


@pytest.mark.asyncio
async def test_dash_pins_only_tested_english_audio_and_best_video_with_subtitles(english_dialogue):
    network, stream = Media({'film.mpd':DASH}), {'url':BASE+'film.mpd'}
    assert await probe(network,stream) == [BASE+'video-high-1.m4s']
    assert {'english-init.m4s','english-1.m4s'} <= set(network.calls)
    assert 'french.m4s' not in network.calls
    network.files.clear()
    result, manifest = await relayed(network,stream)
    assert result['audio_language']=='en'
    assert 'french.m4s' not in manifest and 'lang="fr"' not in manifest
    assert 'lang="en-GB"' in manifest and 'spanish.vtt' in manifest
    assert 'id="high"' in manifest and 'id="low"' not in manifest
    assert all(r.closed for r in network.responses)


@pytest.mark.asyncio
async def test_dash_needs_english_in_every_period_and_rejects_broken_audio():
    foreign = DASH.replace(b'en-GB',b'es')
    for mpd in (foreign, DASH.replace(b'</MPD>',foreign[foreign.index(b'<Period>'):])):
        network = Media({'film.mpd':mpd})
        with pytest.raises(ValueError, match='English'):
            await probe(network,{'url':BASE+'film.mpd'})
        assert not any(p.endswith('.m4s') for p in network.calls)
    network = Media({'film.mpd':DASH},failures=['english-1.m4s'])
    with pytest.raises(ValueError, match='Audio'):
        await probe(network,{'url':BASE+'film.mpd'})
    assert 'french.m4s' not in network.calls


@pytest.mark.asyncio
async def test_4k_beats_a_faster_1080p_sample_and_foreign_does_not_reach_testing():
    tested = []
    class Sources:
        async def resolve(self, key, title):
            return [{'url':BASE+'french.mp4','foreign':True},
                    {'url':BASE+'hd.mp4','width':1920,'height':1080},
                    {'url':BASE+'uhd.mp4','width':3840,'height':2160}]
    async def sample(network,stream):
        stream['_audio_language']='en'
        tested.append(stream['url'])
        score = 10 if 'uhd' in stream['url'] else 50
        return {'score':score,'response_ms':50,'sample_mbps':score}
    jobs = Comparisons(None,Sources(),Relay(None),measure_fn=sample)
    key = jobs.start(HAPPY,[{'id':'one','name':'One'}],'http://proxy')
    await jobs.jobs[key]['task']
    assert BASE+'french.mp4' not in tested
    assert [s['resolution'] for s in jobs.snapshot(key)['streams']]==['4K','1080p']


@pytest.mark.asyncio
async def test_manual_addon_cannot_keep_an_old_success_after_declaring_only_spanish(tmp_path, monkeypatch):
    import health
    from store import Store
    manifest = {'id':'addon-test','name':'Test','resources':['stream'],'types':['movie'],'languages':['es']}
    network = Media({'manifest.json':json.dumps(manifest).encode()})
    store = Store(tmp_path/'state.db')
    providers = Providers(network,[dict(ADDON,managed_by='manual')])
    health.save_health(store,ADDON['id'],'movie')
    class Discovery:
        def candidates(self):
            return [ADDON]
    real_check = health.check_provider
    async def addons_only(network, providers, store, key, kinds):
        if key == ADDON['id']:
            await real_check(network, providers, store, key, kinds)
    monkeypatch.setattr(health,'check_provider',addons_only)
    try:
        await health.refresh_health(network, providers, store, Discovery())
        assert not health.allowed(store.get('health')[ADDON['id']],'movie')
        assert store.get('candidate_states')[ADDON['id']]['status'] == 'language_pending'
        assert await providers.resolve(ADDON['id'],HAPPY) == []
        assert network.calls == ['manifest.json']
        assert store.get('addons')[0]['manifest']==ADDON['manifest']
    finally:
        store.close()


@pytest.mark.asyncio
async def test_manual_resolve_uses_highest_verified_english_and_skips_unverified(tmp_path,monkeypatch, english_dialogue):
    import main
    from store import Store
    data = files(hls(rendition('es','Spanish'), variant()))
    data['first.m3u8'] = hls(rendition('eng','English'), variant())
    data['second.m3u8'] = hls(rendition('en','English'), variant('UHD','dub','3840x2160'))
    data['stream/movie/'+HAPPY['id']+'.json'] = json.dumps({'streams':[
        {'url':BASE+path} for path in ('master.m3u8','first.m3u8','second.m3u8','unknown.mp4')]}).encode()
    network = Media(data)
    store = Store(tmp_path/'db')
    for name, value in dict(store=store,network=network,providers=Providers(network,[ADDON]),relay=Relay(network)).items():
        monkeypatch.setattr(main,name,value)
    try:
        result = await main.resolve(main.Resolve(**HAPPY,provider_id=ADDON['id']),REQUEST)
        assert [s['url'].split('/')[-1] for s in result['streams']] == ['second.m3u8','first.m3u8']
        assert all(s['audio_language']=='en' for s in result['streams'])
        assert 'Spanish.m3u8' not in network.calls
        assert BASE not in json.dumps(result)
    finally:
        store.close()


@pytest.mark.asyncio
async def test_early_finish_has_no_way_to_relay_a_rejected_language():
    class Sources:
        async def resolve(self, key, title):
            if key=='never':
                await asyncio.Event().wait()
            return [{'url':BASE+'master.m3u8'}]
    network = Media(files(hls(rendition('fr','French'),variant())))
    jobs = Comparisons(network, Sources(), Relay(network))
    key = jobs.start(HAPPY,[{'id':n,'name':n} for n in ('foreign','never')],'http://proxy')
    async with asyncio.timeout(2):
        while jobs.snapshot(key)['providers'][0]['state'] not in ('unavailable', 'ready'):
            await asyncio.sleep(0)
    result = await jobs.stop(key)
    assert result['streams']==result['fallback']==[]
    assert result['working']==0


@pytest.mark.asyncio
async def test_speed_test_accepts_valid_ts_payload_despite_text_mime_but_rejects_html():
    from comparison import measure
    class Mislabelled(Media):
        async def open(self,*args):
            response=await super().open(*args)
            response.headers['Content-Type']='text/vnd.trolltech.linguist'
            return response
    network = Mislabelled()
    stream = {'url':BASE+'master.m3u8'}
    result = await measure(network, stream, [BASE+'video.ts'])
    assert result['sample_mbps'] > 0
    network.files['video.ts'] = b'<html>Invalid</html>'*200
    with pytest.raises(ValueError, match='not media'):
        await measure(network,stream,[BASE+'video.ts'])
    assert all(r.closed for r in network.responses)


def test_relay_refuses_unverified_vod_even_when_caller_supplies_an_english_label():
    relay = Relay(None)
    for label in ({}, {'audio_language':'en'}, {'_audio_language':'es'}, {'language':'English','_dialogue_free': True}):
        with pytest.raises(ValueError,match='English'):
            relay.create('addon',{'url':BASE+'film.mp4',**label},'http://proxy')
    assert not relay.sessions


@pytest.mark.asyncio
async def test_confirmed_source_does_not_keep_an_earlier_streams_rejection(english_dialogue):
    master = hls(rendition('en','English'), variant())
    data = files(master)
    data['first.m3u8'] = hls(rendition('es','Spanish'), variant(size='3840x2160'))
    data['stream/movie/'+HAPPY['id']+'.json'] = json.dumps({'streams':[
        {'url':BASE+'first.m3u8','title':'4K'}, {'url':BASE+'master.m3u8','title':'1080p'}]}).encode()
    network = Media(data)
    jobs = Comparisons(network, Providers(network,[ADDON]), Relay(network))
    key = jobs.start(HAPPY,[{'id':ADDON['id'],'name':'Test'}],'http://proxy')
    await jobs.jobs[key]['task']
    row = jobs.snapshot(key)['providers'][0]
    assert row['state']=='ready' and 'reason' not in row


@pytest.mark.asyncio
async def test_explicit_foreign_sources_do_not_consume_the_shortlist():
    streams = [{'url':BASE+str(i)+'.mp4','title':'Hindi dubbed'} for i in range(51)]
    streams += [{'url':BASE+'ours.mp4','title':'Happy Gilmore 2160p English'}]
    network = Media({'stream/movie/'+HAPPY['id']+'.json':json.dumps({'streams':streams}).encode()})
    offers = await Providers(network,[ADDON]).resolve(ADDON['id'],HAPPY)
    assert [s['url'] for s in offers]==[BASE+'ours.mp4']


@pytest.mark.parametrize('name', ['English subtitles','English CC','English / French','English Subbed'])
def test_subtitle_names_and_ambiguous_names_are_not_audio_evidence(name):
    import audio
    assert not audio.english_track(None,name)


@pytest.mark.asyncio
async def test_dash_broken_best_representation_does_not_keep_its_quality_claim(english_dialogue):
    data=DASH.replace(b'mimeType="video/mp4"',b'mimeType="video/mp4" maxHeight="1080" maxWidth="1920"')
    network=Media({'film.mpd':data},failures=['video-high-1.m4s'])
    stream={'url':BASE+'film.mpd'}
    await probe(network, stream)
    assert (stream['width'],stream['height']) == (1280,720)
    assert b'id="high"' not in stream['_dash_manifest'][1]


@pytest.mark.asyncio
async def test_old_manual_provider_language_state_is_applied_before_any_lookup(tmp_path):
    import main
    from store import Store
    store = Store(tmp_path/'state.db')
    try:
        store.put('addons',[ADDON])
        store.put('candidate_states',{ADDON['id']:{'status':'language_pending'}})
        network=Media()
        providers=Providers(network,main.load_addons(store, tmp_path/'addons.json'))
        assert await providers.resolve(ADDON['id'],HAPPY)==[]
        assert not network.calls
    finally:
        store.close()
