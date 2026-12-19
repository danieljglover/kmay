import asyncio
from datetime import datetime
import json
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from fastapi import HTTPException
from discovery import parse_links, scheduled_day, Discovery
from network import valid_url, public_ip, PublicResolver
from relay import Relay
from store import Store
from providers import embed_url, Providers


@pytest.mark.parametrize('url',['http://127.0.0.1/a','http://10.0.0.1','http://[::1]','http://[::ffff:127.0.0.1]','http://169.254.169.254','file:///tmp/a','http://user:pass@example.com','http://example.com:8006','http://router.lan'])
def test_private_destinations_rejected(url):
    with pytest.raises(ValueError):valid_url(url)


@pytest.mark.asyncio
async def test_dns_checked_at_connection():
    resolver=PublicResolver()
    class Fake:
        async def resolve(self,*args):return [{'host':'127.0.0.1'}]
    resolver.resolver=Fake()
    with pytest.raises(ValueError):await resolver.resolve('public.example',443)


def test_hls_rewrites_keys_maps_and_variants():
    r=Relay(None);stream=r.create('test',{'_audio_language':'en','url':'https://cdn.example/master.m3u8'},'http://proxy')
    sid=urlsplit(stream['url']).path.split('/')[2]
    raw=b'#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="keys/key"\n#EXT-X-MAP:URI="init.mp4"\n#EXT-X-STREAM-INF:BANDWIDTH=100\nvideo/playlist.m3u8\n'
    result=r.hls(raw,'https://cdn.example/master.m3u8',sid,'http://proxy').decode()
    assert result.count('http://proxy/relay/')==3
    assert 'https://cdn.example/keys/key' in [v[0] for v in r.sessions[sid].resources.values()]
    assert 'video/playlist.m3u8' not in result


def test_dash_templates_and_base_urls():
    r=Relay(None);stream=r.create('test',{'_audio_language':'en','url':'https://cdn.example/a/manifest.mpd'},'http://proxy')
    sid=urlsplit(stream['url']).path.split('/')[2]
    raw=b'<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"><BaseURL>video/</BaseURL><Period><AdaptationSet><SegmentTemplate media="$RepresentationID$/seg-$Number%05d$.m4s" initialization="init.mp4"/></AdaptationSet></Period></MPD>'
    result=r.dash(raw,'https://cdn.example/a/manifest.mpd',sid,'http://proxy').decode()
    assert 'https://cdn.example' not in result
    session=r.sessions[sid]
    rid=next(k for k,v in session.resources.items() if '$Number' in v[0])
    assert r.target(session,rid,'segment-video1-00042.m4s')=='https://cdn.example/a/video/video1/seg-00042.m4s'


def test_directory_dedupe_and_private_links():
    html='<main><a href="https://vidlink.pro/a">One</a><a href="https://vidlink.pro/b">Two</a><a href="http://10.0.0.1">Router</a></main>'
    items=parse_links(html,'https://directory.example')
    assert len(items)==1 and items[0]['adapter']=='vidlink'


def test_scheduler_london_dst():
    assert scheduled_day(datetime(2026,10,25,3,59,tzinfo=ZoneInfo('Europe/London')))=='2026-10-24'
    assert scheduled_day(datetime(2026,10,25,4,0,tzinfo=ZoneInfo('Europe/London')))=='2026-10-25'


@pytest.mark.asyncio
async def test_partial_refresh_preserves_snapshot(tmp_path):
    store=Store(tmp_path/'state.db')
    old=[{'id':'previous.example','origin':'old'}]*10
    store.put('directory:reddit',old)
    class Network:
        async def read(self,url):
            if 'reddit' in url:raise ValueError('Unavailable')
            return ''.join(f'<a href="https://site{i}.example">Site</a>' for i in range(8)).encode(),url
    async def health():pass
    d=Discovery(Network(),store,health)
    await d.refresh()
    assert store.get('directory:reddit')==old
    assert store.get('last_successful_update')
    assert store.get('discovery')['directories']['reddit']['ok'] is False


def test_session_expiry_and_limits():
    r=Relay(None);stream=r.create('test',{'_audio_language':'en','url':'https://cdn.example/video.mp4'},'http://proxy')
    sid=urlsplit(stream['url']).path.split('/')[2]
    r.sessions[sid].expires=time.time()-1;r.prune()
    assert sid not in r.sessions


def test_episode_adapter():
    url=embed_url('vidlink',{'type':'series','tmdb_id':'123','season':2,'episode':3})
    assert '/tv/123/2/3?' in url
    assert '/tv/123/0/1?' in embed_url('vidlink',{'type':'series','tmdb_id':'123','season':0,'episode':1})
    with pytest.raises(ValueError):embed_url('vidlink',{'type':'series','tmdb_id':'123'})


class AddonNetwork:
    def __init__(self,responses):self.responses=responses
    async def read(self,url):
        from urllib.parse import unquote
        video=unquote(urlsplit(url).path).rsplit('/',1)[-1].removesuffix('.json')
        if video not in self.responses:raise OSError('upstream failed')
        return json.dumps({'streams':self.responses[video]}).encode(),url


ADDON={'id':'addon-x','name':'X','manifest':'https://addon.example/manifest.json','capabilities':{'series':['tt'],'movie':['tt']}}


def test_addon_streams_must_match_the_requested_episode():
    network=AddonNetwork({
        'tt1:3:1':[{'url':'https://cdn.example/unlabelled.m3u8','name':'Fast'},
                   {'url':'https://cdn.example/season-blind.m3u8','title':'Vietsub - Tập 1'},
                   {'url':'https://cdn.example/wrong.mkv','title':'Show S01E01'},
                   {'url':'https://cdn.example/signin.mp4','title':'You must sign in'},
                   {'url':'https://cdn.example/right.mkv','title':'Show S03E01 Lietuvių'},
                   {'url':'https://cdn.example/verified.mkv','title':'Show S03E01 English'}],
        'tt1:1:1':[{'url':'https://cdn.example/season-blind.m3u8','title':'Vietsub - Tập 1'}]})
    result=asyncio.run(Providers(network,[ADDON]).resolve('addon-x',{'type':'series','id':'tt1:3:1','season':3,'episode':1}))
    assert [(s['url'].rsplit('/',1)[-1],s['episode'],s.get('foreign',False)) for s in result]==[
        ('verified.mkv','match',False),('unlabelled.m3u8','unknown',False)]


def test_addon_control_failure_keeps_requested_streams():
    network=AddonNetwork({'tt1:1:4':[{'url':'https://cdn.example/a.m3u8','name':'A'}]})
    result=asyncio.run(Providers(network,[ADDON]).resolve('addon-x',{'type':'series','id':'tt1:1:4'}))
    assert [s['url'] for s in result]==['https://cdn.example/a.m3u8'] and result[0]['episode']=='unknown'


def test_addon_films_drop_placeholders_without_episode_checks():
    network=AddonNetwork({'tt2':[{'url':'https://cdn.example/assets/signin.mp4','name':'PenguPlay'},
                                 {'url':'https://cdn.example/film.mkv','title':'Film S01E01 extras'}]})
    result=asyncio.run(Providers(network,[ADDON]).resolve('addon-x',{'type':'movie','id':'tt2'}))
    assert [s['url'] for s in result]==['https://cdn.example/film.mkv'] and 'episode' not in result[0]


def test_directory_listings_report_adapter_and_section_status(tmp_path):
    from providers import adapter_for
    from feeds import parse_links
    assert adapter_for('https://rivestream.app')=='rive' and adapter_for('https://unknown.example') is None
    html='''<main><h2>Premium Platforms</h2><a href="https://www.rivestream.app/">Rive</a><a href="https://site.example/">Site</a>
            <h2>Torrent Swarms (P2P)</h2><a href="https://torrents.example/">T</a>
            <h2>Direct Downloads (DDL)</h2><a href="https://files.example/">F</a>
            <h2>Tracking &amp; Media Servers</h2><a href="https://tracker.example/">K</a></main>'''
    store=Store(tmp_path/'db');store.put('directory:champagne',parse_links(html,'https://champagne.example/'))
    store.put('health',{'rive':{'enabled':True}})
    status={c['name']:(c['status'],c.get('adapter')) for c in Discovery(None,store,None).candidates()}
    assert status=={'Rive':('enabled','rive'),'Site':('unsupported',None),'T':('incompatible',None),
                    'F':('incompatible',None),'K':('out_of_scope',None)}


def test_imdb_templates_need_an_imdb_title(monkeypatch):
    import providers
    monkeypatch.setitem(providers.HOSTED,'imdb-player',{'name':'I','domain':'i.example','movie':'https://i.example/m/{imdb}','tv':'https://i.example/t/{imdb}/{season}-{episode}'})
    assert embed_url('imdb-player',{'type':'series','id':'tt1:2:3','tmdb_id':'9','season':2,'episode':3})=='https://i.example/t/tt1/2-3'
    with pytest.raises(ValueError):embed_url('imdb-player',{'type':'movie','id':'kitsu:1','tmdb_id':'9'})
