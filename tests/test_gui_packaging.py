"""Headless checks for source and frozen GUI worker commands."""
import ast
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest


class Value:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


class PackagingTests(unittest.TestCase):
    def command(self, root, frozen):
        tree = ast.parse((Path(__file__).parents[1] / 'gui.py').read_text(encoding='utf-8'))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'AutoGCGui')
        method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == '_build_autoplay_command')
        namespace = {'ROOT': root, 'sys': SimpleNamespace(executable=sys.executable, frozen=frozen)}
        exec(compile(ast.Module(body=[method], type_ignores=[]), 'gui.py', 'exec'), namespace)
        controller = SimpleNamespace(
            seconds=Value('0'), upgrade_gems=Value('50'), mode=Value('replay'),
            tap_enabled=Value(False), captcha_enabled=Value(True), ads_enabled=Value(True),
            humanize_enabled=Value(True), upgrade=Value('Không nâng cấp'),
            adb_path=None, conf_path=None, _selected_key=lambda: 'Pie64',
        )
        return namespace['_build_autoplay_command'](controller)

    def test_source_uses_python_unbuffered(self):
        command = self.command(Path('.'), False)
        self.assertEqual(command[:3], [sys.executable, '-u', 'autoplay.py'])
        self.assertNotIn('--tap', command)

    def test_frozen_uses_sibling_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            worker = root / 'AutoGC-worker.exe'
            worker.touch()
            command = self.command(root, True)
            self.assertEqual(command[0], str(worker))
            self.assertNotIn('--tap', command)

    def test_missing_worker_reports_error(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError):
                self.command(Path(directory), True)


if __name__ == '__main__':
    unittest.main()
