"""Minimal authenticated bridge from VPS event counts to Alertmanager."""

import datetime
import hmac
import http.client
import json
import re
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

TOKEN_PATH = "/run/secrets/gateway/token"
UPSTREAM_HOST = "kube-prometheus-stack-alertmanager.monitoring.svc.cluster.local"
UPSTREAM_PORT = 9093
UPSTREAM_PATH = "/api/v2/alerts"
MAX_BODY = 256
EVENTS = {
    "new_bans": ("VPSNewBans", "New bans on OVH VPS"),
    "wizarr_post_404": ("VPSWizarrPost404", "Wizarr POST 404s on OVH VPS"),
    "quickconnect_post_404": ("VPSQuickConnectPost404", "QuickConnect POST 404s on OVH VPS"),
    "delivery_test": ("VPSAlertDeliveryTest", "OVH VPS alert delivery test"),
}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def valid_event(data, now):
    if not isinstance(data, dict) or set(data) != {"event", "count", "window_end"}:
        return False
    event, count, end = data["event"], data["count"], data["window_end"]
    if not isinstance(event, str) or event not in EVENTS:
        return False
    if type(count) is not int or not 1 <= count <= 1000000:
        return False
    if type(end) is not int or end not in {int((now - 60) // 300) * 300, int((now + 60) // 300) * 300}:
        return False
    if event in ("wizarr_post_404", "quickconnect_post_404") and count < 5:
        return False
    return event != "delivery_test" or count == 1


def timestamp(seconds):
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def send_alert(data, now):
    name, summary = EVENTS[data["event"]]
    alert = [{
        "labels": {"alertname": name, "namespace": "monitoring", "instance": "ovh-vps", "window_end": str(data["window_end"])},
        "annotations": {"summary": summary, "count": str(data["count"])},
        "startsAt": timestamp(now),
        "endsAt": timestamp(now + 240),
    }]
    connection = http.client.HTTPConnection(UPSTREAM_HOST, UPSTREAM_PORT, timeout=3)
    try:
        connection.request("POST", UPSTREAM_PATH, json.dumps(alert, separators=(",", ":")).encode(), {"Content-Type": "application/json"})
        response = connection.getresponse()
        return 200 <= response.status < 300
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


class GatewayServer(HTTPServer):
    def __init__(self, address, handler_class=None):
        super().__init__(address, handler_class or GatewayHandler)
        self.delivered = set()

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(3)
        return sock, address

    def handle_error(self, request, client_address):
        # Never print request data or client details on connection errors.
        pass


class GatewayHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def respond(self, status):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def headers_valid(self):
        names = [name.lower() for name in self.headers.keys()]
        return len(names) == len(set(names)) and "transfer-encoding" not in names

    def do_GET(self):
        self.respond(204 if self.path == "/health" and self.headers_valid() else 404)

    def do_POST(self):
        if self.path != "/v1/events":
            self.respond(404)
            return
        if not self.headers_valid():
            self.respond(400)
            return
        try:
            with open(TOKEN_PATH, "rb") as token_file:
                token = token_file.read(66)
            if not re.fullmatch(rb"[0-9a-f]{64}", token):
                self.respond(503)
                return
            authorization = self.headers.get("Authorization", "").encode("ascii")
        except (OSError, UnicodeError):
            self.respond(503)
            return
        if not hmac.compare_digest(authorization, b"Bearer " + token):
            self.respond(401)
            return
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,3}", length) or not 1 <= int(length) <= MAX_BODY or self.headers.get("Content-Type", "").lower() != "application/json":
            self.respond(400)
            return
        try:
            body = self.rfile.read(int(length))
            if len(body) != int(length):
                raise ValueError("short body")
            data = json.loads(body, object_pairs_hook=unique_object)
        except (ValueError, UnicodeError, OSError):
            self.respond(400)
            return
        now = time.time()
        if not valid_event(data, now):
            self.respond(400)
            return
        valid_windows = {int((now - 60) // 300) * 300, int((now + 60) // 300) * 300}
        self.server.delivered = {key for key in self.server.delivered if key[1] in valid_windows}
        key = (data["event"], data["window_end"])
        if key in self.server.delivered:
            self.respond(204)
        elif send_alert(data, now):
            self.server.delivered.add(key)
            self.respond(204)
        else:
            self.respond(502)

    def do_HEAD(self):
        self.respond(404)

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD


if __name__ == "__main__":
    GatewayServer(("0.0.0.0", 8080)).serve_forever()
