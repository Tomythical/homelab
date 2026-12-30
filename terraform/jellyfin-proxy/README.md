# Jellyfin public DNS

This root manages the Porkbun A records `jellyfin.tomythical.com` and
`invite.tomythical.com` → `51.195.150.32`, TTL 600. The invite record is
intended configuration; check the live zone and state before applying it.
It does not configure the proxy, VPS, firewall, or other DNS records.
Terraform created the Jellyfin record `615666546` in **local
state** on the deployment Mac. The import block supports state recovery.
Back up `terraform.tfstate` securely before moving to a new controller.

## Provider findings

* The community [jianyuan/porkbun provider 0.5.0](https://registry.terraform.io/providers/jianyuan/porkbun/0.5.0/docs/resources/dns_record)
  supports `porkbun_dns_record`, `subdomain`, `content`, `ttl`, and import
  IDs in `<record_id>_<domain>_<type>` form. It is independent of Porkbun;
  [Porkbun's guide](https://porkbun.com/terraform) lists it and confirms
  the import format. The provider uses `PORKBUN_API_KEY` and
  `PORKBUN_SECRET_KEY` ([provider docs](https://github.com/jianyuan/terraform-provider-porkbun/blob/v0.5.0/docs/index.md)).
* [OVH's `ovh_vps`](https://registry.terraform.io/providers/ovh/ovh/latest/docs/resources/vps)
  can import by service name, but creates through ordering and deletes through
  termination; do not manage it here. OVH also documents
  [`ovh_ip_firewall`](https://registry.terraform.io/providers/ovh/ovh/latest/docs/resources/ip_firewall)
  and [`ovh_ip_firewall_rule`](https://registry.terraform.io/providers/ovh/ovh/latest/docs/resources/ip_firewall_rule).
  Their documentation categorizes them under Additional IP; whether they
  apply to this VPS/IP and the current rule set is unverified. No OVH
  credentials or Terraform provider are needed for this root.

## Safe adoption

1. Confirm Porkbun is authoritative for this zone, enable API access for the
   domain, and securely export `PORKBUN_API_KEY` and `PORKBUN_SECRET_KEY`
   in your shell. Do not put credentials in files or Git. Find the numeric
   record ID in Porkbun's console or the authenticated
   [DNS retrieve API](https://porkbun.com/api/json/v3/documentation).
   Verify the ID identifies exactly the specified name, type, content, TTL
   and any notes, and check for duplicates and other managers. Stop on any
   discrepancy; do not assume DNS lookup alone enumerates the zone.
2. Use Terraform 1.5+ and Python 3. Keep state private and backed up; this
   root defaults to local state. If multiple operators use it, first configure
   a secure shared backend with locking. Import each remote record into only
   one state. Never commit state, credentials, variable files or plans.
3. For first adoption only, verify the `record_id` default matches the live ID, then
   run `terraform init` and `sh adopt.sh`. Review the printed plan: it must
   import the exact existing record with **zero changes**. Confirm with
   `IMPORT` only after review. The script checks the saved plan JSON and
   refuses creates, updates, replacements, deletes, missing imports and
   unexpected resources; it applies that same saved plan.
4. After import, use `terraform plan` to inspect drift. This adoption script
   deliberately refuses subsequent no-op plans without an import. Any future
   changes require a separate reviewed workflow; this configuration is not
   an automated DNS change tool.

The adoption guard allows only the original Jellyfin import and will reject
the additional invite record creation. For the invite record, inspect the
zone and state for an existing record first; import an existing record using
a separately reviewed import workflow, or review a saved plan showing only
the intended create when absent. Coordinate DNS writers and use a secure
state backup. Never run the original adoption guard as a substitute for this
review.

From this directory, in a subshell with Doppler CLI access:

```sh
(
  set -eu
  export PORKBUN_API_KEY="$(doppler secrets get PORKBUN_API_KEY --plain -p talos-homelab -c prd)"
  export PORKBUN_SECRET_KEY="$(doppler secrets get PORKBUN_SECRET_API_KEY --plain -p talos-homelab -c prd)"
  terraform init
  terraform validate
  terraform state list
  terraform plan -detailed-exitcode
)
```

Exit 0 means no changes, 1 means failure, and 2 means review the diff.
For a verified first import into an empty state, replace the last two
commands with `sh adopt.sh` (guarded plan and apply). Keep shell tracing
off. Enable API access only for `tomythical.com`. Terraform 1.9.8 was
used for adoption.

The Jellyfin import block is mandatory: never remove it to get a create plan
through. Do not bypass the checked workflow for the original Jellyfin
adoption with raw `terraform apply`, `terraform import`, `-target`, or
`-refresh=false`. The invite record requires the separate reviewed workflow
above, including a saved plan before applying. The guard script
is a procedural safety boundary, not an enforcement mechanism against a
caller bypassing it. `prevent_destroy` blocks planned destruction while the
resource remains in configuration; it does not protect after configuration or
state removal. Protect state and never delete the block casually. The check
cannot prevent concurrent out-of-band changes between plan and apply; use a
maintenance window and coordinate all DNS writers.
