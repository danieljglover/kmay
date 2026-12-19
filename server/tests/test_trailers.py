import asyncio
import json
import os
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ['KMAY_TOKEN']='test-only-access-token-long-enough'
from fastapi.testclient import TestClient
import pytest
import main
import resolution
import trailers as module
from trailers import Trailers, candidates
from relay import Relay
from store import Store
from discovery import Discovery

AUTH={'Authorization':'Bearer test-only-access-token-long-enough'}
LATER=int(time.time())+86400


def video(vid,name,kind='Trailer',seconds=90,qualities=('DEF_1080p','DEF_720p','DEF_480p','DEF_AUTO')):
    urls=[{'videoDefinition':q,'videoMimeType':'M3U8' if q=='DEF_AUTO' else 'MP4',
           'url':f'https://imdb-video.media-imdb.com/{vid}/{q}.mp4?Expires={LATER}&Signature=x'} for q in qualities]
    return {'node':{'id':vid,'name':{'value':name},'contentType':{'displayName':{'value':kind}},'runtime':{'value':seconds},'playbackURLs':urls}}


def graph(*videos):
    return {'data':{'title':{'primaryVideos':{'edges':list(videos)}}}}


# Trimmed from IMDb's real responses (October 2026).
INCEPTION=graph(video('vi2959588889','10th Anniversary Dream Trailer',seconds=105,qualities=('DEF_720p','DEF_480p','DEF_SD')),
                video('vi4219471385','Inception -- Characters',seconds=123),
                video('vi402655001','Inception: Trailer #2',seconds=145,qualities=('DEF_720p','DEF_SD')),
                video('vi789882649','Inception',seconds=78))
GREYS=graph(video('vi1767425561','Official Trailer - Season 21',seconds=61),
            video('vi745981721','Official Teaser - Season 20',seconds=31,qualities=('DEF_720p','DEF_SD')),
            video('vi4176070937',"Grey's Anatomy: Season 20 (Australia)",seconds=61))
HOCUS=graph(video('vi100','Hocus Pocus',qualities=('DEF_SD','DEF_480p')),video('vi101','Clip',kind='Clip'))


def test_ranking_prefers_full_hd_main_trailers():
    assert [(o['id'],o['quality']) for o in candidates(INCEPTION)][:2]==[('vi789882649','1080p'),('vi4219471385','1080p')]
    greys=candidates(GREYS)
    assert (greys[0]['name'],greys[0]['quality'])==('Official Trailer - Season 21','1080p')
    assert [o['id'] for o in greys if o['quality']=='1080p'][-1]=='vi4176070937'


def test_floor_and_kinds():
    assert candidates(HOCUS)==[]
    assert candidates(graph(video('vi1','Spot',seconds=12),video('vi2','Full special',seconds=900)))==[]
    assert candidates(graph(video('vi3','Featurette',kind='Featurette')))==[]
    assert candidates({})==[] and candidates({'data':{'title':None}})==[]


def test_named_foreign_language_sorts_last_but_titles_do_not():
    found=candidates(graph(video('vi1','Official Trailer (German)'),video('vi2','French Trailer'),
                           video('vi3','Trailer',qualities=('DEF_720p',)),video('vi4','The French Dispatch: Official Trailer'),
                           video('vi5','Official Trailer (English Dubbed)')))
    assert [o['id'] for o in found if o['quality']=='1080p']==['vi4','vi5','vi1','vi2']
    assert found[2]['id']=='vi3'


class Content:
    def __init__(self,data):self.data=data
    async def read(self,size):
        value,self.data=self.data[:size],self.data[size:];return value
    async def iter_chunked(self,size):
        while self.data:yield await self.read(size)


class Upstream:
    def __init__(self,url,status=206,data=None,headers=None):
        self.url=url;self.status=status;self.closed=False
        self.content=Content(data if data is not None else b'\x00\x00\x00\x20ftypisom'+url.encode()+b'\x00'*64)
        self.headers=headers or {'Content-Type':'video/mp4','Content-Range':'bytes 0-99/100','Accept-Ranges':'bytes','Set-Cookie':'x'}
    def close(self):self.closed=True


class Network:
    def __init__(self,data,status=206):
        self.data=data;self.status=status;self.reads=0;self.opened=[]
    async def read(self,url,headers=None,limit=0,data=None):
        assert url==module.GRAPHQL and headers['x-imdb-client-name'] and 'variables' in json.loads(data)
        self.reads+=1;await asyncio.sleep(0);return json.dumps(self.data).encode(),url
    async def open(self,url,headers=None,method='GET',data=None):
        self.opened.append((url,dict(headers or {}),method))
        return Upstream(url,self.status(url) if callable(self.status) else self.status)


@pytest.fixture
def probe(monkeypatch):
    """Samples carry their URL, so each file can be given its own picture size and audio."""
    sizes={}
    async def inspect(data,timeout=3):
        url=data[12:].split(b'\x00')[0].decode()
        return next((v for k,v in sizes.items() if k in url),{'width':1920,'height':1080,'duration':60,'audio':True})
    monkeypatch.setattr(resolution,'inspect',inspect)
    return sizes


def test_probe_rejects_silent_and_low_resolution_files(probe):
    probe['vi789882649/DEF_1080p']={'width':1920,'height':1080,'duration':78,'audio':False}
    probe['vi4219471385/DEF_1080p']={'width':640,'height':360,'duration':123,'audio':True}
    probe['vi2959588889/DEF_720p']={'width':1280,'height':720,'duration':105,'audio':True}
    pick=asyncio.run(Trailers(Network(INCEPTION)).choose('tt1375666'))
    assert (pick['id'],pick['quality'],set(pick['variants']))==('vi2959588889','720p',{'720p'})
    # Only the best three files are sampled.
    probe['vi2959588889/DEF_720p']=None
    assert asyncio.run(Trailers(Network(INCEPTION)).choose('tt1375666')) is None


def test_lookups_are_cached_shared_and_refreshed(probe):
    network=Network(GREYS);trailers=Trailers(network)
    async def run():
        picks=await asyncio.gather(*(trailers.find('tt0413573') for _ in range(5)))
        assert {p['id'] for p in picks}=={'vi1767425561'} and network.reads==1
        await trailers.find('tt0413573');assert network.reads==1
        trailers.cache['tt0413573']['expires']=time.time()+600
        await trailers.find('tt0413573');assert network.reads==2
        assert await trailers.find('tt0107120') is not None
        network.data=HOCUS;trailers.cache.pop('tt0107120')
        assert await trailers.find('tt0107120') is None and network.reads==4
        await trailers.find('tt0107120');assert network.reads==4
    asyncio.run(run())


def test_unreachable_imdb_is_retried_soon(probe):
    class Down(Network):
        async def read(self,*args,**kwargs):self.reads+=1;raise OSError('offline')
    network=Down(GREYS);trailers=Trailers(network)
    assert asyncio.run(trailers.find('tt0413573')) is None
    assert trailers.cache['tt0413573']['failed'] and trailers.fresh(trailers.cache['tt0413573'])
    trailers.cache['tt0413573']['at']-=module.FAILED_SECONDS+1
    assert not trailers.fresh(trailers.cache['tt0413573'])


@pytest.fixture
def client(tmp_path,probe):
    main.TOKEN='test-only-access-token-long-enough'
    main.store=Store(tmp_path/'db')
    main.network=Network(GREYS)
    main.relay=Relay(main.network)
    main.discovery=Discovery(main.network,main.store,None)
    main.trailers=Trailers(main.network)
    return TestClient(main.app)


def test_status_lists_the_feature(client):
    assert client.get('/v1/status',headers=AUTH).json()['features']['trailers']==1


def test_trailer_api(client):
    assert client.get('/v1/trailers/tt0413573').status_code==401
    assert client.get('/v1/trailers/media/vi1767425561/1080p.mp4').status_code==401
    assert client.get('/v1/trailers/not-imdb',headers=AUTH).status_code==422
    body=client.get('/v1/trailers/tt0413573',headers=AUTH).json()
    assert body=={'available':True,'id':'vi1767425561','name':'Official Trailer - Season 21','seconds':61,'quality':'1080p',
                  'width':1920,'height':1080,'audio':True,'mime':'video/mp4','url':'/v1/trailers/media/vi1767425561/1080p.mp4',
                  'variants':{'1080p':'/v1/trailers/media/vi1767425561/1080p.mp4','720p':'/v1/trailers/media/vi1767425561/720p.mp4'}}
    # Only files this proxy chose are served.
    assert client.get('/v1/trailers/media/vi4176070937/1080p.mp4',headers=AUTH).status_code==404
    assert client.get('/v1/trailers/media/vi1767425561/4k.mp4',headers=AUTH).status_code==422
    response=client.get(body['url'],headers={**AUTH,'Range':'bytes=0-99'})
    assert response.status_code==206 and response.content.startswith(b'\x00\x00\x00\x20ftyp')
    assert response.headers['content-range']=='bytes 0-99/100' and response.headers['cache-control']=='no-store' and 'set-cookie' not in response.headers
    url,headers,method=main.network.opened[-1]
    assert 'vi1767425561/DEF_1080p.mp4' in url and headers=={'Range':'bytes=0-99'} and method=='GET'
    assert client.head(body['variants']['720p'],headers=AUTH).status_code==206
    assert main.trailers.active==0


def test_expired_link_is_looked_up_again(client):
    client.get('/v1/trailers/tt0413573',headers=AUTH)
    reads=main.network.reads
    refused=[]
    def status(url):
        refused.append(url);return 403 if len(refused)==1 else 206
    main.network.status=status
    assert client.get('/v1/trailers/media/vi1767425561/1080p.mp4',headers=AUTH).status_code==206
    assert main.network.reads==reads+1 and main.trailers.active==0


def test_document_instead_of_media_is_refused(client):
    client.get('/v1/trailers/tt0413573',headers=AUTH)
    async def page(url,headers=None,method='GET',data=None):return Upstream(url,200,b'<html>expired</html>',{'Content-Type':'text/html'})
    main.network.open=page
    assert client.get('/v1/trailers/media/vi1767425561/1080p.mp4',headers=AUTH).status_code==502
    assert main.trailers.active==0
