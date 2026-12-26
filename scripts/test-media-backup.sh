#!/usr/bin/env bash
# Offline restore rehearsal. All data, including the GPG identity, is disposable.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
work=$(mktemp -d "${TMPDIR:-/tmp}/media.XXXXXXXX")
export GNUPGHOME="$work/gnupg"
trap 'gpgconf --kill gpg-agent >/dev/null 2>&1 || true; rm -rf -- "$work"' EXIT
mkdir "$GNUPGHOME" "$work/bin" "$work/out" "$work/source" "$work/restored"
export PATH="$work/bin:$PATH" FIXTURES="$work"
cat >"$work/bin/kubectl" <<'MOCK'
#!/usr/bin/env bash
uid=00000000-0000-0000-0000-000000000001
claim=${CLAIM:-pvc-jellyfin-config}
class=local-path
if [[ "$claim" == pvc-jellyfin-config-v12 ]]; then class=local-path-retain; fi
case " $* " in
  *" config current-context "*) echo admin@home-cluster ;;
  *" get pvc "*) echo "{\"metadata\":{\"uid\":\"$uid\",\"annotations\":{\"kustomize.toolkit.fluxcd.io/prune\":\"disabled\"}},\"spec\":{\"storageClassName\":\"$class\",\"volumeName\":\"pvc-$uid\"},\"status\":{\"phase\":\"Bound\"}}" ;;
  *" get pv "*)
    echo "{\"spec\":{\"claimRef\":{\"namespace\":\"media-server\",\"name\":\"$claim\",\"uid\":\"$uid\"},
      \"storageClassName\":\"$class\",\"persistentVolumeReclaimPolicy\":\"${RECLAIM:-Retain}\",
      \"hostPath\":{\"path\":\"/opt/local-path-provisioner/pvc-${uid}_media-server_$claim\"},
      \"nodeAffinity\":{\"required\":{\"nodeSelectorTerms\":[{\"matchExpressions\":[{\"key\":\"kubernetes.io/hostname\",\"operator\":\"In\",\"values\":[\"test-node\"]}]}]}}},
      \"status\":{\"phase\":\"Bound\"}}" ;;
  *" get node "*) echo '{"status":{"addresses":[{"type":"InternalIP","address":"192.0.2.1"}]}}' ;;
  *" get pods "*) if [[ ${BUSY:-} == yes ]]; then echo "$claim"; fi ;;
  *) exit 2 ;;
esac
MOCK
cat >"$work/bin/talosctl" <<'MOCK'
#!/usr/bin/env bash
[[ "$*" == *"192.0.2.1 copy /opt/local-path-provisioner/"* ]] || exit 2
tar -C "$FIXTURES/source" -czf - . || exit 2
if [[ ${INTERRUPT:-} == yes ]]; then exit 1; fi
MOCK
chmod 700 "$work/bin/kubectl" "$work/bin/talosctl"
[[ $(command -v kubectl) == "$work/bin/kubectl" && $(command -v talosctl) == "$work/bin/talosctl" ]]
sqlite3 "$work/source/example.db" "CREATE TABLE sample (id INTEGER); INSERT INTO sample VALUES (42);"
gpg --batch --pinentry-mode loopback --passphrase '' --quick-generate-key \
  "Offline rehearsal <test@example.invalid>" rsa2048 encr 1d 2>"$work/gpg.log"
recipient=$(gpg --batch --with-colons --list-keys 2>>"$work/gpg.log" | awk -F: '$1=="fpr"{print $10; exit}')
backup=(bash scripts/backup-media-config.sh pvc-jellyfin-config "$work/out" "$recipient")
if BUSY=yes "${backup[@]}" 2>"$work/failure"; then exit 1; fi
grep -q "still references" "$work/failure"
if INTERRUPT=yes "${backup[@]}" 2>"$work/failure"; then exit 1; fi
[[ -z $(ls -A "$work/out") ]]
export CLAIM=pvc-jellyfin-config-v12
if RECLAIM=Delete bash scripts/backup-media-config.sh "$CLAIM" "$work/out" "$recipient"; then exit 1; fi
[[ -z $(ls -A "$work/out") ]]
unset CLAIM
for claim in pvc-jellyfin-config pvc-jellyfin-config-v12; do
  mkdir "$work/out/$claim" "$work/restored/$claim"
  CLAIM=$claim bash scripts/backup-media-config.sh "$claim" "$work/out/$claim" "$recipient" >/dev/null
  gpg --batch --decrypt "$work/out/$claim/"*.gpg 2>>"$work/gpg.log" | tar -xzf - -C "$work/restored/$claim"
  cmp "$work/source/example.db" "$work/restored/$claim/example.db"
  [[ $(sqlite3 -readonly "$work/restored/$claim/example.db" "PRAGMA integrity_check; SELECT id FROM sample;") == $'ok\n42' ]]
done
echo "Passed: active claim rejected, failed stream discarded, both Jellyfin claim backups restored intact."
