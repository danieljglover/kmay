"""Champagne-listed live sources: Streamfree, zlive, DaddyLive and i.mjh.nz channel data."""
import asyncio
import gzip
import json
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from fastapi import Request
from live import Live, parse_streamfree, parse_zlive, parse_daddylive, parse_mjh
from relay import Relay
from store import Store
from test_pngts import wrap

NOW=1793230000


def test_streamfree_fixtures_and_always_on_streams():
    feed={'streams':{'soccer':[{'stream_key':'cf-montréal-vs-charlotte-fc','name':'CF Montréal vs Charlotte FC','match_timestamp':NOW-600,'auto_created':True,'league':'MLS'}],
                     'racing':[{'stream_key':'skyf1','name':'Sky Sports F1','match_timestamp':NOW-90*86400,'auto_created':False}],
                     'hockey':[{'stream_key':'later','name':'Later','match_timestamp':NOW+86400,'auto_created':True},
                               {'stream_key':'../bad','name':'Bad'}]}}
    items={e['key']:e for e in parse_streamfree(json.dumps(feed).encode(),'streamfree','https://strmfree.st/streams',NOW)}
    assert set(items)=={'cf-montréal-vs-charlotte-fc','skyf1','later'}
    assert items['cf-montréal-vs-charlotte-fc']['live'] and items['cf-montréal-vs-charlotte-fc']['sport']=='football'
    # Hand-made 24/7 streams have no fixture time, so they stay listed as live today.
    assert items['skyf1']['start']==0 and items['skyf1']['live'] and items['skyf1']['sport']=='motor-sports'
    assert not items['later']['live'] and items['later']['base']=='https://strmfree.st'


def test_zlive_keeps_uk_channels_only():
    feed=[{'id':'bbc-one','name':'BBC One London','flag':'gb'},{'id':'sky-sports-f1','name':'Sky Sports F1 FHD','flag':'gb','region':'UK','sport':'F1'},
          {'id':'sky-f1','name':'Sky Sports F1','flag':'','sport':'Sports'},{'id':'skynews','name':'Sky News','flag':''},
          {'id':'bbca','name':'BBC America','flag':'us'},{'id':'nz1','name':'Sky Sport 1 NZ','flag':''},{'id':'x','name':'z[broken]','flag':'gb'}]
    channels={c['name']:c for c in parse_zlive(json.dumps(feed).encode(),'zlive','https://iptv.zlive.st/channels.json')}
    assert set(channels)=={'BBC One London','Sky Sports F1','Sky News'}
    assert len(channels['Sky Sports F1']['streams'])==2 and channels['Sky News']['category']=='News'
    assert channels['BBC One London']['streams'][0]['embed']=='https://zlive.st/watch/bbc-one'


def test_daddylive_uk_names_and_server_side_streams():
    cards=''.join(f'<a class="card" href="/watch.php?id={n}"><div class="card__title">{name}</div><div>ID: {n}</div></a>' for n,name in
                  ((356,'BBC One UK'),(350,'ITV 1 UK'),(349,'BBC News Channel HD'),(130,'Sky sports Premier League'),
                   (240,'Sky Sports 1 DE'),(305,'BBC America (BBCA)'),(354,'Channel 4 UK')))
    channels={c['name']:c for c in parse_daddylive(f'<main>{cards}</main>'.encode(),'daddylive','https://thedaddy.pk/24-7-channels.php')}
    assert set(channels)=={'BBC One','ITV1','BBC News','Sky Sports Premier League','Channel 4'}
    assert channels['ITV1']['epg_id']=='ITV1.uk' and channels['Sky Sports Premier League']['category']=='Sports'
    assert channels['BBC One']['streams'][0]=={**channels['BBC One']['streams'][0],'daddy':356,'site':'https://thedaddy.pk'}


def test_mjh_channel_data_skips_drm():
    data={'slug':'stvp-{id}','regions':{'gb':{'channels':{'GBBC1':{'name':'Sky News','group':'News','logo':'https://logo.example/a.png'},
                                                         'GBBC2':{'name':'Sky Arts','license_url':'https://drm.example/license'}}}}}
    channels=parse_mjh(gzip.compress(json.dumps(data).encode()),'samsung-uk','https://i.mjh.nz/')
    assert [(c['name'],c['epg_id'],c['streams'][0]['url']) for c in channels]==[('Sky News','GBBC1','https://jmp2.uk/stvp-GBBC1')]


@pytest.fixture
def live(tmp_path):
    store=Store(tmp_path/'db')
    yield Live(store,None,None,Relay(None)),store
    store.close()


def test_streamed_is_retired_and_stale_events_are_not_live(tmp_path):
    store=Store(tmp_path/'db');first=Live(store,None,None,None)
    with first.db:
        first.db.execute('INSERT INTO live_sources(id,config,updated) VALUES (?,?,?)',('streamed',json.dumps({'id':'streamed','kind':'streamed','url':'https://streamed.pk','enabled':True}),time.time()))
        first.db.execute('INSERT INTO live_events VALUES (?,?,?,?)',('old','streamed',0,json.dumps({'id':'old','name':'Old','sport':'football','start':0,'live':True})))
        first.db.execute('UPDATE live_sources SET updated=? WHERE id=?',(time.time()-3*3600,'footybite'))
        first.db.execute('INSERT INTO live_events VALUES (?,?,?,?)',('stale','footybite',0,json.dumps({'id':'stale','name':'Stale','sport':'football','start':0,'live':True})))
    live=Live(store,None,None,None)
    assert not any(s['id']=='streamed' for s in live.sources(False))
    events=live.events('all')
    assert [e['id'] for e in events]==['stale'] and not events[0]['live']
    store.close()


def test_champagne_icon_links_are_named(live):
    live,store=live
    class Net:
        async def read(self,url,**kwargs):
            return b'<main><a href="https://dlhd.st/24-7-channels.php" aria-label="DaddyLive (dlhd.st)"><svg/></a><a href="https://vavoo.to/live" aria-label="Vavoo.to"></a></main>',url
    live.network=Net()
    asyncio.run(live.refresh_source({'id':'champagne-tv','kind':'directory','url':'https://champagne.pages.dev/movies-shows-sports/live-tv'}))
    entries=store.get('live_candidates:champagne-tv')
    assert [(e['name'],e['status']) for e in entries]==[('DaddyLive (dlhd.st)','UK channels imported (DaddyLive)'),
                                                         ('Vavoo.to','Streams use port 8008, which the proxy cannot reach')]


def test_daddylive_resolves_tokens_and_relay_unwraps_segments(live,monkeypatch):
    import live as module
    live,store=live
    media=bytes([0x47])+bytes(187)
    class Net:
        def __init__(self):self.reads=[]
        async def read(self,url,headers=None,**kwargs):
            self.reads.append((url,dict(headers or {})))
            if '/stream/stream-356.php' in url:return b'<iframe src="https://dembed.example/premiumtv/daddy.php?id=356"></iframe>',url
            if 'premiumtv' in url:return b'<script>var host="https://edge.cdn.example/";</script>',url
            if 'playlist-token' in url:return json.dumps({'token':'t%d'%len(self.reads),'ttl':120}).encode(),url
            raise AssertionError(url)
    network=Net();live.network=network;live.relay=Relay(network)
    async def probe(network,stream):assert stream['unwrap']=='png' and stream['live']
    monkeypatch.setattr(module,'probe',probe)
    row={'id':'c','name':'BBC One','epg_id':'BBCOne.uk','category':'Entertainment','country':'UK','language':'English','logo':'',
         'streams':[{'id':'s','daddy':356,'site':'https://thedaddy.example','name':'DaddyLive / BBC One'}]}
    with live.db:live.db.execute('INSERT INTO live_channels VALUES (?,?,?,?)',('c','daddylive','BBCOne.uk',json.dumps(row)))
    response=asyncio.run(live.resolve({'kind':'channel','id':'c'},'http://testserver'))
    assert response['stream'] and not response['errors']
    session=next(iter(live.relay.sessions.values()))
    assert session.renew_every==90 and session.unwrap=='png'
    assert session.stream_url.startswith('https://edge.cdn.example/premium356/index.m3u8?t=')
    assert network.reads[-1][1]['origin']=='https://dembed.example'
    # The relay hands the player plain MPEG-TS from the image-wrapped segment.
    class Content:
        def __init__(self,data):self.data=data
        async def read(self,n):
            value,self.data=self.data[:n],self.data[n:];return value
        async def iter_chunked(self,n):
            while self.data:yield await self.read(n)
    class Upstream:
        status=200;headers={'Content-Type':'image/png'};url='https://p16.tiktokcdn.example/seg.png'
        def __init__(self):self.content=Content(wrap(media*20))
        def close(self):pass
    async def open(url,headers,method='GET'):return Upstream()
    network.open=open
    sid=next(iter(live.relay.sessions))
    rid=live.relay.register(sid,'https://p16.tiktokcdn.example/seg.png','http://testserver').split('/')[-2]
    request=Request({'type':'http','method':'GET','scheme':'http','server':('testserver',80),'path':'/','headers':[(b'range',b'bytes=0-99')]})
    result=asyncio.run(live.relay.serve(sid,rid,'seg.png',request))
    assert result.media_type=='video/mp2t' and result.body==media*20 and live.relay.active==0
