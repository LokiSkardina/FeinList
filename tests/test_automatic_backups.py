"""Automatic backup lifecycle, failures and existing ZIP restore on isolated data."""
from datetime import datetime, timedelta, timezone
import base64
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

from feinlist.api import LibraryAPI
from feinlist import collection_data, game_sources
from feinlist.automatic_backups import AutomaticBackups, InterruptedBackup, next_date
from feinlist.configuration import Configuration
from feinlist.storage import ValidationError
from feinlist.covers import image_info
from tests.test_covers import png

ROOT=Path(__file__).resolve().parents[1]


class AutomaticBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/'.cache/tmp');self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        self.api=LibraryAPI(self.folder/'data/library.sqlite3',ROOT)
        self.movie=self.ok(self.api.add_item({'title':'Film — Тест','category':'movie','status':'completed','description':'My notes','genres':['Drama']}))
        self.game=self.ok(self.api.add_item({'title':'Portal 2','category':'game','source_provider':'steam','source_id':'620'}))
        self.now=datetime(2026,1,31,12,tzinfo=timezone.utc)
        self.backups=AutomaticBackups(self.api._transfer,lambda:self.now)
        self.destination=self.folder/'другой диск с пробелами';self.destination.mkdir()
        self.backups.configure(folder=self.destination)
        self.api._cover_manager.decoder=lambda url:dict(ok=True,**image_info(base64.b64decode(url.split(',')[1]),'.png'))

    def ok(self,value):
        self.assertTrue(value['ok'],value);return value['data']

    def enable(self,frequency='daily'):
        self.backups.configure({'enabled':True,'frequency':frequency})

    def run_backup(self,force=False):
        result=self.backups.check(force)
        self.assertTrue(result,self.backups.status())
        return list(self.destination.glob('*.zip'))[-1]

    def test_first_enable_and_existing_restore_with_all_poster_variants(self):
        refs={}
        for i,kind in enumerate(('official','generated','custom')):
            refs[kind]=self.api._cover_manager.store_variant(png(i+2,i+3),'.png',kind,'game')
            self.api._posters.save(self.game['id'],kind,refs[kind])
        self.ok(self.api.select_cover_type(self.game['id'],'generated'))
        with self.api._store._connection(write=True) as connection:
            collection_data.attach(connection,self.game['id'],{'locations':['Steam','GOG'],'identifiers':[{'provider':'rawg','source_id':'4200'}]})
        self.api.save_api_key('omdb','test-secret-excluded')
        self.enable();archive=self.run_backup()
        status=self.backups.status();self.assertEqual(status['status'],'up_to_date')
        self.assertEqual(status['last_success'],self.now.isoformat())
        with zipfile.ZipFile(archive) as stream:
            self.assertIsNone(stream.testzip())
            self.assertNotIn('test-secret-excluded',stream.read('library.json').decode())
            self.assertTrue(all(name=='library.json' or name.startswith('covers/') for name in stream.namelist()))
        restored=LibraryAPI(self.folder/'restored/library.sqlite3',ROOT)
        self.ok(restored.get_library());restored._cover_manager.decoder=self.api._cover_manager.decoder
        preview=restored._transfer.prepare(archive,'zip')
        result=restored._transfer.commit(preview['token'],preview['revision'],True)
        self.assertEqual(result['added'],2)
        preview=restored._transfer.prepare(archive,'zip')
        self.assertEqual(preview['counts']['duplicates'],2)
        with self.assertRaises(ValidationError):restored._transfer.commit(preview['token'],preview['revision'],True)
        items=self.ok(restored.get_library())['items'];self.assertEqual(len(items),2)
        game=next(item for item in items if item['category']=='game')
        self.assertEqual(game['active_cover_type'],'generated')
        for kind in refs:self.assertTrue((ROOT/game[kind+'_cover_path']).is_file())
        links=self.ok(restored.item_collection(game['id']))
        self.assertEqual(set(links['locations']),{'Steam','GOG'})
        self.assertIn({'provider':'rawg','source_id':'4200'},links['identifiers'])
        self.assertEqual(next(item for item in items if item['category']=='movie')['description'],'My notes')

    def test_schedule_daily_weekly_monthly_and_skipped_time(self):
        for frequency,expected in (('daily',datetime(2026,2,1,12,tzinfo=timezone.utc)),('weekly',datetime(2026,2,7,12,tzinfo=timezone.utc)),('monthly',datetime(2026,2,28,12,tzinfo=timezone.utc))):
            self.assertEqual(next_date(self.now,frequency),expected)
        self.enable();self.run_backup();self.now+=timedelta(days=8)
        self.ok(self.api.set_status(self.movie['id'],'paused'))
        reopened=AutomaticBackups(self.api._transfer,lambda:self.now)
        self.assertTrue(reopened.check(),reopened.status())
        self.assertEqual(len(list(self.destination.glob('*.zip'))),2)
        self.assertFalse(reopened.check())

    def test_each_frequency_waits_until_due_and_does_not_backup_unchanged_settings(self):
        for frequency in ('daily','weekly','monthly'):
            with self.subTest(frequency=frequency):
                self.enable(frequency);self.run_backup(True)
                due=next_date(self.now,frequency)
                self.assertEqual(self.backups.status()['next_backup'],due.isoformat())
                self.ok(self.api.set_status(self.movie['id'],'paused' if self.api._store.get_item(self.movie['id'])['status']=='completed' else 'completed'))
                self.now=due-timedelta(seconds=1);self.assertFalse(self.backups.check())
                self.now=due;self.run_backup()
                signature=self.backups._input()[3]
                self.ok(self.api.get_settings());self.assertEqual(signature,self.backups._input()[3])

    def test_poster_choice_addition_and_reference_removal_change_the_snapshot(self):
        official=self.api._cover_manager.store_variant(png(),'.png','official','game')
        self.api._posters.save(self.game['id'],'official',official)
        self.enable();self.run_backup();before=self.backups._input()[3]
        custom=self.api._cover_manager.store_variant(png(3,4),'.png','custom','game')
        self.api._posters.save(self.game['id'],'custom',custom,choose=True)
        self.assertNotEqual(before,self.backups._input()[3]);self.run_backup(True)
        before=self.backups._input()[3];self.ok(self.api.select_cover_type(self.game['id'],'official'))
        self.assertNotEqual(before,self.backups._input()[3]);self.run_backup(True)
        before=self.backups._input()[3];self.ok(self.api.remove_custom_cover(self.game['id']))
        self.assertNotEqual(before,self.backups._input()[3]);self.run_backup(True)

    def test_unchanged_library_skips_copy_and_keeps_last_success(self):
        self.enable();self.run_backup();last=self.backups.status()['last_success']
        self.now+=timedelta(days=1)
        with patch.object(self.backups,'_create',side_effect=AssertionError('Unnecessary image hashing/archive')):
            self.assertFalse(self.backups.check())
        self.assertEqual(self.backups.status()['last_success'],last)
        self.assertGreater(datetime.fromisoformat(self.backups.status()['next_backup']),self.now)
        self.assertEqual(len(list(self.destination.glob('*.zip'))),1)

    def test_changes_and_manual_backup_ignore_the_schedule(self):
        self.enable();self.run_backup()
        self.ok(self.api.set_status(self.movie['id'],'paused'))
        self.assertFalse(self.backups.check())
        self.now+=timedelta(days=1);self.run_backup()
        self.ok(self.api.update_item(self.movie['id'],{'description':'New notes'}))
        self.run_backup(True)
        self.assertEqual(len(list(self.destination.glob('*.zip'))),3)

    def test_missing_latest_archive_is_recreated_even_without_library_changes(self):
        self.enable();archive=self.run_backup()
        previous=archive.read_bytes();signature=self.backups._input()[3]
        moved=self.destination/'manually-moved.zip'
        archive.rename(moved)  # This test's isolated backup, never working copies.
        self.assertEqual(self.backups.status()['status'],'due')
        self.assertTrue(self.backups.check(),self.backups.status())
        state=Configuration.read(self.backups.state_file)
        replacement=self.destination/state['managed'][-1]['name']
        self.assertTrue(replacement.is_file())
        self.assertEqual(self.backups._input()[3],signature)
        self.assertEqual(moved.read_bytes(),previous)
        self.assertEqual(self.backups.status()['status'],'up_to_date')
        replacement.unlink()
        self.now+=timedelta(days=2)
        reopened=AutomaticBackups(self.api._transfer,lambda:self.now)
        self.assertTrue(reopened.check(),reopened.status())
        self.assertEqual(reopened.status()['status'],'up_to_date')

    def test_older_archive_does_not_substitute_for_a_missing_latest_snapshot(self):
        self.enable();self.run_backup()
        self.ok(self.api.set_status(self.movie['id'],'paused'))
        self.run_backup(True)
        state=Configuration.read(self.backups.state_file)
        (self.destination/state['managed'][-1]['name']).unlink()
        self.assertTrue(self.backups.check(),self.backups.status())
        state=Configuration.read(self.backups.state_file)
        with zipfile.ZipFile(self.destination/state['managed'][-1]['name']) as archive:
            items=json.loads(archive.read('library.json'))['items']
        self.assertEqual(next(item for item in items if item['category']=='movie')['status'],'paused')

    def test_image_changes_and_missing_unused_poster_are_not_ignored(self):
        path=self.api._cover_manager.store_variant(png(),'.png','official','movie')
        self.api._posters.save(self.movie['id'],'official',path)
        self.enable();self.run_backup()
        before=self.backups._input()[3]
        (ROOT/path).write_bytes(png(3,4))
        self.assertNotEqual(before,self.backups._input()[3])
        self.now+=timedelta(days=1);self.run_backup()
        generated=self.api._cover_manager.store_variant(png(),'.png','generated','movie')
        self.api._posters.save(self.movie['id'],'generated',generated)
        (ROOT/generated).unlink()
        self.now+=timedelta(days=1)
        self.assertFalse(self.backups.check())
        self.assertEqual(self.backups.status()['status'],'failed')
        self.assertEqual(len(list(self.destination.glob('*.zip'))),2)

    def test_failed_write_or_disk_full_preserves_success_and_pending_changes(self):
        self.enable();archive=self.run_backup();previous=archive.read_bytes();last=self.backups.status()['last_success']
        self.ok(self.api.set_status(self.movie['id'],'paused'));self.now+=timedelta(days=1)
        with patch('feinlist.automatic_backups.shutil.disk_usage',return_value=shutil._ntuple_diskusage(100,99,1)):
            self.assertFalse(self.backups.check())
        self.assertEqual(archive.read_bytes(),previous);self.assertEqual(self.backups.status()['last_success'],last)
        self.run_backup(True)
        self.assertEqual(len(list(self.destination.glob('*.zip'))),2)

    def test_missing_destination_can_be_recovered_without_clearing_library(self):
        self.enable();self.destination.rmdir()
        self.assertFalse(self.backups.check());self.assertEqual(self.backups.status()['status'],'failed')
        self.assertEqual(self.ok(self.api.get_library())['total'],2)
        self.destination.mkdir();self.run_backup(True)

    def test_interrupted_copy_does_not_publish_or_prune(self):
        self.enable();archive=self.run_backup();before=archive.read_bytes()
        self.ok(self.api.set_status(self.movie['id'],'paused'))
        original=self.backups._verify
        def interrupt(*args):
            original(*args)
            self.backups.close()
        with patch.object(self.backups,'_verify',side_effect=interrupt):self.assertFalse(self.backups.check(True))
        self.assertEqual(archive.read_bytes(),before)
        self.assertEqual(len(list(self.destination.glob('*.zip'))),1)
        self.assertEqual(list(self.destination.glob('.*.tmp')),[])

    def test_only_seven_owned_archives_are_kept_and_old_folder_is_untouched(self):
        self.enable()
        manual=self.destination/'manual.zip';manual.write_bytes(b'user archive')
        other=self.destination/'FeinList-Backup-someone-else.zip';other.write_bytes(b'unmanaged')
        for _ in range(9):self.run_backup(True);self.now+=timedelta(seconds=1)
        state=Configuration.read(self.backups.state_file)
        self.assertEqual(len(state['managed']),7)
        self.assertEqual(len(list(self.destination.glob('*.zip'))),9)
        self.assertEqual(manual.read_bytes(),b'user archive');self.assertEqual(other.read_bytes(),b'unmanaged')
        old=set(self.destination.iterdir());new=self.folder/'alternative';new.mkdir()
        self.backups.configure(folder=new);self.assertTrue(self.backups.check())
        self.assertEqual(set(self.destination.iterdir()),old);self.assertEqual(len(list(new.glob('*.zip'))),1)

    def test_replaced_managed_archive_is_never_deleted(self):
        self.enable();self.run_backup()
        first=Configuration.read(self.backups.state_file)['managed'][0]['name']
        (self.destination/first).write_bytes(b'manually replaced')
        for _ in range(7):self.run_backup(True)
        self.assertEqual((self.destination/first).read_bytes(),b'manually replaced')

    def test_changed_database_or_image_during_backup_is_not_success(self):
        self.enable();original=self.backups._verify
        def mutate(*args):
            original(*args)
            self.ok(self.api.set_status(self.movie['id'],'paused'))
        with patch.object(self.backups,'_verify',side_effect=mutate):self.assertFalse(self.backups.check())
        self.assertEqual(list(self.destination.glob('*.zip')),[])
        self.assertIsNone(self.backups.status()['last_success'])
        self.run_backup(True)

    def test_image_changed_while_archive_is_being_verified_is_not_published(self):
        image=self.api._cover_manager.store_variant(png(),'.png','official','movie')
        self.api._posters.save(self.movie['id'],'official',image)
        self.enable();original=self.backups._verify
        def mutate(*args):
            original(*args);(ROOT/image).write_bytes(png(3,4))
        with patch.object(self.backups,'_verify',side_effect=mutate):self.assertFalse(self.backups.check())
        self.assertEqual(list(self.destination.glob('*.zip')),[])

    def test_state_write_failure_does_not_mark_changes_as_backed_up(self):
        self.enable();self.run_backup();previous=Configuration.read(self.backups.state_file)
        self.ok(self.api.set_status(self.movie['id'],'paused'))
        original=Configuration.write;failed=[]
        def save(path,value):
            if path==self.backups.state_file and value.get('fingerprint')!=previous['fingerprint'] and not failed:
                failed.append(True);raise OSError('fixture state write failure')
            return original(path,value)
        with patch.object(Configuration,'write',side_effect=save):self.assertFalse(self.backups.check(True))
        self.assertEqual(Configuration.read(self.backups.state_file)['fingerprint'],previous['fingerprint'])
        self.run_backup(True)

    def test_disabling_from_another_instance_interrupts_the_current_copy(self):
        self.enable();original=self.backups._verify
        def disable(*args):
            original(*args)
            AutomaticBackups(self.api._transfer).configure({'enabled':False})
        with patch.object(self.backups,'_verify',side_effect=disable):self.assertFalse(self.backups.check())
        self.assertEqual(list(self.destination.glob('*.zip')),[])

    def test_same_library_has_only_one_worker_and_settings_do_not_block_it(self):
        self.enable();entered=threading.Event();release=threading.Event();original=self.backups._create
        def slow(*args):
            entered.set();release.wait(5);return original(*args)
        with patch.object(self.backups,'_create',side_effect=slow):
            worker=threading.Thread(target=self.backups.check);worker.start()
            try:
                self.assertTrue(entered.wait(3));self.assertEqual(self.backups.status()['status'],'in_progress')
                self.assertFalse(self.backups.check(True))
                second=AutomaticBackups(self.api._transfer,lambda:self.now)
                self.assertFalse(second.check(True))
                self.ok(self.api.set_status(self.movie['id'],'paused'))
            finally:release.set();worker.join(5)
        self.assertFalse(worker.is_alive())

    def test_relative_paths_are_portable_and_image_directories_are_rejected(self):
        config=self.backups.config()
        self.assertEqual(config['folder']['kind'],'relative')
        moved=AutomaticBackups(self.api._transfer)
        moved.root=self.folder/'moved app'
        self.assertEqual(moved.folder(),moved.root/config['folder']['path'])
        for folder in (self.api._cover_manager.directory,self.api._cover_manager.posters,ROOT/'web'):
            with self.assertRaises(ValidationError):self.backups.configure(folder=folder)

    def test_actual_write_failure_and_corrupt_archive_leave_no_finished_zip(self):
        self.enable()
        with patch('feinlist.automatic_backups.MAX_ARCHIVE',100):
            self.assertFalse(self.backups.check())
        self.assertEqual(list(self.destination.iterdir()),[])
        with patch.object(self.backups,'_verify',side_effect=zipfile.BadZipFile('fixture')):
            self.assertFalse(self.backups.check(True))
        self.assertEqual(list(self.destination.iterdir()),[])
        self.run_backup(True)
        with patch('feinlist.automatic_backups.os.rename',side_effect=OSError('fixture write failure')):
            self.assertFalse(self.backups.check(True))
        self.assertEqual(len(list(self.destination.glob('*.zip'))),1)
        self.assertEqual(list(self.destination.glob('.*.tmp')),[])


if __name__=='__main__':unittest.main()
