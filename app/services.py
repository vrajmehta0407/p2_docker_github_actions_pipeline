"""Business logic for Shipyard pipelines, security, generators, SSM, and ML API."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import uuid
from typing import Any

import yaml

from app.db import utc_now_iso
from app.models import (
    ConfigStudioRequest,
    CostEstimateRequest,
    LintScanRequest,
    OidcGeneratorRequest,
    PredictRequest,
)


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def add_audit(conn: sqlite3.Connection, actor: str, action: str, target: str, detail: str) -> None:
    conn.execute(
        "INSERT INTO audit_log(actor, action, target, detail, created_at) VALUES (?, ?, ?, ?, ?)",
        (actor, action, target, detail, utc_now_iso()),
    )


def append_container_log(conn: sqlite3.Connection, line: str) -> None:
    raw = get_setting(conn, "container_logs", "[]")
    logs: list[str] = json.loads(raw)
    logs.append(line)
    set_setting(conn, "container_logs", json.dumps(logs[-60:]))


def run_pipeline_simulation(
    conn: sqlite3.Connection,
    *,
    branch: str,
    commit_message: str,
    author: str,
    workflow_type: str,
    simulate_failure: str,
) -> dict[str, Any]:
    """Create and execute a realistic CI/CD pipeline run backed by SQLite state."""
    frozen = get_setting(conn, "deploy_freeze", "false") == "true"
    if frozen and workflow_type == "deploy.yml":
        raise ValueError("Deployment freeze is active. Unfreeze deployments before triggering deploy.yml.")

    max_num = conn.execute("SELECT COALESCE(MAX(run_number), 45) FROM pipeline_runs").fetchone()[0]
    run_number = int(max_num) + 1
    sha = hashlib.sha1(f"{run_number}:{branch}:{commit_message}:{uuid.uuid4()}".encode()).hexdigest()[:7]

    active_tag = get_setting(conn, "active_tag", "a91f3c2")
    probe = json.loads(get_setting(conn, "probe_config", "{}"))
    auto_rollback = bool(probe.get("auto_rollback", True))

    test_dur = 27
    build_dur = 79 if workflow_type == "deploy.yml" else 64
    push_dur = 31 if workflow_type == "deploy.yml" else 0
    deploy_dur = 66 if workflow_type == "deploy.yml" else 0

    status = "passed"
    failed_stage: str | None = None
    tests_total = 32
    tests_passed = 32
    image_size = round(180.4 + (run_number % 5) * 0.4, 1)
    rollback_triggered = 0
    rolled_back_to: str | None = None

    logs: list[tuple[str, str, str]] = [
        ("test", "INFO", f"Checked out {branch}@{sha} ({commit_message})"),
        ("test", "INFO", "Restored pip cache; running ruff check app tests && pytest -v"),
    ]

    if simulate_failure == "test":
        status = "failed"
        failed_stage = "test"
        tests_passed = 30
        build_dur = 0
        push_dur = 0
        deploy_dur = 0
        image_size = 0.0
        logs.append(("test", "ERROR", "ruff/pytest failed: 2 assertions failed in test_pipeline_gate"))
    else:
        logs.append(("test", "INFO", f"ruff clean · {tests_passed}/{tests_total} tests passed in {test_dur}s"))
        logs.append(("build", "INFO", f"Docker Buildx built linux/amd64 image ({image_size} MB, GHA cache hit)"))

        if workflow_type == "deploy.yml":
            logs.append(("push", "INFO", f"Pushed :{sha} and :latest to Amazon ECR (scanOnPush=true)"))
            _insert_ecr_image(conn, sha, image_size, clean=(simulate_failure != "healthcheck"))
            logs.append(("deploy", "INFO", f"SSM SendCommand executing deploy.sh {sha} on EC2"))

            if simulate_failure == "healthcheck":
                failed_stage = "deploy"
                deploy_dur = 94
                logs.append(("deploy", "ERROR", f"GET {probe.get('health_path', '/health')} returned HTTP 503"))
                if auto_rollback:
                    status = "rolled_back"
                    rollback_triggered = 1
                    rolled_back_to = active_tag
                    logs.append(("rollback", "WARN", f"Auto-rollback triggered -> executing rollback.sh {active_tag}"))
                    logs.append(("rollback", "INFO", f"Restored {active_tag}; /health returned 200 OK"))
                    conn.execute(
                        """
                        INSERT INTO notifications(channel, target, severity, title, message, delivered, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            "slack",
                            "#ops-deploys",
                            "critical",
                            f"Run #{run_number} auto-rollback triggered",
                            f"Deploy {sha} failed {probe.get('health_path', '/health')} check. Restored {active_tag}.",
                            1,
                            utc_now_iso(),
                        ),
                    )
                    append_container_log(
                        conn,
                        f"WARNING:  Deploy {sha} failed healthcheck; rollback.sh restored {active_tag}",
                    )
                else:
                    status = "failed"
                    append_container_log(conn, f"ERROR:    Deploy {sha} failed healthcheck (auto-rollback disabled)")
            else:
                set_setting(conn, "last_good_tag", active_tag)
                set_setting(conn, "active_tag", sha)
                set_setting(conn, "container_uptime_sec", "4")
                logs.append(("deploy", "INFO", f"GET {probe.get('health_path', '/health')} 200 OK; pruned old images"))
                append_container_log(
                    conn, f'INFO:     Switched EC2 container to tag {sha} - "GET /health HTTP/1.1" 200 OK'
                )

    total_duration = test_dur + build_dur + push_dur + deploy_dur
    cur = conn.execute(
        """
        INSERT INTO pipeline_runs (
            run_number, workflow, branch, commit_sha, commit_message, author,
            status, failed_stage, duration_seconds, test_duration, build_duration,
            push_duration, deploy_duration, tests_passed, tests_total, image_size_mb,
            rollback_triggered, rolled_back_to, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_number,
            workflow_type,
            branch,
            sha,
            commit_message,
            author,
            status,
            failed_stage,
            total_duration,
            test_dur,
            build_dur,
            push_dur,
            deploy_dur,
            tests_passed,
            tests_total,
            image_size,
            rollback_triggered,
            rolled_back_to,
            utc_now_iso(),
        ),
    )
    run_id = cur.lastrowid
    for stage, level, msg in logs:
        conn.execute(
            "INSERT INTO run_logs(run_id, stage, level, message, ts) VALUES (?, ?, ?, ?, ?)",
            (run_id, stage, level, msg, utc_now_iso()),
        )

    add_audit(
        conn,
        author,
        f"pipeline.{status}",
        f"run:#{run_number} ({sha})",
        f"{workflow_type} on {branch} finished with status={status}",
    )

    row = conn.execute("SELECT * FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone()
    return dict(row)


def _insert_ecr_image(conn: sqlite3.Connection, tag: str, size_mb: float, clean: bool = True) -> None:
    digest = "sha256:" + hashlib.sha256(tag.encode()).hexdigest()[:20]
    layers = [
        {"name": "python:3.12-slim base", "size_mb": 114.2, "cached": True},
        {"name": "/opt/venv dependencies", "size_mb": 54.6, "cached": True},
        {"name": "non-root user shipyard (uid 10001)", "size_mb": 1.4, "cached": True},
        {"name": "COPY app ./app", "size_mb": round(max(4.0, size_mb - 170.2), 1), "cached": False},
    ]
    sbom = [
        {"name": "fastapi", "version": "0.125.0", "license": "MIT"},
        {"name": "uvicorn", "version": "0.40.0", "license": "BSD-3-Clause"},
        {"name": "pydantic", "version": "2.12.5", "license": "MIT"},
        {"name": "PyYAML", "version": "6.0.3", "license": "MIT"},
    ]
    cves = [] if clean else [{"id": "CVE-2025-4012", "pkg": "uvicorn", "severity": "MEDIUM", "fixed_in": "0.40.1"}]
    conn.execute(
        """
        INSERT OR REPLACE INTO ecr_images (
            tag, digest, size_mb, arch, python_version, scan_status,
            crit_cves, high_cves, med_cves, low_cves, cves_json,
            layers_json, sbom_json, pushed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            tag,
            digest,
            size_mb,
            "linux/amd64",
            "3.12.8",
            "clean" if clean else "warning",
            0,
            0,
            0 if clean else 1,
            2,
            json.dumps(cves),
            json.dumps(layers),
            json.dumps(sbom),
            utc_now_iso(),
        ),
    )


def perform_rollback(conn: sqlite3.Connection, target_tag: str, reason: str, actor: str) -> dict[str, Any]:
    """Perform an idempotent manual rollback to an existing ECR tag."""
    img = conn.execute("SELECT * FROM ecr_images WHERE tag = ?", (target_tag,)).fetchone()
    if not img:
        raise ValueError(f"Image tag '{target_tag}' not found in ECR inventory.")

    previous_active = get_setting(conn, "active_tag", "a91f3c2")
    set_setting(conn, "last_good_tag", previous_active)
    set_setting(conn, "active_tag", target_tag)
    set_setting(conn, "container_uptime_sec", "2")

    cmd_id = f"ssm-{uuid.uuid4().hex[:8]}"
    instance_id = get_setting(conn, "ec2_instance_id", "i-0a1b2c3d4e5f67890")
    region = get_setting(conn, "aws_region", "us-east-1")
    ecr_repo = get_setting(conn, "ecr_repo", "shipyard-app")

    stdout = (
        f"[rollback] Rolling back from {previous_active} to {target_tag}\n"
        f"[deploy] Pulling 123456789012.dkr.ecr.{region}.amazonaws.com/{ecr_repo}:{target_tag}\n"
        f"[deploy] Health check passed on attempt 1 (HTTP 200 OK)"
    )
    conn.execute(
        """
        INSERT INTO ssm_commands(command_id, instance_id, command, status, stdout, stderr, duration_ms, executed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            cmd_id,
            instance_id,
            f"/opt/shipyard/scripts/rollback.sh 123456789012.dkr.ecr.{region}.amazonaws.com {ecr_repo} {region} {target_tag}",
            "Success",
            stdout,
            "",
            3180,
            utc_now_iso(),
        ),
    )
    append_container_log(conn, f"INFO:     Manual rollback by {actor} switched container to {target_tag} ({reason})")
    add_audit(conn, actor, "rollback.manual", f"tag:{target_tag}", f"Rolled back from {previous_active}: {reason}")
    return {
        "previous_tag": previous_active,
        "active_tag": target_tag,
        "ssm_command_id": cmd_id,
        "health": "200 OK",
    }


def execute_ssm_command(conn: sqlite3.Connection, command: str) -> dict[str, Any]:
    """Execute a safe simulated AWS SSM Run Command against the EC2 host."""
    cmd_clean = command.strip()
    active_tag = get_setting(conn, "active_tag", "a91f3c2")
    last_good = get_setting(conn, "last_good_tag", "7be20d4")
    instance_id = get_setting(conn, "ec2_instance_id", "i-0a1b2c3d4e5f67890")
    region = get_setting(conn, "aws_region", "us-east-1")
    ecr_repo = get_setting(conn, "ecr_repo", "shipyard-app")
    cmd_id = f"ssm-{uuid.uuid4().hex[:8]}"

    status = "Success"
    stderr = ""
    duration_ms = 390

    lower = cmd_clean.lower()
    if lower.startswith("docker ps"):
        stdout = (
            "CONTAINER ID   IMAGE                                                        STATUS\n"
            f"89f2c104a11b   123456789012.dkr.ecr.{region}.amazonaws.com/{ecr_repo}:{active_tag}   Up (healthy)"
        )
    elif "docker logs" in lower:
        logs = json.loads(get_setting(conn, "container_logs", "[]"))
        stdout = "\n".join(logs[-12:])
    elif lower.startswith("df -h"):
        img_count = conn.execute("SELECT COUNT(*) FROM ecr_images").fetchone()[0]
        used_gb = round(6.2 + img_count * 0.18, 1)
        stdout = f"Filesystem      Size  Used Avail Use% Mounted on\n/dev/root        30G  {used_gb}G  {round(30 - used_gb, 1)}G  {int(used_gb / 30 * 100)}% /"
    elif "curl" in lower and "/health" in lower:
        stdout = f'{{"status":"ok","active_tag":"{active_tag}","ec2_instance":"{instance_id}"}}'
    elif "rollback.sh" in lower:
        res = perform_rollback(conn, last_good, "Triggered via SSM Console", "ssm-console")
        stdout = f"[rollback] Restored {res['active_tag']} (SSM {res['ssm_command_id']})"
        duration_ms = 3180
    elif "docker image prune" in lower:
        stdout = "Deleted untagged images and build cache older than 24h. Total reclaimed space: 412.6MB"
        duration_ms = 920
    elif any(bad in lower for bad in ("rm -rf /", "mkfs", ":(){", "shutdown", "reboot")):
        status = "Blocked"
        stdout = ""
        stderr = "Safety guardrail: destructive command blocked by Shipyard SSM allowlist."
    else:
        stdout = f"[ssm:{instance_id}] Executed '{cmd_clean}' -> exit code 0 (tag={active_tag})"

    conn.execute(
        """
        INSERT INTO ssm_commands(command_id, instance_id, command, status, stdout, stderr, duration_ms, executed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (cmd_id, instance_id, cmd_clean, status, stdout, stderr, duration_ms, utc_now_iso()),
    )
    add_audit(conn, "operator", "ssm.exec", instance_id, f"Ran `{cmd_clean}` -> {status}")
    return {
        "command_id": cmd_id,
        "instance_id": instance_id,
        "command": cmd_clean,
        "status": status,
        "stdout": stdout,
        "stderr": stderr,
        "duration_ms": duration_ms,
        "executed_at": utc_now_iso(),
    }


def compute_dora_metrics(conn: sqlite3.Connection) -> dict[str, Any]:
    """Compute DORA metrics, stage bottlenecks, and SLA uptime from run history."""
    runs = [dict(r) for r in conn.execute("SELECT * FROM pipeline_runs ORDER BY id DESC").fetchall()]
    total = len(runs)
    if total == 0:
        return {"total_runs": 0}

    deploys = [r for r in runs if r["workflow"] == "deploy.yml"]
    passed_deploys = [r for r in deploys if r["status"] == "passed"]
    failed_or_rb = [r for r in deploys if r["status"] in ("failed", "rolled_back")]
    rollbacks = [r for r in deploys if r["rollback_triggered"] == 1]

    avg_duration = round(sum(r["duration_seconds"] for r in passed_deploys) / max(1, len(passed_deploys)), 1)
    avg_test = round(sum(r["test_duration"] for r in runs if r["test_duration"] > 0) / max(1, total), 1)
    avg_build = round(
        sum(r["build_duration"] for r in runs if r["build_duration"] > 0)
        / max(1, len([r for r in runs if r["build_duration"] > 0])),
        1,
    )
    avg_push = round(
        sum(r["push_duration"] for r in deploys if r["push_duration"] > 0)
        / max(1, len([r for r in deploys if r["push_duration"] > 0])),
        1,
    )
    avg_deploy = round(
        sum(r["deploy_duration"] for r in deploys if r["deploy_duration"] > 0)
        / max(1, len([r for r in deploys if r["deploy_duration"] > 0])),
        1,
    )

    cfr = round((len(failed_or_rb) / max(1, len(deploys))) * 100, 1)
    success_rate = round((len(passed_deploys) / max(1, len(deploys))) * 100, 1)
    mttr_seconds = 68 if rollbacks else 45
    sla_pct = round(max(98.5, 100.0 - len(failed_or_rb) * 0.08), 2)

    return {
        "total_runs": total,
        "total_deploys": len(deploys),
        "deploy_success_rate_pct": success_rate,
        "change_failure_rate_pct": cfr,
        "avg_lead_time_seconds": avg_duration,
        "mttr_seconds": mttr_seconds,
        "deploys_per_day": round(len(deploys) / 2.0, 1),
        "sla_uptime_pct": sla_pct,
        "under_5_min_goal": avg_duration < 300,
        "stage_averages": {
            "test": avg_test,
            "build": avg_build,
            "push": avg_push,
            "deploy": avg_deploy,
        },
        "recent_durations": [
            {
                "run_number": r["run_number"],
                "duration": r["duration_seconds"],
                "status": r["status"],
                "sha": r["commit_sha"],
            }
            for r in reversed(runs[:10])
        ],
    }


def estimate_monthly_cost(req: CostEstimateRequest) -> dict[str, Any]:
    """Estimate monthly AWS ECR + EC2 + GitHub Actions cost."""
    ec2_hourly = {
        "t3.micro": 0.0104,
        "t3.small": 0.0208,
        "t3.medium": 0.0416,
        "c6i.large": 0.085,
    }[req.ec2_instance]
    ec2_cost = round(ec2_hourly * 730, 2)
    ecr_gb = (req.image_size_mb * req.retained_images) / 1024.0
    ecr_storage_cost = round(ecr_gb * 0.10, 2)
    monthly_minutes = req.deploys_per_day * 30 * req.avg_build_minutes
    # GitHub public repos are free; private repos include 2,000 mins/mo then $0.008/min
    billable_mins = max(0.0, monthly_minutes - 2000.0)
    gha_cost = round(billable_mins * 0.008, 2)
    ebs_cost = round(30 * 0.08, 2)  # 30 GB gp3 volume on EC2
    total = round(ec2_cost + ecr_storage_cost + gha_cost + ebs_cost, 2)
    return {
        "ec2_compute_usd": ec2_cost,
        "ebs_storage_usd": ebs_cost,
        "ecr_storage_usd": ecr_storage_cost,
        "ecr_gb_stored": round(ecr_gb, 2),
        "github_actions_minutes": round(monthly_minutes, 1),
        "github_actions_overage_usd": gha_cost,
        "total_monthly_usd": total,
    }


def generate_oidc_iam_bundle(req: OidcGeneratorRequest) -> dict[str, Any]:
    """Generate branch-scoped GitHub OIDC trust policy, IAM policy, and AWS CLI commands."""
    trust_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Principal": {
                    "Federated": f"arn:aws:iam::{req.aws_account_id}:oidc-provider/token.actions.githubusercontent.com"
                },
                "Action": "sts:AssumeRoleWithWebIdentity",
                "Condition": {
                    "StringEquals": {
                        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                        "token.actions.githubusercontent.com:sub": f"repo:{req.github_owner}/{req.github_repo}:ref:refs/heads/{req.branch}",
                    }
                },
            }
        ],
    }

    deploy_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {"Sid": "ECRAuthToken", "Effect": "Allow", "Action": "ecr:GetAuthorizationToken", "Resource": "*"},
            {
                "Sid": "ECRPushRepoOnly",
                "Effect": "Allow",
                "Action": [
                    "ecr:BatchCheckLayerAvailability",
                    "ecr:CompleteLayerUpload",
                    "ecr:InitiateLayerUpload",
                    "ecr:PutImage",
                    "ecr:UploadLayerPart",
                ],
                "Resource": f"arn:aws:ecr:{req.aws_region}:{req.aws_account_id}:repository/{req.ecr_repo}",
            },
            {
                "Sid": "SSMScopedInstance",
                "Effect": "Allow",
                "Action": "ssm:SendCommand",
                "Resource": [
                    f"arn:aws:ec2:{req.aws_region}:{req.aws_account_id}:instance/{req.ec2_instance_id}",
                    f"arn:aws:ssm:{req.aws_region}::document/AWS-RunShellScript",
                ],
            },
            {"Sid": "SSMReadStatus", "Effect": "Allow", "Action": "ssm:GetCommandInvocation", "Resource": "*"},
        ],
    }

    cli_commands = f"""# 1. Create ECR Repository with Scan-on-Push
aws ecr create-repository \\
  --repository-name {req.ecr_repo} \\
  --image-scanning-configuration scanOnPush=true \\
  --region {req.aws_region}

# 2. Register GitHub OIDC Provider
aws iam create-open-id-connect-provider \\
  --url https://token.actions.githubusercontent.com \\
  --client-id-list sts.amazonaws.com \\
  --thumbprint-list 6938fd4d98bab03faadb97b34396831e3780aea1

# 3. Create GitHub Actions Role & Attach Least-Privilege Policy
aws iam create-role \\
  --role-name shipyard-github-deploy-role \\
  --assume-role-policy-document file://trust-policy.json

aws iam put-role-policy \\
  --role-name shipyard-github-deploy-role \\
  --policy-name shipyard-deploy-policy \\
  --policy-document file://deploy-policy.json
"""
    return {
        "role_arn": f"arn:aws:iam::{req.aws_account_id}:role/shipyard-github-deploy-role",
        "ecr_uri": f"{req.aws_account_id}.dkr.ecr.{req.aws_region}.amazonaws.com/{req.ecr_repo}",
        "trust_policy": trust_policy,
        "deploy_policy": deploy_policy,
        "cli_commands": cli_commands,
    }


def generate_config_studio(req: ConfigStudioRequest) -> dict[str, str]:
    """Generate customized Dockerfile, ci.yml, and deploy.yml from user toggles."""
    user_block = (
        "\nRUN groupadd --gid 10001 shipyard && useradd --uid 10001 --gid shipyard -M shipyard\nUSER shipyard\n"
        if req.non_root
        else "\n# WARNING: Running as root user\n"
    )
    dockerfile = f"""FROM python:{req.python_version}-slim AS builder
WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

FROM python:{req.python_version}-slim AS runtime
ENV PATH="/opt/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY app ./app{user_block}
EXPOSE {req.app_port}
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:{req.app_port}/health')" || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "{req.app_port}"]
"""

    ruff_step = "      - name: Lint with Ruff\n        run: ruff check app tests\n" if req.enable_ruff else ""
    ci_yml = f"""name: CI
on:
  pull_request:
    branches: [main]
permissions:
  contents: read
jobs:
  test:
    runs-on: ubuntu-22.04
    steps:
      - uses: actions/checkout@v4.2.2
      - uses: actions/setup-python@v5.4.0
        with:
          python-version: "{req.python_version}"
          cache: pip
      - run: pip install -r requirements.txt
{ruff_step}      - name: Run Pytest
        run: pytest -v
"""

    cache_lines = (
        "          cache-from: type=gha\n          cache-to: type=gha,mode=max\n" if req.use_buildx_cache else ""
    )
    rollback_step = (
        """      - name: Auto-rollback on failure
        if: failure()
        run: aws ssm send-command --instance-ids "${{ secrets.EC2_INSTANCE_ID }}" --document-name AWS-RunShellScript --parameters 'commands=["/opt/shipyard/scripts/rollback.sh"]'
"""
        if req.auto_rollback
        else ""
    )
    slack_step = (
        """      - name: Notify Slack on failure
        if: failure()
        run: curl -fsSL -X POST -H 'Content-type: application/json' --data '{"text":"Deploy failed"}' "${{ secrets.SLACK_WEBHOOK_URL }}"
"""
        if req.slack_alerts
        else ""
    )

    deploy_yml = f"""name: Deploy to EC2
on:
  push:
    branches: [main]
permissions:
  id-token: write
  contents: read
env:
  AWS_REGION: {req.aws_region}
  ECR_REPOSITORY: {req.ecr_repo}
jobs:
  deploy:
    runs-on: ubuntu-22.04
    steps:
      - uses: actions/checkout@v4.2.2
      - uses: aws-actions/configure-aws-credentials@v4.1.0
        with:
          role-to-assume: ${{{{ secrets.AWS_ROLE_ARN }}}}
          aws-region: ${{{{ env.AWS_REGION }}}}
      - id: ecr
        uses: aws-actions/amazon-ecr-login@v2.0.1
      - uses: docker/setup-buildx-action@v3.9.0
      - uses: docker/build-push-action@v6.13.0
        with:
          context: .
          push: true
          tags: |
            ${{{{ steps.ecr.outputs.registry }}}}/${{{{ env.ECR_REPOSITORY }}}}:${{{{ github.sha }}}}
            ${{{{ steps.ecr.outputs.registry }}}}/${{{{ env.ECR_REPOSITORY }}}}:latest
{cache_lines}{rollback_step}{slack_step}"""
    return {"dockerfile": dockerfile, "ci_yml": ci_yml, "deploy_yml": deploy_yml}


def lint_and_scan_content(req: LintScanRequest) -> dict[str, Any]:
    """Run YAML/Dockerfile syntax validation, pinned action checks, and secret leak detection."""
    text = req.content
    kind = req.kind
    if kind == "auto":
        if "FROM " in text and ("CMD " in text or "ENTRYPOINT " in text):
            kind = "dockerfile"
        elif "jobs:" in text or "on:" in text:
            kind = "workflow"
        else:
            kind = "env"

    findings: list[dict[str, str]] = []

    # Secret leak checks across all file types
    secret_patterns = [
        (r"AKIA[0-9A-Z]{16}", "CRITICAL", "Static AWS Access Key ID detected (AKIA...). Use GitHub OIDC instead."),
        (
            r"(?i)aws_secret_access_key\s*[:=]\s*['\"]?[A-Za-z0-9/+=]{20,}",
            "CRITICAL",
            "Hardcoded AWS Secret Access Key found.",
        ),
        (
            r"ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}",
            "CRITICAL",
            "Hardcoded GitHub Personal Access Token found.",
        ),
        (
            r"https://hooks\.slack\.com/services/[A-Za-z0-9/_-]+",
            "HIGH",
            "Hardcoded Slack webhook URL; store in SLACK_WEBHOOK_URL secret.",
        ),
    ]
    for pattern, sev, msg in secret_patterns:
        if re.search(pattern, text):
            findings.append({"severity": sev, "rule": "secret-leak", "message": msg})

    if kind == "workflow":
        try:
            parsed = yaml.safe_load(text)
            if not isinstance(parsed, dict):
                findings.append(
                    {"severity": "HIGH", "rule": "yaml-structure", "message": "Workflow YAML must be a mapping object."}
                )
        except yaml.YAMLError as exc:
            findings.append({"severity": "CRITICAL", "rule": "yaml-syntax", "message": f"Invalid YAML syntax: {exc}"})

        for match in re.finditer(r"uses:\s*([^\s#]+)", text):
            ref = match.group(1)
            if "@" not in ref:
                findings.append(
                    {"severity": "HIGH", "rule": "pinned-action", "message": f"Action '{ref}' has no version tag."}
                )
            elif ref.endswith(("@main", "@master", "@latest", "@v4", "@v3", "@v2", "@v1")):
                findings.append(
                    {
                        "severity": "MEDIUM",
                        "rule": "pinned-action",
                        "message": f"Action '{ref}' uses a floating tag; pin to exact version or commit SHA.",
                    }
                )

        if "id-token: write" not in text and "deploy" in text.lower():
            findings.append(
                {
                    "severity": "MEDIUM",
                    "rule": "oidc-permission",
                    "message": "Workflow lacks `id-token: write` permission required for AWS OIDC.",
                }
            )

    elif kind == "dockerfile":
        if re.search(r"FROM\s+[^\s]+:latest", text, re.IGNORECASE):
            findings.append(
                {
                    "severity": "MEDIUM",
                    "rule": "pinned-base",
                    "message": "Avoid `:latest` base image tag; pin e.g. `python:3.12-slim`.",
                }
            )
        if "USER " not in text:
            findings.append(
                {
                    "severity": "HIGH",
                    "rule": "non-root-user",
                    "message": "No `USER` instruction found; container will run as root.",
                }
            )
        if "HEALTHCHECK " not in text:
            findings.append(
                {
                    "severity": "MEDIUM",
                    "rule": "healthcheck",
                    "message": "No `HEALTHCHECK` instruction found in Dockerfile.",
                }
            )
        if re.search(r"COPY\s+\.env", text):
            findings.append(
                {
                    "severity": "CRITICAL",
                    "rule": "env-in-image",
                    "message": "Never COPY `.env` into Docker image layers.",
                }
            )

    score = max(
        0, 100 - sum(30 if f["severity"] == "CRITICAL" else 15 if f["severity"] == "HIGH" else 7 for f in findings)
    )
    return {
        "detected_kind": kind,
        "score": score,
        "passed": len([f for f in findings if f["severity"] in ("CRITICAL", "HIGH")]) == 0,
        "findings": findings,
    }


def predict_deployment_risk(req: PredictRequest) -> dict[str, Any]:
    """Deterministic fast ML risk & anomaly scoring model (Project 1 ML API)."""
    z = (
        -3.1
        + 2.4 * req.cpu_load
        + 1.9 * req.memory_usage
        + 0.008 * req.latency_ms
        + 18.0 * req.error_rate
        + 0.0008 * req.requests_per_sec
    )
    risk_prob = round(1.0 / (1.0 + math.exp(-z)), 4)
    if risk_prob >= 0.7:
        tier = "high_risk"
        recommendation = "Hold deploy or trigger pre-emptive rollback check."
    elif risk_prob >= 0.4:
        tier = "elevated"
        recommendation = "Monitor /health latency closely during rollout."
    else:
        tier = "healthy"
        recommendation = "Safe to deploy; metrics within nominal SLO."
    return {
        "model": "shipyard-logreg-v1",
        "risk_probability": risk_prob,
        "prediction": tier,
        "recommendation": recommendation,
        "inputs": req.model_dump(),
    }
