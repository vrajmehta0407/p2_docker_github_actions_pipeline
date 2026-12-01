"""Pydantic schemas for Shipyard API endpoints."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class TriggerWorkflowRequest(BaseModel):
    branch: str = Field(default="main", min_length=1, max_length=100)
    commit_message: str = Field(default="feat: update ML inference weights", max_length=200)
    author: str = Field(default="maintainer", max_length=80)
    workflow_type: Literal["deploy.yml", "ci.yml"] = "deploy.yml"
    simulate_failure: Literal["none", "test", "healthcheck"] = "none"


class RollbackRequest(BaseModel):
    target_tag: str = Field(..., min_length=3, max_length=64)
    reason: str = Field(default="Manual rollback from Shipyard", max_length=250)
    actor: str = Field(default="maintainer", max_length=80)


class FreezeToggleRequest(BaseModel):
    frozen: bool
    reason: str = Field(default="", max_length=250)


class ProbeConfigUpdate(BaseModel):
    health_path: str = Field(default="/health", min_length=1, max_length=100)
    interval_seconds: int = Field(default=2, ge=1, le=60)
    max_retries: int = Field(default=15, ge=1, le=60)
    timeout_seconds: int = Field(default=3, ge=1, le=30)
    auto_rollback: bool = True


class SsmCommandRequest(BaseModel):
    command: str = Field(..., min_length=2, max_length=400)


class SecretUpsertRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    scope: Literal["GitHub Secret", "GitHub Variable", "OIDC", "EC2 Env"] = "GitHub Secret"
    description: str = Field(default="", max_length=200)
    required: bool = True
    configured: bool = True


class OidcGeneratorRequest(BaseModel):
    aws_account_id: str = Field(default="123456789012", pattern=r"^\d{12}$")
    aws_region: str = Field(default="us-east-1", min_length=4, max_length=30)
    github_owner: str = Field(default="acme-org", min_length=1, max_length=80)
    github_repo: str = Field(default="shipyard-ml-api", min_length=1, max_length=100)
    branch: str = Field(default="main", min_length=1, max_length=80)
    ecr_repo: str = Field(default="shipyard-app", min_length=1, max_length=80)
    ec2_instance_id: str = Field(default="i-0a1b2c3d4e5f67890", min_length=4, max_length=40)


class LintScanRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=50000)
    kind: Literal["auto", "dockerfile", "workflow", "env"] = "auto"


class ConfigStudioRequest(BaseModel):
    python_version: Literal["3.11", "3.12", "3.13"] = "3.12"
    app_port: int = Field(default=8000, ge=1024, le=65535)
    non_root: bool = True
    use_buildx_cache: bool = True
    enable_ruff: bool = True
    min_coverage: int = Field(default=80, ge=0, le=100)
    slack_alerts: bool = True
    auto_rollback: bool = True
    aws_region: str = Field(default="us-east-1", min_length=4, max_length=30)
    ecr_repo: str = Field(default="shipyard-app", min_length=1, max_length=80)


class NotificationTestRequest(BaseModel):
    channel: Literal["slack", "email"] = "slack"
    webhook_or_email: str = Field(default="#ops-deploys", min_length=2, max_length=200)
    severity: Literal["critical", "warning", "info"] = "critical"
    message: str = Field(
        default="Health check failed on /health after push to main; auto-rollback restored previous tag.",
        max_length=500,
    )


class ChecklistToggleRequest(BaseModel):
    item_id: str
    completed: bool


class PredictRequest(BaseModel):
    cpu_load: float = Field(default=0.42, ge=0.0, le=1.0)
    memory_usage: float = Field(default=0.55, ge=0.0, le=1.0)
    latency_ms: float = Field(default=48.0, ge=0.0, le=10000.0)
    error_rate: float = Field(default=0.005, ge=0.0, le=1.0)
    requests_per_sec: float = Field(default=120.0, ge=0.0, le=100000.0)


class PruneImagesRequest(BaseModel):
    keep_latest: int = Field(default=3, ge=1, le=20)


class CostEstimateRequest(BaseModel):
    deploys_per_day: int = Field(default=6, ge=1, le=200)
    avg_build_minutes: float = Field(default=3.5, ge=0.5, le=30.0)
    image_size_mb: float = Field(default=185.0, ge=20.0, le=5000.0)
    ec2_instance: Literal["t3.micro", "t3.small", "t3.medium", "c6i.large"] = "t3.small"
    retained_images: int = Field(default=20, ge=1, le=500)


class GitHubSyncRequest(BaseModel):
    owner: str = Field(..., min_length=1, max_length=80)
    repo: str = Field(..., min_length=1, max_length=100)
    limit: int = Field(default=8, ge=1, le=20)


class ApiMessage(BaseModel):
    status: str
    detail: str
    data: dict[str, Any] = Field(default_factory=dict)
