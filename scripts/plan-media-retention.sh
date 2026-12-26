#!/usr/bin/env bash
# Read only. Produce JSON Patch proposals; no patches are sent to the API.
set -euo pipefail
context="admin@home-cluster"
[[ $(kubectl config current-context) == "$context" ]] || { echo "Unexpected Kubernetes context." >&2; exit 1; }
k() { kubectl --context "$context" --request-timeout=15s "$@"; }
claims=$(k -n media-server get pvc -o json | jq -ce '
  [.items[] | {name:.metadata.name, uid:.metadata.uid, pv:.spec.volumeName,
    ready:(.metadata.deletionTimestamp == null and .spec.storageClassName == "local-path" and
      .status.phase == "Bound")}] |
    if length == 17 and (map(.pv) | unique | length) == 17 and all(.[]; .ready)
    then . else error("Review the inventory: expected 17 distinct bound local-path claims") end')
k get pv -o json | jq -e --argjson claims "$claims" '
  .items as $volumes |
  if ([$volumes[] | select(.spec.claimRef.namespace == "media-server" and .status.phase == "Bound")
        | .metadata.name] | sort) != ($claims | map(.pv) | sort)
  then error("PV inventory changed; review before planning") else . end |
  [ $claims[] as $claim |
    $volumes[] | select(.metadata.name == $claim.pv) |
    if .metadata.deletionTimestamp != null or .status.phase != "Bound" or
       .spec.claimRef.namespace != "media-server" or .spec.claimRef.name != $claim.name or
       .spec.claimRef.uid != $claim.uid or .spec.storageClassName != "local-path" or
       .metadata.annotations["pv.kubernetes.io/provisioned-by"] != "cluster.local/local-path-provisioner" or
       .spec.hostPath.path != ("/opt/local-path-provisioner/" + $claim.pv + "_media-server_" + $claim.name)
    then error("Review binding for " + $claim.name)
    elif .spec.persistentVolumeReclaimPolicy == "Retain" then empty
    elif .spec.persistentVolumeReclaimPolicy != "Delete" then error("Unexpected reclaim policy")
    else {claim:$claim.name, pv:$claim.pv, patch:[
      {op:"test", path:"/metadata/uid", value:.metadata.uid},
      {op:"test", path:"/metadata/resourceVersion", value:.metadata.resourceVersion},
      {op:"test", path:"/spec/claimRef/uid", value:$claim.uid},
      {op:"test", path:"/spec/persistentVolumeReclaimPolicy", value:"Delete"},
      {op:"replace", path:"/spec/persistentVolumeReclaimPolicy", value:"Retain"}
    ]} end
  ] | sort_by(.claim)'
