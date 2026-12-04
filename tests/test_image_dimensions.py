"""Offline tests for encoded image dimensions (no image libraries required)."""
import base64
import importlib.util
from pathlib import Path
import struct
import unittest
import zlib


script = Path(__file__).resolve().parents[1] / 'scripts' / 'image_dimensions.py'
spec = importlib.util.spec_from_file_location('image_dimensions', script)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
image_dimensions = module.image_dimensions

# Complete, single-colour 23x7 fixtures, encoded once with cjpeg and cwebp.
JPEG = base64.b64decode(
    '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0a'
    'HBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIy'
    'MjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAAHABcDASIA'
    'AhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAb/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFgEB'
    'AQEAAAAAAAAAAAAAAAAAAAYH/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAwDAQACEQMRAD8AiwEy'
    '3EAB/9k=')
LOSSY = base64.b64decode('UklGRkgAAABXRUJQVlA4IDwAAAAQAwCdASoXAAcAPpE4l0eloyIhMAgA'
                        'sBIJQBdl0AAQNgAA/u6mP/4DdfFtMv/3OB/3OB/3OB/HM1mAAAA=')
LOSSLESS = base64.b64decode('UklGRhwAAABXRUJQVlA4TA8AAAAvFoABAAcQ/Y/+ByKi/wEA')


def png(width, height):
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))
    header = struct.pack('>IIBBBBB', width, height, 8, 0, 0, 0, 0)
    pixels = zlib.compress(bytes((width + 1) * height))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', pixels) + chunk(b'IEND', b'')


def webp_chunk(tag, data):
    return tag + struct.pack('<I', len(data)) + data + b'\0' * (len(data) % 2)


def riff(chunks):
    return b'RIFF' + struct.pack('<I', 4 + len(chunks)) + b'WEBP' + chunks


class ImageDimensionsTests(unittest.TestCase):
    def test_png_reads_big_endian_dimensions(self):
        self.assertEqual(image_dimensions(png(518, 273), 'png'), (518, 273))

    def test_jpeg_skips_metadata_and_fill_bytes(self):
        # A comment containing a false SOF marker must not affect the dimensions.
        comment = b'\xff\xff\xfe\x00\x08abc\xff\xc0!'
        self.assertEqual(image_dimensions(JPEG[:2] + comment + JPEG[2:], 'jpg'), (23, 7))

    def test_progressive_jpeg_header(self):
        header = b'\xff\xd8\xff\xc2\x00\x0b\x08\x01\x02\x03\x04\x01\x01\x11\x00'
        self.assertEqual(image_dimensions(header, 'jpeg'), (772, 258))

    def test_jpeg_deferred_height_after_stuffed_scan_data(self):
        deferred = JPEG.replace(b'\xff\xc0\x00\x11\x08\x00\x07', b'\xff\xc0\x00\x11\x08\x00\x00')
        dnl = b'\xff\xdc\x00\x04\x00\x07'
        self.assertEqual(image_dimensions(deferred[:-2] + b'\xff\x00\xdc\xff\xd0' + dnl + deferred[-2:], 'jpg'), (23, 7))

    def test_webp_simple_encodings(self):
        for image in (LOSSY, LOSSLESS):
            with self.subTest(tag=image[12:16]):
                self.assertEqual(image_dimensions(image, 'webp'), (23, 7))

    def test_animated_webp_reports_canvas_not_frame(self):
        header = b'\x02\0\0\0' + (772).to_bytes(3, 'little') + (584).to_bytes(3, 'little')
        frame = bytes(6) + (22).to_bytes(3, 'little') + (6).to_bytes(3, 'little') + bytes(4) + LOSSLESS[12:]
        data = riff(webp_chunk(b'VP8X', header) + webp_chunk(b'ANIM', bytes(6)) + webp_chunk(b'ANMF', frame))
        self.assertEqual(image_dimensions(data, 'webp'), (773, 585))

    def test_bad_headers_raise_value_error(self):
        cases = [(png(0, 1), 'png'), (png(1, 1)[:23], 'png'), (JPEG, 'png'),
                 (JPEG[:5], 'jpg'), (b'\xff\xd8\xff\xe0\x00\x00', 'jpg'), (JPEG[2:], 'jpg'),
                 (LOSSY[:-1], 'webp'), (riff(webp_chunk(b'VP8L', b'\x00' * 5)), 'webp'),
                 (riff(webp_chunk(b'VP8X', b'\x00' * 9)), 'webp'), (b'GIF89a', 'gif')]
        for index, (data, ext) in enumerate(cases):
            with self.subTest(index=index, ext=ext), self.assertRaises(ValueError):
                image_dimensions(data, ext)


if __name__ == '__main__':
    unittest.main()
