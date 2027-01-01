"""Offline checks of rendered policy configuration, not network enforcement.

Requires kustomize and PyYAML. These checks do not render Helm charts or
operator-generated resources.
"""

import copy
from pathlib import Path
import subprocess
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]
EXPECTED_FLUX = {
    "allow-egress": {
        "podSelector": {},
        "policyTypes": ["Ingress", "Egress"],
        "ingress": [{"from": [{"podSelector": {}}]}],
        "egress": [{}],
    },
    "allow-scraping": {
        "podSelector": {},
        "policyTypes": ["Ingress"],
        "ingress": [{
            "from": [{"namespaceSelector": {}}],
            "ports": [{"port": 8080, "protocol": "TCP"}],
        }],
    },
    "allow-webhooks": {
        "podSelector": {"matchLabels": {"app": "notification-controller"}},
        "policyTypes": ["Ingress"],
        "ingress": [{
            "from": [{"namespaceSelector": {}}],
            "ports": [{"port": 9292, "protocol": "TCP"}],
        }],
    },
}


def render(path):
    rendered = subprocess.run(
        ["kustomize", "build", str(ROOT / path),
         "--load-restrictor", "LoadRestrictionsNone"],
        check=True, stdout=subprocess.PIPE, text=True,
    ).stdout
    return [doc for doc in yaml.safe_load_all(rendered) if doc]


def policies(resources):
    return [resource for resource in resources
            if resource.get("kind") == "NetworkPolicy"]


class PolicyPreflightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.flux = render("cluster/flux-system")
        cls.openclaw = render("apps/openclaw")
        cls.active_apps = render("cluster/default")
        cls.namespaces = render("infra/namespaces")

    def assert_flux_policies(self, resources):
        found = policies(resources)
        self.assertEqual(len(found), len(EXPECTED_FLUX))
        self.assertEqual(
            {(item["apiVersion"], item["metadata"]["namespace"],
              item["metadata"]["name"]) for item in found},
            {("networking.k8s.io/v1", "flux-system", name)
             for name in EXPECTED_FLUX},
        )
        for item in found:
            self.assertEqual(item["spec"], EXPECTED_FLUX[item["metadata"]["name"]],
                             item["metadata"]["name"])

    def test_flux_rendered_policy_intent(self):
        self.assert_flux_policies(self.flux)

    def test_flux_negative_controls(self):
        mutations = (
            ("selector", lambda p: p["allow-webhooks"]["podSelector"].clear()),
            ("port", lambda p: p["allow-scraping"]["ingress"][0]["ports"][0].update(port=8081)),
            ("policy types", lambda p: p["allow-egress"]["policyTypes"].remove("Egress")),
            ("egress rule", lambda p: p["allow-egress"]["egress"].clear()),
            ("ingress peer", lambda p: p["allow-egress"]["ingress"][0]["from"][0].update(namespaceSelector={})),
        )
        for name, mutate in mutations:
            with self.subTest(mutation=name):
                changed = copy.deepcopy(self.flux)
                by_name = {p["metadata"]["name"]: p["spec"] for p in policies(changed)}
                mutate(by_name)
                with self.assertRaises(AssertionError):
                    self.assert_flux_policies(changed)
        changed = copy.deepcopy(self.flux)
        changed.append(copy.deepcopy(policies(changed)[0]))
        with self.assertRaises(AssertionError):
            self.assert_flux_policies(changed)

    def test_openclaw_packaging_is_not_active_policy(self):
        instances = [r for r in self.openclaw if r.get("kind") == "OpenClawInstance"]
        self.assertEqual([(r["metadata"]["namespace"], r["metadata"]["name"])
                          for r in instances], [("openclaw", "my-agent")])
        self.assertEqual(policies(self.openclaw), [])
        self.assertFalse(any(r.get("metadata", {}).get("namespace") == "openclaw"
                             for r in self.active_apps))
        self.assertFalse(any(r.get("kind") == "Namespace"
                             and r.get("metadata", {}).get("name") == "openclaw"
                             for r in self.namespaces))


if __name__ == "__main__":
    unittest.main()
