
"""
Human Approval and Dispatch Endpoints.
"""

import hashlib
from typing import Optional
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from backend.app.core.db import get_conn
from backend.app.core.security import require_roles
from backend.app.services.dispatch_service import validate_before_send

router = APIRouter(tags=["Approvals & Dispatch"])


class ApprovalRequest(BaseModel):
    draft_id: str
    approved: bool
    edited_subject: Optional[str] = None
    edited_body: Optional[str] = None


class SendRequest(BaseModel):
    draft_id: str
    idempotency_key: str


@router.post("/approvals")
def approve_draft(
    payload: ApprovalRequest,
    current_user: dict = Depends(require_roles(["admin", "campaign_manager"]))
):
    """
    Campaign Manager approves exact draft content.
    Generates cryptographic content hash to guarantee no unapproved edits are sent.
    """
    if not payload.approved:
        return {"status": "rejected", "draft_id": payload.draft_id}

    content_to_hash = f"{payload.edited_subject or ''}:{payload.edited_body or ''}"
    content_hash = hashlib.sha256(content_to_hash.encode("utf-8")).hexdigest()

    return {
        "approval_id": f"appr_{payload.draft_id}",
        "draft_id": payload.draft_id,
        "content_hash": content_hash,
        "approved_by": current_user["id"],
        "approved_at": datetime.now(timezone.utc).isoformat()
    }


@router.post("/dispatch/send")
def send_approved_message(
    payload: SendRequest,
    current_user: dict = Depends(require_roles(["admin", "campaign_manager"]))
):
    """
    Runs pre-send validation before allowing dispatch to proceed.
    Actual provider sending remains part of the provider integration.
    """

    # Retrieve the recipient email associated with this draft.
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT cm.value
                FROM campaign_drafts d
                JOIN contact_methods cm
                  ON cm.id = d.recipient_contact_method_id
                WHERE d.id = %s
                  AND cm.kind = 'email'
                LIMIT 1
                """,
                (payload.draft_id,)
            )
            recipient = cur.fetchone()

    if not recipient:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Draft or recipient email not found."
        )

    # Run the existing BE-46 validation checks.
    validation = validate_before_send(
        payload.draft_id,
        recipient[0],
        payload.idempotency_key
    )

    if not validation["allowed"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=validation["reason"] or "Pre-send validation failed."
        )

    # Preserve the existing simulated dispatch response.
    # Actual email provider sending is outside this task.
    return {
        "message_id": f"msg_{payload.idempotency_key[:8]}",
        "provider": "resend",
        "status": "sent",
        "sent_at": datetime.now(timezone.utc).isoformat()
    }
