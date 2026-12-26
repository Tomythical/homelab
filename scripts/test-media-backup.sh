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
case " $* " in
  *" config current-context "*) echo admin@home-cluster ;;
  *" get pvc "*) echo "{\"metadata\":{\"uid\":\"$uid\"},\"spec\":{\"storageClassName\":\"local-path\",\"volumeName\":\"pvc-$uid\"},\"status\":{\"phase\":\"Bound\"}}" ;;
  *" get pv "*)
    echo "{\"spec\":{\"claimRef\":{\"namespace\":\"media-server\",\"name\":\"pvc-jellyfin-config\",\"uid\":\"$uid\"},
      \"hostPath\":{\"path\":\"/opt/local-path-provisioner/pvc-${uid}_media-server_pvc-jellyfin-config\"},
      \"nodeAffinity\":{\"required\":{\"nodeSelectorTerms\":[{\"matchExpressions\":[{\"key\":\"kubernetes.io/hostname\",\"operator\":\"In\",\"values\":[\"test-node\"]}]}]}}},
      \"status\":{\"phase\":\"Bound\"}}" ;;
  *" get node "*) echo '{"status":{"addresses":[{"type":"InternalIP","address":"192.0.2.1"}]}}' ;;
  *" get pods "*) if [[ ${BUSY:-} == yes ]]; then echo pvc-jellyfin-config; fi ;;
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
"${backup[@]}" >/dev/null
gpg --batch --decrypt "$work/out/"*.gpg 2>>"$work/gpg.log" | tar -xzf - -C "$work/restored"
cmp "$work/source/example.db" "$work/restored/example.db"
[[ $(sqlite3 -readonly "$work/restored/example.db" "PRAGMA integrity_check; SELECT id FROM sample;") == $'ok\n42' ]]
echo "Passed: active claim rejected, failed stream discarded, encrypted SQLite fixture restored intact."
