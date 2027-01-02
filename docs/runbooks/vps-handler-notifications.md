# Optional VPS Handler notifications

This standalone monitor is not deployed by the normal playbook. It does not
change firewall rules, bans, Caddy or Fail2ban. It sends individual events to
`https://vps-alerts.ratfish-company.ts.net/v1/events` over Tailscale HTTPS.
The gateway forwards through internal Alertmanager to the existing Handler;
the monitor never sends a webhook directly to Handler. The request contains
exactly `event`, `count` and `window_end`; only HTTP 204 is success.

It counts Fail2ban `Ban` notices from `/var/log/fail2ban.log` and its first
rotations, plus HTTP 404 POSTs in the filtered `uk_wizarr` and
`uk_jellyfin_quickconnect` Caddy logs. Those Caddy logs require the separate
auth monitoring configuration; verify that it is deployed and that Fail2ban
actually uses the expected file and format. Missing logs yield zero counts.
This does not detect other routes or Quick Connect polling. Five or more 404s
in one fixed five-minute window trigger an alert per source; any new ban
triggers an aggregate alert. A burst across a window boundary can be missed.

Only event type, count and window timestamps leave the machine, not addresses,
paths, hostnames or raw records. The receiver may still infer sensitive
activity. No redirect or environment proxy is used; normal TLS verification
applies. Three attempts with bounded timeout are made, then the window is
dropped and a generic entry is written to the root-only
`/var/lib/vps-handler/failure-journal` (not the system journal). Arrange
private retention/rotation for that file. State and credential are root-only.
The first run establishes a baseline; after downtime only the latest completed
window is considered. A lock and persistent watermark avoid normal duplicate
windows, but a crash after delivery before watermark persistence can duplicate
an alert. Regular files are read from a maximum 4 MiB tail; compressed files
are decompressed only up to 16 MiB (and must be at most 4 MiB compressed).
Over-limit archives are skipped and failures are privately journaled, without
preventing other sources from being processed. At most two newest Caddy
archives are considered, and files with modification times before the window
are skipped. Rotation, clock changes, copied files with old timestamps,
truncated tails, incomplete lines, oversized archives or missing logs can
lose observations.

Provision a dedicated 64-character lowercase hexadecimal `VPS_ALERT_GATEWAY_TOKEN`
in Doppler project `talos-homelab`, config `prd`, and configure the gateway with
the same token before deployment. The controller needs authenticated Doppler
CLI access. The playbook retrieves it on the controller and installs a root-only
file; systemd supplies it as a credential, not an environment variable or
argument. Never print or commit it. Remove the legacy
`/var/lib/vps-handler/webhook` separately if previously installed.

The tailnet policy must make `tag:vps-alerts` owned by `tag:k8s-operator`
and grant only the VPS identity `tag:public-proxy` access to
`tag:vps-alerts` TCP 443. Verify these policies, DNS and TLS independently;
this playbook does not alter ACLs.

After explicit approval, ensure the known_hosts entry for the public host key
is independently verified. The playbook uses the controller's
`~/.ssh/ovh-vps-ed25519` identity over Tailscale with SSH config and connection
sharing disabled. Run with `--check` first; it skips delivery and timer activation.

```sh
ansible-playbook -i ansible/inventory.yaml ansible/vps-handler-notifications.yaml \
  -e vps_handler_notifications_opt_in=true \
  -e '{"ansible_host":"100.115.251.76","ansible_ssh_common_args":"-o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no -o HostKeyAlias=51.195.150.32"}'
```

The playbook runs an authenticated `delivery_test` with count 1 before
enabling the timer. This sends a real synthetic event, but changes no monitor
watermark or logs; a 204 proves gateway acceptance, not downstream Handler
delivery. Confirm the downstream notification separately. On a system with an
already-running timer, installation replaces its executable and credential
before this preflight; plan accordingly. No unrelated roles are run.

For an authorized repeat synthetic test on the VPS, run:

```sh
sudo systemd-run --wait --pipe --collect \
  --property=LoadCredential=VPS_ALERT_GATEWAY_TOKEN:/var/lib/vps-handler/gateway-token \
  /usr/local/libexec/vps-handler-notify --test
```

Rotate by coordinating a new Doppler and gateway token, then rerunning the
standalone playbook; no overlapping credentials are assumed, so schedule a
delivery gap. Revoke a compromised token at the gateway first and replace the
Doppler value; until redeployed the monitor cannot deliver. Failed windows are
not replayed after recovery. If the gateway, tailnet, Alertmanager or Handler
is unavailable these notifications cannot report their own outage; use
independent monitoring and inspect the private failure journal.

This installs and starts a timer and stores the credential on the VPS; it is a
live change. To remove it after authorization, disable the timer and remove the
two `vps-handler-notify` systemd units, executable and private state directory
using a separately reviewed GitOps-compatible procedure. Do not paste the
credential, logs or private journal into tickets.
