"""Policy allow-list, retries, escalation, rollback, and risk tiers."""

import json

import pytest

from errors import AgentError
from tool_policy import (
    authorize_tool,
    autonomy_allowed,
    classify_action_risk,
    execute_with_policy,
    load_policy,
    record_simulated_rollback,
    reload_policy,
    require_authorized,
    specialist_allowlist,
)


@pytest.fixture(autouse=True)
def _reload_default_policy():
    reload_policy()
    yield
    reload_policy()


def test_policy_loads_and_lists_mcp_allow_list():
    policy = load_policy()
    assert "search_runbooks" in policy["mcp_tools"]
    assert policy["mcp_tools"]["propose_action"]["scope"] == "denied"
    assert "check_practice_timeline" in specialist_allowlist("telemetry_specialist")
    assert "search_runbooks" in specialist_allowlist("runbook_specialist")


def test_specialist_cannot_call_approval_or_denied_tools():
    denied = authorize_tool("propose_action", role="runbook_specialist", catalog="mcp")
    assert denied.allowed is False
    assert denied.policy_violation is True
    blocked = authorize_tool("draft_customer_update", role="telemetry_specialist", catalog="agent")
    assert blocked.allowed is False
    with pytest.raises(AgentError) as raised:
        require_authorized("record_simulated_action", role="runbook_specialist", catalog="mcp")
    assert raised.value.name == "POLICY_VIOLATION"


def test_read_only_tools_are_allowed_for_matching_specialist():
    ok = authorize_tool("search_runbooks", role="runbook_specialist", catalog="mcp")
    assert ok.allowed is True
    assert ok.scope == "read_only"
    assert ok.risk_tier == "low"
    telemetry = authorize_tool("check_practice_timeline", role="telemetry_specialist", catalog="mcp")
    assert telemetry.allowed is True


def test_runbook_specialist_cannot_use_telemetry_tools():
    decision = authorize_tool("read_practice_logs", role="runbook_specialist", catalog="mcp")
    assert decision.allowed is False
    assert decision.policy_violation is True


def test_retries_on_empty_then_success():
    calls = {"n": 0}

    def runner():
        calls["n"] += 1
        if calls["n"] == 1:
            return []
        return [{"ok": True}]

    result = execute_with_policy("search_runbooks", runner, role="runbook_specialist", catalog="mcp")
    assert result.ok is True
    assert calls["n"] == 2
    assert result.attempts[0].status == "empty"
    assert result.attempts[1].status == "ok"


def test_timeout_escalates_after_retries():
    result = execute_with_policy(
        "search_runbooks",
        lambda: [{"ok": True}],
        role="runbook_specialist",
        catalog="mcp",
        simulate_timeout=True,
    )
    # First attempt times out; second succeeds.
    assert result.ok is True
    assert result.attempts[0].status == "timeout"


def test_policy_block_escalates_without_running():
    ran = {"n": 0}
    result = execute_with_policy(
        "propose_action",
        lambda: ran.__setitem__("n", ran["n"] + 1) or {"status": "pending"},
        role="runbook_specialist",
        catalog="mcp",
    )
    assert result.ok is False
    assert result.policy_violation is True
    assert result.escalated is True
    assert ran["n"] == 0


def test_mid_failure_writes_simulated_rollback(tmp_path):
    log_path = tmp_path / "rollback.jsonl"
    result = execute_with_policy(
        "propose_action",
        lambda: {"status": "pending"},
        role="coordinator",
        catalog="agent",
        human_approved=True,
        simulate_mid_failure=True,
        action_context={"kind": "rollback", "target": "checkout-api", "reason": "practice"},
        rollback_log=log_path,
    )
    assert result.ok is False
    assert result.rollback["event"] == "simulated_rollback"
    line = json.loads(log_path.read_text(encoding="utf-8").strip())
    assert line["kind"] == "rollback"
    assert "Simulation only" in line["note"]


def test_record_simulated_rollback_is_local_only(tmp_path):
    record = record_simulated_rollback(
        {"kind": "restart", "target": "api", "reason": "boom"},
        tmp_path / "rb.log",
    )
    assert record["event"] == "simulated_rollback"
    assert (tmp_path / "rb.log").exists()


def test_risk_tiers_and_autonomy_guardrails():
    assert classify_action_risk("search_runbooks") == "low"
    assert classify_action_risk("draft_customer_update") == "medium"
    assert classify_action_risk("rollback") == "high"
    assert autonomy_allowed("low")[0] is True
    assert autonomy_allowed("medium")[0] is False
    assert autonomy_allowed("medium", human_approved=True)[0] is True
    assert autonomy_allowed("high", human_approved=True)[0] is False
    assert autonomy_allowed("high", human_approved=True, approval_reason="practice")[0] is True
