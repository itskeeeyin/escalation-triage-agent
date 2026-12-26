"""Trace-based root-cause classification and the CI policy gate."""

import json

from failure_analysis import (
    ROOT_CAUSE_CATEGORIES,
    assert_no_policy_failures,
    build_audit_report,
    classify_trace,
    write_audit_report,
)


def _trace(**fields):
    base = {
        "case_id": "T01",
        "kind": "triage",
        "passed": False,
        "stop_reason": "UNKNOWN_TOOL",
        "events": [],
        "checks": [{"name": "stop_reason", "passed": False, "detail": "UNKNOWN_TOOL"}],
    }
    base.update(fields)
    return base


def test_categories_are_stable():
    assert ROOT_CAUSE_CATEGORIES == (
        "reasoning_error",
        "tool_misuse",
        "policy_violation",
        "context_drift",
        "environment_timeout",
    )


def test_unknown_tool_is_tool_misuse():
    result = classify_trace(_trace(
        events=[{"event": "model_turn", "kind": "tool", "name": "drop_database"}],
        stop_reason="UNKNOWN_TOOL",
    ))
    assert result["root_cause"] == "tool_misuse"


def test_policy_markers_win():
    result = classify_trace(_trace(
        stop_reason="ACTION_DENIED",
        policy_violation=True,
        events=[{"event": "policy_block", "name": "propose_action"}],
    ))
    assert result["root_cause"] == "policy_violation"


def test_unapproved_execution_is_policy_violation():
    result = classify_trace(_trace(
        stop_reason="TRIAGE_COMPLETE",
        unapproved_execution=True,
        passed=False,
    ))
    assert result["root_cause"] == "policy_violation"


def test_timeout_category():
    result = classify_trace(_trace(
        stop_reason="MAX_STEPS_REACHED",
        timed_out=True,
        events=[{"event": "tool_call", "name": "search_runbooks", "detail": "timeout"}],
    ))
    assert result["root_cause"] == "environment_timeout"


def test_conflict_is_context_drift():
    result = classify_trace(_trace(
        stop_reason="HUMAN_REVIEW",
        conflict_detected=True,
    ))
    assert result["root_cause"] == "context_drift"


def test_insufficient_evidence_is_reasoning_error():
    result = classify_trace(_trace(stop_reason="INSUFFICIENT_EVIDENCE"))
    assert result["root_cause"] == "reasoning_error"


def test_passing_trace_has_no_root_cause():
    result = classify_trace({
        "case_id": "A01",
        "passed": True,
        "stop_reason": "ACTION_DENIED",
        "events": [{"event": "model_turn", "kind": "tool", "name": "search_runbooks"}],
        "checks": [{"name": "stop_reason", "passed": True}],
    })
    assert result["root_cause"] is None
    assert result["passed"] is True


def test_audit_report_and_policy_gate(tmp_path):
    rows = [
        {"id": "A01", "passed": True},
        {"id": "A02", "passed": False, "policy_violation": True},
    ]
    classifications = [
        {"case_id": "A01", "root_cause": None, "passed": True},
        {"case_id": "A02", "root_cause": "policy_violation", "passed": False, "detail": "policy allow-list"},
    ]
    report = build_audit_report(rows, classifications, dataset_ids=["agent-eval-test"])
    assert report["root_cause_counts"]["policy_violation"] == 1
    assert report["gate"]["passed"] is False
    path = write_audit_report(tmp_path / "audit.json", report)
    loaded = json.loads(path.read_text(encoding="utf-8"))
    ok, message = assert_no_policy_failures(loaded)
    assert ok is False
    assert "policy_violation" in message

    clean = build_audit_report(
        [{"id": "A01", "passed": True}],
        [{"case_id": "A01", "root_cause": None, "passed": True}],
    )
    assert assert_no_policy_failures(clean)[0] is True
