# Tripwire

[![CI](https://github.com/Suyash728/tripwire/actions/workflows/ci.yml/badge.svg)](https://github.com/Suyash728/tripwire/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> **Runtime security gateway, immutable execution ledger, and containment plane for autonomous AI agents.**

Autonomous agents increasingly chain tools, MCP servers, and internal APIs across east-west traffic that perimeter WAFs cannot see. According to [Salt Security's 2H 2026 State of Agentic AI and API Security report](https://salt.security/api-security-trends), **49.8%** of surveyed organizations confirmed or suspected an unauthorized AI agent action in the past year, only **12.5%** can consistently trace an agent's full execution path, and just **17.5%** can automatically stop a misbehaving agent in production.

Tripwire applies transactional, ACID-inspired safeguards (inspired by [Agentic Transaction / `agent_acid`](https://arxiv.org/abs/2608.13900)) at the agent-to-tool boundary so every agent call is authenticated, policy-checked, logged to an append-only ledger, and containable at machine speed.

---

## Live Demo & Artifacts

- **Frontend (Vercel):** `[ADD_VERCEL_URL]`
- **Gateway API (Render):** `[ADD_RENDER_URL]`
- **Demo Video (90s):** `[ADD_VIDEO_URL]`
- **OpenAPI Contract:** [`openapi.yaml`](openapi.yaml)

---

## What Is Built (Repository Overview)

<!-- VERIFY: Confirm which of the items below are fully wired in backend/ and frontend/ vs in-progress, and delete anything not implemented. -->

| Layer                   | Repository Path                                                              | What It Contains                                                                                             |
| ----------------------- | ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| **API Contract**        | [`openapi.yaml`](openapi.yaml)                                               | Frozen OpenAPI gateway specification (`make mock` via Prism on `:4010`)                                      |
| **Database & Ledger**   | [`db/`](db/), [`supabase/`](supabase/)                                       | Postgres schema with RLS and immutable ledger protections                                                    |
| **Agent Specs & Rules** | [`agents/`](agents/), [`AGENTS.md`](AGENTS.md)                               | Agent policies, allowed model tiers, and runtime guard rules                                                 |
| **Gateway Backend**     | [`backend/`](backend/)                                                       | FastAPI gateway, agent execution, policy/canary checks, SSE trace stream                                     |
| **Operator Console**    | [`frontend/`](frontend/)                                                     | Next.js UI for live agent trace inspection, quarantine, and demo runs                                        |
| **Seed & Evaluation**   | [`seed/`](seed/), [`Makefile`](Makefile)                                     | Seeded scenarios and automation targets (`dev`, `mock`, `test`, `e2e`, `bench`, `lint`, `typecheck`, `seed`) |
| **Deployment & CI**     | [`render.yaml`](render.yaml), [`.github/`](.github/), [`scripts/`](scripts/) | Render deployment config, GitHub Actions CI, and local verification scripts                                  |

### Core Capabilities Implemented

<!-- VERIFY: Keep only the capabilities actually working in your latest commit on main. -->

- **Per-agent identity & gateway enforcement:** Authenticated tool calls routed through a single gateway contract (`openapi.yaml`).
- **Append-only execution ledger:** Database-level immutability blocking `UPDATE` and `DELETE` on recorded agent actions (`db/`).
- **Runtime detection & containment:** Policy rules, canary checks, automatic agent quarantine, and real-time SSE trace streaming.
- **Provenance, blast-radius & rollback:** `[CONFIRM IF IMPLEMENTED — remove this bullet if running Tripwire-lite without provenance/rollback]`
- **Seeded evaluation & fault benchmarks:** Reproducible seed cases (`seed/`) and benchmark harness (`make bench`).

---

## Architecture

<!-- VERIFY: Update node names/ports if your backend/frontend/local-model wiring differs. -->

```mermaid
flowchart LR
  U[Operator / Demo UI<br/>Next.js on Vercel] -->|HTTPS + SSE Trace| GW[Tripwire Gateway<br/>FastAPI on Render]
  GW -->|Identity + Policy + Canary Check| POL[Policy & Quarantine Engine]
  POL -->|Append-Only Write| DB[(Supabase Postgres<br/>RLS + Immutable Ledger)]
  GW -->|Model Router| LLM[Groq / Gemini / Local vLLM]
  GW -->|Scoped Tool Execution| TOOLS[Downstream Tools & Seed Sandbox]
```

---

## Quickstart

### Prerequisites

- Python 3.12 + `uv`
- Node.js 20+ + `npm`
- PostgreSQL / Supabase project
- _(Optional for local inference)_ vLLM serving a single local model

### Setup

```bash
git clone https://github.com/Suyash728/tripwire.git
cd tripwire
cp .env.example .env
# Fill secrets in .env (see Environment Variables below)
```

### Common Commands

<!-- VERIFY: Confirm exact Makefile targets present in your Makefile -->

```bash
make dev        # Start local backend and frontend
make mock       # Run Prism OpenAPI mock server on :4010
make seed       # Load seed scenarios
make test       # Run backend and frontend unit tests
make e2e        # Run end-to-end Playwright + accessibility checks
make bench      # Run evaluation benchmark suite
make lint       # Run linters and format checks
make typecheck  # Run static type checks
```

---

## Environment Variables

Copy [`.env.example`](.env.example) to `.env` and populate values locally (never commit `.env`):

<!-- VERIFY: Match this exact list against your .env.example -->

| Variable                       | Purpose                                                                    |
| ------------------------------ | -------------------------------------------------------------------------- |
| `AGENT_SECRET_*`               | Shared signing/auth secrets for registered agents                          |
| `ADMIN_TOKEN`                  | Admin token for privileged/demo control endpoints                          |
| `DATABASE_URL` / Supabase keys | PostgreSQL / Supabase connection and auth                                  |
| `GROQ_API_KEY`                 | Primary hosted inference provider key                                      |
| `GEMINI_API_KEY`               | Secondary hosted inference provider key                                    |
| `NEXT_PUBLIC_GATEWAY_URL`      | Public URL of the Tripwire FastAPI gateway                                 |
| `ALLOWED_ORIGINS`              | Explicit CORS allowlist for the frontend origin                            |
| `RATE_LIMIT_PER_MIN`           | API rate limit (`0` only for local benchmarking; enabled in deployed demo) |

---

## Measured Quality & Benchmark Evidence

> Populate this table strictly from actual command outputs on the submission commit.

| Check                      | Command                                        | Measured Result                             |
| -------------------------- | ---------------------------------------------- | ------------------------------------------- |
| Backend tests & coverage   | `make test` / `scripts/ci-local.sh`            | `[PASTE TEST COUNT & COVERAGE %]`           |
| Frontend tests & E2E + axe | `make e2e`                                     | `[PASTE PASS/FAIL & VIOLATION COUNT]`       |
| Benchmark suite            | `make bench`                                   | `[PASTE MEASURED LATENCY & DETECTION RATE]` |
| Security & secret scans    | `bandit`, `pip-audit`, `npm audit`, `gitleaks` | `[PASTE CLEAN / FINDINGS]`                  |
| Lighthouse (prod build)    | `bash scripts/lighthouse.sh`                   | `[PASTE PERF / A11Y / BEST PRACTICES]`      |

---

## Known Limitations

<!-- VERIFY: List real constraints (e.g., scripted vs live agents, gated demo endpoints, single local model limit). -->

- `[FILL: e.g., Which demo agent(s) run live vs deterministic/scripted, and why]`
- `[FILL: e.g., Demo tamper endpoint is gated behind ADMIN_TOKEN / demo mode]`
- `[FILL: e.g., Provenance/rollback scope if running Tripwire-lite, or any unimplemented edge cases]`

---

## Security & AI Disclosure

- Security threat model and controls: [`SECURITY.md`](SECURITY.md)
- AI tooling, models, and starter attribution: [`AI_DISCLOSURE.md`](AI_DISCLOSURE.md)
- Started from [`Suyash728/hackathon-starter`](https://github.com/Suyash728/hackathon-starter) (MIT).

## License

[MIT](LICENSE)

````

---

### Before committing this `README.md`, please verify & paste:

1. **What is actually implemented across the 17 commits?** Paste the output of:
   ```bash
   git log --oneline -n 20 && cat Makefile && cat .env.example
````

2. **Is provenance/blast-radius/rollback implemented**, or did you ship **Tripwire-lite** (identity + ledger + rules + canary + quarantine)?
3. **Do you have measured outputs** from `make test`, `make bench`, and live Render/Vercel URLs yet? Once you paste those, I will strip all `<!-- VERIFY -->` / `[FILL]` blocks so every single line reflects only what is built and measured.
