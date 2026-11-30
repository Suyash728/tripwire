# SECURITY.md: threat model for the Tripwire prototype

Tripwire is tamper-evident, not tamper-proof. All data is synthetic and payments are mocked.
The running demo keeps its store and ledger in memory (`backend/app/ledger/repository.py`);
`db/schema.sql` is the Postgres design and is not used at runtime yet.

| Threat | Where | Mitigation | Residual risk |
|---|---|---|---|
| Hostile text in a ticket hijacks an agent | Support/Refund agents (live mode) | The gateway is the defence: default-deny policies, spend caps and canaries, no LLM in containment (tested) | A hijack below every cap goes unnoticed; the receipt shows the cap values |
| Malformed amount slips past caps | `refund.issue` args | Non-integer, boolean or negative `amount_inr` is denied (`R-CALL`) before any cap check | None known |
| Forged or replayed agent call | `POST /gw/call` | HMAC-SHA256 per-agent secret; reject ts older than 30 s and reused nonces | Shared secrets: use per-agent keypairs in production |
| Call lost from the audit trail | Gateway | Every received call is ledgered, including denials, holds and calls whose tool execution fails; bench reports missing entries (0 measured) | None known |
| Edit of a past ledger row | Ledger | Hash chain; `/ledger/verify` names the first broken idx. In Postgres (`db/schema.sql`), UPDATE/DELETE triggers block edits | In-memory demo: anyone with process access can edit rows; verify still detects it |
| Whole-chain rewrite | Ledger | Head hash is also written to `ANCHOR_LOG_PATH` outside the store; verify compares both | The anchor file is only as safe as its host |
| Hash-chain fork under concurrent writes | Gateway | Appends serialised under one lock with app-assigned gapless `idx` (in-process lock in the demo; Postgres advisory lock in the schema design) | Single process only in the demo |
| Rollback of the wrong rows | Rollback engine | Plan first, one-click apply, replay-oracle test | Irreversible actions are marked `manual` |
| Irreversible action during an incident | `ticket.reply` | R15: held while any agent is quarantined; a human releases it; release refused if that agent is quarantined | Held items wait until someone releases them |
| Service-role key leak | Env, client bundle | Key stays server-side; the console uses no database key and no admin token; gitleaks in CI | Rotate after the event |
| Admin endpoints abused | `/bench/run`, manual quarantine | `X-Admin-Token`, constant-time compare, fails closed when `ADMIN_TOKEN` is unset | Prototype-grade auth |
| Demo endpoints abused | `/demo/*`, rollback, hold release | Public only when `DEMO_MODE=1` (otherwise admin); `/demo/tamper` returns 404 unless `DEMO_MODE=1`; CORS allowlist | With `DEMO_MODE=1` anyone can reset the shared demo state |
| Flooding the hot path | `POST /gw/call` | Per-client rate limit (`RATE_LIMIT_PER_MIN`, default 600; 429 envelope) | Per-IP only; in-memory counters |
| Cross-origin calls | API | Exact `ALLOWED_ORIGINS` allowlist, never `*`; localhost only when no allowlist is set | None known |
| Prompt injection into receipt phrasing | Optional LLM narrative | Receipt numbers come from the store; the LLM only phrases them | Phrasing can be wrong; numbers cannot |
| XSS from ticket text in the console | Next.js UI | React escaping; no `dangerouslySetInnerHTML`; CSP; `X-Frame-Options: DENY` | Third-party packages |

Reporting: open an issue in the repo.
