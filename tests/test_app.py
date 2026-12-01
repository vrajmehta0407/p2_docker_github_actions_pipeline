"""Comprehensive test suite for Shipyard API, multi-page UI routes, and DevOps tooling."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.db import init_db
from app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_shipyard.db"
    monkeypatch.setenv("SHIPYARD_DB_PATH", str(db_file))
    init_db()
    with TestClient(app) as c:
        yield c


def test_health_and_readiness(client: TestClient):
    res = client.get("/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert "active_tag" in data

    assert client.get("/health/detailed").status_code == 200
    assert client.get("/ready").json()["ready"] == "true"
    assert client.get("/live").json()["live"] == "true"


def test_all_eight_pages_return_html(client: TestClient):
    pages = [
        "/",
        "/pipelines",
        "/images",
        "/infrastructure",
        "/security",
        "/analytics",
        "/tools",
        "/docs-hub",
    ]
    for path in pages:
        res = client.get(path)
        assert res.status_code == 200, f"Failed page route {path}"
        assert "Shipyard" in res.text
        assert "/static/app.js" in res.text


def test_ml_predict_endpoint(client: TestClient):
    low = client.post(
        "/api/predict",
        json={"cpu_load": 0.2, "memory_usage": 0.3, "latency_ms": 20, "error_rate": 0.001, "requests_per_sec": 50},
    )
    assert low.status_code == 200
    assert low.json()["prediction"] == "healthy"

    high = client.post(
        "/api/predict",
        json={"cpu_load": 0.95, "memory_usage": 0.92, "latency_ms": 600, "error_rate": 0.25, "requests_per_sec": 800},
    )
    assert high.status_code == 200
    assert high.json()["prediction"] == "high_risk"


def test_pipeline_trigger_and_auto_rollback(client: TestClient):
    # Normal passing run
    ok_run = client.post(
        "/api/runs/trigger",
        json={
            "branch": "main",
            "commit_message": "feat: new model",
            "workflow_type": "deploy.yml",
            "simulate_failure": "none",
        },
    )
    assert ok_run.status_code == 200
    new_sha = ok_run.json()["run"]["commit_sha"]
    assert ok_run.json()["run"]["status"] == "passed"
    assert client.get("/health").json()["active_tag"] == new_sha

    # Broken healthcheck triggers automatic rollback to new_sha
    broken = client.post(
        "/api/runs/trigger",
        json={
            "branch": "main",
            "commit_message": "bad health endpoint",
            "workflow_type": "deploy.yml",
            "simulate_failure": "healthcheck",
        },
    )
    assert broken.status_code == 200
    rb_run = broken.json()["run"]
    assert rb_run["status"] == "rolled_back"
    assert rb_run["rollback_triggered"] == 1
    assert rb_run["rolled_back_to"] == new_sha
    assert client.get("/health").json()["active_tag"] == new_sha


def test_deploy_freeze_blocks_deploy_workflow(client: TestClient):
    res = client.post("/api/freeze", json={"frozen": True, "reason": "Change window"})
    assert res.status_code == 200
    assert res.json()["deploy_freeze"] is True

    blocked = client.post("/api/runs/trigger", json={"workflow_type": "deploy.yml", "simulate_failure": "none"})
    assert blocked.status_code == 409

    # CI PR workflow is still allowed during deploy freeze
    ci_ok = client.post(
        "/api/runs/trigger", json={"branch": "feat/pr", "workflow_type": "ci.yml", "simulate_failure": "none"}
    )
    assert ci_ok.status_code == 200

    client.post("/api/freeze", json={"frozen": False, "reason": ""})


def test_manual_rollback_and_ssm_console(client: TestClient):
    rb = client.post("/api/rollback", json={"target_tag": "7be20d4", "reason": "Verify rollback", "actor": "pytest"})
    assert rb.status_code == 200
    assert rb.json()["active_tag"] == "7be20d4"

    ssm = client.post("/api/ssm/execute", json={"command": "docker ps"})
    assert ssm.status_code == 200
    assert ssm.json()["status"] == "Success"
    assert "7be20d4" in ssm.json()["stdout"]

    blocked = client.post("/api/ssm/execute", json={"command": "rm -rf /"})
    assert blocked.status_code == 200
    assert blocked.json()["status"] == "Blocked"


def test_images_rescan_sbom_and_prune(client: TestClient):
    imgs = client.get("/api/images").json()["images"]
    assert len(imgs) >= 4

    rescan = client.post("/api/images/3c8a115/rescan")
    assert rescan.status_code == 200
    assert rescan.json()["scan_status"] == "clean"

    sbom = client.get("/api/images/a91f3c2/sbom")
    assert sbom.status_code == 200
    assert sbom.json()["bomFormat"] == "CycloneDX"

    prune = client.post("/api/images/prune", json={"keep_latest": 2})
    assert prune.status_code == 200
    assert "pruned_count" in prune.json()


def test_security_oidc_linter_and_repo_audit(client: TestClient):
    oidc = client.post(
        "/api/generators/oidc",
        json={
            "aws_account_id": "123456789012",
            "aws_region": "us-west-2",
            "github_owner": "my-org",
            "github_repo": "my-app",
            "branch": "main",
            "ecr_repo": "shipyard-app",
            "ec2_instance_id": "i-0123456789abcdef0",
        },
    )
    assert oidc.status_code == 200
    assert "repo:my-org/my-app:ref:refs/heads/main" in str(oidc.json()["trust_policy"])

    leak = client.post(
        "/api/lint/scan",
        json={"content": "uses: actions/checkout@main\nAWS_KEY=AKIAIOSFODNN7EXAMPLE", "kind": "workflow"},
    )
    assert leak.status_code == 200
    assert leak.json()["passed"] is False
    assert len(leak.json()["findings"]) >= 2

    repo_audit = client.get("/api/audit/repo-files")
    assert repo_audit.status_code == 200
    files = repo_audit.json()["files"]
    assert len(files) == 3
    assert all(f["passed"] for f in files)


def test_analytics_cost_studio_notifications_and_checklist(client: TestClient):
    analytics = client.get("/api/analytics")
    assert analytics.status_code == 200
    assert "avg_lead_time_seconds" in analytics.json()["dora"]

    cost = client.post("/api/analytics/cost", json={"deploys_per_day": 5, "ec2_instance": "t3.small"})
    assert cost.status_code == 200
    assert cost.json()["total_monthly_usd"] > 0

    csv_export = client.get("/api/analytics/export?fmt=csv")
    assert csv_export.status_code == 200
    assert "run_number" in csv_export.text

    studio = client.post("/api/generators/config-studio", json={"python_version": "3.12", "non_root": True})
    assert studio.status_code == 200
    assert "USER shipyard" in studio.json()["dockerfile"]

    notif = client.post("/api/notifications/test", json={"channel": "slack", "webhook_or_email": "#ops"})
    assert notif.status_code == 200
    assert notif.json()["sent"] is True

    chk = client.post("/api/checklist/toggle", json={"item_id": "p1-dockerfile", "completed": False})
    assert chk.status_code == 200
    assert chk.json()["completed"] is False
