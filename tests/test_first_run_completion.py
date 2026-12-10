"""First-import recovery without touching the working library or live catalogs."""
from tests.test_enrichment import EnrichmentFixture,candidate
from tests.test_importers import csv_fixture


class FirstRunCompletionTests(EnrichmentFixture):
    def setUp(self):
        super().setUp();self.worker=self.api._completion;self.worker._accept=True

    def drain(self):
        for _ in range(20):
            if not self.worker.step():break
        return self.worker.status()

    def import_film(self):
        path=self.folder/'kinopoisk.tsv'
        path.write_bytes(csv_fixture([{'Title':'Imported film','Original Title':'A Verified Film','Year':'2001'}]))
        self.api._transfer_picker=lambda *args:path
        preview=self.ok(self.api.prepare_library_import('screen_csv'))
        return self.ok(self.api.confirm_library_import(preview['token'],preview['revision'],True))['item_ids'][0]

    def test_connect_then_retry_completes_done_unconfigured_import(self):
        item=self.import_film();self.assertEqual(self.drain()['counts']['not_configured'],1)
        row={**candidate(),'_image':'https://image.tmdb.org/t/p/w500/fixture.jpg'}
        request=self.http.request
        def vertical_poster(provider,url,**kwargs):
            if kwargs.get('image'):
                self.http.calls.append((provider,url,kwargs));return self.http.poster,'image/png'
            return request(provider,url,**kwargs)
        self.http.request=vertical_poster
        self.provider('tmdb',[row]);self.worker.resume();self.drain()
        saved=self.ok(self.api.get_item(item))
        self.assertTrue(saved['has_cover']);self.assertEqual(saved['title'],'A Verified Film')
        calls=len(self.http.calls);jobs=len(self.worker._jobs())
        self.worker.resume();self.drain()
        self.assertEqual((len(self.http.calls),len(self.worker._jobs())),(calls,jobs))

    def test_retry_without_connection_stays_local_and_does_not_duplicate(self):
        self.import_film();self.drain();self.worker.resume();status=self.drain()
        self.assertEqual(status['counts']['not_configured'],1)
        self.assertEqual(self.http.calls,[])
        self.assertEqual(self.ok(self.api.get_library())['total'],1)
        self.assertEqual(len(self.worker._jobs()),1)

    def test_retry_does_not_apply_an_ambiguous_match_or_override_user_changes(self):
        item=self.import_film();self.drain()
        self.provider('tmdb',[candidate(title='A different film')])
        self.worker.resume();self.drain()
        self.assertFalse(self.ok(self.api.get_item(item))['has_cover'])
        # Another import edited after enqueue still has to be reviewed.
        self.ok(self.api.save_api_key('tmdb',None,True))
        second=self.ok(self.api.add_item({'title':'Another Film','category':'movie'}));self.drain()
        self.ok(self.api.update_item(second['id'],{'title':'My custom title'}))
        self.provider('tmdb',[candidate(title='Another Film')]);self.worker.resume();self.drain()
        self.assertEqual(self.ok(self.api.get_item(second['id']))['title'],'My custom title')
        self.assertGreaterEqual(self.worker.status()['review'],1)

    def test_empty_queue_resume_and_disabled_completion_do_not_request_network(self):
        self.worker.resume();self.assertFalse(self.worker.step())
        self.ok(self.api.save_settings({'automatic_completion':False}))
        self.import_film();self.worker.resume();self.assertFalse(self.worker.step())
        self.assertEqual(self.worker._jobs(),[]);self.assertEqual(self.http.calls,[])
