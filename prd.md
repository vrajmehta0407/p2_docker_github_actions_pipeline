# PRD: Automated Deployment Pipeline with Docker & GitHub Actions

## 1. Problem
Manual deployments to EC2 are slow, error-prone and undocumented. Every release should be a git push.

## 2. Goals
- Push to `main` runs tests, builds a Docker image, pushes to Amazon ECR and deploys to EC2.
- Total pipeline time under 5 minutes.
- One-command rollback to any previous image.
- No long-lived AWS keys stored in GitHub.

## 3. Non-goals (v1)
Kubernetes, blue/green deploys, multi-environment promotion, Terraform.

## 4. Users
- **Developer**: pushes code and watches the run.
- **Maintainer**: manages secrets, rolls back, reads logs.

## 5. Functional requirements
| ID | Requirement | Priority |
|----|-------------|----------|
| F1 | Dockerfile for the app (the ML API from Project 1) | Must |
| F2 | Workflow `ci.yml` runs lint and tests on every PR | Must |
| F3 | Workflow `deploy.yml` builds and pushes on merge to main | Must |
| F4 | Images tagged with commit SHA and `latest` | Must |
| F5 | Deploy to EC2 via AWS SSM send-command (or SSH fallback) | Must |
| F6 | Post-deploy health check; fail the run if unhealthy | Should |
| F7 | Auto-rollback to previous tag on failed health check | Should |
| F8 | Slack or email notification on failure | Could |

## 6. Non-functional requirements
Secrets in GitHub Secrets and OIDC; layer caching for faster builds; idempotent deploy script; image scanning enabled on ECR.

## 7. Success metrics
Pipeline duration, deploy success rate, mean time to rollback, number of manual steps (target 0).

## 8. Milestones
1. Dockerize locally. 2. CI workflow. 3. ECR + IAM (OIDC). 4. Deploy workflow. 5. Health check and rollback. 6. Docs.

## 9. Risks
IAM over-permission (scope policies); disk fill from old images (prune job); failed deploy leaves outage (health check and rollback).
