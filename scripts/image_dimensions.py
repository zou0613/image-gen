"""Read encoded image dimensions without decoding pixels or applying EXIF rotation."""
from __future__ import annotations

import struct


_PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
_JPEG_SOF = {0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7,
             0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf}


def _jpeg(data):
    if not data.startswith(b'\xff\xd8'):
        raise ValueError('Missing JPEG signature')
    pos = 2
    pending_width = 0
    while pos < len(data) and data[pos] == 0xff:
        while pos < len(data) and data[pos] == 0xff:
            pos += 1
        if pos == len(data):
            break
        marker = data[pos]
        pos += 1
        if marker in (0x00, 0xd8, 0xd9):
            break
        if marker == 0x01 or 0xd0 <= marker <= 0xd7:
            continue  # Standalone markers have no length field.
        if pos + 2 > len(data):
            break
        size = int.from_bytes(data[pos:pos + 2], 'big')
        end = pos + size
        if size < 2 or end > len(data):
            break
        if marker in _JPEG_SOF:
            if size < 8 or size != 8 + 3 * data[pos + 7] or not data[pos + 7]:
                break
            height, width = struct.unpack_from('>HH', data, pos + 3)
            if not width:
                break
            if height:
                return width, height
            pending_width = width  # DNL may supply the height after the first scan.
        if marker == 0xdc and pending_width and size == 4:
            height = int.from_bytes(data[pos + 2:end], 'big')
            if height:
                return pending_width, height
            break
        if marker == 0xda:
            if not pending_width:
                break
            # Skip entropy-coded data, including stuffed FF bytes and restart markers.
            while True:
                end = data.find(b'\xff', end)
                if end < 0 or end + 1 >= len(data):
                    raise ValueError('Missing JPEG DNL marker')
                code = data[end + 1]
                if code == 0xff:
                    end += 1
                elif code == 0 or 0xd0 <= code <= 0xd7:
                    end += 2
                else:
                    break
        pos = end
    raise ValueError('Cannot read JPEG dimensions')


def _webp(data):
    if len(data) < 12 or data[:4] != b'RIFF' or data[8:12] != b'WEBP':
        raise ValueError('Missing WebP signature')
    limit = 8 + int.from_bytes(data[4:8], 'little')
    if limit > len(data):
        raise ValueError('Truncated WebP container')
    pos = 12
    while pos + 8 <= limit:
        chunk = data[pos:pos + 4]
        size = int.from_bytes(data[pos + 4:pos + 8], 'little')
        start = pos + 8
        pos = start + size + (size % 2)  # RIFF pads odd-sized chunks to an even boundary.
        if pos > limit:
            break
        if chunk == b'VP8X' and size == 10:
            # Extended/animated WebP: report the canvas, not a frame or thumbnail.
            return (1 + int.from_bytes(data[start + 4:start + 7], 'little'),
                    1 + int.from_bytes(data[start + 7:start + 10], 'little'))
        if chunk == b'VP8L' and size >= 5 and data[start] == 0x2f:
            bits = int.from_bytes(data[start + 1:start + 5], 'little')
            if bits >> 29 == 0:  # lossless bitstream version
                return 1 + (bits & 0x3fff), 1 + ((bits >> 14) & 0x3fff)
        if chunk == b'VP8 ' and size >= 10 and data[start + 3:start + 6] == b'\x9d\x01\x2a':
            width, height = struct.unpack_from('<HH', data, start + 6)
            width, height = width & 0x3fff, height & 0x3fff
            if not (data[start] & 1) and width and height:
                return width, height
        if chunk in (b'VP8X', b'VP8L', b'VP8 '):
            break
    raise ValueError('Cannot read WebP dimensions')


def image_dimensions(data: bytes, ext: str) -> tuple[int, int]:
    """Return (width, height) from image headers, or raise ValueError if unreadable.

    This does not verify compressed pixel data or metadata outside those headers.
    """
    ext = ext.lstrip('.').lower()
    if ext == 'png':
        if len(data) >= 33 and data.startswith(_PNG_SIGNATURE + b'\0\0\0\rIHDR'):
            width, height = struct.unpack_from('>II', data, 16)
            if 0 < width <= 0x7fffffff and 0 < height <= 0x7fffffff:
                return width, height
        raise ValueError('Cannot read PNG dimensions')
    if ext in ('jpg', 'jpeg'):
        return _jpeg(data)
    if ext == 'webp':
        return _webp(data)
    raise ValueError('Unsupported image format')
