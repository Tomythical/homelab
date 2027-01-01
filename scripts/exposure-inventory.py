#!/usr/bin/env python3
"""Print a normalized, read-only Kubernetes exposure inventory as JSON."""
import argparse
import json
import subprocess
import sys

RESOURCES = ("services", "deployments", "statefulsets", "daemonsets", "jobs", "cronjobs", "pods")


def inventory(documents):
    services, workloads = [], []
    for document in documents:
        for item in document.get("items", []):
            kind = item["kind"]
            metadata = item["metadata"]
            identity = {"namespace": metadata.get("namespace", "default"), "kind": kind, "name": metadata["name"]}
            if kind == "Job":
                for owner in metadata.get("ownerReferences", []):
                    if owner.get("kind") == "CronJob" and owner.get("controller") is True and owner.get("name"):
                        identity["name"] = owner["name"]
                        identity["cronJob"] = owner["name"]
                        break
            spec = item.get("spec", {})
            if kind == "Service":
                if spec.get("type") not in ("NodePort", "LoadBalancer") and not spec.get("externalIPs"):
                    continue
                ports = [{"port": p.get("port"), "protocol": p.get("protocol", "TCP"),
                          "nodePort": p.get("nodePort"), "targetPort": p.get("targetPort")} for p in spec.get("ports", [])]
                services.append({**identity, "type": spec.get("type", "ClusterIP"),
                                 "externalIPs": sorted(spec.get("externalIPs", [])),
                                 "loadBalancerIngress": sorted([entry.get("ip") or entry.get("hostname") for entry in item.get("status", {}).get("loadBalancer", {}).get("ingress", []) if entry.get("ip") or entry.get("hostname")]),
                                 "ports": sorted(ports, key=lambda p: json.dumps(p, sort_keys=True))})
                continue
            if kind == "Pod":
                if metadata.get("ownerReferences"):
                    continue
                podspec = spec
            elif kind == "CronJob":
                podspec = spec.get("jobTemplate", {}).get("spec", {}).get("template", {}).get("spec", {})
            else:
                podspec = spec.get("template", {}).get("spec", {})
            hostports = []
            for category in ("initContainers", "containers"):
                for container in podspec.get(category, []):
                    for port in container.get("ports", []):
                        if port.get("hostPort"):
                            hostports.append({"containerType": category, "container": container["name"],
                                              "hostIP": port.get("hostIP", ""), "hostPort": port["hostPort"],
                                              "containerPort": port.get("containerPort"), "protocol": port.get("protocol", "TCP")})
            paths = [{"volume": v["name"], "path": v["hostPath"].get("path", ""),
                      "type": v["hostPath"].get("type", "")} for v in podspec.get("volumes", []) if "hostPath" in v]
            flags = {key: bool(podspec.get(key, False)) for key in ("hostNetwork", "hostPID", "hostIPC")}
            if any(flags.values()) or hostports or paths:
                workloads.append({**identity, **flags, "hostPorts": sorted(hostports, key=lambda p: json.dumps(p, sort_keys=True)),
                                  "hostPaths": sorted(paths, key=lambda p: json.dumps(p, sort_keys=True))})
    key = lambda x: (x["namespace"], x["kind"], x["name"])
    # Generated Jobs with the same CronJob and exposure are one observation;
    # retain distinct observations when their exposure differs.
    unique_workloads = {json.dumps(w, sort_keys=True): w for w in workloads}
    return {"services": sorted(services, key=key),
            "workloads": sorted(unique_workloads.values(), key=lambda w: (*key(w), json.dumps(w, sort_keys=True)))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True, help="Explicit kubeconfig context")
    args = parser.parse_args()
    documents = []
    try:
        for resource in RESOURCES:
            result = subprocess.run(["kubectl", "--context", args.context, "get", resource, "--all-namespaces", "-o", "json"], check=True, capture_output=True, text=True)
            documents.append(json.loads(result.stdout))
    except (subprocess.CalledProcessError, OSError, ValueError) as exc:
        print(f"Inventory failed: {exc}", file=sys.stderr)
        if isinstance(exc, subprocess.CalledProcessError):
            print(exc.stderr.strip(), file=sys.stderr)
        return 1
    json.dump(inventory(documents), sys.stdout, indent=2, sort_keys=True)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
