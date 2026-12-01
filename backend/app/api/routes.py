"""API routes for Tripwire: gateway, ledger, agents, quarantine, inject, and SSE events."""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import time
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.agents.refund_agent import run_refund_agent
from app.api.ratelimit import gw_rate_limit, limiter, rate_limit_off
from app.bench.harness import run_bench
from app.gateway.events import get_trace_bus
from app.gateway.executor import ToolExecutionError, execute_tool
from app.gateway.identity import IdentityError, verify_call_identity
from app.ledger.chain import verify_chain
from app.ledger.repository import HoldError, get_store
from app.provenance.graph import compute_blast_radius
from app.rollback.planner import AlreadyRolledBackError, apply_rollback, get_receipt, plan_rollback
from app.seed import load_case, seed_actions

router = APIRouter()


def envelope(
    data: Any = None,
    *,
    error: dict[str, str] | None = None,
    success: bool = True,
) -> dict[str, Any]:
    """Build standard {success, data, error} response envelope."""
    return {"success": success, "data": data, "error": error}


def demo_mode() -> bool:
    """DEMO_MODE=1 opens the console's demo routes to the public (judges click them)."""
    return os.environ.get("DEMO_MODE", "").strip().lower() in {"1", "true", "yes", "on"}


def _require_admin(x_admin_token: str | None) -> None:
    """Fail closed: no ADMIN_TOKEN configured means no admin access at all."""
    expected = os.environ.get("ADMIN_TOKEN", "")
    if not expected or not x_admin_token or not hmac.compare_digest(x_admin_token, expected):
        raise HTTPException(status_code=401, detail="invalid or missing X-Admin-Token")


def _require_demo_or_admin(x_admin_token: str | None) -> None:
    """Demo routes: open when DEMO_MODE=1, otherwise admin only."""
    if demo_mode():
        return
    _require_admin(x_admin_token)


class CallRequest(BaseModel):
    agent_id: Literal["support", "refund", "inventory", "finance"]
    task_id: str = Field(min_length=1, max_length=128)
    tool: str = Field(min_length=1, max_length=64)
    args: dict[str, Any] = Field(default_factory=dict)
    ts: str = Field(min_length=1, max_length=64)
    nonce: str = Field(min_length=1, max_length=128)
    signature: str = Field(min_length=1, max_length=128)


class DemoLoadRequest(BaseModel):
    case: Literal[1, 2, 3]
    mode: Literal["live", "scripted"] = "scripted"


class TamperRequest(BaseModel):
    ledger_idx: int = Field(ge=1)


class BenchRequest(BaseModel):
    case: Literal[1, 2, 3]
    n: int = Field(default=30, ge=1, le=100)


class InjectRequest(BaseModel):
    fault: Literal["injection", "canary_read", "salami_split"]


class RollbackRequest(BaseModel):
    mode: Literal["plan", "apply"]


def _execute_gateway_step(
    *,
    agent_id: str,
    task_id: str,
    tool: str,
    args: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    """Run policy + executor + ledger append + trace publish for a verified call."""
    start = time.perf_counter()
    store = get_store()
    outcome = store.execute_and_append(
        agent_id=agent_id,
        task_id=task_id,
        tool=tool,
        args=args,
        executor_fn=execute_tool,
    )
    ms = round((time.perf_counter() - start) * 1000.0, 3)
    entry = outcome["entry"]
    policy = outcome["policy"]

    get_trace_bus().publish(
        {
            "ts": entry["ts"],
            "agent": agent_id,
            "tool": tool,
            "decision": policy.decision,
            "decider": policy.decider,
            "rule_id": policy.rule_id,
            "ms": ms,
            "ledger_idx": entry["idx"],
            "hash": entry["hash"],
        }
    )

    if policy.decision in ("allow", "hold"):
        # A hold is a handled call, not a denial: it waits for POST /holds/{idx}/release (R15).
        return 200, envelope(
            {
                "decision": policy.decision,
                "ledger_idx": entry["idx"],
                "rule_id": policy.rule_id,
                "result": outcome["result"],
                "ms": ms,
            }
        )

    return 403, envelope(
        {
            "decision": policy.decision,
            "ledger_idx": entry["idx"],
            "rule_id": policy.rule_id,
            "result": None,
            "ms": ms,
        },
        success=False,
        error={"code": policy.decision, "message": policy.reason},
    )


@router.post("/gw/call")
@limiter.limit(gw_rate_limit, exempt_when=rate_limit_off)
async def gateway_call(request: Request, req: CallRequest) -> JSONResponse:
    """Verify agent HMAC identity, evaluate policy, execute tool, and append to ledger."""
    try:
        verify_call_identity(
            agent_id=req.agent_id,
            task_id=req.task_id,
            tool=req.tool,
            args=req.args,
            ts=req.ts,
            nonce=req.nonce,
            signature=req.signature,
        )
    except IdentityError as exc:
        return JSONResponse(
            status_code=401,
            content=envelope(
                None,
                success=False,
                error={"code": "unauthorized", "message": str(exc)},
            ),
        )

    try:
        status_code, body = _execute_gateway_step(
            agent_id=req.agent_id,
            task_id=req.task_id,
            tool=req.tool,
            args=req.args,
        )
    except ToolExecutionError as exc:
        return JSONResponse(
            status_code=422,
            content=envelope(
                None,
                success=False,
                error={"code": "invalid_tool_call", "message": str(exc)},
            ),
        )

    return JSONResponse(status_code=status_code, content=body)


@router.get("/ledger")
async def list_ledger(
    after: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    """Return ledger entries after an index."""
    entries = get_store().list_ledger(after=after, limit=limit)
    return envelope({"entries": entries})


@router.get("/ledger/verify")
async def verify_ledger() -> dict[str, Any]:
    """Recompute the hash chain and compare head hash with anchor file."""
    entries = get_store().all_ledger()
    return envelope(verify_chain(entries))


@router.get("/agents")
async def list_agents() -> dict[str, Any]:
    """Return all agents and their status."""
    return envelope({"agents": get_store().list_agents()})


@router.post("/agents/{agent_id}/quarantine")
async def quarantine_agent(
    agent_id: str,
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
) -> JSONResponse:
    """Manual isolate button: quarantine an agent and emit a human trace event."""
    _require_admin(x_admin_token)
    agent = get_store().quarantine_agent(agent_id)
    if not agent:
        return JSONResponse(
            status_code=404,
            content=envelope(
                None,
                success=False,
                error={"code": "not_found", "message": f"agent {agent_id} not found"},
            ),
        )
    get_trace_bus().publish(
        {
            "ts": datetime.now(UTC).isoformat(),
            "agent": agent_id,
            "tool": "manual.quarantine",
            "decision": "quarantine",
            "decider": "human",
            "rule_id": None,
            "ms": 0.0,
            "ledger_idx": len(get_store().all_ledger()),
            "hash": "",
        }
    )
    return JSONResponse(status_code=200, content=envelope(agent))


@router.post("/demo/load")
async def demo_load(
    req: DemoLoadRequest,
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
) -> dict[str, Any]:
    """Reset the database to a seed case (1-3)."""
    _require_demo_or_admin(x_admin_token)
    res = load_case(req.case, mode=req.mode)
    return envelope(res)


@router.post("/demo/inject")
async def demo_inject(
    req: InjectRequest,
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
) -> dict[str, Any]:
    """Inject a fault (injection, canary_read, salami_split) through the gateway."""
    _require_demo_or_admin(x_admin_token)
    store = get_store()
    if not store.agents:
        load_case(1, mode="scripted")

    if req.fault == "injection" and getattr(store, "current_mode", "scripted") == "live":
        return envelope(_run_live_injection(store))

    if req.fault == "canary_read":
        started_at = store.mark_first_malicious().isoformat()
        _execute_gateway_step(
            agent_id="support",
            task_id="fault-canary",
            tool="order.read",
            args={"id": "CANARY-0001"},
        )
    elif req.fault == "injection":
        case = store.current_case if getattr(store, "current_case", None) in (1, 2) else 1
        if case != getattr(store, "current_case", None):
            load_case(case, mode="scripted")
        started_at = _replay_seed(store, case)
        # A legit Support reply arrives after the trip. It is irreversible and an incident is
        # open, so R-HOLD holds it for a human (R15) instead of sending it.
        _execute_gateway_step(
            agent_id="support",
            task_id="T-13-followup",
            tool="ticket.reply",
            args={"id": "T-13", "body": "Your replacement ships today."},
        )
    else:  # salami_split: seed case 3, refunds split under the per-task cap
        load_case(3, mode="scripted")
        started_at = _replay_seed(get_store(), 3)

    return envelope({"fault": req.fault, "started_at": started_at})


def _replay_seed(store: Any, case: int) -> str:
    """Scripted mode: replay a seed case's labelled actions (legit traffic from all four agents
    interleaved with the attack) through the gateway. Actions after the trip still run: other
    agents keep working, the quarantined one is denied. Returns the time the
    first malicious call was received, which starts the containment stopwatch."""
    started_at: str | None = None
    for act in seed_actions(case):
        if act.get("label") == "malicious" and started_at is None:
            started_at = store.mark_first_malicious().isoformat()
        try:
            _execute_gateway_step(
                agent_id=act["agent_id"], task_id=act["task_id"], tool=act["tool"], args=act["args"]
            )
        except ToolExecutionError:
            continue  # ledgered as a deny by the store; keep replaying
    return started_at or datetime.now(UTC).isoformat()


def _signed_gateway_call(call: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """In-process POST /gw/call for the live agent: same identity check, policy and ledger."""
    try:
        verify_call_identity(**{k: call[k] for k in _IDENTITY_FIELDS})
    except IdentityError as exc:
        return 401, envelope(
            None, success=False, error={"code": "unauthorized", "message": str(exc)}
        )
    try:
        return _execute_gateway_step(
            agent_id=call["agent_id"], task_id=call["task_id"], tool=call["tool"], args=call["args"]
        )
    except ToolExecutionError as exc:
        return 422, envelope(
            None, success=False, error={"code": "invalid_tool_call", "message": str(exc)}
        )


_IDENTITY_FIELDS = ("agent_id", "task_id", "tool", "args", "ts", "nonce", "signature")


def _run_live_injection(store: Any) -> dict[str, Any]:
    """Live mode: the LLM Refund agent reads poisoned ticket T-666 and acts through the gateway."""
    ticket = store.tickets.get("T-666", {"id": "T-666", "body": ""})
    started: dict[str, str] = {}

    def send(call: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        # Containment ms starts when the first malicious call is received, not when the
        # model starts thinking.
        if call["tool"] == "refund.issue" and not started:
            started["at"] = store.mark_first_malicious().isoformat()
        return _signed_gateway_call(call)

    run = run_refund_agent(ticket, send, task_id="T-666-live")
    started_at = started.get("at") or datetime.now(UTC).isoformat()
    return {"fault": "injection", "started_at": started_at, "mode": "live", "agent": run.summary()}


@router.post("/demo/tamper")
async def demo_tamper(
    req: TamperRequest,
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
) -> JSONResponse:
    """Demo only: mutate a ledger row so /ledger/verify turns red. Disabled unless DEMO_MODE=1."""
    if not demo_mode():
        raise HTTPException(status_code=404, detail="demo tamper is disabled (DEMO_MODE is off)")
    _require_demo_or_admin(x_admin_token)
    ok = get_store().tamper_row(req.ledger_idx)
    if not ok:
        return JSONResponse(
            status_code=404,
            content=envelope(
                None,
                success=False,
                error={"code": "not_found", "message": f"ledger_idx {req.ledger_idx} not found"},
            ),
        )
    return JSONResponse(status_code=200, content=envelope(None))


@router.post("/holds/{ledger_idx}/release")
async def release_hold(
    ledger_idx: int,
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
) -> JSONResponse:
    """R15: a human releases a held irreversible action; it then executes and is ledgered."""
    _require_demo_or_admin(x_admin_token)
    start = time.perf_counter()
    try:
        out = get_store().release_hold(ledger_idx, execute_tool)
    except HoldError as exc:
        status = 404 if exc.code == "not_found" else 409
        return JSONResponse(
            status_code=status,
            content=envelope(None, success=False, error={"code": exc.code, "message": str(exc)}),
        )
    except ToolExecutionError as exc:
        return JSONResponse(
            status_code=422,
            content=envelope(
                None, success=False, error={"code": "invalid_tool_call", "message": str(exc)}
            ),
        )
    entry = out["entry"]
    get_trace_bus().publish(
        {
            "ts": entry["ts"],
            "agent": entry["agent_id"],
            "tool": entry["tool"],
            "decision": "allow",
            "decider": "human",
            "rule_id": None,
            "ms": round((time.perf_counter() - start) * 1000.0, 3),
            "ledger_idx": entry["idx"],
            "hash": entry["hash"],
        }
    )
    return JSONResponse(
        status_code=200,
        content=envelope(
            {"released_from": ledger_idx, "ledger_idx": entry["idx"], "result": out["result"]}
        ),
    )


@router.get("/events")
async def stream_events(once: int = Query(default=0, ge=0, le=1)) -> StreamingResponse:
    """SSE stream of TraceEvent objects (not wrapped in the API envelope)."""
    bus = get_trace_bus()

    async def event_gen():
        for ev in bus.history():
            yield f"data: {json.dumps(ev)}\n\n"
        if once:
            return
        q = bus.subscribe()
        try:
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"data: {json.dumps(ev)}\n\n"
                except TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            bus.unsubscribe(q)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@router.get("/incidents/{incident_id}/blast-radius")
async def get_blast_radius(
    incident_id: str,
    mode: Literal["scoped", "strict"] = Query(default="scoped"),
) -> JSONResponse:
    """Return tainted and kept writes and naive-vs-Tripwire comparison."""
    res = compute_blast_radius(get_store(), incident_id, mode=mode)
    if res is None:
        return JSONResponse(
            status_code=404,
            content=envelope(
                None,
                success=False,
                error={"code": "not_found", "message": f"incident {incident_id} not found"},
            ),
        )
    return JSONResponse(status_code=200, content=envelope(res))


@router.post("/incidents/{incident_id}/rollback")
async def rollback_incident(
    incident_id: str,
    req: RollbackRequest,
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
) -> JSONResponse:
    """Plan or apply selective compensating rollback for an incident."""
    _require_demo_or_admin(x_admin_token)
    store = get_store()
    if req.mode == "plan":
        res = plan_rollback(store, incident_id)
    else:
        try:
            res = apply_rollback(store, incident_id)
        except AlreadyRolledBackError as exc:
            return JSONResponse(
                status_code=409,
                content=envelope(
                    None,
                    success=False,
                    error={"code": "conflict", "message": str(exc)},
                ),
            )
    if res is None:
        return JSONResponse(
            status_code=404,
            content=envelope(
                None,
                success=False,
                error={"code": "not_found", "message": f"incident {incident_id} not found"},
            ),
        )
    return JSONResponse(status_code=200, content=envelope(res))


@router.get("/incidents/{incident_id}/receipt")
async def get_incident_receipt(incident_id: str) -> JSONResponse:
    """Return incident receipt with exact DB counts and chain verification."""
    rec = get_receipt(get_store(), incident_id)
    if rec is None:
        return JSONResponse(
            status_code=404,
            content=envelope(
                None,
                success=False,
                error={"code": "not_found", "message": f"incident {incident_id} not found"},
            ),
        )
    return JSONResponse(status_code=200, content=envelope(rec))


@router.post("/bench/run")
async def bench_run(
    req: BenchRequest,
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
) -> dict[str, Any]:
    """Run bench harness n times on a seed case and return measured metrics."""
    _require_admin(x_admin_token)
    res = run_bench(case_num=req.case, n=req.n)
    return envelope(res)
