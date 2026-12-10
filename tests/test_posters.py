from contextlib import closing
import base64
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from feinlist.api import LibraryAPI
from feinlist.storage import initialize_library, connect
from tests.test_covers import png

ROOT=Path(__file__).resolve().parents[1]
TMP=ROOT/'.cache/tmp'
TMP.mkdir(parents=True,exist_ok=True)


class PosterTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=TMP);self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name);self.api=self.api_at(self.folder/'data')
        self.item=self.ok(self.api.add_item({'title':'Portal 2','category':'game','release_year':2011,'source_provider':'steam','source_id':'620'}))

    def api_at(self,folder):
        from feinlist.covers import image_info
        api=LibraryAPI(folder/'library.sqlite3',ROOT)
        api._cover_manager.decoder=lambda url:{'ok':True,**image_info(base64.b64decode(url.split(',')[1]),'.png')}
        return api

    def ok(self,value):
        self.assertTrue(value['ok'],value)
        return value['data']

    def cover(self,kind,item=None,size=2):
        item=item or self.item
        path=self.api._cover_manager.store_variant(png(size,size+1),'.png',kind,item['category'])
        self.api._posters.save(item['id'],kind,path,choose=kind=='custom')
        return path

    def pack(self,manifest=True,items=None,folder=None):
        folder=folder or self.folder/'pack';folder.mkdir(parents=True,exist_ok=True)
        (folder/'game_steam_620.png').write_bytes(png())
        if manifest:(folder/'manifest.json').write_text(json.dumps({'version':1,'items':items or [{'file':'game_steam_620.png','category':'game','steam_appid':620}]}),encoding='utf-8')
        self.api._poster_picker=lambda:folder
        return folder

    def import_pack(self,rescan=False):
        preview=self.ok(self.api.prepare_poster_pack(rescan))
        return preview,self.ok(self.api.import_poster_pack(preview['token'],True))

    def get(self,item=None):return self.ok(self.api.get_item((item or self.item)['id']))

    def test_official_generated_coexist(self):
        official=self.cover('official');self.pack();preview,result=self.import_pack()
        self.assertEqual(result['imported'],1);saved=self.get()
        self.assertEqual(saved['official_cover_path'],official);self.assertTrue(saved['generated_cover_path'])
        self.assertEqual(saved['display_cover_type'],'official')

    def test_custom_survives_catalog_write_and_generated_import(self):
        custom=self.cover('custom');official=self.api._cover_manager.store_catalog(png(3,4),'.png','game')
        self.ok(self.api.update_item(self.item['id'],{'cover_path':official,'cover_mode':'auto'}))
        self.pack();self.import_pack();saved=self.get()
        self.assertEqual(saved['custom_cover_path'],custom);self.assertEqual(saved['official_cover_path'],official)
        self.assertEqual(saved['cover_path'],custom);self.assertEqual(saved['active_cover_type'],'custom')

    def test_switch_all_types_and_restart(self):
        paths={kind:self.cover(kind,size=i+2) for i,kind in enumerate(('official','generated','custom'))}
        for kind in paths:
            saved=self.ok(self.api.select_cover_type(self.item['id'],kind));self.assertEqual(saved['cover_path'],paths[kind])
        restarted=self.api_at(self.folder/'data');saved=self.ok(restarted.get_item(self.item['id']))
        self.assertEqual(saved['active_cover_type'],'custom');self.assertTrue(saved['cover_choice_explicit'])
        for k,path in paths.items():self.assertEqual(saved[k+'_cover_path'],path)

    def test_missing_active_falls_back_and_recovers_without_changing_choice(self):
        paths={k:self.cover(k,size=i+2) for i,k in enumerate(('official','generated','custom'))}
        self.ok(self.api.select_cover_type(self.item['id'],'generated'));file=ROOT/paths['generated'];data=file.read_bytes();file.unlink()
        self.assertEqual(self.get()['display_cover_type'],'custom');self.assertEqual(self.get()['active_cover_type'],'generated')
        (ROOT/paths['custom']).unlink();self.assertEqual(self.get()['display_cover_type'],'official')
        (ROOT/paths['official']).unlink();self.assertFalse(self.get()['has_cover'])
        file.write_bytes(data);self.assertEqual(self.get()['display_cover_type'],'generated')

    def test_collection_actions_work_with_a_missing_poster_and_keep_its_reference(self):
        for category in ('game','movie'):
            for fallback in (True,False):
                with self.subTest(category=category,fallback=fallback):
                    item=self.ok(self.api.add_item({'title':f'Missing poster {category} {fallback}','category':category}))
                    generated=self.cover('generated',item)
                    official=self.cover('official',item) if fallback else None
                    self.ok(self.api.select_cover_type(item['id'],'generated'))
                    (ROOT/generated).unlink()
                    def listing(summary=True):
                        return next(row for row in self.ok(self.api.get_library({'summary':summary}))['items'] if row['id']==item['id'])
                    def selection():
                        current=listing()
                        return [{key:current[key] for key in ('id','updated_at','cover_path','cover_mode')}]
                    for current in (self.get(item),listing(False),listing()):
                        self.assertEqual(current['cover_path'],generated)
                        self.assertEqual(current['has_cover'],fallback)
                        self.assertEqual(current['cover_url'],self.api._image_url(official))
                    self.ok(self.api.change_collection(selection(),{'status':'completed'}))
                    if category=='movie':
                        self.ok(self.api.change_collection(selection(),{'category':'series'}))
                        self.assertEqual(self.get(item)['category'],'series')
                    self.assertEqual(self.get(item)['status'],'completed')
                    self.assertEqual(self.get(item)['active_cover_type'],'generated')
                    self.assertEqual(self.api._store.get_item(item['id'])['cover_path'],generated)
                    self.assertEqual(self.ok(self.api.delete_collection(selection(),True))['deleted'],1)
                    if official:self.assertTrue((ROOT/official).is_file())

    def test_missing_poster_does_not_bypass_the_stale_collection_guard(self):
        generated=self.cover('generated');self.ok(self.api.select_cover_type(self.item['id'],'generated'))
        (ROOT/generated).unlink()
        current=self.ok(self.api.get_library({'summary':True}))['items'][0]
        selection=[{key:current[key] for key in ('id','updated_at','cover_path','cover_mode')}]
        with self.api._store._connection(write=True) as connection:
            connection.execute("UPDATE library_items SET cover_path='another-missing.png' WHERE id=?",(self.item['id'],))
        self.assertFalse(self.api.change_collection(selection,{'status':'completed'})['ok'])
        self.assertFalse(self.api.delete_collection(selection,True)['ok'])
        saved=self.api._store.get_item(self.item['id'])
        self.assertIsNone(saved['status']);self.assertEqual(saved['cover_path'],'another-missing.png')

    def test_explicit_placeholder_and_remove_custom_keep_other_variants(self):
        self.cover('official');custom=self.cover('custom');self.ok(self.api.select_cover_type(self.item['id'],'none'))
        self.assertFalse(self.get()['has_cover']);self.assertTrue((ROOT/custom).is_file())
        self.ok(self.api.select_cover_type(self.item['id'],'custom'));self.ok(self.api.remove_custom_cover(self.item['id']))
        self.assertEqual(self.get()['display_cover_type'],'official');self.assertIsNone(self.get()['custom_cover_path'])
        self.assertTrue((ROOT/custom).is_file())

    def test_preference_affects_auto_but_not_manual_choice(self):
        self.cover('official');self.cover('generated');self.ok(self.api.save_settings({'cover_preference':'generated'}))
        self.assertEqual(self.get()['display_cover_type'],'generated')
        self.ok(self.api.select_cover_type(self.item['id'],'official'));self.ok(self.api.save_settings({'cover_preference':'official'}));self.ok(self.api.save_settings({'cover_preference':'generated'}))
        self.assertEqual(self.get()['display_cover_type'],'official')
        self.assertFalse(self.api.save_settings({'cover_preference':'custom'})['ok'])

    def test_rescan_manually_copied_and_repeat_is_idempotent(self):
        folder=self.api._posters.directory/'generated/games';self.pack(False,folder=folder)
        preview,result=self.import_pack(True);self.assertEqual(result['imported'],1)
        before=self.get()['generated_cover_path'];_,again=self.import_pack(True)
        self.assertEqual(again['imported'],0);self.assertEqual(self.get()['generated_cover_path'],before)

    def test_manifest_primary_over_filename_and_internal_id(self):
        folder=self.pack(items=[{'file':'game_steam_620.png','category':'game','item_id':self.item['id'],'title':'Portal 2','year':2011}])
        preview,result=self.import_pack();self.assertEqual(result['imported'],1)
        self.assertEqual(preview['matched'],1)

    def test_no_manifest_exact_original_title_year_category(self):
        item=self.ok(self.api.add_item({'title':'A local name','original_title':'The Exact Film','category':'movie','release_year':2003}))
        folder=self.folder/'titles';folder.mkdir();(folder/'movie_The Exact Film (2003).png').write_bytes(png())
        self.api._poster_picker=lambda:folder
        _,result=self.import_pack();self.assertEqual(result['imported'],1);self.assertTrue(self.get(item)['generated_cover_path'])

    def test_mixed_pack_and_conflicting_ids_are_safe(self):
        movie=self.ok(self.api.add_item({'title':'A film','category':'movie','source_provider':'omdb','source_id':'tt1234567'}))
        folder=self.pack();(folder/'film.png').write_bytes(png())
        (folder/'manifest.json').write_text(json.dumps({'version':1,'items':[{'file':'game_steam_620.png','steam_appid':620,'category':'game'},{'file':'film.png','imdb_id':'tt1234567','category':'movie'}]}),encoding='utf-8')
        _,result=self.import_pack();self.assertEqual(result['imported'],2)
        self.assertIn('/games/',self.get()['generated_cover_path']);self.assertIn('/screen/',self.get(movie)['generated_cover_path'])
        (folder/'manifest.json').write_text(json.dumps({'version':1,'items':[{'file':'film.png','item_id':self.item['id'],'imdb_id':'tt1234567'}]}),encoding='utf-8')
        preview=self.ok(self.api.prepare_poster_pack());self.assertEqual(preview['matched'],0)

    def test_ambiguous_titles_and_multiple_posters_do_not_pick_arbitrarily(self):
        self.ok(self.api.add_item({'title':'Duplicate','category':'movie','release_year':2001}))
        self.ok(self.api.add_item({'title':'Duplicate','category':'series','release_year':2001}))
        folder=self.folder/'ambiguous';folder.mkdir();(folder/'Duplicate (2001).png').write_bytes(png())
        self.api._poster_picker=lambda:folder;self.assertEqual(self.ok(self.api.prepare_poster_pack())['matched'],0)
        folder=self.pack();(folder/'another.png').write_bytes(png(3,4))
        (folder/'manifest.json').write_text(json.dumps({'version':1,'items':[{'file':f,'steam_appid':620} for f in ('game_steam_620.png','another.png')]}),encoding='utf-8')
        self.assertEqual(self.ok(self.api.prepare_poster_pack())['matched'],0)

    def test_preview_no_writes_confirmation_and_file_change_guard(self):
        folder=self.pack();before=self.get();preview=self.ok(self.api.prepare_poster_pack())
        self.assertEqual(self.get(),before);self.assertFalse(self.api.import_poster_pack(preview['token'],False)['ok'])
        (folder/'game_steam_620.png').write_bytes(png(4,5));result=self.ok(self.api.import_poster_pack(preview['token'],True))
        self.assertEqual(result['imported'],0);self.assertEqual(result['failed'],1);self.assertEqual(self.get(),before)

    def test_deleted_work_after_preview_does_not_interrupt_the_pack(self):
        deleted=self.ok(self.api.add_item({'title':'Portal','category':'game','source_provider':'steam','source_id':'400'}))
        last=self.ok(self.api.add_item({'title':'Team Fortress 2','category':'game','source_provider':'steam','source_id':'440'}))
        entries=[{'file':f'game_steam_{appid}.png','steam_appid':appid} for appid in (620,400,440)]
        folder=self.pack(items=entries)
        for entry in entries[1:]:(folder/entry['file']).write_bytes(png())
        preview=self.ok(self.api.prepare_poster_pack());self.assertEqual(preview['matched'],3)
        self.ok(self.api.delete_item(deleted['id'],True))
        result=self.ok(self.api.import_poster_pack(preview['token'],True))
        self.assertEqual(result,{'imported':2,'skipped':1,'failed':1})
        self.assertTrue(self.get()['generated_cover_path']);self.assertTrue(self.get(last)['generated_cover_path'])
        self.assertIsNone(self.api._poster_packs._session)

    def test_pack_source_id_order_does_not_change_a_known_match(self):
        for ids in ({'rawg':'4200','steam':'620'},{'steam':'620','rawg':'4200'}):
            with self.subTest(ids=ids):
                self.pack(items=[{'file':'game_steam_620.png','source_ids':ids}])
                preview=self.ok(self.api.prepare_poster_pack());self.assertEqual(preview['matched'],1)
                self.assertEqual(preview['rows'][0]['item_id'],self.item['id'])
        result=self.ok(self.api.import_poster_pack(preview['token'],True))
        self.assertEqual(result['imported'],1)

    def test_pack_source_ids_still_reject_conflicts_and_unknown_ids(self):
        self.ok(self.api.add_item({'title':'Another game','category':'game','source_provider':'rawg','source_id':'4200'}))
        for ids in ({'rawg':'4200','steam':'620'},{'steam':'620','rawg':'4200'},{'steam':'999999','rawg':'999999'}):
            with self.subTest(ids=ids):
                self.pack(items=[{'file':'game_steam_620.png','title':'Portal 2','source_ids':ids}])
                self.assertEqual(self.ok(self.api.prepare_poster_pack())['matched'],0)

    def test_pack_traversal_and_corrupt_image_rejected(self):
        self.pack(items=[{'file':'../outside.png','steam_appid':620}]);self.assertFalse(self.api.prepare_poster_pack()['ok'])
        folder=self.pack();(folder/'game_steam_620.png').write_bytes(b'broken')
        self.assertEqual(self.ok(self.api.prepare_poster_pack())['matched'],0)

    def test_existing_generated_is_not_overwritten(self):
        old=self.cover('generated',size=5);self.pack();_,result=self.import_pack()
        self.assertEqual(result['imported'],0);self.assertEqual(self.get()['generated_cover_path'],old)

    def test_saved_transfer_uuid_and_invalid_manifest_identifiers(self):
        manifest,_,_=self.api._transfer.snapshot(False)
        uuid=manifest['items'][0]['export_id']
        folder=self.pack(items=[{'file':'game_steam_620.png','work_uuid':uuid}])
        self.assertEqual(self.ok(self.api.prepare_poster_pack())['matched'],1)
        for meta in ({'work_uuid':['bad']},{'source_ids':123},{'source_ids':{'steam':'400'},'steam_appid':620}):
            (folder/'manifest.json').write_text(json.dumps({'version':1,'items':[{'file':'game_steam_620.png',**meta}]}),encoding='utf-8')
            preview=self.ok(self.api.prepare_poster_pack());self.assertEqual(preview['matched'],0)

    def test_preference_noop_keeps_item_revision(self):
        self.cover('official');before=self.get()['updated_at']
        self.ok(self.api.save_settings({'cover_preference':'official'}))
        self.assertEqual(self.get()['updated_at'],before)

    def test_library_variant_reads_are_batched(self):
        from unittest.mock import patch
        for i in range(5):self.ok(self.api.add_item({'category':'movie','title':'Batch '+str(i)}))
        with patch.object(self.api._posters,'states',wraps=self.api._posters.states) as read:
            result=self.ok(self.api.get_library({'summary':True}))
            self.assertEqual(len(result['items']),6);self.assertEqual(read.call_count,1)
            self.assertNotIn('cover_variants',result['items'][0])
        self.assertIn('cover_variants',self.get())

    def test_zip_all_variants_and_choice_restore_without_duplicate_explosion(self):
        for i,k in enumerate(('official','generated','custom')):self.cover(k,size=i+2)
        self.ok(self.api.select_cover_type(self.item['id'],'generated'))
        target=self.folder/'all.zip';export=self.api._transfer.export(target,'zip');self.assertEqual(export['images'],3)
        restored=self.api_at(self.folder/'restored');self.ok(restored.get_library())
        preview=restored._transfer.prepare(target,'zip');result=restored._transfer.commit(preview['token'],preview['revision'],True)
        self.assertEqual(result['without_images'],0)
        item=self.ok(restored.get_item(result['item_ids'][0]));self.assertEqual(item['active_cover_type'],'generated');self.assertTrue(item['cover_choice_explicit'])
        for k in ('official','generated','custom'):
            self.assertTrue((ROOT/item[k+'_cover_path']).is_file());self.assertIn('/'+k+'/',item[k+'_cover_path'])
        preview=restored._transfer.prepare(target,'zip');self.assertEqual(preview['counts']['duplicates'],1)

    def test_restore_preserves_automatic_generated_choice(self):
        self.cover('official');self.cover('generated');self.ok(self.api.save_settings({'cover_preference':'generated'}))
        target=self.folder/'automatic.zip';self.api._transfer.export(target,'zip')
        restored=self.api_at(self.folder/'auto-restored');self.ok(restored.get_library())
        p=restored._transfer.prepare(target,'zip');result=restored._transfer.commit(p['token'],p['revision'],True)
        saved=self.ok(restored.get_item(result['item_ids'][0]))
        self.assertEqual(saved['active_cover_type'],'generated');self.assertFalse(saved['cover_choice_explicit'])

    def test_json_preserves_portable_poster_references_without_images(self):
        self.cover('official');self.cover('generated');self.ok(self.api.select_cover_type(self.item['id'],'generated'))
        target=self.folder/'all.json';self.api._transfer.export(target,'json');payload=json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual(payload['version'],5);self.assertTrue(payload['items'][0]['posters']['generated']['path'].startswith('posters/generated/'))
        restored=self.api_at(self.folder/'json-restored');self.ok(restored.get_library())
        p=restored._transfer.prepare(target,'json');result=restored._transfer.commit(p['token'],p['revision'],True)
        saved=self.ok(restored.get_item(result['item_ids'][0]));self.assertEqual(saved['active_cover_type'],'generated');self.assertTrue(saved['generated_cover_path']);self.assertFalse(saved['has_cover'])

    def test_legacy_migration_backup_and_references_survive(self):
        folder=self.folder/'legacy';db=folder/'library.sqlite3';initialize_library(db)
        image=folder/'covers/fl-legacy.png';image.parent.mkdir();image.write_bytes(png());ref=image.relative_to(ROOT).as_posix()
        with closing(connect(db)) as c, c:c.execute("INSERT INTO library_items(category,title,cover_path,cover_mode,created_at,updated_at) VALUES ('movie','Legacy',?,'user','2020-01-01','2020-01-01')",(ref,))
        api=self.api_at(folder);saved=self.ok(api.get_item(1));self.assertEqual(saved['custom_cover_path'],ref);self.assertEqual(saved['active_cover_type'],'custom')
        backups=list((folder/'migrations').glob('library-v5-posters-*.sqlite3'));self.assertEqual(len(backups),1)
        with closing(sqlite3.connect(backups[0])) as c:self.assertIsNone(c.execute("SELECT 1 FROM sqlite_master WHERE name='item_posters'").fetchone())


if __name__=='__main__':unittest.main()
