"""Local spoken-language verification. Only the proxy's Network may contact providers."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import hashlib
import io
import re
import threading
from urllib.parse import urlsplit

import av
import numpy as np

import audio
import speech_model

RATE = 16000
WINDOW_SECONDS = 10
POSITIONS = (.46, .74, .17, .59, .32, .85)
MAX_WINDOW_BYTES = 8 * 1024 * 1024
MAX_BYTES = 24 * 1024 * 1024
MAX_REQUESTS = 24
# No playlist readers or external file/network protocols in the decoder.
FORMATS = 'mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mpegts,aac,ac3,eac3,mp3,flac,ogg,wav'
# Use one model on the two-CPU server. Cancelling an outstanding comparison
# removes pending inference work before it can occupy the worker.
INFERENCE = ThreadPoolExecutor(max_workers=1, thread_name_prefix='speech')


def positions(url):
    """Vary the clips across providers without changing them on each token refresh."""
    source = urlsplit(url)
    seed = hashlib.sha256((source.netloc+source.path).encode()).digest()
    return tuple(fraction + (value/255-.5)*.04 for fraction,value in zip(POSITIONS, seed))


class Evidence:
    """Do not turn silence, music, or one line of English into a positive verdict."""
    def __init__(self):
        self.english = 0
        self.fragments = []

    def observe(self, guess):
        if guess:
            language, confidence = guess
            if language != 'en' and confidence >= .65:
                raise ValueError(audio.ENGLISH_REQUIRED)
            if language == 'en' and confidence >= .85:
                self.english += 1
        return self.english >= 2


@lru_cache(maxsize=1)
def model():
    if not speech_model.installed():
        raise ValueError('English dialogue detector unavailable')
    from faster_whisper import WhisperModel
    return WhisperModel(str(speech_model.DIRECTORY), device='cpu', compute_type='int8',
                        cpu_threads=2, num_workers=1, local_files_only=True)


def classify(samples, fragments=None):
    """Run only voice activity detection and language identification, never transcription."""
    if len(samples) < .4 * RATE:
        return None
    from faster_whisper.vad import get_speech_timestamps
    parts = get_speech_timestamps(samples, threshold=.6, min_speech_duration_ms=400,
                                  min_silence_duration_ms=350, speech_pad_ms=60)
    # The list belongs to one track and is discarded when that check finishes.
    # Keep only voiced samples. Consume them even if the prediction is uncertain.
    if fragments is None:
        fragments = []
    fragments.extend(samples[p['start']:p['end']].copy() for p in parts)
    if sum(map(len, fragments)) < 3 * RATE:
        return None
    spoken = np.concatenate(fragments)
    fragments.clear()
    return language(spoken)


def language(spoken):
    from faster_whisper.audio import pad_or_trim
    engine = model()
    # The high-level API pads every clip to 30 seconds. CTranslate2 accepts
    # shorter feature arrays. Use at most twelve seconds of voiced audio.
    features = pad_or_trim(engine.feature_extractor(spoken), length=1200)
    ranking = engine.model.detect_language(engine.encode(features))[0]
    token, confidence = ranking[0]
    return token.removeprefix('<|').removesuffix('|>'), confidence


async def identify(samples, fragments=None):
    return await asyncio.get_running_loop().run_in_executor(INFERENCE, classify, samples, fragments)


def _open(source):
    return av.open(source, mode='r', options={'protocol_whitelist': 'pipe', 'format_whitelist': FORMATS,
                                              'analyzeduration': '2000000', 'probesize': '1048576'})


def _clips(container, start=None):
    tracks = container.streams.audio
    audio.require_single_track([track.metadata.get('language') for track in tracks])
    track = tracks[0]
    # Seek using audio timestamps. A keyframe in a video track could be many seconds earlier.
    if start is not None:
        stamp = int(start / track.time_base) + (track.start_time or 0)
        container.seek(stamp, stream=track, any_frame=True)
    resample = av.AudioResampler(format='flt', layout='mono', rate=RATE)
    # A progressive file interleaves the picture and sound. Check the first
    # half before downloading more video. Segments are already in memory.
    remaining = RATE * WINDOW_SECONDS
    step = remaining if start is None else remaining // 2
    chunks, length = [], 0
    for frame in container.decode(track):
        if start is not None and frame.pts is not None and frame.pts < stamp:
            continue
        for block in resample.resample(frame):
            chunks.append(block.to_ndarray().ravel())
            length += block.samples
        if length >= step:
            data = np.concatenate(chunks)
            yield data[:step]
            remaining -= step
            if remaining <= 0:
                return
            chunks, length = [data[step:]], length-step
    if length:
        yield np.concatenate(chunks)[:remaining]


def decode(data):
    try:
        with _open(io.BytesIO(data)) as container:
            return next(_clips(container), np.empty(0, dtype=np.float32))
    except (av.FFmpegError, OSError, ValueError, OverflowError) as exc:
        raise ValueError(audio.ENGLISH_REQUIRED) from exc


class Budget:
    def __init__(self, network, stream):
        self.network, self.stream = network, stream
        self.remaining, self.requests = MAX_BYTES, MAX_REQUESTS

    async def fetch(self, target, limit, offset=0):
        size = min(limit, self.remaining)
        if self.requests <= 0 or size <= 0:
            raise ValueError(audio.ENGLISH_REQUIRED)
        self.requests -= 1
        headers = dict(self.stream.get('headers', {}))
        if urlsplit(self.stream['url']).netloc != urlsplit(target).netloc:
            headers = {k:v for k,v in headers.items() if k.lower() not in ('authorization','cookie')}
        headers['Range'] = f'bytes={offset}-{offset+size-1}'
        response = await self.network.open(target, headers)
        try:
            if response.status not in (200, 206):
                raise ValueError('Audio segment unavailable')
            if offset:
                match = re.fullmatch(r'bytes (\d+)-\d+/(?:\d+|\*)',response.headers.get('Content-Range',''))
                if response.status != 206 or not match or int(match[1]) != offset:
                    raise ValueError('Audio seeking unavailable')
            data = bytearray()
            while len(data) < size:
                chunk = await response.content.read(min(size-len(data), 65536))
                if not chunk:
                    break
                data.extend(chunk)
            self.remaining -= len(data)
            return bytes(data)
        finally:
            response.close()


async def verify_segments(network, stream, windows, init=None):
    """Decode distinct bounded windows of HLS or DASH audio before any speed test."""
    budget = Budget(network, stream)
    header = await budget.fetch(init, 524288) if init else b''
    used, votes = set(), Evidence()
    for window in windows[:len(POSITIONS)]:
        if not window or used.intersection(window):
            continue
        data = bytearray(header)
        for url in window:
            if len(data) >= MAX_WINDOW_BYTES or budget.remaining <= 0:
                break
            used.add(url)
            data.extend(await budget.fetch(url, MAX_WINDOW_BYTES-len(data)))
        if len(data) <= len(header):
            continue
        samples = await asyncio.to_thread(decode, bytes(data))
        if votes.observe(await identify(samples, votes.fragments)):
            return
    raise ValueError(audio.ENGLISH_REQUIRED)


class RangeReader:
    """Seekable input for PyAV. Never pass a URL or credentials to a native demuxer."""
    def __init__(self, budget, url, size):
        self.loop = asyncio.get_running_loop()
        self.budget, self.url, self.size = budget, url, size
        self.block_size = 2 * 1024 * 1024
        self.position, self.base, self.data = 0, 0, b''
        self.lock = threading.Lock()
        self.closed, self.pending = False, None

    def close(self):
        with self.lock:
            self.closed = True
            if self.pending:
                self.pending.cancel()

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        new = (0, self.position, self.size)[whence] + offset
        if not 0 <= new <= self.size:
            raise OSError('Audio seek outside file')
        self.position = new
        return new

    def wait(self, operation):
        with self.lock:
            if self.closed:
                operation.close()
                raise OSError('Audio check cancelled')
            self.pending = asyncio.run_coroutine_threadsafe(operation, self.loop)
        try:
            return self.pending.result(timeout=20)
        except Exception as exc:
            self.pending.cancel()
            raise OSError('Audio check unavailable') from exc

    def read(self, count):
        if self.closed or self.position >= self.size:
            return b''
        if not self.base <= self.position < self.base + len(self.data):
            if not self.budget.remaining or not self.budget.requests:
                return b''
            self.base = self.position
            # The demuxer often jumps straight to a trailing MP4 index. Fetch a
            # small header, then amortise network latency on sequential reads.
            size = min(self.block_size if self.position else 128 * 1024, self.size - self.position)
            try:
                self.data = self.wait(self.budget.fetch(self.url, size, self.position))
            except OSError:
                # Some demuxers retry failed Python callbacks and log their
                # exceptions. Signal EOF and invalidate this check instead.
                self.close()
                return b''
            if not self.data:
                self.close()
                return b''
        at = self.position - self.base
        chunk = self.data[at:at+count]
        self.position += len(chunk)
        return chunk


def _check_file(reader, audio_only):
    with _open(reader) as container:
        duration = (container.duration or 0) / av.time_base
        if duration < 240 or not container.streams.video and not audio_only:
            raise ValueError(audio.ENGLISH_REQUIRED)
        # Avoid reading far past a short clip on a low-bitrate track.
        reader.block_size = min(reader.block_size, max(512 * 1024, int(reader.size * WINDOW_SECONDS / duration)))
        votes = Evidence()
        for fraction in positions(reader.url):
            if reader.closed or not reader.budget.remaining or not reader.budget.requests:
                break
            for samples in _clips(container, duration * fraction):
                if reader.closed:
                    break
                guess = reader.wait(identify(samples, votes.fragments))
                if votes.observe(guess):
                    if audio_only:
                        return {}
                    video = container.streams.video[0].cctx
                    return {'width': video.width, 'height': video.height, '_duration': duration}
                if guess is not None:
                    break  # At most one decision per location.
    raise ValueError(audio.ENGLISH_REQUIRED)


async def verify_file(network, stream, target, *, audio_only=False, size=None):
    size = size if audio_only else stream.get('_size')
    if not size:
        raise ValueError(audio.ENGLISH_REQUIRED)
    reader = RangeReader(Budget(network, stream), target, int(size))
    try:
        info = await asyncio.to_thread(_check_file, reader, audio_only)
        stream.update(info)
    except (av.FFmpegError, OSError, OverflowError) as exc:
        raise ValueError(audio.ENGLISH_REQUIRED) from exc
    finally:
        reader.close()
