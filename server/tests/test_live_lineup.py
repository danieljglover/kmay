"""TV guide line-up: XMLTV extras, genres, grouped rows, permanent numbers and the new API."""
import asyncio
import json
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from live import Live, parse_xmltv, row_name
from live_api import router
import lineup as rules
from channel_numbers import BANDS
from relay import Relay
from store import Store

PNG=b'\x89PNG\r\n\x1a\n'+b'0'*32


class Network:
    def __init__(self):self.urls=[]
    async def read(self,url,**kwargs):
        self.urls.append(url)
        if url.startswith('https://img.example/'):return PNG,url
        raise OSError('offline')


@pytest.fixture
def live(tmp_path):
    store=Store(tmp_path/'db')
    result=Live(store,Network(),None,Relay(None))
    yield result
    store.close()


def channel(live,source,cid,name,epg,category='General',country='UK',logo='',streams=None):
    data={'id':cid,'name':name,'epg_id':epg,'category':category,'country':country,'language':'','logo':logo,
          'streams':streams if streams is not None else [{'id':cid+'-s','url':'https://media.example/'+cid+'.m3u8'}]}
    with live.db:live.db.execute('INSERT OR REPLACE INTO live_channels VALUES (?,?,?,?)',(cid,source,epg,json.dumps(data)))
    return cid


def programme(live,source,epg,title,start,end,**extra):
    with live.db:
        live.db.execute('INSERT OR IGNORE INTO live_guide_channels VALUES (?,?,?)',(source,epg,epg))
        live.db.execute('INSERT OR REPLACE INTO live_programmes VALUES (?,?,?,?,?)',(source,epg,start,end,json.dumps({'epg_id':epg,'title':title,'start':start,'end':end,**extra})))


def client(live):
    app=FastAPI();app.include_router(router(lambda:live,lambda:None));return TestClient(app)


def test_xmltv_extras_episode_numbers_artwork_and_channel_icons():
    now=int(time.time());start=time.strftime('%Y%m%d%H%M%S +0000',time.gmtime(now));stop=time.strftime('%Y%m%d%H%M%S +0000',time.gmtime(now+3600))
    raw=f'''<tv><channel id="a.uk"><display-name>A</display-name><icon src="https://img.example/a.png"/></channel>
    <programme channel="a.uk" start="{start}" stop="{stop}"><title>Gogglebox</title><icon src="https://img.example/p.jpg"/>
      <episode-num system="xmltv_ns">27.6.0</episode-num><episode-num system="onscreen">S28E7</episode-num><premiere/></programme>
    <programme channel="b" start="{start}" stop="{stop}"><title>Red Bull Soapbox</title><sub-title>S01 E19</sub-title></programme>
    <programme channel="c" start="{start}" stop="{stop}"><title>Film</title><category>Movie</category><category>Action</category><date>19870101</date>
      <episode-num system="xmltv_ns">.4.</episode-num><previously-shown/><new/></programme></tv>'''.encode()
    programmes,channels=parse_xmltv(raw,include_channels=True)
    assert channels=={'a.uk':('A','https://img.example/a.png')}
    a,b,c=programmes
    assert a['episode']=='S28 E7' and a['image']=='https://img.example/p.jpg' and a['new'] and a['category']==''
    assert b['episode']=='S1 E19' and 'subtitle' not in b
    assert c['episode']=='E5' and c['categories']==['Movie','Action'] and c['year']==1987 and 'new' not in c and c['category']=='Movie'


@pytest.mark.parametrize('category,name,expected',[
    ('Animation;Kids;Series','Cartoons','Kids'),('Animation;Comedy','South Park','Entertainment'),('Documentary;Series','X','Documentaries'),
    ('Undefined','BBC News Pashto','News'),('General','QVC Beauty','Shopping'),('General','Star Bharat','International'),
    ('Music & Ambient','Calm','Music'),('Food & Travel','Eats','Lifestyle'),('TV Series','Wild at Heart','Entertainment'),
    ('General','Something','Entertainment'),('XXX','Late','Adult'),('Outdoor;Sports','Fishing','Sports'),
])
def test_genres_follow_sky_sections(category,name,expected):
    assert rules.genre({'category':category,'name':name})==expected


def test_display_names_drop_labels_and_add_iptv_regions():
    assert rules.display_name('BBC Three HD (720p) [Geo-blocked]')=='BBC Three'
    assert row_name({'name':'BBC One','epg_id':'BBCOne.uk@London'})=='BBC One London'
    assert row_name({'name':'BBC One North West HD','epg_id':'BBCOne.uk@NorthWestHD'})=='BBC One North West'
    assert row_name({'name':'FIFA+ (720p)','epg_id':'FIFAPlus.uk@English'})=='FIFA+'


def test_equivalent_channels_share_one_row_and_regions_stay_apart(live):
    for source in ('iptv-uk','daddylive','zlive','ntv'):channel(live,source,source+'-me','Sky Sports Main Event'+(' FHD' if source=='ntv' else ''),'SkySportsMainEvent'+('FHD' if source=='ntv' else '')+'.uk')
    channel(live,'daddylive','plain','BBC One','BBCOne.uk')
    channel(live,'iptv-uk','wales','BBC One Wales (720p)','BBCOne.uk@Wales')
    channel(live,'iptv-uk','london','BBC One','BBCOne.uk@London')
    channel(live,'zlive','zlondon','BBC One London','BBCOneLondon.uk')
    channel(live,'samsung-uk','fast','Sky News','GB3300002NF')
    channel(live,'samsung-uk','fast2','Cozy Vibes','GB123')
    rows={r['name']:r for r in live.lineup()['rows']}
    # Reviewed numbers apply to FAST feeds too; other FAST channels skip the three-digit range.
    assert rows['Sky News']['id']=='fast' and rows['Sky News']['n']==501 and rows['Cozy Vibes']['n']>=1000
    main=rows['Sky Sports Main Event']
    assert main['id'].startswith('g:') and len(main['members'])==4 and main['n']==401 and main['genre']=='Sports'
    assert rows['BBC One']['n']==101 and rows['BBC One Wales']['n']==965 and rows['BBC One London']['n']==951
    assert sorted(rows['BBC One London']['members'])==['london','zlondon']
    # Representative: listed first, then logo, native stream and source order.
    channel(live,'zlive','zlive-me','Sky Sports Main Event','SkySportsMainEvent.uk',logo='https://img.example/me.png')
    assert next(r for r in live.lineup()['rows'] if r['n']==401)['members'][0]=='zlive-me'


def test_numbers_are_permanent_banded_and_never_reused(live):
    channel(live,'iptv-uk','a','Alpha','Alpha.uk',category='Movies')
    channel(live,'iptv-uk','b','Beta','Beta.uk',category='Movies')
    now=int(time.time())
    for epg in ('Alpha.uk','Beta.uk'):programme(live,'freeview-guide',epg,'Film',now-60,now+3600)
    first={r['name']:r['n'] for r in live.lineup()['rows']}
    assert first=={'Alpha':320,'Beta':321}  # 301-319 are reserved for Sky's movie channels
    live.source_action('iptv-uk','disable');assert live.lineup()['rows']==[]
    channel(live,'daddylive','c','Gamma','Gamma.uk',category='Movies')
    live.source_action('iptv-uk','enable')
    again={r['name']:r['n'] for r in live.lineup()['rows']}
    assert again['Alpha']==320 and again['Beta']==321 and again['Gamma'] not in (320,321)
    state={'numbers':{'old':401},'retired':[]}
    numbers,_,collisions=rules.assign_numbers([{'key':'new','genre':'Sports','fast':False,'reviewed':401}],state,{'x':401},BANDS)
    assert numbers['new']!=401 and collisions==[('new',401)]
    fast,_,_=rules.assign_numbers([{'key':'f','genre':'Sports','fast':True,'reviewed':None}],{},{},BANDS)
    assert fast['f']==1900


def test_group_rows_work_across_guide_resolve_options_logo_and_mapping(live,monkeypatch):
    import live as module
    now=int(time.time())
    channel(live,'daddylive','dl','TNT Sports 1','TNTSports1.uk',streams=[{'id':'dl-s','daddy':1,'site':'https://dl.example'}])
    channel(live,'iptv-uk','ip','TNT Sports 1','TNTSports1.uk@SD',logo='https://img.example/tnt.png')
    programme(live,'freeview-guide','TNTSports1.uk','Live Rugby',now-60,now+3600,image='https://img.example/rugby.jpg',episode='S1 E2')
    row=next(r for r in live.lineup()['rows'] if r['n']==413);rid=row['id']
    guide=live.guide([rid],now,now+60)[rid]
    assert guide[0]['title']=='Live Rugby' and guide[0]['source']=='freeview-guide' and 'image' not in guide[0] and guide[0]['art'].startswith('/v1/live/art?')
    assert 'https://' not in json.dumps(client(live).get(f'/v1/live/guide?ids={rid}&start={now}&end={now+60}').json())
    art=client(live).get(guide[0]['art'])
    assert art.status_code==200 and art.headers['content-type']=='image/png' and live.network.urls[-1]=='https://img.example/rugby.jpg'
    assert client(live).get('/v1/live/art?source=freeview-guide&epg=TNTSports1.uk&start=1').status_code==404
    assert client(live).get('/v1/live/logo/'+rid).status_code==200
    _,streams=asyncio.run(live.candidates({'kind':'channel','id':rid}))
    assert {s['_source'] for s in streams}=={'daddylive','iptv-uk'} and streams[0]['_source']=='iptv-uk'
    assert {s['id'] for s in asyncio.run(live.options({'kind':'channel','id':rid}))}=={'dl-s','ip-s'}
    async def probe(network,stream):pass
    monkeypatch.setattr(module,'probe',probe)
    assert asyncio.run(live.resolve({'kind':'channel','id':rid},'http://testserver'))['stream']['stream_id']=='ip-s'
    assert client(live).post('/v1/live/mapping',json={'channel_id':rid,'epg_id':'custom','source':'pluto-guide'}).json()=={'ok':True}
    assert live.store.get('live_mappings')[row['members'][0]]['epg_id']=='custom'
    assert live.guide([rid],now,now+60)[rid]==[]


def test_lineup_endpoint_etag_search_and_capabilities(live):
    now=int(time.time())
    channel(live,'iptv-uk','news','BBC News','BBCNews.uk',category='News')
    channel(live,'freestreams','dazn','DAZN 1 (ES)','DAZN1.es',category='Sports',country='ES')
    programme(live,'freeview-guide','BBCNews.uk','Newsnight',now+3600,now+7200,episode='S1 E4')
    programme(live,'freeview-guide','BBCNews.uk','Breakfast',now-60,now+3600)
    api=client(live)
    assert api.get('/v1/live/capabilities').json()['features']['lineup']==1
    body=api.get('/v1/live/lineup').json()
    assert body['country']=='uk' and [r['name'] for r in body['rows']]==['BBC News'] and body['rows'][0]['listed']
    assert body['genres']==[{'name':'News','rows':1}]
    codes={c['code']:c for c in body['countries']}
    assert codes['uk']['rows']==1 and codes['es']['rows']==1 and codes['us']['pack'] and not codes['us']['enabled']
    assert api.get('/v1/live/lineup?etag='+body['etag']).json()=={'unchanged':True,'etag':body['etag']}
    assert [r['name'] for r in api.get('/v1/live/lineup?country=es').json()['rows']]==['DAZN 1 (ES)']
    results=api.get('/v1/live/search?q=newsnight').json()['results']
    assert results==[{'row':'g:'+results[0]['row'][2:],'n':502,'name':'BBC News','title':'Newsnight','episode':'S1 E4','subtitle':'','start':now+3600,'end':now+7200,'live':False}]
    assert api.get('/v1/live/search?q=%25').json()['results']==[]


def test_old_channel_api_keeps_its_shape(live):
    now=int(time.time())
    channel(live,'iptv-uk','news','BBC News','BBCNews.uk',category='News')
    programme(live,'freeview-guide','BBCNews.uk','Breakfast',now-60,now+3600)
    page=client(live).get('/v1/live/channels?listings=all').json()
    assert set(page)=={'channels','total','offset','unlisted','stale'}
    assert set(page['channels'][0])>={'id','name','epg_id','category','country','language','logo','source','now','next'}
    assert page['channels'][0]['id']=='news' and page['channels'][0]['now']['title']=='Breakfast'


def test_5000_channel_lineup_builds_quickly(live):
    now=int(time.time());rows=[];programmes=[]
    for i in range(5000):
        epg=f'Channel{i}.uk'
        rows.append((str(i),'iptv-uk' if i%2 else 'samsung-uk',epg,json.dumps({'id':str(i),'name':f'Channel {i}','category':['News','Movies','Kids;Animation','General'][i%4],'country':'UK','language':'','logo':'','streams':[{'id':str(i),'url':'https://m.example/x'}]})))
        programmes.append(('freeview-guide',epg,now-60,now+3600,json.dumps({'title':'P','start':now-60,'end':now+3600})))
    with live.db:
        live.db.executemany('INSERT INTO live_channels VALUES (?,?,?,?)',rows)
        live.db.executemany('INSERT INTO live_programmes VALUES (?,?,?,?,?)',programmes)
    start=time.monotonic();data=live.lineup();first=time.monotonic()-start
    numbers=[r['n'] for r in data['rows']]
    assert len(data['rows'])==5000 and len(set(numbers))==5000
    start=time.monotonic();live._lineup_key=None;live.lineup()
    assert first<6 and time.monotonic()-start<3
