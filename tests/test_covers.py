import sqlite3
import struct
import tempfile
import unittest
import zlib
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from feinlist.api import LibraryAPI
from feinlist.covers import CoverManager, MAX_BYTES, image_info
from feinlist.storage import SCHEMA, DuplicateWarning, LibraryStore, ValidationError

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"
TMP = ROOT / ".cache/tmp"
TMP.mkdir(parents=True, exist_ok=True)


def png_chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def png(width=2, height=3, compressed=None):
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    pixels = compressed if compressed is not None else zlib.compress((b"\0" + b"\x80\x70\x60" * width) * height)
    return b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header) + png_chunk(b"IDAT", pixels) + png_chunk(b"IEND", b"")


class CoverTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.database = self.folder / "library.sqlite3"
        self.api = LibraryAPI(self.database, ROOT)
        # Container/copy failures are unit tested here; real codec decoding is
        # separately checked in the Windows WebView integration tests.
        self.manager = self.api._cover_manager
        self.manager.decoder = lambda _: {"ok": True, "width": 2, "height": 3}
        self.source = self.folder / "source.png"
        self.source.write_bytes(png())
        self.api._file_picker = lambda: self.source
        self.item = self.api.add_item({"title": "Проверочная история", "category": "movie", "description": "Описание\n日本語", "genres": ["Драма"], "status": "paused"})["data"]

    def selected(self):
        result = self.api.choose_cover()
        self.assertTrue(result["ok"], result)
        return result["data"]["token"]

    def test_three_browser_generated_fixture_containers(self):
        for suffix, kind in (("png", "png"), ("jpg", "jpeg"), ("webp", "webp")):
            with self.subTest(kind=kind):
                info = image_info((FIXTURES / f"sample.{suffix}").read_bytes(), f".{suffix}")
                self.assertEqual((info["kind"], info["width"], info["height"]), (kind, 48, 72))

    def test_unique_owned_copy_survives_original_removal(self):
        token = self.selected()
        saved = self.api.set_cover(self.item["id"], token)["data"]
        path = ROOT / saved["cover_path"]
        self.assertEqual(path.parent, self.folder / "posters/custom/screen")
        self.assertRegex(path.name, r"^cat-[0-9a-f]{32}\.png$")
        self.assertEqual(path.read_bytes(), self.source.read_bytes())
        self.source.unlink()
        self.assertTrue(self.api.get_item(saved["id"])["data"]["has_cover"])
        self.assertEqual(saved["cover_mode"], "user")
        for key in self.item.keys() - {"cover_path", "cover_mode", "cover_url", "has_cover", "updated_at", "official_cover_path", "generated_cover_path", "custom_cover_path", "active_cover_type", "display_cover_type", "cover_choice_explicit", "cover_variants"}:
            self.assertEqual(saved[key], self.item[key], key)

    def test_cancel_does_not_change_saved_row_or_copy_any_file(self):
        self.api._file_picker = lambda: None
        self.assertEqual(self.api.choose_cover(), {"ok": True, "data": None})
        self.assertEqual(self.api.get_item(self.item["id"])["data"], self.item)
        self.assertFalse(list((self.folder / "covers").iterdir()))

    def test_invalid_extension_corrupt_header_crc_and_decoder_rejection(self):
        for data, suffix in ((b"<svg/>", ".svg"), (b"hello", ".png"), (png()[:-1], ".png"), (png()[:40] + b"bad", ".png"), (png(), ".jpg")):
            with self.subTest(suffix=suffix, length=len(data)):
                with self.assertRaises(ValidationError):
                    image_info(data, suffix)
        self.manager.decoder = lambda _: {"ok": False}
        self.assertFalse(self.api.choose_cover()["ok"])
        self.assertEqual(self.api.get_item(self.item["id"])["data"], self.item)
        self.assertFalse(list((self.folder / "covers").iterdir()))

    def test_size_and_pixel_limits_before_decoder(self):
        for data in (b"x" * (MAX_BYTES + 1), png(16385, 1, b"x"), png(6000, 6000, b"x")):
            with self.assertRaises(ValidationError):
                image_info(data, ".png")
        self.source.write_bytes(b"x" * (MAX_BYTES + 1))
        with patch.object(self.manager, "decoder") as decoder:
            self.assertFalse(self.api.choose_cover()["ok"])
            decoder.assert_not_called()

    def test_png_rejects_corrupt_stream_wrong_scanline_length_and_filter(self):
        for compressed in (b"not-a-valid-compressed-stream", zlib.compress(b"\0"), zlib.compress((b"\5" + b"\0" * 6) * 3)):
            with self.assertRaises(ValidationError):
                image_info(png(compressed=compressed), ".png")

    def test_png_large_stream_is_checked_in_bounded_chunks(self):
        data = png(1100, 500)
        self.assertEqual(image_info(data, ".png")["width"], 1100)

    def test_png_accepts_valid_adam7_interlacing(self):
        raw = b"".join((b"\0" + b"\x80\x70\x60" * columns) * rows for columns, rows in ((1,1),(1,1),(2,1),(2,2),(4,1),(3,3),(7,2)))
        header = struct.pack(">IIBBBBB", 7, 5, 8, 2, 0, 0, 1)
        data = b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header) + png_chunk(b"IDAT", zlib.compress(raw)) + png_chunk(b"IEND", b"")
        self.assertEqual(image_info(data, ".png")["height"], 5)

    def test_copy_failure_keeps_old_database_cover(self):
        old = self.api.set_cover(self.item["id"], self.selected())["data"]
        with patch("feinlist.covers.os.fsync", side_effect=OSError("simulated copy failure")):
            failed = self.api.choose_cover()
        self.assertFalse(failed["ok"])
        self.assertEqual(self.api.get_item(old["id"])["data"], old)
        self.assertTrue((ROOT / old["cover_path"]).is_file())

    def test_database_failure_retains_old_cover_and_allows_retry(self):
        old = self.api.set_cover(self.item["id"], self.selected())["data"]
        self.source.write_bytes(png(compressed=zlib.compress((b"\0"+b"\0\x80\x90"*2)*3)))
        token = self.selected()
        with self.assertLogs(level="ERROR"), patch.object(self.api._store, "update_item", side_effect=sqlite3.OperationalError("simulated write failure")):
            self.assertFalse(self.api.set_cover(old["id"], token)["ok"])
        self.assertEqual(self.api.get_item(old["id"])["data"], old)
        retried = self.api.set_cover(old["id"], token)
        self.assertTrue(retried["ok"], retried)
        self.assertNotEqual(retried["data"]["cover_path"], old["cover_path"])
        self.assertTrue((ROOT / old["cover_path"]).is_file())

    def test_changed_staged_file_or_unknown_token_cannot_be_committed(self):
        token = self.selected()
        self.manager._pending[token]["path"].write_bytes(b"tampered")
        self.assertFalse(self.api.set_cover(self.item["id"], token)["ok"])
        self.assertFalse(self.api.set_cover(self.item["id"], "../outside")["ok"])
        self.assertEqual(self.api.get_item(self.item["id"])["data"], self.item)

    def test_shared_and_bundled_files_are_retained_on_cover_and_record_removal(self):
        covered = self.api.set_cover(self.item["id"], self.selected())["data"]
        shared = self.api.add_item({"title": "Другая история", "category": "game", "cover_path": covered["cover_path"], "cover_mode": "user"})["data"]
        removed = self.api.set_cover(covered["id"], remove=True)["data"]
        self.assertEqual((removed["cover_mode"], removed["cover_path"], removed["has_cover"]), ("none", None, False))
        self.api.delete_item(covered["id"], True)
        self.assertEqual(self.api.get_item(shared["id"])["data"]["cover_url"], covered["cover_url"])
        bundled = ROOT / "web/assets/dune.svg"
        before = bundled.read_bytes()
        art = self.api.add_item({"title":"Тест SVG", "category":"movie", "cover_path":"web/assets/dune.svg"})["data"]
        self.api.set_cover(art["id"], remove=True)
        self.assertEqual(bundled.read_bytes(), before)

    def test_discard_retains_unreferenced_copy_but_invalidates_token(self):
        token = self.selected()
        path = self.manager._pending[token]["path"]
        self.api.discard_cover(token)
        self.assertTrue(path.is_file())
        self.assertFalse(self.api.set_cover(self.item["id"], token)["ok"])
        self.assertEqual(self.api.get_item(self.item["id"])["data"], self.item)

    def test_duplicate_move_with_staged_cover_is_atomic_and_can_be_retried(self):
        target = self.api.add_item({"title": self.item["title"], "category":"series"})["data"]
        token = self.selected()
        change = {"action":"replace", "token":token}
        failed = self.api.update_item(self.item["id"], {"category":"series", "description":"Новый текст"}, False, change)
        self.assertEqual(failed["error"]["code"], "duplicate")
        self.assertEqual(self.api.get_item(self.item["id"])["data"], self.item)
        self.assertEqual(self.api.get_item(target["id"])["data"], target)
        retried = self.api.update_item(self.item["id"], {"category":"anime", "description":"Новый текст"}, False, change)
        self.assertTrue(retried["ok"], retried)
        self.assertTrue(retried["data"]["has_cover"])

    def test_cover_directory_must_stay_inside_project(self):
        manager = CoverManager(ROOT.parent / "outside-feinlist-covers", ROOT, self.manager.decoder)
        with self.assertRaises(ValidationError):
            manager.stage_selected(self.source)

    def test_manual_priority_and_intentional_removal_survive_metadata_updates(self):
        for mode in ("user", "none"):
            manual = self.api._store.update_item(self.item["id"], {"cover_mode": mode, "cover_path": "web/assets/dune.svg"})
            result = self.api._store.update_item(manual["id"], {"cover_path":"web/assets/blank.svg", "description":"Новое описание"})
            self.assertEqual((result["cover_mode"], result["cover_path"]), (mode, manual["cover_path"]))
            self.assertEqual(result["description"], "Новое описание")

    def test_category_move_preserves_every_unrelated_field_and_rejects_duplicate(self):
        original = self.api._store.get_item(self.item["id"])
        for category in ("series", "anime"):
            saved = self.api._store.update_item(original["id"], {"category": category})
            for field in original.keys() - {"category", "updated_at"}:
                self.assertEqual(saved[field], original[field], field)
            self.assertEqual(self.api._store.get_library({"category":category})["total"], 1)
        self.api._store.add_item({"title":original["title"], "category":"movie"})
        before = self.api._store.get_item(original["id"])
        with self.assertRaises(DuplicateWarning):
            self.api._store.update_item(original["id"], {"category":"movie", "description":"Must roll back"})
        self.assertEqual(self.api._store.get_item(original["id"]), before)

    def test_migration_v2_to_current_backs_up_and_preserves_all_existing_columns(self):
        database = self.folder / "old.sqlite3"
        old_schema = SCHEMA.replace("        cover_mode TEXT NOT NULL DEFAULT 'auto' CHECK(cover_mode IN ('auto','user','none')),\n", "")
        with closing(sqlite3.connect(database)) as con, con:
            con.execute(old_schema)
            for index, cover in enumerate((".data/covers/local.png", "web/assets/dune.svg", None), 1):
                con.execute("INSERT INTO library_items (id,category,title,cover_path,description,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (index,"movie",f"Старая {index}",cover,"Строка\n日本語","date-added","date-edited"))
            con.execute("PRAGMA user_version=2")
            before = con.execute("SELECT * FROM library_items ORDER BY id").fetchall()
            columns = [row[1] for row in con.execute("PRAGMA table_info(library_items)")]
        store = LibraryStore(database)
        store.initialize()
        with closing(sqlite3.connect(database)) as con:
            self.assertEqual(con.execute("SELECT " + ",".join(columns) + " FROM library_items ORDER BY id").fetchall(), before)
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], 5)
            self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(con.execute("SELECT cover_mode FROM library_items ORDER BY id").fetchall(), [("user",),("auto",),("auto",)])
        backups = list((self.folder / "migrations").glob("library-v2-*.sqlite3"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as con:
            self.assertEqual(con.execute("SELECT * FROM library_items ORDER BY id").fetchall(), before)
        store.initialize()
        self.assertEqual(len(list((self.folder / "migrations").iterdir())), 1)
