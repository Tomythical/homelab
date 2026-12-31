# Security scans

The hosted-runner security workflow runs on relevant pushes to `main`, weekly,
and on manual dispatch for `main` only. It does not run on pull requests, access cluster
credentials, or deploy anything. It has only repository content read access.

Trivy scans repository configuration for HIGH and CRITICAL misconfigurations.
It also scans HIGH and CRITICAL vulnerabilities in image references discovered
in `apps/media-server` YAML, including scalar `image` fields and Helm values
with an `image.repository` and `image.tag`. The artifact contains the config
report, discovered image list, and numbered image reports with an index. Findings
are informational (exit code 0); scanner, discovery, and registry failures fail
the job. Inspect the Actions run and download `security-scan-reports` for
findings. No existing deployment workflow is gated by these results.

Discovery scans static YAML, not rendered Kustomize or Helm charts: chart
implicit defaults, generated images, other Helm value shapes, and images outside
media-server are excluded. Images must be publicly pullable; a private or missing
image is reported as a scanner failure. Mutable tags reflect registry content at
scan time, not necessarily what is running. Configuration scanning is static and
does not establish the live cluster state. Reports expire after 14 days.
