# Jellyfin public proxy

Clients use `https://jellyfin.tomythical.com` without a VPN. Porkbun
points the name to `51.195.150.32` (TTL 600). Caddy on Debian 13 terminates
TLS and forwards HTTP over encrypted Tailscale to
`jellyfin-direct.ratfish-company.ts.net:8096` (`100.127.98.82`). The
existing `https://jellyfin.ratfish-company.ts.net` Tailscale ingress stays
available. No router forwarding or new public Kubernetes Service is needed.

## Deploy

Use a trusted controller with the `ovh-vps` SSH alias, a verified host key,
and a key for `debian` with passwordless sudo. Keep a recovery console and
an existing SSH connection available when changing SSH or firewall rules.
The roles assume a dedicated Debian 13 VPS. Check other users and listeners
before reuse: SSH becomes public-key-only, root login is disabled, and the
IPv4/IPv6 input firewall drops unsolicited public connections except TCP
22/80/443, Tailscale UDP 41641, ICMP and DHCP. The Tailscale interface is
governed by tailnet policy. The separate nftables table leaves Tailscale's
rules intact. Do not run a global nftables flush.

From the repository root:

```sh
ssh -o BatchMode=yes ovh-vps 'hostname; sudo -n true; sudo ss -lntup'
uvx --from ansible-core==2.19.15 ansible-playbook -i ansible/inventory.yaml ansible/site.yaml --syntax-check
# For initial staging or to close access: TLS with a 404 on every path.
uvx --from ansible-core==2.19.15 ansible-playbook -i ansible/inventory.yaml ansible/site.yaml -e jellyfin_public_enabled=false
# After reviewing the checklist below, publish using the checked-in inventory.
uvx --from ansible-core==2.19.15 ansible-playbook -i ansible/inventory.yaml ansible/site.yaml
```

The last command also reconciles drift; repeat to check for `changed=0`.
The inventory is live. For a persistent shutdown set `jellyfin_public_enabled`
to `false` there. A command-line override lasts one run. Ansible uses no
Jellyfin, OVH or Porkbun secrets. Debian security updates run unattended
without automatic reboots. Re-run Ansible for Caddy backports updates;
schedule Tailscale upgrades and any required reboots separately.

## Exposure checklist

* Verify the Tailscale grant for `100.115.251.76/32` allows TCP 8096 to
  Jellyfin only. Check the direct peer with `tailscale ping --c 3 100.127.98.82`
  on the VPS. A new VPS needs a one-time interactive `sudo tailscale up`
  and policy review. Never reset the existing node to rerun the play.
* Review Dashboard → Users. Require strong unique passwords, hide users,
  restrict remote access to the accounts that need it and check lockout
  settings. The administrator can currently sign in remotely. Review
  plugins, available security updates and any existing API keys.
* Dashboard → Networking: allow remote connections. The Jellyfin sidecar
  runs in userspace (`TUN: false`) and connects from `127.0.0.1`. That
  address was added to Known Proxies; `10.42.0.0/16` was preserved for
  existing access. Review that older trust range before narrowing it.
  Other allowed direct tailnet peers also appear as loopback; keep the
  grant narrow. Recheck the actual peer if switching to kernel networking.
  Do not classify the internet or the whole tailnet as local. These are
  application settings on the PVC, managed through Jellyfin's API/UI.
* The two existing non-admin accounts were set to lock after five failed
  attempts. The administrator retains the prior policy. This is a per-user
  setting. After creating a user, check the lockout threshold in Dashboard
  → Users. If locked out, an administrator must review and re-enable the
  account. Never use a real family account to exercise lockouts.

### Wizarr

Use `http://jellyfin.media-server.svc.cluster.local:8096` as Wizarr's internal
server URL and `https://jellyfin.tomythical.com` as the external URL. Create
a separate revocable Jellyfin API key for Wizarr and treat it as an admin
credential. Do not reuse the temporary setup key.

Wizarr's checked-in configuration enables built-in authentication
(`DISABLE_BUILTIN_AUTH=false`). Verify it is active and protect the
administrator account with a strong unique password. Keep administration at
`https://wizarr.ratfish-company.ts.net` private on Tailscale; it is not
available through the public invitation hostname.

Configure Wizarr's server defaults to select the three intended Jellyfin
libraries, explicitly excluding YouTube, and verify each invitation's
effective library access. Downloads are intentionally enabled; verify that
server defaults and invitations give the intended result. Disable live TV
unless explicitly needed. Wizarr's server defaults can override unchecked
invitation options. Use short-lived single-use invitations. Verify the
resulting Jellyfin account's remote access, hidden status, lockout threshold,
library access and deletion permissions before inviting more users.

### Public Wizarr invitations

The intended public origin is `https://invite.tomythical.com`. When sharing
an invitation generated by Wizarr, replace only its origin with that public
origin; preserve the complete `/j/<code>` path and any query unchanged.
Treat the resulting URL and code as credentials: share privately, never put
them in tickets, shell history, logs or screenshots. The private admin
origin must not be shared as the public invitation URL.

The public Caddy route forwards only the intended invitation, wizard and
static routes to `wizarr-invite.ratfish-company.ts.net` over HTTPS. All
other routes, including `/` and management paths, should return 404. It
strips untrusted forwarded client headers and supplies its own. Form pages
use a same-origin referrer policy for CSRF; other responses use no-referrer.
Confirm that invitation session cookies have both Secure and HttpOnly flags,
and that CSRF checks work before sharing links. Do not enable request or
debug logging that records invitation URLs, codes, cookies or form data.

Before deploying, verify the Tailscale policy grants the VPS
`100.115.251.76` access to the invitation node `100.103.126.18` on TCP
443 only, not the private admin node. Verify the identities and backends
of both operator-managed headless services, `ts-wizarr-cds76` (admin) and
`ts-wizarr-invite-hg5vq` (invite), in the operator namespace, including
their EndpointSlices and Tailscale node addresses; do not rely on similar
names alone. For example:

```sh
kubectl -n tailscale get svc ts-wizarr-cds76 ts-wizarr-invite-hg5vq -o wide
kubectl -n tailscale get endpointslices -l kubernetes.io/service-name=ts-wizarr-cds76 -o yaml
kubectl -n tailscale get endpointslices -l kubernetes.io/service-name=ts-wizarr-invite-hg5vq -o yaml
ssh ovh-vps 'tailscale status; tailscale ping --c 3 100.103.126.18'
```

These names and IPs are observations to recheck, not stable identities:
recreating an ingress or its Tailscale node can change service names, node
addresses and MagicDNS. Revalidate both sources, the grant, Caddy's upstream
hostname and DNS after recreation; update them through the normal reviewed
GitOps and policy workflows.

The Terraform root adds the public `invite` A record. Before any DNS change,
inspect Porkbun for existing records and other managers, back up state and
review a plan for exactly the intended create or change. If the record
already exists, import it safely instead of creating a duplicate. No DNS,
policy, deployment or live verification is implied by these files.

After deploying, from outside the tailnet run the read-only edge check:

```sh
python3 scripts/wizarr-invite-test.py invite.tomythical.com --asset /static/css/main.css
```

The check requires 404 for root and representative management/denied paths,
checks an unknown invitation and the chosen asset, and does not submit forms.
For a valid invitation, use `--valid-code-stdin` and enter the code at its
no-echo prompt, or pipe it from a secret source with shell tracing disabled;
never include the code in a command argument or literal shell command. The
check may report an inconclusive wizard pre-step; manually verify the form,
CSRF protection and Secure/HttpOnly cookie without disclosing the code.
Test the full signup and resulting permissions separately with an approved
disposable account, then revoke it. Also verify private admin access remains
functional and is inaccessible through the public origin.

To roll back only Wizarr exposure, remove its Caddy site from the intended
configuration and deploy the reviewed change, then verify the public routes
are unreachable and private admin still works. If immediate shutdown is
needed, stop Caddy on the VPS (this also stops public Jellyfin), then persist
the configuration change. Review and remove the invite DNS record and
destination grant separately after checking dependencies; respect Terraform
`prevent_destroy` and retain state backups. Never assume DNS cache expiry
immediately cuts access.

### Storage and credentials

Only the Tailscale sidecar needs the projected Kubernetes API credentials.
After a rollout, verify the Jellyfin container lacks the service account
token and the sidecar retains its IP. Do not print token contents.

The media PVC remains read-write. All three libraries currently save
downloaded subtitles alongside their media. Transcodes use `/transcode`;
metadata and cache live under `/config`. Before mounting `/data` read-only,
change subtitle storage, verify manual downloads, chapter/trickplay output
and plugins, and test a scan and playback. Keep `/config` and `/transcode`
writable. The downloader's own mount can remain writable independently.

### Public reverse proxy

The checked-in Ansible configuration is the intended state; applying the
playbook and checking the VPS are necessary to establish what is live.

* Caddy manages TLS and HTTP redirects. It removes incoming `Forwarded` and
  `X-Real-IP` headers, handles `X-Forwarded-*` using its reverse-proxy
  defaults, preserves Host and supports WebSockets and byte ranges without
  extra buffering or stream deadlines. Responses set HSTS
  (`max-age=31536000`), `X-Content-Type-Options: nosniff`,
  `X-Frame-Options: SAMEORIGIN` and `Referrer-Policy: no-referrer`; the
  `Server` header is removed. Keep the admin endpoint bound to loopback.
* When public access is enabled, Caddy writes filtered JSON access logs only
  for POST requests to `/Users/AuthenticateByName` (case-insensitive, with
  an optional trailing slash). The log includes the remote IP and response
  status but removes the URI, request and response headers, and other fields.
  The private `/var/log/caddy/jellyfin-auth.log` is configured with mode
  `0600`, 1 MiB rotation, one retained roll and a 24-hour roll setting;
  these settings are not a guarantee of deletion by a particular time.
  The default request error, access and reverse-proxy loggers are excluded
  from the journal. Avoid debug logging and credentials in URLs.
* Fail2ban's `jellyfin-auth` jail watches that file for 401 or 403 responses:
  10 matches from an IP within 10 minutes trigger a one-hour ban. Its
  nftables action blocks TCP 80 and 443 from that IP except traffic arriving
  on `tailscale0`; it is not a Jellyfin account lockout and does not monitor
  other authentication routes. The Ansible configuration disables the
  default `sshd` jail. A shared public IP can affect multiple clients.
  In staging, Caddy returns 404 and does not configure this access log.

## Validation and troubleshooting

```sh
dig +short @1.1.1.1 jellyfin.tomythical.com
uv run --no-project --python 3.11 python scripts/jellyfin-proxy-test.py
ssh ovh-vps 'sudo /usr/local/bin/vps-monitor; sudo journalctl -u vps-monitor.service -n 10'
ssh ovh-vps 'sudo nft list table inet homelab_filter; sudo systemctl status caddy tailscaled fail2ban'
ssh ovh-vps 'sudo fail2ban-client -t; sudo fail2ban-client status; sudo fail2ban-client status jellyfin-auth'
ssh ovh-vps 'curl -fsS http://jellyfin-direct.ratfish-company.ts.net:8096/health'
```

After deploying, check the Caddy and Fail2ban service status and jail output,
and inspect the authentication log and nftables rules on the VPS as needed
without sharing client IPs or log contents. Confirm the expected filtered
login entries and bans using an approved disposable test account and client,
not a family account; account lockouts can occur independently. Do not assume
the configuration is active or that bans work until verified. To release an
incorrect ban after investigating it, replace the placeholder with the affected
IP:

```sh
ssh ovh-vps 'sudo fail2ban-client set jellyfin-auth unbanip <IP>'
```

Run from outside the VPS. For authenticated checks supply a temporary
non-admin Jellyfin session token via `JELLYFIN_TOKEN` or
`JELLYFIN_PROXY_TEST_TOKEN` in the environment. For example, with tracing off:

```sh
(
  set -eu
  token=$(doppler secrets get JELLYFIN_PROXY_TEST_TOKEN --plain -p talos-homelab -c prd)
  test -n "$token"
  JELLYFIN_TOKEN="$token" uv run --no-project --python 3.11 python scripts/jellyfin-proxy-test.py --duration 30
)
```

This transfers potentially several GB. It selects a large accessible video
or accepts `--item-id`, validates a 101 upgrade and exact 206 range, then
downloads on 1/2/4 connections. The comparison is to 783 Mbps direct from
the VPS. Test playback, seeking and transcoding separately on client devices.
The temporary `JELLYFIN_PROXY_ADMIN_KEY` in `talos-homelab/prd` was used
for setup; revoke it in Dashboard → API Keys and remove the Doppler entry.
Jellyfin 12.4 requires `Authorization: MediaBrowser Token="…"` here.

The timer records CPU, memory, disk, public-interface byte counters and
health every five minutes. It has no external alerting. For TLS errors
check A/AAAA, ports 80/443 and `sudo journalctl -u caddy`. For 502 check
MagicDNS, grants, node expiry and `/health`. For 503 check remote access,
known proxies and per-user policy. Authenticated `/System/Endpoint` should
report `IsInNetwork: false` externally. A 404 on all paths means staging.
For slow streams check direct versus DERP, home upload, client bandwidth
and [transcoding](jellyfin-transcoding.md).

## Deployment measurements (2026-12-30)

Before the hostname change, the controller Mac downloaded the same 28,447,703,865-byte video through
public HTTPS for 30 seconds per run. An API key authenticated each request.
VPS CPU and `ens3` rates are interval averages; used memory is sampled at
the beginning and end. The private baseline was measured separately on
the VPS. These are concurrent static downloads from one client network.

| Connections | Aggregate Mbps | % of 783 Mbps | VPS CPU | Used MiB | RX/TX Mbps |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 249.57 | 31.9 | 12.3% | 490 → 451 | 282.2 / 252.6 |
| 2 | 243.03 | 31.0 | 14.1% | 452 → 448 | 273.5 / 246.9 |
| 4 | 345.24 | 44.1 | 19.0% | 448 → 448 | 390.1 / 350.5 |

## Rollback, migration and expansion

To cut exposure immediately, `ssh ovh-vps 'sudo systemctl stop caddy'`,
then persist `jellyfin_public_enabled: false` in inventory and deploy the
404 configuration above. Verify the private URL. Leave Jellyfin settings,
DNS and the Tailscale node intact for a proxy-only rollback. A full reversal
of the original rollout also disables remote access and removes the added
loopback entry. Check private access before and after each global change.
Use the OVH
console if locked out; validate `sshd -t` before reloading SSH. Keep the
firewall active while repairing rules.

See [Terraform DNS adoption](../../terraform/jellyfin-proxy/README.md) for
import, credentials, plan and apply. Preserve local state. To move, verify
the replacement's SSH fingerprint, update the alias and expected hostname,
enrol it in Tailscale and grant the same narrow access. Stage it, check the
upstream and firewall, and retain the old VPS. Update `vps_ipv4` in
Terraform, run `terraform plan -out=move.tfplan`, verify **one in-place A
record update only**, then `terraform apply move.tfplan`. ACME needs DNS
pointing to the new host; allow for certificate issuance. Publish, test
externally, and wait through DNS caches before removing the old grant and
host. Revert the address and apply a reviewed reverse plan if needed.

For another service, review authentication first, add a separate DNS
resource and minimal destination grant, then add a hostname-specific
Caddy block and health check. Validate the config and rerun Ansible.
Keep backend ports private and review forwarded-header trust per service.
