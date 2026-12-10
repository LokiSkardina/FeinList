"""Local resource routing never exposes keys, SQLite, arbitrary files or HTTP."""
from pathlib import Path
import tempfile
import unittest

from feinlist.asset_app import AssetApp
from feinlist.local_content import ORIGIN,response

ROOT=Path(__file__).resolve().parents[1]


class LocalContentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT/'.cache/tmp');self.addCleanup(self.tmp.cleanup)
        self.folder=Path(self.tmp.name)
        self.assets=AssetApp(ROOT,self.folder/'covers')

    def test_every_startup_resource_is_local_and_has_correct_mime(self):
        import re
        html=response(self.assets,ORIGIN+'/')
        self.assertEqual(html[0],200)
        paths=re.findall(r'(?:src|href)="([^"#]+)"',html[3].decode())
        for path in paths:
            with self.subTest(path=path):
                result=response(self.assets,ORIGIN+'/'+path)
                self.assertEqual(result[0],200)
                self.assertTrue(result[3])
                if path.endswith('.css'):self.assertIn('text/css',result[2])
                if path.endswith('.js'):self.assertIn('javascript',result[2])

    def test_private_data_traversal_and_unsupported_methods_remain_blocked(self):
        for path in ('.data/api_keys.json','local-covers/../library.sqlite3','%2e%2e/main.py','local-posters/../api_keys.json','main.py','missing.js'):
            with self.subTest(path=path):self.assertEqual(response(self.assets,ORIGIN+'/'+path)[0],404)
        self.assertEqual(response(self.assets,ORIGIN+'/',method='POST')[0],405)
        for uri in ('https://example.com/','http://feinlist.invalid/','https://feinlist.invalid.evil/','https://feinlist.invalid:123/'):
            self.assertIsNone(response(self.assets,uri))

    def test_cached_local_poster_and_head(self):
        covers=self.folder/'covers';covers.mkdir()
        (covers/'fixture.png').write_bytes((ROOT/'tests/fixtures/sample.png').read_bytes())
        first=response(self.assets,ORIGIN+'/local-covers/fixture.png')
        self.assertEqual(first[0],200);self.assertIn('image/png',first[2])
        etag=next(line.split(': ',1)[1] for line in first[2].split('\r\n') if line.startswith('ETag:'))
        cached=response(self.assets,ORIGIN+'/local-covers/fixture.png',etag=etag)
        self.assertEqual((cached[0],cached[3]),(304,b''))
        head=response(self.assets,ORIGIN+'/local-covers/fixture.png',method='HEAD')
        self.assertEqual((head[0],head[3]),(200,b''))
