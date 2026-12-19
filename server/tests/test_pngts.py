import gzip
from pathlib import Path
import struct
import sys
import zlib
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
import pngts


def wrap(media, width=64):
    """Build a segment the way the provider does."""
    body = gzip.compress(media)
    payload = b'TIKTIKPX' + struct.pack('>I', len(body)) + body
    stride = width * 3
    payload += b'\0' * (-len(payload) % stride)
    rows = [payload[i:i+stride] for i in range(0, len(payload), stride)]
    # Alternate filters so decoding covers more than the trivial case.
    filtered, prev = bytearray(), bytes(stride)
    for n, row in enumerate(rows):
        if n % 2:
            filtered += b'\x02' + bytes((row[i] - prev[i]) & 255 for i in range(stride))
        else:
            filtered += b'\x00' + row
        prev = row
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return pngts.SIGNATURE + chunk(b'IHDR', struct.pack('>IIBBBBB', width, len(rows), 8, 2, 0, 0, 0)) + \
        chunk(b'IDAT', zlib.compress(bytes(filtered))) + chunk(b'IEND', b'')


def test_unwraps_daddylive_segments():
    media=bytes([0x47])+bytes(187)
    media*=40
    assert pngts.unwrap(wrap(media))==media


def test_rejects_images_without_media():
    with pytest.raises(ValueError):pngts.unwrap(b'not an image')
    with pytest.raises(ValueError):pngts.unwrap(wrap(bytes(376)))
