import asyncio
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from fastapi import HTTPException, Request
from relay import Relay
from verification import probe


class Content:
    def __init__(self,raw):self.raw=raw
    async def read(self,n):
        data,self.raw=self.raw[:n],self.raw[n:];return data
    async def iter_chunked(self,n):
        while self.raw:yield await self.read(n)


class Response:
    def __init__(self,raw,kind='application/vnd.apple.mpegurl',status=200):
        self.content=Content(raw);self.status=status;self.headers={'Content-Type':kind};self.url='https://media.example/live.m3u8';self.closed=False
    def close(self):self.closed=True


class Network:
    def __init__(self,replies):self.replies=list(replies);self.responses=[]
    async def open(self,*args):
        raw,kind,status=self.replies.pop(0);response=Response(raw,kind,status);self.responses.append(response);return response


GOOD=(b'#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXT-X-MEDIA-SEQUENCE:1\n#EXTINF:6,\na.ts\n','application/vnd.apple.mpegurl',200)
BAD=(b'<html><h1>504 Gateway Time-out</h1></html>','text/html',200)


def session(network):
    relay=Relay(network);relay.create('test',{'url':'https://media.example/live.m3u8','live':True},'http://testserver')
    sid,s=next(iter(relay.sessions.items()));rid=next(iter(s.resources))
    request=Request({'type':'http','method':'GET','scheme':'http','server':('testserver',80),'path':'/','headers':[]})
    return relay,sid,rid,request


def test_live_http_200_error_page_is_retried_before_reaching_player():
    network=Network([BAD,GOOD]);relay,sid,rid,request=session(network)
    result=asyncio.run(relay.serve(sid,rid,'live.m3u8',request))
    assert result.body.startswith(b'#EXTM3U') and b'<html' not in result.body
    assert relay.live_retries==1 and relay.invalid_upstream==1 and relay.active==0
    assert all(r.closed for r in network.responses)


def test_live_rejects_mislabeled_hls_and_bounds_cache_age():
    network=Network([GOOD]+[(BAD[0],'application/vnd.apple.mpegurl',200)]*6)
    relay,sid,rid,request=session(network)
    first=asyncio.run(relay.serve(sid,rid,'live.m3u8',request))
    cached=asyncio.run(relay.serve(sid,rid,'live.m3u8',request))
    assert first.body==cached.body and relay.cached_live_manifests==1
    s=relay.sessions[sid];url='https://media.example/live.m3u8';old=s.live_manifests[url]
    s.live_manifests[url]=(time.monotonic()-11,*old[1:])
    with pytest.raises(HTTPException) as error:asyncio.run(relay.serve(sid,rid,'live.m3u8',request))
    assert error.value.status_code==502 and relay.active==0
    assert all(r.closed for r in network.responses)


def test_live_media_prefix_is_not_lost_or_duplicated_after_retry():
    data=b'G'+b'\x00'*4095
    network=Network([BAD,(data,'video/mp2t',200)]);relay,sid,rid,request=session(network)
    # Segment URL prevents treating transport-stream bytes as a playlist.
    async def opened(*args):
        raw,kind,status=network.replies.pop(0);r=Response(raw,kind,status);r.url='https://media.example/a.ts';network.responses.append(r);return r
    network.open=opened
    async def run():
        response=await relay.serve(sid,rid,'a.ts',request)
        return b''.join([part async for part in response.body_iterator])
    assert asyncio.run(run())==data and relay.bytes==len(data) and relay.active==0


def test_live_probe_recovers_from_error_document(monkeypatch):
    import verification
    calls=[]
    async def once(network,stream,full_hd=False):
        calls.append(1)
        if len(calls)==1:raise ValueError('Host returned a document instead of media')
        return ['media']
    monkeypatch.setattr(verification,'probe_once',once)
    assert asyncio.run(probe(None,{'live':True}))==['media'] and len(calls)==2


@pytest.mark.asyncio
async def test_live_token_renewal_keeps_player_urls_and_runs_in_background():
    ready=asyncio.Event();calls=[]
    async def renew():
        calls.append(1);await ready.wait()
        return {'url':'https://new.example/channel/live.m3u8?token=fresh','headers':{'referer':'https://player.example/'}}
    relay=Relay(None)
    result=relay.create('ntv',{'url':'https://old.example/channel/live.m3u8?token=old','live':True},'http://proxy',renew=renew)
    sid=result['session_id'];s=relay.sessions[sid];rid=next(iter(s.resources))
    child=relay.register(sid,'https://old.example/channel/a.ts?token=old&part=1','http://proxy').split('/')[-2]
    outside=relay.register(sid,'https://old.example/another/channel.vtt?token=separate','http://proxy').split('/')[-2]
    s.renew_at=0;relay.renew_if_due(s);relay.renew_if_due(s)
    await asyncio.sleep(0)
    assert calls==[1] and relay.target(s,rid,'live.m3u8').endswith('token=old')
    ready.set();await s.renewal
    assert relay.target(s,rid,'live.m3u8')=='https://new.example/channel/live.m3u8?token=fresh'
    assert relay.target(s,child,'a.ts')=='https://new.example/channel/a.ts?token=fresh&part=1'
    assert relay.target(s,outside,'channel.vtt')=='https://old.example/another/channel.vtt?token=separate'
    assert relay.live_renewals==1 and s.origin=='new.example' and s.renew_at>time.monotonic()+230
    assert result['session_id']==sid and s.reverse[(s.stream_url,False)]==rid
    await relay.close()


@pytest.mark.asyncio
async def test_failed_renewal_preserves_old_stream_then_recovers():
    calls=[]
    async def renew():
        calls.append(1)
        if len(calls)==1:raise OSError('temporary provider failure')
        return {'url':'https://media.example/live.m3u8?token=new'}
    relay=Relay(None);relay.create('ntv',{'url':'https://media.example/live.m3u8?token=old','live':True},'http://proxy',renew=renew)
    s=next(iter(relay.sessions.values()));before=dict(s.resources)
    s.renew_at=0;relay.renew_if_due(s);await s.renewal
    assert s.resources==before and relay.live_renewal_failures==1
    assert time.monotonic()<s.renew_at<=time.monotonic()+15
    s.renew_at=0;relay.renew_if_due(s);await s.renewal
    assert relay.live_renewals==1 and s.stream_url.endswith('token=new')
    await relay.close()


@pytest.mark.asyncio
async def test_release_cancels_inflight_renewal():
    started=asyncio.Event();cancelled=asyncio.Event()
    async def renew():
        started.set()
        try:await asyncio.Event().wait()
        finally:cancelled.set()
    relay=Relay(None);result=relay.create('ntv',{'url':'https://media.example/live.m3u8','live':True},'http://proxy',renew=renew)
    s=relay.sessions[result['session_id']];s.renew_at=0;relay.renew_if_due(s)
    await started.wait();relay.release(result['session_id'])
    with pytest.raises(asyncio.CancelledError):await s.renewal
    assert cancelled.is_set() and not relay.sessions
