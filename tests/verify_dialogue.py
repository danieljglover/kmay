"""Exercise the real language model on local speech samples in four media formats.

Pass two short recordings with clear, continuous dialogue. Both are deliberately
tagged as English, including the dub. No upstream network access is used.
"""
import argparse
import asyncio
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import audio
from verification import probe
import speech_model


class Response:
    def __init__(self, url, path, headers):
        self.url, self.content = url, self
        size = path.stat().st_size
        start, end = 0, size-1
        self.status, self.headers = 200, {'Content-Type':'application/octet-stream'}
        if 'Range' in headers:
            start, end = map(int, headers['Range'][6:].split('-'))
            end = min(end, size-1)
            self.headers['Content-Range'] = f'bytes {start}-{end}/{size}'
            self.status = 206
        self.headers['Content-Length'] = str(end+1-start)
        self.file = path.open('rb')
        self.file.seek(start)
        self.remaining = end+1-start

    async def read(self, count):
        data = self.file.read(min(self.remaining, count))
        self.remaining -= len(data)
        return data

    def close(self):
        self.file.close()


class Files:
    def __init__(self, root):
        self.root = root

    def path(self, url):
        return self.root / Path(urlsplit(url).path).name

    async def read(self, url, headers, limit):
        return self.path(url).read_bytes(), url

    async def open(self, url, headers):
        return Response(url, self.path(url), headers)


def encode(folder, voice):
    def ffmpeg(*args):
        subprocess.run(['ffmpeg', '-nostdin', '-y', '-v', 'error', *args], cwd=folder, check=True)

    # Make a small test-pattern file long enough for the production trailer checks.
    ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=480x270:rate=10:duration=260',
           '-stream_loop', '-1', '-protocol_whitelist', 'file', '-i', str(voice),
           '-metadata:s:a:0', 'language=eng', '-vf', 'scale=1280:720', '-t', '260',
           '-c:v', 'libx264', '-g', '100', '-preset', 'ultrafast', '-b:v', '1000k',
           '-c:a', 'aac', '-ar', '44100', '-b:a', '112k', '-movflags', '+faststart', 'film.mp4')
    for name, track in (('film','0'), ('picture','0:v'), ('audio','0:a')):
        options = ['-hls_segment_type', 'fmp4'] if name == 'audio' else []
        ffmpeg('-i', 'film.mp4', '-map', track, '-c', 'copy', '-f', 'hls', '-hls_time', '10',
               '-hls_list_size', '0', *options, name+'.m3u8')
    ffmpeg('-i', 'film.mp4', '-map', '0', '-c', 'copy', '-f', 'dash', '-seg_duration', '6', 'film.mpd')
    (folder / 'master.m3u8').write_text(
        '#EXTM3U\n#EXT-X-VERSION:7\n'
        '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="sound",NAME="English",DEFAULT=YES,LANGUAGE="en",URI="audio.m3u8"\n'
        '#EXT-X-STREAM-INF:BANDWIDTH=1500000,AUDIO="sound",RESOLUTION=1280x720\npicture.m3u8\n')


async def verify(voice, expected):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        encode(folder, voice)
        for name in ('master.m3u8', 'film.m3u8', 'film.mpd', 'film.mp4'):
            stream = {'url':'https://fixture.example/'+name, 'name':'English'}
            try:
                await probe(Files(folder), stream)
            except ValueError as error:
                if expected or str(error) != audio.ENGLISH_REQUIRED:
                    raise
            if (stream.get('_audio_language') == 'en') != expected:
                raise RuntimeError(f'Incorrect language verdict for {name}')
            print(name, 'verified English' if expected else 'rejected mislabelled dub', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('english', type=Path)
    parser.add_argument('dub', type=Path)
    args = parser.parse_args()
    if not speech_model.installed():
        parser.error('Install the local model with python server/speech_model.py first.')
    asyncio.run(verify(args.english.resolve(), True))
    asyncio.run(verify(args.dub.resolve(), False))
