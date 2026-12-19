import asyncio
from urllib.parse import urlsplit
import pytest
from fastapi import Request
from verification import probe
from relay import Relay
from feeds import eligibility

BASE='https://cdn.example/'
MASTER=b'''#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="sound",LANGUAGE="en",DEFAULT=YES,NAME="English",URI="audio.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=2000,AUDIO="sound"
high.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=1000,AUDIO="sound"
low.m3u8
'''


def english_master(child, size='1920x1080'):
    return (b'#EXTM3U\n'+MASTER.splitlines()[1]+b'\n'+
            f'#EXT-X-STREAM-INF:BANDWIDTH=1000,AUDIO="sound",RESOLUTION={size}\n{child}\n'.encode())


def playlist(prefix):
    return ('#EXTM3U\n'+''.join(f'#EXTINF:4,\n{prefix}{i}.ts\n' for i in range(14))).encode()


class Network:
    def __init__(self, failures=()):
        self.files={'master.m3u8':MASTER,'high.m3u8':playlist('high'),
                    'low.m3u8':playlist('low'),'audio.m3u8':playlist('audio')}
        self.failures=set(failures);self.opened=[];self.closed=[]

    async def read(self,url,*args,**kwargs):
        return self.files[urlsplit(url).path.lstrip('/')],url

    async def open(self,url,headers):
        network=self;path=urlsplit(url).path.lstrip('/')
        class Response:
            status=403 if path in network.failures else 200
            headers={'Content-Type':'application/vnd.apple.mpegurl' if path.endswith('m3u8') else 'video/mp2t'}
            def __init__(self):self.url=url;self.content=self
            async def read(self,count):return network.files.get(path,b'G'+b'x'*2048)[:count]
            def close(self):network.closed.append(url)
        self.opened.append(url)
        return Response()


@pytest.mark.asyncio
async def test_audio_failure_cannot_pass_video_comparison(english_dialogue):
    network=Network(['audio0.ts'])
    with pytest.raises(ValueError,match='Audio segment unavailable'):
        await probe(network,{'url':BASE+'master.m3u8'})
    assert len(network.opened)==len(network.closed)


@pytest.mark.asyncio
async def test_later_segment_eight_is_checked(english_dialogue):
    with pytest.raises(ValueError,match='Later media segment unavailable'):
        network=Network(['low8.ts'])
        network.files['master.m3u8']=english_master('low.m3u8')
        await probe(network,{'url':BASE+'master.m3u8'})


@pytest.mark.asyncio
async def test_relay_only_advertises_verified_variant_and_audio(english_dialogue):
    network=Network(['high8.ts']);stream={'url':BASE+'master.m3u8'}
    await probe(network,stream)
    assert 'high.m3u8' not in stream['_hls_manifests'][stream['url']]
    assert 'low.m3u8' in stream['_hls_manifests'][stream['url']]
    assert 'audio.m3u8' in stream['_hls_manifests'][stream['url']]
    relay=Relay(None);result=relay.create('test',stream,'http://proxy')
    sid,rid=urlsplit(result['url']).path.split('/')[2:4]
    request=Request({'type':'http','method':'GET','scheme':'http','server':('proxy',80),'path':'/relay', 'headers':[]})
    response=await relay.serve(sid,rid,'master.m3u8',request)
    assert response.status_code==200 and b'http://proxy/relay/' in response.body
    assert relay.active==0
    targets=[x[0] for x in relay.sessions[sid].resources.values()]
    assert BASE+'low.m3u8' in targets and BASE+'audio.m3u8' in targets
    assert BASE+'high.m3u8' not in targets


def test_unspecified_language_is_verified_but_explicit_non_english_is_held():
    base={'id':'x','name':'Test','resources':['stream'],'types':['movie']}
    assert eligibility(base)[0]=='queued'
    assert eligibility({**base,'language':'fr'})[0]=='language_pending'
    assert eligibility({**base,'description':'English and French streams'})[0]=='queued'
    assert eligibility({**base,'name':'OnlyPorn'})[0]=='out_of_scope'
    assert eligibility({**base,'name':'Adult Addon'})[0]=='out_of_scope'


def test_upstream_status_reason_is_safe_and_visible():
    from discovery import safe_error
    assert safe_error(ValueError('Audio segment unavailable (HTTP 403)'))=='Audio segment unavailable (HTTP 403)'
    assert 'secret' not in safe_error(ValueError('HTTP 403 https://host.example/secret'))


@pytest.mark.asyncio
async def test_same_provider_alternatives_are_retained():
    from comparison import Comparisons
    class Providers:
        async def resolve(self,*args):return [{'_audio_language':'en','url':BASE+name} for name in ('first.mp4','second.mp4')]
    async def measure(*args):return {'score':1,'response_ms':1,'sample_mbps':1}
    jobs=Comparisons(None,Providers(),Relay(None),measure_fn=measure)
    key=jobs.start({},[{'id':'one','name':'One'}],'http://proxy')
    await jobs.jobs[key]['task']
    streams=jobs.snapshot(key)['streams']
    assert len(streams)==2 and streams[0]['url']!=streams[1]['url']


def finished(prefix,count,seconds):
    return ('#EXTM3U\n'+''.join(f'#EXTINF:{seconds},\n{prefix}{i}.ts\n' for i in range(count))+'#EXT-X-ENDLIST\n').encode()


@pytest.mark.asyncio
async def test_adverts_and_trailers_are_too_short_for_a_programme(english_dialogue):
    network=Network();network.files['advert.m3u8']=finished('advert',6,5)
    with pytest.raises(ValueError,match='too short'):await probe(network,{'url':BASE+'advert.m3u8'})
    network.files['episode.m3u8']=finished('episode',14,200)
    network.files['master.m3u8']=english_master('episode.m3u8')
    await probe(network,{'url':BASE+'master.m3u8'})
    # Live playlists have no fixed length.
    network.files['live.m3u8']=finished('live',2,5)
    await probe(network,{'url':BASE+'live.m3u8','live':True})


@pytest.mark.asyncio
async def test_short_dash_and_small_progressive_files_are_rejected(monkeypatch):
    class Single:
        def __init__(self,body,headers):self.body,self.headers=body,headers
        async def read(self,url,*a,**kw):return self.body,url
        async def open(self,url,headers):
            outer=self
            class Response:
                status=206;headers=outer.headers
                def __init__(self):self.url=url;self.content=self
                async def read(self,count):return outer.body[:count]
                def close(self):pass
            return Response()
    mpd=b'<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT45S"><Period/></MPD>'
    with pytest.raises(ValueError,match='too short'):
        await probe(Single(mpd,{'Content-Type':'application/dash+xml'}),{'url':BASE+'trailer.mpd'})
    with pytest.raises(ValueError,match='too small'):
        await probe(Single(b'\x00'*2048,{'Content-Type':'video/mp4','Content-Range':'bytes 0-1023/2500000'}),{'url':BASE+'signin.mp4'})
    async def english_file(network,stream,target):
        assert stream['_size'] == 900000000
    monkeypatch.setattr('speech.verify_file',english_file)
    assert await probe(Single(b'\x00'*2048,{'Content-Type':'video/mp4','Content-Range':'bytes 0-1023/900000000'}),{'url':BASE+'film.mp4'})==[BASE+'film.mp4']


@pytest.mark.asyncio
async def test_mislabelled_segments_are_judged_by_their_bytes(english_dialogue):
    ts=bytes([0x47])+bytes(187)
    network=Network();network.files.update({f'{kind}{i}.ts':ts*8 for kind in ('low','audio') for i in range(14)})
    class Labelled(Network):
        async def open(self,url,headers):
            response=await super().open(url,headers);response.headers={'Content-Type':'text/html'};return response
    labelled=Labelled();labelled.files.update(network.files)
    labelled.files['master.m3u8']=english_master('low.m3u8')
    await probe(labelled,{'url':BASE+'master.m3u8'})
    labelled.files['low5.ts']=b'<html>blocked</html>'
    with pytest.raises(ValueError,match='was not media'):await probe(labelled,{'url':BASE+'master.m3u8'})


@pytest.mark.asyncio
async def test_relay_strips_disguised_image_header():
    ts=bytes([0x47])+bytes(187)
    body=b'\x89PNG\r\n\x1a\n'+bytes(80)+ts*6
    class Upstream:
        status=200;headers={'Content-Type':'image/png','Content-Length':str(len(body))};url=BASE+'seg.html'
        def __init__(self):self.content=self;self.data=body
        async def read(self,n):
            value,self.data=self.data[:n],self.data[n:];return value
        async def iter_chunked(self,n):
            while self.data:yield await self.read(n)
        def close(self):pass
    class Net:
        async def open(self,url,headers,method='GET'):return Upstream()
    relay=Relay(Net());result=relay.create('vod',{'_audio_language':'en','url':BASE+'seg.html'},'http://proxy')
    sid,rid=urlsplit(result['url']).path.split('/')[2:4]
    request=Request({'type':'http','method':'GET','scheme':'http','server':('proxy',80),'path':'/relay','headers':[]})
    response=await relay.serve(sid,rid,'seg.html',request)
    data=b''.join([chunk async for chunk in response.body_iterator])
    assert data==ts*6 and response.headers['content-type']=='video/mp2t' and 'content-length' not in response.headers


@pytest.mark.asyncio
async def test_dash_segments_are_not_judged_as_progressive_files(english_dialogue):
    mpd=b'''<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT43M"><Period>
<AdaptationSet contentType="audio" lang="en"><Representation id="a"><BaseURL>audio.m4s</BaseURL></Representation></AdaptationSet>
<AdaptationSet contentType="video"><Representation id="v" bandwidth="1"><SegmentList><SegmentURL media="seg1.m4s"/></SegmentList></Representation></AdaptationSet></Period></MPD>'''
    class Net:
        async def read(self,url,*a,**kw):return mpd,url
        async def open(self,url,headers):
            manifest=url.endswith('.mpd')
            class Response:
                status=206;headers={'Content-Type':'application/dash+xml'} if manifest else {'Content-Type':'video/mp4','Content-Range':'bytes 0-1023/2000000'}
                def __init__(self):self.url=url;self.content=self
                async def read(self,count):return (mpd if manifest else b'\x00\x00\x00\x18styp'+bytes(2000))[:count]
                def close(self):pass
            return Response()
    assert await probe(Net(),{'url':BASE+'episode.mpd'})==[BASE+'seg1.m4s']


SIZED=b'''#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="sound",LANGUAGE="en",URI="audio.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=3000,RESOLUTION=1280x720,AUDIO="sound"
low.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=2000,RESOLUTION=1920x800,AUDIO="sound"
high.m3u8
'''


@pytest.mark.asyncio
async def test_comparison_prefers_a_1080p_variant_over_a_bigger_720p_one(english_dialogue):
    network=Network();network.files['sized.m3u8']=SIZED
    stream={'url':BASE+'sized.m3u8'}
    await probe(network,stream,full_hd=True)
    assert (stream['width'],stream['height'])==(1920,800)
    assert 'high.m3u8' in stream['_hls_manifests'][stream['url']] and 'low.m3u8' not in stream['_hls_manifests'][stream['url']]
    # Manual selection and daily verification use the same quality order.
    plain={'url':BASE+'sized.m3u8'}
    await probe(network,plain)
    assert (plain['width'],plain['height'])==(1920,800)


@pytest.mark.asyncio
async def test_a_720p_only_master_still_passes_with_its_size_recorded(english_dialogue):
    network=Network();network.files['small.m3u8']=english_master('low.m3u8','1280x720')
    stream={'url':BASE+'small.m3u8'}
    await probe(network,stream,full_hd=True)
    assert stream['height']==720
    unsized={'url':BASE+'master.m3u8'}
    await probe(Network(),unsized,full_hd=True)
    assert 'height' not in unsized


@pytest.mark.asyncio
async def test_dash_records_the_largest_video_size(english_dialogue):
    mpd=b'''<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT43M"><Period>
<AdaptationSet contentType="audio" lang="en"><Representation id="a"><BaseURL>audio.m4s</BaseURL></Representation></AdaptationSet>
<AdaptationSet mimeType="video/mp4"><Representation id="v1" bandwidth="1" width="1280" height="720"><SegmentList><SegmentURL media="seg1.m4s"/></SegmentList></Representation>
<Representation id="v2" bandwidth="2" width="1920" height="1080"><SegmentList><SegmentURL media="seg2.m4s"/></SegmentList></Representation></AdaptationSet></Period></MPD>'''
    class Net:
        async def read(self,url,*a,**kw):return mpd,url
        async def open(self,url,headers):
            manifest=url.endswith('.mpd')
            class Response:
                status=206;headers={'Content-Type':'application/dash+xml'} if manifest else {'Content-Type':'video/mp4','Content-Range':'bytes 0-1023/2000000'}
                def __init__(self):self.url=url;self.content=self
                async def read(self,count):return (mpd if manifest else b'\x00\x00\x00\x18styp'+bytes(2000))[:count]
                def close(self):pass
            return Response()
    stream={'url':BASE+'film.mpd'}
    await probe(Net(),stream,full_hd=True)
    assert (stream['width'],stream['height'])==(1920,1080) and stream['mime']=='application/dash+xml'
