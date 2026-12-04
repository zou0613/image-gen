#!/usr/bin/env python3
"""Extroco image generation CLI (stdlib only)."""
# 阅读顺序：main 解析 CLI → generate 组织任务 → request_images 提交 → publish 保存。
# check 是独立的离线分支，不会进入生成流程。
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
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

from check_models import DEFAULT_MODEL, SEEDREAM, SUPPORTED, list_models
from image_dimensions import image_dimensions

# 密钥只发往这个固定的 API 主机。结果图片可能位于另一个下载域名。
HOST = 'api.extroco.com'
MIB = 1024 * 1024
# 按二进制 MiB 计量：单图最多 20 MiB，参考图和输出图分别共享 60 MiB 预算。
# JSON 上限较大，因为 Base64 每 3 字节约变成 4 个字符，还要容纳 JSON 结构。
IMAGE_LIMIT = 20 * MIB
TOTAL_LIMIT = 60 * MIB
JSON_LIMIT = 82 * MIB
TIMEOUT = 180
MAX_PARALLEL = 8
# 这两个精确 ID 在 generations 实测过透明底，不随默认模型或验收名单扩展。
GPT_TRANSPARENT_MODELS = ('gpt-image-2.6-flare', 'gpt-image-2.6-sunburst')


class Problem(Exception):
    """Only static, safe messages are exposed to users."""

    def __init__(self, message, *, stage=None):
        super().__init__(message)
        self.stage = stage


@contextmanager
def at_stage(stage, fallback):
    # 只保留脚本生成的报错；网络和文件异常原文可能含签名 URL、密钥或本地路径。
    try:
        yield
    except Exception as exc:
        if isinstance(exc, Problem) and exc.stage is not None:
            raise
        detail = str(exc) if isinstance(exc, Problem) else fallback
        notice = ('No generation request was sent.' if stage == 'preflight'
                  else 'The generation request may have been charged; no retry was made.')
        raise Problem(f'{detail} {notice}', stage=stage) from None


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


def prepare_request(fields, refs):
    # 同一批请求共用不可变的请求体，避免每个线程重复编码大图。
    if refs and fields['model'] != SEEDREAM:
        body, media = multipart(fields, refs)
        return '/v1/images/edits', body, media
    if refs:
        images = ['data:%s;base64,%s' % (mime, base64.b64encode(data).decode('ascii'))
                  for data, (_, mime) in refs]
        fields = dict(fields, image=images[0] if len(images) == 1 else images)
    return '/v1/images/generations', json.dumps(fields).encode('ascii'), 'application/json'


def request_images(key, request):
    route, body, media = request
    conn = http.client.HTTPSConnection(HOST, timeout=TIMEOUT)
    try:
        conn.request('POST', route, body, {'Authorization': 'Bearer ' + key, 'Content-Type': media, 'Accept': 'application/json'})
        response = conn.getresponse()
        require(response.status == 200, 'Provider returned HTTP %d.' % response.status)
        with at_stage('response', 'Could not read or decode the provider JSON response.'):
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
        require(response.status == 200, 'Image download returned HTTP %d; redirects are not followed.' % response.status)
        return bounded(response, limit)
    finally:
        conn.close()


def publish(directory, data, ext):
    # 同目录写完并关闭再硬链接，不覆盖旧文件；出错时也在关闭后清理临时文件。
    path = directory / ('image-' + secrets.token_hex(16) + '.' + ext)
    f = tempfile.NamedTemporaryFile(dir=directory, delete=False)
    try:
        with f:
            f.write(data)
        os.link(f.name, path)
    finally:
        os.unlink(f.name)
    return str(path)


def prepare_output(directory):
    try:
        directory = directory.resolve()
        directory.mkdir(parents=True, exist_ok=True)
        # 在目标目录走一遍实际保存流程，检查写入和硬链接，成功后移除探测文件。
        os.unlink(publish(directory, b'\0', 'tmp'))
    except (OSError, RuntimeError):
        raise Problem('Could not prepare output directory. Choose a writable --output-dir on a filesystem '
                      'that supports hard links.') from None
    return directory


def generate(args):
    # 以下检查都在可能计费的 POST 之前完成。提示词只校验，不做翻译或改写。
    with at_stage('preflight', 'Could not prepare generation. Check local inputs and configuration.'):
        prompt = args.get('prompt')
        require(text(prompt) and len(prompt) <= 32000, 'Provide a nonempty prompt of at most 32000 characters.')
        prompt.encode('utf-8')  # Reject unpaired surrogates before issuing a billable request.
        model = args.get('model', os.environ.get('EXTROCO_IMAGE_MODEL') or None)
        require(model is None or (text(model) and len(model) <= 256 and model.isprintable()), 'Invalid model ID.')
        n = args.get('count', 1)
        require(type(n) is int and 1 <= n <= 10, 'Count must be an integer from 1 to 10.')
        wd = args.get('workdir')
        require(text(wd) and Path(wd).is_absolute() and Path(wd).is_dir(), 'Workdir must be an existing absolute directory.')
        wd = Path(wd)
        output = args.get('output_dir', 'outputs')
        require(text(output), 'Invalid output directory.')
        key = os.environ.get('EXTROCO_API_KEY', '')
        require(re.fullmatch(r'[!-~]{1,4096}', key), 'Set EXTROCO_API_KEY in the process environment.')
        if model is None:
            # 默认值只根据本次只读查询的完整列表决定。不把其他候选型号当成自动回退。
            try:
                models = list_models(key)
            except RuntimeError as exc:
                raise Problem(str(exc)) from None
            if DEFAULT_MODEL not in models:
                return {'model': None, 'count': 0, 'paths': [], 'requested_size': args.get('size'),
                        'images': [], 'available_models': models, 'selection_required': True}
            model = DEFAULT_MODEL
        names = args.get('references', [])
        max_refs = 10 if model == SEEDREAM else 16
        require(isinstance(names, list) and len(names) <= max_refs and all(text(p) for p in names),
                'Provide at most %d explicit local image paths.' % max_refs)
        # count 是本地任务总数，每个 POST 只要一张，已校验的提示词和参考图原样复用。
        fields = {'model': model, 'prompt': prompt, 'n': 1}
        for option in ('size', 'response_format'):
            if option in args:
                if option == 'size':
                    require(not names or model == SEEDREAM, '--size with reference images is supported only for Seedream 5.5.')
                value = args[option]
                require(text(value) and value.isprintable(), 'Generation options must be nonempty printable strings.')
                fields[option] = value
        if model in SUPPORTED:
            fields.setdefault('response_format', 'b64_json')
        if 'background' in args:
            background = args['background']
            require(background in ('auto', 'opaque', 'transparent'), 'Invalid background option.')
            if model != SEEDREAM:
                require(model in GPT_TRANSPARENT_MODELS, '--background is not supported for this model.')
                require(not names, '--background with reference images is supported only for Seedream 5.5.')
                require(background == 'transparent', 'For GPT Image 2.6, the CLI accepts only --background transparent.')
            # 背景独立于提示词；只在 Seedream 的透明请求中补发 PNG 格式。
            fields['background'] = background
            if model == SEEDREAM and background == 'transparent':
                fields['output_format'] = 'png'
        if 'watermark' in args:
            require(model == SEEDREAM, f'--watermark requires --model {SEEDREAM} or the same configured model.')
        if model == SEEDREAM:
            watermark = args.get('watermark', 'false')
            require(watermark in ('true', 'false'), 'Invalid watermark option. Use --watermark true or false.')
            # Seedream 默认关闭可见水印；只在明确开启时发送 JSON true。
            fields['watermark'] = watermark == 'true'
        refs, remaining = [], TOTAL_LIMIT
        for index, name in enumerate(names, 1):
            # 每读一张都扣减整批预算，因此多图不能绕过单图或总大小上限。
            with at_stage('preflight', f'Could not read reference image {index}. Check that it exists and is readable.'):
                item = read_reference(wd / name, min(remaining, IMAGE_LIMIT))
            refs.append(item)
            remaining -= len(item[0])
        request = prepare_request(fields, refs)
        del refs
        directory = prepare_output(wd / output)
    images, errors = [], []
    remaining = TOTAL_LIMIT
    started = 0
    # 逐批提交，不预排整队；一批有失败就收完该批，不再启动下一批付费请求。
    with ThreadPoolExecutor(max_workers=min(n, MAX_PARALLEL)) as pool:
        while started < n and not errors:
            if remaining == 0:
                errors.append({'index': started + 1, 'stage': 'preflight',
                               'message': 'Total output size limit reached. No generation request was sent for this image.'})
                break
            batch = [pool.submit(generate_one, key, request, min(remaining, IMAGE_LIMIT))
                     for _ in range(min(n - started, MAX_PARALLEL))]
            for index, future in enumerate(batch, start=started + 1):
                try:
                    with at_stage('request', 'Generation task did not complete.'):
                        data, ext = future.result()
                    with at_stage('response', 'Could not read pixel dimensions from the returned image.'):
                        width, height = image_dimensions(data, ext)
                    with at_stage('save', 'Image received but saving failed. Check the output directory and disk space.'):
                        require(len(data) <= remaining, 'Total output size limit exceeded; image not saved.')
                        path = publish(directory, data, ext)
                    images.append({'path': path, 'width': width, 'height': height,
                                   'format': 'jpeg' if ext == 'jpg' else ext})
                    remaining -= len(data)
                except Problem as exc:
                    errors.append({'index': index, 'stage': exc.stage, 'message': str(exc)})
            started += len(batch)
            del batch, future  # 不在下一批请求期间保留这些 Future 的图片字节。
    result = {'model': model, 'count': len(images), 'paths': [img['path'] for img in images],
              'requested_size': fields.get('size'), 'images': images}
    if errors:
        result.update(requested=n, not_started=n - started, errors=errors)
    return result


def generate_one(key, request, limit):
    with at_stage('request', 'Could not complete the generation request or receive its HTTP status.'):
        result = request_images(key, request)
    # 每个请求必须恰好返回一张图。异常只影响这次请求，不丢弃同批的成功结果。
    with at_stage('response', 'Could not decode the image in the provider response.'):
        entries = result.get('data') if isinstance(result, dict) else None
        require(isinstance(entries, list) and len(entries) == 1, 'Expected exactly one image from this request.')
        item = entries[0]
        require(isinstance(item, dict), 'Invalid image result.')
        encoded = item.get('b64_json')
        if encoded is not None:
            require(isinstance(encoded, str) and len(encoded) <= 4*((limit+2)//3), 'Invalid or oversized base64 image.')
            data = base64.b64decode(encoded, validate=True)
            return validate_image(data, limit)
        url = item.get('url')
        require(isinstance(url, str) and url, 'Image result contains neither base64 data nor a download URL.')
    with at_stage('download', 'Could not download the returned image.'):
        return validate_image(download(url, limit), limit)


def validate_image(data, limit):
    require(0 < len(data) <= limit, 'Invalid output size.')
    return data, kind(data)[0]


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # 参数拼错时不把用户传入的原始参数抄到错误输出。
        self.exit(2, 'Invalid command arguments. Use --help. No generation request was sent.\n')


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    subs = parser.add_subparsers(dest='command', required=True)
    gen = subs.add_parser('generate', allow_abbrev=False)
    gen.add_argument('--prompt', required=True)
    gen.add_argument('--reference', dest='references', action='append', default=[])
    gen.add_argument('--count', '--n', type=int, default=1, help=f'total images, 1–10; one request per image, up to {MAX_PARALLEL} in parallel')
    # SUPPRESS 区分用户显式传值和未传，只有后者才套用已测模型的本地保存默认值。
    options = gen.add_argument_group('generation options')
    options.add_argument('--background', choices=('auto', 'opaque', 'transparent'), default=argparse.SUPPRESS,
                         help='transparent: GPT 2.6 Flare/Sunburst without references, or Seedream 5.5; auto/opaque: Seedream only')
    options.add_argument('--watermark', choices=('true', 'false'), default=argparse.SUPPRESS,
                         help='visible watermark; Seedream 5.5 only (default: false for Seedream)')
    options.add_argument('--size', default=argparse.SUPPRESS, help='image dimensions, e.g. 1024x1024')
    options.add_argument('--response-format', default=argparse.SUPPRESS, help='provider response format, e.g. url or b64_json')
    gen.add_argument('--model', default=argparse.SUPPRESS,
                     help=f'explicit model ID; without an override, use {DEFAULT_MODEL} only if visible')
    gen.add_argument('--output-dir', default='outputs', help='save directory (default: outputs/ under the current working directory)')
    subs.add_parser('check', help='report configuration presence offline')
    args = vars(parser.parse_args())
    command = args.pop('command')
    if command == 'check':
        # 仅报告当前进程有没有配置，不输出变量内容，也不验证密钥有效性。
        print(json.dumps({'offline': True, 'api_key_configured': bool(os.environ.get('EXTROCO_API_KEY')), 'model_configured': bool(os.environ.get('EXTROCO_IMAGE_MODEL'))}))
    else:
        try:
            # 相对参考图和默认输出目录以调用者的工作目录为基准，不以脚本安装目录为基准。
            with at_stage('preflight', 'Could not determine the current working directory.'):
                args['workdir'] = os.getcwd()
            result = generate(args)
        except Problem as exc:
            print(str(exc), file=sys.stderr)
            sys.exit(1)
        print(json.dumps(result))
        if result.get('selection_required'):
            sys.exit(2)
        if result.get('errors'):
            sys.exit(1)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        print('Unexpected local processing error. Check for saved images before trying again; no retry was made.',
              file=sys.stderr)
        sys.exit(1)
