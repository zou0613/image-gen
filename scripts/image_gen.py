#!/usr/bin/env python3
"""Extroco image generation CLI (stdlib only)."""
# 阅读顺序：main 解析 CLI → generate 组织任务 → request_images 提交 → publish 保存。
# check 是独立的离线分支，不会进入生成流程。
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

# 密钥只发往这个固定的 API 主机。结果图片可能位于另一个下载域名。
HOST = 'api.extroco.com'
MIB = 1024 * 1024
# 按二进制 MiB 计量：单图最多 20 MiB，参考图和输出图分别共享 60 MiB 预算。
# JSON 上限较大，因为 Base64 每 3 字节约变成 4 个字符，还要容纳 JSON 结构。
IMAGE_LIMIT = 20 * MIB
TOTAL_LIMIT = 60 * MIB
JSON_LIMIT = 82 * MIB
TIMEOUT = 180


class Problem(Exception):
    """Only static, safe messages are exposed to users."""


# 业务校验统一抛出 Problem；提示由脚本生成，不直接转发服务端响应。
def require(condition, message):
    if not condition:
        raise Problem(message)


def text(value):
    # strip 只用于判断是否全是空白，不会修改之后发送的提示词。
    return isinstance(value, str) and bool(value.strip()) and '\0' not in value


def kind(data):
    # 根据文件签名和部分结构识别格式，而不信任扩展名；这不是完整的图像解码验证。
    if data.startswith(b'\x89PNG\r\n\x1a\n') and data[12:16] == b'IHDR' and data.endswith(b'IEND\xaeB`\x82'):
        return 'png', 'image/png'
    if data.startswith(b'\xff\xd8\xff') and data.endswith(b'\xff\xd9'):
        return 'jpg', 'image/jpeg'
    if data.startswith(b'RIFF') and data[8:12] == b'WEBP' and data[12:16] in (b'VP8 ', b'VP8L', b'VP8X') and int.from_bytes(data[4:8], 'little') + 8 == len(data):
        return 'webp', 'image/webp'
    raise Problem('Expected a PNG, JPEG or WebP image.')


def bounded(stream, limit):
    # 多读一个字节用于区分「刚好达到上限」与「超出上限」，无需读完整个大响应。
    data = stream.read(limit + 1)
    require(len(data) <= limit, 'Payload exceeds size limit.')
    return data


def read_reference(path, limit):
    # 先打开再对同一文件描述符做 fstat，只接收普通文件，随后按剩余预算读取。
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0))
    with os.fdopen(fd, 'rb') as f:
        info = os.fstat(f.fileno())
        require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit, 'Invalid reference file or size.')
        data = bounded(f, limit)
    return data, kind(data)


def multipart(fields, refs):
    # multipart 用随机边界分隔字段；文字按 UTF-8 编码，图片则原样写入。
    boundary = 'img-' + secrets.token_hex(32)
    chunks = []

    def part(header, value):
        chunks.extend([('--' + boundary + '\r\nContent-Disposition: form-data; ' + header + '\r\n\r\n').encode('ascii'), value, b'\r\n'])

    for k, v in fields.items():
        part('name="%s"' % k, str(v).encode('utf-8'))
    # 单图和多图字段名不同。按输入顺序编号，不把用户本地文件名写入上传文件名。
    name = 'image[]' if len(refs) > 1 else 'image'
    for index, (data, (ext, mime)) in enumerate(refs):
        part('name="%s"; filename="reference-%d.%s"\r\nContent-Type: %s' % (name, index + 1, ext, mime), data)
    chunks.append(('--' + boundary + '--\r\n').encode('ascii'))
    return b''.join(chunks), 'multipart/form-data; boundary=' + boundary


def request_images(key, fields, refs):
    # 无参考图：JSON 文生图；有参考图：multipart 编辑。无论要几张，都只提交一次 POST。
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


# 服务端返回的下载地址不能直接信任：排除非公网、保留和特殊用途地址。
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
        # 检查 DNS 返回的所有候选地址，随后直接连接已检查的地址，不再次解析域名。
        # TLS 仍使用原主机名校验证书。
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
    # 只接受 HTTPS 默认端口，不允许 URL 内嵌账号密码。查询串可能是下载签名，须保留。
    require(u.scheme == 'https' and u.hostname and u.username is None and u.password is None and u.port in (None, 443) and not u.fragment and '%' not in u.netloc, 'Invalid download URL.')
    conn = DownloadConnection(u.hostname, timeout=60, context=ssl.create_default_context())
    try:
        # 下载请求不携带生图密钥；非 200 直接报错，不跟随跳转。
        conn.request('GET', (u.path or '/') + ('?' + u.query if u.query else ''), headers={'Accept': 'image/*'})
        response = conn.getresponse()
        require(response.status == 200, 'Image download failed. No redirect or retry was attempted.')
        return bounded(response, limit)
    finally:
        conn.close()


def publish(directory, images):
    paths = []
    try:
        # 临时文件与最终文件位于同一目录；硬链接只在目标不存在时创建，避免覆盖。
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
        # 如果这批图片写到一半失败，清理本次已发布的路径，不删除此前生成的文件。
        for path in paths:
            path.unlink()
        raise
    return [str(p) for p in paths]


def generate(args):
    # 以下检查都在可能计费的 POST 之前完成。提示词只校验，不做翻译或改写。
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
    # 将 CLI 参数转换为接口字段：count 对应 n，其余四个文生图选项仅在显式传入时发送。
    fields = {'model': model, 'prompt': prompt, 'n': n}
    for option in ('size', 'quality', 'style', 'response_format'):
        if option in args:
            require(not names, 'Generation options cannot be combined with --reference.')
            value = args[option]
            require(text(value) and value.isprintable(), 'Generation options must be nonempty printable strings.')
            fields[option] = value
    refs, remaining = [], TOTAL_LIMIT
    for name in names:
        # 每读一张都扣减整批预算，因此多图不能绕过单图或总大小上限。
        item = read_reference(wd / name, min(remaining, IMAGE_LIMIT))
        refs.append(item)
        remaining -= len(item[0])
    key = os.environ.get('EXTROCO_API_KEY', '')
    require(re.fullmatch(r'[!-~]{1,4096}', key), 'Set EXTROCO_API_KEY in the process environment.')
    directory.mkdir(parents=True, exist_ok=True)
    try:
        result = request_images(key, fields, refs)
    except Problem:
        raise
    except Exception:
        raise Problem('Generation request or response failed. The request may have been charged; no retry was made.') from None
    # 先核对数量，再收集整批图片；未收齐或有一张格式不符时不发布任何结果。
    entries = result.get('data') if isinstance(result, dict) else None
    require(isinstance(entries, list), 'Provider did not return an image list; nothing saved. No retry was made.')
    require(len(entries) == n, 'Provider returned %d of %d requested images; nothing saved. No retry was made.' % (len(entries), n))
    images, remaining = [], TOTAL_LIMIT
    for item in entries:
        require(isinstance(item, dict), 'Invalid image result.')
        limit = min(remaining, IMAGE_LIMIT)
        # 返回 Base64 时先检查编码长度再严格解码；没有该字段时才按 URL 下载。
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
    # 未知异常使用固定提示，不回显潜在含签名 URL、密钥或请求内容的异常原文。
    if isinstance(exc, Problem):
        return str(exc)
    if isinstance(exc, (ValueError, UnicodeError, binascii.Error, RecursionError)):
        return 'Invalid argument, encoding or provider response. No retry was made.'
    return 'File, network or processing error. No retry was made.'


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # 参数拼错时不把用户传入的原始参数抄到错误输出。
        self.exit(2, 'Invalid command arguments. Use --help.\n')


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    subs = parser.add_subparsers(dest='command', required=True)
    gen = subs.add_parser('generate', allow_abbrev=False)
    gen.add_argument('--prompt', required=True)
    gen.add_argument('--reference', dest='references', action='append', default=[])
    gen.add_argument('--count', '--n', type=int, default=1, help='number of images, 1–10')
    # SUPPRESS 让未传的选项根本不出现在参数字典中，服务端默认值因此保留。
    options = gen.add_argument_group('text-to-image options (provider defaults when omitted)')
    options.add_argument('--size', default=argparse.SUPPRESS, help='image dimensions, e.g. 1024x1024')
    options.add_argument('--quality', default=argparse.SUPPRESS, help='quality preset, e.g. standard')
    options.add_argument('--style', default=argparse.SUPPRESS, help='style preset, e.g. vivid')
    options.add_argument('--response-format', default=argparse.SUPPRESS, help='provider response format, e.g. url or b64_json')
    gen.add_argument('--model', default=argparse.SUPPRESS)
    gen.add_argument('--output-dir', default='outputs')
    subs.add_parser('check', help='report configuration presence offline')
    args = vars(parser.parse_args())
    command = args.pop('command')
    if command == 'check':
        # 仅报告当前进程有没有配置，不输出变量内容，也不验证密钥有效性。
        print(json.dumps({'offline': True, 'api_key_configured': bool(os.environ.get('EXTROCO_API_KEY')), 'model_configured': bool(os.environ.get('EXTROCO_IMAGE_MODEL'))}))
    else:
        # 相对参考图和默认输出目录以调用者的工作目录为基准，不以脚本安装目录为基准。
        args['workdir'] = os.getcwd()
        print(json.dumps(generate(args)))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(safe_error(exc), file=sys.stderr)
        sys.exit(1)
