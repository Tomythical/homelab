#!/bin/sh
# Apply only an import with no accompanying remote changes.
set -eu
umask 077
cd "$(dirname "$0")"
work="$(mktemp -d "${TMPDIR:-/tmp}/jellyfin-adopt.XXXXXXXX")"
trap 'rm -rf "$work"' EXIT HUP INT TERM
terraform plan -out="$work/adopt.tfplan"
terraform show -json "$work/adopt.tfplan" > "$work/plan.json"
python3 - "$work/plan.json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as f:
    plan = json.load(f)

changes = plan.get("resource_changes", [])
if len(changes) != 1:
    sys.exit("Refusing: expected exactly one resource change.")
change = changes[0]
details = change.get("change", {})
if (change.get("address") != "porkbun_dns_record.public"
        or details.get("actions") != ["no-op"]
        or plan.get("output_changes")):
    sys.exit("Refusing: plan contains an unexpected resource or remote change.")
if not details.get("importing"):
    sys.exit("Refusing: the record is not being imported (already managed or import missing).")
print("Verified import-only plan. Review the plan above before confirming.")
PY
printf 'Type IMPORT to apply the reviewed saved plan: '
read -r answer
[ "$answer" = IMPORT ] || { echo "Cancelled."; exit 1; }
terraform apply "$work/adopt.tfplan"
