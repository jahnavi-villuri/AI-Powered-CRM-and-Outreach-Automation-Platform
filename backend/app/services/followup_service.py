
"""
BE-50: Follow-up Cancellation Rules.

Cancels any still-queued outreach_messages so no further follow-up is sent
once one of these happens:
  - the recipient replies,
  - the recipient bounces or unsubscribes,
  - the campaign is paused.

A "pending follow-up" is any outreach_messages row with status = 'queued'.
Rows already 'sent', 'failed' or 'cancelled' are left untouched.

All SQL is parameterised raw SQL (no ORM), as required by CONTRIBUTING.md.
"""

from contextlib import nullcontext
from typing import Optional
from uuid import UUID

import psycopg

from backend.app.core.db import transaction

VALID_REASONS = {"replied", "bounced", "unsubscribed", "campaign_paused"}


def cancel_pending_followups(
    *,
    reason: str,
    recipient: Optional[str] = None,
    opportunity_id: Optional[UUID] = None,
    campaign_id: Optional[UUID] = None,
    connection: Optional[psycopg.Connection] = None,
) -> int:
    """
    Cancel all queued outreach_messages matching exactly one scope:
      - recipient        -> every queued message to that email address
                             (reply / bounce / unsubscribe triggers)
      - campaign_id       -> every queued message belonging to that campaign
                             (campaign-paused trigger)
      - opportunity_id    -> every queued message belonging to that opportunity

    Pass `connection` to run inside a transaction the caller already opened
    (e.g. the callbacks endpoint, which also writes a suppression entry in
    the same transaction). Omit it to open a new transaction of its own.

    Returns the number of messages cancelled.
    """

    if reason not in VALID_REASONS:
        raise ValueError(f"reason must be one of {sorted(VALID_REASONS)}")

    scopes = [s for s in (recipient, opportunity_id, campaign_id) if s is not None]
    if len(scopes) != 1:
        raise ValueError(
            "Exactly one of recipient, opportunity_id or campaign_id is required."
        )

    if recipient is not None:
        where_sql = "LOWER(recipient) = %s"
        params = (recipient.strip().lower(),)
    elif opportunity_id is not None:
        where_sql = """draft_id IN (
            SELECT id FROM campaign_drafts WHERE opportunity_id = %s
        )"""
        params = (opportunity_id,)
    else:
        where_sql = """draft_id IN (
            SELECT id FROM campaign_drafts WHERE campaign_id = %s
        )"""
        params = (campaign_id,)

    sql = f"""
        UPDATE outreach_messages
        SET status = 'cancelled'
        WHERE status = 'queued' AND {where_sql}
    """

    ctx = nullcontext(connection) if connection is not None else transaction()
    with ctx as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.rowcount
