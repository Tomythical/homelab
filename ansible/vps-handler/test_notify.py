import datetime
import gzip
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("notify", Path(__file__).with_name("notify.py"))
notify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notify)


class NotifyTests(unittest.TestCase):
    def test_aggregate_filters_and_never_exports_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "caddy").mkdir()
            stamp = datetime.datetime(2026, 1, 2, 12, 0, 0)
            start = stamp.timestamp()
            (root / "fail2ban.log").write_text(
                "2026-01-02 12:00:00,000 fail2ban.actions [123]: NOTICE [jellyfin] Ban 192.0.2.9\n"
                "2026-01-02 12:00:00,000 fail2ban.actions [123]: NOTICE [jellyfin] Unban 192.0.2.9\n"
            )
            record = {"ts": start, "status": 404, "request": {"method": "POST", "remote_ip": "192.0.2.9", "uri": "/secret"}}
            (root / "caddy" / "uk_wizarr.log").write_text((json.dumps(record) + "\n") * 5 + "bad json\n")
            record["request"]["method"] = "GET"
            (root / "caddy" / "uk_jellyfin_quickconnect.log").write_text(json.dumps(record))
            result = notify.aggregate(start, start + 300, root)
            self.assertEqual(result, {"new_bans": 1, "wizarr_post_404": 5, "quickconnect_post_404": 0})
            self.assertNotIn("192.0.2.9", json.dumps(result))

    def test_send_sanitized_and_threshold(self):
        class Response:
            status = 204
            def __enter__(self): return self
            def __exit__(self, *args): pass
        class Opener:
            def open(self, request, timeout):
                data = json.loads(request.data)
                self_test.assertEqual(set(data), {"event", "count", "window_end"})
                self_test.assertIn(data["event"], ["new_bans", "wizarr_post_404"])
                self_test.assertEqual(data["window_end"], 300)
                self_test.assertEqual(request.full_url, notify.ENDPOINT)
                self_test.assertEqual(request.get_header("Authorization"), "Bearer " + "a" * 64)
                self_test.assertNotIn("https://", request.data.decode())
                seen.append(data)
                return Response()
        self_test = self
        seen = []
        with patch.object(notify.urllib.request, "build_opener", return_value=Opener()):
            notify.send("a" * 64, {"new_bans": 1, "wizarr_post_404": 5, "quickconnect_post_404": 4}, 300)
        self.assertEqual([x["event"] for x in seen], ["new_bans", "wizarr_post_404"])

    def test_validation_and_redirect_disabled(self):
        with self.assertRaises(ValueError):
            notify.send_event("bad", "new_bans", 1, 300)
        with self.assertRaises(ValueError):
            notify.send_event("a" * 64, "new_bans", 1, 301)
        with self.assertRaises(ValueError):
            notify.send_event("a" * 64, "unknown", 1, 300)
        with self.assertRaises(ValueError):
            notify.send_event("a" * 64, "new_bans", 1000001, 300)
        self.assertIsNone(notify.NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.invalid"))

    def test_retries_bounded(self):
        class Opener:
            def open(self, request, timeout):
                raise OSError("sensitive")
        with patch.object(notify.urllib.request, "build_opener", return_value=Opener()), patch.object(notify.time, "sleep") as sleep:
            with self.assertRaises(RuntimeError):
                notify.send("a" * 64, {"new_bans": 1}, 300)
            self.assertEqual(sleep.call_count, 2)

    def test_delivery_test_has_no_state_changes(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(notify, "ROOT", Path(tmp)), \
             patch.object(notify.time, "time", return_value=637), \
             patch.object(notify, "token_from_credential", return_value="a" * 64), \
             patch.object(notify, "send_event") as send:
            notify.delivery_test()
            send.assert_called_once_with("a" * 64, "delivery_test", 1, 600)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_only_204_succeeds(self):
        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): pass
        class Opener:
            def open(self, request, timeout): return Response()
        with patch.object(notify.urllib.request, "build_opener", return_value=Opener()), \
             patch.object(notify.time, "sleep"):
            with self.assertRaises(RuntimeError):
                notify.send_event("a" * 64, "delivery_test", 1, 300)

    def test_window_dedup_and_private_failure(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(notify, "ROOT", Path(tmp)), \
             patch.object(notify.time, "time", return_value=600), \
             patch.object(notify, "aggregate", return_value={"new_bans": 1}), \
             patch.object(notify, "token_from_credential", return_value="a" * 64), \
             patch.object(notify, "send", side_effect=ValueError("secret")) as send:
            (Path(tmp) / "last-window").write_text("300")
            notify.main()
            notify.main()
            self.assertEqual(send.call_count, 1)
            self.assertNotIn("secret", (Path(tmp) / "failure-journal").read_text())
            self.assertEqual((Path(tmp) / "last-window").read_text(), "600")

    def test_oversized_tail_rotated_partial_and_independent_errors(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(notify, "MAX_BYTES", 512):
            root = Path(tmp)
            caddy = root / "caddy"
            caddy.mkdir()
            now = int(notify.time.time())
            record = json.dumps({"ts": now, "status": 404, "request": {"method": "POST"}}) + "\n"
            # The first truncated record and an unfinished final record are ignored.
            (caddy / "uk_wizarr.log").write_text("x" * 700 + "\n" + record * 3 + record.rstrip())
            with gzip.open(caddy / "uk_wizarr-20260101.log.gz", "wt") as rotated:
                rotated.write(record * 2)
            (caddy / "uk_jellyfin_quickconnect.log").write_text(record * 5)
            (root / "fail2ban.log").mkdir()  # Unreadable source must not suppress the others.
            errors = []
            counts = notify.aggregate(now - 1, now + 300, root, errors)
            self.assertEqual(counts["wizarr_post_404"], 5)
            self.assertEqual(counts["quickconnect_post_404"], 5)
            self.assertEqual(errors, ["new_bans"])

    def test_old_archive_not_scanned_and_corrupt_archive_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            caddy = root / "caddy"
            caddy.mkdir()
            now = int(notify.time.time())
            old = caddy / "uk_wizarr-20250101.log.gz"
            old.write_bytes(b"bad gzip")
            os.utime(old, (now - 1000, now - 1000))
            broken = caddy / "uk_jellyfin_quickconnect-20260101.log.gz"
            broken.write_bytes(b"bad gzip")
            record = json.dumps({"ts": now, "status": 404, "request": {"method": "POST"}}) + "\n"
            (caddy / "uk_wizarr.log").write_text(record * 5)
            errors = []
            counts = notify.aggregate(now - 1, now + 300, root, errors)
            self.assertEqual(counts["wizarr_post_404"], 5)
            self.assertEqual(errors, ["quickconnect_post_404"])

    def test_expansion_limit_does_not_suppress_bans(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(notify, "MAX_EXPANDED", 128):
            root = Path(tmp)
            (root / "caddy").mkdir()
            now = int(notify.time.time())
            stamp = datetime.datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S")
            (root / "fail2ban.log.1").write_text(
                f"{stamp},000 fail2ban.actions [123]: NOTICE [jellyfin] Ban 192.0.2.9\n"
            )
            with gzip.open(root / "caddy" / "uk_wizarr-20260101.log.gz", "wb") as archive:
                archive.write(b"x" * 1000)
            errors = []
            counts = notify.aggregate(now - 1, now + 300, root, errors)
            self.assertEqual(counts["new_bans"], 1)
            self.assertEqual(errors, ["wizarr_post_404"])


if __name__ == "__main__":
    unittest.main()
