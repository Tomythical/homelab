# Homelab agent instructions

This is a production, single-node Kubernetes homelab (4 CPU, 16 GB RAM) managed through Flux GitOps. Keep changes resource-conscious and validate them carefully.

- Source control is authoritative: change manifests in Git; never manually apply resources or perform a kubectl rollback. Use Git revert for rollbacks.
- Never commit secrets. Use ExternalSecrets with Doppler; preserve existing storage, networking, and security boundaries.
- Keep Kubernetes resources within the repository's existing app, infrastructure, namespace, Kustomize, and Flux dependency conventions.
- Validate affected manifests and builds locally before proposing changes. Do not deploy or reconcile manually without explicit authorization.

## Reference triggers

Read the relevant sections of [docs/agent-reference.md](docs/agent-reference.md) before:

- **Homelab changes:** modifying manifests, resource configuration, security, secrets, storage, networking, Flux, or repository structure. Consult the code style, security, deployment, and architecture sections.
- **Builds and validation:** building containers or Helm charts, validating manifests, or testing changes. Consult the build/lint/test commands and testing strategy.
- **Operations:** investigating Flux, cluster health, monitoring, logs, resource usage, or rollback. Consult the Flux-specific guidelines, monitoring, workflow, and command reference. Commands that apply resources are examples, not authorization to bypass GitOps.

The reference preserves the original project guidance; inspect only the sections relevant to the task.
