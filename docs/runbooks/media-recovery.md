# Media recovery and storage protection

Scope: the existing `home-cluster` on bare-metal Talos. All examples assume a trusted
administrator workstation. Keep inventories, archives, credentials and decryption
keys outside the public repository. Do not run backups in public CI.

## Before any change

1. Confirm the contexts with `kubectl config current-context` and `talosctl config info`.
   Check Flux readiness and the deployed Git revision. Stop on unexplained drift.
2. Use an encrypted off-node destination, a verified recovery key accessible
   independently of the cluster, and a second independent copy. Check available space.
   Measure each actual directory before maintenance and account for hard links.
   Local-path PVC requests are unsuitable for sizing backups. Never stage backups
   on the production NVMe.
3. Record UTC time, application versions and image digests, Flux revision, PV names,
   claim UIDs, node affinity, paths, numeric ownership and modes in the private
   recovery inventory. Check for symlinks and external targets. Seerr has symlinks.
4. Agree on maintenance downtime and data loss limits. Target daily recovery points
   and an extra snapshot before each change. Keep at least the last known good copy
   until a replacement passes a restore test. There is no scheduled backup in this PR.

## Protect the claims

Run from the repository root:

```sh
bash scripts/check-media-storage.sh
bash scripts/test-media-backup.sh
bash scripts/plan-media-retention.sh | jq 'map(.claim)'
```

The first checks Kustomize output and the Seerr chart digest. The second runs an
offline mock with real GnuPG and SQLite. The third only reads PV and PVC metadata.
The inventory is pinned to 18 claims, including the retained Jellyfin v12 claim. Review the scripts when the
inventory or Seerr chart changes.

* Reconcile the Flux prune annotations and Seerr's Helm `keep` annotation through
  a reviewed PR. Verify the annotations on all live claims **before** moving,
  disabling or renaming a workload. Helm may orphan a retained PVC; plan ownership
  explicitly on reinstall. Neither annotation prevents direct deletion, namespace
  deletion, disk loss or writes by a compromised application.
* `local-path-retain` is opt-in for **new** PVCs. Leave existing class names,
  selectors, PV names and workload mounts unchanged. Do not recreate claims to
  alter reclaim policy.
* The provisioner owns existing PVs outside Flux. After explicit approval for this
  one-time operation, generate a fresh plan into a private file, review each claim
  and apply its JSON Patch using `kubectl patch pv` with `--type=json`. Check the
  exact context and PV name again. First use `--dry-run=server` under that approval.
  Stop on any failure. The tests reject a changed resource or binding. Do not
  remove the tests or commit live PV identifiers. An empty plan after successful
  validation means all 18 bound PVs have `Retain`.
* A partial change is safe to leave in place. Regenerate the plan to resume.
  Retain these protections during application rollback. A released PV requires
  manual recovery; never clear its claim reference automatically.

## Cold application backup

The backup script supports one of the 16 non-PostgreSQL configuration or metadata
claims at a time. It requires Bash, `kubectl`, `talosctl`, `jq`, Git, `shasum`,
GnuPG with a trusted encryption recipient, and a destination supporting hard links.
Use a private directory (0700) on an encrypted filesystem. Confirm a separate
recovery operator can decrypt a test message first.

1. In a dedicated approved Flux maintenance change, stop every writer to the
   selected claim. Use the existing Deployment or Helm controls, keep all PVCs
   declared and prevent automatic restarts. Wait for a clean shutdown and for the
   pods to disappear. A Kubernetes `ReadWriteOnce` volume can have multiple users.
2. For Jellyfin, capture the **whole** configuration volume, including any SQLite
   journal files. Keep the same application version for the initial restore.
   Capture both Audiobookshelf claims during one outage. Capture PostgreSQL separately.

   ```sh
   bash scripts/backup-media-config.sh pvc-jellyfin-config "$BACKUP_DIR" "$RECOVERY_FINGERPRINT"
   ```

   Use `pvc-jellyfin-config-v12` when backing up the upgraded deployment.

   The script checks the claim binding and pod references, then streams the Talos
   archive to GnuPG. It cannot detect transient writers between checks or host
   processes. It does not pause Flux or change the cluster. Record the output hash
   in a protected inventory separate from the archive.
3. Confirm successful completion, verify the hash on the destination and check
   the archive on the recovery machine with `set -o pipefail` and
   `gpg --decrypt "$ARCHIVE" | tar -tzf - >/dev/null`. An empty or incomplete
   configuration is a failed backup. Resume the original version by reverting
   only the maintenance change through Git. Check private access and application health.
4. Restore a second copy in a disposable, network-isolated Linux environment
   with no production credentials or mounts. Check archive paths and symlink
   targets privately before extraction. Preserve numeric owners, modes and
   relative paths. Never extract over a live PVC. Check each SQLite database
   with `PRAGMA integrity_check` on the copy, keeping WAL files together.
5. Start the original pinned image with the restored copy, no tailnet sidecar,
   no Kubernetes token and no external integrations. Use a representative read-only
   media sample at the same paths. Disable scheduled scans until paths are present.
   Verify accounts, watched state, libraries, plugins and sample playback. Record
   the result and elapsed restore time. A successful archive listing alone is insufficient.

## Streamystats PostgreSQL

Use an approved database maintenance session. The database runs PostgreSQL 17 with
VectorChord. Record the exact image and extension versions. Take a custom-format
`pg_dump` of the application database using an authorised database session and
stream it directly into encryption. Keep credentials out of arguments, logs,
shell history and Git. Record required roles, grants and extensions independently.
Do not copy a running PostgreSQL data directory as a substitute for a consistent dump.

Restore into an empty isolated instance with matching extensions. Check
`pg_restore --list`, then perform the actual restore with `--exit-on-error`.
Verify ownership, key table counts, migrations and a Streamystats read/write
smoke test. Use a new credential for recovery. Complete this before any database
credential rotation.

## Media and bare-metal recovery

* Copy the shared library separately to independently powered storage. Preserve
  hard links, directory layout and numeric permissions. Quiesce download/import
  jobs for the final incremental copy. Compare checksums and play a sample from
  the destination. Avoid destructive mirroring and avoid following external symlinks.
* Back up etcd with `talosctl -n "$CONTROL_PLANE_IP" etcd snapshot "$PRIVATE_DIR/db.snapshot"`
  using a fresh, access-restricted directory on an encrypted recovery volume. In
  Talos 1.12.2 this command writes a file and an intermediate `.part`, not a
  stdout stream. Record snapshot hash, revision and size. Protect the snapshot
  as secret-bearing data and encrypt before replication. Validate with a compatible
  `etcdutl snapshot status` and rehearse isolated recovery.
* Escrow the original Talos machine configuration, cluster PKI, disk layout,
  extension set, Flux bootstrap access and Doppler recovery access independently.
  Never print or commit those materials. An etcd snapshot excludes local PVC bytes.
* Rehearse on isolated replacement hardware with production networking and Flux
  synchronisation blocked. Follow the [Talos 1.12 recovery procedure](https://docs.siderolabs.com/talos/v1.12/build-and-extend-talos/cluster-operations-and-maintenance/disaster-recovery).
  Do not wipe `EPHEMERAL` on the Beelink: `/opt` shares the NVMe filesystem with
  `/var`. Validate restored paths, PV bindings and node affinity before starting
  consumers. A fresh cluster needs deliberately pre-bound volumes or a controlled
  data restore into new claims. An empty auto-created directory can look healthy.
* Restore one application at a time. Keep the old node and recovery copies intact.
  If validation fails, stop the replacement, preserve its evidence and return
  to the known-good instance. Never run two writers or duplicate production
  Tailscale identities. Roll back schema upgrades with the matching pre-upgrade
  data **and** application version.
