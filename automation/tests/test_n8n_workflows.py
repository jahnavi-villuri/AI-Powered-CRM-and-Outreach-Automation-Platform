"""
BE-51 static checks for the n8n operational workflows.

These tests read the exported JSON only (no n8n instance needed) and guard the
acceptance criteria: no hardcoded secrets, n8n never makes business decisions,
and a replay can never produce a second email.
"""

import json
import re
from pathlib import Path

import pytest

WORKFLOW_DIR = Path(__file__).resolve().parents[1] / "n8n" / "workflows"
ERROR_WORKFLOW_FILE = "global_error_workflow.json"
OPERATIONAL = [
    "enrichment_workflow.json",
    "verification_workflow.json",
    "dispatch_workflow.json",
    "callbacks_workflow.json",
]
ALL_FILES = OPERATIONAL + [ERROR_WORKFLOW_FILE]
BANNED_DECISION_NODES = {
    "n8n-nodes-base.code",
    "n8n-nodes-base.function",
    "n8n-nodes-base.functionItem",
    "n8n-nodes-base.executeCommand",
    "n8n-nodes-base.emailSend",
    "n8n-nodes-base.sendGrid",
    "n8n-nodes-base.switch",
}
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9]{16,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]{12,}"),
    re.compile(r"(?i)(api[_-]?key|secret|password|passwd|token)\s*[:=]\s*[\"']?[A-Za-z0-9_\-]{8,}"),
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
]


def load(name):
    return json.loads((WORKFLOW_DIR / name).read_text(encoding="utf-8"))


def walk_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from walk_strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from walk_strings(v)


def triggers(wf):
    return [
        n for n in wf["nodes"]
        if n["type"].lower().endswith("trigger") or n["type"] == "n8n-nodes-base.webhook"
    ]


@pytest.mark.parametrize("name", ALL_FILES)
def test_file_is_valid_workflow_json(name):
    wf = load(name)
    assert wf["name"] and wf["nodes"] and wf["connections"]
    names = [n["name"] for n in wf["nodes"]]
    assert len(names) == len(set(names)), "node names must be unique"
    for src, outputs in wf["connections"].items():
        assert src in names
        for branch in outputs["main"]:
            for target in branch:
                assert target["node"] in names


@pytest.mark.parametrize("name", ALL_FILES)
def test_no_hardcoded_secrets(name):
    wf = load(name)
    for text in walk_strings(wf):
        for pattern in SECRET_PATTERNS:
            assert not pattern.search(text), f"possible secret in {name}: {text[:60]}"
    for node in wf["nodes"]:
        # credentials may only be referenced by id + name, never embedded
        for cred in node.get("credentials", {}).values():
            assert set(cred) == {"id", "name"}
        for header in node["parameters"].get("headerParameters", {}).get("parameters", []):
            if header["name"].lower() in {"authorization", "x-api-key"}:
                assert header["value"].startswith("="), "auth header must be an expression"


@pytest.mark.parametrize("name", OPERATIONAL)
def test_operational_workflow_links_to_global_error_workflow(name):
    error_id = load(ERROR_WORKFLOW_FILE)["id"]
    assert load(name)["settings"]["errorWorkflow"] == error_id


@pytest.mark.parametrize("name", OPERATIONAL)
def test_n8n_makes_no_business_decisions(name):
    wf = load(name)
    for node in wf["nodes"]:
        assert node["type"] not in BANNED_DECISION_NODES
        if node["type"] == "n8n-nodes-base.if":
            for cond in node["parameters"]["conditions"]["conditions"]:
                # an IF may only look at the HTTP status of the backend answer
                assert cond["leftValue"] == "={{ $json.statusCode }}"


@pytest.mark.parametrize("name", OPERATIONAL)
def test_http_nodes_only_call_fastapi(name):
    for node in load(name)["nodes"]:
        if node["type"] == "n8n-nodes-base.httpRequest":
            assert node["parameters"]["url"].startswith("=http://backend:8000/api/v1/") or \
                node["parameters"]["url"].startswith("http://backend:8000/api/v1/")


@pytest.mark.parametrize("name", ["enrichment_workflow.json", "dispatch_workflow.json"])
def test_enrichment_and_dispatch_only_start_from_dashboard_webhook(name):
    wf = load(name)
    found = triggers(wf)
    assert len(found) == 1
    assert found[0]["type"] == "n8n-nodes-base.webhook"
    assert found[0]["parameters"]["httpMethod"] == "POST"
    types = {n["type"] for n in wf["nodes"]}
    assert not types & {"n8n-nodes-base.scheduleTrigger", "n8n-nodes-base.cron",
                        "n8n-nodes-base.manualTrigger", "n8n-nodes-base.splitInBatches"}


def test_dispatch_never_retries_and_never_creates_its_own_idempotency_key():
    wf = load("dispatch_workflow.json")
    text = json.dumps(wf)
    for node in wf["nodes"]:
        assert not node.get("retryOnFail", False)
        assert not node.get("alwaysOutputData", False)
        assert node.get("onError", "stopWorkflow") == "stopWorkflow"
    assert "$json.body.idempotency_key" in text
    for forbidden in ("$now", "$randomUUID", "Date.now", "Math.random", "uuid", "$execution.id"):
        assert forbidden not in text


def test_callbacks_relay_raw_body_and_signature_headers_unchanged():
    wf = load("callbacks_workflow.json")
    hook = next(n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.webhook")
    relay = next(n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.httpRequest")
    assert hook["parameters"]["options"]["rawBody"] is True
    assert relay["parameters"]["contentType"] == "binaryData"
    header_names = {h["name"] for h in relay["parameters"]["headerParameters"]["parameters"]}
    assert {"X-Provider-Signature", "X-Provider-Timestamp"} <= header_names


def test_global_error_workflow_payload_matches_error_webhook_contract():
    wf = load(ERROR_WORKFLOW_FILE)
    assert wf["id"]
    setter = next(n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.set")
    fields = {a["name"] for a in setter["parameters"]["assignments"]["assignments"]}
    required = {"workflow", "job_id", "correlation_id", "failed_step", "category", "redacted_message"}
    assert required <= fields
