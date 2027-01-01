#!/usr/bin/env bash
set -eu

root=$(cd "$(dirname "$0")/../../../.." && pwd)
tmp=$(mktemp -d "${TMPDIR%/}/sabnzbd-init-test.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/config" "$tmp/init"
if command -v gsed > /dev/null; then
  mkdir "$tmp/bin"
  ln -s "$(command -v gsed)" "$tmp/bin/sed"
  export PATH="$tmp/bin:$PATH"
fi
touch "$tmp/config/settings.json"
yq -r 'select(.data."init-sabnzbd.sh" != null) | .data."init-sabnzbd.sh"' "$root/apps/media-server/sabnzbd/configmap.yaml" |
  sed "s|/sabnzbd-config|$tmp/config|g; s|/init-sabnzbd|$tmp/init|g" > "$tmp/init.sh"

for state in enabled disabled missing; do
  {
    printf '[before]\ndirect_unpack = 9\n[misc]\n'
    case "$state" in
      enabled) printf 'direct_unpack = 1\n' ;;
      disabled) printf 'direct_unpack = 0\n' ;;
    esac
    cat <<'EOF'
verify_xff_header = 1
xff_trusted_hosts = 10.244.0.0/16
host_whitelist = media.local, sabnzbd, sabnzbd.media-server, sabnzbd.media-server.svc.cluster.local, sabnzbd.ratfish-company.ts.net
local_ranges = 100.64.0.0/10, 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16
direct_unpack_threads = 3
unrelated = preserved
[other]
direct_unpack = 7
unrelated = preserved too
EOF
  } > "$tmp/config/sabnzbd.ini"
  chmod 640 "$tmp/config/sabnzbd.ini"
  cat > "$tmp/expected" <<'EOF'
[before]
direct_unpack = 9
[misc]
direct_unpack = 0
verify_xff_header = 1
xff_trusted_hosts = 10.244.0.0/16
host_whitelist = media.local, sabnzbd, sabnzbd.media-server, sabnzbd.media-server.svc.cluster.local, sabnzbd.ratfish-company.ts.net
local_ranges = 100.64.0.0/10, 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16
direct_unpack_threads = 3
unrelated = preserved
[other]
direct_unpack = 7
unrelated = preserved too
EOF
  bash "$tmp/init.sh" > /dev/null
  diff -u "$tmp/expected" "$tmp/config/sabnzbd.ini"
  test "$(python3 -c 'import os,sys; print(oct(os.stat(sys.argv[1]).st_mode & 0o777))' "$tmp/config/sabnzbd.ini")" = 0o640
  bash "$tmp/init.sh" > /dev/null
  diff -u "$tmp/expected" "$tmp/config/sabnzbd.ini"
  test "$(python3 -c 'import os,sys; print(oct(os.stat(sys.argv[1]).st_mode & 0o777))' "$tmp/config/sabnzbd.ini")" = 0o640
  echo "$state: PASS (scoped, mode preserved, idempotent)"
done
