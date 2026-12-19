"""Synthetic Live TV service and tagged audio fixtures for the Android debug app.

Run python tests/live_fixture.py, then adb reverse tcp:8799
tcp:8799. No production data or credentials are used. Only the explicit native
playback test contacts the public Mux sample stream; artwork is a generated PNG.

The line-up has 1,000 numbered test channels (the last ten without listings), a
Sky Sports Main Event row grouped from two sources, BBC One under a generic
category, mixed IPTV-org categories and programmes from five minutes to three
hours with gaps, episode numbers, artwork and NEW flags. Country packs are listed
but their refresh is stubbed.
"""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
import zlib
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from fastapi import FastAPI, Request, HTTPException, Header
from fastapi.responses import Response
import uvicorn
from live import Live
from live_api import router
from store import Store
from network import Network
from relay import Relay

live=None
MUX='https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8'


def png(width=32,height=18,rgb=(200,30,40)):
    chunk=lambda kind,data:struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
    rows=b''.join(b'\0'+bytes(rgb)*width for _ in range(height))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(rows))+chunk(b'IEND',b'')


class FixtureNetwork(Network):
    """Real network, except artwork and logos on fixture.invalid, which are generated."""
    async def read(self,url,*args,**kwargs):
        if url.startswith('https://fixture.invalid/'):return png(),url
        return await super().read(url,*args,**kwargs)


def channel(db,source,cid,name,epg,category,logo=''):
    data={'id':cid,'name':name,'epg_id':epg,'category':category,'country':'UK','language':'English','logo':logo,'streams':[{'id':cid+'-stream','url':MUX}]}
    db.execute('INSERT INTO live_channels VALUES (?,?,?,?)',(cid,source,epg,json.dumps(data)))


def programme(db,source,epg,start,end,title,**extra):
    data={'title':title,'start':start,'end':end,'epg_id':epg,'description':'A programme description for remote navigation and guide testing.',**extra}
    db.execute('INSERT OR REPLACE INTO live_programmes VALUES (?,?,?,?,?)',(source,epg,start,end,json.dumps(data)))


@asynccontextmanager
async def lifespan(app):
    global live
    with tempfile.TemporaryDirectory(prefix='kmay-live-test-') as directory:
        store=Store(Path(directory)/'test.sqlite');network=FixtureNetwork();await network.start()
        live=Live(store,network,None,Relay(network))
        live.start_refresh=lambda only=None:True  # country packs are listed, never downloaded
        db=store.db
        with db:
            db.execute('DELETE FROM live_sources')
            for sid,name in (('fixture','Test channels'),('fixture2','Second test source')):
                db.execute('INSERT INTO live_sources(id,config,updated) VALUES (?,?,?)',(sid,json.dumps({'id':sid,'name':name,'kind':'m3u','url':'https://example.invalid/'+sid,'enabled':True}),time.time()))
            start=int(time.time())//1800*1800
            for i in range(1000):
                cid=f'fixture-{i:04d}'
                channel(db,'fixture',cid,f'Channel {i:04d}',cid,'News' if i%2==0 else 'Sports',logo='https://fixture.invalid/logo.png' if i%3==0 else '')
                if i>=990:continue  # no published schedule
                for slot in range(7*48):
                    begin=start+slot*1800
                    programme(db,'fixture',cid,begin,begin+1800,f'Programme {slot:03d}',episode=f'S1 E{slot+1}',image='https://fixture.invalid/art.png' if slot%2==0 else '',new=slot%5==0)
            # One row from two sources, and channels on reviewed Sky numbers.
            channel(db,'fixture','main-a','Sky Sports Main Event','SkySportsMainEvent.uk','Sports')
            channel(db,'fixture2','main-b','Sky Sports Main Event HD','SkySportsMainEvent.uk@HD','Sports',logo='https://fixture.invalid/me.png')
            channel(db,'fixture2','bbc-one','BBC One','BBCOne.uk','Undefined',logo='https://fixture.invalid/bbc.png')
            channel(db,'fixture2','toons','Kids Toons','KidsToons.uk','Animation;Kids;Series')
            for epg in ('SkySportsMainEvent.uk','BBCOne.uk','KidsToons.uk'):
                # Five-minute and three-hour programmes with a one-hour gap.
                cursor=start-900
                for length,title in ((300,'Short bulletin'),(10800,'Long film'),(3600,None),(1800,'Late show'))*28:
                    if title:programme(db,'fixture2',epg,cursor,cursor+length,title,episode='S2 E4',subtitle='A subtitle',image='https://fixture.invalid/art.png',new=True)
                    cursor+=length
            event={'id':'event-fixture','name':'Test United v Example City','start':start+7200,'sport':'football','live':False}
            db.execute('INSERT INTO live_events VALUES (?,?,?,?)',('event-fixture','fixture',event['start'],json.dumps(event)))
        yield
        if live.task:live.task.cancel()
        await network.close();store.close()


app=FastAPI(lifespan=lifespan)


def authenticate(authorization: str=Header(default='')):
    if authorization!='Bearer fixture-token':raise HTTPException(401,'Invalid token')


app.include_router(router(lambda:live,authenticate))


@app.middleware('http')
async def delay(request,call_next):
    if request.query_params.get('q')=='slow':await asyncio.sleep(3)
    return await call_next(request)


@app.get('/test/audio/{code}.mp4')
def tagged_audio(code: str):
    # The Android playback check needs FFmpeg. TV guide tests on other
    # platforms can use the fixture without a local encoder.
    if code not in ('eng','spa'):
        raise HTTPException(404)
    with tempfile.TemporaryDirectory() as directory:
        clip = Path(directory)/'tone.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=size=320x180:rate=10:d=12',
                        '-f','lavfi','-i','sine=frequency=440:sample_rate=44100:duration=12',
                        '-metadata:s:a:0','language='+code,'-c:v','libx264','-c:a','aac',
                        '-movflags','+faststart',str(clip)],check=True)
        return Response(clip.read_bytes(),media_type='video/mp4')


@app.get('/test/sessions')
async def sessions():
    """Open live relay sessions, so device tests can check that a closed preview released its stream."""
    return {'live':sum(1 for s in live.relay.sessions.values() if s.live)}


@app.api_route('/relay/{sid}/{rid}/{tail:path}',methods=['GET','HEAD'])
async def media(sid: str,rid: str,tail: str,request: Request):return await live.relay.serve(sid,rid,tail,request)


if __name__=='__main__':uvicorn.run(app,host='127.0.0.1',port=8799,access_log=False)
