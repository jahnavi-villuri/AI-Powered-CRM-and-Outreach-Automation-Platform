"""
Error Center and Guardrail Webhook Router.
"""

import logging
from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from backend.app.core.security import require_roles
from backend.app.repositories import error_center_repo

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Error Center & Guardrails"])


class ErrorWebhookPayload(BaseModel):
    workflow: str
    job_id: str
    correlation_id: str
    failed_step: str
    category: str
    redacted_message: str
    retry_count: int = 0
    next_retry_at: Optional[str] = None
    owner: str = "automation"
    replay_eligible: bool = True
    payload_snapshot: Optional[dict] = None


SAMPLE_ERRORS = [
    {
        "id": "err_001",
        "workflow": "daily_discovery",
        "job_id": "job_sample_01",
        "correlation_id": "corr_c8f2b730-811c",
        "failed_step": "fetch_naukri_listings",
        "category": "rate_limit",
        "redacted_message": "HTTP 429 Too Many Requests received from target source",
        "retry_count": 2,
        "next_retry_at": "2026-10-16T14:30:00Z",
        "owner": "automation",
        "replay_eligible": True,
        "ai_suggestion": "Target rate limited requests. Increase backoff window or reduce concurrency.",
        "status": "open"
    }
]


@router.post("/guardrails/error-webhook")
def record_automation_error(payload: ErrorWebhookPayload):
    """Ingests error occurrences from n8n and scraper workers."""
    replay_eligible = payload.replay_eligible
    # Send timeouts and provider rejections cannot be replayed blindly
    if payload.category in ["send_timeout", "permanent_provider_rejection"]:
        replay_eligible = False

    error_record = payload.model_dump()
    error_record["id"] = f"err_{len(SAMPLE_ERRORS) + 1:03d}"
    error_record["replay_eligible"] = replay_eligible
    error_record["status"] = "open"
    SAMPLE_ERRORS.append(error_record)
    return {"status": "recorded", "error_id": error_record["id"]}


@router.get("/error_center")
def list_errors(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    category: Optional[str] = Query(default=None),
    workflow: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(require_roles(["admin", "developer"])),
):
    """Lists recent system and automation errors."""
    try:
        return error_center_repo.list_errors(
            status=status_filter,
            category=category,
            workflow=workflow,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("Failed to list error center records")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve error center records.",
        ) from exc


@router.post("/error_center/{id}/replay")
def replay_error(
    id: str,
    current_user: dict = Depends(require_roles(["admin", "developer"])),
):
    """Transitions an eligible open error record to retrying."""
    try:
        result = error_center_repo.replay_error(id)
    except Exception as exc:
        logger.exception(
            "Failed to process replay request for error_id=%s",
            id,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to process error replay request.",
        ) from exc

    outcome = result.get("outcome")
    if outcome == "not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Error record not found",
        )
    if outcome == "ineligible":
        detail = (
            "This error category is not eligible for automated replay. "
            "Manual reconciliation required."
            if result.get("reason") == "replay_ineligible"
            else "This error record is not in an open state "
            "and cannot be replayed."
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=detail,
        )
    if outcome == "accepted":
        error_record = result.get("error") or {}
        return {
            "status": error_record.get("status", "retrying"),
            "outcome": "accepted",
            "error_id": error_record.get("id", id),
            "message": (
                "Error status transitioned to retrying. No replay dispatcher "
                "is currently configured to execute the job."
            ),
        }

    logger.error(
        "Unexpected replay_error outcome %r for error_id=%s",
        outcome,
        id,
    )
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Failed to process error replay request.",
    )
