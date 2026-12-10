r"""Run with .\.venv\Scripts\python.exe main.py. No global setup required."""

import argparse
import json
import logging
import os
import sys
import threading
import tempfile
from pathlib import Path

from feinlist.runtime import application_root, prepare_directories, show_error, webview2_version
from feinlist.local_content import BOOT_HTML, open_local_content

ROOT = application_root()
try:
    prepare_directories(ROOT)
except OSError:
    show_error('FeinList cannot save data beside the application. Extract the complete folder to a writable location and try again.')
    raise SystemExit(1)

from feinlist.api import LibraryAPI


def run() -> int:
    parser = argparse.ArgumentParser(description="FeinList")
    check_modes = parser.add_mutually_exclusive_group()
    check_modes.add_argument("--smoke-test", action="store_true", help="Check a real Windows window with an isolated database")
    check_modes.add_argument("--smoke-restart", action="store_true", help="Reopen the last successful test library and verify persistence")
    check_modes.add_argument("--sources-test", action="store_true", help="Check source settings and TVmaze with isolated offline fixtures")
    check_modes.add_argument("--import-test", action="store_true", help="Check collection import UI with isolated offline fixtures")
    check_modes.add_argument("--test-preview", action="store_true", help="Open the last isolated test library for visual inspection")
    check_modes.add_argument("--omdb-live-test", action="store_true", help="Verify the official OMDb API using local keys and a new isolated library")
    args = parser.parse_args()
    try:
        logging.basicConfig(filename=ROOT / "logs/feinlist.log", encoding="utf-8", level=logging.INFO)
        if getattr(sys,'frozen',False) and any(vars(args).values()):
            show_error('Development checks are not included in the portable application. Start FeinList.exe without command-line options.')
            return 1
        if not webview2_version():
            show_error('FeinList requires Microsoft Edge WebView2 Runtime.\n\nInstall the Evergreen WebView2 Runtime from Microsoft, then start FeinList again. FeinList does not install system components.\n\nhttps://developer.microsoft.com/microsoft-edge/webview2/')
            return 1
        import webview

        checking = args.smoke_test or args.smoke_restart or args.omdb_live_test or args.sources_test or args.import_test
        expected = None
        if args.smoke_restart or args.test_preview:
            previous = json.loads((ROOT / ".cache/smoke-test.json").read_text(encoding="utf-8"))
            database = (ROOT / previous["database"]).resolve()
            if not previous.get("ok") or not database.is_relative_to((ROOT / ".cache/test-runs").resolve()) or not database.is_file():
                raise ValueError("A successful isolated smoke test is required before restart verification")
            expected = previous["restart_expected"]
        elif args.smoke_test or args.omdb_live_test or args.sources_test or args.import_test:
            test_runs = ROOT / ".cache/test-runs"
            test_runs.mkdir(parents=True, exist_ok=True)
            database = Path(tempfile.mkdtemp(prefix="library-", dir=test_runs)) / "library.sqlite3"
        else:
            database = ROOT / ".data/library.sqlite3"
        if (checking and not args.omdb_live_test) or args.test_preview:
            from tests.desktop_support import DesktopTestAPI
            api = DesktopTestAPI(database, ROOT)
            if args.test_preview:
                api._file_picker = api._pick_file
                api._transfer_picker = api._pick_transfer_file
        else:
            api = LibraryAPI(database, ROOT)
            if args.omdb_live_test:
                api._catalog.key_file = ROOT / ".data/api_keys.json"
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
        webview.settings["ALLOW_DOWNLOADS"] = False
        window = webview.create_window(
            "FeinList — OMDb check" if args.omdb_live_test else "FeinList — test library" if args.test_preview else "FeinList",
            html=BOOT_HTML,
            width=1360,
            height=940,
            min_size=(980, 720),
            background_color="#101113",
            text_select=True,
            js_api=api,
        )
        api._bind_window(window)
        if not checking and not args.test_preview:
            window.events.closing += lambda: api._automatic_backups.close()
            window.events.closing += lambda: api._completion.close()

        result = {"ok": False, "error": "Window did not finish loading"}
        finished = threading.Event()

        def evaluate_check(script: Path) -> dict:
            received = threading.Event()
            report = {}

            def receive_report(value):
                report.update(value)
                received.set()

            window.evaluate_js(script.read_text(encoding="utf-8"), callback=receive_report)
            if not received.wait(50):
                raise TimeoutError(f"UI checks timed out: {script.name}")
            return report

        def smoke_test() -> None:
            try:
                result.clear()
                if args.omdb_live_test:
                    result.update(evaluate_check(ROOT / "tests/omdb_live_smoke.js"))
                elif args.sources_test:
                    result.update(evaluate_check(ROOT / "tests/sources_smoke.js"))
                elif args.import_test:
                    result.update(evaluate_check(ROOT / "tests/library_import_smoke.js"))
                elif args.smoke_restart:
                    window.evaluate_js("window.restartExpected = " + json.dumps(expected, ensure_ascii=True))
                    result.update(evaluate_check(ROOT / "tests/restart_smoke.js"))
                else:
                    result.update(evaluate_check(ROOT / "tests/ui_smoke.js"))
                    if result.get("ok"):
                        covers = evaluate_check(ROOT / "tests/covers_smoke.js")
                        result["cover_checks"] = covers.pop("checks", [])
                        result.update(covers)
                    if result.get("ok"):
                        catalogs = evaluate_check(ROOT / "tests/catalog_smoke.js")
                        result["catalog_checks"] = catalogs.pop("checks", [])
                        result.update(catalogs)
                    if result.get("ok"):
                        omdb = evaluate_check(ROOT / "tests/omdb_smoke.js")
                        result["omdb_checks"] = omdb.pop("checks", [])
                        result.update(omdb)
                    if result.get("ok"):
                        editor = evaluate_check(ROOT / "tests/editor_smoke.js")
                        result["editor_checks"] = editor.pop("checks", [])
                        result.update(editor)
                    if result.get("ok"):
                        settings = evaluate_check(ROOT / "tests/settings_smoke.js")
                        result["settings_checks"] = settings.pop("checks", [])
                        result.update(settings)
                    if result.get("ok"):
                        transfer = evaluate_check(ROOT / "tests/transfer_smoke.js")
                        result["transfer_checks"] = transfer.pop("checks", [])
                        result.update(transfer)
                    if result.get("ok"):
                        csv = evaluate_check(ROOT / "tests/csv_smoke.js")
                        result["csv_checks"] = csv.pop("checks", [])
                        result.update(csv)
                    if result.get("ok"):
                        audit = evaluate_check(ROOT / "tests/audit_fixes_smoke.js")
                        result["audit_checks"] = audit.pop("checks", [])
                        result.update(audit)
                    if result.get("ok"):
                        matching = evaluate_check(ROOT / "tests/matching_smoke.js")
                        result["matching_checks"] = matching.pop("checks", [])
                        result.update(matching)
                    if result.get("ok"):
                        steam = evaluate_check(ROOT / "tests/steam_smoke.js")
                        result["steam_checks"] = steam.pop("checks", [])
                        result.update(steam)
                    if result.get("ok"):
                        artwork = evaluate_check(ROOT / "tests/artwork_smoke.js")
                        result["artwork_checks"] = artwork.pop("checks", [])
                        result.update(artwork)
                    if result.get("ok"):
                        metadata = evaluate_check(ROOT / "tests/metadata_smoke.js")
                        result["metadata_checks"] = metadata.pop("checks", [])
                        result.update(metadata)
                    if result.get("ok"):
                        collection = evaluate_check(ROOT / "tests/collection_smoke.js")
                        result["collection_checks"] = collection.pop("checks", [])
                        result.update(collection)
                    if result.get("ok"):
                        enrichment = evaluate_check(ROOT / "tests/enrichment_smoke.js")
                        result["enrichment_checks"] = enrichment.pop("checks", [])
                        result.update(enrichment)
                    if result.get("ok"):
                        ux = evaluate_check(ROOT / "tests/ux_smoke.js")
                        result["ux_checks"] = ux.pop("checks", [])
                        result.update(ux)
                    if result.get("ok"):
                        integration = evaluate_check(ROOT / "tests/integration_smoke.js")
                        result["integration_checks"] = integration.pop("checks", [])
                        result.update(integration)
                    if result.get("ok"):
                        refinement = evaluate_check(ROOT / "tests/settings_refinement_smoke.js")
                        result["refinement_checks"] = refinement.pop("checks", [])
                        result.update(refinement)
                    if result.get("ok"):
                        sources = evaluate_check(ROOT / "tests/sources_smoke.js")
                        result["source_checks"] = sources.pop("checks", [])
                        result.update(sources)
                result["database"] = database.relative_to(ROOT).as_posix()
                result["layouts"] = []
                if result.get("ok") and not args.omdb_live_test and not args.sources_test and not args.import_test:
                    for width, height in ((1360, 940), (1280, 800), (1706, 1000), (980, 720)):
                        window.resize(width, height)
                        layout = evaluate_check(ROOT / "tests/layout_smoke.js")
                        result["layouts"].append(layout)
                        if not layout.get("ok"):
                            result.update(ok=False, error=layout.get("error"))
                            break
            except Exception as error:
                result.update(ok=False, error=str(error))
            finally:
                report_path = ROOT / (".cache/import-test.json" if args.import_test else ".cache/sources-test.json" if args.sources_test else ".cache/omdb-live-test.json" if args.omdb_live_test else ".cache/restart-test.json" if args.smoke_restart else ".cache/smoke-test.json")
                report_path.write_text(
                    json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                finished.set()
                window.destroy()

        def on_start() -> None:
            if not window.events.loaded.wait(25):
                window.destroy()
                return
            open_local_content(window,api._assets)
            if not window.events.loaded.wait(25):
                window.destroy()
                return
            if not checking and not args.test_preview:
                api.start_automatic_backups()
                api.start_automatic_completion()
            # pywebview disables native context menus in production by default.
            # Keep them available; only the FeinList logo suppresses contextmenu.
            from System import Action
            window.native.Invoke(Action(lambda: setattr(window.native.webview.CoreWebView2.Settings,"AreDefaultContextMenusEnabled",True)))
            if checking:
                # Wait for the app, not just the HTML document, to be ready.
                for _ in range(100):
                    if window.evaluate_js("Boolean(window.feinlistReady)"):
                        smoke_test()
                        return
                    finished.wait(0.1)
                window.destroy()

        webview.start(
            on_start,
            gui="edgechromium",
            debug=False,
            private_mode=True,
            storage_path=str(ROOT / ".cache/webview" / f"session-{os.getpid()}"),
            http_server=False,
            icon=str(ROOT / "web/assets/feinlist.ico"),
        )
        api._automatic_backups.close(wait=True)
        api._completion.close(wait=True)
        if checking:
            print(json.dumps(result, ensure_ascii=True, indent=2))
            return 0 if result.get("ok") else 1
        return 0
    except Exception:
        logging.exception("FeinList could not start")
        frozen = getattr(sys, 'frozen', False)
        message = 'FeinList could not start. Check the logs folder beside the application.'
        if frozen:
            message += '\n\nKeep FeinList.exe, _internal and web together.'
        if frozen or sys.stderr is None:
            show_error(message)
        else:
            print(message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(run())
