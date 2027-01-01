"""Offline Flux Service-to-pod policy checks; not a connectivity test."""

import copy
from pathlib import Path
import subprocess
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]


def render():
    output = subprocess.run(
        ["kustomize", "build", str(ROOT / "cluster/flux-system"),
         "--load-restrictor", "LoadRestrictionsNone"],
        check=True, capture_output=True, text=True,
    ).stdout
    return [doc for doc in yaml.safe_load_all(output) if doc]


def find(resources, kind, name):
    return next(r for r in resources if r.get("kind") == kind
                and r["metadata"]["name"] == name)


def route(resources, service_name):
    service = find(resources, "Service", service_name)
    selector = service["spec"]["selector"]
    deployments = [
        r for r in resources if r.get("kind") == "Deployment"
        and all(r["spec"]["template"]["metadata"]["labels"].get(k) == v
                for k, v in selector.items())
    ]
    if len(deployments) != 1:
        raise ValueError("Service must select exactly one deployment")
    deployment = deployments[0]
    ports = {p["name"]: p["containerPort"]
             for c in deployment["spec"]["template"]["spec"]["containers"]
             for p in c.get("ports", []) if "name" in p}
    return deployment, {p["port"]: ports[p["targetPort"]]
                        if isinstance(p["targetPort"], str) else p["targetPort"]
                        for p in service["spec"]["ports"]}


def cross_namespace_allowed(resources, deployment, port):
    labels = deployment["spec"]["template"]["metadata"]["labels"]
    for policy in (r for r in resources if r.get("kind") == "NetworkPolicy"
                   and r["metadata"].get("namespace") == "flux-system"):
        spec = policy["spec"]
        selector = spec["podSelector"]
        if selector.get("matchExpressions"):
            raise ValueError("Unsupported selector expression")
        if not all(labels.get(k) == v for k, v in selector.get("matchLabels", {}).items()):
            continue
        for rule in spec.get("ingress", []):
            peers = rule.get("from", [])
            if any("ipBlock" in peer for peer in peers):
                raise ValueError("IP-based peers require separate review")
            if peers and not any("namespaceSelector" in peer for peer in peers):
                continue
            ports = rule.get("ports", [])
            if any("endPort" in p or not isinstance(p.get("port"), int)
                   for p in ports):
                raise ValueError("Port ranges and named ports require separate review")
            if not ports or any(p.get("port") == port
                                and p.get("protocol", "TCP") == "TCP"
                                for p in ports):
                return True
    return False


class FluxServicePolicyRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.resources = render()

    def assert_routes(self, resources):
        for name, expected_port, allowed in (
            ("source-controller", 9090, False),
            ("notification-controller", 9090, False),
            ("webhook-receiver", 9292, True),
        ):
            deployment, ports = route(resources, name)
            self.assertEqual(ports, {80: expected_port, 443: expected_port}, name)
            self.assertEqual(cross_namespace_allowed(resources, deployment, expected_port),
                             allowed, name)

    def test_declared_cross_namespace_routes(self):
        self.assert_routes(self.resources)

    def test_negative_controls(self):
        changed = copy.deepcopy(self.resources)
        find(changed, "Service", "webhook-receiver")["spec"]["ports"][0]["targetPort"] = "http"
        with self.assertRaises(AssertionError):
            self.assert_routes(changed)
        changed = copy.deepcopy(self.resources)
        policy = find(changed, "NetworkPolicy", "allow-webhooks")
        policy["spec"]["ingress"][0]["ports"][0]["port"] = 9293
        with self.assertRaises(AssertionError):
            self.assert_routes(changed)
        changed = copy.deepcopy(self.resources)
        policy = find(changed, "NetworkPolicy", "allow-scraping")
        policy["spec"]["ingress"][0]["ports"].append({"port": 9090, "protocol": "TCP"})
        with self.assertRaises(AssertionError):
            self.assert_routes(changed)
