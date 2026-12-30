#!/usr/bin/env python3
"""Check the public Jellyfin proxy, optionally including authenticated streaming.

    python3 scripts/jellyfin-proxy-test.py
    python3 scripts/jellyfin-proxy-test.py --item-id ITEM_ID

Set JELLYFIN_TOKEN or JELLYFIN_PROXY_TEST_TOKEN to a non-admin session token.
Without an item ID, an accessible video is selected automatically. Authenticated
checks transfer data for 1, 2 and 4 concurrent clients (10 seconds each by
default); use --duration to adjust the load. Never pass a token on the CLI.
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import hashlib
import http.client
import json
import os
import re
import secrets
import ssl
import sys
import time
import urllib.parse

HOST = "jellyfin.tomythical.com"
ORIGIN = f"https://{HOST}"
TIMEOUT = 15
ID_PATTERN = re.compile(r"^[A-Za-z0-9-]{1,128}$")


def request(path: str, token: str | None = None, headers: dict | None = None):
    """Open a direct, verified HTTPS connection; never follow redirects."""
    connection = http.client.HTTPSConnection(HOST, timeout=TIMEOUT)
    request_headers = dict(headers or {})
    if token:
        request_headers["Authorization"] = f'MediaBrowser Token="{token}"'
    try:
        connection.request("GET", path, headers=request_headers)
        return connection, connection.getresponse()
    except Exception:
        connection.close()
        raise


def get_json(path: str, token: str | None = None) -> dict:
    connection, response = request(path, token, {"Accept": "application/json"})
    try:
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        data = response.read(2_000_001)
        if len(data) > 2_000_000:
            raise ValueError("JSON response too large")
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError("expected JSON object")
        return result
    finally:
        connection.close()


def check_redirect() -> str:
    connection = http.client.HTTPConnection(HOST, timeout=TIMEOUT)
    try:
        connection.request("GET", "/")
        response = connection.getresponse()
        location = response.getheader("Location", "")
        target = urllib.parse.urlsplit(urllib.parse.urljoin(f"http://{HOST}/", location))
        if (response.status not in (301, 302, 303, 307, 308) or not location
                or target.scheme != "https" or target.hostname != HOST
                or target.port not in (None, 443) or target.username is not None
                or target.password is not None):
            raise ValueError("expected redirect to the HTTPS origin")
        return f"HTTP {response.status} to HTTPS origin"
    finally:
        connection.close()


def check_tls() -> str:
    connection = http.client.HTTPSConnection(HOST, timeout=TIMEOUT)
    try:
        connection.connect()  # Default SSL context verifies hostname and validity.
        certificate = connection.sock.getpeercert()
        expires = certificate.get("notAfter")
        if not expires:
            raise ValueError("certificate has no expiry")
        days = (ssl.cert_time_to_seconds(expires) - time.time()) / 86400
        if days <= 0:
            raise ValueError("certificate expired")
        return f"verified; expires in {days:.1f} days ({expires})"
    finally:
        connection.close()


def check_public() -> str:
    data = get_json("/System/Info/Public")
    if not data.get("Id") or not data.get("Version"):
        raise ValueError("public API missing server ID or version")
    return "public server info returned"


def check_anonymous() -> str:
    for path in ("/Items", "/Users", "/System/Info"):
        connection, response = request(path)
        try:
            if response.status not in (401, 403):
                raise ValueError("unexpected anonymous access policy")
        finally:
            connection.close()
    return "library, users and private system info require authentication"


def check_forwarding(token: str) -> str:
    connection, response = request("/System/Endpoint", token, {
        "X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1",
    })
    try:
        if response.status != 200:
            raise ValueError("endpoint check failed")
        endpoint = json.loads(response.read(8192))
        if endpoint.get("IsLocal") is not False or endpoint.get("IsInNetwork") is not False:
            raise ValueError("public client classified as local")
        return "external even with client-supplied loopback headers"
    finally:
        connection.close()


def valid_id(value: object) -> str:
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise ValueError("invalid item or user ID")
    return value


def select_video(token: str, item_id: str | None) -> str:
    if item_id:
        return valid_id(item_id)
    user = get_json("/Users/Me", token)
    user_id = valid_id(user.get("Id"))
    query = urllib.parse.urlencode({
        "Recursive": "true", "IncludeItemTypes": "Movie,Episode,Video",
        "SortBy": "Runtime", "SortOrder": "Descending", "Limit": "25",
        "Fields": "MediaSources",
    })
    result = get_json(f"/Items?userId={user_id}&{query}", token)
    items = result.get("Items")
    if not isinstance(items, list) or not items:
        raise ValueError("no accessible videos found; specify --item-id")
    candidates = [
        (source.get("Size") or 0, valid_id(item["Id"]))
        for item in items for source in (item.get("MediaSources") or [])[:1]
    ]
    if not candidates or max(candidates)[0] < 100_000_000:
        raise ValueError("no large videos found; specify --item-id")
    return max(candidates)[1]


def stream_path(item_id: str) -> str:
    return f"/Videos/{valid_id(item_id)}/stream?static=true"


def check_range(token: str, item_id: str) -> str:
    connection, response = request(stream_path(item_id), token, {"Range": "bytes=0-1023"})
    try:
        content_range = response.getheader("Content-Range", "")
        match = re.fullmatch(r"bytes 0-1023/(\d+)", content_range)
        if response.status != 206 or not match or int(match.group(1)) < 1024:
            raise ValueError("server did not return the requested byte range")
        if len(response.read(1025)) != 1024:
            raise ValueError("byte range body has incorrect length")
        return f"206; total size {int(match.group(1))} bytes"
    finally:
        connection.close()


def check_websocket(token: str) -> str:
    key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
    connection, response = request("/socket", token, headers={
        "Connection": "Upgrade", "Upgrade": "websocket",
        "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": key,
    })
    try:
        expected = base64.b64encode(hashlib.sha1(
            (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")
        ).digest()).decode("ascii")
        if (response.status != 101
                or response.getheader("Upgrade", "").lower() != "websocket"
                or "upgrade" not in [part.strip().lower() for part in
                                     response.getheader("Connection", "").split(",")]
                or response.getheader("Sec-WebSocket-Accept", "") != expected):
            raise ValueError("invalid WebSocket upgrade")
        return "upgrade accepted with Authorization header"
    finally:
        connection.close()


def download(token: str, item_id: str, deadline: float) -> int:
    count = 0
    while time.monotonic() < deadline:
        connection, response = request(stream_path(item_id), token)
        try:
            if response.status != 200:
                raise ValueError(f"download HTTP {response.status}")
            before = count
            while time.monotonic() < deadline:
                chunk = response.read1(65536)
                if not chunk:
                    if count == before or response.length:
                        raise ValueError("empty or truncated stream")
                    break
                count += len(chunk)
        finally:
            connection.close()
    if not count:
        raise ValueError("download returned no data")
    return count


def check_speed(token: str, item_id: str, users: int, duration: int) -> str:
    # A common deadline measures aggregate throughput including connection setup.
    start = time.monotonic()
    deadline = start + duration
    with concurrent.futures.ThreadPoolExecutor(max_workers=users) as pool:
        futures = [pool.submit(download, token, item_id, deadline) for _ in range(users)]
        total = sum(future.result() for future in futures)
    elapsed = time.monotonic() - start
    mbps = total * 8 / elapsed / 1_000_000
    return f"{mbps:.2f} Mbps aggregate ({mbps / 783 * 100:.1f}% of 783 Mbps; {elapsed:.1f}s)"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--item-id", help="accessible video item ID")
    parser.add_argument("--duration", type=int, default=10, help="seconds per concurrency level (1-60)")
    args = parser.parse_args()
    if not 1 <= args.duration <= 60:
        parser.error("--duration must be between 1 and 60")
    if args.item_id and not ID_PATTERN.fullmatch(args.item_id):
        parser.error("--item-id must contain only letters, digits and hyphens")
    token = os.environ.get("JELLYFIN_TOKEN") or os.environ.get("JELLYFIN_PROXY_TEST_TOKEN")
    failures = 0

    def run(name, check):
        nonlocal failures
        try:
            print(f"PASS {name}: {check()}")
            return True
        except Exception as error:
            # Exception text can contain a URL, token, or response body.
            print(f"FAIL {name}: {type(error).__name__}", file=sys.stderr)
            failures += 1
            return False

    run("redirect", check_redirect)
    run("TLS", check_tls)
    run("public API", check_public)
    run("anonymous access", check_anonymous)
    if not token:
        print("SKIP authenticated checks: JELLYFIN_TOKEN not set")
    else:
        run("forwarding", lambda: check_forwarding(token))
        run("WebSocket", lambda: check_websocket(token))
        item = None

        def choose():
            nonlocal item
            item = select_video(token, args.item_id)
            return "video selected"

        if run("video selection", choose):
            if run("byte range", lambda: check_range(token, item)):
                for users in (1, 2, 4):
                    run(f"{users} user download", lambda: check_speed(token, item, users, args.duration))
            else:
                print("SKIP downloads: byte range check failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
