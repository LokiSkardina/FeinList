"""Check clean build setup without invoking pip or PyInstaller."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import build_portable


class BuildSetupTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'Windows portable build')
    def test_clean_build_creates_local_cache_directories_before_child_process(self):
        temporary = Path(__file__).resolve().parents[1] / '.cache/tmp'
        temporary.mkdir(parents=True, exist_ok=True)
        for install in (False, True):
            with self.subTest(install=install), tempfile.TemporaryDirectory(dir=temporary) as folder:
                root = Path(folder).resolve()
                calls = []

                def run(command, **kwargs):
                    calls.append(command)
                    for key in ('TEMP', 'TMP', 'PIP_CACHE_DIR', 'PYINSTALLER_CONFIG_DIR'):
                        directory = Path(kwargs['env'][key])
                        self.assertTrue(directory.is_relative_to(root))
                        self.assertTrue(directory.is_dir(), key + ' must exist before starting tools')
                    return SimpleNamespace(returncode=1 if 'PyInstaller' in command else 0)

                argv = ['build_portable.py'] + (['--install-dependencies'] if install else [])
                with patch.object(build_portable, 'ROOT', root), \
                     patch.object(build_portable.sys, 'executable', str(root / '.venv/Scripts/python.exe')), \
                     patch.object(build_portable.sys, 'argv', argv), \
                     patch.object(build_portable.importlib.metadata, 'version', return_value='6.22.3'), \
                     patch.object(build_portable.subprocess, 'run', side_effect=run):
                    with self.assertRaisesRegex(RuntimeError, 'PyInstaller failed'):
                        build_portable.main()
                self.assertEqual(len(calls), 2 if install else 1)


if __name__ == '__main__':
    unittest.main()
