"""Import-to-background completion contracts on isolated SQLite and HTTP fixtures."""
import json
from pathlib import Path
import time
from unittest.mock import patch

from feinlist.api import LibraryAPI
from feinlist.automatic_completion import AutomaticCompletion
from feinlist.catalog_http import CatalogError
from tests.test_enrichment import EnrichmentFixture, candidate, Adapter
from tests.test_importers import csv_fixture


class AutomaticCompletionTests(EnrichmentFixture):
    def setUp(self):
        super().setUp()
        self.worker=self.api._completion;self.worker._accept=True

    def drain(self,maximum=20):
        for _ in range(maximum):
            if not self.worker.step():break
        return self.worker.status()

    def test_manual_add_completes_without_opening_metadata_and_preserves_title_status(self):
        item=self.game('620');before=len(self.http.calls)
        self.assertTrue(self.worker.status()['job']);self.assertEqual(before,0)
        status=self.drain();saved=self.ok(self.api.get_item(item['id']))
        self.assertEqual((status['completed'],status['remaining']),(1,0))
        self.assertTrue(saved['has_cover']);self.assertEqual(saved['release_year'],2011)
        self.assertEqual((saved['title'],saved['status']),(item['title'],item['status']))
        self.assertIn('/posters/official/games/',saved['cover_path'])
        self.assertIsNone(self.worker.enqueue([item['id']]))
        self.assertEqual(len(self.worker._jobs()),1)

    def test_kinopoisk_prefers_original_keeps_russian_alias_and_offline_import_succeeds(self):
        path=self.folder/'kinopoisk.tsv';path.write_bytes(csv_fixture([{'Title':'Русское название','Original Title':'A Verified Film','Year':'2001'}]))
        self.api._transfer_picker=lambda *args:path
        p=self.ok(self.api.prepare_library_import('csv'))
        result=self.ok(self.api.confirm_library_import(p['token'],p['revision'],True))
        item=self.ok(self.api.get_item(result['item_ids'][0]))
        self.assertEqual(item['title'],'A Verified Film');self.assertEqual(item['original_title'],'A Verified Film')
        history=self.ok(self.api.matching_provenance(item['id']))
        self.assertTrue(any(row['title']=='Русское название' for row in history))
        self.assertEqual(self.http.calls,[])
        status=self.drain();self.assertEqual(status['counts']['not_configured'],1)
        self.assertEqual(self.ok(self.api.get_library())['total'],1)
        duplicate=self.ok(self.api.prepare_library_import('csv'));self.assertEqual(duplicate['counts']['selected'],0)

    def test_settings_disable_enqueue_and_are_persistent(self):
        self.assertTrue(self.api._configuration.get()['automatic_completion'])
        self.ok(self.api.save_settings({'automatic_completion':False}))
        self.game();self.assertEqual(self.worker._jobs(),[])
        self.assertFalse(LibraryAPI(self.folder/'library.sqlite3',self.api._root)._configuration.get()['automatic_completion'])
        self.assertFalse(self.api.save_settings({'automatic_completion':'yes'})['ok'])

    def test_steam_import_enqueues_once_and_keeps_receipt_and_saved_status(self):
        from tests.steam_fixtures import SteamHTTP,STEAM_ID,game
        self.ok(self.api.save_api_key('steam','fixture-only'))
        self.api._catalog.http=SteamHTTP([game(620,'Saved game 620',played=120)])
        preview=self.ok(self.api.prepare_steam_import(STEAM_ID))
        result=self.ok(self.api.confirm_steam_import(preview['token'],preview['revision'],True))
        self.assertTrue(result['completion_job']);self.assertEqual(result['added'],1)
        self.ok(self.api.confirm_steam_import(preview['token'],preview['revision'],True))
        self.assertEqual(len(self.worker._jobs()),1)
        self.api._catalog.http=self.http
        self.http.rows['620']={'name':'Saved game 620'}
        self.drain()
        saved=self.ok(self.api.get_item(result['item_ids'][0]))
        self.assertEqual(saved['status'],'played');self.assertTrue(saved['has_cover'])

    def test_restart_preserves_pending_cache_and_no_competing_duplicate_jobs(self):
        items=[self.game(str(i)) for i in (621,622)]
        self.worker.step();calls=len(self.http.calls)
        fresh=LibraryAPI(self.folder/'library.sqlite3',self.api._root)
        fresh._catalog.http=self.http;fresh._cover_manager.decoder=self.api._cover_manager.decoder
        worker=fresh._completion;worker._accept=True
        self.assertIsNone(worker.enqueue([item['id'] for item in items]))
        for _ in range(5):worker.step()
        self.assertEqual(len(worker._jobs()),2)
        self.assertEqual(self.ok(fresh.get_item(items[1]['id']))['release_year'],2011)
        self.assertEqual(sum('/GetItems/' in call[1] for call in self.http.calls),2)
        self.assertGreater(len(self.http.calls),calls)
        with self.worker._lease() as acquired:
            self.assertTrue(acquired);self.assertFalse(worker.step())

    def test_source_failure_blocks_other_jobs_without_infinite_retries_then_explicit_resume(self):
        items=[self.game(str(i)) for i in (630,631)]
        self.http.failure=CatalogError('http_401','The source denied access.')
        self.worker.step();calls=len(self.http.calls)
        self.assertEqual(self.worker.status()['state'],'blocked')
        for _ in range(3):self.assertFalse(self.worker.step())
        self.assertEqual(len(self.http.calls),calls)
        self.assertIn('denied',self.worker.status()['error'])
        self.http.failure=None;self.worker.resume();self.drain()
        for item in items:self.assertTrue(self.ok(self.api.get_item(item['id']))['has_cover'])

    def test_stop_resume_and_shutdown_keep_results_and_do_not_repeat_completed_work(self):
        items=[self.game(str(i)) for i in (640,641)]
        self.worker.step();calls=len(self.http.calls)
        self.worker.pause();self.assertFalse(self.worker.step());self.assertEqual(len(self.http.calls),calls)
        self.worker.resume();self.worker.close();self.assertFalse(self.worker.step())
        self.worker._stop.clear();self.drain()
        self.assertTrue(all(self.ok(self.api.get_item(item['id']))['has_cover'] for item in items))

    def test_user_poster_and_concurrent_manual_changes_are_protected(self):
        item=self.game('650',cover_path='web/assets/blank.svg',cover_mode='user')
        self.drain();saved=self.ok(self.api.get_item(item['id']))
        self.assertEqual(saved['cover_path'],item['cover_path']);self.assertEqual(saved['cover_mode'],'user')
        item=self.game('651')
        edited=self.ok(self.api.update_item(item['id'],{'title':'My own title','cover_mode':'none'}))
        status=self.drain();self.assertEqual(status['counts']['review'],1)
        self.assertEqual(self.ok(self.api.get_item(item['id'])),edited)

    def test_multiple_posters_choose_valid_alternative_without_review_and_partial_is_counted(self):
        self.http.rows['660']={'name':'Saved game 660','assets':{'asset_url_format':'steam/apps/660/${FILENAME}','library_capsule_2x':'a'*40+'/library_capsule_2x.jpg','library_capsule':'b'*40+'/library_600x900.jpg'}}
        # super().game replaces assets, so add directly with the same saved ID.
        item=self.ok(self.api.add_item(dict(title='Saved game 660',category='game',source_provider='steam',source_id='660')))
        request=self.http.request
        def with_missing(provider,url,**kwargs):
            if '/'+('a'*40)+'/' in url:raise CatalogError('http_404','Missing poster')
            return request(provider,url,**kwargs)
        with patch.object(self.http,'request',side_effect=with_missing):status=self.drain()
        self.assertEqual(status['completed'],1);self.assertEqual(status['review'],0)
        item=self.game('661');self.http.rows['661']['assets']={}
        status=self.drain();saved=self.ok(self.api.get_item(item['id']))
        self.assertEqual(status['completed'],0);self.assertEqual(status['partial'],1)
        self.assertEqual(saved['release_year'],2011);self.assertFalse(saved['has_cover'])

    def test_verified_english_title_updates_imported_title_without_losing_original(self):
        self.provider('tmdb',[{**candidate(title='Verified English',_aliases=['Original local'],_title_confirmed=True),'original_title':'Original local'}])
        # Import-like row: no manual title lock.
        self.worker._accept=False
        item=self.screen(title='Original local',original_title='Original local')
        self.worker._accept=True
        self.worker.enqueue([item['id']]);self.drain()
        saved=self.ok(self.api.get_item(item['id']))
        self.assertEqual(saved['title'],'Verified English');self.assertEqual(saved['original_title'],'Original local')

    def test_exact_tv_title_and_year_can_fill_but_same_title_remakes_require_review(self):
        row={**candidate(provider='tvmaze',number='25',title='A Verified Film',category='series'),'_search_complete':False}
        self.adapters['tvmaze']=Adapter([row])
        self.worker._accept=False
        item=self.screen(category='series');self.worker.enqueue([item['id']]);status=self.drain()
        self.worker._accept=True;self.worker.enqueue([item['id']]);status=self.drain()
        self.assertEqual(status['review'],0)
        self.assertTrue(self.ok(self.api.get_item(item['id']))['description'])
        rows=[candidate(number='movie:51'),candidate(number='movie:52',year=2020)]
        self.provider('tmdb',rows)
        self.worker._accept=False
        item=self.screen(release_year=None);self.worker._accept=True;self.worker.enqueue([item['id']]);status=self.drain()
        self.assertEqual(status['review'],1);self.assertIsNone(self.ok(self.api.get_item(item['id']))['release_year'])

    def test_rawg_complete_exact_search_can_fill_but_truncation_cannot(self):
        for complete in (True,False):
            self.worker._accept=False
            item=self.ok(self.api.add_item({'title':'Exact game '+str(complete),'category':'game'}))
            row={**candidate(provider='rawg',number='61' if complete else '62',title=item['title'],category='game'),'_search_complete':complete}
            self.provider('rawg',[row]);self.worker._accept=True;self.worker.enqueue([item['id']])
            status=self.drain();saved=self.ok(self.api.get_item(item['id']))
            self.assertEqual(status['review'],0 if complete else 1)
            self.assertEqual(saved['release_year'],2001 if complete else None)

    def test_omdb_animation_requires_japanese_origin_not_just_a_dub(self):
        from feinlist.catalogs import OMDb
        from feinlist.metadata_identity import compatible
        raw={'Title':'Known Anime','Year':'2001','Type':'movie','imdbID':'tt0245429','Genre':'Animation, Adventure','Language':'Japanese','Country':'Japan'}
        row=OMDb.normalize(raw,'anime')
        self.assertEqual(compatible({'title':'Known Anime','category':'anime','release_year':2001},row),'')
        dubbed=OMDb.normalize({**raw,'Country':'United States'},'anime')
        self.assertIn('animation category',compatible({'title':'Known Anime','category':'anime','release_year':2001},dubbed))

    def test_summary_does_not_count_unavailable_import_as_partially_completed(self):
        self.worker._accept=False
        item=self.screen()
        self.worker._accept=True;self.worker.enqueue([item['id']])
        status=self.drain()
        self.assertEqual((status['completed'],status['partial'],status['review'],status['unavailable']),(0,0,0,1))

    def test_verified_original_match_does_not_query_a_noisy_fallback_alias(self):
        row=candidate(provider='omdb',number='tt1234567',title='Known Animation',category='cartoon',_animation=True)
        adapter=self.provider('omdb',[row]);queries=[]
        def search(category,query,**kwargs):
            queries.append(query)
            if query=='Imported local name':raise CatalogError('query','Too many matches')
            return [dict(row)],None
        adapter.search=search
        self.worker._accept=False
        item=self.screen(title='Imported local name',original_title='Known Animation',category='cartoon')
        self.worker._accept=True;self.worker.enqueue([item['id']]);status=self.drain()
        self.assertEqual(status['review'],0)
        self.assertEqual(self.ok(self.api.get_item(item['id']))['description'],row['description'])
        self.assertNotIn('Imported local name',queries)

    def test_missing_source_poster_is_partial_information_not_a_download_failure(self):
        item=self.game('901050');self.http.rows['901050']['assets']={}
        status=self.drain()
        self.assertEqual(status['partial'],1)
        self.assertEqual(status['counts'].get('download_error',0),0)
        self.assertFalse(self.ok(self.api.get_item(item['id']))['has_cover'])
        self.assertFalse(any(call[2].get('image') for call in self.http.calls))

    def test_stopped_pending_job_stays_resumable_after_an_unconfigured_import(self):
        game=self.game('901060');job=self.worker.status()['job']
        self.screen()  # This later movie has no configured catalog or pending work.
        self.worker.pause();status=self.worker.status()
        self.assertEqual(status['job'],job)
        self.assertEqual(status['remaining'],1)
        self.worker.resume();self.drain()
        self.assertTrue(self.ok(self.api.get_item(game['id']))['has_cover'])

    def test_broad_tv_search_explains_review_without_blaming_the_correct_year(self):
        rows=[{**candidate(provider='tvmaze',number='25',category='series'),'_search_complete':False}]
        rows.extend({**candidate(provider='tvmaze',number=str(30+i),title='Different show '+str(i),category='series',year=2020),'_search_complete':False} for i in range(3))
        self.adapters['tvmaze']=Adapter(rows)
        self.worker._accept=False;item=self.screen(category='series')
        self.worker._accept=True;self.worker.enqueue([item['id']]);status=self.drain()
        self.assertEqual(status['review'],1)
        row=self.ok(self.api.get_matching_job(status['job']))['rows'][0]
        self.assertIn('broad or incomplete',row['message'])
        self.assertNotIn('Year is missing',row['message'])
        self.assertEqual(self.ok(self.api.get_item(item['id']))['release_year'],2001)
