#!/usr/bin/python3
"""Aggregate completed five-minute security windows without exporting records."""
import datetime as dt
import argparse
import fcntl
import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path("/var/lib/vps-handler")
LOGS = Path("/var/log")
WINDOW = 300
THRESHOLD = 5
MAX_BYTES = 4 * 1024 * 1024
MAX_EXPANDED = 16 * 1024 * 1024
BAN = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} fail2ban\.actions\s+\[\d+\]:\s+NOTICE\s+\[[^\]]+\] Ban \S+\s*$")


def lines(path):
    """Read at most a bounded tail; ignore incomplete boundary records."""
    with path.open("rb") as raw:
        if path.suffix == ".gz":
            if os.fstat(raw.fileno()).st_size > MAX_BYTES:
                raise ValueError("compressed log too large")
            tail = bytearray()
            expanded = 0
            with gzip.GzipFile(fileobj=raw) as source:
                while chunk := source.read(65536):
                    expanded += len(chunk)
                    if expanded > MAX_EXPANDED:
                        raise ValueError("expanded log too large")
                    tail.extend(chunk)
                    if len(tail) > MAX_BYTES:
                        del tail[:-MAX_BYTES]
            data = bytes(tail)
            truncated = expanded > MAX_BYTES
        else:
            size = os.fstat(raw.fileno()).st_size
            truncated = size > MAX_BYTES
            raw.seek(max(0, size - MAX_BYTES))
            data = raw.read(MAX_BYTES)
    if truncated:
        _, separator, data = data.partition(b"\n")
        if not separator:
            return
    if data and not data.endswith(b"\n"):
        data = data.rpartition(b"\n")[0]
    yield from data.decode("utf-8", errors="replace").splitlines()


def aggregate(start, end, logs=LOGS, errors=None):
    counts = {"new_bans": 0, "wizarr_post_404": 0, "quickconnect_post_404": 0}
    errors = errors if errors is not None else []

    def process(path, key):
        try:
            if not path.exists():
                return
            # Files last modified before the window cannot contain new records
            # under ordinary append/rotation; do not repeatedly scan archives.
            if path.stat().st_mtime < start:
                return
            for line in lines(path):
                if key == "new_bans":
                    if BAN.fullmatch(line.rstrip()):
                        try:
                            stamp = dt.datetime.strptime(line[:23], "%Y-%m-%d %H:%M:%S,%f").timestamp()
                            counts[key] += start <= stamp < end
                        except ValueError:
                            continue
                    continue
                try:
                    record = json.loads(line)
                    stamp = float(record["ts"])
                    if start <= stamp < end and record["status"] == 404 and record["request"]["method"] == "POST":
                        counts[key] += 1
                except (ValueError, TypeError, KeyError):
                    continue
        except (OSError, ValueError, EOFError):
            errors.append(key)

    for path in (logs / "fail2ban.log", logs / "fail2ban.log.1", logs / "fail2ban.log.2.gz"):
        process(path, "new_bans")
    for name, key in [("uk_wizarr", "wizarr_post_404"), ("uk_jellyfin_quickconnect", "quickconnect_post_404")]:
        directory = logs / "caddy"
        # Caddy uses timestamped archive names and keeps one by default.
        paths = [directory / (name + ".log"), *sorted(directory.glob(name + "-*.log.gz"), reverse=True)[:2]]
        for path in paths:
            process(path, key)
    return counts


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


ENDPOINT = "https://vps-alerts.ratfish-company.ts.net/v1/events"
EVENTS = {"new_bans", "wizarr_post_404", "quickconnect_post_404", "delivery_test"}


def token_from_credential():
    directory = os.environ.get("CREDENTIALS_DIRECTORY")
    if not directory:
        raise ValueError("missing credential directory")
    token = (Path(directory) / "VPS_ALERT_GATEWAY_TOKEN").read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{64}", token):
        raise ValueError("invalid credential")
    return token


def send_event(token, event, count, end):
    if not re.fullmatch(r"[0-9a-f]{64}", token):
        raise ValueError("invalid credential")
    if event not in EVENTS or type(count) is not int or not 1 <= count <= 1000000 or type(end) is not int or end < 0 or end % WINDOW:
        raise ValueError("invalid event")
    body = json.dumps({"event": event, "count": count, "window_end": end}).encode()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    for attempt in range(3):
        try:
            request = urllib.request.Request(ENDPOINT, data=body, headers={"Content-Type": "application/json", "Authorization": "Bearer " + token}, method="POST")
            with opener.open(request, timeout=10) as response:
                if response.status == 204:
                    return
        except (OSError, ValueError, urllib.error.HTTPError):
            pass
        if attempt < 2:
            time.sleep(2 ** attempt)
    raise RuntimeError("delivery failed")


def send(token, counts, end):
    for key, count in counts.items():
        if key not in EVENTS - {"delivery_test"}:
            raise ValueError("invalid event")
        if count >= (1 if key == "new_bans" else THRESHOLD):
            send_event(token, key, min(count, 1000000), end)


def delivery_test():
    send_event(token_from_credential(), "delivery_test", 1, int(time.time()) // WINDOW * WINDOW)


def main():
    os.umask(0o077)
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (ROOT / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        now = int(time.time()) // WINDOW * WINDOW
        state = ROOT / "last-window"
        if not state.exists():
            state.write_text(str(now), encoding="ascii")
            return
        start = int(state.read_text(encoding="ascii"))
        if start >= now:
            return
        # Deliberately drop old windows after downtime instead of replaying a flood.
        start = max(start, now - WINDOW)
        try:
            errors = []
            counts = aggregate(start, now, errors=errors)
            if errors:
                with (ROOT / "failure-journal").open("a", encoding="ascii") as journal:
                    journal.write(f"{int(time.time())} input failure\n")
            send(token_from_credential(), counts, now)
        except Exception:
            # Never record exceptions: HTTP and parsing errors can contain secrets.
            with (ROOT / "failure-journal").open("a", encoding="ascii") as journal:
                journal.write(f"{int(time.time())} notification or input failure\n")
        finally:
            temporary = ROOT / "last-window.tmp"
            temporary.write_text(str(now), encoding="ascii")
            os.replace(temporary, state)


if __name__ == "__main__":
    try:
        parser = argparse.ArgumentParser()
        parser.add_argument("--test", action="store_true")
        args = parser.parse_args()
        if args.test:
            delivery_test()
        else:
            main()
    except Exception:
        # Avoid leaking endpoint, paths or input data to the system journal.
        sys.exit(1)
