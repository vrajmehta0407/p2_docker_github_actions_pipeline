# Shipyard: Automated Deployment Pipeline with Docker, GitHub Actions & AWS

Shipyard combines a containerized **FastAPI ML & Health Service**, production **GitHub Actions CI/CD workflows**, **GitHub OIDC -> Amazon ECR -> EC2 SSM** deployment automation, idempotent rollback scripts, and an **8-page interactive control plane** built with the Shipyard design system.

## Pipeline Architecture

```
Developer ── git push ──> GitHub (main / PR)
                                │
                       GitHub Actions runner
            ┌───────────────────┼────────────────────┐
         [test]             [build]               [push]
       ruff, pytest     docker buildx         tag :sha, :latest
                                                    │
                                             Amazon ECR (scanOnPush)
                                                    │
                           [deploy] AWS SSM send-command
                                                    │
                         EC2 (Ubuntu 22.04 + Docker)
                         docker pull → stop old → run new → /health check
                                                    │
                               fail? → rollback.sh (previous tag) + Slack alert
```

## Quick Start (Local)

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Open `http://127.0.0.1:8000/` to explore all 8 Shipyard pages:

1. **Board (`/`)** — Pinterest-style Masonry pin board, live search, category chips, pin-to-top, deploy-time bar chart, deployment freeze lock.
2. **Pipelines (`/pipelines`)** — Stage-by-stage inspector, log filtering & `.txt` export, run comparison diff, retry failed runs, broken-commit simulator, GitHub API sync.
3. **ECR Images (`/images`)** — `:sha` / `:latest` inventory, CVE vulnerability scanner, Docker layer breakdown, CycloneDX SBOM export, image pruning.
4. **EC2 & SSM (`/infrastructure`)** — Host metrics, interactive AWS SSM Run Command console, container stdout viewer, `/health` probe policy editor, chaos drill, live ML `/api/predict` playground.
5. **Security & OIDC (`/security`)** — Secret rotation inventory, branch-scoped GitHub OIDC + IAM policy generator, secret leak & pinned-action scanner, repo audit, immutable audit trail.
6. **DORA Analytics (`/analytics`)** — Deployment frequency, lead time, MTTR, change failure rate, stage bottleneck chart, AWS + GHA cost estimator, CSV/JSON report export.
7. **Config Studio (`/tools`)** — Interactive `Dockerfile` / `ci.yml` / `deploy.yml` generator, YAML/Dockerfile linter, Slack & Email failure alert designer.
8. **Docs & Runbooks (`/docs-hub`)** — Interactive clickable architecture map, persistent Phases 1–8 checklist, troubleshooting runbooks, live repo file viewer.

## Docker Build & Run (Phase 1)

```bash
docker build -t shipyard-app:local .
docker run -d --name shipyard-app -p 8000:8000 shipyard-app:local
curl -fsS http://127.0.0.1:8000/health
```

## Required GitHub Secrets & Variables

| Name | Type | Purpose |
|------|------|---------|
| `AWS_ROLE_ARN` | Secret | IAM Role ARN assumed via GitHub OIDC (no static AWS keys) |
| `AWS_ACCOUNT_ID` | Secret | 12-digit AWS account ID |
| `EC2_INSTANCE_ID` | Secret | Target EC2 instance ID for SSM Run Command |
| `SLACK_WEBHOOK_URL` | Secret | Optional Slack incoming webhook for failure notifications |
| `AWS_REGION` | Variable | AWS region (default `us-east-1`) |
| `ECR_REPOSITORY` | Variable | ECR repository name (default `shipyard-app`) |

## AWS Bootstrap (Phase 3)

Run `scripts/aws-setup.sh` after exporting `AWS_REGION`, `AWS_ACCOUNT_ID`, `GITHUB_OWNER`, `GITHUB_REPO`, and `EC2_INSTANCE_ID` to provision ECR (`scanOnPush=true`), the GitHub OIDC provider, branch-scoped IAM deploy role, and the EC2 instance profile (`AmazonEC2ContainerRegistryReadOnly` + `AmazonSSMManagedInstanceCore`).

## Manual & Automatic Rollback (Phases 5–6)

- **Automatic**: If `/health` fails after `deploy.sh`, `.github/workflows/deploy.yml` invokes `scripts/rollback.sh` over AWS SSM and posts a Slack notification.
- **One-command manual rollback**:
  ```bash
  /opt/shipyard/scripts/rollback.sh <account>.dkr.ecr.<region>.amazonaws.com shipyard-app <region> [optional-sha-tag]
  ```

## Troubleshooting

- **OIDC `AssumeRoleWithWebIdentity` error**: Verify `token.actions.githubusercontent.com:sub` matches `repo:<owner>/<repo>:ref:refs/heads/main` and `id-token: write` is set in `deploy.yml`.
- **SSM instance unreachable**: Ensure `amazon-ssm-agent` is running on EC2 and `AmazonSSMManagedInstanceCore` is attached to the EC2 instance profile.
- **Port 8000 already in use**: Run `docker rm -f shipyard-app` before redeploying or check with `ss -tulpn | grep 8000`.
- **Disk full on EC2**: Run `docker image prune -af --filter "until=24h"` (also built into `scripts/deploy.sh`).
