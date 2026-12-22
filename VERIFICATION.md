# Verification record

## Executed in a clean Linux development environment (2026-12-22)

| Check | Result |
|---|---|
| Python 3.12.16 HTTP integration suite | 2 test cases passed; covers full lifecycle, process teardown and invalid requests. |
| Seeded local controller + `scripts/smoke.sh` against a real local HTTP server | Passed: seeded routes, open PR, update revision, close and HTTP 404. |
| Docker Compose v2.39.2 `config --quiet` | Passed; official CLI binary downloaded and checked against official SHA-256. |
| Helm v3.19.0 `lint` | 1 chart linted, 0 failed; official CLI binary checksum verified. |
| Helm `template` with namespace creation + ingress enabled | Passed; rendered Namespace, ResourceQuota, NetworkPolicy, Service, Deployment, Ingress. |
| YAML parsing of Compose, project, ApplicationSet, workflow, rendered chart | Passed. |

## Executed on macOS ARM64 (2026-12-22)

- Docker Engine 29.10.2 / Docker Compose 5.8.1: built the native ARM64 image, started the stack using Compose, confirmed container health, passed the actual HTTP lifecycle smoke script, and shut down the stack.
- The AMD64 Docker image runtime, optional kind deploy, hosted GitHub Actions execution, image publication, actual Argo CD reconciliation, ingress and network policy enforcement remain unverified. These are separate deployment paths, not verified results.
- No AWS resources, remote repository or Kubernetes cluster were created.
