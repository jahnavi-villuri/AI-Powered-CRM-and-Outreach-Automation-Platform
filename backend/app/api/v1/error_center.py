"""
Error Center Router.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from backend.app.core.security import require_roles

router = APIRouter(tags=["Error Center"])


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


@router.get("/error_center")
def list_errors(current_user: dict = Depends(require_roles(["admin", "developer"]))):
    """Lists recent system and automation errors."""
    return SAMPLE_ERRORS


@router.post("/error_center/{id}/replay")
def replay_error(id: str, current_user: dict = Depends(require_roles(["admin", "developer"]))):
    """Triggers retry of a failed job if replay eligible."""
    for err in SAMPLE_ERRORS:
        if err["id"] == id:
            if not err["replay_eligible"]:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This error category is not eligible for automated replay. Manual reconciliation required."
                )
            err["status"] = "retrying"
            return {"status": "replay_queued", "error_id": id}

    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Error record not found")
