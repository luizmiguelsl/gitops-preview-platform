# GitOps Preview Platform

A reference design for short-lived pull-request environments: one stable URL and
one independent workload per PR, recreated as the commit changes and removed
when the PR closes.

**Why this matters:** engineers can review changes without sharing a staging
environment. CI builds the artifact, GitOps owns the desired state, and the
platform owns lifecycle, isolation, and cleanup. This repository contains
original portfolio/demo code; it does not represent a deployed employer system
or a claim of production performance.

## Quick start — local, no account required

Requirements: Docker Engine or Docker Desktop, Compose v2, an internet
connection to pull the Python base image, and port 8082 free. No AWS account,
Kubernetes cluster, GitHub token, or local language runtime is required.

From the repository root:

```sh
docker compose up -d
docker compose ps
# Optional smoke test once the container is healthy:
bash scripts/smoke.sh
```

Open **http://localhost:8082**. Two seeded PRs (#101 and #102) appear in the
dashboard. Their URLs resolve to distinct, actually running HTTP processes.

If port 8082 is occupied, use `PREVIEW_PORT=18082 docker compose up -d` and
substitute the new port below. If changing the source, rebuild with
`docker compose up --build -d`.

```sh
curl -fsS http://localhost:8082/api/previews
curl -fsS http://localhost:8082/preview/101
curl -fsS http://localhost:8082/preview/102

# Open a new PR; stable URL /preview/42
curl -fsS http://localhost:8082/api/events \
  -H 'Content-Type: application/json' \
  -d '{"action":"opened","pr":42,"sha":"abcdef1234"}'
curl -fsS http://localhost:8082/preview/42

# Push a new commit; same URL, replacement worker
curl -fsS http://localhost:8082/api/events \
  -H 'Content-Type: application/json' \
  -d '{"action":"synchronize","pr":42,"sha":"abcdef5678"}'
curl -fsS http://localhost:8082/preview/42

# Close or merge the PR (idempotent)
curl -fsS http://localhost:8082/api/events \
  -H 'Content-Type: application/json' \
  -d '{"action":"closed","pr":42}'
curl -i http://localhost:8082/preview/42 # HTTP 404

docker compose down
```

The dashboard is read-only; the event API is intentionally local-only, caps the
number of active previews at 10, and validates numeric PR IDs and hexadecimal
revisions. Reopening or resending an event is supported. In the lab, repeats of
an unchanged revision are idempotent; a different revision replaces the worker
while keeping the URL. State is ephemeral, reset on restart. The local
controller processes events in arrival order; it is not a durable webhook
consumer or a Kubernetes emulator.

### What Compose actually runs

```mermaid
flowchart LR
    Reviewer["Reviewer / curl"] -->|"localhost:8082"| Controller["Local lifecycle controller"]
    Controller -->|"spawn + proxy"| A["PR #101 worker"]
    Controller -->|"spawn + proxy"| B["PR #102 worker"]
    Reviewer -->|"JSON lifecycle events"| Controller
    subgraph Container["Restricted Python container"]
      Controller
      A
      B
    end
```

There is one non-root container, no mounted Docker socket, and a separate
loopback HTTP worker **process** for each PR. These workers share the same
container/kernel: they are process isolation, not separate Kubernetes namespaces
or a security boundary against hostile code. The local lab illustrates lifecycle,
routing, and real process teardown. It never executes PR-supplied code and does not
install Argo CD, GitHub, EKS, or simulate AWS APIs.

The same `preview.app` HTTP server is the sample workload in the Helm chart.
Compose runs the local controller instead. Both ARM64 and AMD64 can build locally
using the multi-platform Python base image, with no architecture override.
The ARM64 container and HTTP lifecycle smoke test were verified on Docker Desktop; AMD64 runtime verification remains part of the checklist. See [verification record](VERIFICATION.md).

## Real GitOps architecture (separate from Compose)

```mermaid
flowchart LR
    PR["Trusted PR + preview-approved label"] --> Build["GitHub Actions CI"]
    Build -->|"PR number + exact head SHA"| Registry["GHCR image"]
    PR -->|"poll open labeled PRs"| AppSet["Argo CD ApplicationSet"]
    Base["Protected main: Helm chart"] --> AppSet
    AppSet -->|"reconcile"| App["Argo CD Application"]
    App --> NS["Namespace preview-pr-N"]
    Registry --> Deployment["Deployment / Service"]
    NS --> Deployment
    Deployment --> Ingress["Ingress: pr-N.preview..."]
    Close["PR closed / label removed"] -->|"generator no longer returns PR"| AppSet
    AppSet -->|"delete Application + tracked resources"| NS
```

| Concern | Design |
|---|---|
| Artifact identity | Build and tag the exact PR head as `pr-N-SHA`, avoiding mutable `latest`; production should enforce immutable tags or resolve image digests. |
| Separation of duties | CI has no Kubernetes credentials. ApplicationSet uses a reviewed chart from protected `main`, not manifests from arbitrary PR branches. |
| Admission | Only label same-repository PRs from trusted collaborators `preview-approved`. Untrusted fork code may run read-only tests on isolated GitHub-hosted runners, never the publishing job. |
| Workload boundaries | Reserved namespace per PR; restricted Pod Security labels, non-root execution, read-only root filesystem, no service account token, CPU/memory limits and ResourceQuota. NetworkPolicy blocks pod egress if enforced by cluster CNI; ingress allows TCP 8080 for the demo. |
| Routing | One Ingress rule per namespace. Operator supplies an ingress class, wildcard DNS, and TLS for real network use. |
| Garbage collection | Closing a PR or removing the approval label removes it from the generator. Application deletion finalizer prunes managed resources, including the explicit Namespace manifest for the reserved namespace. Registry tag retention is a separate operation. |
| Reconcile delay | 180-second polling interval; webhook can reduce delay. CI image may not be available on initial sync, so readiness can lag while image pulls retry. |
| Safety | Dedicated preview cluster or account for trusted workloads, no secrets or customer data, no production network access. Namespace isolation alone is not a hostile-code sandbox. |

### Run the Helm workload locally on real Kubernetes (optional)

This optional path requires Docker, `kind`, `kubectl`, and Helm 3. It tests the
actual sample application as a Kubernetes Deployment rather than the Compose
controller. Do not target a shared or production cluster.

```sh
# Dedicated disposable cluster; use a unique name.
kind create cluster --name preview-lab
kubectl config use-context kind-preview-lab

docker build -t preview-demo:local .
kind load docker-image preview-demo:local --name preview-lab

helm upgrade --install preview-pr-42 helm/preview \
  --namespace preview-pr-42 --create-namespace \
  --set-string previewId=42 --set-string revision=abcdef1234
kubectl -n preview-pr-42 rollout status deployment/preview --timeout=120s
kubectl -n preview-pr-42 port-forward service/preview 18042:80
# In another shell: curl -fsS http://localhost:18042/
# Stop port-forward with Ctrl+C, then:
helm uninstall preview-pr-42 --namespace preview-pr-42
kind delete cluster --name preview-lab
```

The optional NetworkPolicy is enforced only with a compatible CNI. The default
kind network does not guarantee policy enforcement. The ingress is disabled in
this Helm-only command; port-forwarding avoids DNS and an ingress controller.

### Enable GitHub + Argo CD previews (operator setup)

This is a runnable reference configuration but requires a dedicated Kubernetes
cluster with Argo CD and its ApplicationSet controller installed. It is not part
of the Compose startup and has not been connected to a live account or cluster.

1. Publish the reviewed repository and protect `main`. If adapting to another
   repository, replace the owner/repository and exact source URL in
   `gitops/project.yaml` and `gitops/applicationset.yaml`.
2. Enable Actions and the repository's package permissions for the trusted
   publishing job. CI builds on GitHub-hosted Linux AMD64; select compatible nodes
   or add a reviewed multi-architecture build job if required.
   After the first trusted image is published, configure GHCR visibility for
   anonymous reads (public artifact) or supply a dedicated read-only pull secret
   through an operator-controlled mechanism. No long-lived credential is included.
3. Install Argo CD using its [official installation guide](https://argo-cd.readthedocs.io/en/stable/getting_started/)
   on the dedicated cluster. Choose and pin a supported release; verify signatures
   or checksums as appropriate. Confirm ApplicationSet is available.
4. Supply an ingress class (for example Traefik if installed) and a preview domain
   with wildcard DNS pointing to that ingress. Replace
   `preview.example.test` and the class in `gitops/applicationset.yaml`.
   Configure certificate issuance/TLS and restrict reviewer access for any
   non-public application before exposing it to a shared network. The included
   chart only demonstrates HTTP; no TLS is configured.
5. In the dedicated cluster context, apply the reviewed operator configuration:

```sh
kubectl config current-context    # verify: dedicated preview cluster
kubectl apply -f gitops/project.yaml
kubectl apply -f gitops/applicationset.yaml
kubectl -n argocd get applicationsets,applications
```

6. Open a same-repository PR from a trusted branch, review it, and apply the
   `preview-approved` label. CI tests and publishes the exact head SHA. The
   ApplicationSet polls and creates `preview-pr-N`. The image may initially be
   pending until CI pushes it. Confirm `kubectl -n preview-pr-N rollout status
   deployment/preview` and open the configured domain.
7. Push a new commit and confirm revision and image update at the same URL.
   Remove the approval label or close the PR and observe Application plus
   namespace deletion. Check GitHub API rate limits; for private repositories use
   an Argo-managed least-privileged read-only token / GitHub App configured
   separately in the generator, never committed.

Use the `preview-pr-*` namespace prefix solely for these generated, disposable
workloads. Do not put externally managed data or other services there, because
namespace deletion removes them too. The project allows Namespace creation due
to this design; fixed source repo, reviewed protected branch, and dedicated cluster
are important. Delayed namespace finalizers can block cleanup: alert on stale
namespaces and investigate before manual deletion. A production design should
separate registry retention, admission control, and cluster RBAC, and enforce a
bounded preview TTL independent of PR state.

## Tests

```sh
# Credential-free test suite (requires Python 3.12+ locally)
python3 -m unittest discover -s tests -v
helm lint helm/preview
helm template preview-pr-42 helm/preview --namespace preview-pr-42 \
  --set namespace.create=true --set ingress.enabled=true \
  --set-string ingress.host=pr-42.preview.example.test
docker compose config
```

GitHub Actions is configured to test the HTTP lifecycle, lint/render Helm, and
smoke-test the seeded routes and lifecycle in Compose on each PR or main branch push.
No GitHub Actions run has been claimed until it actually executes.

Local integration tests exercise open, stable route, duplicate event,
multi-preview isolation, revision replacement, termination of old workers,
close/404, repeat close, and invalid requests. The optional kind and real
Argo/GitHub integration require a separate run (not simulated by these tests).

## Design decisions / next steps

- Prefer an ApplicationSet generator over direct CI writes to the cluster.
  Reconciliation repairs drift and handles close/removal without requiring
  a successful cleanup workflow. Polling trades latency for simpler operations.
- Build only artifacts in CI; a separate, protected chart defines deployable
  resources. A SHA-specific tag identifies provenance by convention.
- Keep the lab small enough for a reviewer to run without cloud accounts or
  credentials. The app is intentionally simple; complexity belongs in the
  lifecycle and controls.
- For a managed EKS target: dedicate preview node capacity, enforce workload
  policy via admission, isolate networks/accounts, add external DNS/cert
  management, cap cloud spend, and manage image expiry. No AWS resources are
  provisioned by this repository.

## Reference documentation

- [Argo CD Pull Request generator](https://argo-cd.readthedocs.io/en/stable/operator-manual/applicationset/Generators-Pull-Request/)
- [Argo CD Application deletion](https://argo-cd.readthedocs.io/en/stable/operator-manual/applicationset/Application-Deletion/)
- [Argo CD project permissions](https://argo-cd.readthedocs.io/en/stable/user-guide/projects/)
- [GitHub Actions safe PR event usage](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target)
- [GitHub Container Registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
- [Docker Compose services](https://docs.docker.com/reference/compose-file/services/)
- [Kubernetes Pod Security Standards](https://kubernetes.io/docs/concepts/security/pod-security-standards/)
