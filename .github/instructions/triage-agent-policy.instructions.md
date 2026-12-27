---
applyTo: "{agent.py,tool_policy.py,policy.json,state.py,handoff.py,turns.py,tools.py,mcp_server.py,errors.py}"
---

# Instructions for Triage Agent & Approval-Gate Core

These files implement the escalation triage coordinator, tool authorization policies, state tracking, specialist handoff, and the human approval gate.

## Critical Invariants & Rules
- **Preserve Human Approval Gate:**
  - High-risk actions (`propose_action`, simulated mitigations/rollbacks) must never execute autonomously.
  - In `agent.py` and `tool_policy.py`, a simulated action is only recorded after an explicit human affirmative answer (`y` or `yes` in CLI, or user approval in the UI).
  - Any model flag asserting approval (e.g. `approved: true`) must be ignored by code design.
- **Enforce Tool Allow-lists & Least-Privilege Scopes:**
  - Tool policies are defined in `policy.json` and enforced via `authorize_tool` and `execute_with_policy` in `tool_policy.py`.
  - Specialists (`runbook_specialist`, `telemetry_specialist`) must remain strictly limited to their `read_only` tool allow-lists and must never invoke approval-required or denied tools.
  - Tools scoped as `denied` (such as `record_simulated_action`) must never be permitted to execute.
- **Named Error Classes & Clear Messaging:**
  - Raise structured exceptions from `errors.py` (`AgentError`) with standard failure names such as `POLICY_VIOLATION`, `APPROVAL_REQUIRED`, or `BAD_SETTINGS`.
  - Error messages must be plain English and explain the exact constraint that failed.
- **Offline Safety & Determinism:**
  - Standard agent runs and tests must not make live network calls or require external API keys.
  - State persistence in `state.py` must maintain consistent serialization and audit logs without unvetted side effects.
- **Verification:**
  - After making changes to policy, agent, or tool logic, verify with `python3 -m pytest -q` and `python3 agent_eval.py --check --trace-dir /tmp/agent-eval-traces`. Ensure the policy audit check in `failure_analysis.assert_no_policy_failures` passes with zero violations.
