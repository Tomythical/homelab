#!/usr/bin/env python3
"""Read-only checks for an authorized Wizarr HTTPS endpoint.

Example: python3 scripts/wizarr-invite-test.py invite.example.org --resolve 192.0.2.1
Use --valid-code-stdin to supply an invitation code without putting it in argv.
Requests are GET-only, redirects are never followed, and forms are never submitted.
"""

import argparse
import getpass
import html.parser
import http.client
import ipaddress
import re
import secrets
import socket
import ssl
import sys
import warnings
from urllib.parse import urlsplit

MAX_BODY = 2 * 1024 * 1024
DENIED_PATHS = ("/", "/admin", "/dashboard", "/settings", "/api", "/login",
                "/join/example", "/j/example/extra", "/static/../admin",
                "/%61dmin", "/j/%65xample")


class ResolvedHTTPSConnection(http.client.HTTPSConnection):
    """Connect to an override address while verifying the requested hostname."""

    def __init__(self, host, port, address, context):
        super().__init__(host, port, timeout=10, context=context)
        self.address = address

    def connect(self):
        sock = socket.create_connection((self.address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


class PageParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.static_assets = []
        self.forms = []
        self.current_form = None
        self.text = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "link", "img"):
            path = attrs.get("src") or attrs.get("href") or ""
            parsed = urlsplit(path)
            if not parsed.scheme and not parsed.netloc and parsed.path.startswith("/static/"):
                self.static_assets.append(parsed.path)
        if tag == "form":
            self.current_form = []
            self.forms.append(self.current_form)
        elif tag == "input" and self.current_form is not None:
            self.current_form.append(attrs)

    def handle_endtag(self, tag):
        if tag == "form":
            self.current_form = None

    def handle_data(self, data):
        self.text.append(data)


def request(host, port, address, path):
    connection = ResolvedHTTPSConnection(host, port, address or host, ssl.create_default_context())
    try:
        connection.request("GET", path, headers={"Accept": "text/html, */*;q=0.1", "Cache-Control": "no-cache"})
        response = connection.getresponse()
        body = response.read(MAX_BODY + 1)
        if len(body) > MAX_BODY:
            raise ValueError("response exceeds size limit")
        return response.status, response.getheaders(), body
    finally:
        connection.close()


def header_values(headers, name):
    return [value for key, value in headers if key.lower() == name.lower()]


def parse_page(body):
    parser = PageParser()
    parser.feed(body.decode("utf-8", errors="replace"))
    return parser


def safe_cookie(headers):
    for value in header_values(headers, "set-cookie"):
        parts = [part.strip().lower() for part in value.split(";")]
        if "secure" in parts[1:] and "httponly" in parts[1:]:
            return True
    return False


def signup_form(page):
    for fields in page.forms:
        csrf = any((field.get("type") or "").lower() == "hidden" and
                   "csrf" in (field.get("name") or "").lower() and field.get("value")
                   for field in fields)
        identity = any((field.get("name") or "").lower() in
                       ("username", "email", "password") for field in fields)
        if csrf and identity:
            return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="authorized HTTPS hostname (no URL or path)")
    parser.add_argument("--port", type=int, default=443)
    parser.add_argument("--resolve", metavar="IP", help="connect to this IP while verifying host TLS")
    parser.add_argument("--asset", default="/static/css/main.css", help="known public static asset path")
    parser.add_argument("--valid-code-stdin", action="store_true", help="read a valid code privately from stdin")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?", args.host) or not 1 <= args.port <= 65535:
        parser.error("host must be a hostname and port must be between 1 and 65535")
    if args.resolve:
        try:
            ipaddress.ip_address(args.resolve)
        except ValueError:
            parser.error("--resolve must be an IP address")
    if args.asset and (not args.asset.startswith("/static/") or
                       not re.fullmatch(r"/static/[A-Za-z0-9_./-]+", args.asset) or
                       ".." in args.asset.split("/")):
        parser.error("--asset must be a safe /static/ path")

    code = None
    if args.valid_code_stdin:
        try:
            if sys.stdin.isatty():
                with warnings.catch_warnings():
                    warnings.simplefilter("error", getpass.GetPassWarning)
                    code = getpass.getpass("Invitation code: ")
            else:
                code = sys.stdin.readline().rstrip("\r\n")
        except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
            print("FAIL: code input unavailable", file=sys.stderr)
            return 1
        if not code or len(code) > 512 or not re.fullmatch(r"[A-Za-z0-9_-]+", code):
            print("FAIL: invalid code input", file=sys.stderr)
            return 1

    failures = []
    try:
        for path in DENIED_PATHS:
            status, _, _ = request(args.host, args.port, args.resolve, path)
            if status == 404:
                print(f"PASS: edge denied ({path}, HTTP 404)")
            else:
                failures.append(f"edge did not return 404 ({path}, HTTP {status})")

        unknown = secrets.token_urlsafe(32)
        status, _, body = request(args.host, args.port, args.resolve, "/j/" + unknown)
        unknown_page = parse_page(body)
        text = " ".join(unknown_page.text).lower()
        if status in (404, 410) or (status == 200 and re.search(r"\b(invalid|expired|not found|does not exist)\b", text) and not signup_form(unknown_page)):
            print("PASS: unknown invitation rejected")
        else:
            failures.append(f"unknown invitation not demonstrably rejected (HTTP {status})")

        status, _, _ = request(args.host, args.port, args.resolve, args.asset)
        if status == 200:
            print("PASS: static asset available")
        else:
            failures.append(f"static asset unavailable (HTTP {status})")

        if code is not None:
            status, headers, body = request(args.host, args.port, args.resolve, "/j/" + code)
            invite_page = parse_page(body)
            text = " ".join(invite_page.text).lower()
            if status == 200 and signup_form(invite_page) and safe_cookie(headers):
                print("PASS: signup form has CSRF field and secure HttpOnly cookie")
            elif status == 200 and re.search(r"\b(wizard|continue|next|welcome|instructions|setup)\b", text):
                print("INCONCLUSIVE: invitation may require wizard presteps; inspect manually without submitting")
                failures.append("signup form not yet verified")
            else:
                failures.append(f"signup form, CSRF field or secure HttpOnly cookie not verified (HTTP {status})")
    except (OSError, ValueError, http.client.HTTPException) as exc:
        # Exception text can contain request targets, so report only the exception type.
        failures.append(f"request failed ({type(exc).__name__})")

    for failure in failures:
        print("FAIL: " + failure, file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
