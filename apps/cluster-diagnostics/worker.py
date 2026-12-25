import datetime
import json
import os
import re
import ssl
import urllib.error
import urllib.request
from pathlib import Path

SA = Path("/var/run/secrets/kubernetes.io/serviceaccount")
NAMESPACES = {"opencode", "media-server", "hermes-agent", "flux-system"}
GITHUB = "https://api.github.com/repos/Tomythical/homelab-diagnostics"
REQUEST = re.compile(r"/diag ([a-z0-9-]{1,63}) ([a-z0-9-]{1,63}) (status|events|metrics)")
OWNER_ID = 67245399


def api(base, path, token, *, method="GET", body=None, context=None):
    payload = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        base + path, data=payload, method=method,
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                 "Accept": "application/json", "User-Agent": "homelab-diagnostics"},
    )
    with urllib.request.urlopen(req, timeout=5, context=context) as response:
        return json.loads(response.read())


def field(value):
    # Publish identifiers and status codes only. Omit free-form messages.
    if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_.:/-]{1,120}", value):
        return value
    return "-"


def matches(name, app):
    return name == app or name.startswith(app + "-")


def query(check, namespace, app, kube):
    paths = {
        "status": [
            ("/apis/apps/v1", "deployments"), ("/apis/apps/v1", "statefulsets"),
            ("/api/v1", "pods"), ("/api/v1", "services"), ("/api/v1", "persistentvolumeclaims"),
            ("/apis/discovery.k8s.io/v1", "endpointslices"),
            ("/apis/networking.k8s.io/v1", "ingresses"),
            ("/apis/external-secrets.io/v1", "externalsecrets"),
            ("/apis/kustomize.toolkit.fluxcd.io/v1", "kustomizations"),
            ("/apis/helm.toolkit.fluxcd.io/v2", "helmreleases"),
        ],
        "events": [("/api/v1", "events")],
        "metrics": [("/apis/metrics.k8s.io/v1beta1", "pods")],
    }
    lines = []
    for root, resource in paths[check]:
        try:
            data = kube(f"{root}/namespaces/{namespace}/{resource}?limit=200")
        except urllib.error.HTTPError as error:
            lines.append(f"{resource}: API returned HTTP {error.code}")
            continue
        except (TimeoutError, urllib.error.URLError):
            lines.append(f"{resource}: Kubernetes API unavailable")
            continue
        if data.get("metadata", {}).get("continue"):
            lines.append(f"{resource}: results limited to the first 200 items")
        for item in data.get("items", []):
            meta = item.get("metadata", {})
            name = meta.get("name", "")
            target = item.get("involvedObject", {}).get("name", name)
            if not matches(target, app):
                continue
            status = item.get("status", {})
            if check == "events":
                lines.append(f"{field(target)} {field(item.get('type'))} {field(item.get('reason'))}"
                             f" count={item.get('count', 1)} at={field(item.get('lastTimestamp') or meta.get('creationTimestamp'))}")
                continue
            if check == "metrics":
                for container in item.get("containers", []):
                    usage = container.get("usage", {})
                    lines.append(f"{field(name)}/{field(container.get('name'))}"
                                 f" cpu={field(usage.get('cpu'))} memory={field(usage.get('memory'))}")
                continue
            details = []
            for key in ("replicas", "readyReplicas", "updatedReplicas", "availableReplicas"):
                if isinstance(status.get(key), int):
                    details.append(f"{key}={status[key]}")
            for key in ("phase", "reason"):
                if status.get(key):
                    details.append(f"{key}={field(status[key])}")
            for cond in status.get("conditions", []):
                details.append(f"{field(cond.get('type'))}={field(cond.get('status'))}({field(cond.get('reason'))})")
            for state in status.get("containerStatuses", []) + status.get("initContainerStatuses", []):
                current = state.get("state", {})
                previous = state.get("lastState", {}).get("terminated", {})
                reason = current.get("waiting", {}).get("reason") or current.get("terminated", {}).get("reason")
                details.append(f"{field(state.get('name'))}: ready={state.get('ready') is True}"
                               f" restarts={state.get('restartCount', 0)} reason={field(reason)}"
                               f" lastExit={field(previous.get('reason'))}")
            if resource == "endpointslices":
                details.append(f"readyEndpoints={sum(e.get('conditions', {}).get('ready') is True for e in item.get('endpoints', []))}")
            if resource == "ingresses":
                details.append(f"addressAssigned={bool(status.get('loadBalancer', {}).get('ingress'))}")
            lines.append(f"{resource}/{field(name)} " + " ".join(details))
    return lines


def main():
    def gh(path, **kwargs):
        return api(GITHUB, path, os.environ["GITHUB_DIAGNOSTICS_TOKEN"], **kwargs)

    tls = ssl.create_default_context(cafile=str(SA / "ca.crt"))

    def kube(path):
        return api("https://kubernetes.default.svc", path, (SA / "token").read_text().strip(), context=tls)

    if not os.environ.get("GITHUB_DIAGNOSTICS_TOKEN"):
        print("Waiting for the diagnostics GitHub credential")
        return
    info = gh("")
    if info.get("private") is not True or info.get("full_name", "").lower() != "tomythical/homelab-diagnostics":
        raise RuntimeError("Expected the dedicated private diagnostics repository")
    issues = gh("/issues?state=open&sort=created&direction=desc&per_page=50")
    processed = 0
    for issue in reversed(issues):
        if issue.get("pull_request") or issue.get("user", {}).get("id") != OWNER_ID:
            continue
        match = REQUEST.fullmatch(issue.get("title", ""))
        if not match or match[1] not in NAMESPACES:
            continue
        number = int(issue["number"])
        path = f"/issues/{number}"
        # If closing failed after posting, retry closing without publishing twice.
        comments = gh(path + "/comments?per_page=100")
        if not any(c.get("user", {}).get("id") == OWNER_ID
                   and c.get("body", "").startswith("<!-- cluster-diagnostics-result -->") for c in comments):
            lines = query(match[3], match[1], match[2], kube)
            timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            limit = 120
            output = "\n".join(lines[:limit])[:45000] or "No matching resources in this check."
            suffix = "\nResults truncated." if len(lines) > limit or len(output) >= 45000 else ""
            gh(path + "/comments", method="POST", body={
                "body": f"<!-- cluster-diagnostics-result -->\nCollected {timestamp}\n\n```text\n{output}{suffix}\n```",
            })
        gh(path, method="PATCH", body={"state": "closed"})
        processed += 1
        if processed >= 2:
            break


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as error:
        raise SystemExit(f"Diagnostics API returned HTTP {error.code}") from None
    except (TimeoutError, urllib.error.URLError):
        raise SystemExit("Diagnostics API unavailable") from None
