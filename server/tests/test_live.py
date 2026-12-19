import asyncio
import gzip
import json
import time
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from live import Live, parse_m3u, parse_xmltv, xml_time, parse_footybite
from live_api import router
from store import Store
from relay import Relay
from live import guide_name, guide_identity, channel_stream_identity


def test_action_uses_native_nfl_source_and_respects_disable_and_exclusion(live,monkeypatch):
    import live as module
    live.network.raw=b'#EXTM3U\n#EXTINF:-1 tvg-id="SkySportsNFL.uk@SD",Sky Sports NFL\nhttps://media.example/nfl.m3u8'
    nfl=seed(live)
    live.network.raw=b'<div class="dropdown"><button class="dropbtn">UK</button><div class="dropdown-content"><a href="/action/">Sky Sports Action</a></div></div>'
    source=next(s for s in live.sources(False) if s['id']=='freestreams')
    asyncio.run(live.refresh_source(source))
    action=next(c['id'] for c in live.channels(listings='all')['channels'] if c['source']=='freestreams')
    _,streams=asyncio.run(live.candidates({'kind':'channel','id':action}))
    assert streams[0]['url']=='https://media.example/nfl.m3u8'
    assert streams[0]['_source']=='iptv-uk'
    async def probe(network,stream):assert stream['url'].endswith('/nfl.m3u8')
    monkeypatch.setattr(module,'probe',probe)
    result=asyncio.run(live.resolve({'kind':'channel','id':action},'http://testserver'))
    assert result['stream'] and result['stream']['stream_id']==streams[0]['id']
    assert live.store.get('live_verified:iptv-uk')['status']=='Playback verified'
    assert asyncio.run(live.resolve({'kind':'channel','id':action},'http://testserver',excluded=[streams[0]['id']]))['stream'] is None
    live.source_action('iptv-uk','disable')
    _,streams=asyncio.run(live.candidates({'kind':'channel','id':action}))
    assert all('embed' in s for s in streams)


@pytest.mark.parametrize('epg',['SkySportsNFL.us@SD','SkySportsNFL.uk@Ireland','SkySportsNews.uk','12345',''])
def test_channel_fallback_does_not_merge_other_regions_or_services(epg):
    assert channel_stream_identity(epg)!=channel_stream_identity('SkySportsAction.uk@HD')


@pytest.mark.parametrize('left,right,equal',[
    ('BBCOne.uk@EastMidlands','BBCOne.uk@EastMidlandsHD',True),
    ('BBCOne.uk@ScotlandHD','BBCOne.uk@WalesHD',False),
    ('NBCNewsNOW.us@UK','NBCNewsNOW.us@SD',False),
    ('Foo.us@UK','Foo.us@GB',False),
    ('Foo.uk@GB','Foo.uk@HD',True),
    ('Foo.uk@English','Foo.uk@Spanish',False),
    ('Foo.uk@Plus1','Foo.uk@HD',False),
    ('Foo.uk@Bar','FooBar.uk',False),
])
def test_stream_identity_preserves_market_language_region_and_timeshift(left,right,equal):
    assert (channel_stream_identity(left)==channel_stream_identity(right))==equal
from guide_aliases import UK_GUIDES, uk_sports_identity
from live import parse_freestreams, parse_stream_choices
from live import parse_ntv


def test_ntv_catalogue_keeps_reviewed_uk_channels_and_public_pages():
    raw=json.dumps({'success':True,'channels':[
        {'channel_name':'Sky Sports Action UK','channel_url':'https://player.example/action'},
        {'channel_name':'Sky Sports News DE','channel_url':'https://player.example/de'},
        {'channel_name':'Sky Sports F1','channel_url':''},
        {'channel_name':'Sky Sports Golf','channel_url':'http://127.0.0.1/private'},
    ]}).encode()
    tnt=json.dumps({'success':True,'channels':[{'channel_name':'TNT Sports 1','channel_url':'https://player.example/tnt1'}]}).encode()
    channels=parse_ntv(raw,tnt,'ntv')
    assert [c['epg_id'] for c in channels]==['SkySportsAction.uk','TNTSports1.uk']
    with pytest.raises(ValueError):parse_ntv(b'{"success":false}',tnt,'ntv')


def test_action_prefers_independent_ntv_source_but_manual_choice_wins(live,monkeypatch):
    import live as module
    live.network.raw=b'#EXTM3U\n#EXTINF:-1 tvg-id="SkySportsNFL.uk@SD",Sky Sports NFL\nhttps://media.example/nfl.m3u8'
    cid=seed(live)
    channel={'id':'ntv-action','name':'Sky Sports Action','epg_id':'SkySportsAction.uk','category':'Sports','country':'UK','language':'English','logo':'',
             'streams':[{'id':'ntv-stream','embed':'https://player.example/action'}]}
    with live.db:live.db.execute('INSERT INTO live_channels VALUES (?,?,?,?)',('ntv-action','ntv',channel['epg_id'],json.dumps(channel)))
    _,streams=asyncio.run(live.candidates({'kind':'channel','id':cid}))
    assert streams[0]['id']=='ntv-stream'
    async def okay(*args):pass
    monkeypatch.setattr(module,'probe',okay)
    native=next(s for s in streams if 'url' in s)
    result=asyncio.run(live.resolve({'kind':'channel','id':cid},'http://testserver',preferred=native['id']))
    assert result['stream']['stream_id']==native['id']
    class Provider:
        async def hosted_url(self,page):
            assert page=='https://player.example/action'
            return {'url':'https://media.example/action.m3u8?token=fresh'}
    live.providers=Provider()
    result=asyncio.run(live.resolve({'kind':'channel','id':cid},'http://testserver'))
    session=live.relay.sessions[result['stream']['session_id']]
    assert session.renew is not None and result['stream']['provider_id']=='ntv'
    renewed=asyncio.run(session.renew())
    assert renewed['url'].endswith('token=fresh') and renewed['live']


def test_stream_choices_exclude_adverts_and_external_links():
    raw=b'<a href="/one">Stream 1</a><a href="/two">Stream 2</a><a href="https://ads.example/">Stream 3</a><a href="/install">Install</a><a href="/two">Stream 2</a>'
    assert parse_stream_choices(raw,'https://player.example/one')==['https://player.example/one','https://player.example/two']


def test_alternate_player_rejects_private_frame_before_launch():
    from providers import Providers
    with pytest.raises(ValueError):
        asyncio.run(Providers(None,[]).hosted_url('https://player.example/',frame_url='http://127.0.0.1/private'))


def test_freestreams_catalogue_keeps_regions_and_rejects_unrelated_links():
    raw=b'''<div class="dropdown"><button class="dropbtn">UK</button><div class="dropdown-content">
    <a href="/tnt1/">TNT Sports 1</a><a href="/pl/">Sky Sports PL</a>
    <a href="https://evil.example/tnt2/">TNT Sports 2</a><a href="/news/">BBC News</a>
    </div></div><div class="dropdown"><button class="dropbtn">ES</button><div class="dropdown-content">
    <a href="/dazn1/">DAZN 1</a><a href="/tnt/">TNT Sports 1</a></div></div>'''
    channels=parse_freestreams(raw,'freestreams','https://sports.example/live-tv/')
    assert [c['epg_id'] for c in channels]==['TNTSports1.uk','SkySportsPremierLeague.uk','DAZN1.es']
    assert channels[-1]['country']=='ES' and channels[-1]['language']=='Spanish'
    assert channels[-1]['name']=='DAZN 1 (ES)'
    assert channels[0]['streams'][0]['embed']=='https://sports.example/tnt1/'
    assert parse_freestreams(raw,'freestreams','https://sports.example/live-tv/')[0]['id']==channels[0]['id']
    with pytest.raises(ValueError):parse_freestreams(b'<html>challenge</html>','freestreams','https://sports.example/')


def test_freestreams_import_and_channel_resolution(live):
    live.network.raw=b'<div class="dropdown"><button class="dropbtn">UK</button><div class="dropdown-content"><a href="/tnt1/">TNT Sports 1</a></div></div>'
    source=next(s for s in live.sources(False) if s['id']=='freestreams')
    asyncio.run(live.refresh_source(source))
    channel=live.channels(listings='all')['channels'][0]
    assert channel['category']=='Sports' and channel['epg_id']=='TNTSports1.uk'
    sid,streams=asyncio.run(live.candidates({'kind':'channel','id':channel['id']}))
    assert sid=='freestreams' and streams[0]['embed']=='https://freestreams-live.my/tnt1/'
    live.network.raw=b'<html>offline</html>'
    with pytest.raises(ValueError):asyncio.run(live.refresh_source(source))
    assert live.channels(listings='all')['total']==1


@pytest.mark.parametrize('identity,expected',[
    ('SkySportsF1.uk@SD','skysportsf1.uk'),
    ('BTSport1.uk@HD','tntsports1.uk'),
    ('BTSportUltimate.uk@SD','tntsportsultimate.uk'),
    ('TNTSports4.uk@HD','tntsports4.uk'),
])
def test_reviewed_uk_sports_identity(identity,expected):
    assert uk_sports_identity(guide_identity(identity))==expected
    assert expected in UK_GUIDES


@pytest.mark.parametrize('identity',[
    'SkyNewsWeather.uk@SD','SkySportsF1.de@SD','BTSportExtra1.uk@SD',
    'DAZNCombat.uk@SD','TNTSports1.ar@SD','SkySportsF1.uk@Ireland',
])
def test_sports_mapping_does_not_guess_other_services(identity):
    assert uk_sports_identity(guide_identity(identity)) not in UK_GUIDES


def test_reviewed_sports_mapping_with_ambiguous_feed_names(live):
    live.network.raw=b'#EXTM3U\n#EXTINF:-1 tvg-id="SkySportsF1.uk@SD",Sky Sports F1 (720p)\nhttps://media.example/f1.m3u8'
    cid=seed(live);now=int(time.time())
    add_guide(live,'epgpw-guide','12190','SkySp F1 HD',now-30,now+60,'Grand Prix')
    add_guide(live,'epgpw-guide','9409','SkySp F1 HD',now-30,now+60,'Other listing')
    add_guide(live,'epgtalk-guide','I1080.74410.schedulesdirect.org','Sky Sports F1',now+60,now+120,'Race analysis')
    assert [p['title'] for p in live.guide([cid],now,now+120)[cid]]==['Grand Prix','Race analysis']
    live.source_action('epgpw-guide','disable')
    assert [p['title'] for p in live.guide([cid],now,now+120)[cid]]==['Race analysis']


@pytest.mark.parametrize('left,right,equal',[
    ('BBC One East HD (720p) [Geo-blocked]','BBC One East',True),
    ('BBC One East','BBC One West',False),
    ('E4 +1','E4',False),
    ('BBC Red Button 12','BBC Red Button 1',False),
    ('CBeebies (United Kingdom) HD','CBeebies',True),
])
def test_multi_epg_name_matching(left,right,equal):
    assert (guide_name(left)==guide_name(right)) == equal


def add_guide(live, source, epg, name, start, end, title):
    programme={'epg_id':epg,'title':title,'start':start,'end':end}
    with live.db:
        live.db.execute('INSERT OR REPLACE INTO live_guide_channels VALUES (?,?,?)',(source,epg,name))
        live.db.execute('INSERT OR REPLACE INTO live_programmes VALUES (?,?,?,?,?)',(source,epg,start,end,json.dumps(programme)))


def test_multi_epg_fills_gaps_without_overlaps_and_searches_fallback(live):
    cid=seed(live);now=int(time.time())
    add_guide(live,'freeview-guide','BBC.uk','BBC News',now-60,now+60,'Primary')
    add_guide(live,'epgpw-guide','numeric','BBC News HD',now-30,now+90,'Conflicting')
    add_guide(live,'epgpw-guide','numeric','BBC News HD',now+90,now+180,'Fallback bulletin')
    result=live.guide([cid],now,now+300)[cid]
    assert [p['title'] for p in result]==['Primary','Fallback bulletin']
    assert live.channels(query='Fallback bulletin')['total']==1
    assert live.channels(query='Conflicting')['total']==0
    live.source_action('freeview-guide','disable')
    assert live.guide([cid],now,now+300)[cid][0]['title']=='Conflicting'
    live.store.put('live_mappings',{cid:{'epg_id':'BBC.uk','source':'freeview-guide'}})
    assert live.guide([cid],now,now+300)[cid]==[]


def test_same_name_copies_use_the_fullest_schedule_and_refresh(live):
    cid=seed(live);now=int(time.time())
    add_guide(live,'epgpw-guide','one','BBC News',now-30,now+60,'One')
    assert live.guide([cid],now,now+60)[cid][0]['title']=='One'
    # HD/SD copies within one feed are the same channel: use the fuller schedule.
    add_guide(live,'epgpw-guide','two','BBC News HD',now-30,now+60,'Two')
    add_guide(live,'epgpw-guide','two','BBC News HD',now+60,now+120,'Two later')
    assert live.guide([cid],now,now+60)[cid][0]['title']=='Two'
    with live.db:live.db.execute("DELETE FROM live_programmes WHERE epg='two'")
    assert live.guide([cid],now,now+60)[cid][0]['title']=='One'


def test_multi_epg_preserves_regions_and_matches_sd_id(live):
    assert guide_identity('BBCOne.uk@WalesHD')==guide_identity('BBCOneWalesHD.uk')
    assert guide_identity('BBCOne.uk@Wales')!=guide_identity('BBCOne.uk@Scotland')
    assert guide_identity('E4Plus1.uk')!=guide_identity('E4.uk')
    live.network.raw=b'#EXTM3U\n#EXTINF:-1 tvg-id="E4.uk@SD",E4 (360p)\nhttps://media.example/e4.m3u8'
    cid=seed(live);now=int(time.time())
    add_guide(live,'freeview-guide','E4.uk','E4',now-30,now+60,'SD schedule')
    add_guide(live,'freeview-guide','E4HD.uk','E4 HD',now-30,now+60,'HD schedule')
    assert live.guide([cid],now,now+60)[cid][0]['title']=='SD schedule'


PLAYLIST=b'''#EXTM3U
#EXTINF:-1 tvg-id="BBC.uk" group-title="News" tvg-country="UK" tvg-language="English",BBC News
https://media.example/live.m3u8
#EXTINF:-1 tvg-id="BBC.uk" group-title="News",BBC News alternate
https://media.example/backup.m3u8
#EXTINF:-1,No ID
https://media.example/other.m3u8
'''


class Network:
    raw=PLAYLIST
    async def read(self,url,**kwargs):return self.raw,url


@pytest.fixture
def live(tmp_path):
    store=Store(tmp_path/'db');network=Network()
    result=Live(store,network,None,Relay(network))
    yield result
    store.close()


def test_playlist_identity_variants_and_private_urls():
    channels=parse_m3u(PLAYLIST,'source','https://media.example/list')
    assert len(channels)==2 and len(channels[0]['streams'])==2
    assert channels[0]['category']=='News'
    assert parse_m3u(PLAYLIST,'source','https://media.example/list')[0]['id']==channels[0]['id']
    assert parse_m3u(PLAYLIST,'different','https://media.example/list')[0]['id']!=channels[0]['id']
    with pytest.raises(ValueError):parse_m3u(b'#EXTM3U\n#EXTINF:-1,Bad\nhttp://127.0.0.1/a','source','https://media.example/')
    with pytest.raises(ValueError):parse_m3u(b'<html>Error</html>','source','https://media.example/')


def test_playlist_inline_headers_overrides_and_no_cross_channel_leak():
    raw=b'''#EXTM3U
#EXTINF:-1 tvg-id="One.uk" http-referrer="https://player.example/" http-user-agent="Required UA",One
https://media.example/one.m3u8
#EXTINF:-1 tvg-id="Two.uk" http-referrer="https://old.example/",Two
#EXTVLCOPT:http-referrer=https://override.example/
https://media.example/two.m3u8
#EXTINF:-1 tvg-id="Three.uk",Three
https://media.example/three.m3u8'''
    channels=parse_m3u(raw,'source','https://media.example/list')
    assert channels[0]['streams'][0]['headers']=={'referer':'https://player.example/','user-agent':'Required UA'}
    assert channels[1]['streams'][0]['headers']=={'referer':'https://override.example/'}
    assert channels[2]['streams'][0]['headers']=={}


def test_inline_header_upgrade_refreshes_playlists_once(live):
    live.store.put('live_playlist_headers_version',0)
    with live.db:live.db.execute('UPDATE live_sources SET attempted=123')
    Live(live.store,live.network,None,live.relay)
    sources={s['id']:s for s in live.sources(False)}
    assert sources['iptv-uk']['attempted']==0
    assert sources['pluto-guide']['attempted']==123
    with live.db:live.db.execute('UPDATE live_sources SET attempted=456')
    Live(live.store,live.network,None,live.relay)
    assert next(s for s in live.sources(False) if s['id']=='iptv-uk')['attempted']==456


def test_xmltv_gzip_dst_and_malformed_rows():
    first=xml_time('20261025013000 +0100');second=xml_time('20261025013000 +0000')
    assert second-first==3600
    raw=b'''<tv><programme channel="BBC.uk" start="20261025013000 +0100" stop="20261025013000 +0000"><title>Across DST</title><desc>News</desc></programme><programme channel="BBC.uk" start="invalid" stop="invalid"/></tv>'''
    result=parse_xmltv(gzip.compress(raw),first)
    assert len(result)==1 and result[0]['end']-result[0]['start']==3600
    with pytest.raises(Exception):parse_xmltv(b'<!DOCTYPE tv [<!ENTITY x SYSTEM "file:///etc/passwd">]><tv>&x;</tv>')
    with pytest.raises(ValueError):parse_xmltv(b'<html/>')


def test_compressed_guide_limit(monkeypatch):
    import live as module
    monkeypatch.setattr(module,'MAX_XML',100)
    with pytest.raises(ValueError):parse_xmltv(gzip.compress(b' '*101))


def seed(live):
    source=next(s for s in live.sources(False) if s['id']=='iptv-uk')
    asyncio.run(live.refresh_source(source))
    return live.channels(listings='all')['channels'][0]['id']


def test_atomic_import_preserves_old_channels(live):
    seed(live)
    before=live.channels(listings='all')
    live.network.raw=b'not a playlist'
    with pytest.raises(ValueError):asyncio.run(live.refresh_source(next(s for s in live.sources(False) if s['id']=='iptv-uk')))
    assert live.channels(listings='all')==before


def test_source_removal_is_persistent_and_disable_filters(live):
    seed(live)
    live.source_action('iptv-uk','disable');assert live.channels(listings='all')['total']==0
    live.source_action('iptv-uk','enable');assert live.channels(listings='all')['total']==2
    live.source_action('iptv-uk','remove')
    again=Live(live.store,live.network,None,live.relay)
    assert not any(s['id']=='iptv-uk' for s in again.sources())


def test_guide_mapping_time_window_and_source_priority(live):
    cid=seed(live);now=int(time.time())
    programme={'title':'News','start':now-60,'end':now+60,'epg_id':'custom'}
    with live.db:live.db.execute('INSERT INTO live_programmes VALUES (?,?,?,?,?)',('pluto-guide','custom',now-60,now+60,json.dumps(programme)))
    assert live.guide([cid],now,now+60)[cid]==[]
    live.store.put('live_mappings',{cid:{'epg_id':'custom','source':'pluto-guide'}})
    assert live.guide([cid],now,now+60)[cid][0]['title']=='News'
    assert live.guide([cid],now+61,now+120)[cid]==[]
    assert live.channels(ids=cid)['channels'][0]['now']['title']=='News'


def test_api_validation_credentials_and_paging(live):
    seed(live)
    app=FastAPI()
    def auth():pass
    app.include_router(router(lambda:live,auth));client=TestClient(app)
    assert client.get('/v1/live/capabilities').json()['version']==1
    assert client.get('/v1/live/channels?limit=1&listings=all').json()['total']==2
    assert client.get('/v1/live/channels?limit=101&listings=all').status_code==422
    assert client.get('/v1/live/guide?ids=a&start=1&end=9999999').status_code==400
    assert client.post('/v1/live/sources',json={'name':'secret','kind':'m3u','url':'http://127.0.0.1/'}).status_code==400
    result=client.post('/v1/live/sources',json={'name':'private feed','kind':'m3u','url':'https://public.example/list?token=secret'});assert result.status_code==200
    assert 'token=secret' not in client.get('/v1/live/sources').text
    assert 'media.example' not in client.get('/v1/live/channels?listings=all').text
    assert client.post('/v1/live/resolve',json={'kind':'channel','id':'missing'}).status_code==404
    cid=live.channels(listings='all')['channels'][0]['id']
    choices=client.get('/v1/live/options',params={'kind':'channel','id':cid})
    assert choices.status_code==200 and len(choices.json()['sources'])==2
    assert 'https://' not in choices.text
    assert client.get('/v1/live/events?timezone=bad-zone').status_code==400


def test_footybite_excludes_highlights_and_unknown_times():
    html=b'<a href="/one">A v B Match Started Live Streams</a><a href="/two">C v D Highlights</a><a href="https://evil.example/three">Live Streams</a>'
    events=parse_footybite(html,'https://www.footybite.football/')
    assert len(events)==1 and events[0]['live'] and events[0]['start']==0


def test_guide_channel_names_and_explicit_pluto_identifier(live):
    raw=b'<tv><channel id="abc"><display-name>Named channel</display-name></channel></tv>'
    programmes,channels=parse_xmltv(raw,include_channels=True)
    assert programmes==[] and channels=={'abc':('Named channel','')}
    live.network.raw=b'#EXTM3U\n#EXTINF:-1 tvg-id="ExternalName@UK",Pluto\nhttps://jmp2.uk/plu-5ad8d3a31b95267e225e4e09.m3u8\n'
    cid=seed(live)
    assert live.channel(cid)['guide_id']=='5ad8d3a31b95267e225e4e09'


def test_source_edit_during_import_cannot_publish_old_snapshot(live):
    seed(live)
    source=next(s for s in live.sources(False) if s['id']=='iptv-uk')
    class Changed:
        async def read(self,url,**kwargs):
            live.save_source({**source,'url':'https://other.example/new.m3u'})
            return PLAYLIST.replace(b'BBC News',b'Obsolete'),'https://media.example/list'
    live.network=Changed()
    asyncio.run(live.refresh_source(source))
    assert all('Obsolete' not in c['name'] for c in live.channels(listings='all')['channels'])


def test_custom_order_and_hidden_channels(live):
    seed(live);page=live.channels(listings='all')['channels'];second=page[1]['id']
    assert live.channels(order=second,listings='all')['channels'][0]['id']==second
    assert live.channels(hidden=second,listings='all')['total']==1


def test_live_api_requires_existing_proxy_authentication(live,monkeypatch):
    import main
    monkeypatch.setattr(main,'live',live)
    monkeypatch.setattr(main,'TOKEN','live-test-token')
    client=TestClient(main.app)
    for path in ('capabilities','channels','sources','events'):
        assert client.get('/v1/live/'+path).status_code==401
        assert client.get('/v1/live/'+path,headers={'Authorization':'Bearer live-test-token'}).status_code==200


def test_resolve_fallback_exclusion_and_live_marker(live,monkeypatch):
    import live as module
    cid=seed(live)
    async def probe(network,stream):
        if 'live.m3u8' in stream['url']:raise ValueError('failed')
        stream['_hls_manifests']={'bad':'must not freeze a playlist'}
    monkeypatch.setattr(module,'probe',probe)
    response=asyncio.run(live.resolve({'kind':'channel','id':cid},'http://testserver'))
    assert response['stream']['live'] and response['errors']
    session=next(iter(live.relay.sessions.values()))
    assert session.live and not session.hls_manifests
    response=asyncio.run(live.resolve({'kind':'channel','id':cid},'http://testserver',[response['stream']['stream_id']]))
    assert response['stream'] is None


def test_1000_channel_seven_day_guide_is_bounded(live):
    now=int(time.time());channels=[];programmes=[]
    for i in range(1000):
        c={'id':str(i),'name':f'Channel {i:04d}','category':'News','country':'UK','language':'English','logo':'','streams':[]}
        channels.append((str(i),'iptv-uk',str(i),json.dumps(c)))
        for slot in range(7*48):
            start=now+slot*1800;p={'title':f'Programme {slot}','start':start,'end':start+1800}
            programmes.append(('pluto-guide',str(i),start,start+1800,json.dumps(p)))
    with live.db:
        live.db.executemany('INSERT INTO live_channels VALUES (?,?,?,?)',channels)
        live.db.executemany('INSERT INTO live_programmes VALUES (?,?,?,?,?)',programmes)
    start=time.monotonic();page=live.channels(limit=50,listings='all')
    guide=live.guide([c['id'] for c in page['channels']],now,now+10800)
    assert page['total']==1000 and len(page['channels'])==50
    assert sum(map(len,guide.values()))==300
    assert time.monotonic()-start<2


def test_live_relay_refreshes_manifest_and_renews_session(live,monkeypatch):
    from fastapi import Request
    import relay as module
    class Content:
        def __init__(self):self.data=b'#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:20\nsegment20.ts\n'
        async def read(self,n):
            value,self.data=self.data[:n],self.data[n:];return value
        async def iter_chunked(self,n):
            if self.data:yield await self.read(n)
    class Response:
        status=200;headers={'Content-Type':'application/vnd.apple.mpegurl'};url='https://media.example/live.m3u8'
        def __init__(self):self.content=Content()
        def close(self):pass
    class Net:
        count=0
        async def open(self,*args):self.count+=1;return Response()
    network=Net();relay=Relay(network);monkeypatch.setattr(module.time,'time',lambda:1000)
    relay.create('live',{'url':'https://media.example/live.m3u8','live':True,'_hls_manifests':{'https://media.example/live.m3u8':'OLD'}},'http://testserver')
    sid,session=next(iter(relay.sessions.items()));rid=next(iter(session.resources))
    request=Request({'type':'http','method':'GET','scheme':'http','server':('testserver',80),'path':'/','headers':[]})
    for elapsed in range(100,22000,200):
        monkeypatch.setattr(module.time,'time',lambda:1000+elapsed)
        response=asyncio.run(relay.serve(sid,rid,'live.m3u8',request))
        assert b'segment20.ts' in response.body and session.expires==1000+elapsed+21600
    assert network.count==110 and relay.active==0


def test_dynamic_dash_uses_recent_timeline_and_number(monkeypatch):
    from verification import dash_segment
    import verification
    raw=b'<MPD type="dynamic"><Period><AdaptationSet><SegmentTemplate media="s-$Time$-$Number$.m4s" startNumber="20"><SegmentTimeline><S t="1000" d="6" r="4"/></SegmentTimeline></SegmentTemplate><Representation id="video"/></AdaptationSet></Period></MPD>'
    assert dash_segment(raw,'https://cdn.example/live.mpd',True)=='https://cdn.example/s-1024-24.m4s'
    raw=b'<MPD type="dynamic" availabilityStartTime="2026-10-25T00:00:00Z"><Period><AdaptationSet><SegmentTemplate media="$Number$.m4s" duration="6"/><Representation id="video"/></AdaptationSet></Period></MPD>'
    monkeypatch.setattr(verification.time,'time',lambda:xml_time('20261025000100 +0000'))
    assert dash_segment(raw,'https://cdn.example/live.mpd',True)=='https://cdn.example/9.m4s'


def test_expired_live_resources_are_pruned_without_dropping_master(live,monkeypatch):
    from fastapi import Request,HTTPException
    import relay as module
    monkeypatch.setattr(module.time,'time',lambda:100)
    live.relay.create('live',{'url':'https://media.example/master.m3u8','live':True},'http://testserver')
    sid,session=next(iter(live.relay.sessions.items()));master=next(iter(session.resources))
    for i in range(1100):live.relay.register(sid,f'https://media.example/{i}.ts','http://testserver')
    monkeypatch.setattr(module.time,'time',lambda:4000)
    session.expires=4300
    request=Request({'type':'http','method':'GET','scheme':'http','server':('testserver',80),'path':'/','headers':[]})
    with pytest.raises(HTTPException):asyncio.run(live.relay.serve(sid,master,'master.m3u8',request))
    assert list(session.resources)==[master]
    assert len(session.reverse)==len(session.touched)==1


@pytest.mark.asyncio
async def test_live_hls_checks_recent_segments_and_rotating_key():
    from test_playback_validation import Network,BASE
    from verification import probe
    network=Network(['low0.ts'])
    network.files['low.m3u8']=b'#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="key-new"\n'+b''.join(f'#EXTINF:4,\nlow{i}.ts\n'.encode() for i in range(14))
    await probe(network,{'url':BASE+'low.m3u8','live':True})
    assert BASE+'low0.ts' not in network.opened
    assert BASE+'low13.ts' in network.opened and BASE+'key-new' in network.opened
