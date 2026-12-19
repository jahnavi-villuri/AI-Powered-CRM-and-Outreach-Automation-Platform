"""
Error Center Repository.
Direct parameterised SQL access via psycopg3.
STRICTLY NO ORM.
"""

from typing import Any, Dict, List, Optional
from uuid import UUID

from psycopg.rows import dict_row

from backend.app.core.db import get_conn

MAX_LIST_LIMIT = 200


def _serialize_error(
    row: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Convert database row fields into JSON-safe Python primitives."""
    if row is None:
        return None

    result = dict(row)
    for key in ("id", "job_id"):
        if result.get(key) is not None:
            result[key] = str(result[key])
    return result


def _normalize_optional_filter(value: Optional[str]) -> Optional[str]:
    """Normalize optional string filters, treating blank strings as None."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Filter values must be strings or None.")
    stripped = value.strip()
    return stripped or None


def list_errors(
    status: Optional[str] = None,
    category: Optional[str] = None,
    workflow: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """
    Retrieve recent records from automation_errors ordered newest first.

    Supports optional filtering by status, category, and workflow, plus
    validated limit/offset pagination.
    """
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise ValueError("limit must be an integer.")
    if isinstance(offset, bool) or not isinstance(offset, int):
        raise ValueError("offset must be an integer.")
    if limit < 1 or limit > MAX_LIST_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_LIST_LIMIT}.")
    if offset < 0:
        raise ValueError("offset cannot be negative.")

    status_filter = _normalize_optional_filter(status)
    category_filter = _normalize_optional_filter(category)
    workflow_filter = _normalize_optional_filter(workflow)

    query = """
        SELECT
            ae.id,
            ae.job_id,
            aj.correlation_id,
            ae.workflow,
            ae.failed_step,
            ae.category,
            ae.redacted_message,
            ae.retry_count,
            ae.next_retry_at,
            ae.owner,
            ae.replay_eligible,
            ae.ai_suggestion,
            ae.resolution_notes,
            ae.status,
            ae.created_at,
            ae.updated_at
        FROM automation_errors AS ae
        LEFT JOIN automation_jobs AS aj
            ON aj.id = ae.job_id
        WHERE
            (%s::varchar IS NULL OR ae.status = %s)
            AND (%s::varchar IS NULL OR ae.category = %s)
            AND (%s::varchar IS NULL OR ae.workflow = %s)
        ORDER BY ae.created_at DESC, ae.id ASC
        LIMIT %s OFFSET %s
    """

    params = (
        status_filter,
        status_filter,
        category_filter,
        category_filter,
        workflow_filter,
        workflow_filter,
        limit,
        offset,
    )

    with get_conn() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, params)
        rows = cur.fetchall()

    return [_serialize_error(row) for row in rows]


def replay_error(error_id: Any) -> Dict[str, Any]:
    """
    Transition an eligible open error record to 'retrying' atomically.

    Uses a database transaction and row-level locking (FOR UPDATE) so
    concurrent replay requests cannot update the same record twice.

    Note: This only persists the 'retrying' state transition in PostgreSQL;
    no background replay dispatcher or queue worker exists in the codebase
    to execute the underlying job replay.
    """
    try:
        parsed_id = (
            error_id if isinstance(error_id, UUID) else UUID(str(error_id))
        )
    except (ValueError, TypeError, AttributeError):
        return {
            "outcome": "not_found",
            "reason": "invalid_uuid",
            "error": None,
        }

    select_query = """
        SELECT
            id,
            job_id,
            workflow,
            failed_step,
            category,
            redacted_message,
            retry_count,
            next_retry_at,
            owner,
            replay_eligible,
            ai_suggestion,
            resolution_notes,
            status,
            created_at,
            updated_at
        FROM automation_errors
        WHERE id = %s
        FOR UPDATE
    """

    update_query = """
        UPDATE automation_errors
        SET
            status = 'retrying',
            updated_at = NOW()
        WHERE id = %s
          AND replay_eligible = TRUE
          AND status = 'open'
        RETURNING
            id,
            job_id,
            workflow,
            failed_step,
            category,
            redacted_message,
            retry_count,
            next_retry_at,
            owner,
            replay_eligible,
            ai_suggestion,
            resolution_notes,
            status,
            created_at,
            updated_at
    """

    with get_conn() as conn:
        with conn.transaction():
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(select_query, (parsed_id,))
                existing = cur.fetchone()

                if existing is None:
                    return {
                        "outcome": "not_found",
                        "reason": "missing",
                        "error": None,
                    }

                if not existing["replay_eligible"]:
                    return {
                        "outcome": "ineligible",
                        "reason": "replay_ineligible",
                        "error": _serialize_error(existing),
                    }

                if existing["status"] != "open":
                    return {
                        "outcome": "ineligible",
                        "reason": f"invalid_status_{existing['status']}",
                        "error": _serialize_error(existing),
                    }

                cur.execute(update_query, (parsed_id,))
                updated = cur.fetchone()

                return {
                    "outcome": "accepted",
                    "reason": "status_updated_to_retrying",
                    "error": _serialize_error(updated),
                }
