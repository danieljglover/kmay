"""DaddyLive hides each MPEG-TS segment inside a PNG image; unwrap it for the player.

The image's RGB(A) pixel bytes hold b'TIKTIKPX', a big-endian length and a gzip
stream of ordinary MPEG-TS. This is packaging, not encryption or DRM.
"""
import gzip
import struct
import zlib

SIGNATURE = b'\x89PNG\r\n\x1a\n'
MAX_PIXELS = 64_000_000


def pixels(data):
    if not data.startswith(SIGNATURE):
        raise ValueError('Segment is not a wrapped image')
    pos, idat, header = 8, [], None
    while pos + 8 <= len(data):
        length, kind = struct.unpack('>I4s', data[pos:pos+8])
        chunk = data[pos+8:pos+8+length]
        if kind == b'IHDR':
            header = struct.unpack('>IIBBBBB', chunk[:13])
        elif kind == b'IDAT':
            idat.append(chunk)
        elif kind == b'IEND':
            break
        pos += 12 + length
    if not header:
        raise ValueError('Wrapped segment has no image header')
    width, height, depth, colour, _, _, interlace = header
    if depth != 8 or colour not in (2, 6) or interlace:
        raise ValueError('Unsupported wrapped segment')
    bpp = 3 if colour == 2 else 4
    stride = width * bpp
    if stride * height > MAX_PIXELS:
        raise ValueError('Wrapped segment too large')
    raw = zlib.decompress(b''.join(idat))
    out, prev = bytearray(), bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        kind, row = raw[start], bytearray(raw[start+1:start+1+stride])
        if kind == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i-bpp]) & 255
        elif kind == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 255
        elif kind == 3:
            for i in range(stride):
                row[i] = (row[i] + ((row[i-bpp] if i >= bpp else 0) + prev[i]) // 2) & 255
        elif kind == 4:
            for i in range(stride):
                a, b = (row[i-bpp] if i >= bpp else 0), prev[i]
                c = prev[i-bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                row[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif kind:
            raise ValueError('Unsupported image filter')
        out += row
        prev = row
    return bytes(out)


def unwrap(data):
    payload = pixels(data)
    if payload[:8] != b'TIKTIKPX':
        raise ValueError('Image does not contain a media segment')
    length, = struct.unpack('>I', payload[8:12])
    media = gzip.decompress(payload[12:12+length])
    # MPEG-TS packets are 188 bytes, each starting with the 0x47 sync byte.
    if not media or media[0] != 0x47:
        raise ValueError('Wrapped segment is not MPEG-TS')
    return media
