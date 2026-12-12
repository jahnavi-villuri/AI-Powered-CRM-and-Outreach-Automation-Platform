"""
Health and System Status Endpoints.
"""

import logging
from datetime import datetime, timezone
from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from backend.app.core.config import get_settings
from backend.app.core.db import get_conn

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Health & Monitoring"])


@router.get("/health")
def health_check():
    """Service liveness and version check."""
    settings = get_settings()
    return {
        "status": "healthy",
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


SYSTEM_HEALTH_QUERY = """
SELECT
    job_stats.jobs_running,
    job_stats.jobs_completed,
    job_stats.jobs_failed,
    job_stats.jobs_retrying,
    credit_stats.daily_credits_used,
    credit_stats.monthly_credits_used,
    source_stats.active_sources,
    source_stats.quarantined_sources,
    error_stats.errors_24h
FROM (
    SELECT
        COUNT(*) FILTER (WHERE status = 'running')::int AS jobs_running,
        COUNT(*) FILTER (WHERE status = 'completed')::int AS jobs_completed,
        COUNT(*) FILTER (WHERE status = 'failed')::int AS jobs_failed,
        COUNT(*) FILTER (WHERE status = 'retrying')::int AS jobs_retrying
    FROM automation_jobs
) AS job_stats
CROSS JOIN (
    SELECT
        COALESCE(
            SUM(credits_used) FILTER (
                WHERE created_at >= (
                    date_trunc('day', NOW() AT TIME ZONE 'UTC')
                    AT TIME ZONE 'UTC'
                )
            ),
            0
        )::int AS daily_credits_used,
        COALESCE(
            SUM(credits_used) FILTER (
                WHERE created_at >= (
                    date_trunc('month', NOW() AT TIME ZONE 'UTC')
                    AT TIME ZONE 'UTC'
                )
            ),
            0
        )::int AS monthly_credits_used
    FROM enrichment_requests
) AS credit_stats
CROSS JOIN (
    SELECT
        COUNT(*) FILTER (
            WHERE is_enabled = TRUE AND status = 'healthy'
        )::int AS active_sources,
        COUNT(*) FILTER (
            WHERE status = 'quarantined'
        )::int AS quarantined_sources
    FROM sources
) AS source_stats
CROSS JOIN (
    SELECT
        COUNT(*) FILTER (
            WHERE created_at >= NOW() - INTERVAL '24 hours'
        )::int AS errors_24h
    FROM automation_errors
) AS error_stats
"""


@router.get("/system/health")
def system_health_status():
    """Summary metrics: queues, credit usage, sources, and recent errors."""
    settings = get_settings()
    timestamp = datetime.now(timezone.utc).isoformat()

    try:
        with get_conn() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(SYSTEM_HEALTH_QUERY)
            metrics = cur.fetchone()
    except Exception:
        logger.exception(
            "Failed to query system health metrics from PostgreSQL"
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "unhealthy",
                "n8n_status": "unknown",
                "database": "disconnected",
                "daily_credits_used": None,
                "daily_credit_budget": settings.DAILY_CREDIT_BUDGET,
                "monthly_credits_used": None,
                "monthly_credit_budget": settings.MONTHLY_CREDIT_BUDGET,
                "errors_24h": None,
                "active_sources": None,
                "quarantined_sources": None,
                "jobs": {
                    "running": None,
                    "completed": None,
                    "failed": None,
                    "retrying": None,
                },
                "detail": "Database health check failed.",
                "timestamp": timestamp,
            },
        )

    return {
        "status": "healthy",
        "n8n_status": "unknown",
        "database": "connected",
        "daily_credits_used": metrics["daily_credits_used"],
        "daily_credit_budget": settings.DAILY_CREDIT_BUDGET,
        "monthly_credits_used": metrics["monthly_credits_used"],
        "monthly_credit_budget": settings.MONTHLY_CREDIT_BUDGET,
        "errors_24h": metrics["errors_24h"],
        "active_sources": metrics["active_sources"],
        "quarantined_sources": metrics["quarantined_sources"],
        "jobs": {
            "running": metrics["jobs_running"],
            "completed": metrics["jobs_completed"],
            "failed": metrics["jobs_failed"],
            "retrying": metrics["jobs_retrying"],
        },
        "timestamp": timestamp,
    }
