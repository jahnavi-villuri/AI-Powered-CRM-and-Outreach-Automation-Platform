# Security Review & Audit — BE-58

## Executive Summary

The BE-58 review identified 10 application/configuration findings and 9 dependency advisories. The most significant project risks are predictable credential defaults, demo authentication that is not environment-gated, incomplete log redaction, and the absence of an observed incoming API rate limiter. No remediation was implemented during this audit.

The dependency advisory severity and CVSS values below are the official values in the linked GitHub Security Advisories. Project-specific applicability is assessed separately; an affected dependency does not, by itself, establish that a vulnerable code path is reachable in this application.

## Audit Objectives

- Review the requested authentication, configuration, logging, database, retry, CORS, and proxy code.
- Verify CORS and incoming API behavior through isolated local tests.
- Test redaction behavior with synthetic sensitive data.
- Record Git-history scanning and dependency-audit results without treating scanner output as proof of absence.
- Document evidence, impact, verification status, and actionable remediation without changing security behavior.

## Scope and Methodology

**Audit activity dates:** 2026-12-10 through 2026-12-11. The repository `HEAD` verified while refining this report was `d00ee2050b0670929a86b6b619accd132a38ee24`; this identifies the reviewed checkout at report update, not a separately recorded scanner commit identifier.

Static inspection covered:

- `backend/app/core/config.py`, `backend/app/core/security.py`, `backend/app/api/v1/auth.py`
- `backend/app/core/logging.py`, `backend/app/core/db.py`, `backend/app/core/retry.py`, `backend/app/main.py`
- `backend/app/api/v1/webhooks.py`, `backend/app/api/v1/callbacks.py`
- `backend/requirements.txt`, `docker-compose.yml`, `infra/caddy/Caddyfile`

Runtime checks were local and sequential, using synthetic data and FastAPI `TestClient`. No production endpoints, external providers, or databases were contacted. Dependency applicability was evaluated by comparing advisory conditions to repository usage; no dependency exploit tests were performed. The report records earlier Gitleaks and pip-audit results and distinguishes those results from current source review.

## Tools and Versions Used

| Tool or source | Version / result |
|---|---|
| Gitleaks | 8.30.1; original command: `gitleaks git . --redact=100 --log-opts="--all"`. Repeat scan during report refinement: `gitleaks git --no-banner --redact --verbose --log-opts='--all'`. |
| pip-audit | 2.10.1; original command: `python -m pip_audit -r backend/requirements.txt`. |
| Test environment | Local Windows 11, retained `%TEMP%\be58-cors-venv`; Python 3.12.2, FastAPI 0.119.1, Starlette 0.48.0. The exact environment used for the earlier log-redaction command was not recorded. |
| GitHub Advisory Database / OSV | Used to verify the listed dependency advisories, official severities, scores, and fixed versions |

The dependency versions identified in the retained test environment were `python-jose 3.5.0`, `pytest 8.4.2`, `starlette 0.48.0`, and `ecdsa 0.19.2`.

## Rate Limit Verification

The local sequential run issued 41 requests: one `GET /`, 20 `GET /api/v1/health`, and 20 `POST /api/v1/auth/login` requests using synthetic invalid credentials. Requests were not concurrent; the login credentials were synthetic and invalid. These local TestClient results do not establish production behavior.

| Observed status | Count |
|---|---:|
| HTTP 200 | 21 |
| HTTP 401 | 20 |
| HTTP 429 | 0 |

No `Retry-After` or rate-limit headers were observed. The tested root and health handlers use local settings/metadata, and the invalid-login path checks in-memory demo-user data; no database or provider calls were made. Source inspection found no limiter in the application middleware/router setup or Caddy API proxy configuration. The bounded request sample alone cannot prove that limits are absent.

## CORS Policy Review

Six isolated tests passed (6 PASS, 0 FAIL) under controlled local configuration. The recorded allowed origin was `http://localhost:5173`; the exact synthetic unauthorized/untrusted origin value was not retained. The source default list also includes `http://localhost:3000`, but the record does not establish that it was exercised in these tests.

| Check | Result |
|---|---|
| Allowed-origin request | HTTP 200 and expected allow-origin header |
| Unauthorized-origin request | HTTP 200 without allow-origin grant |
| Allowed-origin preflight | HTTP 200 with expected origin, method, and headers |
| Credentials for allowed origin | Credentials header present |
| Untrusted-origin request | No allow-origin grant; credentials header alone did not grant access |
| Unauthorized-origin preflight | HTTP 400 without allow-origin grant |

These results verify the tested local policy only. The production environment configuration was not inspected. Static findings about wildcard configuration and broad methods/headers are listed below.

## Git History and Secret Scanning

The original Gitleaks 8.30.1 scan used `gitleaks git . --redact=100 --log-opts="--all"` and covered 160 commits in locally available Git history, scanning approximately 1.44 MB in 641 ms with zero detected leaks. Separately, the report-refinement repeat scan used `gitleaks git --no-banner --redact --verbose --log-opts='--all'`; it scanned 160 commits and reported no leaks (approximately 1.44 MB in 612 ms). These results cover locally available history only; they do not prove that all credentials are secure or that no secrets exist. Separately, source review found hardcoded credential defaults; see BE58-F-01 through BE58-F-04.

## Log Redaction Verification

Seven synthetic-input checks were recorded: **2 PASS, 5 FAIL**.

| Synthetic data | Expected | Result |
|---|---|---|
| Email address | Masked | PASS |
| Bearer token | Replaced with a redaction marker | PASS |
| Password | Redacted | FAIL; remained visible |
| API key | Redacted | FAIL; remained visible |
| Database URL credential | Redacted | FAIL; remained visible |
| Standalone JWT | Redacted | FAIL; remained visible |
| Exception traceback | Sensitive values redacted | FAIL; values remained visible |

Tests used synthetic values only; no permanent test files were created.

## Dependency Vulnerability Audit

The prior pip-audit 2.10.1 result recorded **17 reported entries, 9 unique advisory IDs, and 4 affected packages**. The versions and individual advisory records below were checked against the GitHub Advisory Database. The original 17-entry count was not independently reproduced; pip-audit was unavailable in the retained environment when the versions were checked. Official advisory severity/CVSS is distinct from the project-specific risk assessment.

| ID · package version · advisory | Description; official severity and CVSS | Project-specific impact; remediation; verification |
|---|---|---|
| **BE58-D-01** · `python-jose 3.5.0` · [PYSEC-2026-4298 / GHSA-3qf3-8w2g-rqmx](https://github.com/advisories/GHSA-3qf3-8w2g-rqmx) · `backend/requirements.txt:18` | DER-encoded public keys may be accepted as HMAC secrets, enabling JWT forgery under the advisory's conditions. **Official: Critical; CVSS 3.1 9.1, CVSS 4.0 9.3.** | **Project risk: Low/conditional.** The application uses HS256 and explicitly restricts the decode algorithm (`backend/app/core/security.py:18,46`); the advisory's unrestrained-algorithm condition was not found. **No fixed version listed.** Keep strict algorithm selection; monitor upstream or replace the library if risk warrants. Static advisory/version review; exploit testing not performed. |
| **BE58-D-02** · `pytest 8.4.2` · [PYSEC-2026-1845 / GHSA-6w46-j5rx-g56g](https://github.com/advisories/GHSA-6w46-j5rx-g56g) · `backend/requirements.txt:27` | Unix temporary-directory handling can allow local denial of service or possible privilege gain. **Official: Moderate; CVSS 3.1 6.8.** | **Project risk: Low/conditional**, primarily for shared Unix test environments; this is not a direct remote API path. **Fixed: 9.0.3.** Update the test dependency range and test environments to a fixed version. Static advisory/version review; exploit testing not performed. |
| **BE58-D-03** · `starlette 0.48.0` · [PYSEC-2026-1942 / GHSA-7f5h-v6xp-fcq8](https://github.com/Kludex/starlette/security/advisories/GHSA-7f5h-v6xp-fcq8) · `backend/requirements.txt:7` (transitive via FastAPI) | Crafted Range headers can trigger quadratic processing in file responses and cause denial of service. **Official: High; CVSS 3.1 7.5.** | **Project risk: Low/conditional.** No `FileResponse` or `StaticFiles` use was found. **Fixed: 0.49.1.** Upgrade FastAPI/Starlette as a compatible pair. Static advisory/version review; feature applicability conditional. |
| **BE58-D-04** · `starlette 0.48.0` · [PYSEC-2026-161 / GHSA-86qp-5c8j-p5mr](https://github.com/Kludex/starlette/security/advisories/GHSA-86qp-5c8j-p5mr) · `backend/requirements.txt:7` (transitive via FastAPI) | An invalid Host header can poison `request.url.path` and bypass checks that rely on the reconstructed path. **Official: Moderate; CVSS 3.1 6.5.** | **Project risk: Low/conditional.** No security-sensitive `request.url.path` use was found. **Fixed: 1.0.1.** Upgrade the compatible framework pair and avoid URL-derived authorization checks. Static advisory/version review; usage conditional. |
| **BE58-D-05** · `starlette 0.48.0` · [PYSEC-2026-2281 / GHSA-wqp7-x3pw-xc5r](https://github.com/Kludex/starlette/security/advisories/GHSA-wqp7-x3pw-xc5r) · `backend/requirements.txt:7` (transitive via FastAPI) | On Windows, `StaticFiles` may resolve UNC paths and trigger SMB connections that expose service-account NTLM credentials. **Official: High; CVSS 3.1 7.5.** | **Project risk: Low/conditional.** No `StaticFiles` use was found, and the backend container is Linux. **Fixed: 1.1.0.** Upgrade compatibly; avoid Windows static serving of untrusted paths. Static advisory/version review; platform and feature applicability conditional. |
| **BE58-D-06** · `starlette 0.48.0` · [PYSEC-2026-2280 / GHSA-x746-7m8f-x49c](https://github.com/Kludex/starlette/security/advisories/GHSA-x746-7m8f-x49c) · `backend/requirements.txt:7` (transitive via FastAPI) | Unconstrained `HTTPEndpoint` registrations can dispatch non-standard methods to unintended endpoint attributes. **Official: Moderate; CVSS 3.1 5.3.** | **Project risk: Low/conditional.** No custom `HTTPEndpoint` use was found. **Fixed: 1.1.0.** Upgrade compatibly; explicitly constrain methods if using these endpoints. Static advisory/version review; usage conditional. |
| **BE58-D-07** · `starlette 0.48.0` · [PYSEC-2026-249 / GHSA-82w8-qh3p-5jfq](https://github.com/Kludex/starlette/security/advisories/GHSA-82w8-qh3p-5jfq) · `backend/requirements.txt:7` (transitive via FastAPI) | `request.form()` field/part-size limits are ignored for URL-encoded bodies, enabling resource-exhaustion denial of service. **Official: High; CVSS 3.1 7.5.** | **Project risk: Low/conditional.** No `request.form()` use was found. **Fixed: 1.3.1.** Upgrade compatibly; do not rely on the affected limits meanwhile. Static advisory/version review; feature applicability conditional. |
| **BE58-D-08** · `starlette 0.48.0` · [PYSEC-2026-248 / GHSA-jp82-jpqv-5vv3](https://github.com/Kludex/starlette/security/advisories/GHSA-jp82-jpqv-5vv3) · `backend/requirements.txt:7` (transitive via FastAPI) | A request target can poison `request.url.hostname` when security-sensitive code trusts the reconstructed URL. **Official: Low; CVSS 3.1 3.7.** | **Project risk: Low/conditional.** No such URL use was found; the advisory notes the malformed path generally does not reach a registered route. **Fixed: 1.3.0.** Upgrade compatibly and avoid URL-derived trust decisions. Static advisory/version review; usage conditional. |
| **BE58-D-09** · `ecdsa 0.19.2` · [PYSEC-2026-1325 / GHSA-wj6h-64fc-37mp](https://github.com/advisories/GHSA-wj6h-64fc-37mp) · transitive via `backend/requirements.txt:18` | A Minerva timing attack can expose keys during certain ECDSA signing, key-generation, and ECDH operations; verification is unaffected. **Official: High; CVSS 3.1 7.4.** | **Project risk: Low/conditional.** The application uses HS256 and no ECDSA private-key operations were found. **No upstream fix planned.** Avoid affected operations or replace the library if such operations are required. Static advisory/version review; exploit testing not performed. |

## Consolidated Security Findings

Severity for application/configuration findings is the project assessment. Dependency severity and CVSS are reported separately in the preceding table and are not project-specific ratings.

| ID · title · severity | Affected files and evidence | Potential impact · verification status · recommended remediation |
|---|---|---|
| **BE58-F-01 · Predictable JWT signing default · High** | `backend/app/core/config.py:18`; `backend/app/core/security.py:18,39,46`. A deterministic default is accepted and used for JWT signing and verification. | If production does not override it, an attacker who knows the default may forge tokens. **Conditional configuration risk (static evidence).** Require a cryptographically random secret at startup; reject missing, default, or weak values. |
| **BE58-F-02 · Hardcoded scraper and webhook secret defaults · High** | `backend/app/core/config.py:32-33`; `backend/app/api/v1/webhooks.py:74-82,106`; `backend/app/api/v1/callbacks.py:134-138`. These settings protect scraper requests and provider callback signatures. | If defaults are deployed, an attacker could submit forged scraper data or callbacks. **Conditional configuration risk (static evidence).** Require unique deployment secrets, reject defaults, and rotate any deployed defaults. |
| **BE58-F-03 · Demo login credentials lack environment restriction · High** | `backend/app/api/v1/auth.py:26-63`; `backend/app/core/config.py:14`. The login handler contains built-in demo accounts and a shared credential check; no environment gate is applied there. | If deployed, predefined accounts—including a privileged role—can be accessed through the shared demo login. **Static analysis; deployment impact conditional.** Remove demo authentication from production builds or explicitly gate it to development; use individually managed credentials. |
| **BE58-F-04 · Default database credentials and exposed local database port · Medium** | `backend/app/core/config.py:23-25`; `docker-compose.yml:79-91`. The local database service is profile-gated but publishes its port and defines fixed credentials. | If the profile is enabled and the port is reachable, known defaults could permit unauthorized database access. **Conditional configuration risk.** Require unique credentials and bind development database access to loopback or an isolated network. |
| **BE58-F-05 · Incomplete log redaction, including exception tracebacks · High** | `backend/app/core/logging.py:20-42`; `backend/app/main.py:141-146`; `backend/app/core/db.py:49-52`; `backend/app/core/retry.py:39-46,71-78`. Messages are partly masked, but formatted exception data and several error strings are logged without applying the masker. | Secrets and personal data may persist in centralized logs. **Runtime-confirmed (7 synthetic checks: 2 PASS, 5 FAIL) and static analysis.** Apply centralized redaction to messages and formatted exceptions; cover passwords, API keys, database URLs, standalone JWTs, and case-insensitive Bearer schemes. |
| **BE58-F-06 · Unvalidated client correlation IDs · Medium** | `backend/app/core/logging.py:61-66`; `backend/app/main.py:35-51`. A supplied correlation ID is accepted, placed in request state, and reflected in a response header without application-level format or length validation. | Attacker-controlled IDs can pollute logs, mislead trace correlation, or amplify log storage. **Static analysis.** Validate format and length; generate a UUID for invalid input. |
| **BE58-F-07 · Credentialed CORS can be broadened by configuration · High** | `backend/app/core/config.py:14,20,58-59`; `backend/app/main.py:159-165`. Origin configuration is split but not validated; credentials are enabled. | A wildcard origin configuration could grant credentialed cross-origin access too broadly. **Conditional configuration risk; 6 controlled local CORS tests passed.** Reject wildcard origins in production, validate explicit origins, and use environment-specific policy. Production configuration was not verified. |
| **BE58-F-08 · CORS methods and headers are broadly allowed · Low** | `backend/app/main.py:161-165`. All methods and headers are allowed for configured origins. | **Low-severity hardening recommendation, not an independently confirmed vulnerability.** Broad settings increase the browser-accessible surface for trusted origins. **Static analysis; controlled CORS runtime checks passed.** Restrict methods and headers to those required by the frontend. |
| **BE58-F-09 · No incoming API/login rate limiter observed · Medium** | `backend/app/main.py:157-181`; `infra/caddy/Caddyfile:11-12`; `backend/app/api/v1/auth.py:26-63`. No application limiter or Caddy rate-limit directive was found; login has no throttling logic. | Repeated API requests and login guessing are not visibly constrained in these configurations. **Runtime-confirmed bounded test plus static analysis:** 41 sequential requests, zero 429s or rate headers. This sample alone does not prove limits absent. Add application and edge limits, including login-specific throttling and `Retry-After`. |
| **BE58-F-10 · Backend port can bypass reverse proxy · Medium** | `docker-compose.yml:11-12`; `infra/caddy/Caddyfile:11-12`. The backend port is published separately from the Caddy proxy. | If reachable from outside the host, clients may bypass proxy policy or controls. **Conditional configuration risk; network exposure not verified.** Keep the backend on an internal network or loopback and enforce firewall rules. |

## Prioritized Remediation Plan

1. **Protect authentication and signing:** require a unique high-entropy JWT secret; remove or development-gate demo logins; ensure scraper and webhook secrets are unique and mandatory.
2. **Prevent sensitive data disclosure:** redact exception tracebacks and all identified sensitive formats before logging; validate and cap correlation IDs; add regression tests for each synthetic case.
3. **Constrain inbound access:** implement application and edge rate limits, especially on login; restrict direct backend port exposure; verify host firewall and deployment networking.
4. **Harden browser policy and configuration:** reject wildcard credentialed CORS in production; validate origins and narrow methods/headers; require explicit production settings.
5. **Resolve dependency advisories:** upgrade pytest to 9.0.3 or later; move FastAPI/Starlette together to a compatible release covering all six Starlette advisories; evaluate alternatives for python-jose and ecdsa because the cited advisories list no fix.
6. **Secure local database configuration:** replace fixed defaults and limit the optional local database's host exposure.

These are recommendations only; no remediation was applied in this review.

## Testing Results

| Activity | Recorded result |
|---|---|
| Gitleaks 8.30.1 | 160 commits; zero detections; approximately 1.44 MB scanned in 641 ms |
| pip-audit 2.10.1 | 17 reported entries; 9 unique advisory IDs; 4 affected packages |
| Log redaction | 7 synthetic tests; 2 PASS, 5 FAIL |
| CORS | 6 controlled local tests; 6 PASS, 0 FAIL |
| Rate limiting | 41 sequential local requests; 21 HTTP 200, 20 HTTP 401, 0 HTTP 429; no observed rate-limit or `Retry-After` headers |
| Full backend pytest suite (final run) | 275 collected; 271 passed, 4 skipped, 0 failed, 0 errors; 4 deprecation warnings; exit code 0; 2.59 seconds pytest-reported. Command: `python.exe -B -m pytest -p no:cacheprovider backend/tests`, with `PYTHONDONTWRITEBYTECODE=1`. |
| Dependency exploit tests | Not performed |

The four skips were database-dependent integration tests: one campaigns test skipped because `CAMPAIGN_TEST_DATABASE_URL` was unset, and three scraper-ingest tests took their normal “no database” skip path because `DATABASE_URL` was set to the deliberately malformed value `invalid-no-network`. The run removed database/provider credentials and proxy variables, enabled provider sandbox/mock settings, and did not use socket monkey-patching. The repository had no `.env` file; only `.env.example` was present.

Two earlier guarded attempts each collected 275 tests and reported 155 passed, 3 skipped, 2 failed, and 115 errors (exit code 1; pytest durations 34.19 and 38.21 seconds). Their custom socket guards blocked Windows asyncio’s local `socketpair` used by `TestClient`; the second, narrowed guard still blocked this loopback connection. Those failures/errors were caused by the guards and did not represent valid application-test results.

## Limitations

- Zero Gitleaks detections do not guarantee the absence of all secrets; hardcoded credential defaults were identified separately.
- Production environment variables, deployed CORS settings, firewall rules, and network exposure were not verified.
- Bounded sequential rate-limit tests alone cannot prove that rate limits are absent.
- The original pip-audit 17-entry count was not independently reproduced.
- The exact synthetic unauthorized/untrusted CORS origin value was not retained.
- Dependency exploit testing was not performed.
- Four database-dependent backend integration tests were skipped; behavior against a migrated live PostgreSQL test database was not verified.
- The final backend suite run used environment safeguards rather than a live database or provider credentials. It does not validate production integrations or deployment configuration.
- Runtime checks were local only; no production endpoint, database, or external provider was contacted.

## Acceptance Criteria Assessment

| Criterion | Assessment |
|---|---|
| Zero secrets found in Git history | **Partially met as a scanner result only:** Gitleaks found zero detections in the 160 locally available commits scanned. Hardcoded credential defaults were identified separately, so this is not unconditional assurance that no secrets exist. |
| Every finding has an assigned severity and remediation plan | **Met for documentation:** all 10 application findings and 9 dependency findings have severity and remediation guidance. This does not mean the findings have been fixed. |

## Conclusion

The audit produced a documented set of 19 findings. The full backend pytest suite completed with 271 passed and 4 database-dependent skips (275 collected, exit code 0); earlier custom socket-guard attempts interfered with Windows asyncio and `TestClient`, and were superseded by the final environment-guarded run. Several findings have high official or project-assessed severity, but applicability depends on deployment configuration or use of affected code paths. The review does not certify the deployment as secure: production settings and network exposure remain unverified, and no findings have been fixed.

## References

- [Gitleaks](https://github.com/gitleaks/gitleaks)
- [pip-audit](https://github.com/pypa/pip-audit)
- [PYSEC-2026-4298 — python-jose](https://github.com/advisories/GHSA-3qf3-8w2g-rqmx)
- [PYSEC-2026-1845 — pytest](https://github.com/advisories/GHSA-6w46-j5rx-g56g)
- [PYSEC-2026-1942 — Starlette Range header DoS](https://github.com/Kludex/starlette/security/advisories/GHSA-7f5h-v6xp-fcq8)
- [PYSEC-2026-161 — Starlette Host validation](https://github.com/Kludex/starlette/security/advisories/GHSA-86qp-5c8j-p5mr)
- [PYSEC-2026-2281 — Starlette Windows UNC path issue](https://github.com/Kludex/starlette/security/advisories/GHSA-wqp7-x3pw-xc5r)
- [PYSEC-2026-2280 — Starlette HTTPEndpoint dispatch](https://github.com/Kludex/starlette/security/advisories/GHSA-x746-7m8f-x49c)
- [PYSEC-2026-249 — Starlette form limits](https://github.com/Kludex/starlette/security/advisories/GHSA-82w8-qh3p-5jfq)
- [PYSEC-2026-248 — Starlette URL hostname poisoning](https://github.com/Kludex/starlette/security/advisories/GHSA-jp82-jpqv-5vv3)
- [PYSEC-2026-1325 — python-ecdsa Minerva timing attack](https://github.com/advisories/GHSA-wj6h-64fc-37mp)
