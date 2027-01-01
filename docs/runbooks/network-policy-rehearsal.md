# NetworkPolicy rehearsal and recovery plan

This is a **planning and isolated-lab runbook**, not authorization to install a
CNI, enable policies, probe production, or upgrade Talos. A policy enforcer can
activate existing policies immediately, including outside the media namespace.
Use a separate reviewed change and maintenance approval for any production work.

## Observed baseline and unknowns

The following is a point-in-time read-only inventory against Kubernetes context
`tailscale-operator.ratfish-company.ts.net`, compared with `origin/main` at
`cd72b3c420b6c81daddc4a59cf6a266226412584`. Re-inventory before any proposal:

* One Ready control-plane node, Talos 1.12.2, Kubernetes 1.35.0, kernel
  6.18.5-talos. `kube-flannel` was Ready with
  `ghcr.io/siderolabs/flannel:v0.27.4`; kube-proxy was also running.
  No separate policy-enforcer DaemonSet was listed. This suggests, but does not
  prove, policy enforcement is absent; no traffic test or host rules inspection
  was performed. Other enforcement mechanisms and actual kube-proxy mode remain
  unverified.
* `flux-system/allow-egress` selects all Flux pods for ingress and egress:
  all egress and ingress from pods in the same namespace are allowed.
  `allow-scraping` adds ingress from any namespace on TCP 8080;
  `allow-webhooks` adds ingress from any namespace on TCP 9292 to pods labeled
  `app=notification-controller`. These rules are additive; other ingress to
  selected pods would be isolated subject to Kubernetes node/host exceptions.
* `openclaw/my-agent` selects the instance's pods for **Ingress only**. It
  allows ingress from the `openclaw` namespace on TCP 18790 and 18794.
  Although its spec contains egress entries for DNS and TCP 443, `Egress` is
  absent from `policyTypes`, so that policy does not isolate egress. The
  OpenClaw operator owns it. No media-server NetworkPolicies were listed.
* Media services include Tailscale proxy pods in another namespace, a Calibre
  NodePort on 30883, Recyclarr to Sonarr 8989 and Radarr 7878, and the
  Streamystats webpage to job server 3005. DNS, outbound indexers/downloads,
  Jellyfin, database, probes, monitoring and all application-configured flows
  still need a complete inventory. NodePort/SNAT and host-network behavior
  depend on the dataplane; don't infer source identity from a Service address.
* [Kubernetes NetworkPolicy semantics](https://v1-35.docs.kubernetes.io/docs/concepts/services-networking/network-policies/)
  are additive, direction-specific and eventually applied. Both source egress
  and destination ingress must permit a connection when both are isolated.
  Host-network matching and existing-connection behavior are implementation
  dependent; test new connections and do not claim host firewall protection.

## Candidate evaluation, not an installation recipe

* Sidero's [Flannel guide](https://docs.siderolabs.com/kubernetes-guides/cni/flannel)
  says its integrated `kube-network-policies` option starts in Talos 1.13,
  not the installed 1.12.2. The
  [v1.12.2 Flannel template source](https://github.com/siderolabs/talos/blob/v1.12.2/internal/app/machined/pkg/controllers/k8s/internal/k8stemplates/flannel.go)
  and [rendered test fixture](https://github.com/siderolabs/talos/blob/v1.12.2/internal/app/machined/pkg/controllers/k8s/internal/k8stemplates/testdata/flannel-daemonset.yaml)
  provide version-specific context; the fixture is not the live manifest.
  Upgrading Talos is a separate change with its own recovery plan.
* [Calico 3.32 Canal](https://docs.tigera.io/calico/3.32/getting-started/kubernetes/flannel/install-for-flannel)
  documents Calico policy with Flannel networking; its
  [requirements](https://docs.tigera.io/calico/3.32/getting-started/kubernetes/requirements)
  list Talos 1.6+ and test Kubernetes 1.35. This is not proof that its manifest
  safely coexists with the existing Talos-managed DaemonSet. Resolve ownership,
  CNI config and binary paths, plugin versions, privileges, kernel modules,
  kube-proxy mode and cleanup before choosing it. Never run two competing
  Flannel managers or blindly apply the upstream manifest.
* [Cilium's older Flannel guide](https://docs.cilium.io/en/v1.9/gettingstarted/flannel-integration/)
  calls the integration beta and excludes L7 policy. It does not establish
  support for this version combination. Treat it as research, not a rollout.

## Lab gates and test matrix

1. Provision a disposable, network-isolated single-node lab with Talos 1.12.2,
   Kubernetes 1.35.0, matching Flannel image, pod/service CIDRs, kube-proxy
   mode and representative workloads. Use synthetic data, lab credentials,
   independent DNS and endpoints; block production networks and Flux sync.
   Confirm the lab context, cluster identity and isolation before every test.
2. Capture baseline CNI manifests/configuration, policy inventory, node
   resource usage and successful control traffic. Reproduce the four existing
   policies and their relevant labels in the lab **before** adding an enforcer.
   Verify exact specs again: policies and operator-generated labels may drift.
3. Document a pinned candidate and its exact Talos-compatible install and
   removal sequence in a separate reviewed lab plan. Check IP ranges, kernel
   requirements and ownership first. Install only in the lab. Test both
   existing and newly created pods, accounting for any candidate's required
   pod restarts. Wait for convergence, then use fresh connections. Capture
   timestamps, source/destination identities, ports, result and enforcer logs.

| Lab source → destination | Expected after existing policies are enforced |
| --- | --- |
| Same-namespace Flux pod → selected Flux pod, representative TCP port | Allow |
| Other-namespace pod → selected Flux pod, TCP 8080 | Allow |
| Other-namespace pod → notification-controller, TCP 9292 | Allow |
| Other-namespace pod → selected Flux pod, unrelated TCP port | Deny |
| OpenClaw-namespace pod → selected agent, TCP 18790 and 18794 | Allow |
| Other-namespace pod → selected agent, TCP 18790 | Deny |
| Selected agent → synthetic DNS TCP/UDP 53 and test endpoint TCP 443 | Allow, provided no other egress policy selects it |
| Unselected control pod → synthetic test endpoint | Allow, provided no other policy isolates it |

For the deny rows first prove the same server/port is reachable from an allowed
source, and prove baseline reachability before the enforcer starts. A timeout
alone is not proof of policy enforcement. For media, add lab-only policies and
paired allow/deny tests for proxy ingress, DNS, Sonarr/Radarr, download/indexer,
database, monitoring and NodePort paths. Test both direct pod and Service paths,
and record observed source identities rather than assuming them. Include a
host-network control and record its actual implementation-specific behavior.
Never copy test policy or credentials to production.

**Abort:** wrong context or lab isolation; missing policy inventory or recovery
access; resource pressure; any unexpected allow/deny; Flux/API/DNS regression;
unclear CNI ownership; failed rollback; or a difference from the chosen version's
documented prerequisites. Stop and preserve evidence; do not proceed to
production based on a partially passing matrix.

## Recovery and decision gate

Before a separately authorized production change, rehearse the exact failure
and rollback path in the lab, including residual CNI files, interfaces and
iptables/nftables rules. Record how to confirm original Talos-managed Flannel
and new pod networking are restored. Git revert plus normal Flux reconciliation
is the repository rollback mechanism, but does not by itself guarantee cleanup
of host state or restore access when Flux networking is broken. Do not improvise
manual host cleanup or assume a reboot is safe.

Establish and test an independent, operator-accessible recovery path that does
not depend on Kubernetes, the Tailscale operator, or the same node's connector.
The [Talos connector runbook](talos-connector.md) explicitly says its single
replica is not out-of-band access and broader-route fallback is not guaranteed.
Verify physical/console and independent network access, Talos credentials and
the approved machine-configuration restoration procedure before maintenance.
Follow [media recovery](media-recovery.md) for independently stored, tested
backups, etcd snapshot, escrow and local-volume precautions; an etcd snapshot
does not contain PVC bytes. Do not wipe EPHEMERAL.

Only after a complete lab report, independent recovery rehearsal, approved
maintenance window and reviewed GitOps change should operators consider a
production deployment. Record results and explicit go/no-go ownership; this
document alone makes no production change.
