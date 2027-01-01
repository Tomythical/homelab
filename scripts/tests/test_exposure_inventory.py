import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "exposure-inventory.py"
spec = importlib.util.spec_from_file_location("exposure_inventory", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
FIXTURE = Path(__file__).parent / "fixtures" / "exposure.json"


class InventoryTests(unittest.TestCase):
    def test_exposures_and_no_sensitive_pod_data(self):
        data = json.loads(FIXTURE.read_text())
        result = module.inventory([data])
        services = {s["name"]: s for s in result["services"]}
        self.assertEqual(set(services), {"calibre", "external", "lb"})
        self.assertEqual(services["calibre"]["ports"][0]["nodePort"], 30883)
        self.assertEqual(services["external"]["externalIPs"], ["192.0.2.1", "192.0.2.2"])
        self.assertEqual(services["lb"]["loadBalancerIngress"], ["192.0.2.5", "example.invalid"])
        workloads = {w["name"]: w for w in result["workloads"]}
        self.assertEqual(set(workloads), {"upsnap", "cron", "standalone"})
        self.assertTrue(all(workloads["upsnap"][flag] for flag in ("hostNetwork", "hostPID", "hostIPC")))
        self.assertEqual({p["containerType"] for p in workloads["upsnap"]["hostPorts"]}, {"containers", "initContainers"})
        self.assertEqual(workloads["upsnap"]["hostPaths"][0]["path"], "/example")
        self.assertNotIn("not-for-output", json.dumps(result))
        data["items"].reverse()
        self.assertEqual(result, module.inventory([data]))

    def test_context_required(self):
        result = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--context", result.stderr)

    def test_generated_jobs_normalize_and_keep_divergent_exposures(self):
        def job(name, host_network=True, owner=True):
            metadata = {"name": name, "namespace": "jobs"}
            if owner:
                metadata["ownerReferences"] = [{"kind": "CronJob", "name": "backup", "controller": True}]
            return {"kind": "Job", "metadata": metadata,
                    "spec": {"template": {"spec": {"hostNetwork": host_network, "hostPID": True}}}}

        first = job("backup-100")
        second = job("backup-200")
        standalone = job("manual", owner=False)
        first_snapshot = module.inventory([{"items": [first, standalone]}])
        second_snapshot = module.inventory([{"items": [second, standalone]}])
        self.assertEqual(first_snapshot, second_snapshot)
        self.assertEqual(first_snapshot, module.inventory([{"items": [second, first, standalone]}]))
        changed = job("backup-300", host_network=False)
        observations = module.inventory([{"items": [changed, second, standalone]}])["workloads"]
        self.assertEqual(len(observations), 3)
        generated = [w for w in observations if w.get("cronJob") == "backup"]
        self.assertEqual({w["hostNetwork"] for w in generated}, {True, False})
        self.assertIn("manual", {w["name"] for w in observations})
        self.assertEqual(observations, module.inventory([{"items": [standalone, second, changed]}])["workloads"])

    def test_failure_emits_no_partial_inventory(self):
        with patch.object(sys, "argv", [str(SCRIPT), "--context", "test"]), \
             patch.object(module.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "kubectl", stderr="denied")), \
             patch.object(sys, "stdout") as out, patch.object(sys, "stderr"):
            self.assertEqual(module.main(), 1)
            out.write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
