"""Offline error classification, safe diagnostics and resumable batch stops."""
import io
import json
import re
import unittest
from http.client import IncompleteRead
from unittest.mock import patch
from urllib.error import HTTPError

from feinlist.api import LibraryAPI
from feinlist.catalog_http import HTTPSClient, CatalogError
from tests.test_enrichment import EnrichmentFixture, candidate, ENGLISH


class SourceFailureTests(unittest.TestCase):
    def test_omdb_http_rejections_recognize_quota_without_exposing_body(self):
        for status in (401,403,429):
            with self.subTest(status=status):
                client=HTTPSClient()
                body=json.dumps({'Response':'False','Error':'API key request limit reached! private-fixture'}).encode()
                response=HTTPError('https://www.omdbapi.com/?apikey=private-fixture',status,'private-fixture',{},io.BytesIO(body))
                with patch.object(client._opener,'open',side_effect=response):
                    with self.assertRaises(CatalogError) as caught:client.request('omdb','https://www.omdbapi.com/')
                self.assertEqual(caught.exception.code,'rate_limited')
                self.assertIn('quota',str(caught.exception))
                self.assertNotIn('private-fixture',str(caught.exception))
                with patch.object(client._opener,'open') as network:
                    with self.assertRaises(CatalogError):client.request('omdb','https://www.omdbapi.com/')
                    network.assert_not_called()

    def test_bad_or_oversized_omdb_error_bodies_keep_the_http_reason(self):
        for body in (b'private-invalid-json',b'x'*32769):
            client=HTTPSClient()
            response=HTTPError('https://www.omdbapi.com/',403,'private-fixture',{},io.BytesIO(body))
            with patch.object(client._opener,'open',side_effect=response):
                with self.assertRaises(CatalogError) as caught:client.request('omdb','https://www.omdbapi.com/')
            self.assertEqual(caught.exception.code,'http_403')
            self.assertIn('HTTP 403',str(caught.exception))
            self.assertNotIn('private',str(caught.exception))

    def test_incomplete_http_responses_are_network_failures(self):
        client=HTTPSClient()
        with patch.object(client._opener,'open',side_effect=IncompleteRead(b'private-fixture',200)):
            with self.assertRaises(CatalogError) as caught:client.request('omdb','https://www.omdbapi.com/')
        self.assertEqual(caught.exception.code,'connection')
        self.assertIn('complete response',str(caught.exception))
        self.assertNotIn('private',str(caught.exception))


class BatchFailureTests(EnrichmentFixture):
    def test_plain_matching_stops_invalid_and_oversized_responses_and_can_resume(self):
        for index,code in enumerate(('invalid_response','response_size')):
            with self.subTest(code=code):
                items=[self.game(str(500+index*10+i)) for i in range(3)]
                job=self.ok(self.api.create_matching_job([item['id'] for item in items],'steam',True))
                self.ok(self.api.resume_matching_job(job['id'],3,True))
                self.ok(self.api.next_matching_work(job['id']))
                self.http.failure=CatalogError(code,'Fixture response failure: '+code)
                job=self.ok(self.api.next_matching_work(job['id']))['batch']
                self.assertEqual((job['state'],job['counts']['review'],job['counts']['unavailable'],job['counts']['pending']),('paused',1,1,1))
                self.assertIn(code,job['pause_reason'])
                calls=len(self.http.calls)
                self.assertFalse(self.ok(self.api.next_matching_work(job['id']))['processed'])
                self.assertEqual(len(self.http.calls),calls)
                self.assertEqual(self.ok(self.api.pause_matching_job(job['id']))['pause_reason'],job['pause_reason'])
                self.http.failure=None
                self.ok(self.api.retry_matching_errors(job['id']))
                job=self.run_job(job,3)
                self.assertEqual(job['counts']['review'],3)
                self.assertIsNone(job['pause_reason'])
                for item in items:self.assertEqual(self.ok(self.api.get_item(item['id'])),item)

    def test_find_cover_reports_cause_and_preserves_saved_cover(self):
        item=self.game('850',cover_path='web/assets/blank.svg',cover_mode='user')
        job=self.ok(self.api.create_matching_job([item['id']],'steam',True,'cover'))
        job=self.run_job(job,1)
        preview=self.ok(self.api.preview_matching_work(job['id'],0,0))
        for code,message in (('rate_limited','The source request limit was reached.'),('connection','Could not connect to the catalog.'),('http_403','The source denied access.')):
            with self.subTest(code=code),patch.object(self.http,'request',side_effect=CatalogError(code,message)) as request:
                response=self.api.apply_matching_work(job['id'],0,0,preview['revision'],['cover'],True,False,True)
                self.assertFalse(response['ok'])
                self.assertIn(message,response['error']['message'])
                self.assertIn('Steam',response['error']['message'])
                self.assertEqual(request.call_count,1)
                self.assertEqual(self.ok(self.api.get_item(item['id'])),item)

    def test_cover_corruption_and_local_write_errors_are_distinct(self):
        row={**candidate(),"_image":"https://image.tmdb.org/t/p/w500/fixture.png"}
        with patch.object(self.api._catalog,'_adapter_provider'),patch.object(self.http,'request',return_value=(b'broken','image/png')):
            path,message=self.api._catalog._download(row)
        self.assertIsNone(path);self.assertIn('unsupported cover format',message)
        with patch.object(self.api._catalog,'_adapter_provider'),patch.object(self.http,'request',return_value=(b'\x89PNG\r\n\x1a\n','image/png')),patch.object(self.api._cover_manager,'store_catalog',side_effect=OSError('private-path-fixture')):
            path,message=self.api._catalog._download(row)
        self.assertIsNone(path);self.assertIn('free space',message);self.assertNotIn('private-path-fixture',message)

    def test_cover_alternative_can_succeed_after_a_missing_image(self):
        item=self.game('860')
        self.http.rows['860']['assets']={
            'asset_url_format':'steam/apps/860/${FILENAME}?t=123',
            'library_capsule_2x':'a'*40+'/library_capsule_2x.jpg',
            'library_capsule':'b'*40+'/library_600x900.jpg',
        }
        row=self.api._catalog._adapter_provider('steam').details(item)
        original=self.http.request;calls=[]
        def request(provider,url,**kwargs):
            calls.append(url)
            if len(calls)==1:raise CatalogError('http_404','This image is missing.')
            return original(provider,url,**kwargs)
        with patch.object(self.http,'request',side_effect=request):path,message=self.api._catalog._download(row)
        self.assertTrue(path);self.assertIsNone(message);self.assertEqual(len(calls),2)

    def test_unexpected_failure_stops_once_and_keeps_safe_diagnostics_and_progress(self):
        items=[self.game(str(appid)) for appid in (10,20,30)]
        job=self.create(items)
        self.ok(self.api.resume_matching_job(job['id'],3,True))
        self.ok(self.api.next_matching_work(job['id']))
        self.http.failure=RuntimeError('https://example.invalid/?apikey=private-fixture')
        with self.assertLogs('feinlist.metadata_diagnostics',level='ERROR') as logged:
            job=self.ok(self.api.next_matching_work(job['id']))['batch']
        self.assertEqual(job['state'],'paused')
        self.assertEqual((job['counts']['enriched'],job['counts']['error'],job['counts']['pending']),(1,1,1))
        message=job['rows'][1]['message']
        reference=re.search(r'Diagnostic reference: ([a-f0-9]{12})',message).group(1)
        self.assertIn(reference,' '.join(logged.output))
        self.assertIn('RuntimeError',' '.join(logged.output))
        self.assertNotIn('private-fixture',message+' '.join(logged.output))
        self.assertNotIn('example.invalid',message+' '.join(logged.output))
        self.assertEqual(job['pause_reason'],message)
        reopened=LibraryAPI(self.folder/'library.sqlite3',self.api._root)
        self.assertEqual(self.ok(reopened.get_matching_job(job['id']))['pause_reason'],message)
        self.assertEqual(self.ok(self.api.pause_matching_job(job['id']))['pause_reason'],message)
        calls=len(self.http.calls)
        self.assertFalse(self.ok(self.api.next_matching_work(job['id']))['processed'])
        self.assertEqual(len(self.http.calls),calls)
        saved=self.ok(self.api.get_item(items[0]['id']))
        self.http.failure=None
        self.ok(self.api.retry_matching_errors(job['id']))
        job=self.run_job(job)
        self.assertEqual(job['counts']['enriched'],3)
        self.assertIsNone(job['pause_reason'])
        self.assertEqual(self.ok(self.api.get_item(items[0]['id'])),saved)

    def test_source_wide_failures_leave_unprocessed_rows_pending(self):
        for index,code in enumerate(('http_401','http_403','connection','timeout','http_503','configuration','invalid_response')):
            with self.subTest(code=code):
                items=[self.game(str(1000+index*2+i)) for i in range(2)]
                self.http.failure=CatalogError(code,'Fixture source failure: '+code)
                job=self.run_job(self.create(items))
                self.assertEqual((job['counts']['unavailable'],job['counts']['pending']),(1,1))
                self.assertIn(code,job['pause_reason'])
                self.assertIn('Steam',job['rows'][0]['message'])
                for item in items:self.assertEqual(self.ok(self.api.get_item(item['id'])),item)
        self.http.failure=None

    def test_network_failure_for_cover_saves_found_text_then_pauses(self):
        items=[self.game('40'),self.game('50')]
        original=self.http.request
        def request(provider,url,**kwargs):
            if kwargs.get('image'):raise CatalogError('connection','Fixture image connection failure')
            return original(provider,url,**kwargs)
        self.http.request=request
        job=self.run_job(self.create(items))
        self.assertEqual((job['counts']['download_error'],job['counts']['pending']),(1,1))
        self.assertIn('image connection',job['pause_reason'])
        self.assertEqual(self.ok(self.api.get_item(items[0]['id']))['description'],ENGLISH)

    def test_missing_individual_posters_do_not_stop_the_collection(self):
        items=[self.game('60'),self.game('70')]
        original=self.http.request
        def request(provider,url,**kwargs):
            if kwargs.get('image'):raise CatalogError('http_404','Fixture poster not found')
            return original(provider,url,**kwargs)
        self.http.request=request
        job=self.run_job(self.create(items))
        self.assertEqual((job['counts']['download_error'],job['counts']['pending']),(2,0))
        self.assertIsNone(job['pause_reason'])

    def test_another_connected_source_can_complete_a_verified_match(self):
        item=self.screen()
        tmdb=self.provider('tmdb',[])
        tmdb.search=lambda *args,**kwargs:(_ for _ in ()).throw(CatalogError('http_403','Fixture denied access'))
        self.provider('omdb',[candidate('omdb','tt7654321')])
        job=self.ok(self.api.create_enrichment_job([item['id']],True,False,{'fields':['description']}))
        job=self.run_job(job)
        self.assertEqual(job['counts']['enriched'],1)
        self.assertIsNone(job['pause_reason'])

    def test_no_match_remains_a_normal_result(self):
        items=[self.screen(title='Missing one'),self.screen(title='Missing two')]
        self.provider('tmdb',[])
        job=self.run_job(self.create(items))
        self.assertEqual((job['counts']['missing'],job['counts']['pending']),(2,0))
        self.assertIsNone(job['pause_reason'])


if __name__=='__main__':unittest.main()
