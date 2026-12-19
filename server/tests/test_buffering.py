import asyncio
import buffering
from buffering import buffer_test

BASE = 'https://cdn.example/'


class Network:
    """Segments of 1 MB; `slow` maps a URL to seconds before its body arrives, `status` to an HTTP status."""
    def __init__(self, slow=None, status=None, size=1_000_000):
        self.slow, self.status, self.size, self.opened = slow or {}, status or {}, size, []

    async def open(self, url, headers):
        self.opened.append((url, headers.get('Range')))
        network = self
        class Response:
            status = network.status.get(url, 206 if headers.get('Range') else 200)
            def __init__(self):
                self.headers = {'Content-Length': str(network.size)}
                self.content, self.left = self, network.size
            async def read(self, count):
                if url in network.slow:
                    await asyncio.sleep(network.slow[url])
                count = min(count, self.left)
                self.left -= count
                return b'\x47'*count
            def close(self):pass
        return Response()


def hls(count=10, seconds=4, warm=(0, 1, 2, 5)):
    timeline = [[f'{BASE}seg{i}.ts', seconds] for i in range(count)]
    return {'url': BASE+'index.m3u8', 'mime': 'application/vnd.apple.mpegurl', 'headers': {},
            '_timeline': timeline, '_warm': [timeline[i][0] for i in warm]}


def test_fast_host_passes_and_skips_segments_the_checks_warmed():
    network, report = Network(), {}
    result = asyncio.run(buffer_test(network, hls(), 0, 2, report))
    assert result['passed'] and result['realtime'] > 10 and result['seconds'] == 12 == report['seconds']
    assert [url.rsplit('/', 1)[-1] for url, _ in network.opened] == ['seg3.ts', 'seg4.ts', 'seg6.ts']


def test_a_host_that_fails_later_in_the_video_fails_even_with_a_fast_start():
    # A retry after buffering re-reads the start, which the CDN may still hold; later segments show the real speed.
    network = Network(status={BASE+'seg81.ts': 404})
    result = asyncio.run(buffer_test(network, hls(count=200), 0, 2))
    assert [url.rsplit('/', 1)[-1] for url, _ in network.opened] == ['seg3.ts', 'seg4.ts', 'seg6.ts', 'seg80.ts', 'seg81.ts']
    assert not result['passed'] and result['reason'] == 'Segment unavailable (HTTP 404) later in the video'
    slow = Network(slow={BASE+f'seg{i}.ts': 5 for i in range(80, 83)})
    result = asyncio.run(buffer_test(slow, hls(count=200), 0, 1))
    assert not result['passed'] and result['reason'] == 'Video arrives at 0.0× playing speed later in the video'


def test_a_stalling_segment_fails_with_its_playing_speed():
    # Scaled down: 0.1 s segments and a 0.3 s limit stand in for 4 s segments and the 8 s limit.
    network = Network(slow={BASE+'seg4.ts': 5})
    result = asyncio.run(buffer_test(network, hls(seconds=.1), 0, .3))
    # One segment arrived, then nothing: well under the speed playback needs.
    assert not result['passed'] and result['seconds'] == .1 and 'playing speed' in result['reason']


def test_missing_segments_fail_at_once():
    result = asyncio.run(buffer_test(Network(status={BASE+'seg3.ts': 404}), hls(), 0, 2))
    assert not result['passed'] and result['reason'] == 'Segment unavailable (HTTP 404)'


def test_the_window_starts_where_playback_resumes():
    network = Network()
    asyncio.run(buffer_test(network, hls(count=40), 90, 2))
    assert network.opened[0][0] == BASE+'seg22.ts'


def test_progressive_files_are_read_from_the_resume_point_and_judged_against_their_bitrate():
    stream = {'url': BASE+'film.mkv', 'mime': '', 'headers': {}, '_size': 1_000_000_000, '_duration': 2000}
    network = Network(size=50_000_000)
    result = asyncio.run(buffer_test(network, stream, 1000, 2))
    # A 4 Mbps file: 12 s of video is 6 MB at each place.
    assert result['passed'] and result['seconds'] >= buffering.WINDOW
    # Read where playback resumes, then later in the file.
    assert network.opened == [(BASE+'film.mkv', 'bytes=500000000-'), (BASE+'film.mkv', 'bytes=700000000-')]
    # From the start, the bytes the speed sample already fetched are skipped.
    network = Network(size=50_000_000)
    asyncio.run(buffer_test(network, stream, 0, 2))
    assert network.opened[0][1] == f'bytes={buffering.SKIP_BYTES}-'


def test_dash_cannot_be_buffer_tested():
    assert asyncio.run(buffer_test(Network(), {'url': BASE+'film.mpd', 'mime': 'application/dash+xml'}, 0, 2)) is None
