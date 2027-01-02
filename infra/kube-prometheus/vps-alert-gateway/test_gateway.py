import contextlib
import datetime
import http.client
import importlib.util
import io
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

import gateway


class Upstream(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.requests.append((self.path, dict(self.headers), json.loads(body)))
        self.send_response(self.server.status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


class GatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.token_path = os.path.join(cls.tmp.name, "token")
        with open(cls.token_path, "w", encoding="ascii") as token:
            token.write("a" * 64)
        cls.upstream = HTTPServer(("127.0.0.1", 0), Upstream)
        cls.server = gateway.GatewayServer(("127.0.0.1", 0))
        cls.patches = [
            patch.object(gateway, "TOKEN_PATH", cls.token_path),
            patch.object(gateway, "UPSTREAM_HOST", "127.0.0.1"),
            patch.object(gateway, "UPSTREAM_PORT", cls.upstream.server_port),
            patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:1", "HTTP_PROXY": "http://127.0.0.1:1"}),
        ]
        for item in cls.patches:
            item.start()
        for server in (cls.upstream, cls.server):
            threading.Thread(target=server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        for server in (cls.server, cls.upstream):
            server.shutdown()
            server.server_close()
        for item in reversed(cls.patches):
            item.stop()
        cls.tmp.cleanup()

    def setUp(self):
        self.server.delivered.clear()
        self.upstream.requests = []
        self.upstream.status = 200

    def request(self, method="POST", path="/v1/events", body=None, headers=None):
        if body is None:
            body = json.dumps({"event": "new_bans", "count": 2, "window_end": int(time.time() // 300) * 300})
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        connection.request(method, path, body, headers or {"Authorization": "Bearer " + "a" * 64, "Content-Type": "application/json"})
        response = connection.getresponse()
        status = response.status
        response.read()
        connection.close()
        return status

    def test_delivery_duplicate_and_privacy(self):
        with contextlib.redirect_stderr(io.StringIO()) as logs:
            self.assertEqual(self.request(), 204)
            self.assertEqual(self.request(), 204)
        self.assertEqual(logs.getvalue(), "")
        self.assertEqual(len(self.upstream.requests), 1)
        path, headers, alerts = self.upstream.requests[0]
        self.assertEqual(path, "/api/v2/alerts")
        self.assertNotIn("Authorization", headers)
        alert = alerts[0]
        self.assertEqual(alert["labels"]["instance"], "ovh-vps")
        self.assertEqual(alert["labels"]["namespace"], "monitoring")
        self.assertEqual(alert["annotations"]["count"], "2")
        start = datetime.datetime.fromisoformat(alert["startsAt"])
        end = datetime.datetime.fromisoformat(alert["endsAt"])
        self.assertEqual((end - start).total_seconds(), 240)

    def test_retry_and_redirect(self):
        for status in (500, 302):
            self.upstream.status = status
            self.assertEqual(self.request(), 502)
        self.upstream.status = 200
        self.assertEqual(self.request(), 204)
        self.assertEqual(len(self.upstream.requests), 3)

    def test_routes_and_auth(self):
        self.assertEqual(self.request("GET", "/health"), 204)
        self.assertEqual(self.request("GET", "/v1/events"), 404)
        self.assertEqual(self.request("POST", "/health"), 404)
        self.assertEqual(self.request("PUT"), 404)
        self.assertEqual(self.request(headers={"Authorization": "Bearer wrong", "Content-Type": "application/json"}), 401)
        self.assertEqual(len(self.upstream.requests), 0)

    def test_schema(self):
        end = int(time.time() // 300) * 300
        cases = [
            {"event": "new_bans", "count": True, "window_end": end},
            {"event": "new_bans", "count": 1000001, "window_end": end},
            {"event": "new_bans", "count": 1, "window_end": end - 600},
            {"event": "new_bans", "count": 1, "window_end": end + 1},
            {"event": "wizarr_post_404", "count": 4, "window_end": end},
            {"event": "quickconnect_post_404", "count": 4, "window_end": end},
            {"event": "delivery_test", "count": 2, "window_end": end},
            {"event": "other", "count": 1, "window_end": end},
            {"event": "new_bans", "count": 1, "window_end": end, "extra": "private"},
        ]
        for case in cases:
            with self.subTest(case=case):
                self.assertEqual(self.request(body=json.dumps(case)), 400)
        self.assertEqual(self.request(body='{"event":"new_bans","event":"new_bans","count":1,"window_end":0}'), 400)
        self.assertEqual(len(self.upstream.requests), 0)

    def test_all_types_and_window_identity(self):
        end = int(time.time() // 300) * 300
        for event in gateway.EVENTS:
            count = 5 if event.endswith("404") else 1
            self.assertEqual(self.request(body=json.dumps({"event": event, "count": count, "window_end": end})), 204)
        labels = [request[2][0]["labels"] for request in self.upstream.requests]
        self.assertEqual(len({label["alertname"] for label in labels}), 4)
        self.assertTrue(all(label["window_end"] == str(end) for label in labels))
        self.assertTrue(gateway.valid_event({"event": "new_bans", "count": 1, "window_end": end - 300}, end + 30))
        self.assertFalse(gateway.valid_event({"event": "new_bans", "count": 1, "window_end": end - 300}, end + 61))

    def test_real_sender_to_gateway(self):
        sender_path = Path(__file__).resolve().parents[3] / "ansible/vps-handler/notify.py"
        spec = importlib.util.spec_from_file_location("vps_notify", sender_path)
        sender = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sender)
        end = int(time.time() // 300) * 300
        with patch.object(sender, "ENDPOINT", f"http://127.0.0.1:{self.server.server_port}/v1/events"), \
             patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": self.tmp.name}):
            credential = Path(self.tmp.name) / "VPS_ALERT_GATEWAY_TOKEN"
            credential.write_text("a" * 64, encoding="ascii")
            sender.send(sender.token_from_credential(), {
                "new_bans": 2, "wizarr_post_404": 5, "quickconnect_post_404": 6,
            }, end)
            sender.send_event(sender.token_from_credential(), "delivery_test", 1, end)
        self.assertEqual(len(self.upstream.requests), 4)
        expected = {
            gateway.EVENTS[event][0]
            for event in ("new_bans", "wizarr_post_404", "quickconnect_post_404", "delivery_test")
        }
        self.assertEqual({request[2][0]["labels"]["alertname"] for request in self.upstream.requests}, expected)
        for path, headers, alerts in self.upstream.requests:
            self.assertEqual(path, "/api/v2/alerts")
            self.assertNotIn("Authorization", headers)
            self.assertEqual(alerts[0]["labels"]["window_end"], str(end))

    def test_duplicate_headers(self):
        with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=5) as connection:
            connection.sendall(b"POST /v1/events HTTP/1.1\r\nHost: localhost\r\nAuthorization: x\r\nAuthorization: y\r\nContent-Length: 0\r\n\r\n")
            self.assertIn(b" 400 ", connection.recv(1024))
        self.assertEqual(len(self.upstream.requests), 0)


if __name__ == "__main__":
    unittest.main()
