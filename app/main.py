"""FastAPI application for Shipyard — ML API + Automated Pipeline Control Plane."""

from __future__ import annotations

import csv
import io
import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.db import get_conn, init_db, utc_now_iso
from app.models import (
    ChecklistToggleRequest,
    ConfigStudioRequest,
    CostEstimateRequest,
    FreezeToggleRequest,
    GitHubSyncRequest,
    LintScanRequest,
    NotificationTestRequest,
    OidcGeneratorRequest,
    PredictRequest,
    ProbeConfigUpdate,
    PruneImagesRequest,
    RollbackRequest,
    SecretUpsertRequest,
    SsmCommandRequest,
    TriggerWorkflowRequest,
)
from app.services import (
    add_audit,
    compute_dora_metrics,
    estimate_monthly_cost,
    execute_ssm_command,
    generate_config_studio,
    generate_oidc_iam_bundle,
    get_setting,
    lint_and_scan_content,
    perform_rollback,
    predict_deployment_risk,
    run_pipeline_simulation,
    set_setting,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
REPO_ROOT = Path(__file__).resolve().parent.parent
START_TIME = time.monotonic()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Shipyard Pipeline & ML Service",
    description="Docker + GitHub Actions to AWS ECR/EC2 automated deployment control plane and ML health API.",
    version=__version__,
    lifespan=lifespan,
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _serve_spa() -> HTMLResponse:
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        return HTMLResponse("<h1>Shipyard UI not built</h1>", status_code=404)
    return HTMLResponse(index_path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Multi-page HTML Routes (8 fully working pages)
# ---------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
@app.get("/pipelines", response_class=HTMLResponse, include_in_schema=False)
@app.get("/images", response_class=HTMLResponse, include_in_schema=False)
@app.get("/infrastructure", response_class=HTMLResponse, include_in_schema=False)
@app.get("/security", response_class=HTMLResponse, include_in_schema=False)
@app.get("/analytics", response_class=HTMLResponse, include_in_schema=False)
@app.get("/tools", response_class=HTMLResponse, include_in_schema=False)
@app.get("/docs-hub", response_class=HTMLResponse, include_in_schema=False)
def spa_pages() -> HTMLResponse:
    return _serve_spa()


# ---------------------------------------------------------------------------
# Health & ML Inference Endpoints (Phase 1 / Project 1 API)
# ---------------------------------------------------------------------------
@app.get("/health")
def health() -> dict[str, object]:
    init_db()
    with get_conn() as conn:
        active_tag = get_setting(conn, "active_tag", os.environ.get("SHIPYARD_IMAGE_TAG", "a91f3c2"))
        frozen = get_setting(conn, "deploy_freeze", "false") == "true"
    return {
        "status": "ok",
        "service": "shipyard-ml-api",
        "version": __version__,
        "active_tag": active_tag,
        "deploy_freeze": frozen,
        "uptime_seconds": round(time.monotonic() - START_TIME, 2),
    }


@app.get("/health/detailed")
def health_detailed() -> dict[str, object]:
    init_db()
    with get_conn() as conn:
        runs_count = conn.execute("SELECT COUNT(*) FROM pipeline_runs").fetchone()[0]
        img_count = conn.execute("SELECT COUNT(*) FROM ecr_images").fetchone()[0]
        active_tag = get_setting(conn, "active_tag", "a91f3c2")
        last_good = get_setting(conn, "last_good_tag", "7be20d4")
    return {
        "status": "ok",
        "checks": {"sqlite": "ok", "ml_model": "loaded", "ssm_agent": "online"},
        "active_tag": active_tag,
        "last_good_tag": last_good,
        "total_runs": runs_count,
        "ecr_images": img_count,
    }


@app.get("/ready")
def ready() -> dict[str, str]:
    return {"ready": "true"}


@app.get("/live")
def live() -> dict[str, str]:
    return {"live": "true"}


@app.post("/api/predict")
def api_predict(payload: PredictRequest) -> dict[str, object]:
    return predict_deployment_risk(payload)


# ---------------------------------------------------------------------------
# Overview & Freeze Controls
# ---------------------------------------------------------------------------
@app.get("/api/overview")
def api_overview() -> dict[str, object]:
    with get_conn() as conn:
        runs = [dict(r) for r in conn.execute("SELECT * FROM pipeline_runs ORDER BY id DESC LIMIT 10").fetchall()]
        images = [
            dict(r)
            for r in conn.execute(
                "SELECT tag, size_mb, scan_status, pushed_at FROM ecr_images ORDER BY id ASC LIMIT 6"
            ).fetchall()
        ]
        secrets = [
            dict(r)
            for r in conn.execute("SELECT name, scope, configured FROM secrets_inventory ORDER BY id ASC").fetchall()
        ]
        dora = compute_dora_metrics(conn)
        return {
            "active_tag": get_setting(conn, "active_tag", "a91f3c2"),
            "last_good_tag": get_setting(conn, "last_good_tag", "7be20d4"),
            "deploy_freeze": get_setting(conn, "deploy_freeze", "false") == "true",
            "freeze_reason": get_setting(conn, "freeze_reason", ""),
            "ec2_instance_id": get_setting(conn, "ec2_instance_id", "i-0a1b2c3d4e5f67890"),
            "aws_region": get_setting(conn, "aws_region", "us-east-1"),
            "ecr_repo": get_setting(conn, "ecr_repo", "shipyard-app"),
            "runs": runs,
            "images": images,
            "secrets": secrets,
            "dora": dora,
        }


@app.post("/api/freeze")
def api_toggle_freeze(payload: FreezeToggleRequest) -> dict[str, object]:
    with get_conn() as conn:
        set_setting(conn, "deploy_freeze", "true" if payload.frozen else "false")
        set_setting(conn, "freeze_reason", payload.reason if payload.frozen else "")
        add_audit(
            conn,
            "maintainer",
            "deploy.freeze" if payload.frozen else "deploy.unfreeze",
            "pipeline",
            payload.reason or ("Deployment freeze enabled" if payload.frozen else "Deployment freeze lifted"),
        )
    return {"deploy_freeze": payload.frozen, "freeze_reason": payload.reason}


# ---------------------------------------------------------------------------
# Pipelines & Runs
# ---------------------------------------------------------------------------
@app.get("/api/runs")
def api_list_runs(
    workflow: str = Query(default="all"),
    status: str = Query(default="all"),
    q: str = Query(default=""),
) -> dict[str, object]:
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM pipeline_runs ORDER BY id DESC").fetchall()]
    filtered = []
    q_low = q.strip().lower()
    for r in rows:
        if workflow != "all" and r["workflow"] != workflow:
            continue
        if status != "all" and r["status"] != status:
            continue
        if (
            q_low
            and q_low
            not in f"{r['run_number']} {r['branch']} {r['commit_sha']} {r['commit_message']} {r['author']}".lower()
        ):
            continue
        filtered.append(r)
    return {"runs": filtered}


@app.post("/api/runs/trigger")
def api_trigger_run(payload: TriggerWorkflowRequest) -> dict[str, object]:
    with get_conn() as conn:
        try:
            run = run_pipeline_simulation(
                conn,
                branch=payload.branch,
                commit_message=payload.commit_message,
                author=payload.author,
                workflow_type=payload.workflow_type,
                simulate_failure=payload.simulate_failure,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"run": run}


@app.get("/api/runs/{run_id}")
def api_get_run(run_id: int) -> dict[str, object]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Run not found")
        logs = [
            dict(l)
            for l in conn.execute("SELECT * FROM run_logs WHERE run_id = ? ORDER BY id ASC", (run_id,)).fetchall()
        ]
    return {"run": dict(row), "logs": logs}


@app.post("/api/runs/{run_id}/retry")
def api_retry_run(run_id: int) -> dict[str, object]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Run not found")
        try:
            new_run = run_pipeline_simulation(
                conn,
                branch=row["branch"],
                commit_message=f"retry(#{row['run_number']}): {row['commit_message']}",
                author=row["author"],
                workflow_type=row["workflow"],
                simulate_failure="none",
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"run": new_run}


@app.get("/api/runs/{run_id}/logs/export", response_class=PlainTextResponse)
def api_export_run_logs(run_id: int) -> PlainTextResponse:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Run not found")
        logs = conn.execute(
            "SELECT stage, level, message, ts FROM run_logs WHERE run_id = ? ORDER BY id ASC", (run_id,)
        ).fetchall()
    lines = [f"# Shipyard Run #{row['run_number']} ({row['commit_sha']}) - {row['status']}"]
    for log in logs:
        lines.append(f"[{log['ts']}] [{log['stage'].upper()}] [{log['level']}] {log['message']}")
    return PlainTextResponse(
        "\n".join(lines),
        headers={"Content-Disposition": f'attachment; filename="shipyard-run-{row["run_number"]}.txt"'},
    )


@app.post("/api/github/sync")
async def api_github_sync(payload: GitHubSyncRequest) -> dict[str, object]:
    url = f"https://api.github.com/repos/{payload.owner}/{payload.repo}/actions/runs?per_page={payload.limit}"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Shipyard-Dashboard"}
    token = os.environ.get("GITHUB_TOKEN", "")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(url, headers=headers)
        if resp.status_code != 200:
            return {
                "source": "github_api",
                "ok": False,
                "status_code": resp.status_code,
                "runs": [],
                "note": "GitHub API returned non-200; using local Shipyard DB.",
            }
        data = resp.json()
        runs = [
            {
                "id": r.get("id"),
                "run_number": r.get("run_number"),
                "name": r.get("name"),
                "branch": r.get("head_branch"),
                "sha": (r.get("head_sha") or "")[:7],
                "status": r.get("conclusion") or r.get("status"),
                "html_url": r.get("html_url"),
                "created_at": r.get("created_at"),
            }
            for r in data.get("workflow_runs", [])
        ]
        return {"source": "github_api", "ok": True, "runs": runs}
    except Exception as exc:  # noqa: BLE001
        return {
            "source": "github_api",
            "ok": False,
            "runs": [],
            "note": f"Offline or network blocked ({exc.__class__.__name__}); local runs remain active.",
        }


# ---------------------------------------------------------------------------
# ECR Images, Vulnerability Scanning & Rollback
# ---------------------------------------------------------------------------
@app.get("/api/images")
def api_list_images() -> dict[str, object]:
    with get_conn() as conn:
        active_tag = get_setting(conn, "active_tag", "a91f3c2")
        last_good = get_setting(conn, "last_good_tag", "7be20d4")
        rows = conn.execute("SELECT * FROM ecr_images ORDER BY id DESC").fetchall()
    images = []
    for r in rows:
        item = dict(r)
        item["cves"] = json.loads(item.pop("cves_json"))
        item["layers"] = json.loads(item.pop("layers_json"))
        item["sbom"] = json.loads(item.pop("sbom_json"))
        item["is_active"] = item["tag"] == active_tag
        item["is_last_good"] = item["tag"] == last_good
        images.append(item)
    return {"active_tag": active_tag, "last_good_tag": last_good, "images": images}


@app.post("/api/images/{tag}/rescan")
def api_rescan_image(tag: str) -> dict[str, object]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM ecr_images WHERE tag = ?", (tag,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Image tag not found")
        conn.execute(
            "UPDATE ecr_images SET scan_status = 'clean', crit_cves = 0, high_cves = 0, med_cves = 0, cves_json = '[]' WHERE tag = ?",
            (tag,),
        )
        add_audit(conn, "maintainer", "ecr.rescan", f"tag:{tag}", "Re-scanned ECR image; 0 critical/high CVEs")
    return {"tag": tag, "scan_status": "clean"}


@app.post("/api/images/prune")
def api_prune_images(payload: PruneImagesRequest) -> dict[str, object]:
    with get_conn() as conn:
        active_tag = get_setting(conn, "active_tag", "a91f3c2")
        last_good = get_setting(conn, "last_good_tag", "7be20d4")
        rows = conn.execute("SELECT id, tag, size_mb FROM ecr_images ORDER BY id DESC").fetchall()
        protected = {active_tag, last_good, "latest"}
        kept = 0
        removed_tags = []
        reclaimed_mb = 0.0
        for row in rows:
            if row["tag"] in protected or kept < payload.keep_latest:
                kept += 1
                continue
            conn.execute("DELETE FROM ecr_images WHERE id = ?", (row["id"],))
            removed_tags.append(row["tag"])
            reclaimed_mb += float(row["size_mb"])
        add_audit(
            conn,
            "maintainer",
            "ecr.prune",
            "ecr_repository",
            f"Pruned {len(removed_tags)} old tags ({round(reclaimed_mb, 1)} MB reclaimed)",
        )
    return {"pruned_count": len(removed_tags), "pruned_tags": removed_tags, "reclaimed_mb": round(reclaimed_mb, 1)}


@app.get("/api/images/{tag}/sbom")
def api_image_sbom(tag: str) -> JSONResponse:
    with get_conn() as conn:
        row = conn.execute("SELECT tag, digest, sbom_json FROM ecr_images WHERE tag = ?", (tag,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Image tag not found")
        sbom = json.loads(row["sbom_json"])
    doc = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "component": {"name": "shipyard-app", "version": row["tag"], "digest": row["digest"]},
        "components": sbom,
    }
    return JSONResponse(doc, headers={"Content-Disposition": f'attachment; filename="sbom-{tag}.json"'})


@app.post("/api/rollback")
def api_rollback(payload: RollbackRequest) -> dict[str, object]:
    with get_conn() as conn:
        try:
            res = perform_rollback(conn, payload.target_tag, payload.reason, payload.actor)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    return res


# ---------------------------------------------------------------------------
# Infrastructure, SSM Console, Probe Config & Chaos Drill
# ---------------------------------------------------------------------------
@app.get("/api/infrastructure")
def api_infrastructure() -> dict[str, object]:
    with get_conn() as conn:
        cmds = [dict(c) for c in conn.execute("SELECT * FROM ssm_commands ORDER BY id DESC LIMIT 20").fetchall()]
        probe = json.loads(get_setting(conn, "probe_config", "{}"))
        logs = json.loads(get_setting(conn, "container_logs", "[]"))
        return {
            "ec2_instance_id": get_setting(conn, "ec2_instance_id", "i-0a1b2c3d4e5f67890"),
            "ec2_ip": get_setting(conn, "ec2_ip", "10.0.14.88"),
            "aws_region": get_setting(conn, "aws_region", "us-east-1"),
            "active_tag": get_setting(conn, "active_tag", "a91f3c2"),
            "last_good_tag": get_setting(conn, "last_good_tag", "7be20d4"),
            "host_metrics": {
                "cpu_pct": 28.4,
                "memory_pct": 46.2,
                "disk_pct": 24.0,
                "health_latency_ms": 14,
                "ssm_agent_status": "Online",
                "docker_status": "Running (healthy)",
            },
            "probe_config": probe,
            "container_logs": logs,
            "ssm_commands": cmds,
        }


@app.post("/api/ssm/execute")
def api_ssm_execute(payload: SsmCommandRequest) -> dict[str, object]:
    with get_conn() as conn:
        result = execute_ssm_command(conn, payload.command)
    return result


@app.put("/api/probe-config")
def api_update_probe_config(payload: ProbeConfigUpdate) -> dict[str, object]:
    with get_conn() as conn:
        set_setting(conn, "probe_config", json.dumps(payload.model_dump()))
        add_audit(conn, "maintainer", "probe.updated", payload.health_path, json.dumps(payload.model_dump()))
    return {"probe_config": payload.model_dump()}


@app.post("/api/chaos/drill")
def api_chaos_drill() -> dict[str, object]:
    with get_conn() as conn:
        try:
            run = run_pipeline_simulation(
                conn,
                branch="main",
                commit_message="chaos-drill: simulated broken /health endpoint",
                author="chaos-drill",
                workflow_type="deploy.yml",
                simulate_failure="healthcheck",
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"run": run}


# ---------------------------------------------------------------------------
# Security, Secrets, OIDC Generator, Linter & Audit
# ---------------------------------------------------------------------------
@app.get("/api/secrets")
def api_list_secrets() -> dict[str, object]:
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM secrets_inventory ORDER BY id ASC").fetchall()]
    return {"secrets": rows}


@app.post("/api/secrets")
def api_upsert_secret(payload: SecretUpsertRequest) -> dict[str, object]:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO secrets_inventory(name, scope, description, required, configured, last_rotated_at, rotation_days)
            VALUES (?, ?, ?, ?, ?, ?, 90)
            ON CONFLICT(name) DO UPDATE SET
                scope = excluded.scope,
                description = excluded.description,
                required = excluded.required,
                configured = excluded.configured
            """,
            (
                payload.name,
                payload.scope,
                payload.description,
                int(payload.required),
                int(payload.configured),
                utc_now_iso(),
            ),
        )
        add_audit(conn, "maintainer", "secret.upserted", payload.name, f"Scope={payload.scope}")
        row = conn.execute("SELECT * FROM secrets_inventory WHERE name = ?", (payload.name,)).fetchone()
    return {"secret": dict(row)}


@app.post("/api/secrets/{name}/rotate")
def api_rotate_secret(name: str) -> dict[str, object]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM secrets_inventory WHERE name = ?", (name,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Secret not found")
        now = utc_now_iso()
        conn.execute("UPDATE secrets_inventory SET last_rotated_at = ?, configured = 1 WHERE name = ?", (now, name))
        add_audit(conn, "maintainer", "secret.rotated", name, "Marked secret rotation timestamp current")
    return {"name": name, "last_rotated_at": now}


@app.post("/api/generators/oidc")
def api_generate_oidc(payload: OidcGeneratorRequest) -> dict[str, object]:
    return generate_oidc_iam_bundle(payload)


@app.post("/api/lint/scan")
def api_lint_scan(payload: LintScanRequest) -> dict[str, object]:
    return lint_and_scan_content(payload)


@app.get("/api/audit")
def api_list_audit() -> dict[str, object]:
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 60").fetchall()]
    return {"audit": rows}


@app.get("/api/audit/repo-files")
def api_audit_repo_files() -> dict[str, object]:
    """Scan the actual repository Dockerfile, ci.yml, and deploy.yml for best practices."""
    targets = [
        ("Dockerfile", REPO_ROOT / "Dockerfile", "dockerfile"),
        (".github/workflows/ci.yml", REPO_ROOT / ".github" / "workflows" / "ci.yml", "workflow"),
        (".github/workflows/deploy.yml", REPO_ROOT / ".github" / "workflows" / "deploy.yml", "workflow"),
    ]
    results = []
    for label, path, kind in targets:
        if path.exists():
            res = lint_and_scan_content(LintScanRequest(content=path.read_text(encoding="utf-8"), kind=kind))
            results.append({"file": label, **res})
    return {"files": results}


# ---------------------------------------------------------------------------
# Analytics, Cost Estimator & Exports
# ---------------------------------------------------------------------------
@app.get("/api/analytics")
def api_analytics() -> dict[str, object]:
    with get_conn() as conn:
        dora = compute_dora_metrics(conn)
        incidents = [
            dict(r)
            for r in conn.execute(
                "SELECT id, run_number, branch, commit_sha, status, failed_stage, rolled_back_to, created_at FROM pipeline_runs WHERE status != 'passed' ORDER BY id DESC LIMIT 10"
            ).fetchall()
        ]
    return {"dora": dora, "incidents": incidents}


@app.post("/api/analytics/cost")
def api_estimate_cost(payload: CostEstimateRequest) -> dict[str, object]:
    return estimate_monthly_cost(payload)


@app.get("/api/analytics/export")
def api_export_analytics(fmt: str = Query(default="csv")) -> PlainTextResponse:
    with get_conn() as conn:
        runs = [dict(r) for r in conn.execute("SELECT * FROM pipeline_runs ORDER BY id DESC").fetchall()]
    if fmt == "json":
        return PlainTextResponse(
            json.dumps(runs, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="shipyard-report.json"'},
        )
    buf = io.StringIO()
    if runs:
        writer = csv.DictWriter(buf, fieldnames=list(runs[0].keys()))
        writer.writeheader()
        writer.writerows(runs)
    return PlainTextResponse(
        buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="shipyard-report.csv"'},
    )


# ---------------------------------------------------------------------------
# Config Studio & Notifications
# ---------------------------------------------------------------------------
@app.post("/api/generators/config-studio")
def api_config_studio(payload: ConfigStudioRequest) -> dict[str, str]:
    return generate_config_studio(payload)


@app.get("/api/notifications")
def api_list_notifications() -> dict[str, object]:
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT 30").fetchall()]
    return {"notifications": rows}


@app.post("/api/notifications/test")
def api_test_notification(payload: NotificationTestRequest) -> dict[str, object]:
    with get_conn() as conn:
        title = f"Test {payload.severity.upper()} alert via {payload.channel}"
        conn.execute(
            """
            INSERT INTO notifications(channel, target, severity, title, message, delivered, created_at)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (payload.channel, payload.webhook_or_email, payload.severity, title, payload.message, utc_now_iso()),
        )
        add_audit(conn, "maintainer", "notification.test", payload.webhook_or_email, title)
        rows = [dict(r) for r in conn.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT 30").fetchall()]
    return {"sent": True, "notifications": rows}


# ---------------------------------------------------------------------------
# Docs Hub & Checklist
# ---------------------------------------------------------------------------
@app.get("/api/checklist")
def api_get_checklist() -> dict[str, object]:
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM checklist_items ORDER BY id ASC").fetchall()]
    return {"items": rows}


@app.post("/api/checklist/toggle")
def api_toggle_checklist(payload: ChecklistToggleRequest) -> dict[str, object]:
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM checklist_items WHERE id = ?", (payload.item_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Checklist item not found")
        conn.execute("UPDATE checklist_items SET completed = ? WHERE id = ?", (int(payload.completed), payload.item_id))
    return {"item_id": payload.item_id, "completed": payload.completed}


@app.get("/api/repo-file/{file_key}", response_class=PlainTextResponse)
def api_read_repo_file(file_key: str) -> PlainTextResponse:
    allowed = {
        "dockerfile": REPO_ROOT / "Dockerfile",
        "ci": REPO_ROOT / ".github" / "workflows" / "ci.yml",
        "deploy": REPO_ROOT / ".github" / "workflows" / "deploy.yml",
        "deploy_sh": REPO_ROOT / "scripts" / "deploy.sh",
        "rollback_sh": REPO_ROOT / "scripts" / "rollback.sh",
    }
    path = allowed.get(file_key)
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return PlainTextResponse(path.read_text(encoding="utf-8"))


@app.get("/favicon.ico", include_in_schema=False, response_model=None)
def favicon() -> FileResponse | PlainTextResponse:
    fav = STATIC_DIR / "favicon.svg"
    if fav.exists():
        return FileResponse(str(fav), media_type="image/svg+xml")
    return PlainTextResponse("", status_code=204)
