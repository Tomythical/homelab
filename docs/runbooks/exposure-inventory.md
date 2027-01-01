# Read-only exposure inventory

Use Python 3 and kubectl with read access to services, deployments, statefulsets, daemonsets, jobs, cronjobs and pods in every namespace. Select the kubeconfig context explicitly. The tool only issues `kubectl get`; it never modifies the cluster. It builds output in memory and prints only selected exposure fields, not secrets, environment variables or raw pods. Treat snapshots as sensitive infrastructure data; store them outside Git with restrictive permissions.

```sh
umask 077
python3 scripts/exposure-inventory.py --context tailscale-operator.ratfish-company.ts.net > /secure/path/before.json
# Later, using the same context:
python3 scripts/exposure-inventory.py --context tailscale-operator.ratfish-company.ts.net > /secure/path/after.json
diff -u /secure/path/before.json /secure/path/after.json
```

Check command exit status before using a snapshot: a failed read emits no inventory and shell redirection can leave an empty file. Output is sorted and excludes timestamps and transient pod names. It covers NodePort and LoadBalancer Services (including assigned ingress), Services with externalIPs, and workload templates or standalone pods using host network/PID/IPC, host ports (including init containers), or hostPath. Review differences, not just additions: do not treat every entry as a vulnerability or remove it automatically.

Known intentional exceptions require review and preservation: Calibre's LAN NodePort 30883 supports Kindle/OPDS; UpSnap uses host networking for Wake-on-LAN; infrastructure components may legitimately need host access (for example the Intel GPU plugin hostPaths). Verify operational need before proposing any change.

## Limits

This is a configuration inventory, not a reachability or security assessment. It does not enumerate Ingress, Gateway, Tailscale routes, firewall rules, network policies, PVC-backed host access, ephemeral containers, custom workload resources, or dynamically created/modified managed pods. Managed pods are omitted in favor of their standard controller templates. Jobs controlled by a CronJob use the CronJob name and a `cronJob` field rather than generated Job names; identical observations collapse, but distinct exposures remain separate. The CronJob template is reported separately, and standalone Jobs retain their own names. Job counts and generated names are not retained. Other operator-generated Jobs may still appear separately. hostNetwork applications may listen on undeclared ports. Results are not an atomic cluster snapshot, and require cluster-wide list permissions; any failed resource read fails the entire command. Names, addresses and host paths are still sensitive. No snapshot is committed by this workflow.
