"""Country packs add a country's channels and guides on request, without crossing markets."""
import asyncio
import gzip
import json
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from live import Live, parse_mjh
from live_api import router
from live_packs import PACKS, pack_sources
from relay import Relay
from store import Store


class Network:
    raw={}
    async def read(self,url,**kwargs):return self.raw[url],url


@pytest.fixture
def live(tmp_path,monkeypatch):
    store=Store(tmp_path/'db');result=Live(store,Network(),None,Relay(None))
    started=[]
    monkeypatch.setattr(result,'start_refresh',lambda only=None:started.append(only) or True)
    result.started=started
    yield result
    store.close()


def test_every_pack_has_a_playlist_and_guide_with_market_settings():
    for cc in PACKS:
        sources=pack_sources(cc)
        if cc=='uk':assert sources==[];continue
        assert sources[0]=={'id':'iptv-'+cc,'name':'IPTV-org '+PACKS[cc]['name'],'kind':'m3u','url':f'https://iptv-org.github.io/iptv/countries/{cc}.m3u',
                            'enabled':True,'country':cc.upper(),'market':cc,'pack':cc,'language':PACKS[cc]['languages'][0].title()}
        assert any(s['kind']=='xmltv' for s in sources)
        assert any('epgshare01' in s['url'] for s in sources)==(cc not in ('us','ca'))  # US2/CA2 exceed 64 MB
        assert all(s['url'].startswith('https://') for s in sources)
    assert next(s for s in pack_sources('us') if s['id']=='pluto-us')['enabled'] is False
    assert next(s for s in pack_sources('de') if 'epgshare' in s['url'])['id']=='epgshare-de'


def test_enable_creates_sources_and_disable_keeps_reused_guides(live):
    assert live.set_country('us',True)==['iptv-us','samsung-us','samsung-guide-us','pluto-guide-us']
    assert live.started==[{'iptv-us','samsung-us','samsung-guide-us','pluto-guide-us'}]
    configs=live.context()['configs']
    assert configs['iptv-us']['enabled'] and not configs['pluto-us']['enabled'] and configs['pluto-guide-us']['market']=='us'
    assert live.context()['market']['samsung-guide-us']=='us' and live.context()['priority']['samsung-guide-us']==5
    assert next(c for c in live.countries() if c['code']=='us')['enabled']
    live.set_country('us',False)
    assert not any(live.context()['configs'][s]['enabled'] for s in ('iptv-us','samsung-us','samsung-guide-us'))
    live.set_country('de',False)
    assert live.context()['configs']['epgshare-de']['enabled']  # built-in guide, used for the UK's DAZN DE channels
    with pytest.raises(ValueError):live.set_country('uk',False)
    with pytest.raises(ValueError):live.set_country('zz',True)


def test_pack_imports_label_their_country_and_number_separately(live):
    live.set_country('ie',True)
    live.network.raw['https://iptv-org.github.io/iptv/countries/ie.m3u']=b'#EXTM3U\n#EXTINF:-1 tvg-id="RTEOne.ie@HD" group-title="General",RTE One\nhttps://m.example/rte.m3u8\n#EXTINF:-1 tvg-id="RTENews.ie" group-title="News",RTE News\nhttps://m.example/news.m3u8\n'
    asyncio.run(live.refresh_source(next(s for s in live.sources(False) if s['id']=='iptv-ie')))
    now=int(time.time())
    with live.db:
        for epg in ('RTEOne.ie','RTENews.ie'):live.db.execute('INSERT INTO live_programmes VALUES (?,?,?,?,?)',('epgshare-ie',epg,now-60,now+3600,json.dumps({'title':'P','start':now-60,'end':now+3600})))
    rows=[r for r in live.lineup()['rows'] if r['country']=='ie']
    assert sorted((r['name'],r['genre']) for r in rows)==[('RTE News','News'),('RTE One','Entertainment')]
    assert {r['n'] for r in rows}=={101,501}  # numbers are per country
    app=FastAPI();app.include_router(router(lambda:live,lambda:None));client=TestClient(app)
    assert [r['name'] for r in client.get('/v1/live/lineup?country=ie').json()['rows']]==['RTE One','RTE News']
    assert client.post('/v1/live/countries/ie/disable').status_code==200
    assert client.get('/v1/live/lineup?country=ie').json()['rows']==[]
    live.set_country('ie',True);asyncio.run(live.refresh_source(next(s for s in live.sources(False) if s['id']=='iptv-ie')))
    assert {r['n'] for r in live.lineup()['rows'] if r['country']=='ie'}=={101,501}


def test_mjh_regions_set_country_and_language():
    data={'slug':'stvp-{id}','regions':{'us':{'channels':{'USABC':{'name':'ABC News Live','group':'News','logo':''},'DRM':{'name':'X','license_url':'x'}}}}}
    channels=parse_mjh(gzip.compress(json.dumps(data).encode()),'samsung-us','',region='us',country='US',language='English')
    assert [(c['name'],c['country'],c['language']) for c in channels]==[('ABC News Live','US','English')]


def test_guides_never_match_names_across_markets(live):
    live.set_country('us',True)
    now=int(time.time())
    with live.db:
        live.db.execute('INSERT INTO live_channels VALUES (?,?,?,?)',('uk1','iptv-uk','SkyAtlantic.uk',json.dumps({'id':'uk1','name':'Sky Atlantic','category':'General','country':'UK','language':'','logo':'','streams':[]})))
        live.db.execute('INSERT INTO live_guide_channels VALUES (?,?,?)',('samsung-guide-us','999','Sky Atlantic'))
        live.db.execute('INSERT INTO live_programmes VALUES (?,?,?,?,?)',('samsung-guide-us','999',now-60,now+60,json.dumps({'title':'US schedule','start':now-60,'end':now+60})))
    assert live.guide(['uk1'],now,now+60)['uk1']==[]
