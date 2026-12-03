#!/usr/bin/env python3
"""Extroco image generation CLI and newline-delimited stdio MCP server (stdlib only)."""
import argparse
import base64
import binascii
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import stat
import sys
import tempfile
from urllib.parse import urlsplit

HOST = 'api.extroco.com'
MIB = 1024 * 1024
IMAGE_LIMIT = 20 * MIB
TOTAL_LIMIT = 60 * MIB
JSON_LIMIT = 82 * MIB
TIMEOUT = 180
PROTOCOLS = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')
SCHEMA = {'type': 'object', 'required': ['workdir', 'prompt'], 'additionalProperties': False,
          'properties': {'workdir': {'type': 'string', 'description': 'Absolute task directory'},
                         'prompt': {'type': 'string', 'maxLength': 32000},
                         'references': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 16},
                         'count': {'type': 'integer', 'minimum': 1, 'maximum': 10},
                         'model': {'type': 'string'}, 'output_dir': {'type': 'string'}}}


class Problem(Exception):
    """Only static, safe messages are exposed to users."""


def require(condition, message):
    if not condition:
        raise Problem(message)


def text(value):
    return isinstance(value, str) and bool(value.strip()) and '\0' not in value


def kind(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n') and data[12:16] == b'IHDR' and data.endswith(b'IEND\xaeB`\x82'):
        return 'png', 'image/png'
    if data.startswith(b'\xff\xd8\xff') and data.endswith(b'\xff\xd9'):
        return 'jpg', 'image/jpeg'
    if data.startswith(b'RIFF') and data[8:12] == b'WEBP' and data[12:16] in (b'VP8 ', b'VP8L', b'VP8X') and int.from_bytes(data[4:8], 'little') + 8 == len(data):
        return 'webp', 'image/webp'
    raise Problem('Expected a PNG, JPEG or WebP image.')


def bounded(stream, limit):
    data = stream.read(limit + 1)
    require(len(data) <= limit, 'Payload exceeds size limit.')
    return data


def read_reference(path, limit):
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0))
    with os.fdopen(fd, 'rb') as f:
        info = os.fstat(f.fileno())
        require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit, 'Invalid reference file or size.')
        data = bounded(f, limit)
    return data, kind(data)


def multipart(fields, refs):
    boundary = 'img-' + secrets.token_hex(32)
    chunks = []

    def part(header, value):
        chunks.extend([('--' + boundary + '\r\nContent-Disposition: form-data; ' + header + '\r\n\r\n').encode('ascii'), value, b'\r\n'])

    for k, v in fields.items():
        part('name="%s"' % k, str(v).encode('utf-8'))
    name = 'image[]' if len(refs) > 1 else 'image'
    for index, (data, (ext, mime)) in enumerate(refs):
        part('name="%s"; filename="reference-%d.%s"\r\nContent-Type: %s' % (name, index + 1, ext, mime), data)
    chunks.append(('--' + boundary + '--\r\n').encode('ascii'))
    return b''.join(chunks), 'multipart/form-data; boundary=' + boundary


def request_images(key, fields, refs):
    body, media = multipart(fields, refs) if refs else (json.dumps(fields).encode('ascii'), 'application/json')
    route = '/v1/images/' + ('edits' if refs else 'generations')
    conn = http.client.HTTPSConnection(HOST, timeout=TIMEOUT)
    try:
        conn.request('POST', route, body, {'Authorization': 'Bearer ' + key, 'Content-Type': media, 'Accept': 'application/json'})
        response = conn.getresponse()
        require(response.status == 200, 'Provider returned HTTP %d. No retry was made.' % response.status)
        return json.loads(bounded(response, JSON_LIMIT))
    finally:
        conn.close()


def public(ip):
    addr = ipaddress.ip_address(ip)
    if not addr.is_global or addr.is_multicast or addr.is_reserved:
        return False
    if addr.version == 6:
        return addr in ipaddress.ip_network('2000::/3') and addr.sixtofour is None and addr.teredo is None
    return True


class DownloadConnection(http.client.HTTPSConnection):
    """Pin the vetted address at connect time; TLS still verifies the original name."""
    def connect(self):
        records = socket.getaddrinfo(self.host, 443, type=socket.SOCK_STREAM)
        require(records and all(public(r[4][0]) for r in records), 'Download host is not public.')
        family, socktype, proto, _, address = records[0]
        raw = socket.socket(family, socktype, proto)
        try:
            raw.settimeout(self.timeout)
            raw.connect(address)
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def download(url, limit):
    require(isinstance(url, str) and 0 < len(url) <= 16384 and re.fullmatch(r'[!-~]+', url) and '\\' not in url, 'Invalid download URL.')
    u = urlsplit(url)
    require(u.scheme == 'https' and u.hostname and u.username is None and u.password is None and u.port in (None, 443) and not u.fragment and '%' not in u.netloc, 'Invalid download URL.')
    conn = DownloadConnection(u.hostname, timeout=60, context=ssl.create_default_context())
    try:
        conn.request('GET', (u.path or '/') + ('?' + u.query if u.query else ''), headers={'Accept': 'image/*'})
        response = conn.getresponse()
        require(response.status == 200, 'Image download failed. No redirect or retry was attempted.')
        return bounded(response, limit)
    finally:
        conn.close()


def publish(directory, images):
    paths = []
    try:
        for data, ext in images:
            path = directory / ('image-' + secrets.token_hex(16) + '.' + ext)
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
                try:
                    f.write(data)
                    f.close()
                    os.link(f.name, path)  # Atomic publication without replacing an existing file.
                    paths.append(path)
                finally:
                    os.unlink(f.name)
    except BaseException:
        for path in paths:
            path.unlink()
        raise
    return [str(p) for p in paths]


def generate(args):
    require(isinstance(args, dict) and not (args.keys() - SCHEMA['properties'].keys()), 'Unknown image generation arguments.')
    prompt = args.get('prompt')
    require(text(prompt) and len(prompt) <= 32000, 'Provide a nonempty prompt of at most 32000 characters.')
    prompt.encode('utf-8')  # Reject unpaired surrogates before issuing a billable request.
    model = args.get('model', os.environ.get('EXTROCO_IMAGE_MODEL'))
    require(text(model) and len(model) <= 256 and model.isprintable(), 'Specify a model or set EXTROCO_IMAGE_MODEL.')
    n = args.get('count', 1)
    require(type(n) is int and 1 <= n <= 10, 'Count must be an integer from 1 to 10.')
    wd = args.get('workdir')
    require(text(wd) and Path(wd).is_absolute() and Path(wd).is_dir(), 'Workdir must be an existing absolute directory.')
    wd = Path(wd)
    output = args.get('output_dir', 'outputs')
    require(text(output), 'Invalid output directory.')
    directory = (wd / output).resolve()
    names = args.get('references', [])
    require(isinstance(names, list) and len(names) <= 16 and all(text(p) for p in names), 'Provide at most 16 explicit local image paths.')
    refs, remaining = [], TOTAL_LIMIT
    for name in names:
        item = read_reference(wd / name, min(remaining, IMAGE_LIMIT))
        refs.append(item)
        remaining -= len(item[0])
    key = os.environ.get('EXTROCO_API_KEY', '')
    require(re.fullmatch(r'[!-~]{1,4096}', key), 'Set EXTROCO_API_KEY in the process environment.')
    directory.mkdir(parents=True, exist_ok=True)
    try:
        result = request_images(key, {'model': model, 'prompt': prompt, 'n': n}, refs)
    except Problem:
        raise
    except Exception:
        raise Problem('Generation request or response failed. The request may have been charged; no retry was made.') from None
    entries = result.get('data') if isinstance(result, dict) else None
    require(isinstance(entries, list), 'Provider did not return an image list; nothing saved. No retry was made.')
    require(len(entries) == n, 'Provider returned %d of %d requested images; nothing saved. No retry was made.' % (len(entries), n))
    images, remaining = [], TOTAL_LIMIT
    for item in entries:
        require(isinstance(item, dict), 'Invalid image result.')
        limit = min(remaining, IMAGE_LIMIT)
        if item.get('b64_json') is not None:
            encoded = item['b64_json']
            require(isinstance(encoded, str) and len(encoded) <= 4*((limit+2)//3), 'Invalid or oversized base64 image.')
            data = base64.b64decode(encoded, validate=True)
        else:
            try:
                data = download(item.get('url'), limit)
            except Problem:
                raise
            except Exception:
                raise Problem('Image download failed after generation. The request may have been charged; no retry was made.') from None
        require(0 < len(data) <= limit, 'Invalid output size.')
        remaining -= len(data)
        images.append((data, kind(data)[0]))
    try:
        paths = publish(directory, images)
    except OSError:
        raise Problem('Saving generated images failed. The request may have been charged; no retry was made.') from None
    return {'model': model, 'count': n, 'paths': paths}


def safe_error(exc):
    if isinstance(exc, Problem):
        return str(exc)
    if isinstance(exc, (ValueError, UnicodeError, binascii.Error, RecursionError)):
        return 'Invalid argument, encoding or provider response. No retry was made.'
    return 'File, network or processing error. No retry was made.'


def rpc(msg):
    def error(code, message, ident=None):
        return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': code, 'message': message}}
    if not isinstance(msg, dict) or msg.get('jsonrpc') != '2.0' or not isinstance(msg.get('method'), str):
        return error(-32600, 'Invalid Request')
    if 'id' not in msg:
        return None
    ident, method, params = msg['id'], msg['method'], msg.get('params', {})
    if type(ident) not in (str, int):
        return error(-32600, 'Invalid Request')
    if not isinstance(params, dict):
        return error(-32602, 'Invalid params', ident)
    if method == 'initialize':
        version = params.get('protocolVersion')
        result = {'protocolVersion': version if version in PROTOCOLS else PROTOCOLS[0], 'capabilities': {'tools': {}}, 'serverInfo': {'name': 'image-gen', 'version': '1.0.0'}}
    elif method == 'ping':
        result = {}
    elif method == 'tools/list':
        result = {'tools': [{'name': 'image_gen', 'description': 'Generate images via Extroco and save the files locally. Only attach user-selected references.', 'inputSchema': SCHEMA}]}
    elif method == 'tools/call':
        if params.get('name') != 'image_gen':
            return error(-32602, 'Unknown tool', ident)
        try:
            result = {'content': [{'type': 'text', 'text': json.dumps(generate(params.get('arguments')))}]}
        except Exception as exc:
            result = {'isError': True, 'content': [{'type': 'text', 'text': safe_error(exc)}]}
    else:
        return error(-32601, 'Method not found', ident)
    return {'jsonrpc': '2.0', 'id': ident, 'result': result}


def mcp():
    stream = sys.stdin.buffer
    while True:
        line = stream.readline(MIB + 1)
        if not line:
            return
        try:
            if len(line) > MIB:
                while line and not line.endswith(b'\n'):
                    line = stream.readline(MIB + 1)
                raise ValueError
            reply = rpc(json.loads(line))
        except (ValueError, RecursionError):
            reply = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}}
        if reply is not None:
            print(json.dumps(reply), flush=True)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, 'Invalid command arguments. Use --help.\n')


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    subs = parser.add_subparsers(dest='command', required=True)
    gen = subs.add_parser('generate', allow_abbrev=False)
    gen.add_argument('--prompt', required=True)
    gen.add_argument('--reference', dest='references', action='append', default=[])
    gen.add_argument('--count', type=int, default=1)
    gen.add_argument('--model', default=argparse.SUPPRESS)
    gen.add_argument('--output-dir', default='outputs')
    subs.add_parser('check', help='report configuration presence offline')
    subs.add_parser('mcp', help='serve MCP on stdio')
    args = vars(parser.parse_args())
    command = args.pop('command')
    if command == 'check':
        print(json.dumps({'offline': True, 'api_key_configured': bool(os.environ.get('EXTROCO_API_KEY')), 'model_configured': bool(os.environ.get('EXTROCO_IMAGE_MODEL'))}))
    elif command == 'mcp':
        mcp()
    else:
        args['workdir'] = os.getcwd()
        print(json.dumps(generate(args)))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(safe_error(exc), file=sys.stderr)
        sys.exit(1)
