"""Autofill contract: isolated databases, deterministic catalog responses only."""
import json
import unittest
from unittest.mock import patch

from feinlist.api import LibraryAPI
from feinlist.catalog_http import CatalogError
from feinlist.metadata_identity import compatible, title_key
from tests.test_enrichment import EnrichmentFixture, Adapter, candidate
from tests.test_covers import png


class AutofillTests(EnrichmentFixture):
    def test_description_selection_includes_works_with_year_and_cover_and_fills_only_description(self):
        item=self.screen(cover_path='web/assets/blank.svg')
        self.assertNotIn(item['id'],self.ok(self.api.matching_items({'missing_metadata':True}))['ids'])
        filters={'missing_metadata':True,'missing_fields':['description']}
        listing=self.ok(self.api.matching_items(filters))
        self.assertIn(item['id'],listing['ids'])
        self.assertNotIn('description',listing['items'][0])
        self.provider('tmdb',[candidate()])
        job=self.run_job(self.create([item],['description']))
        self.assertEqual(job['counts']['enriched'],1)
        saved=self.ok(self.api.get_item(item['id']))
        self.assertTrue(saved['description'])
        for field in ('title','release_year','cover_path','status','genres'):self.assertEqual(saved[field],item[field])
        self.assertNotIn(item['id'],self.ok(self.api.matching_items(filters))['ids'])

    def test_selected_missing_fields_respect_manual_locks_and_game_original_titles(self):
        item=self.screen(cover_path='web/assets/blank.svg')
        for field in ('description','genres','original_title'):
            filters={'missing_metadata':True,'missing_fields':[field]}
            self.assertIn(item['id'],self.ok(self.api.matching_items(filters))['ids'])
            self.ok(self.api.update_item(item['id'],{field:[] if field=='genres' else ''}))
            self.assertNotIn(item['id'],self.ok(self.api.matching_items(filters))['ids'])
        game=self.game('891')
        self.assertNotIn(game['id'],self.ok(self.api.matching_items({'missing_metadata':True,'missing_fields':['original_title']}))['ids'])
        self.ok(self.api.update_item(game['id'],{'cover_mode':'none'}))
        self.assertNotIn(game['id'],self.ok(self.api.matching_items({'missing_metadata':True,'missing_fields':['cover']}))['ids'])

    def test_missing_field_selection_keeps_scope_pagination_and_empty_selection(self):
        items=[self.screen(title='Selectable '+str(i),cover_path='web/assets/blank.svg') for i in range(53)]
        other=self.screen(title='Outside scope',cover_path='web/assets/blank.svg')
        filters={'query':'Selectable','category':'movie','missing_metadata':True,'missing_fields':['description','genres'],'sort':'title'}
        page=self.ok(self.api.matching_items(filters,1))
        self.assertEqual((page['total'],page['pages'],len(page['items'])),(53,2,3))
        self.assertEqual(set(page['ids']),{item['id'] for item in items})
        self.assertNotIn(other['id'],page['ids'])
        self.assertEqual(self.ok(self.api.matching_items({**filters,'ids':[items[0]['id']]}))['ids'],[items[0]['id']])
        self.assertEqual(self.ok(self.api.matching_items({**filters,'missing_fields':[]}))['total'],0)
        for fields in ('description',[{}],['source'],['unknown']):
            self.assertFalse(self.api.matching_items({**filters,'missing_fields':fields})['ok'])

    def create(self,items,fields=None):
        return self.ok(self.api.create_enrichment_job([item['id'] for item in items],True,False,{'fields':fields or ['release_year','cover']}))

    def game(self,appid='620',**fields):
        item=super().game(appid,**fields);self.http.rows[appid]['name']=item['title'];return item

    def test_exact_appid_fills_year_and_cover_once_and_records_evidence(self):
        item=self.game();job=self.run_job(self.create([item]));saved=self.ok(self.api.get_item(item['id']))
        self.assertEqual(job['counts']['enriched'],1);self.assertEqual(job['ready_to_apply'],0)
        self.assertTrue(saved['has_cover']);self.assertEqual(saved['release_year'],2011)
        self.assertEqual(saved['title'],item['title']);self.assertEqual(saved['description'],'')
        history=self.ok(self.api.matching_provenance(item['id']));self.assertTrue(any(row.get('evidence') and 'cover' in row.get('applied_fields',[]) for row in history))
        before=len(self.http.calls);self.run_job(self.create([saved]));self.assertEqual(len(self.http.calls),before)
        self.assertEqual(len(list((self.folder/'posters/official/games').glob('cat-*'))),1)

    def test_saved_id_alone_does_not_authorize_wrong_name_year_or_type(self):
        for index,change in enumerate(({'title':'Other work','original_title':'Other work'},{'release_year':2012},{'_kind':'movie'})):
            with self.subTest(change=change):
                item=self.screen(title='A Verified Film '+str(index),category='series',release_year=None,source_provider='tvmaze',source_id=str(51+index))
                row={**candidate(provider='tvmaze',number=str(51+index),title=item['title'],category='series'),**change}
                self.adapters['tvmaze']=Adapter([row])
                if 'release_year' in change:
                    with self.api._store._connection(write=True) as c:c.execute('UPDATE library_items SET release_year=2001 WHERE id=?',(item['id'],))
                    item=self.ok(self.api.get_item(item['id']))
                job=self.run_job(self.create([item]));self.assertEqual(job['counts']['review'],1)
                self.assertEqual(self.ok(self.api.get_item(item['id'])),item)

    def test_tvmaze_id_and_verified_alias_can_fill_missing_year(self):
        item=self.screen(title='Saved local title',category='series',release_year=None,source_provider='tvmaze',source_id='51')
        self.adapters['tvmaze']=Adapter([candidate(provider='tvmaze',number='51',title='Catalog title',category='series',_aliases=['Saved local title'])])
        job=self.run_job(self.create([item],['release_year']));self.assertEqual(job['counts']['enriched'],1)
        saved=self.ok(self.api.get_item(item['id']));self.assertEqual(saved['release_year'],2001);self.assertEqual(saved['title'],item['title'])

    def test_unique_complete_exact_match_without_year_is_automatic(self):
        item=self.screen(release_year=None);self.provider('tmdb',[candidate()])
        job=self.run_job(self.create([item],['release_year']));self.assertEqual(job['counts']['enriched'],1)
        self.assertEqual(self.ok(self.api.get_item(item['id']))['release_year'],2001)

    def test_ambiguous_years_truncated_search_editions_and_corruption_require_review(self):
        cases=[('A Verified Film',[candidate(),candidate(number='movie:52',year=2020)]),
               ('A Verified Film',[{**candidate(),'_search_complete':False}]),
               ('A Verified Film Enhanced',[candidate()]),('A Verified Film Beta',[candidate()]),
               ('A Verified Film Remastered',[candidate()]),('A Verified Film Complete',[candidate()]),
               ('1+1Intouchables2011',[candidate(title='1+1Intouchables2011')])]
        for index,(title,rows) in enumerate(cases):
            with self.subTest(title=title):
                item=self.screen(title=title,release_year=None)
                self.provider('tmdb',rows);job=self.run_job(self.create([item]))
                self.assertEqual(job['counts']['review'],1);self.assertEqual(self.ok(self.api.get_item(item['id'])),item)
                self.ok(self.api.delete_item(item['id'],True))

    def test_unicode_and_insignificant_marks_preserve_numbers_and_edition_words(self):
        self.assertEqual(title_key('Call of Duty®:  Modern Warfare™ II'),title_key('CALL OF DUTY: Modern Warfare II'))
        for title in ('Game Beta','Game Enhanced','Game Remastered','Game Complete','Game 2'):
            self.assertNotEqual(title_key(title),title_key('Game'))

    def test_manual_edits_and_removed_cover_are_excluded_from_selection(self):
        item=self.game();self.ok(self.api.update_item(item['id'],{'release_year':None,'cover_mode':'none'}))
        listing=self.ok(self.api.matching_items({'missing_metadata':True}));self.assertNotIn(item['id'],listing['ids'])
        job=self.run_job(self.create([item]));self.assertEqual(job['counts']['filled'],1);self.assertEqual(self.http.calls,[])

    def test_existing_year_and_local_cover_are_never_replaced(self):
        item=self.game(release_year=1998,cover_mode='user');before=self.ok(self.api.get_item(item['id']))
        self.run_job(self.create([item]));self.assertEqual(self.ok(self.api.get_item(item['id'])),before);self.assertFalse(self.http.calls)

    def test_image_failure_keeps_saved_year_and_has_its_own_result(self):
        item=self.game();self.http.poster=b'broken image'
        job=self.run_job(self.create([item]));saved=self.ok(self.api.get_item(item['id']))
        self.assertEqual(saved['release_year'],2011);self.assertFalse(saved['has_cover']);self.assertEqual(job['counts']['download_error'],1)
        self.assertEqual(self.ok(self.api.get_matching_job(job['id'],0,False,'errors'))['filtered_total'],1)

    def test_timeout_retries_are_bounded_and_429_does_not_repeat(self):
        for code,count in (('timeout',3),('rate_limited',1)):
            with self.subTest(code=code):
                item=self.game(str(100+len(self.http.calls)));before=len(self.http.calls);self.http.failure=CatalogError(code,'Fixture failure')
                job=self.run_job(self.create([item]));self.assertEqual(len(self.http.calls)-before,count)
                self.assertEqual(job['counts']['rate_limited' if code=='rate_limited' else 'unavailable'],1)
                self.http.failure=None

    def test_stop_restart_and_resume_keep_applied_work_and_cached_details(self):
        items=[self.game('10'),self.game('20')];job=self.create(items)
        self.ok(self.api.resume_matching_job(job['id'],1,True));self.ok(self.api.next_matching_work(job['id']))
        before=len(self.http.calls);other=LibraryAPI(self.api._store.path,self.api._root);other._catalog.http=self.http
        other._cover_manager.decoder=self.api._cover_manager.decoder;self.api=other
        job=self.ok(self.api.get_matching_job(job['id']));self.assertEqual(job['counts']['enriched'],1);self.assertEqual(len(self.http.calls),before)
        job=self.run_job(job);self.assertEqual(job['counts']['enriched'],2);self.assertEqual(sum(not row[2].get('image') for row in self.http.calls),2)

    def test_review_apply_is_fill_only_even_if_client_requests_existing_fields(self):
        item=self.screen(title='My saved title',release_year=None,description='My notes');self.provider('tmdb',[candidate()])
        job=self.run_job(self.create([item]));preview=self.ok(self.api.preview_matching_work(job['id'],0,0))
        self.assertFalse(self.api.apply_matching_work(job['id'],0,0,preview['revision'],['title','description','release_year'],True,True)['ok'])
        self.assertEqual(self.ok(self.api.get_item(item['id'])),item)
        self.ok(self.api.apply_matching_work(job['id'],0,0,preview['revision'],['release_year'],True))
        saved=self.ok(self.api.get_item(item['id']));self.assertEqual(saved['title'],'My saved title');self.assertEqual(saved['description'],'My notes');self.assertEqual(saved['release_year'],2001)

    def test_sql_failure_rolls_back_item_history_and_queue_checkpoint(self):
        item=self.game();job=self.create([item])
        with self.api._store._connection(write=True) as c:c.execute("CREATE TRIGGER deny_fill BEFORE UPDATE ON library_items BEGIN SELECT RAISE(ABORT,'fixture rollback'); END")
        job=self.run_job(job);self.assertEqual(job['counts']['error'],1)
        self.assertEqual(self.ok(self.api.get_item(item['id'])),item);self.assertEqual(self.ok(self.api.matching_provenance(item['id'])),[])
        with self.api._store._connection() as c:self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok')

    def test_alternative_manual_match_resolves_original_queue_atomically(self):
        item=self.screen(title='Personal title',release_year=None,description='Personal notes')
        self.provider('tmdb',[candidate()]);parent=self.run_job(self.create([item]))
        manual=self.ok(self.api.create_matching_job([item['id']],'tmdb',True));manual=self.run_job(manual,1)
        preview=self.ok(self.api.preview_matching_work(manual['id'],0,0))
        origin={'job':parent['id'],'ordinal':0}
        self.assertFalse(self.api.apply_matching_work(manual['id'],0,0,preview['revision'],['title','description','release_year'],True,True,False,origin)['ok'])
        self.assertEqual(self.ok(self.api.get_item(item['id'])),item)
        self.ok(self.api.apply_matching_work(manual['id'],0,0,preview['revision'],['release_year'],True,False,False,origin))
        result=self.ok(self.api.get_matching_job(parent['id']));self.assertEqual(result['counts']['applied'],1);self.assertEqual(result['counts']['review'],0)
        saved=self.ok(self.api.get_item(item['id']));self.assertEqual(saved['title'],'Personal title');self.assertEqual(saved['description'],'Personal notes');self.assertEqual(saved['release_year'],2001)

    def test_source_without_a_cover_saves_year_and_reports_missing_poster(self):
        item=self.game();self.http.rows['620']['assets']={}
        result=self.run_job(self.create([item]))
        saved=self.ok(self.api.get_item(item['id']))
        self.assertEqual(saved['release_year'],2011)
        self.assertFalse(saved['has_cover'])
        self.assertEqual(result['counts']['enriched'],1)
        self.assertEqual(result['counts']['download_error'],0)
        self.assertIn('Still missing: poster',result['rows'][0]['message'])
        self.assertFalse(any(call[2].get('image') for call in self.http.calls))

    def test_legacy_jobs_also_reject_a_saved_id_with_a_different_title(self):
        item=self.game();self.http.rows['620']['name']='Another edition'
        legacy=self.ok(self.api.create_enrichment_job([item['id']],True))
        result=self.run_job(legacy);self.assertEqual(result['counts']['review'],1)
        self.assertEqual(self.ok(self.api.get_item(item['id'])),item)

    def test_legacy_proposal_requires_identity_checks_before_committing(self):
        item=self.game();legacy=self.ok(self.api.create_enrichment_job([item['id']],True,True));legacy=self.run_job(legacy)
        with self.api._store._connection(write=True) as c:
            row=c.execute("SELECT payload FROM matching_requests WHERE job_id=? AND request_key='enrichment-proposal'",(legacy['id'],)).fetchone();value=json.loads(row[0])
            value['origins'][0]['candidate'].update(title='Different edition',original_title='Different edition')
            c.execute("UPDATE matching_requests SET payload=? WHERE job_id=? AND request_key='enrichment-proposal'",(json.dumps(value),legacy['id']))
        result=self.ok(self.api.apply_enrichment_job(legacy['id'],True));self.assertEqual(result['applied'],0);self.assertEqual(result['batch']['counts']['review'],1)
        self.assertTrue(result['batch']['rows'][0]['candidates']);self.assertEqual(self.ok(self.api.get_item(item['id'])),item)

    def test_strict_source_that_finishes_request_does_not_leave_spurious_review(self):
        item=self.screen(release_year=None)
        self.provider('tmdb',[candidate()]);self.provider('omdb',[candidate(provider='omdb',number='tt1234567')])
        # First provider has an exact but incomplete result; second is complete.
        self.adapters['tmdb'].rows[0]['_search_complete']=False
        result=self.run_job(self.create([item],['release_year']))
        self.assertEqual(result['counts']['enriched'],1);self.assertEqual(result['counts']['review'],0)

    def test_thousand_local_jobs_are_bounded_resumable_and_do_not_use_real_http(self):
        count=1001
        with self.api._store._connection(write=True) as c:
            c.executemany("INSERT INTO library_items(title,category,source_provider,source_id,created_at,updated_at) VALUES (?,'game','steam',?,'fixture','fixture')",[(f'Saved game {i}',str(i)) for i in range(1,count+1)])
        for i in range(1,count+1):self.http.rows[str(i)]={'name':f'Saved game {i}','assets':{}}
        ids=self.ok(self.api.get_library())['items'];job=self.create(ids,['release_year']);job=self.run_job(job,1000)
        self.assertEqual(job['counts']['enriched'],1000);self.assertEqual(job['counts']['pending'],1);self.assertLessEqual(len(job['rows']),50)
        job=self.run_job(job);self.assertEqual(job['counts']['enriched'],1001);self.assertEqual(sum(job['counts'].values()),1001)
        self.assertEqual(len(self.http.calls),1001)
        self.assertEqual(self.ok(self.api.get_matching_job(job['id'],0,False,'review'))['filtered_total'],0)
        with self.api._store._connection() as c:self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok')


if __name__=='__main__':unittest.main()
