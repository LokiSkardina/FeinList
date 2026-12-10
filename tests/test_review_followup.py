"""Regressions from the follow-up review; only isolated data and fake catalogs."""
import json
from unittest.mock import patch

from tests.test_enrichment import EnrichmentFixture


class ReviewFollowupTests(EnrichmentFixture):
    def automatic_review(self):
        self.api._completion._accept=True
        item=self.game()
        self.http.rows['620']['name']='Saved game 620 Enhanced Edition'
        self.api._completion.step()
        batch=self.ok(self.api.get_matching_job(self.api._completion.status()['job']))
        self.assertEqual(batch['counts']['review'],1)
        return item,batch

    def test_confirmed_automatic_review_refreshes_completion_totals(self):
        item,batch=self.automatic_review()
        preview=self.ok(self.api.preview_matching_work(batch['id'],0,0))
        saved=self.ok(self.api.apply_matching_work(batch['id'],0,0,preview['revision'],['release_year','cover'],True))
        self.assertTrue(saved['item']['cover_path'])
        self.assertEqual(saved['item']['release_year'],2011)
        status=self.api._completion.status()
        self.assertEqual((status['completed'],status['partial'],status['review']),(1,0,0))

    def test_manual_alternative_updates_parent_completion_totals(self):
        item,batch=self.automatic_review()
        child=self.ok(self.api.create_matching_job([item['id']],'steam',True))
        child=self.run_job(child,1)
        preview=self.ok(self.api.preview_matching_work(child['id'],0,0))
        saved=self.ok(self.api.apply_matching_work(child['id'],0,0,preview['revision'],['release_year','cover'],True,
                                                  origin={'job':batch['id'],'ordinal':0}))
        self.assertTrue(saved['item']['cover_path'])
        status=self.api._completion.status()
        self.assertEqual((status['completed'],status['partial'],status['review']),(1,0,0))

    def test_retry_redownloads_missing_cached_cover_without_repeating_details(self):
        item=self.game();batch=self.create([item])
        store=self.api._cover_manager.store_catalog
        def save_then_stop(*args,**kwargs):
            path=store(*args,**kwargs)
            self.ok(self.api.pause_matching_job(batch['id']))
            return path
        with patch.object(self.api._cover_manager,'store_catalog',side_effect=save_then_stop):
            stopped=self.run_job(batch)
        self.assertEqual(stopped['counts']['pending'],1)
        with self.api._store._connection() as c:
            path=json.loads(c.execute("SELECT payload FROM matching_requests WHERE job_id=? AND request_key LIKE 'cover:%'",(batch['id'],)).fetchone()[0])
        (self.api._root/path).unlink()  # Only this fixture's downloaded image.
        result=self.run_job(batch)
        if result['counts']['download_error']:
            self.ok(self.api.retry_matching_errors(batch['id']))
            result=self.run_job(batch)
        self.assertEqual(result['counts']['enriched'],1)
        self.assertTrue(self.ok(self.api.get_item(item['id']))['has_cover'])
        self.assertEqual(sum(bool(call[2].get('image')) for call in self.http.calls),2)
        self.assertEqual(sum('/GetItems/' in call[1] for call in self.http.calls),1)

    def test_stop_between_worker_selection_and_resume_does_not_start_requests(self):
        worker=self.api._completion;worker._accept=True
        item=self.game();job=worker.status()['job']
        get=self.api._matching.get;armed=True
        def get_then_stop(*args,**kwargs):
            nonlocal armed
            result=get(*args,**kwargs)
            if armed:
                armed=False;worker.pause(job)
            return result
        with patch.object(self.api._matching,'get',side_effect=get_then_stop):worker.step()
        self.assertEqual(worker.status()['state'],'paused')
        self.assertEqual(self.http.calls,[])
        self.assertFalse(self.ok(self.api.get_item(item['id']))['has_cover'])
        worker.resume();worker.step()
        self.assertTrue(self.ok(self.api.get_item(item['id']))['has_cover'])

    def test_worker_does_not_take_over_a_batch_started_manually_after_resume(self):
        worker=self.api._completion;worker._accept=True
        item=self.game();job=worker.status()['job']
        resume=self.api._matching.resume
        def resume_then_take_over(*args,**kwargs):
            result=resume(*args,**kwargs)
            worker.manual(job)
            return result
        with patch.object(self.api._matching,'resume',side_effect=resume_then_take_over):worker.step()
        self.assertEqual(worker.status()['state'],'manual')
        self.assertEqual(self.http.calls,[])
        self.assertEqual(self.ok(self.api.get_matching_job(job))['state'],'active')
        result=self.ok(self.api.next_matching_work(job))
        self.assertTrue(result['processed'])
        self.assertTrue(self.ok(self.api.get_item(item['id']))['has_cover'])

    def test_review_with_only_year_is_counted_as_partial(self):
        _,batch=self.automatic_review()
        preview=self.ok(self.api.preview_matching_work(batch['id'],0,0))
        self.ok(self.api.apply_matching_work(batch['id'],0,0,preview['revision'],['release_year'],True))
        status=self.api._completion.status()
        self.assertEqual((status['completed'],status['partial'],status['review']),(0,1,0))
