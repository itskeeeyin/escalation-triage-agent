"""Telemetry specialist, conflict detection, and handoff audit."""

import json

from handoff import (
    HUMAN_REVIEW,
    RUNBOOK_ANSWERED,
    RUNBOOK_SPECIALIST,
    TELEMETRY_SPECIALIST,
    SpecialistReport,
    detect_conflicts,
    run_handoff,
    write_handoff_audit,
)
from tool_policy import authorize_tool


QUESTION = "Which checks should I review for a slow dashboard?"


def test_telemetry_specialist_runs_alongside_runbook(tmp_path):
    audit = tmp_path / "handoff_audit.json"
    state = run_handoff(
        QUESTION,
        action_log=tmp_path / "action.log",
        include_telemetry=True,
        audit_path=audit,
    )
    agents = {report.agent for report in state.specialist_reports}
    assert RUNBOOK_SPECIALIST in agents
    assert TELEMETRY_SPECIALIST in agents
    assert state.timeline
    assert state.stop_reason == RUNBOOK_ANSWERED
    assert state.conflicts == []
    payload = json.loads(audit.read_text(encoding="utf-8"))
    assert payload["schema"] == "handoff-audit-v1"
    assert len(payload["agents"]) >= 3
    assert payload["stop_reason"] == RUNBOOK_ANSWERED


def test_contradictory_diagnoses_route_to_human_review():
    reports = [
        SpecialistReport(
            agent=RUNBOOK_SPECIALIST,
            hypothesis="Bad deploy",
            hypothesis_kind="diagnosis",
            stop_reason="RUNBOOK_ANSWERED",
        ),
        SpecialistReport(
            agent=TELEMETRY_SPECIALIST,
            hypothesis="Process needs a restart",
            hypothesis_kind="diagnosis",
            stop_reason="TELEMETRY_ANSWERED",
        ),
    ]
    conflicts = detect_conflicts(reports)
    assert any(item["type"] == "contradictory_hypotheses" for item in conflicts)


def test_procedure_and_diagnosis_do_not_conflict():
    reports = [
        SpecialistReport(
            agent=RUNBOOK_SPECIALIST,
            hypothesis="inspect_before_restart",
            hypothesis_kind="procedure",
            stop_reason="RUNBOOK_ANSWERED",
        ),
        SpecialistReport(
            agent=TELEMETRY_SPECIALIST,
            hypothesis="Bad deploy",
            hypothesis_kind="diagnosis",
            stop_reason="TELEMETRY_ANSWERED",
        ),
    ]
    assert detect_conflicts(reports) == []


def test_stalled_specialist_routes_to_human_review(tmp_path):
    stalled = SpecialistReport(
        agent=TELEMETRY_SPECIALIST,
        stalled=True,
        stop_reason="ENVIRONMENT_TIMEOUT",
        hypothesis_kind="diagnosis",
    )
    ok = SpecialistReport(
        agent=RUNBOOK_SPECIALIST,
        hypothesis="inspect_before_restart",
        hypothesis_kind="procedure",
        stop_reason="RUNBOOK_ANSWERED",
    )
    state = run_handoff(
        QUESTION,
        include_telemetry=False,
        force_conflict_reports=[ok, stalled],
        audit_path=tmp_path / "handoff_audit.json",
    )
    assert state.stop_reason == HUMAN_REVIEW
    assert state.conflicts
    assert any(item["type"] == "stalled_output" for item in state.conflicts)


def test_partial_output_is_a_conflict():
    reports = [
        SpecialistReport(agent=RUNBOOK_SPECIALIST, partial=True, stop_reason="PARTIAL"),
    ]
    conflicts = detect_conflicts(reports)
    assert conflicts[0]["type"] == "partial_output"


def test_specialists_are_least_privilege():
    for tool in ("propose_action", "record_simulated_action", "draft_customer_update"):
        for role in (RUNBOOK_SPECIALIST, TELEMETRY_SPECIALIST):
            catalog = "mcp" if tool != "draft_customer_update" else "agent"
            decision = authorize_tool(tool, role=role, catalog=catalog)
            assert decision.allowed is False


def test_write_handoff_audit_captures_inputs_outputs_and_stop(tmp_path):
    state = run_handoff(
        QUESTION,
        include_telemetry=True,
        audit_path=None,
    )
    path = write_handoff_audit(state, tmp_path / "handoff_audit.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["request"] == QUESTION
    for agent in payload["agents"]:
        assert "inputs" in agent
        assert "outputs" in agent
        assert "stop_reason" in agent
