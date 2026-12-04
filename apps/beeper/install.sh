#!/bin/sh
set -eu

# Linux x64 stable artifacts from the Beeper Server update feed and beeper/cli releases.
server_version=4.3.366
server_sha512=918ede8cf0ab46a73d6f099932571f11b7e3dec1551e1e59e8a098771d3ad6247895f30483bf190f46389cecccef0b01e89c198acfaa61d85293ce59668f905b
cli_version=0.6.4
cli_sha256=7ad669ff7d8fd2032e8c324edc279ecb18282f628e11a06beab17b7a74bade8a

runtime_dir=$1
work_dir=$(mktemp -d)
trap 'rm -rf "$work_dir"' EXIT

server_archive="beeper-server-${server_version}-linux-x64"
cli_archive="beeper-cli-${cli_version}-linux-x64"
curl -fsSL --retry 3 --connect-timeout 15 --max-time 180 --proto '=https' \
  -o "$work_dir/server.tgz" \
  "https://beeper-desktop.download.beeper.com/builds/$server_archive.tar.gz"
printf '%s  %s\n' "$server_sha512" "$work_dir/server.tgz" | sha512sum -c -
tar -xOzf "$work_dir/server.tgz" "$server_archive/beeper-server" > "$work_dir/beeper-server"
rm "$work_dir/server.tgz"

curl -fsSL --retry 3 --connect-timeout 15 --max-time 180 --proto '=https' \
  -o "$work_dir/cli.tgz" \
  "https://github.com/beeper/cli/releases/download/v$cli_version/$cli_archive.tar.gz"
printf '%s  %s\n' "$cli_sha256" "$work_dir/cli.tgz" | sha256sum -c -
tar -xOzf "$work_dir/cli.tgz" ./bin/beeper > "$work_dir/beeper"

install -m 0755 "$work_dir/beeper-server" "$work_dir/beeper" "$runtime_dir/"
