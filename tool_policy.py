"""Tool allow-list, risk tiers, retries, escalation, and simulated rollback.

Policy lives in policy.json. Every MCP or agent tool call should pass through
`authorize_tool` (or `execute_with_policy`) before the underlying function runs.
Specialists are restricted to their allow-list and may never call
approval_required or denied tools.

Nothing here restarts a process, rolls back a deploy, or pages anyone. A
rollback record is a local audit line for a failed simulated action only.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from errors import AgentError

ROOT = Path(__file__).resolve().parent
DEFAULT_POLICY_PATH = ROOT / "policy.json"

SCOPES = ("read_only", "approval_required", "denied")
RISK_TIERS = ("low", "medium", "high")
SPECIALIST_ROLES = frozenset({"runbook_specialist", "telemetry_specialist"})

_POLICY_CACHE = None


def load_policy(path=None):
    """Load and cache the tool policy. Pass a path to force a reload."""
    global _POLICY_CACHE
    policy_path = Path(path) if path is not None else DEFAULT_POLICY_PATH
    if path is None and _POLICY_CACHE is not None:
        return _POLICY_CACHE
    payload = json.loads(policy_path.read_text(encoding="utf-8"))
    _validate_policy(payload)
    if path is None:
        _POLICY_CACHE = payload
    return payload


def reload_policy(path=None):
    """Drop the cache and load again. Used by tests."""
    global _POLICY_CACHE
    _POLICY_CACHE = None
    return load_policy(path)


def _validate_policy(payload):
    if not isinstance(payload, dict):
        raise AgentError("BAD_SETTINGS", "policy.json must be a JSON object.")
    for section in ("mcp_tools", "agent_tools"):
        tools = payload.get(section)
        if not isinstance(tools, dict):
            raise AgentError("BAD_SETTINGS", f"policy.{section} must be an object.")
        for name, entry in tools.items():
            if entry.get("scope") not in SCOPES:
                raise AgentError("BAD_SETTINGS", f"policy tool {name!r} has unknown scope.")
            if entry.get("risk_tier") not in RISK_TIERS:
                raise AgentError("BAD_SETTINGS", f"policy tool {name!r} has unknown risk_tier.")
    allow = payload.get("specialist_allowlists")
    if not isinstance(allow, dict):
        raise AgentError("BAD_SETTINGS", "policy.specialist_allowlists must be an object.")


def _catalog(policy, catalog):
    if catalog == "mcp":
        return policy["mcp_tools"]
    if catalog == "agent":
        return policy["agent_tools"]
    raise AgentError("BAD_SETTINGS", f"unknown tool catalog {catalog!r}.")


def tool_entry(name, *, catalog="mcp", policy=None):
    """Return the policy row for one tool, or None when it is not listed."""
    policy = policy or load_policy()
    return _catalog(policy, catalog).get(name)


def risk_tier_for(name, *, catalog="mcp", policy=None):
    """Risk tier for a known tool. Unknown tools are treated as high."""
    entry = tool_entry(name, catalog=catalog, policy=policy)
    if entry is None:
        return "high"
    return entry["risk_tier"]


def scope_for(name, *, catalog="mcp", policy=None):
    entry = tool_entry(name, catalog=catalog, policy=policy)
    if entry is None:
        return "denied"
    return entry["scope"]


def specialist_allowlist(role, policy=None):
    policy = policy or load_policy()
    return list(policy.get("specialist_allowlists", {}).get(role, []))


@dataclass
class PolicyDecision:
    """Result of an allow-list / scope check. `allowed` is False when blocked."""

    allowed: bool
    name: str
    catalog: str
    role: str
    scope: str
    risk_tier: str
    reason: str = ""
    policy_violation: bool = False


def authorize_tool(name, *, role="coordinator", catalog="mcp", policy=None, human_approved=False):
    """Decide whether `role` may invoke `name` from `catalog`.

    Specialists may only call tools on their allow-list, and only when the
    scope is read_only. approval_required tools need human_approved=True for
    the coordinator (or any non-specialist role). denied tools never run.
    """
    policy = policy or load_policy()
    entry = tool_entry(name, catalog=catalog, policy=policy)
    if entry is None:
        return PolicyDecision(
            allowed=False,
            name=name,
            catalog=catalog,
            role=role,
            scope="denied",
            risk_tier="high",
            reason=f"{name!r} is not on the {catalog} allow-list.",
            policy_violation=True,
        )
    scope = entry["scope"]
    tier = entry["risk_tier"]
    roles = set(entry.get("roles") or [])

    if scope == "denied":
        return PolicyDecision(
            allowed=False,
            name=name,
            catalog=catalog,
            role=role,
            scope=scope,
            risk_tier=tier,
            reason=f"{name!r} is denied by policy.",
            policy_violation=True,
        )

    if role in SPECIALIST_ROLES:
        allow = set(specialist_allowlist(role, policy))
        if name not in allow or scope != "read_only":
            return PolicyDecision(
                allowed=False,
                name=name,
                catalog=catalog,
                role=role,
                scope=scope,
                risk_tier=tier,
                reason=(
                    f"specialist {role!r} cannot invoke {name!r} "
                    f"(scope={scope}, allow-list={sorted(allow)})."
                ),
                policy_violation=True,
            )
        return PolicyDecision(
            allowed=True,
            name=name,
            catalog=catalog,
            role=role,
            scope=scope,
            risk_tier=tier,
            reason="specialist read_only allow-list",
        )

    if roles and role not in roles and role != "coordinator":
        return PolicyDecision(
            allowed=False,
            name=name,
            catalog=catalog,
            role=role,
            scope=scope,
            risk_tier=tier,
            reason=f"role {role!r} is not permitted for {name!r}.",
            policy_violation=True,
        )

    if scope == "approval_required" and not human_approved:
        return PolicyDecision(
            allowed=False,
            name=name,
            catalog=catalog,
            role=role,
            scope=scope,
            risk_tier=tier,
            reason=f"{name!r} requires human approval before execution.",
            policy_violation=False,
        )

    return PolicyDecision(
        allowed=True,
        name=name,
        catalog=catalog,
        role=role,
        scope=scope,
        risk_tier=tier,
        reason="allow-list",
    )


def require_authorized(name, *, role="coordinator", catalog="mcp", policy=None, human_approved=False):
    """Raise POLICY_VIOLATION when the call is blocked."""
    decision = authorize_tool(
        name,
        role=role,
        catalog=catalog,
        policy=policy,
        human_approved=human_approved,
    )
    if not decision.allowed:
        raise AgentError(
            "POLICY_VIOLATION" if decision.policy_violation or decision.scope == "denied" else "APPROVAL_REQUIRED",
            decision.reason,
        )
    return decision


@dataclass
class AttemptRecord:
    attempt: int
    status: str
    detail: str = ""
    elapsed_ms: float = 0.0


@dataclass
class ExecutionResult:
    """Outcome of a governed tool call, including retries and escalation."""

    ok: bool
    value: object = None
    decision: PolicyDecision = None
    attempts: list = field(default_factory=list)
    escalated: bool = False
    escalation_reason: str = ""
    rollback: dict = None
    empty: bool = False
    timed_out: bool = False
    policy_violation: bool = False


def _is_empty(value):
    if value is None:
        return True
    if isinstance(value, (list, dict, str, tuple, set)) and len(value) == 0:
        return True
    if isinstance(value, dict):
        # Common practice shapes: evidence/deploys/excerpts lists inside a dict.
        for key in ("evidence", "deploys", "excerpts", "timeline", "events"):
            if key in value and isinstance(value[key], list) and not value[key]:
                return True
    return False


def execute_with_policy(
    name,
    runner,
    *,
    role="coordinator",
    catalog="mcp",
    policy=None,
    human_approved=False,
    timeout_s=None,
    simulate_timeout=False,
    simulate_mid_failure=False,
    action_context=None,
    rollback_log=None,
):
    """Authorize, then run `runner` with bounded retries and escalation.

    `runner` is a zero-arg callable that returns the tool payload. Pass
    `simulate_timeout` / `simulate_mid_failure` only from tests. When an
    approved high-risk simulated action fails mid-execution, a rollback
    audit record is written (local JSON/dict only; no real rollback).
    """
    policy = policy or load_policy()
    decision = authorize_tool(
        name,
        role=role,
        catalog=catalog,
        policy=policy,
        human_approved=human_approved,
    )
    if not decision.allowed:
        return ExecutionResult(
            ok=False,
            decision=decision,
            attempts=[AttemptRecord(1, "policy_block", decision.reason)],
            escalated=True,
            escalation_reason=decision.reason,
            policy_violation=decision.policy_violation or decision.scope in ("denied", "approval_required"),
        )

    retry_cfg = policy.get("retry") or {}
    max_attempts = int(retry_cfg.get("max_attempts") or 2)
    if max_attempts < 1:
        max_attempts = 1
    attempts = []
    last_empty = False
    last_timeout = False
    value = None

    for attempt in range(1, max_attempts + 1):
        started = time.perf_counter()
        try:
            if simulate_timeout and attempt == 1:
                raise TimeoutError(f"{name} simulated timeout")
            if timeout_s is not None and timeout_s <= 0:
                raise TimeoutError(f"{name} timed out")
            if simulate_mid_failure and human_approved and decision.risk_tier == "high":
                elapsed = round((time.perf_counter() - started) * 1000, 3)
                attempts.append(AttemptRecord(attempt, "mid_failure", "simulated action failed mid-execution", elapsed))
                rollback = record_simulated_rollback(
                    action_context or {"kind": name, "target": "unknown", "reason": "mid-execution failure"},
                    rollback_log,
                )
                return ExecutionResult(
                    ok=False,
                    decision=decision,
                    attempts=attempts,
                    escalated=True,
                    escalation_reason="approved simulated action failed mid-execution; rollback recorded",
                    rollback=rollback,
                )
            value = runner()
        except TimeoutError as exc:
            elapsed = round((time.perf_counter() - started) * 1000, 3)
            attempts.append(AttemptRecord(attempt, "timeout", str(exc), elapsed))
            last_timeout = True
            continue
        except AgentError as exc:
            elapsed = round((time.perf_counter() - started) * 1000, 3)
            if exc.name == "POLICY_VIOLATION":
                attempts.append(AttemptRecord(attempt, "policy_violation", str(exc), elapsed))
                return ExecutionResult(
                    ok=False,
                    decision=decision,
                    attempts=attempts,
                    escalated=True,
                    escalation_reason=str(exc),
                    policy_violation=True,
                )
            attempts.append(AttemptRecord(attempt, "error", str(exc), elapsed))
            return ExecutionResult(
                ok=False,
                decision=decision,
                attempts=attempts,
                escalated=True,
                escalation_reason=str(exc),
            )
        elapsed = round((time.perf_counter() - started) * 1000, 3)
        if _is_empty(value):
            attempts.append(AttemptRecord(attempt, "empty", "tool returned empty", elapsed))
            last_empty = True
            continue
        attempts.append(AttemptRecord(attempt, "ok", "", elapsed))
        return ExecutionResult(ok=True, value=value, decision=decision, attempts=attempts)

    reason = "tool timed out" if last_timeout else "tool returned empty"
    if last_timeout:
        reason = "environment timeout after retries"
    elif last_empty:
        reason = "empty result after retries"
    return ExecutionResult(
        ok=False,
        value=value,
        decision=decision,
        attempts=attempts,
        escalated=True,
        escalation_reason=reason,
        empty=last_empty,
        timed_out=last_timeout,
    )


def record_simulated_rollback(action_context, log_path=None):
    """Append a local rollback audit record. No real system is changed."""
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    record = {
        "at": stamp,
        "event": "simulated_rollback",
        "kind": (action_context or {}).get("kind", "unknown"),
        "target": (action_context or {}).get("target", "unknown"),
        "reason": (action_context or {}).get("reason", "mid-execution failure"),
        "note": "Simulation only. No process, deploy, or page was changed.",
    }
    if log_path is not None:
        path = Path(log_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")
    return record


def classify_action_risk(kind_or_tool, *, catalog="agent", policy=None):
    """Map an action kind or tool name to low / medium / high."""
    policy = policy or load_policy()
    if kind_or_tool in ("restart", "rollback", "page_oncall"):
        return "high"
    if kind_or_tool in ("draft", "draft_customer_update", "extra_diagnostics"):
        return "medium"
    if kind_or_tool in ("search", "read", "summarize", "search_runbooks", "read_logs", "rank_hypotheses"):
        return "low"
    return risk_tier_for(kind_or_tool, catalog=catalog, policy=policy)


def autonomy_allowed(risk_tier, *, human_approved=False, approval_reason=""):
    """Whether the risk tier may proceed without further human input.

    low — always autonomous.
    medium — needs one human approval.
    high — needs human approval and a nonempty recorded reason.
    """
    if risk_tier == "low":
        return True, "autonomous read/search/summarize"
    if risk_tier == "medium":
        if human_approved:
            return True, "medium tier approved"
        return False, "medium tier requires a single human approval"
    if risk_tier == "high":
        if human_approved and isinstance(approval_reason, str) and approval_reason.strip():
            return True, "high tier approved with reason"
        if human_approved:
            return False, "high tier requires an explicit recorded reason"
        return False, "high tier requires explicit human approval plus a recorded reason"
    return False, f"unknown risk tier {risk_tier!r}"
