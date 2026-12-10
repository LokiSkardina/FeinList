import hashlib
import io
import json
import stat
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch

from feinlist.api import LibraryAPI
from feinlist.storage import connect
from feinlist.transfer import FORMAT, VERSION

ROOT=Path(__file__).resolve().parents[1]


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp")
        self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        self.api=self.new_api("source")
        self.api.save_api_key("omdb","synthetic-private-not-for-export")
        self.original=self.api.add_item({"category":"movie","title":"Название","original_title":"Original","release_year":2020,"genres":["Драма"],"description":"User description","status":"paused"})["data"]

    def new_api(self,name):
        folder=self.folder/name;folder.mkdir(exist_ok=True)
        api=LibraryAPI(folder/"library.sqlite3",ROOT)
        self.assertTrue(api.get_library()["ok"])
        api._cover_manager.decoder=lambda _:{"ok":True,"width":48,"height":72}
        return api

    def export(self,kind="json",name=None):
        path=self.folder/(name or "export."+kind)
        self.api._transfer_picker=lambda *args:path
        result=self.api.export_library(kind)
        self.assertTrue(result["ok"],result)
        return path,result["data"]

    def prepare(self,api,path,kind="json"):
        api._transfer_picker=lambda *args:path
        result=api.prepare_library_import(kind)
        self.assertTrue(result["ok"],result)
        return result["data"]

    def commit(self,api,preview):
        result=api.confirm_library_import(preview["token"],preview["revision"],True)
        self.assertTrue(result["ok"],result)
        return result["data"]

    def add_cover(self):
        data=(ROOT/"tests/fixtures/sample.png").read_bytes()
        path=self.api._cover_manager.store_catalog(data,".png")
        self.original=self.api.update_item(self.original["id"],{"cover_path":path,"cover_mode":"user"})["data"]
        return data

    def write_manifest(self,change):
        value=self.api._transfer.snapshot(False)[0]
        change(value)
        path=self.folder/"modified.json"
        path.write_text(json.dumps(value,ensure_ascii=False),encoding="utf-8")
        return path

    def zip_file(self,entries,name="modified.zip"):
        path=self.folder/name
        with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as archive:
            for entry,data in entries:archive.writestr(entry,data)
        return path

    def test_json_roundtrip_preserves_fields_dates_and_manual_edits(self):
        path,result=self.export()
        manifest=json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((manifest["format"],manifest["version"]),(FORMAT,VERSION))
        self.assertEqual(result["records"],1)
        self.assertNotIn("synthetic-private-not-for-export",path.read_text(encoding="utf-8"))
        self.assertNotIn("cover_path",manifest["items"][0])
        target=self.new_api("target")
        preview=self.prepare(target,path)
        self.commit(target,preview)
        item=target.get_library()["data"]["items"][0]
        for field in ("category","title","original_title","release_year","genres","description","status","created_at","updated_at","cover_mode"):
            self.assertEqual(item[field],self.original[field],field)
        with target._store._connection() as con:
            locks={r[0] for r in con.execute("SELECT field FROM manual_edits WHERE item_id=?",(item["id"],))}
        self.assertIn("description",locks)

    def test_zip_roundtrip_copies_validated_local_cover_and_reopens_offline(self):
        data=self.add_cover()
        path,result=self.export("zip")
        with zipfile.ZipFile(path) as archive:
            self.assertEqual(len(archive.namelist()),2)
            self.assertNotIn("api_keys.json"," ".join(archive.namelist()))
            self.assertEqual(archive.read(next(n for n in archive.namelist() if n!="library.json")),data)
        self.assertEqual(result["images"],1)
        target=self.new_api("target");preview=self.prepare(target,path,"zip");self.commit(target,preview)
        saved=target.get_library()["data"]["items"][0]
        self.assertTrue(saved["has_cover"])
        self.assertNotEqual(saved["cover_path"],self.original["cover_path"])
        self.assertEqual((ROOT/saved["cover_path"]).read_bytes(),data)
        restarted=LibraryAPI(target._store.path,ROOT)
        with patch.object(restarted._catalog.http,"request",side_effect=AssertionError("Must remain offline")):
            self.assertEqual(restarted.get_library()["data"]["items"],[saved])

    def test_explicit_find_cover_marker_survives_json_and_zip(self):
        self.add_cover()
        # Find cover records this marker in addition to cover_mode='user'.
        with self.api._store._connection(write=True) as connection:
            connection.execute("INSERT INTO manual_edits VALUES (?,'cover')",(self.original["id"],))
        for kind in ("json","zip"):
            with self.subTest(kind=kind):
                path,_=self.export(kind,"explicit-cover."+kind)
                target=self.new_api("explicit-"+kind)
                preview=self.prepare(target,path,kind);self.commit(target,preview)
                saved=target.get_library()["data"]["items"][0]
                self.assertEqual(saved["cover_mode"],"user")
                self.assertEqual(saved["has_cover"],kind=="zip")
                with target._store._connection() as connection:
                    self.assertTrue(connection.execute("SELECT 1 FROM manual_edits WHERE item_id=? AND field='cover'",(saved["id"],)).fetchone())

    def test_json_does_not_read_adjacent_images_or_include_binary_data(self):
        self.add_cover();path,result=self.export()
        self.assertEqual(result["images"],0)
        self.assertNotIn("base64",path.read_text(encoding="utf-8"))
        target=self.new_api("target");preview=self.prepare(target,path)
        self.assertEqual(self.commit(target,preview)["without_images"],1)
        self.assertFalse(target.get_library()["data"]["items"][0]["has_cover"])

    def test_json_export_never_reads_local_cover_contents(self):
        self.add_cover()
        with patch.object(Path,"read_bytes",side_effect=PermissionError("Cover must not be read")):
            path,result=self.export()
        self.assertEqual(result["images"],0)
        self.assertIsNone(json.loads(path.read_text(encoding="utf-8"))["items"][0]["cover_file"])

    def test_file_statuses_can_be_restored_after_bulk_and_individual_changes(self):
        self.api.add_item({"title":"No status","category":"game"})
        self.api.add_item({"title":"Finished","category":"anime","status":"completed"})
        for kind in ("json","zip"):
            with self.subTest(kind=kind):
                path,_=self.export(kind)
                target=self.new_api("target-"+kind)
                preview=self.prepare(target,path,kind);token=preview["token"]
                expected=[row["status"] for row in preview["rows"]]
                target.bulk_library_import(token,"status","dropped")
                changed=target.review_library_import(token,0,[{"index":0,"status":"in_progress"}])["data"]
                restored=target.bulk_library_import(token,"status","keep")
                self.assertTrue(restored["ok"],restored)
                preview=restored["data"]
                self.assertEqual(preview["common_status"],"keep")
                self.assertEqual([row["status"] for row in preview["rows"]],expected)
                self.assertGreater(preview["revision"],changed["revision"])
                self.assertEqual(target.get_library()["data"]["total"],0)
                self.assertFalse(target.confirm_library_import(token,changed["revision"],True)["ok"])
                self.commit(target,preview)
                actual={row["title"]:row["status"] for row in target.get_library()["data"]["items"]}
                self.assertEqual(actual,{"Название":"paused","No status":None,"Finished":"completed"})

    def test_excluding_first_duplicate_allows_importing_the_second(self):
        for same_origin in (False,True):
            with self.subTest(same_origin=same_origin):
                def change(value):
                    first=value["items"][0]
                    first.update(source_provider=None if same_origin else "omdb",
                                 source_id=None if same_origin else "tt9000001")
                    second={**first,"title":"Chosen second work","original_title":""}
                    if not same_origin:second["export_id"]=hashlib.sha256(b"second origin").hexdigest()
                    value["items"].append(second)
                path=self.write_manifest(change);target=self.new_api("target-"+str(same_origin))
                preview=self.prepare(target,path);token=preview["token"]
                self.assertEqual((preview["counts"]["selected"],preview["counts"]["duplicates"]),(1,1))
                preview=target.review_library_import(token,0,[{"index":0,"include":False}])["data"]
                self.assertEqual(preview["rows"][1]["state"],"new")
                self.assertTrue(preview["rows"][1]["include"])
                self.assertEqual((preview["counts"]["selected"],preview["counts"]["duplicates"]),(1,0))
                self.commit(target,preview)
                self.assertEqual([row["title"] for row in target.get_library()["data"]["items"]],["Chosen second work"])
                repeated=self.prepare(target,path)
                self.assertEqual((repeated["counts"]["selected"],repeated["counts"]["duplicates"]),(0,2))

    def test_preview_cancel_never_writes_to_sqlite(self):
        path,_=self.export();target=self.new_api("target")
        before=target._store.path.read_bytes()
        preview=self.prepare(target,path)
        self.assertEqual(preview["counts"]["selected"],1)
        self.assertEqual(target._store.path.read_bytes(),before)
        self.assertTrue(target.discard_library_import(preview["token"])["ok"])
        self.assertEqual(target._store.path.read_bytes(),before)

    def test_repeated_file_is_skipped_even_after_user_renames_and_moves_work(self):
        path,_=self.export();target=self.new_api("target")
        self.commit(target,self.prepare(target,path))
        item=target.get_library()["data"]["items"][0]
        target.update_item(item["id"],{"title":"Changed locally","category":"game","description":"Local edit"})
        preview=self.prepare(target,path)
        self.assertEqual((preview["counts"]["duplicates"],preview["counts"]["selected"]),(1,0))
        self.assertEqual(target.get_library()["data"]["total"],1)

    def test_reexport_retains_import_origin_across_different_local_ids(self):
        path,_=self.export();target=self.new_api("target")
        target.add_item({"title":"Unrelated","category":"game"})
        self.commit(target,self.prepare(target,path))
        original=json.loads(path.read_text(encoding="utf-8"))["items"][0]["export_id"]
        rows=target._transfer.snapshot(False)[0]["items"]
        self.assertEqual(next(r for r in rows if r["title"]==self.original["title"])["export_id"],original)

    def test_independent_legacy_libraries_do_not_share_export_identity(self):
        other=self.new_api("independent")
        item=other.add_item({"title":"Different work","category":"game"})["data"]
        for api,item_id in ((self.api,self.original["id"]),(other,item["id"])):
            with api._store._connection(write=True) as con:con.execute("UPDATE library_items SET created_at='2026-10-21' WHERE id=?",(item_id,))
        first=self.api._transfer.snapshot(False)[0]["items"][0]["export_id"]
        second=other._transfer.snapshot(False)[0]["items"][0]["export_id"]
        self.assertNotEqual(first,second)
        self.api.update_item(self.original["id"],{"title":"Renamed"})
        self.assertEqual(self.api._transfer.snapshot(False)[0]["items"][0]["export_id"],first)

    def test_possible_duplicate_uses_original_title_year_and_category(self):
        path,_=self.export();target=self.new_api("target")
        target.add_item({"title":"Original","category":"movie","release_year":2020,"description":"Preserve me","status":"completed","cover_path":"web/assets/elden.svg","cover_mode":"user"})
        before=target.get_library()["data"]["items"]
        preview=self.prepare(target,path)
        self.assertEqual((preview["counts"]["review"],preview["counts"]["selected"]),(1,0))
        preview=target.review_library_import(preview["token"],0,[{"index":0,"include":True}])["data"]
        self.commit(target,preview)
        self.assertEqual(target.get_item(before[0]["id"])["data"],before[0])
        self.assertEqual(target.get_library()["data"]["total"],2)

    def test_remake_with_different_year_is_new(self):
        path,_=self.export();target=self.new_api("target")
        target.add_item({"title":"Название","category":"movie","release_year":1984})
        preview=self.prepare(target,path)
        self.assertEqual((preview["counts"]["new"],preview["counts"]["review"]),(1,0))

    def test_unknown_year_is_reviewed_not_merged(self):
        path,_=self.export();target=self.new_api("target")
        target.add_item({"title":"Название","category":"movie"})
        self.assertEqual(self.prepare(target,path)["counts"]["review"],1)

    def test_exact_source_id_is_global_and_cannot_be_forced_to_duplicate(self):
        self.api.update_item(self.original["id"],{"source_provider":"omdb","source_id":"tt9000001"})
        path,_=self.export();target=self.new_api("target")
        target.add_item({"title":"Different","category":"anime","source_provider":"omdb","source_id":"tt9000001"})
        preview=self.prepare(target,path)
        preview=target.review_library_import(preview["token"],0,[{"index":0,"include":True}])["data"]
        self.assertEqual(preview["counts"]["selected"],0)

    def test_changes_and_mass_status_are_validated_and_do_not_write(self):
        path,_=self.export();target=self.new_api("target");preview=self.prepare(target,path)
        before=target._store.path.read_bytes()
        changed=target.bulk_library_import(preview["token"],"status","dropped")["data"]
        changed=target.bulk_library_import(preview["token"],"category","anime",True)["data"]
        self.assertEqual(changed["rows"][0]["status"],"dropped")
        self.assertEqual(changed["rows"][0]["category"],"anime")
        self.assertEqual(target._store.path.read_bytes(),before)
        self.assertFalse(target.review_library_import(preview["token"],0,[{"index":0,"status":"completed"},{"index":1,"category":"oops"}])["ok"])
        self.assertEqual(target.review_library_import(preview["token"])["data"]["rows"][0]["status"],"dropped")

    def test_stale_confirmation_and_changed_library_are_rejected(self):
        path,_=self.export();target=self.new_api("target");preview=self.prepare(target,path)
        self.assertFalse(target.confirm_library_import(preview["token"],preview["revision"],False)["ok"])
        target.bulk_library_import(preview["token"],"status","paused")
        self.assertFalse(target.confirm_library_import(preview["token"],preview["revision"],True)["ok"])
        preview=target.review_library_import(preview["token"])["data"]
        target.add_item({"title":"Added meanwhile","category":"game"})
        self.assertFalse(target.confirm_library_import(preview["token"],preview["revision"],True)["ok"])
        self.assertEqual(target.get_library()["data"]["total"],1)

    def test_transaction_rolls_back_on_second_insert_failure(self):
        self.api.add_item({"title":"Second","category":"game"})
        path,_=self.export();target=self.new_api("target");preview=self.prepare(target,path)
        with target._store._connection(write=True) as con:
            con.execute("CREATE TRIGGER simulated_failure BEFORE INSERT ON library_items WHEN NEW.title='Second' BEGIN SELECT RAISE(ABORT,'Synthetic failure'); END")
        with self.assertLogs(level="ERROR"):
            self.assertFalse(target.confirm_library_import(preview["token"],preview["revision"],True)["ok"])
        self.assertEqual(target.get_library()["data"]["total"],0)
        with target._store._connection() as con:
            self.assertIsNone(con.execute("SELECT name FROM sqlite_master WHERE name='transfer_origins'").fetchone())

    def test_large_json_is_paginated_and_no_scores_or_seasons_are_imported(self):
        def modify(value):
            base=value["items"][0]
            value["items"]=[{**base,"title":f"Work {index}","original_title":"","export_id":hashlib.sha256(str(index).encode()).hexdigest()} for index in range(1383)]
        path=self.write_manifest(modify);target=self.new_api("target");preview=self.prepare(target,path)
        self.assertEqual((preview["total"],preview["pages"],len(preview["rows"])),(1383,28,50))
        last=target.review_library_import(preview["token"],27)["data"]
        self.assertEqual(len(last["rows"]),33)
        self.assertEqual(last["counts"]["selected"],1383)
        self.commit(target,last)
        self.assertEqual(target.get_library()["data"]["total"],1383)

    def test_malformed_json_and_unknown_version_preserve_target(self):
        target=self.new_api("target");before=target._store.path.read_bytes()
        path=self.folder/"bad.json"
        for data in (b'{',b'{"x":NaN}',b'{"format":"a","format":"b"}',b'[]'):
            path.write_bytes(data);target._transfer_picker=lambda *args:path
            self.assertFalse(target.prepare_library_import()["ok"])
        for change in (lambda v:v.update(version=99),lambda v:v.update(api_keys={}),lambda v:v["items"][0].update(cover_path="C:/private.png"),lambda v:v["items"][0].update(release_year=99999),lambda v:v["items"][0].update(rating=10)):
            path=self.write_manifest(change);target._transfer_picker=lambda *args:path
            self.assertFalse(target.prepare_library_import()["ok"])
        self.assertEqual(target._store.path.read_bytes(),before)

    def test_zip_rejects_paths_duplicates_symlinks_and_unexpected_private_files(self):
        manifest=json.dumps(self.api._transfer.snapshot(False)[0]).encode()
        link=zipfile.ZipInfo("covers/"+"0"*64+".png");link.create_system=3;link.external_attr=(stat.S_IFLNK|0o777)<<16
        target=self.new_api("target")
        for extra in (("../outside.png",b'x'),("C:/absolute.png",b'x'),("covers\\bad.png",b'x'),(".data/api_keys.json",b'{}'),(link,b'outside')):
            path=self.zip_file([("library.json",manifest),extra]);target._transfer_picker=lambda *args:path
            self.assertFalse(target.prepare_library_import("zip")["ok"])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            path=self.zip_file([("library.json",manifest),("library.json",manifest)])
        target._transfer_picker=lambda *args:path
        self.assertFalse(target.prepare_library_import("zip")["ok"])
        self.assertEqual(target.get_library()["data"]["total"],0)

    def test_zip_rejects_tampered_images_and_oversized_members(self):
        self.add_cover();path,_=self.export("zip")
        with zipfile.ZipFile(path) as archive:entries=[(name,archive.read(name)) for name in archive.namelist()]
        bad=self.zip_file([(name,data if name=="library.json" else b'tampered') for name,data in entries])
        target=self.new_api("target");target._transfer_picker=lambda *args:bad
        self.assertFalse(target.prepare_library_import("zip")["ok"])
        target._transfer_picker=lambda *args:path
        with patch("feinlist.transfer.MAX_BYTES",16):self.assertFalse(target.prepare_library_import("zip")["ok"])
        with patch("feinlist.transfer.MAX_UNPACKED",16):self.assertFalse(target.prepare_library_import("zip")["ok"])
        self.assertEqual(target.get_library()["data"]["total"],0)

    def test_decode_failure_aborts_zip_restore_without_rows(self):
        self.add_cover();path,_=self.export("zip");target=self.new_api("target")
        preview=self.prepare(target,path,"zip")
        target._cover_manager.decoder=lambda _:{"ok":False}
        self.assertFalse(target.confirm_library_import(preview["token"],preview["revision"],True)["ok"])
        self.assertEqual(target.get_library()["data"]["total"],0)

    def test_export_never_replaces_existing_backups_and_picker_cancel_is_safe(self):
        path,_=self.export();before=path.read_bytes()
        self.assertFalse(self.api.export_library()["ok"])
        self.assertEqual(path.read_bytes(),before)
        self.api._transfer_picker=lambda *args:None
        self.assertEqual(self.api.export_library()["data"],None)
        self.assertEqual(self.api.prepare_library_import()["data"],None)
        self.assertEqual(list(self.folder.glob(".*.tmp")),[])

    def test_missing_images_are_reported_and_bundled_asset_reference_is_portable(self):
        self.api.update_item(self.original["id"],{"cover_path":"web/assets/dune.svg","cover_mode":"user"})
        path,_=self.export("zip");target=self.new_api("target")
        self.commit(target,self.prepare(target,path,"zip"))
        self.assertEqual(target.get_library()["data"]["items"][0]["cover_path"],"web/assets/dune.svg")

    def test_zip_reports_a_missing_inactive_poster_variant(self):
        data=(ROOT/"tests/fixtures/sample.png").read_bytes()
        paths={}
        for kind in ("official","generated"):
            paths[kind]=self.api._cover_manager.store_variant(data,".png",kind,"movie")
            self.api._posters.save(self.original["id"],kind,paths[kind])
        (ROOT/paths["generated"]).unlink()
        archive,result=self.export("zip")
        self.assertEqual(result["missing_images"],1)
        self.assertEqual(result["images"],1)
        with zipfile.ZipFile(archive) as stream:
            item=json.loads(stream.read("library.json"))["items"][0]
            self.assertTrue(item["posters"]["official"]["file"])
            self.assertIsNone(item["posters"]["generated"]["file"])
        self.assertEqual(self.export("json")[1]["missing_images"],0)

    def test_zip_counts_a_damaged_active_poster_only_once(self):
        data=(ROOT/"tests/fixtures/sample.png").read_bytes()
        path=self.api._cover_manager.store_variant(data,".png","official","movie")
        self.api._posters.save(self.original["id"],"official",path)
        (ROOT/path).write_bytes(b"damaged test image")
        result=self.export("zip")[1]
        self.assertEqual(result["missing_images"],1)
        self.assertEqual(result["images"],0)


if __name__=="__main__":unittest.main()
