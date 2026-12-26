# Streamystats database credential rotation

Treat the password declared in the public manifest as compromised. Do not open
the file to copy the password or test it. The database, job server and Next.js
workload reference the same Secret. The existing `streamystats-secrets`
ExternalSecret covers separate application keys. Leave those keys alone.

1. Verify database reachability is limited, review possible reuse and assess
   authentication history through an authorised, redacted channel. The database
   is a ClusterIP and the current Flannel deployment lacks workload policy enforcement.
   Escalate signs of unauthorised access immediately.
2. Complete the isolated Streamystats restore and application read/write test in
   [Media recovery and storage protection](media-recovery.md#streamystats-postgresql).
   Take a fresh encrypted dump before cutover. Confirm the actual login role,
   database and ownership privately. Test that an authorised Kubernetes
   administrator can connect over the PostgreSQL Unix socket with `PGPASSWORD`
   and `PGPASSFILE` unset. This is the recovery path if clients lose access. Verify
   it again after the database pod is recreated. An initialisation environment
   variable change does not change a password in an existing data directory.
3. In Doppler, prepare the matching database and role names and a newly generated
   unique password. Use 32 random bytes encoded as hex so the password is safe
   in the deployments' interpolated `DATABASE_URL`. Keep the role and database
   names unchanged. The separate target lets Flux and External Secrets manage
   distinct Secret objects. Mapping:

   | Doppler key | New Secret `streamystats-postgres-v2` key |
   | --- | --- |
   | `STREAMYSTATS_POSTGRES_USER` | `POSTGRES_USER` |
   | `STREAMYSTATS_POSTGRES_DB` | `POSTGRES_DB` |
   | `STREAMYSTATS_POSTGRES_PASSWORD` | `POSTGRES_PASSWORD` |

4. In a first PR reference the staged `postgres-external-secret.yaml` in
   `apps/media-server/streamystats/kustomization.yaml`. Verify successful reconciliation
   through ExternalSecret status only. Do not expose Secret objects in CI or diffs.
   `deletionPolicy: Retain` covers provider-side key deletion. With `creationPolicy: Owner`,
   deleting this ExternalSecret can still garbage-collect its target.
5. During the approved outage:
   - Scale both client deployments to zero through GitOps. Wait for Flux to apply
     the expected revision and for both clients' pods to disappear.
   - Set the login password from Doppler via `psql`'s `\password` over the
     administrator socket, using protected stdin. Terminate other sessions
     authenticated as that role; password changes do not invalidate existing
     sessions. Verify a fresh TCP connection with the new credential.
   - Update the `secretKeyRef` sets in `db.yaml`, `server.yaml` and `webpage.yaml`
     through GitOps while the clients stay at zero replicas. The database
     Deployment uses `Recreate`. Wait for the replacement database pod, verify
     that its original PVC is bound, and repeat the fresh connection check.
   - Restore both clients' original replica counts through GitOps. Verify the
     private app, a database-backed read, and scheduled work with fresh sessions.
6. After all consumers have migrated, remove the old Secret manifest and its
   Kustomization entry in a separately approved change. Agree on a review method
   that does not republish the old credential as a removed line before opening
   that change. Assess Git history, forks, caches and clones separately. History
   cleanup requires independent coordination and approval.
7. If cutover fails, keep clients stopped, use the independent administrator
   session to set a fresh recovery credential and resynchronise through Doppler.
   Never revert to the exposed password. Document recovery and verify the old
   role credentials are invalidated without replaying them.

Homepage's service-account token declaration has no tracked data block. Review
its runtime permissions and token lifecycle separately; no token value is needed.
