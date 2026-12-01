# Master Prompt: Build the Docker + GitHub Actions Deployment Pipeline

Paste this into Claude Code, Cursor or any coding agent. Attach `prd.md`, `architecture.md` and `design.md`. Use the FastAPI app from Project 1 (or a tiny one with `/health`).

---
You are a senior DevOps engineer. Build the pipeline described in the attached docs. Work in phases and stop after each one with verification steps.

**Stack:** Docker, GitHub Actions, Amazon ECR, EC2 (Ubuntu 22.04), AWS CLI, SSM, GitHub OIDC.

**Phase 1: Dockerize.** Write a multi-stage `Dockerfile` (python:3.12-slim, non-root user, healthcheck) and `.dockerignore`. Show `docker build` and `docker run` commands and confirm `/health` locally.

**Phase 2: CI.** `.github/workflows/ci.yml`: on pull request, run ruff and pytest with pip caching.

**Phase 3: AWS setup.** Give exact AWS CLI commands for: ECR repository with scan on push, GitHub OIDC provider, IAM role trusted only to this repo's main branch with least-privilege policy, EC2 instance profile (ECR read, SSM), and installing Docker plus SSM agent on EC2.

**Phase 4: Deploy workflow.** `.github/workflows/deploy.yml`: on push to main, needs CI, configure AWS credentials via OIDC, Buildx with cache, push `:sha` and `:latest` to ECR, then `aws ssm send-command` to run `scripts/deploy.sh <sha>`.

**Phase 5: Scripts.** `deploy.sh` (ECR login, pull, stop old container, run new with env file, wait for `/health`, record last good tag) and `rollback.sh` (run last good tag). Both idempotent. Add an image prune step.

**Phase 6: Safety.** Fail the workflow on an unhealthy deploy, auto-run rollback, add a failure notification (Slack webhook or email), pin all action versions.

**Phase 7: Dashboard.** Use `ui_prototype.html` as the visual reference for a status page listing recent runs via the GitHub API (colors from design.md).

**Phase 8: Docs.** README with the pipeline diagram, setup checklist, required secrets, rollback guide and troubleshooting (OIDC trust errors, SSM not reachable, port in use).

**Rules:** no static AWS keys; explain every IAM permission; keep commands copy-pasteable; ask before assuming region, account ID or repo name.

**Definition of done:** a commit to main appears on EC2 within five minutes, a deliberately broken commit rolls back automatically, and a manual rollback works with one command.
