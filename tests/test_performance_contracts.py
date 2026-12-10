import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from feinlist.api import LibraryAPI
from feinlist.storage import compare_titles, normalize_title
from tests.test_covers import png

ROOT=Path(__file__).resolve().parents[1]


class PerformanceContracts(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp")
        self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        self.api=LibraryAPI(self.folder/"library.sqlite3",ROOT)
        self.api.get_library()
        self.path=self.folder/"covers/постер с пробелом.png"
        self.data=png()
        self.path.write_bytes(self.data)
        for index,category in enumerate(("movie","movie","anime","game")):
            result=self.api.add_item({"title":f"История {index}","original_title":f"Original {index}","category":category,"status":"completed" if index%2 else None,"description":"Подробности "*100,"genres":["Драма"],"cover_path":self.path.relative_to(ROOT).as_posix()})
            self.assertTrue(result["ok"])

    def request(self,url,method="GET",etag=None):
        parts=urlsplit(url);received={}
        env={"PATH_INFO":parts.path,"QUERY_STRING":parts.query,"REQUEST_METHOD":method}
        if etag:env["HTTP_IF_NONE_MATCH"]=etag
        def start(status,headers):received.update(status=status,headers=dict(headers))
        response=self.api._assets(env,start)
        try:body=b"".join(response)
        finally:
            if hasattr(response,"close"):response.close()
        return received,body

    def test_summary_checks_a_shared_cover_once_without_reading_bytes(self):
        resolutions = []
        original_resolve = Path.resolve

        def track_resolve(path, *args, **kwargs):
            if path == self.path:
                resolutions.append(path)
            return original_resolve(path, *args, **kwargs)

        with patch.object(Path, "resolve", track_resolve), patch.object(Path,"read_bytes",side_effect=AssertionError("Eager cover read")):
            result=self.api.get_library({"summary":True})
        self.assertTrue(result["ok"],result)
        self.assertEqual(len(resolutions), 1)
        self.assertNotIn("base64",json.dumps(result))
        self.assertTrue(all(i["cover_url"].startswith("/local-covers/") for i in result["data"]["items"]))
        self.assertLess(len(json.dumps(result)),6000)

    def test_local_url_decodes_original_image_and_supports_cache_and_head(self):
        item=self.api.get_library()["data"]["items"][0]
        response,body=self.request(item["cover_url"])
        self.assertEqual(body,self.data)
        self.assertEqual(response["status"],"200 OK")
        self.assertEqual(response["headers"]["Content-Type"],"image/png")
        self.assertIn("immutable",response["headers"]["Cache-Control"])
        head,data=self.request(item["cover_url"],"HEAD")
        self.assertEqual(data,b"");self.assertEqual(int(head["headers"]["Content-Length"]),len(self.data))
        cached,data=self.request(item["cover_url"],etag=response["headers"]["ETag"])
        self.assertEqual(cached["status"],"304 Not Modified");self.assertEqual(data,b"")

    def test_server_never_exposes_private_files_or_directory_traversal(self):
        for path in ("/.data/library.sqlite3","/../AGENTS.md","/local-covers/../library.sqlite3","/local-covers/%2e%2e/library.sqlite3","/local-covers/%252e%252e/library.sqlite3","/local-covers/C:/Windows/win.ini","/local-covers/..%5clibrary.sqlite3","/local-covers/missing.png"):
            with self.subTest(path=path):
                response,body=self.request(path)
                self.assertEqual(response["status"],"404 Not Found");self.assertEqual(body,b"")
        self.assertEqual(self.request("/index.html","POST")[0]["status"],"405 Method Not Allowed")

    def test_changed_cover_version_and_removed_file_do_not_use_old_content(self):
        before=self.api.get_library()["data"]["items"][0]["cover_url"]
        self.path.write_bytes(png(3,4))
        after=self.api.get_library()["data"]["items"][0]["cover_url"]
        self.assertNotEqual(before,after)
        self.path.unlink()
        self.assertEqual(self.request(after)[0]["status"],"404 Not Found")
        self.assertFalse(self.api.get_library()["data"]["items"][0]["has_cover"])

    def test_summary_preserves_all_search_sort_filter_counts(self):
        for filters in ({},{"category":"screen"},{"category":"movie"},{"status":"completed"},{"status":""},{"query":"original 2"},{"sort":"title"},{"sort":"oldest"},{"limit":2}):
            with self.subTest(filters=filters):
                full=self.api.get_library(filters)["data"]
                compact=self.api.get_library({**filters,"summary":True})["data"]
                self.assertEqual([r["id"] for r in full["items"]],[r["id"] for r in compact["items"]])
                for name in ("total","scope_total","library_total"):self.assertEqual(full[name],compact[name])
                for row in compact["items"]:
                    self.assertNotIn("description",row);self.assertNotIn("genres",row)
                    self.assertIn("description",self.api.get_item(row["id"])["data"])

    def test_title_order_preserves_case_spacing_and_yo_semantics(self):
        self.assertEqual(compare_titles("  ЁЖ  ","еж"),0)
        self.assertLess(compare_titles("А","Б"),0)
        self.assertEqual(normalize_title(" А\u00a0 Б "),"а б")
        self.assertEqual(normalize_title("А"*1001),"а"*1001)


if __name__=="__main__":unittest.main()
