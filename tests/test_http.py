import csv
import http.client
import json
import socket
import tempfile
import threading
import unittest
from datetime import date, timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from leanplan.server import create_server
from leanplan.store import Store


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.today = date(2026, 11, 9)
        self.store = Store(Path(self.temp.name), lambda: self.today)
        self.server = create_server(self.store, Path(__file__).resolve().parents[1] / "static")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        with urlopen(self.url + "/api/state") as response:
            self.token = json.load(response)["token"]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.temp.cleanup()

    def post(self, path, data, headers=None):
        return urlopen(
            Request(
                self.url + path,
                json.dumps(data).encode(),
                headers=headers
                or {"X-Leanplan-Token": self.token, "Content-Type": "application/json"},
            )
        )

    def assert_rejected(self, path, data, status):
        with self.assertRaises(HTTPError) as error:
            self.post(path, data)
        self.assertEqual(error.exception.code, status)
        error.exception.close()

    def test_today_macros_calculate_calories_and_export_without_injection(self):
        with self.post(
            "/api/entry",
            {
                "date": self.today.isoformat(),
                "weight": 80,
                "protein": 150,
                "fat": 60,
                "carbs": 200,
                "note": "=SUM(1;2)",
            },
        ) as response:
            self.assertEqual(json.load(response)["entries"][0]["calories"], 1940)
        with urlopen(self.url + "/api/export/csv") as response:
            rows = list(csv.reader(StringIO(response.read().decode("utf-8-sig")), delimiter=";"))
        self.assertIn("Calculated calories, kcal", rows[0])
        self.assertIn("Protein, g", rows[0])
        self.assertTrue(rows[1][-1].startswith("'="))

    def test_field_conflict_returns_409_and_receipt_describes_committed_input(self):
        with self.post(
            "/api/entry",
            {"date": self.today.isoformat(), "protein": 150, "expected": {"protein": None}},
        ) as response:
            self.assertEqual(
                json.load(response)["acknowledged"],
                {"entity": f"entry:{self.today.isoformat()}", "fields": {"protein": 150}},
            )
        self.assert_rejected(
            "/api/entry",
            {"date": self.today.isoformat(), "protein": 180, "expected": {"protein": None}},
            409,
        )
        self.assertEqual(self.store.entries()[0]["protein"], 150)

    def test_deleted_day_identity_protects_both_saves_and_delete_confirmations(self):
        day = self.today.isoformat()
        with self.post("/api/entry", {"date": day, "fat": 60}) as response:
            response.read()
        with self.post("/api/delete", {"date": day, "expected_epoch": None}) as response:
            epoch = json.load(response)["entry_epochs"][day]
        self.assert_rejected("/api/entry", {"date": day, "fat": 70, "expected_epoch": None}, 409)
        self.assertEqual(self.store.entries(), [])
        with self.post("/api/entry", {"date": day, "fat": 70, "expected_epoch": epoch}) as response:
            response.read()
        self.assert_rejected("/api/delete", {"date": day, "expected_epoch": None}, 409)
        self.assertEqual(self.store.entries()[0]["fat"], 70)

    def test_destructive_confirmations_require_the_reviewed_revision_when_supplied(self):
        day = (self.today - timedelta(days=1)).isoformat()
        self.store.save_entry({"date": day, "protein": 100})
        stale_revision = self.store.state()["revision"]
        self.store.save_entry({"date": day, "protein": 110})
        latest = self.store.state()
        for path, payload in (
            ("/api/delete", {"date": day, "expected_epoch": None}),
            ("/api/period/archive", {"name": "December", "end_date": day}),
            ("/api/history/clear", {"confirmation": "CLEAR"}),
        ):
            with self.subTest(path=path):
                self.assert_rejected(path, {**payload, "expected_revision": stale_revision}, 409)
                self.assert_rejected(path, {**payload, "expected_revision": True}, 400)
                self.assert_rejected(path, {**payload, "expected_revision": None}, 400)
                self.assertEqual(self.store.state(), latest)
        with self.post(
            "/api/delete", {"date": day, "expected_revision": latest["revision"]}
        ) as response:
            self.assertEqual(json.load(response)["entries"], [])

    def test_archive_rejects_a_confirmation_from_the_previous_calendar_day(self):
        end = (self.today - timedelta(days=1)).isoformat()
        with self.post("/api/entry", {"date": self.today.isoformat(), "protein": 150}) as response:
            response.read()
        self.today += timedelta(days=1)
        self.assert_rejected("/api/period/archive", {"name": "Stale period", "end_date": end}, 409)
        self.assertEqual(self.store.state()["archives"], [])
        self.assertEqual(len(self.store.entries()), 1)

    def test_invalid_unicode_reports_validation_and_other_fields_can_still_save(self):
        for path, payload in (
            ("/api/settings", {"name": "\ud800"}),
            ("/api/entry", {"date": self.today.isoformat(), "note": "\udfff"}),
            ("/api/period/archive", {"name": "\ud800"}),
        ):
            with self.subTest(path=path), self.assertRaises(HTTPError) as error:
                self.post(path, payload)
            self.assertEqual(error.exception.code, 400)
            with error.exception as response:
                self.assertIn("incomplete Unicode", json.load(response)["error"])
        with self.post("/api/settings", {"name": "\u0085 Alex \u0085"}) as response:
            self.assertEqual(json.load(response)["settings"]["name"], "Alex")

    def test_backfill_is_marked_late_and_computed_calorie_key_is_rejected(self):
        today = self.today.isoformat()
        with self.post("/api/entry", {"date": today, "weight": 80}) as response:
            response.read()
        self.today += timedelta(days=1)
        with self.post("/api/entry", {"date": today, "weight": 79}) as response:
            self.assertEqual(json.load(response)["entries"][0]["entered_late"], 1)
        with self.post(
            "/api/entry", {"date": (self.today - timedelta(days=5)).isoformat(), "weight": 78}
        ) as response:
            self.assertEqual(json.load(response)["entries"][0]["entered_late"], 1)
        self.assert_rejected("/api/entry", {"date": self.today.isoformat(), "calories": 2000}, 400)
        self.assert_rejected(
            "/api/restore", {"format": "leanplan", "version": 1, "entries": []}, 404
        )
        self.assertEqual(self.store.entries()[-1]["weight"], 79)

    def test_delete_specific_past_day_and_clear_all_require_explicit_action(self):
        yesterday = self.today.isoformat()
        with self.post("/api/entry", {"date": yesterday, "weight": 80}) as response:
            response.read()
        self.today += timedelta(days=1)
        with self.post("/api/entry", {"date": self.today.isoformat(), "weight": 79}) as response:
            response.read()
        with self.post("/api/delete", {"date": yesterday}) as response:
            self.assertEqual(len(json.load(response)["entries"]), 1)
        self.assert_rejected("/api/history/clear", {}, 400)
        self.assertEqual(len(self.store.entries()), 1)
        with self.post("/api/history/clear", {"confirmation": "CLEAR"}) as response:
            self.assertEqual(json.load(response)["entries"], [])

    def test_tokens_cross_origin_and_private_routes_are_protected(self):
        for headers in (
            {"Content-Type": "application/json"},
            {"X-Leanplan-Token": self.token, "Origin": "https://other.example"},
        ):
            with self.assertRaises(HTTPError) as error:
                self.post("/api/entry", {"date": self.today.isoformat(), "weight": 80}, headers)
            self.assertEqual(error.exception.code, 403)
            error.exception.close()

        for path in ("/data/leanplan.sqlite3", "/app.py", "/../app.py"):
            with self.assertRaises(HTTPError) as error:
                urlopen(self.url + path)
            self.assertEqual(error.exception.code, 404)
            error.exception.close()

    def test_unicode_token_and_nonfinite_json_are_rejected_cleanly(self):
        with self.assertRaises(HTTPError) as error:
            self.post(
                "/api/entry",
                {"date": self.today.isoformat(), "protein": 150},
                {"X-Leanplan-Token": "ÿ"},
            )
        self.assertEqual(error.exception.code, 403)
        error.exception.close()
        for value in (float("nan"), float("inf"), -float("inf")):
            self.assert_rejected(
                "/api/entry",
                {"date": self.today.isoformat(), "protein": 150, "unknown": value},
                400,
            )
        self.assertEqual(self.store.entries(), [])

    def test_archive_ids_modules_head_and_encoded_traversal(self):
        for value in ("-1", "1.1", "true", str(2**63), "9" * 1000):
            with self.assertRaises(HTTPError) as error:
                urlopen(self.url + "/api/archives/" + value)
            self.assertEqual(error.exception.code, 404)
            error.exception.close()
        with urlopen(self.url + "/js/domain/model.js") as response:
            self.assertIn("JournalModel", response.read().decode())
            self.assertIn("javascript", response.headers["Content-Type"])
        with urlopen(Request(self.url + "/app.js", method="HEAD")) as response:
            self.assertEqual(response.read(), b"")
            self.assertGreater(int(response.headers["Content-Length"]), 0)
        with self.assertRaises(HTTPError) as error:
            urlopen(self.url + "/js/%2e%2e/%2e%2e/app.py")
        self.assertEqual(error.exception.code, 404)
        error.exception.close()

    def test_shipped_modules_use_browser_types_despite_local_file_associations(self):
        with patch("mimetypes.guess_type", return_value=("text/plain", None)):
            for path, mime in (
                ("/", "text/html"),
                ("/style.css", "text/css"),
                ("/app.js", "text/javascript"),
                ("/js/ui/pages.js", "text/javascript"),
                ("/icon.svg", "image/svg+xml"),
            ):
                with self.subTest(path=path), urlopen(self.url + path) as response:
                    self.assertEqual(response.headers.get_content_type(), mime)

    def test_incomplete_request_does_not_apply_valid_partial_json(self):
        raw = json.dumps({"date": self.today.isoformat(), "protein": 150}).encode()
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=2)
        try:
            connection.request(
                "POST",
                "/api/entry",
                body=raw,
                headers={"X-Leanplan-Token": self.token, "Content-Length": str(len(raw) + 10)},
            )
            connection.sock.shutdown(socket.SHUT_WR)
            response = connection.getresponse()
            self.assertEqual(response.status, 400)
            response.read()
        finally:
            connection.close()
        self.assertEqual(self.store.entries(), [])

    def test_old_journal_generation_cannot_write_after_clear(self):
        old_id = self.store.state()["journal_id"]
        self.store.clear_history()
        headers = {"X-Leanplan-Token": self.token, "X-Leanplan-Journal": old_id}
        with self.assertRaises(HTTPError) as error:
            self.post("/api/entry", {"date": self.today.isoformat(), "protein": 150}, headers)
        self.assertEqual(error.exception.code, 409)
        error.exception.close()
        self.assertEqual(self.store.entries(), [])

    def test_old_calculation_contract_is_rejected_before_writing(self):
        with self.assertRaises(HTTPError) as error:
            self.post(
                "/api/entry",
                {"date": self.today.isoformat(), "protein": 150},
                {"X-Leanplan-Token": self.token, "X-Leanplan-Model": "outdated"},
            )
        self.assertEqual(error.exception.code, 409)
        error.exception.close()
        self.assertEqual(self.store.entries(), [])

    def test_archive_routes_preserve_today_and_export_the_selected_period(self):
        yesterday = (self.today - timedelta(days=1)).isoformat()
        macros = {"protein": 150, "fat": 60, "carbs": 200}
        self.store.save_entry({"date": yesterday, "weight": 80, **macros})
        self.store.save_entry({"date": self.today.isoformat(), **macros})
        self.assert_rejected("/api/period/archive", {"name": ""}, 400)
        with self.post("/api/period/archive", {"name": "Cut"}) as response:
            current = json.load(response)
        self.assertEqual(len(current["entries"]), 1)
        self.assertEqual(current["entries"][0]["date"], self.today.isoformat())
        archive_id = current["archives"][0]["id"]
        with urlopen(self.url + f"/api/archives/{archive_id}") as response:
            archive = json.load(response)
        self.assertEqual(archive["entries"][0]["date"], yesterday)
        self.assertTrue(archive["read_only"])
        with urlopen(self.url + f"/api/export/csv?archive={archive_id}") as response:
            rows = list(csv.reader(StringIO(response.read().decode("utf-8-sig")), delimiter=";"))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][0], yesterday)
        with urlopen(self.url + "/api/export/json") as response:
            exported = json.load(response)
        self.assertEqual(len(exported["archives"]), 1)
        self.assert_rejected("/api/entry", {"date": yesterday, "weight": 75}, 400)
        with self.assertRaises(HTTPError) as error:
            urlopen(self.url + "/api/archives/9999")
        self.assertEqual(error.exception.code, 404)
        error.exception.close()


if __name__ == "__main__":
    unittest.main()
