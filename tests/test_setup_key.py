"""Offline coverage for the agent-operated credential setup wizard."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import setup_key


FAKE_KEY = 'offline-test-key'
MODELS = ['gpt-image-2.6-sunburst']


class KeyDialogTests(unittest.TestCase):
    def test_prompt_has_hidden_answer_and_captures_secret_output(self):
        result = subprocess.CompletedProcess([], 0, (FAKE_KEY + '\n').encode(), b'')
        with mock.patch.object(setup_key.sys, 'platform', 'darwin'), \
                mock.patch.object(setup_key.subprocess, 'run', return_value=result) as run:
            self.assertEqual(setup_key.read_key_dialog(), FAKE_KEY)
        (command,), kwargs = run.call_args
        self.assertEqual(command[:2], ['/usr/bin/osascript', '-e'])
        self.assertIn('with hidden answer', command[2])
        self.assertNotIn(FAKE_KEY, command[2])
        self.assertEqual(kwargs, {'capture_output': True, 'timeout': 185})

    def test_dialog_timeout_does_not_expose_partial_output(self):
        timeout = subprocess.TimeoutExpired('osascript', 185, output=FAKE_KEY.encode())
        with mock.patch.object(setup_key.sys, 'platform', 'darwin'), \
                mock.patch.object(setup_key.subprocess, 'run', side_effect=timeout):
            with self.assertRaisesRegex(RuntimeError, '已超时') as error:
                setup_key.read_key_dialog()
        self.assertNotIn(FAKE_KEY, str(error.exception))

    def test_dialog_cancellation_and_failure_do_not_print_raw_errors(self):
        for stderr, message in ((b'private value (-128)\n', '已取消'),
                                (b'private value\n', '无法打开')):
            with self.subTest(message=message), mock.patch.object(setup_key.sys, 'platform', 'darwin'), \
                    mock.patch.object(setup_key.subprocess, 'run',
                                      return_value=subprocess.CompletedProcess([], 1, b'', stderr)):
                with self.assertRaisesRegex(RuntimeError, message) as error:
                    setup_key.read_key_dialog()
                self.assertNotIn('private value', str(error.exception))

    def test_dialog_is_not_launched_on_other_platforms(self):
        with mock.patch.object(setup_key.sys, 'platform', 'linux'), \
                mock.patch.object(setup_key.subprocess, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, '仅支持.*macOS'):
                setup_key.read_key_dialog()
        run.assert_not_called()


@unittest.skipUnless(os.name == 'posix', 'credential storage uses POSIX file permissions')
class SetupKeyTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.home = Path(sandbox.name).resolve()
        self.path = self.home / '.config/extroco/image-gen.env'
        self.rc = self.home / '.zshrc'
        for patcher in (
            mock.patch.object(setup_key.Path, 'home', return_value=self.home),
            mock.patch.dict(os.environ, {}, clear=True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_dialog_validates_and_saves_without_exposing_candidate(self):
        out = io.StringIO()
        with mock.patch.object(setup_key, 'read_key_dialog', return_value=FAKE_KEY) as dialog, \
                mock.patch.object(setup_key.getpass, 'getpass') as terminal, \
                mock.patch.object(setup_key, 'image_models', return_value=MODELS) as models, \
                redirect_stdout(out):
            setup_key.setup('zsh', dialog=True)
        dialog.assert_called_once_with()
        terminal.assert_not_called()
        models.assert_called_once_with(FAKE_KEY)
        self.assertEqual(self.path.read_text(), 'export EXTROCO_API_KEY=' + FAKE_KEY + '\n')
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertIn('source "$HOME/.config/extroco/image-gen.env"', self.rc.read_text())
        self.assertNotIn(FAKE_KEY, self.rc.read_text() + out.getvalue())

    def test_failed_verification_changes_no_files(self):
        with mock.patch.object(setup_key, 'read_key_dialog', return_value=FAKE_KEY), \
                mock.patch.object(setup_key, 'image_models', side_effect=RuntimeError('鉴权失败')):
            with self.assertRaisesRegex(RuntimeError, '鉴权失败'):
                setup_key.setup('zsh', dialog=True)
        self.assertFalse(self.path.parent.exists())
        self.assertFalse(self.rc.exists())

    def test_cancel_keeps_old_key_and_does_not_verify(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text('export EXTROCO_API_KEY=old-offline-value\n')
        self.path.chmod(0o600)
        with mock.patch.object(setup_key, 'read_key_dialog', side_effect=RuntimeError('已取消')), \
                mock.patch.object(setup_key, 'image_models') as models:
            with self.assertRaisesRegex(RuntimeError, '已取消'):
                setup_key.setup('zsh', dialog=True)
        models.assert_not_called()
        self.assertEqual(self.path.read_text(), 'export EXTROCO_API_KEY=old-offline-value\n')
        self.assertFalse(self.rc.exists())

    def test_different_saved_or_current_key_requires_confirmed_replacement(self):
        for source in ('saved', 'current'):
            with self.subTest(source=source):
                self.path.parent.mkdir(parents=True, exist_ok=True)
                old = 'export EXTROCO_API_KEY=old-offline-value\n'
                if source == 'saved':
                    self.path.write_text(old)
                    self.path.chmod(0o600)
                else:
                    self.path.unlink()
                    self.rc.unlink()
                    os.environ['EXTROCO_API_KEY'] = 'old-offline-value'
                with mock.patch.object(setup_key, 'read_key_dialog', return_value=FAKE_KEY), \
                        mock.patch.object(setup_key, 'image_models', return_value=MODELS), \
                        redirect_stdout(io.StringIO()):
                    with self.assertRaisesRegex(SystemExit, '原配置未改'):
                        setup_key.setup('zsh', dialog=True)
                    if source == 'saved':
                        self.assertEqual(self.path.read_text(), old)
                    else:
                        self.assertFalse(self.path.exists())
                    self.assertFalse(self.rc.exists())
                    setup_key.setup('zsh', confirmed=True, dialog=True)
                self.assertEqual(self.path.read_text(), 'export EXTROCO_API_KEY=' + FAKE_KEY + '\n')

    def test_default_reuses_injected_process_key(self):
        os.environ['EXTROCO_API_KEY'] = FAKE_KEY
        with mock.patch.object(setup_key, 'read_key_dialog') as dialog, \
                mock.patch.object(setup_key.getpass, 'getpass') as terminal, \
                mock.patch.object(setup_key, 'image_models', return_value=MODELS) as models, \
                redirect_stdout(io.StringIO()):
            setup_key.setup('zsh')
        dialog.assert_not_called()
        terminal.assert_not_called()
        models.assert_called_once_with(FAKE_KEY)


if __name__ == '__main__':
    unittest.main()
