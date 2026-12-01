# Architecture: Docker + GitHub Actions to AWS

## Pipeline diagram
```
Developer ── git push ──> GitHub (main)
                              │
                     GitHub Actions runner
          ┌───────────────────┼────────────────────┐
       [test]             [build]               [push]
     pytest, ruff     docker buildx         tag :sha, :latest
                                                  │
                                           Amazon ECR
                                                  │
                         [deploy] AWS SSM send-command
                                                  │
                       EC2 (Docker installed)
                       docker pull → stop old → run new → /health check
                                                  │
                             fail? → run previous tag (rollback)
```

## Components
| Component | Choice | Why |
|-----------|--------|-----|
| CI/CD | GitHub Actions | Native to repo |
| Container | Docker, python:3.12-slim | Small, reproducible |
| Registry | Amazon ECR | Private, IAM auth, scanning |
| Auth | GitHub OIDC to IAM role | No stored keys |
| Remote exec | SSM Run Command | No open SSH needed |
| Runtime | Docker on EC2 | Simple, matches Project 1 |

## Repository layout
```
.github/workflows/ci.yml
.github/workflows/deploy.yml
Dockerfile
.dockerignore
scripts/deploy.sh        # runs on EC2
scripts/rollback.sh
app/ tests/
```

## Workflow outline (deploy.yml)
1. Checkout, set up Buildx with cache.
2. `aws-actions/configure-aws-credentials` using the OIDC role.
3. Login to ECR, build and push `:sha` and `:latest`.
4. `aws ssm send-command` runs `deploy.sh <sha>` on the instance.
5. Poll `/health`; on failure run `rollback.sh`.

## IAM
- GitHub role: ECR push, `ssm:SendCommand` on the one instance, trust limited to this repo and branch.
- EC2 instance role: ECR pull, SSM core.

## Security
Pin action versions, enable ECR scan on push, run container as non-root, keep `.env` out of the image.

## Observability
Workflow run logs, `docker logs`, CloudWatch agent (optional), failure notification.
