#!/bin/sh
set -eu
cd "$(dirname "$0")"
network="seerr-gateway-test-$$"
cleanup() {
  result=$?
  if [ "$result" -ne 0 ]; then
    docker logs "$network-gateway" 2>&1 || :
  fi
  docker rm -f "$network-gateway" "$network-backend" "$network-client" >/dev/null 2>&1 || :
  docker network rm "$network" >/dev/null 2>&1 || :
}
trap cleanup EXIT
docker network create "$network" >/dev/null
docker run -d --name "$network-backend" --network "$network" --network-alias seerr.media-server.svc.cluster.local python:3.14-slim python -c '
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
class Handler(BaseHTTPRequestHandler):
    def respond(self):
        self.send_response(200)
        self.send_header("Set-Cookie", "session=abc; Path=/; HttpOnly")
        self.send_header("Set-Cookie", "XSRF-TOKEN=token; Path=/")
        self.end_headers()
        self.wfile.write(json.dumps(dict(self.headers)).encode())
    do_GET = respond
    do_POST = respond
HTTPServer(("0.0.0.0", 80), Handler).serve_forever()
' >/dev/null
docker run -d --name "$network-client" --network "$network" --network-alias ts-seerr-requests-796v5.tailscale.svc.cluster.local python:3.14-slim sleep 300 >/dev/null
docker run -d --name "$network-gateway" --network "$network" -v "$PWD/gateway.cfg:/usr/local/etc/haproxy/haproxy.cfg:ro" haproxy:3.5-alpine >/dev/null
docker exec -i -e TEST_GATEWAY="$network-gateway" "$network-client" python - <<'PY'
import http.client, json, os, time

headers = {"X-Forwarded-For": "100.115.251.76", "X-Seerr-Client-IP": "203.0.113.45"}
def request(path, method="GET", extra=None):
    for attempt in range(30):
        try:
            conn = http.client.HTTPConnection(os.environ["TEST_GATEWAY"], 8080, timeout=3)
            conn.request(method, path, headers={**headers, **(extra or {})})
            response = conn.getresponse()
            status, result_headers, body = response.status, response.getheaders(), response.read()
            if status == 503 and attempt < 29:
                time.sleep(0.2)
                continue
            return status, result_headers, body
        except OSError:
            if attempt == 29:
                raise
            time.sleep(0.2)

status, response_headers, body = request("/api/v1/auth/me", extra={
    "X-Real-IP": "1.2.3.4", "Forwarded": "for=1.2.3.4", "Host": "evil.example",
    "X-API-User": "1", "X-Forwarded-User": "admin", "Authorization": "Bearer fake"
})
assert status == 200, (status, body)
forwarded = {key.lower(): value for key, value in json.loads(body).items()}
assert forwarded["host"] == "requests.tomythical.com"
assert forwarded["x-forwarded-for"] == "203.0.113.45"
assert forwarded["x-forwarded-proto"] == "https"
assert "x-real-ip" not in forwarded and "forwarded" not in forwarded
assert "x-api-user" not in forwarded and "x-forwarded-user" not in forwarded and "authorization" not in forwarded
cookies = [value for name, value in response_headers if name.lower() == "set-cookie"]
assert len(cookies) == 2 and all("; secure" in c.lower() for c in cookies), cookies
for path in ["/settings", "/setup", "/api/v1/user", "/api/v1/settings",
             "/api/v1/auth/plex", "/api/v1/logs", "/api/v1/%73ettings",
             "/api/v1/../settings", "/api/v1/search?apiKey=secret",
             "/api/v1/search?api%4bey=secret"]:
    status, _, _ = request(path)
    assert status == 403, (path, status)
assert request("/search/hello%20world")[0] == 200
assert request("/api/v1/search?query=hello%20world")[0] == 200
for path in ["/api/v1/user/1/quota", "/api/v1/request/count",
             "/api/v1/genres/movie", "/api/v1/languages", "/api/v1/regions",
             "/api/v1/watchproviders/movies", "/api/v1/search/keyword",
             "/imageproxy/tmdb/t/p/w500/poster.jpg", "/logo_full.svg",
             "/site.webmanifest", "/_next/static/chunks/0197kiv54xxt4.js"]:
    assert request(path)[0] == 200, path
assert request("/api/v1/auth/jellyfin", "POST", {"Origin": "https://evil.example"})[0] == 403
assert request("/api/v1/auth/plex", "POST")[0] == 403
assert request("/api/v1/auth/me", extra={"X-Api-Key": "secret"})[0] == 403
assert request("/api/v1/request", "POST")[0] == 200
for attempt in range(11):
    status = request("/api/v1/auth/jellyfin", "POST", {"Origin": "https://requests.tomythical.com"})[0]
    assert status == (200 if attempt < 10 else 429), (attempt, status)
assert request("/api/v1/auth/jellyfin", "POST", {"X-Seerr-Client-IP": "203.0.113.46"})[0] == 200
assert request("/", extra={"X-Forwarded-For": "100.115.251.76, 1.1.1.1"})[0] == 403
conn = http.client.HTTPConnection(os.environ["TEST_GATEWAY"], 8080, timeout=3)
for ip in ["203.0.113.47", "203.0.113.48"]:
    conn.request("POST", "/api/v1/auth/jellyfin", headers={**headers, "X-Seerr-Client-IP": ip})
    response = conn.getresponse()
    assert response.status == 200
    response.read()
conn.close()
print("gateway policy tests passed")
PY
docker exec -i -e TEST_GATEWAY="$network-gateway" "$network-backend" python - <<'PY'
import http.client, os
conn = http.client.HTTPConnection(os.environ["TEST_GATEWAY"], 8080, timeout=3)
conn.request("GET", "/", headers={"X-Forwarded-For": "100.115.251.76",
                                  "X-Seerr-Client-IP": "203.0.113.45"})
assert conn.getresponse().status == 403
print("untrusted source rejected")
PY
