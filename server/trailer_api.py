"""Trailer lookup and media for the app's billboard, attached to the authenticated proxy."""
from typing import Literal
from fastapi import APIRouter, Depends, Path, Request


def router(get_trailers, authenticate):
    api = APIRouter(prefix='/v1/trailers', dependencies=[Depends(authenticate)])

    @api.get('/{imdb_id}')
    async def trailer(imdb_id: str = Path(pattern=r'^tt\d{5,10}$')):
        trailers = get_trailers()
        result = trailers.public(await trailers.find(imdb_id))
        # IMDb was unreachable: the app asks again later instead of remembering "no trailer".
        if not result['available'] and trailers.cache.get(imdb_id, {}).get('failed'):
            result['retry'] = True
        return result

    @api.api_route('/media/{video_id}/{quality}.mp4', methods=['GET', 'HEAD'])
    async def media(request: Request, quality: Literal['1080p', '720p'], video_id: str = Path(pattern=r'^vi\d{1,12}$')):
        return await get_trailers().stream(video_id, quality, request)
    return api
