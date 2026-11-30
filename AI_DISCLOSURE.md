# AI_DISCLOSURE.md

## Written by the team without AI
- The SEED abstract, hand-written by the team as the event requires.
- Product decisions: the problem choice, scope (MUST/WON'T), demo story and the go/no-go calls during hardening (live agent, R15, admin model, ledger honesty) were made by the team.

## AI tools used while building
| Tool | Used for | Who |
|---|---|---|
| Claude (chat) | Planning, rubric analysis, contract files (`AGENTS.md`, `openapi.yaml`, `agents/graph.md`, schema, CI) prepared before the build window | Suyash |
| Antigravity and opencode | Code generation for slices 1-4 and the console, driven by the slice prompts in `docs/slice-prompts.md` | Suyash |
| Claude Code (Claude Opus 5.5) | Hardening pass: security fixes, test repair, live Refund agent, R15 hold, bench runs, README/SECURITY rewrite, source checks | Suyash |

Every AI-written change was reviewed by the team and gated by the test suite, lint and CI.

## Starter material
- Template repo `Suyash728/hackathon-starter` (router, health check, CI scaffold, trace panel). A general starter, not a pre-built solution.
- The design and contract files above were prepared before the build window and are in the first commit. No application code existed before the window opened.

## AI inside the product
- **Demo agents.** Support, Inventory and Finance run scripted. The Refund agent has a live mode (`backend/app/agents/refund_agent.py`) where an LLM decides its tool calls through the gateway; the default demo mode is scripted and the UI labels it SCRIPTED. Live hijack spike: 2 of 10 runs (see README).
- **Models** (router `backend/app/services/llm.py`): Groq `openai/gpt-oss-20b`, fallback Gemini `gemini-3.5-flash-lite`, then local vLLM `nvidia/Qwen3-14B-NVFP4`.
- **No AI model takes any containment, quarantine, hold or rollback decision.** Those use fixed rules, canaries and a graph traversal, and a test fails the build if the containment path imports the LLM router.

## Data
- All data is synthetic. Payments and the store database are mocked.
