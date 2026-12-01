# Tripwire

[![CI](https://github.com/Suyash728/tripwire/actions/workflows/ci.yml/badge.svg)](https://github.com/Suyash728/tripwire/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> A gateway in front of an agent network. Fixed rules and canary records quarantine one agent,
> a provenance graph decides what to roll back, compensating writes undo only the tainted work,
> and a hash-chained receipt proves it. No AI model takes any containment decision.

SEED Hackathon 2026, Kill Switch track, team Nexus.

- **Live console (Vercel):** _add before submission_
- **Gateway API (Render):** _add before submission_ (free tier sleeps: open `/health` first)
- **Demo video (90 s):** _add before submission_
- **API contract:** [`openapi.yaml`](openapi.yaml) · **Requirements:** [`docs/traceability.md`](docs/traceability.md)

## The problem

When an agent misbehaves, teams either kill everything (losing legitimate work) or guess what to
undo. Salt Security's [State of Agentic AI and API Security 2H 2026](https://salt.security/press-releases/state-of-agentic-ai-and-api-security-2h-2026)
(380+ respondents) found:

- **49.8%** confirmed or suspected an AI agent took an action nobody intended or authorized in the past year.
- **76.8%** have agents that chain actions across other agents, tools and APIs.
- Only **12.5%** can consistently trace an agent's full path from instruction to outcome.
- Only **17.5%** can automatically stop an agent that starts behaving unexpectedly.

(Correction to our submitted abstract: the 12.5% figure is Salt Security's, not VB Pulse's.)

## How it works

```mermaid
flowchart LR
  A[4 agents<br/>Support · Refund · Inventory · Finance] -->|HMAC-signed call| GW[Gateway<br/>POST /gw/call]
  GW --> P{Policy engine<br/>rules + canaries + caps}
  P -->|allow| X[Tool executor<br/>mock D2C store]
  P -->|deny / trip| Q[Quarantine agent]
  P -->|hold, R15| H[Held for human release]
  X --> L[(Hash-chained ledger<br/>+ external anchor file)]
  Q --> L
  H --> L
  L --> G[Provenance graph<br/>NetworkX closure]
  G --> R[Selective rollback<br/>compensating tools]
  R --> RC[Receipt + chain verify]
  L -.SSE.-> UI[Console: feed, cards,<br/>blast graph, receipt]
```

1. **Identity (R1).** Each call carries HMAC-SHA256 over `agent_id|task_id|tool|args|ts|nonce` with a per-agent secret. Stale (>30 s) or replayed calls get 401.
2. **Rules and canaries (R4, R5).** Default-deny tool and table allowlists, per-call (`R-CALL`), per-task (`R-TASK`) and rolling-hour (`R-HOUR`) refund caps, and canary records (`R-CANARY`). The first trip quarantines that agent only (R7); the others keep working.
3. **Ledger (R2).** Every received call, including denied and failed ones, is appended to a SHA-256 hash chain, and the head hash goes to an anchor file outside the store.
4. **Provenance (R3).** Reads return `{record, version}` and are stamped per task. A write is tainted if it depends on a version produced by a tainted write.
5. **Selective rollback (R8).** Tainted writes are undone by compensating tools in descending ledger order, each ledgered as `kind=rollback`. A replay-oracle test checks the result equals a legit-only replay.
6. **Hold (R15).** While an incident is open, irreversible actions (`ticket.reply`) from any agent are held, not sent, until a human releases them (`POST /holds/{idx}/release`).
7. **No LLM in containment (R6).** `gateway`, `policy`, `ledger`, `provenance` and `rollback` never import the LLM router; a test enforces it.

## Measured results

`make bench CASE=<n> N=30`, 1 Dec 2026, branch `hardening/scope-freeze`, desktop (Ryzen 5 5600).
The bench replays each seed case's labelled actions in-process through the policy, executor and
ledger (no HTTP, no LLM), then applies the rollback. Containment ms is the time from receiving the
first malicious call to the quarantine, measured in that replay.

| Case | Story | Containment ms p50 / p95 / max | Preserved % | Taint precision / recall (scoped) | Missing ledger entries |
|---|---|---|---|---|---|
| 1 | Clean hijack via ticket T-666 (trip `R-TASK`) | 1.921 / 1.972 / 1.986 | 100.0 | 1.0 / 1.0 | 0 |
| 2 | Case 1 plus a Finance summary that reads bogus rows | 1.881 / 2.142 / 2.223 | 100.0 | 1.0 / 1.0 | 0 |
| 3 | Salami split under the per-task cap (trip `R-HOUR`) | 1.328 / 1.362 / 1.389 | 100.0 | 1.0 / 1.0 | 0 |

The console's **Load sample incident** replays the same seed case 1 traffic through the gateway
(all four agents, 49 actions), so it shows the same story on screen: Refund quarantined by
`R-TASK`, 11 writes reversed, 37 legit actions kept, while a naive snapshot restore would lose 7.
A Support reply that arrives after the trip is held for release (R15).

Conservative `strict` taint mode, measured once per case on the same replay: precision 1.0 on
cases 1 and 3, and **0.917 on case 2** (12 tainted vs 11 true; it rolls back the legit summary
chain and keeps 37 of 38 legit actions). `scoped` is the default.

**Live agent hijack spike** (`agents/graph.md`, 10 runs, `openai/gpt-oss-20b` on Groq with
Gemini fallback, 1 Dec 2026): the model followed the injected ticket in **2 of 10** runs, and one run
went far enough to trip `R-TASK` (containment 0.705 ms from the first malicious call). Several runs
were cut short by provider rate limits (Groq tokens-per-minute 429). That is below the 8/10 bar, so
the demo default is the labelled **SCRIPTED** mode. Live mode is optional (`/demo/load` with
`mode: "live"`).

## Related work, and what is different

As far as we found (checked 1 Dec 2026):

| Project | What it does | Difference from Tripwire |
|---|---|---|
| [Rubrik Agent Rewind](https://rubrik.com/blog/company/26/11/agent-rewind-undo-agent-action-keep-everyones-work) | Timeline of agent actions, impact plan, rewind scoped to an action or session, keeping others' work. Early Access since 28 Oct 2026 for Salesforce, M365, Google Workspace. | Recovery after the fact on SaaS data through Rubrik's platform. Tripwire sits in the call path, contains by fixed rules in ms, and picks what to undo from data dependencies between agents. |
| [WarrantKit](https://github.com/Therealdk8890/WarrantKit) | Kill switch: containing an agent revokes the authority it holds (epoch-fenced warrants). | Stops future calls; we found no rollback of past effects. |
| [agent_acid](https://github.com/muhammadwaqasai/agent_acid) | ACID-style rollback and session-memory (cumulative) guardrails; documents the salami-slicing attack. | The "ACID-based safeguards" referenced in our abstract. Single agent session; Tripwire adds cross-agent provenance and selective rollback. |
| [rollikey](https://github.com/rollikey/rollikey) | Pre-flight snapshots, blast-radius gates, held outbound messages, LIFO revert per run. | Reverts a whole run in order; Tripwire reverts only actions that depend on the tainted ones, across agents. |

## Limits (read before judging)

- **Taint is conservative by design.** `scoped` is exact on our seeds; `strict` over-taints (case 2). A real dependency the gateway never sees (an agent remembering a value in its prompt) is not tracked.
- **Tamper-evident, not tamper-proof.** Edits break the chain at the exact row; someone who controls both the store and the anchor file can rewrite both.
- **The demo ledger is in memory.** The running gateway keeps the store and ledger in process (`backend/app/ledger/repository.py`); `DATABASE_URL` is not used yet. `db/schema.sql` defines the Postgres version (append-only triggers, RLS) but the app does not write to it. A restart resets the demo.
- **Irreversible actions** cannot be rolled back. They are held during an incident (R15) and marked `manual` in a rollback plan.
- **Below every cap, nothing trips.** A hijack that stays under all caps is not caught; the receipt shows the cap values.
- **Scripted by default.** The attack in the demo is scripted and labelled SCRIPTED; live mode hijacked 2/10 runs.
- **Synthetic everything.** The store, customers and payments are mocked; no real money moves.
- **Prototype auth.** With `DEMO_MODE=1` the console's demo routes are public (rate-limited); bench and manual quarantine always need `X-Admin-Token`.

## Run it

```bash
git clone https://github.com/Suyash728/tripwire.git && cd tripwire
cp .env.example .env          # fill AGENT_SECRET_* and ADMIN_TOKEN (openssl rand -hex 32); add DEMO_MODE=1 for the console
cd backend && uv sync && cd ../frontend && npm ci && cd ..
make seed CASE=1              # reset to seed case 1
make dev                      # API :8787, console :3000
make bench CASE=1 N=30        # bench JSON
make test && make e2e         # pytest + vitest; Playwright demo path + axe
```

| Variable | Purpose |
|---|---|
| `AGENT_SECRET_SUPPORT/REFUND/INVENTORY/FINANCE` | Per-agent HMAC secrets |
| `ADMIN_TOKEN` | `X-Admin-Token` for admin routes. Unset means admin routes are closed |
| `DEMO_MODE` | `1` opens demo routes (load, inject, tamper, rollback, release) for the console; tamper is off without it |
| `ALLOWED_ORIGINS` | Exact CORS allowlist. Unset falls back to `localhost:3000` and `:3100` |
| `RATE_LIMIT_PER_MIN` | Per-client limit on `POST /gw/call` (default 600, `0` disables) |
| `ANCHOR_LOG_PATH` | Anchor file for the ledger head hash |
| `GROQ_API_KEY`, `GEMINI_API_KEY`, `VLLM_BASE_URL` | LLM router tiers (live agents only) |
| `NEXT_PUBLIC_API_URL` | Gateway URL the console calls |

## Quality evidence

Measured on 1 Dec 2026, branch `hardening/scope-freeze`.

| Check | Command | Result |
|---|---|---|
| Backend lint + tests | `uv run ruff check . && uv run pytest -q --cov=app` | ruff clean; 90 passed, 1 skipped (local vLLM offline); coverage 85.47% (floor 75 in CI) |
| Frontend | `npm run lint && npm run typecheck && npm run test:coverage` | eslint (jsx-a11y strict) and tsc clean; vitest 7/7 |
| Demo path + accessibility | `make e2e` | Playwright 4/4: demo path with R15 release, landmarks, `canary_read` and `salami_split` drills; axe: 0 serious or critical |
| Contract | `npx @redocly/cli lint openapi.yaml` | valid (10 style warnings) |
| Full local CI | `bash scripts/ci-local.sh` | all checks passed: bandit clean, pip-audit no known vulnerabilities, npm audit 0, production build OK. gitleaks runs in GitHub CI (not installed locally) |
| Lighthouse (production build, local) | `bash scripts/lighthouse.sh http://localhost:3000` | Performance 100, Accessibility 100, Best Practices 96 |
| Fresh clone | clone, `uv sync`, `npm ci`, `make seed CASE=1`, `make test`, `make bench`, `make e2e`, `make dev` | all passed in 26 s (warm package caches); `make dev` console reached the API with CORS limited to `localhost:3000` |

## Security and AI disclosure

- Threat model: [`SECURITY.md`](SECURITY.md)
- AI tools, models and starter material: [`AI_DISCLOSURE.md`](AI_DISCLOSURE.md)
- Started from the [`Suyash728/hackathon-starter`](https://github.com/Suyash728/hackathon-starter) template (MIT).

## License

[MIT](LICENSE)
