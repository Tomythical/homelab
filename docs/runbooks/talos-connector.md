# Talos API Tailscale connector

This single-replica connector advertises only `192.168.0.10/32`. It uses the
operator's default proxy configuration and `tag:k8s`; it is not an exit node.
The existing unrestricted access for the three administrators is unchanged.
This does not alter Thomas-PC, tailnet policy, Kubernetes RBAC, or Authentik.

## Rollout and approval

Before merging, verify `tag:k8s` is permitted by the existing operator tag
ownership and that no pre-existing autoapprover approves this route. If either
check fails, stop and review policy rather than changing it in this rollout.

After this change is merged and Flux reconciles normally, inspect the Flux
Kustomization and connector (all cluster commands use the explicit context):

```sh
kubectl --context tailscale-operator.ratfish-company.ts.net -n flux-system get kustomization talos-connector
kubectl --context tailscale-operator.ratfish-company.ts.net get connector talos-api -o yaml
kubectl --context tailscale-operator.ratfish-company.ts.net -n tailscale get pods
```

In the Tailscale admin console, find `talos-api-connector`, verify its identity
and its sole advertised route, then manually approve `192.168.0.10/32` for that
device. No autoapproval policy is added. Confirm route approval and device
health in the console.

The existing Thomas-PC subnet router may advertise an overlapping broader
route. Longest-prefix routing normally selects this /32 over the broader
route; it is not a failover peer for the /32. Do not assume automatic fallback
to a less-specific route when the connector is unavailable. Test the actual
client behavior before relying on it; leave Thomas-PC unchanged.

## End-to-end checks

From an authorized remote tailnet client with subnet routes enabled, check
`tailscale status` and `tailscale ping talos-api-connector`, then use the
existing Talos client configuration to run `talosctl -n 192.168.0.10 version`
and `talosctl -n 192.168.0.10 health`. Verify the target endpoint is reachable
from the connector's node and that the client actually uses the /32 route;
check connector status and logs if not. Repeat with each of the three existing
administrators as appropriate. Tailscale peer ping alone does not prove subnet
forwarding or Talos API access.

## Rollback and limitations

Revert the change in Git and allow Flux to reconcile; do not manually delete,
apply, or reconcile resources. Confirm the connector and its advertised route
are removed, then check the remaining approved Thomas-PC route and re-test
Talos access from a remote client. If necessary, review route approval in the
Tailscale admin console. Route selection and fallback must be verified, not
assumed.

This connector runs on the same single node as the cluster: node, network, or
operator failure can take it offline. One replica is not high availability and
cannot provide out-of-band access to recover a failed node.
