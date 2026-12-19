import asyncio
import shutil
import subprocess
import pytest
from defusedxml.ElementTree import fromstring
import resolution
from resolution import full_hd, tier, label, parse, dash_size, from_sample


@pytest.mark.parametrize('width,height,expected', [
    (1920, 1080, True), (1920, 800, True), (1440, 1080, True), (3840, 1600, True),
    (1600, 900, False), (1280, 720, False), (1280, 536, False), (None, None, False),
])
def test_full_hd_counts_cropped_and_anamorphic_encodes(width, height, expected):
    assert full_hd(width, height) is expected


def test_tiers_and_labels():
    assert tier(1920, 1080) == 0 and tier(None, None) == 1 and tier(1280, 720) == 2
    assert tier(None, 2160) == 0 and tier(None, 720) == 2
    assert [label(*size) for size in ((3840, 2160), (2560, 1440), (1920, 800), (1280, 720), (720, 576), (None, None))] == \
        ['4K', '1440p', '1080p', '720p', 'SD', '']


def test_hls_resolution_attribute():
    assert parse('1920x1080') == (1920, 1080)
    assert parse(None) == (None, None) and parse('wide') == (None, None)


def test_dash_size_is_the_largest_video_representation():
    mpd = fromstring(b'''<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"><Period>
<AdaptationSet mimeType="video/mp4"><Representation id="1" width="1280" height="720"/><Representation id="2" width="1920" height="1080"/></AdaptationSet>
<AdaptationSet mimeType="audio/mp4"><Representation id="3" bandwidth="128000"/></AdaptationSet></Period></MPD>''')
    assert dash_size(mpd) == (1920, 1080)
    assert dash_size(fromstring(b'<MPD><Period><AdaptationSet maxWidth="3840" maxHeight="2160"/></Period></MPD>')) == (3840, 2160)
    assert dash_size(fromstring(b'<MPD><Period><AdaptationSet height="tall"/></Period></MPD>')) == (None, None)


needs_ffmpeg = pytest.mark.skipif(not (shutil.which('ffmpeg') and resolution.FFPROBE), reason='ffmpeg and ffprobe are not installed')


@needs_ffmpeg
@pytest.mark.parametrize('size,fmt,extra', [
    ('1920x800', 'mpegts', []), ('1280x720', 'mpegts', []),
    ('1920x1080', 'mp4', ['-movflags', '+faststart']), ('3840x2160', 'matroska', []),
])
def test_sample_bytes_give_the_picture_size(tmp_path, size, fmt, extra):
    clip = tmp_path/'clip'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'color=c=black:s={size}:d=1', '-c:v', 'libx264',
                    '-preset', 'ultrafast', *extra, '-f', fmt, str(clip)], check=True)
    width, height = map(int, size.split('x'))
    assert asyncio.run(from_sample(clip.read_bytes()[:524288])) == (width, height)


@needs_ffmpeg
@pytest.mark.parametrize('sound', [True, False])
def test_sample_reports_whether_there_is_audio(tmp_path, sound):
    clip = tmp_path/'clip.mp4'
    audio = ['-f', 'lavfi', '-i', 'sine=d=1', '-c:a', 'aac'] if sound else []
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=black:s=1280x720:d=1', *audio, '-c:v', 'libx264',
                    '-preset', 'ultrafast', '-movflags', '+faststart', '-shortest', str(clip)], check=True)
    found = asyncio.run(resolution.inspect(clip.read_bytes()[:524288]))
    assert (found['width'], found['height'], found['audio']) == (1280, 720, sound)


@needs_ffmpeg
def test_unreadable_samples_are_unknown():
    assert asyncio.run(from_sample(b'<html>blocked</html>'*100)) is None
    assert asyncio.run(from_sample(b'')) is None
