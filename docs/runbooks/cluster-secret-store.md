# ClusterSecretStore namespace scope

`doppler-auth-api` is restricted to `hermes-agent`, `media-server`,
`monitoring`, `opencode`, and `waha`: the namespaces with live
ClusterSecretStore consumers when this scope was proposed. The condition is a
namespace boundary, not a per-key Doppler authorization boundary. A principal
that can create or modify ExternalSecrets in an allowed namespace can request
other keys accessible to this store's Doppler token. Review RBAC, workload
creation rights, and provider token permissions separately. ESO's aggregated
`admin` and `edit` roles grant ExternalSecret write access; Flux controllers
have cluster-admin. Do not treat application read-only roles as a complete RBAC
audit.

## Before merging

1. Refresh the live inventory without printing Secret values. Use the explicit
   authorized cluster endpoint and list ExternalSecrets' namespace, name,
   `spec.secretStoreRef`, and per-entry `sourceRef` store/generator references.
   Also inspect ClusterExternalSecrets, PushSecrets, ClusterPushSecrets, and
   generators; check their references and generated consumers. Compare the
   result with the proposed allowlist and the rendered Git manifests.
2. Confirm each live consumer is Ready and that no new or pending consumer is
   excluded. ESO v1.3.1 and its live ClusterSecretStore CRD must support
   `spec.conditions[].namespaces`. Validate the Kustomize render against that
   live CRD schema offline; do not apply or reconcile manually.
3. Verify the currently deployed Authentik ExternalSecret: it uses a namespaced
   SecretStore, while the disabled Git manifest
   `infra/authentik/external-secret.yaml` references the ClusterSecretStore.
   Resolve any drift before enabling Authentik; don't infer the live state from
   the disabled manifest.
4. Review readiness and Flux dependencies after an authorized Git merge.
   Excluded consumers can stop refreshing even if existing Kubernetes Secrets
   remain; applications may appear healthy until a refresh or rotation is needed.

## Dormant consumers

Journiv (`apps/journiv/external-secret.yaml`), WAHA padel-booking
(`apps/waha/padel-booking/external-secret.yaml`), Authentik, and Pomerium
(`infra/pomerium/external-secret.yaml`) are disabled in their parent
kustomizations. WAHA is already allowed; the others must be assessed before
activation. In the same reviewed Git change that enables an application, either
add its namespace to the condition or migrate its references to a properly
provisioned namespaced SecretStore. Check all its references and readiness
before relying on rotation. OpenClaw's dormant manifests already refer to a
namespaced SecretStore.

## Rollback

If an intended consumer cannot refresh, revert the scope change in Git and let
Flux reconcile normally. Check the store and affected ExternalSecret Ready
conditions and refresh times without exposing secret values. Do not use
`kubectl apply` or `kubectl rollback` to bypass GitOps.
