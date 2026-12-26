#!/usr/bin/env bash
# Local validation. Never print a complete rendered application manifest.
set -euo pipefail
cd "$(dirname "$0")/.."

claims=$(
  kustomize build cluster/default --load-restrictor LoadRestrictionsNone |
    yq -o=json -I=0 'select(.kind == "PersistentVolumeClaim" and .metadata.namespace == "media-server")' - |
    jq -s 'map({name:.metadata.name, prune:.metadata.annotations["kustomize.toolkit.fluxcd.io/prune"], class:.spec.storageClassName})'
)
jq -e '
  (map(.name) | sort) == ([
    "homepage-config", "mediaserver-rwo-pvc", "pinchflat", "pvc-audiobookshelf-config",
    "pvc-audiobookshelf-metadata", "pvc-calibre-config", "pvc-jellyfin-config", "pvc-jellyfin-config-v12",
    "pvc-listenarr-config", "pvc-prowlarr-config", "pvc-radarr-config",
    "pvc-sabnzbd-config", "pvc-shelfmark-config", "pvc-sonarr-config",
    "pvc-suggestarr-config", "pvc-wizarr-config", "streamystats-db-pvc"
  ] | sort) and all(.[]; .prune == "disabled" and
    .class == (if .name == "pvc-jellyfin-config-v12" then "local-path-retain" else "local-path" end))
' <<<"$claims" >/dev/null || {
  echo "Check the media PVC inventory, prune annotations and existing storage classes." >&2
  exit 1
}

kustomize build cluster/infra --load-restrictor LoadRestrictionsNone |
  yq -o=json -I=0 'select(.kind == "StorageClass" and .metadata.name == "local-path-retain")' - |
  jq -se 'length == 1 and (.[0] |
    .provisioner == "cluster.local/local-path-provisioner" and
    .volumeBindingMode == "WaitForFirstConsumer" and .reclaimPolicy == "Retain" and
    .metadata.annotations["storageclass.kubernetes.io/is-default-class"] != "true")' >/dev/null

# Test the chart reconciled by Flux. Review this pin when the OCI artifact changes.
chart="oci://ghcr.io/seerr-team/seerr/seerr-chart@sha256:09440266a79b0daa04e3e7eb3b9046032f9691aa68ec8414e27ed74a7a536703"
yq '.spec.values' apps/media-server/seerr/seerr.yaml |
  helm template seerr "$chart" --namespace media-server --values - \
    --show-only templates/persistentvolumeclaim.yaml |
  yq -o=json -I=0 '.' - |
  jq -se 'length == 1 and (.[0] | .kind == "PersistentVolumeClaim" and
    .metadata.name == "seerr-config" and .metadata.annotations["helm.sh/resource-policy"] == "keep" and
    .spec.storageClassName == "local-path" and .spec.resources.requests.storage == "1Gi")' >/dev/null
echo "Validated 17 Flux PVCs, Seerr's Helm PVC and the opt-in retained StorageClass."
