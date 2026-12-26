#!/usr/bin/env bash
# Cold backup of one stopped application's config. Never scales or patches a workload.
set -euo pipefail
umask 077

fail() { echo "$*" >&2; exit 1; }
[[ $# == 3 ]] || fail "Usage: bash scripts/backup-media-config.sh CLAIM EXISTING_BACKUP_DIR GPG_RECIPIENT_FINGERPRINT"
claim=$1
storage_class=local-path
case "$claim" in
  pvc-jellyfin-config-v12) storage_class=local-path-retain ;;
  homepage-config|pinchflat|seerr-config|pvc-audiobookshelf-config|pvc-audiobookshelf-metadata|\
  pvc-calibre-config|pvc-jellyfin-config|pvc-listenarr-config|pvc-prowlarr-config|pvc-radarr-config|\
  pvc-sabnzbd-config|pvc-shelfmark-config|pvc-sonarr-config|pvc-suggestarr-config|pvc-wizarr-config) ;;
  *) fail "Only known application config PVCs are supported. Media and PostgreSQL require separate backups." ;;
esac
dest=$(cd -- "$2" && pwd -P)
[[ -w "$dest" && "$dest" != / ]] || fail "Select a writable private backup directory."
if git -C "$dest" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  fail "Refusing to write backup material inside a Git repository."
fi
recipient=$3
[[ "$recipient" =~ ^[A-Fa-f0-9]{40}$ ]] || fail "Use a verified full OpenPGP v4 fingerprint."

context="admin@home-cluster"
[[ $(kubectl config current-context) == "$context" ]] || fail "Unexpected Kubernetes context."
k() { kubectl --context "$context" --request-timeout=15s "$@"; }
binding() {
  k -n media-server get pvc "$claim" -o json |
    jq -er --arg class "$storage_class" 'select(.metadata.deletionTimestamp == null and .status.phase == "Bound" and
      .spec.storageClassName == $class and ($class != "local-path-retain" or
        .metadata.annotations["kustomize.toolkit.fluxcd.io/prune"] == "disabled")) |
      [.spec.volumeName, .metadata.uid] | @tsv'
}
assert_stopped() {
  local mounts
  mounts=$(k -n media-server get pods -o jsonpath='{range .items[*].spec.volumes[*]}{.persistentVolumeClaim.claimName}{"\n"}{end}')
  if grep -Fxq "$claim" <<<"$mounts"; then
    fail "A pod still references $claim. Use the approved GitOps maintenance window."
  fi
}

initial=$(binding)
IFS=$'\t' read -r pv uid <<<"$initial"
[[ "$pv" == "pvc-$uid" && "$uid" =~ ^[0-9a-f-]{36}$ ]] || fail "Unexpected dynamic PV identity."
path="/opt/local-path-provisioner/${pv}_media-server_${claim}"
node=$(k get pv "$pv" -o json |
  jq -er --arg uid "$uid" --arg path "$path" --arg claim "$claim" --arg class "$storage_class" '
    select(.metadata.deletionTimestamp == null and .status.phase == "Bound" and
      .spec.claimRef.namespace == "media-server" and .spec.claimRef.name == $claim and
      .spec.claimRef.uid == $uid and .spec.hostPath.path == $path and
      .spec.storageClassName == $class and
      ($class != "local-path-retain" or .spec.persistentVolumeReclaimPolicy == "Retain")) |
    .spec.nodeAffinity.required.nodeSelectorTerms | select(length == 1) |
    .[0].matchExpressions | select(length == 1) | .[0] |
    select(.key == "kubernetes.io/hostname" and .operator == "In" and (.values|length) == 1) | .values[0]')
ip=$(k get node "$node" -o json |
  jq -er '[.status.addresses[] | select(.type == "InternalIP" and (.address | contains(":") | not)) | .address]
    | select(length == 1) | .[0]')
assert_stopped

out="$dest/$claim-$(date -u +%Y%m%dT%H%M%SZ).tar.gz.gpg"
tmp=$(mktemp "$dest/.media-backup.XXXXXXXX")
trap 'rm -f -- "$tmp"' EXIT
talosctl --context home-cluster -e "$ip" -n "$ip" copy "$path" - |
  gpg --no-options --batch --no-auto-key-locate --recipient "$recipient" \
    --compress-algo none --encrypt >"$tmp"
assert_stopped
[[ $(binding) == "$initial" && -s "$tmp" ]] || fail "Binding changed or output empty."
# Publish only complete streams, without overwriting a same-second backup.
ln "$tmp" "$out"
echo "Encrypted archive written. Perform the restore check before approving maintenance."
shasum -a 256 "$out"
