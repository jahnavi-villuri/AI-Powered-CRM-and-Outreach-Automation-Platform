"""
BE-52: Error Webhook & Storage Router.

Ingests automation and scraper errors via POST /api/v1/guardrails/error-webhook,
redacts secrets/credentials/PII from messages, stack traces, and payloads before
persisting to automation_errors, classifies errors into the canonical 9-category
taxonomy, and forces replay_eligible = False for send timeouts and provider rejections.

All database writes use parameterised raw SQL via psycopg (strictly NO ORM).
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, field_validator, model_validator

from backend.app.core.config import get_settings
from backend.app.core.db import transaction

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Error Center & Guardrails"])

REDACTED_SECRET = "[REDACTED_SECRET]"
REDACTED_PHONE = "[REDACTED_PHONE]"

ALLOWED_CATEGORIES = frozenset(
    {
        "temporary_network",
        "rate_limit",
        "invalid_input",
        "expired_credential",
        "credit_exhaustion",
        "source_layout_changed",
        "ai_output_invalid",
        "send_timeout",
        "permanent_provider_rejection",
    }
)

CATEGORY_ALIASES = {
    "provider_rejection": "permanent_provider_rejection",
}

NON_REPLAYABLE_CATEGORIES = frozenset(
    {
        "send_timeout",
        "permanent_provider_rejection",
    }
)

AUTO_CLASSIFY_SENTINELS = frozenset({"", "auto", "unknown"})

SENSITIVE_KEY_TERMS = (
    "password",
    "passwd",
    "pwd",
    "secret",
    "token",
    "apikey",
    "authorization",
    "credential",
    "privatekey",
    "databaseurl",
    "conninfo",
    "dsn",
    "cookie",
    "xscrapersecret",
    "xerrorsecret",
    "xprovidersignature",
)

EMAIL_KEY_TERMS = ("email",)
PHONE_KEY_TERMS = ("phone", "mobile", "telephone")

# --- Redaction Patterns ---
_PRIVATE_KEY_BLOCK_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.IGNORECASE,
)

# Matches URI credentials like postgresql://user:password@host/db
_URL_CREDENTIALS_RE = re.compile(
    r"((?:postgres(?:ql)?(?:\+\w+)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqp|amqps|https?)://)"
    r"([^\s/@:\"']*:[^\s/@\"']+)@",
    re.IGNORECASE,
)

# Matches libpq key=value password pairs like password=mysecret or password='my secret'
_DSN_PASSWORD_RE = re.compile(
    r"\b(password|passwd|pwd)\s*=\s*(?:(?P<q>['\"])([^'\"]*)\2|([^\s,;]+))",
    re.IGNORECASE,
)

_AUTH_SCHEME_RE = re.compile(
    r"\b(?:"
    r"(?P<scheme>Bearer)\s+(?!\[REDACTED_)[A-Za-z0-9\-._~+/]+=*"
    r"|(?P<basic>Basic)\s+(?!\[REDACTED_)[A-Za-z0-9+/=]{6,}"
    r"|(?P<auth_tok>Authorization\s*:\s*Token)\s+(?!\[REDACTED_)\S+"
    r"|(?P<tok>Token)\s+(?!\[REDACTED_)(?=[A-Za-z0-9\-._~+/=]{12,}\b)(?=.*[\d\-._~+/=])[A-Za-z0-9\-._~+/]+=*"
    r")",
    re.IGNORECASE,
)

_JWT_RE = re.compile(
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"
)

_PROVIDER_KEY_RE = re.compile(
    r"\b(?:"
    r"AIza[0-9A-Za-z_-]{20,}"
    r"|sk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{16,}"
    r"|(?:pk|rk)_(?:live|test)_[A-Za-z0-9]{16,}"
    r"|SG\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    r"|re_[A-Za-z0-9_]{16,}"
    r"|gh[pousr]_[A-Za-z0-9]{16,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|AKIA[0-9A-Z]{16}"
    r")\b"
)

_KV_SECRET_RE = re.compile(
    r"""(?P<prefix>['"]?\b(?:"""
    r"password|passwd|pwd|secret|client_secret|api_key|apikey|"
    r"access_token|refresh_token|auth_token|authentication_token|token|"
    r"authorization|private_key|credential|credentials|"
    r"x-api-key|x_api_key|x-scraper-secret|x_scraper_secret|"
    r"x-error-secret|x_error_secret|x-provider-signature|x_provider_signature|"
    r"cookie|set-cookie|database_url|dsn"
    r""")\b['"]?\s*[:=]\s*)"""
    r"(?:(?P<q>['\"])(?!\[REDACTED_)(?P<qval>[^'\"]+)(?P=q)"
    r"|(?!['\"]|\[REDACTED_)(?:(?:Bearer|Basic|Token)\s+\S+|[^\s,;}\])]+))",
    re.IGNORECASE,
)

_EMAIL_RE = re.compile(r"([a-zA-Z0-9_.+-]+)@([a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)")

# Require '+' prefix to avoid corrupting stack trace line numbers, UUIDs, or ISO dates
_INTL_PHONE_RE = re.compile(
    r"(?<!\w)\+\d{1,3}[\s.-]?\(?\d{2,4}\)?[\s.-]?\d{3,4}[\s.-]?\d{3,4}\b"
)

# --- Classification Rules (ordered from most specific to most general) ---
_CLASSIFICATION_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "send_timeout",
        (
            "send_timeout",
            "send timeout",
            "dispatch timeout",
            "smtp timeout",
            "email timeout",
            "timeout while sending",
            "timed out sending",
            "timed out while sending",
            "socket timeout during provider dispatch",
        ),
    ),
    (
        "permanent_provider_rejection",
        (
            "permanent_provider_rejection",
            "provider_rejection",
            "provider rejection",
            "hard bounce",
            "hard_bounce",
            "permanent bounce",
            "invalid recipient",
            "mailbox unavailable",
            "user unknown",
            "recipient rejected",
            "address rejected",
            "550 5.1.1",
            "suppressed recipient",
            "rejected by provider",
        ),
    ),
    (
        "credit_exhaustion",
        (
            "credit_exhaustion",
            "credit exhaustion",
            "credit limit",
            "out of credits",
            "insufficient credits",
            "no credits remaining",
            "credits exhausted",
            "budget exceeded",
            "budgetexhaustederror",
            "payment required",
        ),
    ),
    (
        "rate_limit",
        (
            "rate_limit",
            "rate limit",
            "rate-limit",
            "ratelimiterror",
            "too many requests",
            "http 429",
            "status 429",
            "429 ",
            "throttled",
            "retry-after",
        ),
    ),
    (
        "expired_credential",
        (
            "expired_credential",
            "expired credential",
            "expired token",
            "token expired",
            "credential expired",
            "api key expired",
            "invalid api key",
            "invalid credentials",
            "authentication failed",
            "unauthorized",
            "http 401",
            "status 401",
        ),
    ),
    (
        "source_layout_changed",
        (
            "source_layout_changed",
            "source layout changed",
            "selectornotfounderror",
            "selector not found",
            "missing dom",
            "dom element",
            "css selector",
            "xpath",
            "html altered",
            "layout changed",
            "unable to locate element",
            "no such element",
            "broken selector",
        ),
    ),
    (
        "ai_output_invalid",
        (
            "ai_output_invalid",
            "ai output invalid",
            "fact-check",
            "fact check",
            "hallucinat",
            "output_guard",
            "invalid json from ai",
            "model output failed",
            "ai schema",
            "draft validation",
            "gemini",
        ),
    ),
    (
        "invalid_input",
        (
            "invalid_input",
            "invalid input",
            "validation error",
            "validationerror",
            "schema mismatch",
            "missing required field",
            "malformed",
            "unprocessable",
            "bad request",
            "valueerror",
            "typeerror",
            "keyerror",
            "http 400",
            "http 422",
        ),
    ),
    (
        "temporary_network",
        (
            "temporary_network",
            "temporary network",
            "connection reset",
            "connection refused",
            "connectionerror",
            "networktimeout",
            "dns",
            "name resolution",
            "bad gateway",
            "service unavailable",
            "gateway timeout",
            "econnreset",
            "etimedout",
            "502",
            "503",
            "504",
            "timeout",
            "timed out",
            "socket error",
            "network",
        ),
    ),
)


def _mask_email_match(match: re.Match[str]) -> str:
    local_part = match.group(1)
    domain = match.group(2)
    return f"{local_part[:1]}***@{domain}"


def _replace_dsn_password(match: re.Match[str]) -> str:
    key = match.group(1)
    quote = match.group("q") or ""
    return f"{key}={quote}{REDACTED_SECRET}{quote}"


def _replace_auth_scheme(match: re.Match[str]) -> str:
    label = (
        match.group("scheme")
        or match.group("basic")
        or match.group("auth_tok")
        or match.group("tok")
    )
    return f"{label} {REDACTED_SECRET}"


def _replace_kv_secret(match: re.Match[str]) -> str:
    quote = match.group("q") or ""
    return f"{match.group('prefix')}{quote}{REDACTED_SECRET}{quote}"


def redact_secrets(text: str) -> str:
    """
    Redact secrets, DB credentials, bearer/JWT tokens, provider API keys,
    private keys, emails, and international phone numbers from text.
    """
    if not text:
        return text

    cleaned = _PRIVATE_KEY_BLOCK_RE.sub(REDACTED_SECRET, text)
    cleaned = _URL_CREDENTIALS_RE.sub(rf"\1{REDACTED_SECRET}@", cleaned)
    cleaned = _DSN_PASSWORD_RE.sub(_replace_dsn_password, cleaned)
    cleaned = _AUTH_SCHEME_RE.sub(_replace_auth_scheme, cleaned)
    cleaned = _JWT_RE.sub(REDACTED_SECRET, cleaned)
    cleaned = _PROVIDER_KEY_RE.sub(REDACTED_SECRET, cleaned)
    cleaned = _KV_SECRET_RE.sub(_replace_kv_secret, cleaned)
    cleaned = _EMAIL_RE.sub(_mask_email_match, cleaned)
    cleaned = _INTL_PHONE_RE.sub(REDACTED_PHONE, cleaned)
    return cleaned


def _normalize_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.lower())


def redact_payload(value: Any, parent_key: Optional[str] = None) -> Any:
    """Recursively redact sensitive keys and secret patterns in payload data."""
    if isinstance(value, dict):
        sanitized: dict[Any, Any] = {}
        for item_key, item_value in value.items():
            norm_key = _normalize_key(str(item_key))
            if any(term in norm_key for term in SENSITIVE_KEY_TERMS):
                sanitized[item_key] = REDACTED_SECRET
            elif any(term in norm_key for term in PHONE_KEY_TERMS):
                sanitized[item_key] = REDACTED_PHONE
            elif any(term in norm_key for term in EMAIL_KEY_TERMS):
                if isinstance(item_value, str):
                    sanitized[item_key] = _EMAIL_RE.sub(_mask_email_match, item_value)
                else:
                    sanitized[item_key] = redact_payload(item_value, parent_key=norm_key)
            else:
                sanitized[item_key] = redact_payload(item_value, parent_key=norm_key)
        return sanitized

    if isinstance(value, list):
        return [redact_payload(item, parent_key=parent_key) for item in value]

    if isinstance(value, tuple):
        return [redact_payload(item, parent_key=parent_key) for item in value]

    if isinstance(value, str):
        return redact_secrets(value)

    return value


def _classify_by_status_code(status_code: Optional[int], failed_step: str) -> Optional[str]:
    if status_code is None:
        return None
    if status_code == 429:
        return "rate_limit"
    if status_code == 402:
        return "credit_exhaustion"
    if status_code == 401:
        return "expired_credential"
    if status_code in (400, 422):
        return "invalid_input"
    if status_code in (502, 503, 504):
        return "temporary_network"
    if status_code in (550, 551, 553, 554):
        return "permanent_provider_rejection"
    if status_code == 408 and any(k in failed_step for k in ("send", "dispatch", "email")):
        return "send_timeout"
    return None


def classify_error(
    message: str = "",
    stack_trace: Optional[str] = None,
    failed_step: str = "",
    status_code: Optional[int] = None,
    payload_snapshot: Any = None,
) -> str:
    """
    Classify an automation failure into one of the 9 canonical error categories.
    """
    step_lower = (failed_step or "").lower()
    haystack_parts = [message or "", stack_trace or "", step_lower]
    if payload_snapshot is not None:
        try:
            haystack_parts.append(json.dumps(payload_snapshot, default=str))
        except (TypeError, ValueError):
            haystack_parts.append(str(payload_snapshot))
    haystack = " ".join(haystack_parts).lower()

    # Check send-step timeout before generic timeout matching
    if any(k in step_lower for k in ("send", "dispatch", "email")) and any(
        k in haystack for k in ("timeout", "timed out")
    ):
        return "send_timeout"

    for category, keywords in _CLASSIFICATION_RULES:
        if any(keyword in haystack for keyword in keywords):
            return category

    status_match = _classify_by_status_code(status_code, step_lower)
    if status_match is not None:
        return status_match

    return "temporary_network"


def resolve_category(
    raw_category: Optional[str],
    *,
    message: str,
    stack_trace: Optional[str],
    failed_step: str,
    status_code: Optional[int],
    payload_snapshot: Any,
) -> str:
    """Normalize explicit category or auto-classify when omitted/auto."""
    if raw_category is not None:
        normalized = raw_category.strip().lower()
        normalized = CATEGORY_ALIASES.get(normalized, normalized)
        if normalized not in AUTO_CLASSIFY_SENTINELS:
            if normalized not in ALLOWED_CATEGORIES:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Unsupported error category '{raw_category}'",
                )
            return normalized

    return classify_error(
        message=message,
        stack_trace=stack_trace,
        failed_step=failed_step,
        status_code=status_code,
        payload_snapshot=payload_snapshot,
    )


def require_guardrail_secret(
    x_error_secret: Optional[str] = Header(None, alias="X-Error-Secret"),
) -> None:
    """
    Validate X-Error-Secret when GUARDRAIL_SECRET is configured.
    If GUARDRAIL_SECRET is unset, internal webhook callers remain compatible.
    """
    expected = getattr(get_settings(), "GUARDRAIL_SECRET", None) or os.getenv("GUARDRAIL_SECRET")
    if not expected:
        return
    if not x_error_secret or not hmac.compare_digest(
        x_error_secret.encode("utf-8"),
        expected.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Error-Secret header",
        )


class ErrorWebhookPayload(BaseModel):
    workflow: str = Field(min_length=1, max_length=100)
    job_id: Optional[str] = None
    correlation_id: Optional[str] = Field(default=None, max_length=100)
    failed_step: str = Field(min_length=1, max_length=100)
    category: Optional[str] = None
    redacted_message: Optional[str] = None
    message: Optional[str] = None
    error_message: Optional[str] = None
    stack_trace: Optional[str] = None
    status_code: Optional[int] = Field(default=None, ge=100, le=599)
    retry_count: int = Field(default=0, ge=0)
    next_retry_at: Optional[datetime] = None
    owner: str = Field(default="automation", max_length=100)
    replay_eligible: bool = True
    payload_snapshot: Optional[Any] = None
    payload: Optional[Any] = None
    ai_suggestion: Optional[str] = None
    resolution_notes: Optional[str] = None

    @field_validator("workflow", "failed_step")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped

    @field_validator("owner", mode="before")
    @classmethod
    def _normalize_owner(cls, value: Any) -> str:
        if value is None:
            return "unassigned"
        stripped = str(value).strip()
        return stripped or "unassigned"

    @field_validator("next_retry_at", mode="before")
    @classmethod
    def _parse_next_retry_at(cls, value: Any) -> Optional[datetime]:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        if isinstance(value, str):
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        raise ValueError("next_retry_at must be an ISO-8601 datetime string")

    @model_validator(mode="after")
    def _ensure_message_or_trace(self) -> ErrorWebhookPayload:
        raw_msg = self.redacted_message or self.message or self.error_message or ""
        raw_trace = self.stack_trace or ""
        if not raw_msg.strip() and not raw_trace.strip():
            raise ValueError("At least one of redacted_message, message, error_message, or stack_trace is required")
        return self


def _parse_optional_uuid(raw_id: Optional[str]) -> Optional[UUID]:
    if not raw_id:
        return None
    try:
        return UUID(str(raw_id).strip())
    except (ValueError, TypeError):
        return None


def _build_stored_message(
    clean_message: str,
    clean_stack_trace: Optional[str],
    clean_payload: Any,
) -> str:
    sections = [clean_message] if clean_message else []
    if clean_stack_trace:
        sections.append(f"[stack_trace]\n{clean_stack_trace}")
    if clean_payload is not None:
        serialized = (
            clean_payload
            if isinstance(clean_payload, str)
            else json.dumps(clean_payload, default=str, sort_keys=True)
        )
        sections.append(f"[payload_snapshot]\n{serialized}")
    return "\n\n".join(sections)


def _persist_automation_error(
    *,
    job_id: Optional[str],
    workflow: str,
    failed_step: str,
    category: str,
    redacted_message: str,
    retry_count: int,
    next_retry_at: Optional[datetime],
    owner: str,
    replay_eligible: bool,
    ai_suggestion: Optional[str],
    resolution_notes: Optional[str],
) -> dict[str, Any]:
    """Persist a redacted error record in automation_errors using parameterised SQL."""
    parsed_job_uuid = _parse_optional_uuid(job_id)

    with transaction() as conn, conn.cursor(row_factory=dict_row) as cur:
        resolved_job_id: Optional[UUID] = None
        if parsed_job_uuid is not None:
            cur.execute(
                """
                SELECT id
                FROM automation_jobs
                WHERE id = %s
                """,
                (parsed_job_uuid,),
            )
            job_row = cur.fetchone()
            if job_row is not None:
                resolved_job_id = job_row["id"]

        cur.execute(
            """
            INSERT INTO automation_errors (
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
                status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'open')
            RETURNING id, category, replay_eligible, status, created_at
            """,
            (
                resolved_job_id,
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
            ),
        )
        return cur.fetchone()


@router.post(
    "/guardrails/error-webhook",
    dependencies=[Depends(require_guardrail_secret)],
)
def record_automation_error(request: Request, payload: ErrorWebhookPayload):
    """
    Ingest error occurrences from n8n and scraper workers.

    Redacts secrets from messages, stack traces, and payloads before DB write,
    classifies into the canonical category taxonomy, and disables replay for
    send timeouts and permanent provider rejections.
    """
    raw_message = (
        payload.redacted_message
        or payload.message
        or payload.error_message
        or ""
    ).strip()
    raw_payload = payload.payload_snapshot if payload.payload_snapshot is not None else payload.payload

    # Redact all untrusted input before classification/logging/DB write
    clean_message = redact_secrets(raw_message)
    clean_stack_trace = redact_secrets(payload.stack_trace.strip()) if payload.stack_trace else None
    clean_payload = redact_payload(raw_payload) if raw_payload is not None else None
    clean_ai_suggestion = redact_secrets(payload.ai_suggestion.strip()) if payload.ai_suggestion else None
    clean_resolution_notes = redact_secrets(payload.resolution_notes.strip()) if payload.resolution_notes else None

    resolved_category = resolve_category(
        payload.category,
        message=clean_message,
        stack_trace=clean_stack_trace,
        failed_step=payload.failed_step,
        status_code=payload.status_code,
        payload_snapshot=clean_payload,
    )

    replay_eligible = payload.replay_eligible
    if resolved_category in NON_REPLAYABLE_CATEGORIES:
        replay_eligible = False

    stored_message = _build_stored_message(
        clean_message=clean_message,
        clean_stack_trace=clean_stack_trace,
        clean_payload=clean_payload,
    )

    correlation_id = (
        payload.correlation_id
        or getattr(request.state, "correlation_id", None)
        or str(uuid4())
    )

    saved = _persist_automation_error(
        job_id=payload.job_id,
        workflow=payload.workflow,
        failed_step=payload.failed_step,
        category=resolved_category,
        redacted_message=stored_message,
        retry_count=payload.retry_count,
        next_retry_at=payload.next_retry_at,
        owner=payload.owner,
        replay_eligible=replay_eligible,
        ai_suggestion=clean_ai_suggestion,
        resolution_notes=clean_resolution_notes,
    )

    logger.info(
        "Recorded automation error id=%s workflow=%s step=%s category=%s replay_eligible=%s",
        saved["id"],
        payload.workflow,
        payload.failed_step,
        resolved_category,
        replay_eligible,
        extra={"correlation_id": correlation_id},
    )

    return {
        "status": "recorded",
        "error_id": str(saved["id"]),
        "category": saved["category"],
        "replay_eligible": saved["replay_eligible"],
        "redacted_message": stored_message,
        "redacted_stack_trace": clean_stack_trace,
        "redacted_payload": clean_payload,
    }
