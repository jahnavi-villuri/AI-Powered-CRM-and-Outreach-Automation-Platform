# BE-53 — n8n Global Error Trap

## Files in this change

- `automation/n8n/workflows/global_error_workflow.json` — n8n Error Trigger, redaction/classification Code node, BE-52 contract-mapping Set node, and HTTP POST to BE-52.
- `automation/n8n/workflows/global_error_test_workflow.json` — webhook-triggered test workflow that deliberately throws an error containing fake sensitive values.

## BE-52 request contract

The workflow posts the fields used by the repository's BE-52 `ErrorWebhookPayload` model:

`workflow`, `job_id`, `correlation_id`, `failed_step`, `category`, `redacted_message`, `retry_count`, `next_retry_at`, `owner`, `replay_eligible`, and `payload_snapshot`.

Endpoint path: `POST /api/v1/guardrails/error-webhook`.

The classifier recognizes all nine BE-52 categories: `temporary_network`, `rate_limit`, `invalid_input`, `expired_credential`, `credit_exhaustion`, `source_layout_changed`, `ai_output_invalid`, `send_timeout`, and `permanent_provider_rejection`. Unrecognized messages default to `temporary_network`. Classification is heuristic; inspect real incidents rather than treating it as definitive root-cause analysis. `replay_eligible` is false for `send_timeout` and `permanent_provider_rejection`.

## Setup

1. Confirm BE-52 is running and reachable from the n8n runtime.
2. Ensure `http://backend:8000` resolves from the n8n runtime. If the backend uses another host or port, update the HTTP Request node URL while keeping `/api/v1/guardrails/error-webhook` unchanged. `localhost` inside a container refers to that container, not your host.
3. Configure the referenced `Error Webhook Secret` HTTP Header Auth credential in n8n; keep the secret in n8n credentials rather than in the exported workflow.
4. Import `global_error_workflow.json` into n8n and save it.
5. Activate the imported Global Error Trap workflow.
6. Import `global_error_test_workflow.json`.
7. Open the test workflow's Settings and select the imported Global Error Trap workflow as its **Error Workflow**. Save.
8. Activate the test workflow. Error Trigger workflows are intended to handle failed automatic/production executions; a manual editor run is not a reliable acceptance test.
9. Send a POST request to the test workflow's production webhook URL, for example `https://YOUR-N8N-HOST/webhook/be53-error-test`. This deliberately fails the Code node and should invoke the configured Global Error Trap workflow.

## Expected verification

- A POST to the active test workflow's production webhook causes `Deliberate Failing Test Node` to fail.
- n8n invokes the configured Error Workflow.
- `Build Safe BE-52 Payload` creates the BE-52 request shape, redacting email addresses, secret-like object keys, bearer credentials, JWT-like strings, common cloud access-key patterns, and secret values in text.
- `Build Error Payload` maps the sanitized payload to the BE-52 request contract, and `Post to Error Center` receives a successful HTTP response from BE-52.
- Confirm the received `redacted_message` and `payload_snapshot` do not contain the test email, fake API key, or fake bearer token.

## Limitations and integration notes

- The actual backend hostname/port is environment-specific and must be configured before testing.
- n8n Error Trigger events may not include the failed node's prior input/run data. If it is absent, `payload_snapshot.redacted_input` explicitly records that it was unavailable; the workflow does not fabricate it.
- Error categorization is text-based and heuristic. It cannot reliably infer every business failure from a generic exception message.
- The workflow JSON is syntax-validated, but has not been imported into your n8n instance or executed against a live BE-52 service. Do not report the end-to-end acceptance test as passed until you complete the verification above.
- Confirm the deployed BE-52 endpoint accepts the listed payload fields and persists the redacted record. Workflow delivery alone does not prove database persistence.
