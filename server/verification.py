"""Bounded playback checks shared by daily verification and interactive resolution."""
import asyncio
import aiohttp
import speech
import re
import time
from datetime import datetime
from urllib.parse import urljoin,urlsplit
from defusedxml.ElementTree import fromstring
import xml.etree.ElementTree as ET
import pngts
import audio
import labels
import resolution

# Adverts, trailers and sign-in clips are shorter or smaller than any programme.
MIN_VOD_SECONDS=240
MIN_VOD_BYTES=8_000_000


def looks_like_media(data):
    """Segment bytes, whatever the server labels them: MPEG-TS, fragmented MP4, ADTS or ID3 audio."""
    if len(data)>188 and data[0]==0x47 and data[188]==0x47:return True
    return data[4:8] in (b'ftyp',b'styp',b'moof',b'sidx',b'moov') or data[:3]==b'ID3' or data[:2] in (b'\xff\xf1',b'\xff\xf9')


def ts_offset(data):
    """Some hosts disguise segments behind a fake image header; find the first MPEG-TS packet run."""
    for i in range(min(len(data)-377,4096)):
        if data[i]==0x47 and data[i+188]==0x47 and data[i+376]==0x47:return i
    return -1


def scoped_headers(headers,origin,target):
    return {k:v for k,v in headers.items() if urlsplit(origin).netloc==urlsplit(target).netloc or k.lower() not in ('cookie','authorization')}


def hls_attributes(line):
    return {m[0]:m[1].strip('"') for m in re.findall(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)',line)}


async def media_header(network, stream, target):
    """Read at most 512 KiB locally. Never give ffprobe a provider URL or headers."""
    headers = scoped_headers(stream.get('headers', {}), stream['url'], target)
    response = await network.open(target, {**headers, 'Range': 'bytes=0-524287'})
    try:
        if response.status not in (200, 206):
            raise ValueError('Media bytes unavailable')
        data = bytearray()
        while len(data) < 524288:
            chunk = await response.content.read(524288-len(data))
            if not chunk:
                break
            data.extend(chunk)
        return bytes(data)
    finally:
        response.close()


async def verify_muxed(network, stream, target):
    data = await media_header(network, stream, target)
    offset = 0 if looks_like_media(data) else max(0, ts_offset(data))
    info = await resolution.inspect(data[offset:])
    audio.require_single_track(info.get('audio_languages', []) if info else [])
    stream['width'], stream['height'] = info['width'], info['height']
    if info['duration'] >= MIN_VOD_SECONDS:
        stream['_duration'] = info['duration']


def hls_audio(lines, live):
    tracks = {}
    for entry in lines:
        if not entry.startswith('#EXT-X-MEDIA:'):
            continue
        attrs = hls_attributes(entry)
        if attrs.get('TYPE') != 'AUDIO' or not attrs.get('GROUP-ID'):
            continue
        tag, name = attrs.get('LANGUAGE'), attrs.get('NAME', '')
        if live or audio.english_track(tag, name):
            order = audio.preference(tag, name, attrs.get('DEFAULT') == 'YES')
            tracks.setdefault(attrs['GROUP-ID'], []).append((order, entry))
    return {group:[entry for _,entry in sorted(rows,key=lambda t:t[0])] for group,rows in tracks.items()}


def absolute_hls(lines, url):
    # Keep relative media and key references tied to the final URL after redirects.
    return '\n'.join(re.sub(r'URI="([^"]+)"', lambda m: 'URI="'+urljoin(url,m[1])+'"', entry)
                     if entry.startswith('#') else urljoin(url,entry) for entry in lines)+'\n'


def hls_timeline(lines, url):
    timeline, seconds = [], 0.0
    for line in lines:
        if line.startswith('#EXTINF:'):
            seconds = float(line[8:].split(',')[0])
        elif not line.startswith('#'):
            timeline.append([urljoin(url,line), seconds])
            seconds = 0.0
    return timeline


def sample_windows(timeline, url):
    """A few short windows spread across the programme, clear of titles and credits."""
    duration = sum(seconds for _,seconds in timeline)
    windows = []
    for fraction in speech.positions(url):
        elapsed, length, window = 0.0, 0.0, []
        for target, seconds in timeline:
            elapsed += seconds
            if elapsed <= duration*fraction:
                continue
            window.append(target)
            length += seconds
            if length >= speech.WINDOW_SECONDS or len(window) >= 6:
                break
        if window:
            windows.append(window)
    return windows


def pin_hls(lines, url, variant, selected_audio):
    """Only one tested variant and rendition. Keep non-audio groups such as subtitles."""
    kept = []
    skip = False
    for entry in lines:
        if skip:
            skip = False
            continue
        if entry.startswith('#EXT-X-STREAM-INF:'):
            skip = True
            continue
        if entry.startswith('#EXT-X-I-FRAME-STREAM-INF:'):
            continue
        if entry.startswith('#EXT-X-MEDIA:') and hls_attributes(entry).get('TYPE') == 'AUDIO':
            if entry != selected_audio:
                continue
            entry = re.sub(r',(?:DEFAULT|AUTOSELECT)=(?:YES|NO)(?=,|$)', '', entry)
            if not hls_attributes(entry).get('LANGUAGE'):
                entry += ',LANGUAGE="en"'
            entry += ',DEFAULT=YES,AUTOSELECT=YES'
        kept.append(entry)
    return absolute_hls(kept+list(variant), url)


async def verify_hls(network, stream, raw, url, overrides, depth=0, label='Video', full_hd=False,
                     external_audio=False):
    """Verify a usable English rendition before testing its video or trying another variant."""
    if depth > 4:
        raise ValueError('Media manifest nesting exceeded')
    lines = [line.strip() for line in raw.decode('utf-8-sig').splitlines() if line.strip()]
    if not lines or lines[0] != '#EXTM3U':
        raise ValueError('Host returned a document instead of media')
    variants = [(line, lines[i+1]) for i,line in enumerate(lines[:-1]) if line.startswith('#EXT-X-STREAM-INF:')]
    headers = stream.get('headers', {})
    origin = stream['url']
    live = stream.get('live', False)
    if variants:
        async def child_playlist(uri, kind, has_audio):
            child_url = urljoin(url,uri)
            child_raw, final = await network.read(child_url, scoped_headers(headers,origin,child_url), limit=4_000_000)
            # Only commit a variant's measured size and timeline after it passes.
            child = dict(stream)
            targets = await verify_hls(network, child, child_raw, final, overrides, depth+1, kind, full_hd, has_audio)
            if kind == 'Video':
                stream.update(child)
            if final in overrides:
                overrides[child_url] = overrides[final]
            return targets

        choices, checked_audio = [], {}
        groups = hls_audio(lines, live)
        for line, child in variants:
            attrs = hls_attributes(line)
            group = attrs.get('AUDIO')
            tracks = groups.get(group, [])
            if group and not tracks and not live:
                continue
            size = resolution.parse(attrs.get('RESOLUTION'))
            rank = 0 if live else resolution.quality(*size)
            choices.append((rank, int(attrs.get('BANDWIDTH','0')), line, child, tracks))
        last_error = ValueError(audio.ENGLISH_REQUIRED)
        for _, _, line, child, tracks in sorted(choices, key=lambda v: v[:2], reverse=True)[:6]:
            for track in tracks[:6] or [None]:
                uri = hls_attributes(track).get('URI') if track else None
                if uri:
                    # Several variants often share one soundtrack. Never spend the
                    # rest of the comparison checking the same rejected dub.
                    if uri not in checked_audio:
                        try:
                            await child_playlist(uri, 'Audio', True)
                            checked_audio[uri] = None
                        except (ValueError, OSError, aiohttp.ClientError) as exc:
                            checked_audio[uri] = exc
                    if checked_audio[uri] is not None:
                        last_error = checked_audio[uri]
                        continue
                try:
                    targets = await child_playlist(child, label, external_audio or bool(uri))
                    overrides[url] = pin_hls(lines, url, (line, child), track)
                    width, height = resolution.parse(hls_attributes(line).get('RESOLUTION'))
                    if label == 'Video' and height and not stream.get('height'):
                        stream['width'], stream['height'] = width, height
                    return targets
                except (ValueError, OSError, aiohttp.ClientError) as exc:
                    last_error = exc
                    if uri:
                        # This video failed independently of the separate audio.
                        break
        raise last_error
    segments = [urljoin(url,line) for line in lines if not line.startswith('#')]
    if not stream.get('live') and label != 'Audio' and '#EXT-X-ENDLIST' in lines:
        if sum(float(m) for m in re.findall(r'^#EXTINF:([\d.]+)','\n'.join(lines),re.M)) < MIN_VOD_SECONDS:
            raise ValueError('Video is too short; likely an advert or trailer')
    if not segments:
        raise ValueError('Empty HLS playlist')
    # Check the start and several later segments, rather than only two video bytes.
    selected = segments[-2:] if stream.get('live') else list(dict.fromkeys(segments[min(i,len(segments)-1)] for i in (0,1,2,5,8,12)))
    resources = [(target, 'Audio segment' if label == 'Audio' else 'Later media segment') for target in selected]
    for line in lines:
        if line.startswith(('#EXT-X-KEY:', '#EXT-X-MAP:')):
            attrs = hls_attributes(line)
            if attrs.get('METHOD') not in (None,'NONE','AES-128'):
                raise ValueError('Unsupported encrypted HLS stream')
            if attrs.get('URI'):
                resources.append((urljoin(url,attrs['URI']), 'Media initialization or key'))
    encrypted = any(line.startswith('#EXT-X-KEY:') and hls_attributes(line).get('METHOD') not in (None,'NONE') for line in lines)
    timeline = hls_timeline(lines, url) if not live else []
    if not live and (label == 'Audio' or not external_audio):
        # A separate rendition is checked before the video. For a muxed stream there
        # must be exactly one track, so the one we heard is also the one we relay.
        maps = {hls_attributes(line).get('URI') for line in lines if line.startswith('#EXT-X-MAP:')}
        if encrypted or len(maps) > 1 or any(line.startswith('#EXT-X-BYTERANGE:') for line in lines):
            raise ValueError(audio.ENGLISH_REQUIRED)
        init = urljoin(url, next(iter(maps))) if maps else None
        if label == 'Video':
            await verify_muxed(network, stream, init or selected[0])
        await speech.verify_segments(network, stream, sample_windows(timeline, url), init)
    slots = asyncio.Semaphore(4)
    async def check(target, kind):
        async with slots:
            response = await network.open(target,scoped_headers(headers,origin,target))
            try:
                if response.status not in (200,206):
                    raise ValueError(f'{kind} unavailable (HTTP {response.status})')
                data = await response.content.read(1024)
                if not data:
                    raise ValueError(f'{kind} unavailable')
                # Hosts often mislabel real segments as web pages; trust the bytes first.
                # Encrypted segments and keys are opaque, but never markup.
                opaque=(encrypted or kind=='Media initialization or key') and not data.lstrip().startswith((b'<',b'{'))
                if looks_like_media(data) or ts_offset(data)>=0 or opaque:
                    return
                if any(t in response.headers.get('Content-Type','').lower() for t in ('text/','json','mpegurl','dash+xml')) or data.lstrip().lower().startswith((b'<html',b'<!doctype')):
                    raise ValueError(f'{kind} was not media')
            finally:
                response.close()
    tasks = [asyncio.create_task(check(*item)) for item in dict.fromkeys(resources)]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
    if stream.get('unwrap')=='png' and label!='Audio':
        # The relay decodes these images; prove a real segment decodes to MPEG-TS.
        data,_=await network.read(selected[0],scoped_headers(headers,origin,selected[0]),limit=40_000_000)
        await asyncio.to_thread(pngts.unwrap,data)
    if not live:
        # Freeze the exact media lists we checked as well as the master. A second
        # upstream request must not silently substitute a different rendition.
        overrides[url] = absolute_hls(lines, url)
        if label == 'Video':
            stream['_timeline'],stream['_warm']=timeline,selected
    return [selected[0],selected[-1]]


def iso_duration(value):
    match=re.fullmatch(r'P(?:(\d+(?:\.\d+)?)D)?T?(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?',value or 'PT0S')
    if not match:raise ValueError('Unsupported DASH duration')
    return sum(float(v or 0)*scale for v,scale in zip(match.groups(),(86400,3600,60,1)))


def dash_segment(raw,url,live=False):
    return dash_resource(fromstring(raw), url, live)


def dash_windows(attrs, timeline, duration, render, url):
    """Address static DASH clips by their actual Number or Time, including repeats."""
    scale = int(attrs.get('timescale', 1))
    if scale <= 0:
        raise ValueError('Invalid DASH timescale')
    offset = int(attrs.get('presentationTimeOffset', 0))
    number = int(attrs.get('startNumber', 1))
    entries = list(timeline) if timeline is not None else [dict(d=attrs.get('duration', 0), r=-1, t=offset)]
    tick, runs = 0, []
    for index, entry in enumerate(entries):
        tick = int(entry.get('t', tick))
        length = int(entry.get('d', 0))
        count = int(entry.get('r', 0)) + 1
        if length <= 0:
            return []
        if count <= 0:
            end = entries[index + 1].get('t') if index+1 < len(entries) else None
            boundary = int(end) if end is not None else offset + int(duration * scale)
            count = max(0, (boundary - tick + length - 1) // length)
        runs.append((tick, length, count, number))
        tick += length * count
        number += count
    if not runs:
        return []
    first = runs[0][0]
    windows = []
    for fraction in speech.positions(url):
        position = first + int((tick-first) * fraction)
        window, elapsed = [], 0
        for start, length, count, number in runs:
            index = max(0, (position-start)//length)
            while index < count and elapsed < scale*speech.WINDOW_SECONDS and len(window) < 6:
                window.append(render(number+index, start+length*index))
                elapsed += length
                index += 1
            if elapsed >= scale*speech.WINDOW_SECONDS or len(window) >= 6:
                break
        if window:
            windows.append(window)
    return windows


def dash_resource(root, url, live=False, representation=None, initialization=False, samples=False):
    dynamic=live and root.get('type')=='dynamic'
    seconds=iso_duration
    def tag(n):return n.tag.split('}')[-1]
    def walk(node,base,template=None,segment_list=None,period_start=0,period_duration=0):
        if tag(node)=='Period':
            period_start=seconds(node.get('start','PT0S'))
            if samples:
                period_duration=seconds(node.get('duration') or root.get('mediaPresentationDuration') or 'PT0S')
        bases=[c for c in node if tag(c)=='BaseURL']
        if bases:base=urljoin(base,bases[0].text or '')
        templates=[c for c in node if tag(c)=='SegmentTemplate']
        if templates:
            attrs=dict(template[0]) if template else {}
            attrs.update(templates[0].attrib)
            timeline=next((c for c in templates[0] if tag(c)=='SegmentTimeline'),template[1] if template else None)
            template=(attrs,timeline)
        lists=[c for c in node if tag(c)=='SegmentList']
        if lists:segment_list=lists[0]
        if tag(node)=='Representation':
            if representation is not None and representation is not node:
                return None
            if template:
                attrs,timeline=template
                media=attrs.get('initialization' if initialization else 'media')
                if initialization and not media:return None
                if not media:raise ValueError('DASH template has no media segment')
                first=next(iter(timeline),None) if timeline is not None else None
                values={'RepresentationID':node.get('id',''),'Bandwidth':node.get('bandwidth','0'),
                        'Number':attrs.get('startNumber','1'),'Time':first.get('t','0') if first is not None else '0'}
                if dynamic:
                    scale=int(attrs.get('timescale','1'))
                    if scale<=0:raise ValueError('Invalid DASH timescale')
                    availability=root.get('availabilityStartTime')
                    edge=None
                    if availability:
                        epoch=datetime.fromisoformat(availability.replace('Z','+00:00')).timestamp()
                        edge=(time.time()-epoch-period_start-seconds(root.get('suggestedPresentationDelay','PT6S')))*scale+int(attrs.get('presentationTimeOffset','0'))
                    if timeline is not None:
                        tick=0;number=int(attrs.get('startNumber','1'));chosen=None
                        entries=list(timeline)
                        for index,entry in enumerate(entries):
                            tick=int(entry.get('t',tick));duration=int(entry.get('d','0'));repeat=int(entry.get('r','0'))
                            if duration<=0:raise ValueError('Invalid DASH segment duration')
                            if repeat<0:
                                boundary=int(entries[index+1].get('t')) if index+1<len(entries) and entries[index+1].get('t') else edge
                                if boundary is None:raise ValueError('Unbounded live DASH timeline')
                                repeat=max(0,int((boundary-tick)/duration)-1)
                            take=repeat if edge is None else min(repeat,int((edge-tick)/duration)-1)
                            if take>=0:chosen=(tick+take*duration,number+take)
                            tick+=(repeat+1)*duration;number+=repeat+1
                        if chosen is None:raise ValueError('No complete live DASH segment')
                        values['Time'],values['Number']=map(str,chosen)
                    else:
                        duration=int(attrs.get('duration','0'))
                        if edge is None or duration<=0:raise ValueError('Live DASH needs a timeline or availability start')
                        index=max(0,int((edge-int(attrs.get('presentationTimeOffset','0')))/duration)-1)
                        values['Number']=str(int(attrs.get('startNumber','1'))+index)
                        values['Time']=str(index*duration+int(attrs.get('presentationTimeOffset','0')))
                def render(number, tick):
                    def replace(m):
                        value = {'Number': str(number), 'Time':str(tick)}.get(m[1], values[m[1]])
                        return value.zfill(min(32,int(m[2]))) if m[2] else value
                    name=re.sub(r'\$(RepresentationID|Bandwidth|Number|Time)(?:%0(\d+)d)?\$',replace,media)
                    if '$' in name:raise ValueError('Unsupported DASH template')
                    return urljoin(base,name)
                if samples:
                    return dash_windows(attrs, timeline, period_duration, render, url)
                return render(values['Number'], values['Time'])
            if initialization:
                if segment_list is not None:
                    init = segment_list.find('{*}Initialization')
                    if init is not None and init.get('sourceURL'):
                        return urljoin(base,init.get('sourceURL'))
                return None
            if segment_list is not None:
                segments=[c for c in segment_list if tag(c)=='SegmentURL']
                if samples:
                    if any(item.get('mediaRange') for item in segments):
                        raise ValueError(audio.ENGLISH_REQUIRED)
                    seconds_each = float(segment_list.get('duration',1))/max(1,int(segment_list.get('timescale', 1)))
                    return sample_windows([(urljoin(base,c.get('media','')),seconds_each) for c in segments], url)
                segment=(segments[-1] if dynamic else segments[0]) if segments else None
                if segment is not None:return urljoin(base,segment.get('media',''))
            if base!=url and not base.endswith('/'):return None if samples else base
        for child in node:
            if tag(child) in ('Period','AdaptationSet','Representation'):
                found=walk(child,base,template,segment_list,period_start,period_duration)
                if found is not None:return found
    segment=walk(root,url)
    if not segment and not initialization and not samples:raise ValueError('DASH has no supported media segment')
    return segment


def dash_type(group, rep):
    for node in (rep, group):
        kind = (node.get('contentType') or node.get('mimeType', '').partition('/')[0]).lower()
        codec = node.get('codecs', '').lower()
        if kind in ('audio','video','text'):
            return kind
        if codec.startswith(('mp4a','ac-3','ec-3','opus','vorbis','flac')) or node.get('audioSamplingRate'):
            return 'audio'
        if codec.startswith(('avc','hev','hvc','vp9','vp0','av01')) or node.get('width') or node.get('height'):
            return 'video'
        if codec.startswith(('stpp','wvtt')) or node.get('mimeType') == 'application/ttml+xml':
            return 'text'
    return None


def dash_choices(period):
    """Identify the playable tracks before requesting bytes from any period."""
    tracks = {'audio': [], 'video': []}
    for group in period.findall('{*}AdaptationSet'):
        for rep in group.findall('{*}Representation'):
            kind = dash_type(group, rep)
            if kind not in tracks:
                continue
            bitrate = int(rep.get('bandwidth', '0'))
            if kind == 'audio':
                language = rep.get('lang') or group.get('lang')
                name = group.findtext('{*}Label', '')
                if not audio.english_track(language, name):
                    continue
                role = ' '.join(r.get('value', '') for r in group.findall('{*}Role'))
                order = (*audio.preference(language, name+' '+role, role == 'main'), -bitrate)
            else:
                width = int(rep.get('width') or group.get('width') or 0)
                height = int(rep.get('height') or group.get('height') or 0)
                order = (-resolution.quality(width, height), -height, -bitrate)
            tracks[kind].append((order, group, rep))
    if not tracks['audio']:
        raise ValueError(audio.ENGLISH_REQUIRED)
    if not tracks['video']:
        raise ValueError('No supported DASH video track')
    return tracks


async def verify_dash(network, stream, root, url):
    """Pin both tested representations in every VOD period. Leave subtitles alone."""
    periods = root.findall('{*}Period')
    if not periods or root.get('type','static') != 'static':
        raise ValueError('Expected a static DASH film or episode')
    choices = [dash_choices(period) for period in periods]
    headers, origin = stream.get('headers',{}), stream['url']
    targets = []
    for period, tracks in zip(periods, choices):
        kept = set()
        for kind, candidates in tracks.items():
            for _, group, rep in sorted(candidates, key=lambda t:t[0])[:6]:
                try:
                    target = dash_resource(root, url, representation=rep)
                    init = dash_resource(root, url, representation=rep, initialization=True)
                    if kind == 'audio' and any(n.findall('{*}ContentProtection') for n in (rep,group)):
                        raise ValueError(audio.ENGLISH_REQUIRED)
                    size = None
                    for location in dict.fromkeys((init, target)):
                        if not location:
                            continue
                        response = await network.open(location, {**scoped_headers(headers, origin, location),
                                                                'Range':'bytes=0-1023'})
                        try:
                            data = await response.content.read(1024)
                            size = (response.headers.get('Content-Range','').rpartition('/')[2]
                                    if response.status == 206 else response.headers.get('Content-Length'))
                            if (response.status not in (200, 206) or not data or
                                    data.lstrip().startswith((b'<', b'{', b'#EXTM3U'))):
                                raise ValueError(kind.title()+' segment unavailable')
                        finally:
                            response.close()
                    if kind == 'audio':
                        windows = dash_resource(root, url, representation=rep, samples=True)
                        if windows is None:
                            await speech.verify_file(network, stream, target, audio_only=True, size=size)
                        else:
                            await speech.verify_segments(network, stream, windows, init)
                    kept.add(rep)
                    if kind == 'video':
                        targets.append(target)
                        # Drop claims belonging to representations that failed validation.
                        for attr, maximum in (('width','maxWidth'), ('height','maxHeight')):
                            if rep.get(attr) and group.get(maximum):
                                group.set(maximum, rep.get(attr))
                    else:
                        group.set('lang',rep.get('lang') or group.get('lang') or 'en')
                    break
                except (ValueError, OSError, aiohttp.ClientError) as exc:
                    error = exc
            else:
                raise error
        for group in period.findall('{*}AdaptationSet'):
            for rep in group.findall('{*}Representation'):
                if rep not in kept and dash_type(group, rep) != 'text':
                    group.remove(rep)
            if not group.findall('{*}Representation'):
                period.remove(group)
    for location in root.findall('{*}Location'):
        root.remove(location)
    width, height = resolution.dash_size(root)
    if height:
        stream['width'], stream['height'] = width, height
    stream['_dash_manifest'] = (url, ET.tostring(root, encoding='utf-8'))
    return [targets[0], targets[-1]] if len(targets)>1 else targets


async def probe(network,stream,full_hd=False):
    for key in ('_audio_language','_hls_manifests','_dash_manifest','_warm','_timeline'):
        stream.pop(key, None)
    if not stream.get('live') and labels.foreign(stream):
        raise ValueError(audio.ENGLISH_REQUIRED)
    attempts=3 if stream.get('live') else 1
    for attempt in range(attempts):
        try:
            targets = await probe_once(network,stream,full_hd)
            if not stream.get('live'):
                stream['_audio_language'] = 'en'
            return targets
        except (ValueError,OSError) as exc:
            transient=any(message in str(exc).lower() for message in ('media bytes unavailable','instead of media','was not media','unavailable (http 50','upstream http 50'))
            # DaddyLive's image CDN refuses the odd segment; a fresh playlist usually passes.
            transient=transient or bool(stream.get('unwrap')) and '(http 403)' in str(exc).lower()
            if not transient or attempt+1==attempts:raise
            await asyncio.sleep(0.25*(attempt+1))


async def probe_once(network,stream,full_hd=False):
    origin=stream['url'];headers=stream.get('headers',{});url=origin
    async with asyncio.timeout(35):
        for depth in range(5):
            response=await network.open(url,{**scoped_headers(headers,origin,url),'Range':'bytes=0-1023'})
            try:
                if response.status not in (200,206):raise ValueError('Media bytes unavailable')
                content_type=response.headers.get('Content-Type','').lower()
                final=str(response.url)
                data=await response.content.read(1024)
                if not data:raise ValueError('Media bytes unavailable')
                hls=b'#EXTM3U' in data[:20] or 'mpegurl' in content_type
                dash='dash+xml' in content_type or b'<MPD' in data
                if not hls and not dash:
                    if 'text/' in content_type or 'json' in content_type or data.lstrip().lower().startswith((b'<!doctype',b'<html')):raise ValueError('Host returned a document instead of media')
                    if urlsplit(final).path.endswith(('.mpd','.m3u8')):raise ValueError('Response was not a media manifest')
                    size=response.headers.get('Content-Range','').rpartition('/')[2] if response.status==206 else response.headers.get('Content-Length','')
                    # Only a progressive file itself; a DASH segment reached from its manifest is small.
                    if depth==0 and not stream.get('live') and size.isdigit() and int(size)<MIN_VOD_BYTES:raise ValueError('Video is too small; likely an advert or trailer')
                    if depth==0 and size.isdigit():stream['_size']=int(size)
            finally:response.close()
            if not hls and not dash:
                if not stream.get('live'):
                    await speech.verify_file(network,stream,final)
                return [final]
            raw,final=await network.read(final,scoped_headers(headers,origin,final),limit=4_000_000)
            if dash:
                root=fromstring(raw)
                if not stream.get('live') and root.get('type','static')=='static' and root.get('mediaPresentationDuration') and iso_duration(root.get('mediaPresentationDuration'))<MIN_VOD_SECONDS:
                    raise ValueError('Video is too short; likely an advert or trailer')
                stream['mime']='application/dash+xml'
                if not stream.get('live'):
                    return await verify_dash(network,stream,root,final)
                width,height=resolution.dash_size(root)
                if height:stream['width'],stream['height']=width,height
                url=dash_resource(root,final,live=True)
            else:
                overrides={}
                targets=await verify_hls(network,stream,raw,final,overrides,full_hd=full_hd)
                if final in overrides:overrides[origin]=overrides[final]
                stream['_hls_manifests']=overrides
                stream['mime']='application/vnd.apple.mpegurl'
                return targets
        raise ValueError('Media manifest nesting exceeded')
