"""Targeted launch checks without opening or modifying the working library."""
import ctypes
import os
from pathlib import Path
import tempfile
import shutil
import json
import unittest
from unittest.mock import Mock, patch

from feinlist import runtime
from feinlist.api import LibraryAPI
from feinlist.covers import image_info


class PortableRuntimeTests(unittest.TestCase):
    def test_frozen_root_uses_executable_not_cwd_or_bundle(self):
        executable=Path(__file__).resolve().parents[1]/'.cache/Перенос с пробелами/FeinList.exe'
        with patch.object(runtime.sys,'frozen',True,create=True), patch.object(runtime.sys,'executable',str(executable)):
            self.assertEqual(runtime.application_root(),executable.parent)

    def test_source_root_stays_project_root(self):
        with patch.object(runtime.sys,'frozen',False,create=True):
            self.assertEqual(runtime.application_root(),Path(__file__).resolve().parents[1])

    def test_managed_directories_and_temporary_files_stay_beside_executable(self):
        base=Path(__file__).resolve().parents[1]/'.cache/tmp'
        base.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base) as folder, patch.dict(os.environ), patch.object(tempfile,'tempdir',tempfile.tempdir):
            root=Path(folder)
            runtime.prepare_directories(root)
            for relative in ('.data','logs','.cache/tmp','.cache/webview'):
                self.assertTrue((root/relative).is_dir())
            with tempfile.TemporaryFile() as stream:
                self.assertEqual(Path(tempfile.gettempdir()),root/'.cache/tmp')
            self.assertFalse((root/'_internal').exists())

    def test_missing_loader_is_handled_without_importing_webview(self):
        with patch.object(runtime.sys,'platform','win32'), patch.object(ctypes,'WinDLL',side_effect=OSError,create=True):
            self.assertIsNone(runtime.webview2_version('missing-loader.dll'))

    def test_absent_runtime_hresult_is_not_treated_as_success(self):
        library=Mock()
        library.GetAvailableCoreWebView2BrowserVersionString.return_value=-2147024894
        with patch.object(runtime.sys,'platform','win32'), patch.object(ctypes,'WinDLL',return_value=library,create=True):
            self.assertIsNone(runtime.webview2_version('test-loader.dll'))

    def test_native_missing_runtime_message_has_clear_application_title(self):
        native=Mock()
        with patch.object(runtime.sys,'platform','win32'), patch.object(ctypes,'windll',native,create=True):
            runtime.show_error('Microsoft Edge WebView2 Runtime is required.')
        native.user32.MessageBoxW.assert_called_once_with(None,'Microsoft Edge WebView2 Runtime is required.','FeinList',0x10)

    def test_local_library_posters_settings_and_backup_restore_survive_root_move(self):
        project=Path(__file__).resolve().parents[1]
        base=project/'.cache/tmp'
        base.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base) as folder:
            sandbox=Path(folder).resolve()
            app=sandbox/'First portable folder'
            shutil.copytree(project/'web',app/'web')
            api=LibraryAPI(app/'.data/library.sqlite3',app)
            def ok(value):
                self.assertTrue(value['ok'],value)
                return value['data']
            self.assertEqual(ok(api.get_library())['total'],0)
            self.assertFalse(ok(api.automatic_backup_status())['enabled'])
            self.assertFalse((app/'.data/api_keys.json').exists())
            movie=ok(api.add_item({'title':'Portable movie','category':'movie','release_year':2024,'description':'Movie description','status':'completed'}))
            game=ok(api.add_item({'title':'Portable game','category':'game','description':'Game description','status':'played'}))
            fixture=project/'tests/fixtures/sample.png'
            dimensions=image_info(fixture.read_bytes(),'.png')
            api._cover_manager.decoder=lambda _:dict(ok=True,**dimensions)
            api._file_picker=lambda:fixture
            for item in (movie,game):
                token=ok(api.choose_cover())['token']
                saved=ok(api.set_cover(item['id'],token))
                self.assertTrue((app/saved['custom_cover_path']).is_file())
                self.assertTrue(saved['custom_cover_path'].startswith('.data/'))
            ok(api.save_settings({'status_display':'hidden'}))
            export=app/'.data/exports/manual.zip'
            export.parent.mkdir()
            api._transfer_picker=lambda *args:export
            self.assertEqual(ok(api.export_library('zip'))['records'],2)
            external=sandbox/'Separate backup folder';external.mkdir()
            api._automatic_backups.configure(folder=external)
            self.assertFalse(api._automatic_backups.config()['enabled'])
            api._automatic_backups.configure({'enabled':True,'frequency':'daily'})
            self.assertTrue(api._automatic_backups.check())
            self.assertEqual(len(list(external.glob('*.zip'))),1)
            # Simulate a missed due date in this isolated state only.
            state=json.loads(api._automatic_backups.state_file.read_text(encoding='utf-8'))
            state['next_backup']='2000-01-01T00:00:00+00:00'
            api._automatic_backups.state_file.write_text(json.dumps(state),encoding='utf-8')
            ok(api.update_item(game['id'],{'description':'Updated game description'}))
            self.assertTrue(api._automatic_backups.check())
            self.assertEqual(len(list(external.glob('*.zip'))),2)
            self.assertFalse(api._automatic_backups.check())
            moved=sandbox/'Перенос с пробелами'/'FeinList'
            moved.parent.mkdir()
            self.assertTrue(app.resolve().is_relative_to(sandbox))
            self.assertTrue(moved.resolve().is_relative_to(sandbox))
            app.rename(moved)
            reopened=LibraryAPI(moved/'.data/library.sqlite3',moved)
            items=ok(reopened.get_library())['items']
            self.assertEqual({item['status'] for item in items},{'completed','played'})
            for item in items:self.assertTrue((moved/item['cover_path']).is_file())
            self.assertEqual(ok(reopened.get_settings())['preferences']['status_display'],'hidden')
            self.assertEqual(reopened._automatic_backups.folder(),external)
            self.assertTrue(reopened._automatic_backups.config()['enabled'])
            restore=sandbox/'Restored clean app'
            shutil.copytree(project/'web',restore/'web')
            restored=LibraryAPI(restore/'.data/library.sqlite3',restore)
            ok(restored.get_library())
            restored._cover_manager.decoder=api._cover_manager.decoder
            restored._transfer_picker=lambda *args:moved/'.data/exports/manual.zip'
            preview=ok(restored.prepare_library_import('zip'))
            self.assertEqual(ok(restored.confirm_library_import(preview['token'],preview['revision'],True))['added'],2)
            restored_items=ok(restored.get_library())['items']
            self.assertEqual({item['description'] for item in restored_items},{'Movie description','Game description'})
            for item in restored_items:self.assertTrue((restore/item['cover_path']).is_file())


if __name__=='__main__':unittest.main()
