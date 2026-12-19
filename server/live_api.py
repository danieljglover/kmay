"""Versioned live API, attached to the existing authenticated proxy."""
import asyncio
import hashlib
import json
from collections import OrderedDict
from contextlib import suppress
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
import lineup as rules


class Source(BaseModel):
    id: str | None = Field(default=None,max_length=100,pattern=r'^[A-Za-z0-9_-]+$')
    name: str = Field(min_length=1,max_length=160)
    kind: Literal['m3u','xmltv']
    url: str = Field(max_length=2048)
    enabled: bool = True


class Target(BaseModel):
    kind: Literal['channel','event']
    id: str = Field(min_length=1,max_length=100)
    excluded: list[str] = Field(default_factory=list,max_length=24)
    preferred: str = Field(default='',max_length=100)


class Mapping(BaseModel):
    channel_id: str = Field(max_length=100)
    epg_id: str = Field(max_length=200)
    source: str = Field(default='',max_length=100)


def router(get_live, authenticate):
    # Keep short database operations on the event-loop thread with imports.
    # A request cannot observe a half-replaced snapshot on the shared connection.
    api=APIRouter(prefix='/v1/live',dependencies=[Depends(authenticate)])

    @api.get('/capabilities')
    async def capabilities():
        # version stays 1 for APK 2.3; newer apps check features.
        return {'version':1,'guide_days':7,'sports':True,'reminders':'in-app','dvr':False,
                'features':{'lineup':1,'search':1,'art':1,'countries':1}}

    etags={}
    @api.get('/lineup')
    async def lineup(country: str=Query('',max_length=10),etag: str=Query('',max_length=64)):
        """Every guide row for one country; the app filters genres, favourites and listings locally."""
        live=get_live();data=live.lineup()
        counts={}
        for row in data['rows']:counts[row['country']]=counts.get(row['country'],0)+1
        country=country.casefold() or ('uk' if 'uk' in counts else next(iter(sorted(counts)),'uk'))
        rows=[r for r in data['rows'] if r['country']==country]
        key=(id(data),country)
        if key not in etags:etags.clear();etags[key]=hashlib.sha1(json.dumps(rows,sort_keys=True).encode()).hexdigest()[:20]
        if etag and etag==etags[key]:return {'unchanged':True,'etag':etag}
        genres=[{'name':g,'rows':sum(1 for r in rows if r['genre']==g)} for g in rules.GENRES]
        return {'etag':etags[key],'country':country,'countries':live.countries(counts),'genres':[g for g in genres if g['rows']],'rows':rows}

    @api.get('/sources')
    async def sources():
        live=get_live()
        return {'sources':live.sources(),'refreshing':live.lock.locked(),
                'candidates':sum((live.store.get('live_candidates:'+sid,[]) for sid in ('champagne-tv','champagne-sports')),[])}

    @api.post('/sources')
    async def save(source: Source):
        try:return {'id':get_live().save_source(source.model_dump(exclude_none=True))}
        except ValueError as exc:raise HTTPException(400,str(exc)) from None

    @api.post('/sources/{sid}/{action}')
    async def source_action(sid: str, action: Literal['enable','disable','remove']):
        try:get_live().source_action(sid,action)
        except ValueError as exc:raise HTTPException(404,str(exc)) from None
        return {'ok':True}

    @api.get('/channels')
    async def channels(offset: int=Query(0,ge=0),limit: int=Query(50,ge=1,le=100),q: str=Query('',max_length=200),category: str='',country: str='',language: str='',ids: str=Query('',max_length=20000),hidden: str=Query('',max_length=20000),order: str=Query('',max_length=20000),listings: str=Query('',pattern='^(all)?$')):
        return get_live().channels(offset,limit,q,category,country,language,ids,hidden,order,listings)

    @api.get('/categories')
    async def categories():
        live=get_live();enabled=live.enabled()
        import json
        values=[json.loads(data) for source,data in live.db.execute('SELECT source,data FROM live_channels') if source in enabled]
        return {key:sorted({v[key] for v in values if v.get(key)}) for key in ('category','country','language')}

    @api.get('/guide')
    async def guide(ids: str=Query(max_length=5000),start: int=Query(ge=0),end: int=Query(ge=0)):
        channels=ids.split(',')
        if len(channels)>100 or end<=start or end-start>7*86400:raise HTTPException(400,'Use up to 100 channels and a seven-day window')
        return {'programmes':get_live().guide(channels,start,end)}

    @api.post('/mapping')
    async def mapping(value: Mapping):
        # A g: row maps its representative channel.
        try:get_live().set_mapping(value.channel_id,value.epg_id,value.source)
        except ValueError as exc:raise HTTPException(404,str(exc)) from None
        return {'ok':True}

    @api.get('/search')
    async def search(q: str=Query(min_length=1,max_length=200),country: str=Query('',max_length=10)):
        return {'results':get_live().search(q,country.casefold())}

    @api.get('/guide-channels')
    async def guide_channels(q: str=Query('',max_length=200)):
        live=get_live();enabled=live.enabled()
        rows=live.db.execute('SELECT source,epg,name FROM live_guide_channels WHERE lower(name) LIKE ? ORDER BY name LIMIT 200',('%'+q.lower()+'%',))
        return {'channels':[{'source':source,'epg_id':epg,'name':name} for source,epg,name in rows if source in enabled]}

    @api.get('/events')
    async def events(mode: Literal['all','today','live','upcoming']='today',sport: str='',offset: int=Query(0,ge=0),limit: int=Query(50,ge=1,le=100),timezone: str=Query('Europe/London',max_length=100)):
        # Playback locations and provider references stay on the server.
        try:events=get_live().events(mode,sport,timezone)
        except (KeyError,ValueError):raise HTTPException(400,'Unknown timezone') from None
        return {'events':[{k:v for k,v in e.items() if k not in ('sources','page')} for e in events[offset:offset+limit]],'total':len(events)}

    @api.get('/countries')
    async def countries():return {'countries':get_live().countries()}

    @api.post('/countries/{cc}/{action}')
    async def country(cc: str,action: Literal['enable','disable']):
        try:return {'sources':get_live().set_country(cc.casefold(),action=='enable')}
        except ValueError as exc:raise HTTPException(400,str(exc)) from None

    @api.post('/refresh',status_code=202)
    async def refresh():return {'started':get_live().start_refresh()}

    @api.post('/resolve')
    async def resolve(target: Target,request: Request):
        task=asyncio.create_task(get_live().resolve(target.model_dump(),str(request.base_url).rstrip('/'),target.excluded,target.preferred))
        try:
            while not task.done():
                await asyncio.wait({task},timeout=0.25)
                if await request.is_disconnected():
                    task.cancel()
                    raise HTTPException(499,'Playback request cancelled')
            return await task
        except HTTPException:raise
        except ValueError:raise HTTPException(404,'Channel or event unavailable') from None
        except Exception:raise HTTPException(502,'Live provider unavailable') from None
        finally:
            if not task.done():task.cancel()
            with suppress(asyncio.CancelledError,Exception):await task

    @api.get('/options')
    async def options(kind: Literal['channel','event'],id: str=Query(max_length=100)):
        try:return {'sources':await get_live().options({'kind':kind,'id':id})}
        except ValueError:raise HTTPException(404,'Channel or event unavailable') from None
        except Exception:raise HTTPException(502,'Unable to load source choices') from None

    @api.post('/sessions/{sid}/release')
    async def release(sid: str):
        live=get_live()
        session=live.relay.sessions.get(sid)
        if session and session.live:live.relay.release(sid)
        return {'ok':True}

    images=OrderedDict()
    async def image(url,age):
        """Fetch a stored logo/artwork URL (never one the client supplies), keeping a small LRU."""
        if url not in images:
            raw,_=await get_live().network.read(url,limit=2_000_000)
            mime='image/png' if raw.startswith(b'\x89PNG') else 'image/jpeg' if raw.startswith(b'\xff\xd8') else 'image/webp' if raw.startswith(b'RIFF') and raw[8:12]==b'WEBP' else ''
            if not mime:raise ValueError()
            images[url]=(raw,mime)
            while len(images)>200 or sum(len(r) for r,_ in images.values())>32_000_000:images.popitem(last=False)
        images.move_to_end(url);raw,mime=images[url]
        return Response(raw,media_type=mime,headers={'Cache-Control':f'private, max-age={age}'})

    @api.get('/logo/{cid}')
    async def logo(cid: str):
        try:return await image(get_live().logo_url(cid),3600)
        except Exception:raise HTTPException(404,'Logo unavailable') from None

    @api.get('/art')
    async def art(source: str=Query(max_length=100),epg: str=Query(max_length=200),start: int=Query(ge=0)):
        try:return await image(get_live().art_url(source,epg,start),86400)
        except Exception:raise HTTPException(404,'Artwork unavailable') from None
    return api
