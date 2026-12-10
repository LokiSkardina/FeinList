"""Regressions for requested metadata fields and category-safe source selection."""
import json

from feinlist.api import LibraryAPI
from tests.test_enrichment import EnrichmentFixture


class RequestedFieldsTests(EnrichmentFixture):
    def create_profile(self,item,fields,review=False):
        return self.ok(self.api.create_enrichment_job([item['id']],True,review,{'fields':fields}))

    def reviewed_game(self,fields):
        item=self.game()
        self.http.rows['620']['name']='Different game edition'
        job=self.run_job(self.create_profile(item,fields))
        self.assertEqual(job['counts']['review'],1)
        preview=self.ok(self.api.preview_matching_work(job['id'],0,0))
        return item,job,preview

    def test_cover_only_rejects_unrequested_year_without_a_download_or_write(self):
        item,job,preview=self.reviewed_game(['cover']);calls=len(self.http.calls)
        result=self.api.apply_matching_work(job['id'],0,0,preview['revision'],['cover','release_year'],True)
        self.assertFalse(result['ok']);self.assertEqual(result['error']['code'],'validation')
        self.assertEqual(len(self.http.calls),calls);self.assertEqual(self.ok(self.api.get_item(item['id'])),item)
        result=self.ok(self.api.apply_matching_work(job['id'],0,0,preview['revision'],['cover','source'],True))
        self.assertTrue(result['item']['has_cover']);self.assertIsNone(result['item']['release_year'])

    def test_year_only_rejects_cover_and_reopening_keeps_the_field_profile(self):
        item,job,_=self.reviewed_game(['release_year'])
        other=LibraryAPI(self.api._store.path,self.api._root);other._catalog.http=self.http
        preview=self.ok(other.preview_matching_work(job['id'],0,0))
        self.assertEqual(preview['requested_fields'],['release_year'])
        self.assertFalse(other.apply_matching_work(job['id'],0,0,preview['revision'],['cover'],True)['ok'])
        saved=self.ok(other.apply_matching_work(job['id'],0,0,preview['revision'],['release_year'],True))['item']
        self.assertEqual(saved['release_year'],2011);self.assertIsNone(saved['cover_path'])

    def test_multiple_fields_can_be_applied_without_other_empty_fields(self):
        item,job,preview=self.reviewed_game(['release_year','description'])
        saved=self.ok(self.api.apply_matching_work(job['id'],0,0,preview['revision'],['release_year','description'],True))['item']
        self.assertEqual(saved['release_year'],2011);self.assertTrue(saved['description']);self.assertIsNone(saved['cover_path'])
        self.assertEqual(saved['title'],item['title']);self.assertEqual(saved['status'],item['status'])

    def test_autofill_respects_year_cover_and_multiple_profiles(self):
        for i,fields in enumerate((['release_year'],['cover'],['release_year','cover'])):
            with self.subTest(fields=fields):
                item=self.game(str(700+i));self.http.rows[str(700+i)]['name']=item['title']
                self.run_job(self.create_profile(item,fields));saved=self.ok(self.api.get_item(item['id']))
                self.assertEqual(bool(saved['release_year']),'release_year' in fields)
                self.assertEqual(saved['has_cover'],'cover' in fields);self.assertEqual(saved['description'],'')

    def test_alternative_manual_match_obeys_parent_profile(self):
        item,parent,_=self.reviewed_game(['release_year'])
        manual=self.run_job(self.ok(self.api.create_matching_job([item['id']],'steam',True)),1)
        preview=self.ok(self.api.preview_matching_work(manual['id'],0,0));origin={'job':parent['id'],'ordinal':0}
        self.assertFalse(self.api.apply_matching_work(manual['id'],0,0,preview['revision'],['cover','release_year'],True,False,False,origin)['ok'])
        self.assertEqual(self.ok(self.api.get_item(item['id'])),item)
        self.ok(self.api.apply_matching_work(manual['id'],0,0,preview['revision'],['release_year'],True,False,False,origin))
        self.assertEqual(self.ok(self.api.get_matching_job(parent['id']))['counts']['applied'],1)

    def test_legacy_job_without_profile_keeps_fill_only_review(self):
        item=self.game();self.http.rows['620']['name']='Different game edition'
        job=self.run_job(self.ok(self.api.create_enrichment_job([item['id']],True)))
        preview=self.ok(self.api.preview_matching_work(job['id'],0,0));self.assertIsNone(preview['requested_fields'])
        saved=self.ok(self.api.apply_matching_work(job['id'],0,0,preview['revision'],['release_year','description'],True))['item']
        self.assertEqual(saved['release_year'],2011);self.assertTrue(saved['description']);self.assertEqual(saved['title'],item['title'])

    def test_staged_proposal_cannot_add_a_field_outside_persisted_profile(self):
        item=self.game();self.http.rows['620']['name']=item['title']
        job=self.run_job(self.create_profile(item,['release_year'],True));self.assertEqual(job['ready_to_apply'],1)
        with self.api._store._connection(write=True) as c:
            row=c.execute("SELECT payload FROM matching_requests WHERE job_id=? AND request_key='enrichment-proposal'",(job['id'],)).fetchone()
            value=json.loads(row[0]);value['patch']['description']='Unexpected saved proposal text'
            c.execute("UPDATE matching_requests SET payload=? WHERE job_id=? AND request_key='enrichment-proposal'",(json.dumps(value),job['id']))
        result=self.ok(self.api.apply_enrichment_job(job['id'],True));self.assertEqual(result['applied'],0)
        self.assertEqual(self.ok(self.api.get_item(item['id'])),item)


class SelectedSourcesTests(EnrichmentFixture):
    def test_category_index_covers_all_pages_and_current_categories(self):
        items=[self.screen(title=f'Category fixture {i}',category='series' if i%2 else 'movie',release_year=None) for i in range(55)]
        listing=self.ok(self.api.matching_items({'ids':[i['id'] for i in items]},1))
        self.assertEqual(len(listing['items']),5)
        self.assertEqual(set(listing['category_ids']['series']),{i['id'] for i in items if i['category']=='series'})
        item=items[0];self.ok(self.api.update_item(item['id'],{'category':'anime'}))
        self.assertEqual(self.ok(self.api.matching_items({'ids':[item['id']]}))['category_ids'],{'anime':[item['id']]})

    def test_incompatible_explicit_source_rejects_without_creating_a_queue(self):
        game=self.game();film=self.screen(release_year=None)
        for ids,provider in (([game['id']],'tvmaze'),([film['id']],'steam'),([game['id'],film['id']],'omdb')):
            result=self.api.create_enrichment_job(ids,True,False,{'fields':['release_year'],'provider':provider})
            self.assertFalse(result['ok']);self.assertEqual(result['error']['code'],'validation')
            self.assertIn('categor',result['error']['message'])
        self.assertEqual(self.ok(self.api.matching_options())['jobs'],[]);self.assertEqual(self.http.calls,[])

    def test_older_incompatible_source_is_not_reported_as_missing_credentials(self):
        item=self.game();job=self.create_profile_for_old(item)
        job=self.ok(self.api.retry_matching_errors(job['id']));self.assertEqual(job['counts']['not_supplied'],1)
        self.assertIn('category',job['rows'][0]['message']);self.assertEqual(self.http.calls,[])
        job=self.ok(self.api.retry_matching_work(job['id'],0));self.assertEqual(job['counts']['not_supplied'],1)
        self.assertEqual(self.ok(self.api.get_item(item['id'])),item)

    def create_profile_for_old(self,item):
        job=self.ok(self.api.create_enrichment_job([item['id']],True,False,{'fields':['release_year']}))
        with self.api._store._connection(write=True) as c:
            row=c.execute('SELECT snapshot FROM matching_work WHERE job_id=?',(job['id'],)).fetchone();snapshot=json.loads(row[0]);snapshot['_provider']='tvmaze';snapshot['_sources']=[]
            c.execute("UPDATE matching_work SET snapshot=?,state='not_configured' WHERE job_id=?",(json.dumps(snapshot),job['id']))
        return job
