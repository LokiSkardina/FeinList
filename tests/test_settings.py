import json
import tempfile
import unittest
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from feinlist.api import LibraryAPI
from feinlist.catalog_http import CatalogError
from feinlist.configuration import Configuration
from tests.catalog_fixtures import FakeCatalogHTTP

ROOT=Path(__file__).resolve().parents[1]


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp")
        self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        self.api=LibraryAPI(self.folder/"library.sqlite3",ROOT)
        self.api._catalog.http=FakeCatalogHTTP()
        self.config=self.api._configuration

    def test_defaults_and_persistence_without_touching_library_rows(self):
        self.assertEqual(self.api.get_settings()["data"]["preferences"],{"status_display":"full","cover_preference":"official","automatic_completion":True})
        for mode in ("full","dot","hidden"):
            self.assertTrue(self.api.save_settings({"status_display":mode})["ok"])
            restarted=LibraryAPI(self.folder/"library.sqlite3",ROOT)
            self.assertEqual(restarted.get_settings()["data"]["preferences"],{"status_display":mode,"cover_preference":"official","automatic_completion":True})

    def test_legacy_language_setting_is_ignored_without_a_startup_write(self):
        self.config.preferences.write_text(json.dumps({"language":"ru","status_display":"dot"}),encoding="utf-8")
        before=self.config.preferences.read_bytes()
        self.assertEqual(self.config.get(),{"status_display":"dot","cover_preference":"official","automatic_completion":True})
        self.assertEqual(self.config.preferences.read_bytes(),before)
        self.assertFalse(self.api.save_settings({"language":"en"})["ok"])
        self.api.save_settings({"status_display":"full"})
        self.assertNotIn("language",json.loads(self.config.preferences.read_text(encoding="utf-8")))
        self.assertEqual(self.api.get_library()["data"]["total"],0)

    def test_saved_keys_are_never_returned_and_not_verified_without_request(self):
        for provider in ("omdb","tmdb","rawg","steam"):
            self.assertTrue(self.api.save_api_key(provider,"synthetic-private-value")["ok"])
        result=self.api.get_settings()
        self.assertNotIn("synthetic-private-value",json.dumps(result))
        self.assertTrue(all(result["data"]["sources"][name]=={"saved":True,"verified":False} for name in ("omdb","tmdb","rawg","steam")))
        self.assertTrue(all(result["data"]["sources"][name]=={"key_required":False,"verified":False} for name in ("steam_store","steam_posters")))
        self.assertEqual(self.api._catalog.http.calls,[])

    def test_connection_tests_use_one_metadata_request_and_do_not_import(self):
        for provider in ("omdb","tmdb","rawg"):
            self.api.save_api_key(provider,"fake-only")
            result=self.api.check_source(provider)
            self.assertTrue(result["ok"],result)
            self.assertTrue(self.api.get_settings()["data"]["sources"][provider]["verified"])
        self.assertEqual(len(self.api._catalog.http.calls),3)
        self.assertEqual(self.api.get_library()["data"]["total"],0)

    def test_replacing_or_removing_keys_resets_verification_and_preserves_others(self):
        initial={"omdb_api_key":"fake-a","rawg_api_key":"fake-b","tmdb_access_token":"fake-c","anilist_permission_granted":False,"future_field":{"x":1}}
        self.config.keys.write_text(json.dumps(initial),encoding="utf-8")
        self.api.check_source("omdb")
        self.api.save_api_key("omdb","fake-new")
        self.assertFalse(self.api.get_settings()["data"]["sources"]["omdb"]["verified"])
        self.api.save_api_key("omdb",remove=True)
        stored=json.loads(self.config.keys.read_text(encoding="utf-8"))
        self.assertEqual(stored,{**initial,"omdb_api_key":""})
        self.assertEqual(self.api.check_source("omdb")["error"]["code"],"not_configured")

    def test_failure_revokes_prior_verified_status_without_exposing_a_key(self):
        self.api.save_api_key("omdb","synthetic-private-value")
        self.api.check_source("omdb")
        self.api._catalog.http.failure=CatalogError("http_401","Ключ источника не принят. Проверьте .data/api_keys.json.")
        result=self.api.check_source("omdb")
        self.assertFalse(result["ok"])
        self.assertNotIn("synthetic-private-value",json.dumps(result))
        self.assertFalse(self.api.get_settings()["data"]["sources"]["omdb"]["verified"])

    def test_invalid_configuration_is_not_overwritten(self):
        self.config.directory.mkdir(exist_ok=True)
        self.config.keys.write_text('{broken',encoding="utf-8")
        self.assertFalse(self.api.save_api_key("omdb","fake")["ok"])
        self.assertEqual(self.config.keys.read_text(),'{broken')

    def test_atomic_replace_failure_retains_all_original_values(self):
        self.api.save_api_key("omdb","fake-first")
        before=self.config.keys.read_bytes()
        with self.assertLogs(level="ERROR"), patch("feinlist.configuration.os.replace",side_effect=OSError("Synthetic write failure")):
            self.assertFalse(self.api.save_api_key("omdb","fake-second")["ok"])
        self.assertEqual(self.config.keys.read_bytes(),before)
        self.assertEqual(list(self.folder.glob(".*.tmp")),[])

    def test_concurrent_updates_do_not_lose_other_keys(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            results=list(pool.map(lambda provider:self.api.save_api_key(provider,"fake-"+provider),("omdb","tmdb","rawg","steam")))
        self.assertTrue(all(r["ok"] for r in results))
        self.assertTrue(all(self.api.get_settings()["data"]["sources"][name]["saved"] for name in ("omdb","tmdb","rawg","steam")))

    def test_separate_processes_preserve_each_others_keys(self):
        script="from pathlib import Path;import sys;from feinlist.configuration import Configuration;c=Configuration(Path(sys.argv[1]));[c.save_key(sys.argv[2],'fake-'+sys.argv[2]) for _ in range(5)]"
        processes=[subprocess.Popen([sys.executable,"-c",script,str(self.folder),provider],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE) for provider in ("omdb","tmdb","rawg","steam")]
        for process in processes:
            _,error=process.communicate(timeout=20)
            self.assertEqual(process.returncode,0,error.decode(errors="replace"))
        self.assertTrue(all(self.api.get_settings()["data"]["sources"][name]["saved"] for name in ("omdb","tmdb","rawg","steam")))

    def test_unknown_settings_and_sources_are_rejected(self):
        for changes in ({"theme":"light"},{"language":"xx"},{"status_display":"erase"}):
            self.assertFalse(self.api.save_settings(changes)["ok"])
        for provider in ("anilist","https://example.invalid",None):
            self.assertFalse(self.api.save_api_key(provider,"fake")["ok"])
            self.assertFalse(self.api.check_source(provider)["ok"])


if __name__=="__main__":unittest.main()
