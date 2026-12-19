"""Built-in guide coverage: market-aware matching, reviewed aliases and hidden unlisted channels."""
import json
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from live import Live
from relay import Relay
from store import Store


@pytest.fixture
def live(tmp_path):
    store=Store(tmp_path/'db')
    yield Live(store,None,None,Relay(None))
    store.close()


def channel(live,source,cid,name,epg,country='UK'):
    data={'id':cid,'name':name,'epg_id':epg,'category':'General','country':country,'language':'English','logo':'','streams':[]}
    with live.db:live.db.execute('INSERT INTO live_channels VALUES (?,?,?,?)',(cid,source,epg,json.dumps(data)))
    return cid


def guide(live,source,epg,name,title,start=None,end=None):
    now=int(time.time());start=now-60 if start is None else start;end=now+3600 if end is None else end
    with live.db:
        live.db.execute('INSERT OR REPLACE INTO live_guide_channels VALUES (?,?,?)',(source,epg,name))
        live.db.execute('INSERT OR REPLACE INTO live_programmes VALUES (?,?,?,?,?)',(source,epg,start,end,json.dumps({'epg_id':epg,'title':title,'start':start,'end':end})))


def now_on(live,cid):
    now=int(time.time())
    return [p['title'] for p in live.guide([cid],now,now+60)[cid]]


def test_market_matching_never_crosses_countries(live):
    uk=channel(live,'daddylive','uk','Sky Atlantic','SkyAtlantic.uk')
    es=channel(live,'freestreams','es','DAZN 1 (ES)','DAZN1.es',country='ES')
    guide(live,'epgshare-de','Sky.Atlantic.de','Sky Atlantic','Deutsches Programm')
    guide(live,'epgshare-de','DAZN.1.de','DAZN 1','DAZN Deutschland')
    guide(live,'epgshare-es','DAZN.1.es','DAZN 1','LaLiga EA Sports')
    assert now_on(live,uk)==[] and now_on(live,es)==['LaLiga EA Sports']
    guide(live,'epgshare-uk','Sky.Atlantic.HD.uk','Sky Atlantic HD','House of the Dragon')
    assert now_on(live,uk)==['House of the Dragon']


def test_reviewed_aliases_choose_london_and_current_names(live):
    bbc=channel(live,'daddylive','bbc','BBC One','BBCOne.uk')
    viaplay=channel(live,'daddylive','via','Viaplay Sports 1','ViaplaySports1.uk')
    guide(live,'freeview-guide','BBCOneEast.uk','BBC One East HD','Look East')
    guide(live,'freeview-guide','BBCOneLondonHD.uk','BBC One London HD','BBC London')
    guide(live,'epgshare-uk','Premier.Sports.1.HD.uk','Premier Sports 1 HD','Scottish Premiership')
    assert now_on(live,bbc)==['BBC London'] and now_on(live,viaplay)==['Scottish Premiership']


def test_word_order_matches_only_when_nothing_closer_exists(live):
    rakuten=channel(live,'iptv-uk','rak','Rakuten TV Action Movies UK (1080p)','RakutenTVActionMovies.es@UK')
    guide(live,'samsung-guide','GBBA1','Action Movies - Rakuten TV','Die Hard')
    assert now_on(live,rakuten)==['Die Hard']


def test_match_only_keeps_carried_channels(live):
    channel(live,'freestreams','es','DAZN 1 (ES)','DAZN1.es',country='ES')
    now=int(time.time())
    items=[{'epg_id':e,'title':e,'start':now,'end':now+60} for e in ('DAZN.1.es','Telecinco.es','DAZN.1.de')]
    kept,channels=live.matched_guide('epgshare-es',items,{'DAZN.1.es':'DAZN 1','Telecinco.es':'Telecinco','DAZN.1.de':'DAZN 1'})
    # Same display name, but only the Spanish ID belongs to this market's channel.
    assert set(channels)=={'DAZN.1.es'} and [p['epg_id'] for p in kept]==['DAZN.1.es']


def test_channels_without_listings_are_hidden_but_findable(live):
    listed=channel(live,'iptv-uk','a','Listed News','ListedNews.uk')
    hidden=channel(live,'iptv-uk','b','Red Button 9','RedButton9.uk')
    guide(live,'freeview-guide','ListedNews.uk','Listed News','Headlines')
    page=live.channels()
    assert [c['id'] for c in page['channels']]==[listed] and page['unlisted']==1
    assert {c['id'] for c in live.channels(listings='all')['channels']}=={listed,hidden}
    assert [c['id'] for c in live.channels(query='Red Button')['channels']]==[hidden]
    assert [c['id'] for c in live.channels(ids=hidden)['channels']]==[hidden]
