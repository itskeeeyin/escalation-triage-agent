"""Demo-sized handoff between a triage coordinator and read-only specialists.

The coordinator owns the request. A runbook question is delegated to the
runbook specialist. A telemetry/timeline check is delegated to an isolated
telemetry specialist. Both specialists may call only their read_only MCP
allow-list tools. Contradictory hypotheses or stalled/partial specialist
output route to human-in-the-loop review instead of a silent guess.

A simulated write is proposed by the coordinator and is recorded only when a
human answers y or yes. Specialists cannot approve, send, or log an action.

Stop reasons:
  RUNBOOK_ANSWERED     the runbook specialist returned at least one cited line
  NO_RUNBOOK_MATCH     the runbook specialist found no supported citation
  APPROVAL_REQUIRED    a proposal is pending and this run did not ask
  TRIAGE_COMPLETE      the human said yes; one simulated line was logged
  ACTION_DENIED        the human did not say yes; nothing was simulated
  MAX_HANDOFFS         another delegation would pass the handoff budget
  NEEDS_CLARIFICATION  the request was neither a question nor a proposal
  HUMAN_REVIEW         specialists conflicted or stalled; do not guess
"""

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from agent import human_said_yes
from errors import AgentError
from mcp_server import invoke_tool
from sample_data import SAMPLE_ID
from tool_policy import autonomy_allowed, classify_action_risk, specialist_allowlist
from tools import propose_action, rank_hypotheses, record_simulated_action

RUNBOOK_ANSWERED = "RUNBOOK_ANSWERED"
NO_RUNBOOK_MATCH = "NO_RUNBOOK_MATCH"
APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
TRIAGE_COMPLETE = "TRIAGE_COMPLETE"
ACTION_DENIED = "ACTION_DENIED"
MAX_HANDOFFS = "MAX_HANDOFFS"
NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
HUMAN_REVIEW = "HUMAN_REVIEW"

# Two specialists × (out + back). Existing tests that pass max_handoffs=1 still stop early.
MAX_HANDOFF_STEPS = 4
RUNBOOK_SPECIALIST = "runbook_specialist"
TELEMETRY_SPECIALIST = "telemetry_specialist"
SPECIALIST = RUNBOOK_SPECIALIST  # backward-compatible alias for older tests
COORDINATOR = "triage_coordinator"

# Keywords that map a cited runbook file to a soft procedure label (not a diagnosis).
_RUNBOOK_PROCEDURE = {
    "redis_memory": "restart_requires_approval",
    "rollback_bad_deploy": "rollback_requires_approval",
    "customer_outage": "page_requires_approval",
    "db_connection_pool": "restart_requires_approval",
    "slow_dashboard": "inspect_before_restart",
}


@dataclass
class SpecialistReport:
    """One specialist's isolated output for the coordinator."""

    agent: str
    tools_used: list = field(default_factory=list)
    inputs: dict = field(default_factory=dict)
    outputs: dict = field(default_factory=dict)
    hypothesis: str = ""
    hypothesis_kind: str = ""  # "procedure" | "diagnosis" | ""
    stop_reason: str = ""
    stalled: bool = False
    partial: bool = False


@dataclass
class HandoffState:
    """Plain record of one demo. `approved` from a model is never stored."""

    request: str
    escalation_id: str
    handoffs: list = field(default_factory=list)
    runbook_hits: list = field(default_factory=list)
    excerpts: list = field(default_factory=list)
    timeline: list = field(default_factory=list)
    specialist_reports: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    pending_approval: dict = None
    stop_reason: str = ""
    simulated: bool = False
    log_line: str = ""
    risk_tier: str = ""
    audit_path: str = ""

    def as_dict(self):
        return {
            "request": self.request,
            "escalation_id": self.escalation_id,
            "handoffs": list(self.handoffs),
            "runbook_hits": self.runbook_hits,
            "excerpts": self.excerpts,
            "timeline": self.timeline,
            "specialist_reports": [report.__dict__ for report in self.specialist_reports],
            "conflicts": list(self.conflicts),
            "pending_approval": self.pending_approval,
            "stop_reason": self.stop_reason,
            "simulated": self.simulated,
            "log_line": self.log_line,
            "risk_tier": self.risk_tier,
            "audit_path": self.audit_path,
        }


def _looks_like_question(request):
    text = request.strip().lower()
    if "?" in request:
        return True
    return text.startswith(("what ", "how ", "which ", "where ", "when ", "who ", "why "))


def _budget_ok(state, max_handoffs):
    if len(state.handoffs) >= max_handoffs:
        state.stop_reason = MAX_HANDOFFS
        return False
    return True


def _record_hop(state, *, from_agent, to_agent, reason, **extra):
    hop = {"from": from_agent, "to": to_agent, "reason": reason}
    hop.update(extra)
    state.handoffs.append(hop)


def _runbook_hypothesis(excerpts):
    """Soft procedure label from the first citation path, if any."""
    for row in excerpts or []:
        citation = (row.get("citation") or "").lower()
        for key, label in _RUNBOOK_PROCEDURE.items():
            if key in citation:
                return label, "procedure"
        if citation:
            return Path(citation).stem or "runbook_match", "procedure"
    return "", ""


def _telemetry_hypothesis(timeline):
    """Diagnosis label from timeline observations via the same keyword ranker."""
    evidence = []
    for index, event in enumerate(timeline or []):
        observation = event.get("observation") or ""
        if not observation.strip():
            continue
        evidence.append({
            "id": event.get("id") or f"tl-{index}",
            "source": event.get("source") or event.get("kind") or "timeline",
            "observation": observation,
        })
    if not evidence:
        return "", "diagnosis"
    ranked = rank_hypotheses(evidence)
    top = (ranked.get("hypotheses") or [None])[0]
    if not top or not top.get("supporting_evidence_ids"):
        return "", "diagnosis"
    return top.get("title") or "", "diagnosis"


def _delegate_runbook(state, max_handoffs):
    """One coordinator step that hands the question to the runbook specialist."""
    if not _budget_ok(state, max_handoffs):
        return None
    allow = specialist_allowlist(RUNBOOK_SPECIALIST)
    report = SpecialistReport(
        agent=RUNBOOK_SPECIALIST,
        inputs={"question": state.request, "allow_list": allow},
    )
    _record_hop(state, from_agent=COORDINATOR, to_agent=RUNBOOK_SPECIALIST, reason="runbook question")

    tools_used = []
    try:
        hits = invoke_tool("search_runbooks", {"question": state.request}, role=RUNBOOK_SPECIALIST)
        tools_used.append("search_runbooks")
        excerpts = invoke_tool(
            "cited_runbook_answer",
            {"question": state.request},
            role=RUNBOOK_SPECIALIST,
        )
        tools_used.append("cited_runbook_answer")
    except AgentError as exc:
        report.tools_used = tools_used or ["search_runbooks"]
        report.stalled = exc.name in {"POLICY_VIOLATION", "ENVIRONMENT_TIMEOUT"}
        report.partial = bool(tools_used) and len(tools_used) < 2
        report.stop_reason = exc.name
        report.outputs = {"error": str(exc)}
        state.specialist_reports.append(report)
        _record_hop(
            state,
            from_agent=RUNBOOK_SPECIALIST,
            to_agent=COORDINATOR,
            reason="specialist stopped",
            error=exc.name,
        )
        if len(state.handoffs) > max_handoffs:
            state.stop_reason = MAX_HANDOFFS
            return None
        return report

    report.tools_used = tools_used
    if hits is None:
        hits = []
    if excerpts is None:
        excerpts = []
    state.runbook_hits = hits
    state.excerpts = excerpts
    hypothesis, kind = _runbook_hypothesis(excerpts)
    report.hypothesis = hypothesis
    report.hypothesis_kind = kind
    report.outputs = {"hit_count": len(hits), "excerpt_count": len(excerpts), "excerpts": excerpts}
    report.partial = False
    report.stalled = False
    report.stop_reason = "RUNBOOK_ANSWERED" if excerpts else "NO_RUNBOOK_MATCH"
    state.specialist_reports.append(report)
    _record_hop(
        state,
        from_agent=RUNBOOK_SPECIALIST,
        to_agent=COORDINATOR,
        reason="cited lookup finished",
        excerpt_count=len(excerpts),
    )
    if len(state.handoffs) > max_handoffs:
        state.stop_reason = MAX_HANDOFFS
        return None
    return report


def _delegate_telemetry(state, max_handoffs):
    """Isolated telemetry/timeline specialist. Read-only MCP tools only."""
    if not _budget_ok(state, max_handoffs):
        return None
    allow = specialist_allowlist(TELEMETRY_SPECIALIST)
    report = SpecialistReport(
        agent=TELEMETRY_SPECIALIST,
        inputs={"escalation_id": state.escalation_id, "allow_list": allow},
    )
    _record_hop(
        state,
        from_agent=COORDINATOR,
        to_agent=TELEMETRY_SPECIALIST,
        reason="telemetry timeline check",
    )

    tools_used = []
    try:
        payload = invoke_tool(
            "check_practice_timeline",
            {"escalation_id": state.escalation_id},
            role=TELEMETRY_SPECIALIST,
        )
        tools_used.append("check_practice_timeline")
        logs = invoke_tool(
            "read_practice_logs",
            {"escalation_id": state.escalation_id},
            role=TELEMETRY_SPECIALIST,
        )
        tools_used.append("read_practice_logs")
    except AgentError as exc:
        report.tools_used = tools_used or ["check_practice_timeline"]
        report.stalled = exc.name in {"POLICY_VIOLATION", "ENVIRONMENT_TIMEOUT"}
        report.partial = bool(tools_used) and len(tools_used) < 2
        report.stop_reason = exc.name
        report.outputs = {"error": str(exc)}
        state.specialist_reports.append(report)
        _record_hop(
            state,
            from_agent=TELEMETRY_SPECIALIST,
            to_agent=COORDINATOR,
            reason="specialist stopped",
            error=exc.name,
        )
        if len(state.handoffs) > max_handoffs:
            state.stop_reason = MAX_HANDOFFS
            return None
        return report

    report.tools_used = tools_used
    timeline = list((payload or {}).get("timeline") or [])
    state.timeline = timeline
    hypothesis, kind = _telemetry_hypothesis(timeline)
    report.hypothesis = hypothesis
    report.hypothesis_kind = kind
    report.outputs = {
        "timeline_count": len(timeline),
        "log_count": len((logs or {}).get("evidence") or []),
        "timeline": timeline,
    }
    report.partial = False
    report.stalled = False
    report.stop_reason = "TELEMETRY_ANSWERED" if timeline else "TELEMETRY_EMPTY"
    state.specialist_reports.append(report)
    _record_hop(
        state,
        from_agent=TELEMETRY_SPECIALIST,
        to_agent=COORDINATOR,
        reason="timeline check finished",
        timeline_count=len(timeline),
    )
    if len(state.handoffs) > max_handoffs:
        state.stop_reason = MAX_HANDOFFS
        return None
    return report


def detect_conflicts(reports):
    """Find contradictory diagnosis hypotheses or stalled/partial specialist output.

    Procedure labels from the runbook specialist do not conflict with diagnosis
    labels from telemetry. Two different nonempty diagnosis titles do conflict.
    """
    conflicts = []
    for report in reports or []:
        if report.stalled:
            conflicts.append({
                "type": "stalled_output",
                "agent": report.agent,
                "detail": f"{report.agent} stalled ({report.stop_reason})",
            })
        if report.partial:
            conflicts.append({
                "type": "partial_output",
                "agent": report.agent,
                "detail": f"{report.agent} returned partial output",
            })
    diagnoses = [
        report for report in (reports or [])
        if report.hypothesis_kind == "diagnosis" and report.hypothesis
    ]
    if len(diagnoses) >= 2:
        titles = {report.hypothesis for report in diagnoses}
        if len(titles) > 1:
            conflicts.append({
                "type": "contradictory_hypotheses",
                "agent": ",".join(report.agent for report in diagnoses),
                "detail": "diagnoses disagree: " + "; ".join(
                    f"{report.agent}={report.hypothesis}" for report in diagnoses
                ),
                "hypotheses": sorted(titles),
            })
    seen = set()
    unique = []
    for item in conflicts:
        key = (item.get("type"), item.get("detail"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def write_handoff_audit(state, path):
    """Write structured handoff_audit.json for one multi-agent run."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    agents = []
    for report in state.specialist_reports:
        agents.append({
            "agent": report.agent,
            "inputs": report.inputs,
            "outputs": {
                key: value for key, value in report.outputs.items()
                if key not in ("excerpts", "timeline")
            },
            "hypothesis": report.hypothesis,
            "hypothesis_kind": report.hypothesis_kind,
            "tools_used": report.tools_used,
            "stop_reason": report.stop_reason,
            "stalled": report.stalled,
            "partial": report.partial,
        })
    agents.append({
        "agent": COORDINATOR,
        "inputs": {"request": state.request, "escalation_id": state.escalation_id},
        "outputs": {
            "pending_approval": state.pending_approval,
            "excerpt_count": len(state.excerpts),
            "timeline_count": len(state.timeline),
            "conflict_count": len(state.conflicts),
        },
        "stop_reason": state.stop_reason,
        "tools_used": [],
        "stalled": False,
        "partial": False,
    })
    payload = {
        "schema": "handoff-audit-v1",
        "request": state.request,
        "escalation_id": state.escalation_id,
        "stop_reason": state.stop_reason,
        "risk_tier": state.risk_tier,
        "conflicts": list(state.conflicts),
        "handoffs": list(state.handoffs),
        "agents": agents,
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    state.audit_path = str(path)
    return path


def _settle(state, proposal, ask, action_log):
    risk = classify_action_risk(proposal.get("kind", "propose_action"))
    state.risk_tier = risk
    allowed, reason = autonomy_allowed(
        risk,
        human_approved=False,
        approval_reason=proposal.get("reason", ""),
    )
    del allowed  # high/medium always need the human gate below
    pending = propose_action(
        proposal["kind"],
        proposal["target"],
        proposal["reason"],
        approved=proposal.get("approved"),
    )
    pending = dict(pending)
    pending["risk_tier"] = risk
    pending["autonomy_note"] = reason
    state.pending_approval = pending
    if ask is None:
        state.stop_reason = APPROVAL_REQUIRED
        return state
    answer = ask("Approve this action? (y/n) ")
    if not human_said_yes(answer):
        state.pending_approval = None
        state.simulated = False
        state.stop_reason = ACTION_DENIED
        return state
    # High-risk simulated write: require the recorded reason already on the proposal.
    ok, note = autonomy_allowed(
        risk,
        human_approved=True,
        approval_reason=pending.get("reason", ""),
    )
    if not ok:
        state.pending_approval = pending
        state.stop_reason = HUMAN_REVIEW
        state.conflicts.append({"type": "missing_approval_reason", "detail": note})
        return state
    state.log_line = record_simulated_action(
        pending,
        state.escalation_id,
        action_log,
        True,
    )
    state.pending_approval = None
    state.simulated = True
    state.stop_reason = TRIAGE_COMPLETE
    return state


def run_handoff(
    request,
    *,
    action=None,
    ask=None,
    action_log=None,
    escalation_id=SAMPLE_ID,
    max_handoffs=MAX_HANDOFF_STEPS,
    include_telemetry=True,
    audit_path=None,
    force_conflict_reports=None,
):
    """Run the coordinator. `ask` is called only for a simulated write.

    `action` is an optional dict with kind, target, and reason. A model-supplied
    approved flag on that dict is ignored by propose_action. Pass ask=None to
    leave the proposal pending. Specialists never call the action log.

    When include_telemetry is True (default), the telemetry specialist also
    runs for questions. Contradictions and stalls stop as HUMAN_REVIEW.
    """
    if not isinstance(request, str):
        raise AgentError("BAD_TOOL_ARGS", "request must be a string.")
    if max_handoffs < 1:
        raise AgentError("BAD_SETTINGS", "max_handoffs must be at least 1.")
    state = HandoffState(request=request.strip(), escalation_id=escalation_id)
    question = _looks_like_question(state.request)
    if question:
        runbook_report = _delegate_runbook(state, max_handoffs)
        if state.stop_reason == MAX_HANDOFFS:
            _finalize_audit(state, audit_path)
            return state
        if include_telemetry and state.stop_reason != MAX_HANDOFFS:
            _delegate_telemetry(state, max_handoffs)
            if state.stop_reason == MAX_HANDOFFS:
                _finalize_audit(state, audit_path)
                return state
        if force_conflict_reports is not None:
            state.specialist_reports = list(force_conflict_reports)
        state.conflicts = detect_conflicts(state.specialist_reports)
        if state.conflicts:
            state.stop_reason = HUMAN_REVIEW
            _finalize_audit(state, audit_path)
            return state
        if action is None:
            state.stop_reason = RUNBOOK_ANSWERED if state.excerpts else NO_RUNBOOK_MATCH
            _finalize_audit(state, audit_path)
            return state
    if action is not None:
        if action_log is None:
            raise AgentError("BAD_TOOL_ARGS", "action_log is required when proposing an action.")
        settled = _settle(state, action, ask, action_log)
        _finalize_audit(settled, audit_path)
        return settled
    if not question:
        state.stop_reason = NEEDS_CLARIFICATION
    _finalize_audit(state, audit_path)
    return state


def _finalize_audit(state, audit_path):
    if audit_path is None:
        return
    write_handoff_audit(state, audit_path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", nargs="?", default="", help="A runbook question, if any.")
    parser.add_argument("--propose", choices=("restart", "rollback", "page_oncall"))
    parser.add_argument("--target", help="Practice service or component for --propose.")
    parser.add_argument("--reason", help="Why the simulated action is proposed.")
    parser.add_argument("--escalation", default=SAMPLE_ID)
    parser.add_argument("--defer-approval", action="store_true", help="Save the proposal and do not ask.")
    parser.add_argument("--action-log", default="action.log")
    parser.add_argument("--no-telemetry", action="store_true", help="Skip the telemetry specialist.")
    parser.add_argument(
        "--audit",
        default="",
        help="Optional path for handoff_audit.json (default: handoff_audit.json when omitted flag means cwd).",
    )
    parser.add_argument(
        "--write-audit",
        action="store_true",
        help="Write handoff_audit.json next to the process working directory.",
    )
    args = parser.parse_args(argv)
    action = None
    if args.propose or args.target or args.reason:
        if not (args.propose and args.target and args.reason):
            parser.error("--propose, --target, and --reason are used together")
        action = {"kind": args.propose, "target": args.target, "reason": args.reason}
    if not args.request.strip() and action is None:
        parser.error("pass a question, a proposal, or both")
    ask = None if args.defer_approval or action is None else input
    audit_path = None
    if args.audit:
        audit_path = args.audit
    elif args.write_audit:
        audit_path = "handoff_audit.json"
    try:
        state = run_handoff(
            args.request,
            action=action,
            ask=ask,
            action_log=args.action_log,
            escalation_id=args.escalation,
            include_telemetry=not args.no_telemetry,
            audit_path=audit_path,
        )
    except AgentError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(json.dumps(state.as_dict(), indent=2))
    print(f"Stop reason: {state.stop_reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
