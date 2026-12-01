"""SQLite persistence layer and initial seed data for Shipyard."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

DEFAULT_DB_PATH = os.environ.get("SHIPYARD_DB_PATH", "data/shipyard.db")


def utc_now_iso(offset_minutes: int = 0) -> str:
    dt = datetime.now(UTC) + timedelta(minutes=offset_minutes)
    return dt.replace(microsecond=0).isoformat()


def get_db_path() -> Path:
    path = Path(os.environ.get("SHIPYARD_DB_PATH", DEFAULT_DB_PATH))
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(get_db_path()), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_number INTEGER NOT NULL,
    workflow TEXT NOT NULL,
    branch TEXT NOT NULL,
    commit_sha TEXT NOT NULL,
    commit_message TEXT NOT NULL,
    author TEXT NOT NULL,
    status TEXT NOT NULL,
    failed_stage TEXT,
    duration_seconds INTEGER NOT NULL,
    test_duration INTEGER NOT NULL,
    build_duration INTEGER NOT NULL,
    push_duration INTEGER NOT NULL,
    deploy_duration INTEGER NOT NULL,
    tests_passed INTEGER NOT NULL,
    tests_total INTEGER NOT NULL,
    image_size_mb REAL NOT NULL,
    rollback_triggered INTEGER NOT NULL DEFAULT 0,
    rolled_back_to TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS run_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    stage TEXT NOT NULL,
    level TEXT NOT NULL,
    message TEXT NOT NULL,
    ts TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES pipeline_runs(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS ecr_images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tag TEXT UNIQUE NOT NULL,
    digest TEXT NOT NULL,
    size_mb REAL NOT NULL,
    arch TEXT NOT NULL,
    python_version TEXT NOT NULL,
    scan_status TEXT NOT NULL,
    crit_cves INTEGER NOT NULL DEFAULT 0,
    high_cves INTEGER NOT NULL DEFAULT 0,
    med_cves INTEGER NOT NULL DEFAULT 0,
    low_cves INTEGER NOT NULL DEFAULT 0,
    cves_json TEXT NOT NULL,
    layers_json TEXT NOT NULL,
    sbom_json TEXT NOT NULL,
    pushed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ssm_commands (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    command_id TEXT NOT NULL,
    instance_id TEXT NOT NULL,
    command TEXT NOT NULL,
    status TEXT NOT NULL,
    stdout TEXT NOT NULL,
    stderr TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    executed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS secrets_inventory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    scope TEXT NOT NULL,
    description TEXT NOT NULL,
    required INTEGER NOT NULL DEFAULT 1,
    configured INTEGER NOT NULL DEFAULT 1,
    last_rotated_at TEXT NOT NULL,
    rotation_days INTEGER NOT NULL DEFAULT 90
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,
    target TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    delivered INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS checklist_items (
    id TEXT PRIMARY KEY,
    phase TEXT NOT NULL,
    title TEXT NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0
);
"""


def init_db() -> None:
    """Create database tables and seed initial realistic DevOps data if empty."""
    with get_conn() as conn:
        conn.executescript(SCHEMA_SQL)
        existing = conn.execute("SELECT COUNT(*) FROM pipeline_runs").fetchone()[0]
        if existing == 0:
            _seed_data(conn)


def _seed_data(conn: sqlite3.Connection) -> None:
    settings = {
        "deploy_freeze": "false",
        "freeze_reason": "",
        "active_tag": "a91f3c2",
        "last_good_tag": "7be20d4",
        "ec2_instance_id": "i-0a1b2c3d4e5f67890",
        "ec2_ip": "10.0.14.88",
        "aws_region": "us-east-1",
        "ecr_repo": "shipyard-app",
        "container_uptime_sec": "14820",
        "probe_config": json.dumps(
            {
                "health_path": "/health",
                "interval_seconds": 2,
                "max_retries": 15,
                "timeout_seconds": 3,
                "auto_rollback": True,
            }
        ),
        "container_logs": json.dumps(
            [
                "INFO:     Started server process [1]",
                "INFO:     Waiting for application startup.",
                "INFO:     Application startup complete.",
                "INFO:     Uvicorn running on http://0.0.0.0:8000 (Press CTRL+C to quit)",
                'INFO:     127.0.0.1:44120 - "GET /health HTTP/1.1" 200 OK',
                'INFO:     10.0.14.12:51284 - "POST /api/predict HTTP/1.1" 200 OK',
                'INFO:     127.0.0.1:44198 - "GET /health HTTP/1.1" 200 OK',
            ]
        ),
    }
    for k, v in settings.items():
        conn.execute("INSERT INTO settings(key, value) VALUES (?, ?)", (k, v))

    seed_runs = [
        (
            36,
            "deploy.yml",
            "main",
            "11d4f02",
            "chore: initial fastapi container",
            "alex",
            "passed",
            None,
            258,
            32,
            118,
            41,
            67,
            18,
            18,
            192.4,
            0,
            None,
            -420,
        ),
        (
            37,
            "ci.yml",
            "feat/cache-layers",
            "28b9c11",
            "ci: enable gha buildx layer cache",
            "maya",
            "passed",
            None,
            102,
            34,
            68,
            0,
            0,
            19,
            19,
            189.0,
            0,
            None,
            -360,
        ),
        (
            38,
            "deploy.yml",
            "main",
            "3c8a115",
            "feat: add /api/predict risk scorer",
            "alex",
            "passed",
            None,
            231,
            31,
            96,
            38,
            66,
            22,
            22,
            188.2,
            0,
            None,
            -290,
        ),
        (
            39,
            "deploy.yml",
            "main",
            "4f9e221",
            "fix: pin uvicorn worker timeout",
            "priya",
            "passed",
            None,
            224,
            29,
            92,
            39,
            64,
            22,
            22,
            187.5,
            0,
            None,
            -220,
        ),
        (
            40,
            "deploy.yml",
            "main",
            "5a1b904",
            "refactor: drop unused pandas wheel",
            "alex",
            "failed",
            "test",
            48,
            48,
            0,
            0,
            0,
            20,
            22,
            0.0,
            0,
            None,
            -165,
        ),
        (
            41,
            "ci.yml",
            "fix-env",
            "6c4d812",
            "fix: restore test fixture and .dockerignore",
            "maya",
            "passed",
            None,
            95,
            28,
            67,
            0,
            0,
            24,
            24,
            184.6,
            0,
            None,
            -120,
        ),
        (
            42,
            "deploy.yml",
            "main",
            "7be20d4",
            "perf: multi-stage slim venv build",
            "maya",
            "passed",
            None,
            218,
            27,
            88,
            35,
            68,
            24,
            24,
            182.1,
            0,
            None,
            -80,
        ),
        (
            43,
            "deploy.yml",
            "main",
            "8d2e770",
            "chore: bump pydantic config",
            "priya",
            "rolled_back",
            "deploy",
            246,
            28,
            86,
            36,
            96,
            24,
            24,
            182.9,
            1,
            "7be20d4",
            -48,
        ),
        (
            44,
            "deploy.yml",
            "main",
            "9e4a110",
            "fix: env var default for PORT",
            "priya",
            "passed",
            None,
            214,
            26,
            84,
            34,
            70,
            26,
            26,
            181.8,
            0,
            None,
            -25,
        ),
        (
            45,
            "deploy.yml",
            "main",
            "a91f3c2",
            "feat: enable non-root healthcheck + prune",
            "alex",
            "passed",
            None,
            204,
            25,
            81,
            33,
            65,
            28,
            28,
            181.4,
            0,
            None,
            -8,
        ),
    ]

    for r in seed_runs:
        cur = conn.execute(
            """
            INSERT INTO pipeline_runs (
                run_number, workflow, branch, commit_sha, commit_message, author,
                status, failed_stage, duration_seconds, test_duration, build_duration,
                push_duration, deploy_duration, tests_passed, tests_total, image_size_mb,
                rollback_triggered, rolled_back_to, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (*r[:-1], utc_now_iso(r[-1])),
        )
        run_id = cur.lastrowid
        _seed_run_logs(conn, run_id, r[3], r[6], r[7], r[17], r[-1])

    default_layers = json.dumps(
        [
            {"name": "python:3.12-slim base", "size_mb": 114.2, "cached": True},
            {"name": "/opt/venv dependencies (fastapi, uvicorn, pydantic)", "size_mb": 54.6, "cached": True},
            {"name": "non-root user shipyard (uid 10001)", "size_mb": 1.4, "cached": True},
            {"name": "COPY app ./app", "size_mb": 11.2, "cached": False},
        ]
    )
    default_sbom = json.dumps(
        [
            {"name": "fastapi", "version": "0.125.0", "license": "MIT"},
            {"name": "uvicorn", "version": "0.40.0", "license": "BSD-3-Clause"},
            {"name": "pydantic", "version": "2.12.5", "license": "MIT"},
            {"name": "PyYAML", "version": "6.0.3", "license": "MIT"},
            {"name": "starlette", "version": "0.50.0", "license": "BSD-3-Clause"},
            {"name": "httpx", "version": "0.28.1", "license": "BSD-3-Clause"},
        ]
    )

    images = [
        (
            "a91f3c2",
            "sha256:9c8e21a774b21b9d8f3c",
            181.4,
            "linux/amd64",
            "3.12.8",
            "clean",
            0,
            0,
            1,
            3,
            json.dumps([{"id": "CVE-2025-1042", "pkg": "urllib3", "severity": "LOW", "fixed_in": "2.6.4"}]),
            default_layers,
            default_sbom,
            -8,
        ),
        (
            "latest",
            "sha256:9c8e21a774b21b9d8f3c",
            181.4,
            "linux/amd64",
            "3.12.8",
            "clean",
            0,
            0,
            1,
            3,
            json.dumps([{"id": "CVE-2025-1042", "pkg": "urllib3", "severity": "LOW", "fixed_in": "2.6.4"}]),
            default_layers,
            default_sbom,
            -8,
        ),
        (
            "9e4a110",
            "sha256:7d1f90c332e4110b4a90",
            181.8,
            "linux/amd64",
            "3.12.8",
            "clean",
            0,
            0,
            2,
            4,
            json.dumps([{"id": "CVE-2025-1042", "pkg": "urllib3", "severity": "LOW", "fixed_in": "2.6.4"}]),
            default_layers,
            default_sbom,
            -25,
        ),
        (
            "8d2e770",
            "sha256:6b2e441aa980f2113c12",
            182.9,
            "linux/amd64",
            "3.12.8",
            "warning",
            0,
            1,
            2,
            5,
            json.dumps([{"id": "CVE-2025-3118", "pkg": "starlette", "severity": "HIGH", "fixed_in": "0.50.1"}]),
            default_layers,
            default_sbom,
            -48,
        ),
        (
            "7be20d4",
            "sha256:4a08e29ff11c87a9004e",
            182.1,
            "linux/amd64",
            "3.12.8",
            "clean",
            0,
            0,
            2,
            4,
            json.dumps([]),
            default_layers,
            default_sbom,
            -80,
        ),
        (
            "3c8a115",
            "sha256:2f19d12ab882776109cc",
            188.2,
            "linux/amd64",
            "3.12.7",
            "warning",
            0,
            2,
            4,
            7,
            json.dumps(
                [
                    {"id": "CVE-2024-47874", "pkg": "starlette", "severity": "HIGH", "fixed_in": "0.40.0"},
                    {"id": "CVE-2024-35195", "pkg": "requests", "severity": "MEDIUM", "fixed_in": "2.32.2"},
                ]
            ),
            default_layers,
            default_sbom,
            -290,
        ),
    ]
    for img in images:
        conn.execute(
            """
            INSERT INTO ecr_images (
                tag, digest, size_mb, arch, python_version, scan_status,
                crit_cves, high_cves, med_cves, low_cves, cves_json,
                layers_json, sbom_json, pushed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (*img[:-1], utc_now_iso(img[-1])),
        )

    ssm_cmds = [
        (
            "ssm-9f81c201",
            "i-0a1b2c3d4e5f67890",
            "/opt/shipyard/scripts/deploy.sh 123456789012.dkr.ecr.us-east-1.amazonaws.com shipyard-app a91f3c2 us-east-1",
            "Success",
            "[deploy] Pulling image... OK\n[deploy] Health check passed on attempt 2.\n[deploy] Deployment of a91f3c2 completed successfully.",
            "",
            4120,
            -8,
        ),
        (
            "ssm-8a44d190",
            "i-0a1b2c3d4e5f67890",
            "/opt/shipyard/scripts/rollback.sh 123456789012.dkr.ecr.us-east-1.amazonaws.com shipyard-app us-east-1",
            "Success",
            "[rollback] Rolling back to tag: 7be20d4\n[deploy] Health check passed on attempt 1.",
            "",
            3480,
            -47,
        ),
        (
            "ssm-7c10e004",
            "i-0a1b2c3d4e5f67890",
            "docker ps --format 'table {{.Names}}\\t{{.Image}}\\t{{.Status}}'",
            "Success",
            "NAMES          IMAGE                                                        STATUS\nshipyard-app   123456789012.dkr.ecr.us-east-1.amazonaws.com/shipyard-app:a91f3c2   Up 4 hours (healthy)",
            "",
            380,
            -3,
        ),
    ]
    for cmd in ssm_cmds:
        conn.execute(
            """
            INSERT INTO ssm_commands (command_id, instance_id, command, status, stdout, stderr, duration_ms, executed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (*cmd[:-1], utc_now_iso(cmd[-1])),
        )

    secrets = [
        ("AWS_ROLE_ARN", "OIDC", "IAM Role ARN assumed via GitHub OIDC (no static keys)", 1, 1, -12960, 180),
        ("AWS_ACCOUNT_ID", "GitHub Secret", "12-digit AWS account ID for ECR registry URI", 1, 1, -12960, 365),
        ("EC2_INSTANCE_ID", "GitHub Secret", "Target EC2 instance ID for SSM Run Command", 1, 1, -10080, 180),
        ("SLACK_WEBHOOK_URL", "GitHub Secret", "Incoming webhook for failed deploy notifications", 0, 1, -4320, 90),
        ("AWS_REGION", "GitHub Variable", "Default deployment region (us-east-1)", 1, 1, -12960, 365),
        ("ECR_REPOSITORY", "GitHub Variable", "Amazon ECR repository name (shipyard-app)", 1, 1, -12960, 365),
        ("APP_ENV_FILE", "EC2 Env", "Out-of-image /etc/shipyard/app.env loaded at docker run", 1, 1, -2880, 60),
    ]
    for s in secrets:
        conn.execute(
            """
            INSERT INTO secrets_inventory (name, scope, description, required, configured, last_rotated_at, rotation_days)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (*s[:5], utc_now_iso(s[5]), s[6]),
        )

    notifs = [
        (
            "slack",
            "#ops-deploys",
            "critical",
            "Run #43 auto-rollback triggered",
            "Health check on /health failed for commit 8d2e770. EC2 i-0a1b2c3d4e5f67890 automatically restored tag 7be20d4.",
            1,
            -47,
        ),
        (
            "email",
            "oncall@shipyard.dev",
            "info",
            "Run #45 deployed to production",
            "Commit a91f3c2 passed 28/28 tests and /health probe in 204s.",
            1,
            -8,
        ),
    ]
    for n in notifs:
        conn.execute(
            """
            INSERT INTO notifications (channel, target, severity, title, message, delivered, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (*n[:-1], utc_now_iso(n[-1])),
        )

    audits = [
        ("github-actions[bot]", "deploy.succeeded", "tag:a91f3c2", "Deployed to EC2 i-0a1b2c3d4e5f67890 via SSM", -8),
        (
            "github-actions[bot]",
            "rollback.auto",
            "tag:7be20d4",
            "Auto-rollback after /health probe returned 503 on 8d2e770",
            -47,
        ),
        ("maya", "secret.rotated", "SLACK_WEBHOOK_URL", "Updated failure alert webhook rotation timestamp", -115),
    ]
    for a in audits:
        conn.execute(
            """
            INSERT INTO audit_log (actor, action, target, detail, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (*a[:-1], utc_now_iso(a[-1])),
        )

    checklist = [
        ("p1-dockerfile", "Phase 1: Dockerize", "Multi-stage Dockerfile (python:3.12-slim, non-root, HEALTHCHECK)", 1),
        ("p1-dockerignore", "Phase 1: Dockerize", ".dockerignore excludes .env, .git, tests, *.db", 1),
        ("p2-ci", "Phase 2: CI", ".github/workflows/ci.yml runs ruff + pytest with pip cache", 1),
        ("p3-ecr", "Phase 3: AWS Setup", "Create Amazon ECR repository with scanOnPush=true", 1),
        ("p3-oidc", "Phase 3: AWS Setup", "Configure GitHub OIDC provider & branch-scoped IAM trust policy", 1),
        ("p3-ec2", "Phase 3: AWS Setup", "Attach EC2 instance profile (ECR ReadOnly + SSM ManagedCore)", 1),
        ("p4-deploy", "Phase 4: Deploy Workflow", ".github/workflows/deploy.yml builds :sha & :latest and runs SSM", 1),
        ("p5-scripts", "Phase 5: Scripts", "Idempotent scripts/deploy.sh & scripts/rollback.sh with image prune", 1),
        ("p6-safety", "Phase 6: Safety", "Auto-rollback on failed /health + Slack notification + pinned actions", 1),
        ("p7-dashboard", "Phase 7: Dashboard", "Shipyard status dashboard wired to live API endpoints", 1),
        ("p8-docs", "Phase 8: Docs", "README with diagram, secrets table, rollback & troubleshooting guide", 1),
    ]
    for c in checklist:
        conn.execute("INSERT INTO checklist_items(id, phase, title, completed) VALUES (?, ?, ?, ?)", c)


def _seed_run_logs(
    conn: sqlite3.Connection,
    run_id: int,
    sha: str,
    status: str,
    failed_stage: str | None,
    rolled_back_to: str | None,
    offset: int,
) -> None:
    logs = [
        ("test", "INFO", f"Checking out commit {sha} and restoring pip cache..."),
        ("test", "INFO", "Running ruff check app tests && pytest -v"),
    ]
    if failed_stage == "test":
        logs.append(("test", "ERROR", "FAILED tests/test_app.py::test_env_config - AssertionError"))
    else:
        logs.append(("test", "INFO", "All lint and pytest checks passed."))
        logs.append(("build", "INFO", f"Docker Buildx building linux/amd64 image for {sha} (cache hit 84%)"))
        logs.append(("push", "INFO", f"Pushing :{sha} and :latest to Amazon ECR (scanOnPush=enabled)"))
        if status == "rolled_back" or failed_stage == "deploy":
            logs.append(("deploy", "INFO", f"SSM SendCommand running deploy.sh {sha} on EC2"))
            logs.append(("deploy", "ERROR", "GET /health returned HTTP 503 after 15 retries"))
            logs.append(("rollback", "WARN", f"Auto-rollback triggered -> executing rollback.sh ({rolled_back_to})"))
            logs.append(("rollback", "INFO", f"Restored {rolled_back_to} and verified /health 200 OK"))
        elif status == "passed":
            logs.append(("deploy", "INFO", f"SSM SendCommand running deploy.sh {sha} on EC2"))
            logs.append(("deploy", "INFO", "GET /health returned 200 OK; old images pruned"))
    for stage, level, msg in logs:
        conn.execute(
            "INSERT INTO run_logs(run_id, stage, level, message, ts) VALUES (?, ?, ?, ?, ?)",
            (run_id, stage, level, msg, utc_now_iso(offset)),
        )
