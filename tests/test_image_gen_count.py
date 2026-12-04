"""Offline regression tests for the CLI's single-image request batches."""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import importlib.util
from io import StringIO
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Event, local
import unittest
from unittest.mock import patch
import zlib


script = Path(__file__).resolve().parents[1] / 'scripts' / 'image_gen.py'
spec = importlib.util.spec_from_file_location('image_gen', script)
image_gen = importlib.util.module_from_spec(spec)
with patch.object(sys, 'path', [str(script.parent)] + sys.path):
    spec.loader.exec_module(image_gen)
REAL_REQUEST_IMAGES = image_gen.request_images


def png(gray, alpha=None):
    """A real 1×1 grayscale PNG, or RGBA when alpha is supplied."""
    def chunk(tag, payload):
        return (struct.pack('>I', len(payload)) + tag + payload
                + struct.pack('>I', zlib.crc32(tag + payload)))

    color_type, pixel = (0, [gray]) if alpha is None else (6, [gray, gray, gray, alpha])
    header = struct.pack('>IIBBBBB', 1, 1, 8, color_type, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header)
            + chunk(b'IDAT', zlib.compress(bytes([0, *pixel]))) + chunk(b'IEND', b''))


def response(data):
    return {'data': [{'b64_json': base64.b64encode(data).decode('ascii')}]}


class ImageCountTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.work = Path(self.stack.enter_context(TemporaryDirectory())).resolve()
        self.args = {'model': 'test-model', 'prompt': '  一棵树  ', 'workdir': str(self.work)}
        self.stack.enter_context(patch.object(image_gen.os, 'environ', {'EXTROCO_API_KEY': 'fake'}))
        # Allow only explicit HTTP fakes. A regression must not send requests to the real service.
        for operation in ('create_connection', 'getaddrinfo', 'socket'):
            blocked = self.stack.enter_context(patch.object(image_gen.socket, operation,
                side_effect=AssertionError('Network access is not allowed in offline tests')))
            self.addCleanup(blocked.assert_not_called)
        self.request = self.stack.enter_context(patch.object(image_gen, 'request_images'))
        self.request.return_value = response(png(0))

    def test_default_single_image_preserves_options_and_success_contract(self):
        result = image_gen.generate(dict(self.args, size='1024x1024', response_format='b64_json'))
        self.request.assert_called_once()
        route, body, _ = self.request.call_args.args[1]
        self.assertEqual(route, '/v1/images/generations')
        self.assertEqual(json.loads(body), {
            'model': 'test-model', 'prompt': '  一棵树  ', 'n': 1,
            'size': '1024x1024', 'response_format': 'b64_json',
        })
        self.assertEqual(result['requested_size'], '1024x1024')
        self.assertEqual(result['images'], [{'path': result['paths'][0], 'width': 1, 'height': 1, 'format': 'png'}])
        self.assertEqual((result['model'], result['count']), ('test-model', 1))
        self.assertEqual([Path(p).read_bytes() for p in result['paths']], [png(0)])

    def test_cli_creates_default_or_explicit_output_directory_before_post(self):
        for options, directory in (
            ([], self.work / 'outputs'),
            (['--output-dir', 'art/drafts'], self.work / 'art/drafts'),
            (['--output-dir', str(self.work / 'more' / 'images')], self.work / 'more/images'),
        ):
            with self.subTest(options=options):
                self.assertFalse(directory.exists())

                def request(*_):
                    self.assertTrue(directory.is_dir())
                    self.assertEqual(list(directory.iterdir()), [])
                    return response(png(0))

                self.request.reset_mock()
                self.request.side_effect = request
                argv = [str(script), 'generate', '--model', 'test-model', '--prompt', 'tree', *options]
                stdout = StringIO()
                with patch.object(sys, 'argv', argv), patch.object(image_gen.os, 'getcwd', return_value=str(self.work)):
                    with redirect_stdout(stdout):
                        image_gen.main()
                result = json.loads(stdout.getvalue())
                self.request.assert_called_once()
                self.assertEqual(result['count'], 1)
                saved = Path(result['paths'][0])
                self.assertEqual(saved.parent, directory)
                self.assertEqual(saved.read_bytes(), png(0))
                self.assertEqual(list(directory.iterdir()), [saved])

    def test_output_conflicting_with_existing_file_never_starts_a_request(self):
        path = self.work / 'not-a-directory'
        path.write_text('keep me', encoding='utf-8')
        with self.assertRaisesRegex(image_gen.Problem, 'No generation request was sent'):
            image_gen.generate(dict(self.args, output_dir=path.name))
        self.assertEqual(path.read_text(encoding='utf-8'), 'keep me')
        self.assertFalse((self.work / 'outputs').exists())
        self.request.assert_not_called()

    def test_unwritable_output_directory_never_starts_a_request(self):
        with patch.object(image_gen.tempfile, 'NamedTemporaryFile', side_effect=PermissionError('denied')):
            with self.assertRaisesRegex(image_gen.Problem, 'No generation request was sent'):
                image_gen.generate(self.args)
        self.assertEqual(list((self.work / 'outputs').iterdir()), [])
        self.request.assert_not_called()

    def test_output_without_hard_links_never_starts_a_request_or_leaves_temporary_files(self):
        directory = self.work / 'outputs'
        directory.mkdir()
        existing = directory / 'existing.png'
        existing.write_bytes(png(99))

        def reject_link(src, dst):
            self.assertEqual(Path(src).parent, directory)
            self.assertEqual(Path(src).read_bytes(), b'\0')
            self.assertEqual(Path(dst).parent, directory)
            raise OSError('hard links are unsupported')

        with patch.object(image_gen.os, 'link', side_effect=reject_link) as link:
            with self.assertRaisesRegex(image_gen.Problem, 'No generation request was sent'):
                image_gen.generate(self.args)
        link.assert_called_once()
        self.assertEqual(list(directory.iterdir()), [existing])
        self.assertEqual(existing.read_bytes(), png(99))
        self.request.assert_not_called()

    def test_unreadable_reference_reports_no_submission_on_stderr(self):
        private_name = 'private-reference-path.png'
        argv = [str(script), 'generate', '--model', 'test-model', '--prompt', 'tree',
                '--reference', private_name]
        stdout, stderr = StringIO(), StringIO()
        with patch.object(sys, 'argv', argv), patch.object(image_gen.os, 'getcwd', return_value=str(self.work)):
            with redirect_stdout(stdout), redirect_stderr(stderr), self.assertRaises(SystemExit) as exit_status:
                image_gen.main()
        self.assertEqual(exit_status.exception.code, 1)
        self.assertEqual(stdout.getvalue(), '')
        self.assertIn('reference image 1', stderr.getvalue())
        self.assertIn('No generation request was sent', stderr.getvalue())
        self.assertNotIn(private_name, stderr.getvalue())
        self.assertFalse((self.work / 'outputs').exists())
        self.request.assert_not_called()

    def test_default_uses_sunburst_only_when_visible(self):
        args = {k: v for k, v in self.args.items() if k != 'model'}
        with patch.object(image_gen, 'list_models', return_value=[image_gen.SEEDREAM, image_gen.DEFAULT_MODEL]) as lookup:
            result = image_gen.generate(args)
        lookup.assert_called_once_with('fake')
        self.request.assert_called_once()
        fields = json.loads(self.request.call_args.args[1][1])
        self.assertEqual(fields['model'], image_gen.DEFAULT_MODEL)
        self.assertEqual(fields['response_format'], 'b64_json')
        self.assertEqual(result['model'], image_gen.DEFAULT_MODEL)
        self.assertNotIn('selection_required', result)

    def test_no_sunburst_lists_every_model_and_exits_before_generation(self):
        models = ['chat-model', image_gen.SEEDREAM, 'gpt-image-2.6-flare', 'new-image-model']
        argv = ['image_gen', 'generate', '--prompt', 'tree', '--size', '2K']
        stdout = StringIO()
        with patch.object(image_gen, 'list_models', return_value=models) as lookup:
            with patch.object(sys, 'argv', argv), patch.object(image_gen.os, 'getcwd', return_value=str(self.work)):
                with redirect_stdout(stdout), self.assertRaises(SystemExit) as exc:
                    image_gen.main()
        lookup.assert_called_once_with('fake')
        self.assertEqual(exc.exception.code, 2)
        self.assertEqual(json.loads(stdout.getvalue()), {'model': None, 'count': 0, 'paths': [],
                         'requested_size': '2K', 'images': [], 'available_models': models,
                         'selection_required': True})
        self.request.assert_not_called()
        self.assertFalse((self.work / 'outputs').exists())

    def test_model_lookup_failure_is_not_a_fallback(self):
        args = {k: v for k, v in self.args.items() if k != 'model'}
        with patch.object(image_gen, 'list_models', side_effect=RuntimeError('模型查询失败（HTTP 502）')):
            with self.assertRaisesRegex(image_gen.Problem, 'HTTP 502'):
                image_gen.generate(args)
        self.request.assert_not_called()
        self.assertFalse((self.work / 'outputs').exists())

    def test_explicit_model_then_environment_bypass_model_selection(self):
        args = {k: v for k, v in self.args.items() if k != 'model'}
        env = {'EXTROCO_API_KEY': 'fake', 'EXTROCO_IMAGE_MODEL': 'configured-model'}
        with patch.object(image_gen.os, 'environ', env), patch.object(image_gen, 'list_models') as lookup:
            self.assertEqual(image_gen.generate(args)['model'], 'configured-model')
            self.assertEqual(image_gen.generate(dict(args, model='explicit-model'))['model'], 'explicit-model')
        lookup.assert_not_called()
        self.assertEqual(self.request.call_count, 2)

    def test_seedream_reference_json_and_transparent_png(self):
        model = image_gen.SEEDREAM
        for i in range(2):
            (self.work / str(i)).write_bytes(png(i))
        for names in ([], ['1'], ['1', '0']):
            with self.subTest(names=names):
                result = image_gen.generate(dict(self.args, model=model, references=names,
                                                 background='transparent', size='2K'))
                route, body, media = self.request.call_args.args[1]
                self.assertEqual((route, media), ('/v1/images/generations', 'application/json'))
                fields = json.loads(body)
                self.assertEqual((fields['prompt'], fields['size'], fields['n']), (self.args['prompt'], '2K', 1))
                self.assertEqual((fields['background'], fields['output_format'], fields['response_format']),
                                 ('transparent', 'png', 'b64_json'))
                self.assertIs(fields['watermark'], False)
                uris = ['data:image/png;base64,' + base64.b64encode(png(int(n))).decode() for n in names]
                if names:
                    self.assertEqual(fields['image'], uris[0] if len(names) == 1 else uris)
                else:
                    self.assertNotIn('image', fields)
                self.assertEqual(result['requested_size'], '2K')
                self.assertEqual(result['images'][0]['width'], 1)

    def test_gpt_transparent_cli_uses_separate_field_and_saves_original(self):
        data = png(120, alpha=0)
        self.request.return_value = response(data)
        for model in ('gpt-image-2.6-flare', 'gpt-image-2.6-sunburst'):
            with self.subTest(model=model):
                self.request.reset_mock()
                argv = ['image_gen', 'generate', '--model', model, '--prompt', self.args['prompt'],
                        '--background', 'transparent']
                stdout = StringIO()
                with patch.object(sys, 'argv', argv), patch.object(image_gen.os, 'getcwd', return_value=str(self.work)):
                    with redirect_stdout(stdout):
                        image_gen.main()
                self.request.assert_called_once()
                route, body, media = self.request.call_args.args[1]
                self.assertEqual((route, media), ('/v1/images/generations', 'application/json'))
                self.assertEqual(json.loads(body), {'model': model, 'prompt': self.args['prompt'], 'n': 1,
                                 'response_format': 'b64_json', 'background': 'transparent'})
                result = json.loads(stdout.getvalue())
                self.assertEqual(result['count'], 1)
                self.assertEqual(Path(result['paths'][0]).read_bytes(), data)

    def test_seedream_auto_and_opaque_do_not_add_output_format(self):
        for background in ('auto', 'opaque'):
            with self.subTest(background=background):
                image_gen.generate(dict(self.args, model=image_gen.SEEDREAM, background=background))
                fields = json.loads(self.request.call_args.args[1][1])
                self.assertEqual(fields['background'], background)
                self.assertNotIn('output_format', fields)

    def test_seedream_watermark_cli_sends_json_bool_without_changing_prompt(self):
        ref = self.work / 'ref.png'
        ref.write_bytes(png(42))
        cases = (
            (None, []),
            ('true', []),
            ('false', ['--reference', ref.name, '--background', 'transparent']),
        )
        for value, options in cases:
            with self.subTest(value=value):
                self.request.reset_mock()
                argv = ['image_gen', 'generate', '--model', image_gen.SEEDREAM, '--prompt', self.args['prompt'],
                        *options]
                if value is not None:
                    argv += ['--watermark', value]
                with patch.object(sys, 'argv', argv), patch.object(image_gen.os, 'getcwd', return_value=str(self.work)):
                    with redirect_stdout(StringIO()):
                        image_gen.main()
                self.request.assert_called_once()
                route, body, media = self.request.call_args.args[1]
                self.assertEqual((route, media), ('/v1/images/generations', 'application/json'))
                fields = json.loads(body)
                self.assertIs(fields['watermark'], value == 'true')
                self.assertEqual(fields['prompt'], self.args['prompt'])
                if options:
                    self.assertEqual(fields['image'], 'data:image/png;base64,' + base64.b64encode(png(42)).decode())
                    self.assertEqual(fields['background'], 'transparent')
                    self.assertEqual(fields['output_format'], 'png')
                else:
                    self.assertNotIn('image', fields)

    def test_watermark_rejects_unsupported_models_before_generation(self):
        for model in (*image_gen.GPT_TRANSPARENT_MODELS, 'unknown-image-model'):
            with self.subTest(model=model):
                with self.assertRaisesRegex(image_gen.Problem, '--watermark requires --model'):
                    image_gen.generate(dict(self.args, model=model, watermark='false'))
        self.request.assert_not_called()
        self.assertFalse((self.work / 'outputs').exists())

    def test_watermark_rejects_invalid_cli_value_without_submission(self):
        argv = ['image_gen', 'generate', '--model', image_gen.SEEDREAM, '--prompt', 'tree', '--watermark', 'off']
        stderr = StringIO()
        with patch.object(sys, 'argv', argv), redirect_stderr(stderr), self.assertRaises(SystemExit) as exit_status:
            image_gen.main()
        self.assertEqual(exit_status.exception.code, 2)
        self.assertIn('No generation request was sent', stderr.getvalue())
        self.request.assert_not_called()
        self.assertFalse((self.work / 'outputs').exists())

    def test_defaults_and_explicit_format(self):
        for model in (*image_gen.SUPPORTED, 'unknown'):
            for explicit in (None, 'url'):
                options = {} if explicit is None else {'response_format': explicit}
                result = image_gen.generate(dict(self.args, model=model, **options))
                fields = json.loads(self.request.call_args.args[1][1])
                self.assertEqual(fields.get('response_format'), explicit or ('b64_json' if model in image_gen.SUPPORTED else None))
                self.assertIsNone(result['requested_size'])
                self.assertNotIn('size', fields)
                self.assertNotIn('background', fields)
                self.assertNotIn('output_format', fields)
                if model == image_gen.SEEDREAM:
                    self.assertIs(fields['watermark'], False)
                else:
                    self.assertNotIn('watermark', fields)
        (self.work / 'ref').write_bytes(png(0))
        for options, expected in (({}, 'b64_json'), ({'response_format': 'url'}, 'url')):
            image_gen.generate(dict(self.args, model=image_gen.SUPPORTED[0], references=['ref'], **options))
            route, body, _ = self.request.call_args.args[1]
            self.assertEqual(route, '/v1/images/edits')
            self.assertIn(('name="response_format"\r\n\r\n%s\r\n' % expected).encode(), body)

    def test_url_response_keeps_download_guard_no_retry(self):
        url = 'https://127.0.0.1/private?signature=do-not-expose'
        self.request.return_value = {'data': [{'url': url}]}
        records = [(None, None, None, None, ('127.0.0.1', 443))]
        with patch.object(image_gen.socket, 'getaddrinfo', return_value=records) as resolve:
            result = image_gen.generate(dict(self.args, model=image_gen.SEEDREAM, response_format='url'))
        resolve.assert_called_once()
        self.assertEqual(result['paths'], [])
        error, = result['errors']
        self.assertEqual((error['index'], error['stage']), (1, 'download'))
        self.assertIn('not public', error['message'])
        self.assertIn('may have been charged', error['message'])
        self.assertIn('no retry', error['message'])
        self.assertNotIn('do-not-expose', error['message'])
        self.request.assert_called_once()

    def test_provider_http_and_invalid_json_have_distinct_stages(self):
        fake_key = 'fixture-key-do-not-expose'
        private_body = b'private-response-body'
        for status, stage, detail in ((429, 'request', 'HTTP 429'), (200, 'response', 'JSON response')):
            with self.subTest(status=status), patch.object(image_gen.http.client, 'HTTPSConnection') as connect:
                self.request.reset_mock()
                self.request.side_effect = REAL_REQUEST_IMAGES
                conn = connect.return_value
                reply = conn.getresponse.return_value
                reply.status = status
                reply.read.return_value = private_body
                with patch.object(image_gen.os, 'environ', {'EXTROCO_API_KEY': fake_key}):
                    result = image_gen.generate(self.args)
                error, = result['errors']
                self.assertEqual((error['stage'], result['paths']), (stage, []))
                self.assertIn(detail, error['message'])
                self.assertIn('may have been charged', error['message'])
                self.assertNotIn(private_body.decode(), error['message'])
                self.assertNotIn(fake_key, error['message'])
                conn.request.assert_called_once()
                self.assertEqual(conn.request.call_args.args[:2], ('POST', '/v1/images/generations'))
                conn.close.assert_called_once()
                self.request.assert_called_once()
                self.assertEqual(reply.read.call_count, int(status == 200))

    def test_request_timeout_is_uncertain_and_does_not_expose_details(self):
        self.request.side_effect = TimeoutError('private-network-error')
        result = image_gen.generate(self.args)
        error, = result['errors']
        self.assertEqual((error['stage'], result['paths']), ('request', []))
        self.assertIn('may have been charged', error['message'])
        self.assertIn('no retry', error['message'])
        self.assertNotIn('private-network-error', error['message'])
        self.request.assert_called_once()

    def test_invalid_image_response_is_not_a_save_or_download_error(self):
        invalid_size = png(0)[:16] + b'\0\0\0\0' + png(0)[20:]
        for payload, detail in (
            ({'data': []}, 'exactly one image'),
            ({'data': [{}]}, 'neither base64 data nor a download URL'),
            ({'data': [{'b64_json': '!BAD!private-image-data'}]}, 'decode the image'),
            (response(invalid_size), 'pixel dimensions'),
        ):
            with self.subTest(detail=detail):
                self.request.reset_mock()
                self.request.return_value = payload
                result = image_gen.generate(self.args)
                error, = result['errors']
                self.assertEqual((error['stage'], result['paths']), ('response', []))
                self.assertIn(detail, error['message'])
                self.assertIn('may have been charged', error['message'])
                self.assertNotIn('private-image-data', error['message'])
                self.assertEqual(list((self.work / 'outputs').iterdir()), [])
                self.request.assert_called_once()

    def test_save_failure_after_preflight_keeps_other_images_and_never_retries(self):
        link = image_gen.os.link
        self.request.return_value = response(png(42))
        saves = []

        def fail_one(src, dst):
            if Path(dst).suffix != '.tmp':
                saves.append(dst)
                if len(saves) == 1:
                    raise OSError('private-path-after-generation')
            return link(src, dst)

        with patch.object(image_gen.os, 'link', side_effect=fail_one):
            result = image_gen.generate(dict(self.args, count=10))
        error, = result['errors']
        self.assertEqual((error['index'], error['stage']), (1, 'save'))
        self.assertIn('Check the output directory and disk space', error['message'])
        self.assertIn('may have been charged', error['message'])
        self.assertNotIn('private-path-after-generation', error['message'])
        self.assertEqual((self.request.call_count, len(saves), result['count'], result['not_started']), (8, 8, 7, 2))
        self.assertCountEqual((self.work / 'outputs').iterdir(), map(Path, result['paths']))
        self.assertEqual([Path(p).read_bytes() for p in result['paths']], [png(42)] * 7)

    def test_reject_incompatible_parameters_before_network(self):
        for options in ({'background': 'transparent'}, {'model': image_gen.SEEDREAM, 'background': 'bad'},
                        {'model': image_gen.SEEDREAM, 'references': ['ref'] * 11},
                        {'size': '2K', 'references': ['ref']}):
            with self.assertRaises(image_gen.Problem):
                image_gen.generate(dict(self.args, **options))
        self.request.assert_not_called()

    def test_gpt_unverified_background_modes_never_start_a_request(self):
        for model in ('gpt-image-2.6-flare', 'gpt-image-2.6-sunburst'):
            for background, refs, message in (
                ('transparent', ['unused.png'], 'with reference images'),
                ('opaque', [], 'only --background transparent'),
                ('auto', [], 'only --background transparent'),
            ):
                with self.subTest(model=model, background=background, refs=refs):
                    with self.assertRaisesRegex(image_gen.Problem, message):
                        image_gen.generate(dict(self.args, model=model, background=background, references=refs))
        self.request.assert_not_called()
        self.assertFalse((self.work / 'outputs').exists())

    def test_seedream_only_account_passes_model_check(self):
        check = sys.modules['check_models']
        with patch.object(check, 'list_models', return_value=['unrelated', image_gen.SEEDREAM]):
            self.assertEqual(check.image_models('fake'), [image_gen.SEEDREAM])

    def test_invalid_counts_never_start_a_request(self):
        for value in (0, 11, True, 2.5, '2'):
            with self.subTest(count=value), self.assertRaises(image_gen.Problem):
                image_gen.generate(dict(self.args, count=value))
        self.request.assert_not_called()

    def test_ten_requests_reuse_ordered_references_read_once(self):
        names = ['z.png', 'a.png']
        for gray, name in enumerate(names):
            (self.work / name).write_bytes(png(gray))
        with patch.object(image_gen, 'read_reference', wraps=image_gen.read_reference) as read_ref:
            result = image_gen.generate(dict(self.args, count=10, references=names))
        self.assertEqual([call.args[0] for call in read_ref.call_args_list], [self.work / n for n in names])
        self.assertEqual(self.request.call_count, 10)
        route, body, media = self.request.call_args.args[1]
        self.assertEqual(route, '/v1/images/edits')
        self.assertTrue(media.startswith('multipart/form-data;'))
        self.assertIn(b'name="n"\r\n\r\n1\r\n', body)
        self.assertIn(self.args['prompt'].encode(), body)
        self.assertLess(body.index(png(0)), body.index(png(1)))
        for call in self.request.call_args_list:
            self.assertIs(call.args[1][1], body)
        self.assertEqual(result['count'], 10)
        self.assertEqual(len(set(result['paths'])), 10)
        self.assertEqual([Path(p).read_bytes() for p in result['paths']], [png(0)] * 10)

    def test_eight_in_flight_keep_successes_in_task_order_and_stop_on_failure(self):
        # Assign an ID at submission, not on worker arrival. Complete the first
        # eight Futures in reverse order, without sleeps or scheduler assumptions.
        worker = local()
        slots = iter(range(10))
        together = Barrier(8, timeout=5)
        gates = [Event() for _ in range(8)]
        gates[-1].set()

        class TaggedPool(ThreadPoolExecutor):
            def submit(self, fn, *args, **kwargs):
                slot = next(slots)

                def run():
                    worker.slot = slot
                    return fn(*args, **kwargs)

                future = super().submit(run)
                if 0 < slot < 8:
                    future.add_done_callback(lambda _: gates[slot - 1].set())
                return future

        def request(key, prepared):
            slot = worker.slot
            if slot < 8:
                together.wait()
                if not gates[slot].wait(timeout=5):
                    raise AssertionError('Eight requests did not complete in reverse order')
            if slot == 1:
                raise image_gen.Problem('Test failure on the second task.')
            return response(png(slot))

        self.request.side_effect = request
        argv = ['image_gen', 'generate', '--count', '10', '--model', 'test-model',
                '--prompt', 'tree', '--output-dir', str(self.work / 'outputs')]
        output = StringIO()
        with patch.object(image_gen, 'ThreadPoolExecutor', TaggedPool), patch.object(sys, 'argv', argv):
            with redirect_stdout(output), self.assertRaises(SystemExit) as exit_status:
                image_gen.main()
        self.assertNotEqual(exit_status.exception.code, 0)
        result = json.loads(output.getvalue())
        self.assertEqual(self.request.call_count, 8)
        self.assertEqual((result['requested'], result['count'], result['not_started']), (10, 7, 2))
        self.assertEqual(result['model'], 'test-model')
        self.assertEqual([error['index'] for error in result['errors']], [2])
        self.assertTrue(result['errors'][0]['message'])
        self.assertEqual([Path(p).read_bytes() for p in result['paths']], [png(i) for i in (0, 2, 3, 4, 5, 6, 7)])

    def test_byte_budget_is_shared_across_waves(self):
        data = png(0)
        with patch.object(image_gen, 'TOTAL_LIMIT', len(data) * 9):
            result = image_gen.generate(dict(self.args, count=10))
        self.assertEqual(self.request.call_count, 10)
        self.assertEqual((result['requested'], result['count'], result['not_started']), (10, 9, 0))
        self.assertEqual([(e['index'], e['stage']) for e in result['errors']], [(10, 'save')])
        saved = list((self.work / 'outputs').iterdir())
        self.assertCountEqual(saved, [Path(p) for p in result['paths']])
        self.assertEqual(sum(p.stat().st_size for p in saved), len(data) * 9)

    def test_exact_byte_limit_stops_before_submitting_the_next_batch(self):
        data = png(0)
        with patch.object(image_gen, 'TOTAL_LIMIT', len(data) * 8):
            result = image_gen.generate(dict(self.args, count=10))
        self.assertEqual((self.request.call_count, result['count'], result['not_started']), (8, 8, 2))
        error, = result['errors']
        self.assertEqual((error['index'], error['stage']), (9, 'preflight'))
        self.assertIn('No generation request was sent for this image', error['message'])
        self.assertNotIn('charged', error['message'])


if __name__ == '__main__':
    unittest.main()
