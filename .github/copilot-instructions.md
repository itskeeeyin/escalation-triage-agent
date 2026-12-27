# Copilot and AI Agent Instructions for `escalation-triage-agent`

These instructions govern all AI coding agents and automated contributors working in this repository.

## 1. Tight Task Scope
- Modify only the files directly required to fulfill the specific task.
- Never introduce drive-by refactorings, unsolicited style reformatting, or unsolicited dependency additions.
- Do not widen scope into unrelated modules, tests, fixtures, or documentation.

## 2. Human Accountability
- Human approvers always own outcomes, regardless of whether a change was authored by a human or an AI agent.
- Never attempt to self-approve pull requests, bypass review gates, weaken approval checks, or enable auto-merge.
- Never alter the human approval gate in `agent.py`, `tool_policy.py`, or `policy.json` to allow autonomous execution of high-risk actions without explicit human approval.

## 3. Sensitive SDLC Boundaries
- High-sensitivity paths include:
  - Repository governance, CI workflows, and agent rules: `.github/`, `.github/workflows/`, `.github/CODEOWNERS`, `.github/PULL_REQUEST_TEMPLATE.md`, `.github/copilot-instructions.md`, `.github/instructions/`
  - Policy, authorization, and approval-gate logic: `policy.json`, `tool_policy.py`, `agent.py`, `state.py`, `handoff.py`
  - Tool definitions and MCP server interfaces: `tools.py`, `mcp_server.py`
  - Dependency manifests and test configuration: `requirements.txt`, `pytest.ini`, `.env.example`
- Any change touching sensitive SDLC paths must be explicitly highlighted in the pull request summary with clear technical rationale and exact verification steps.

## 4. Failure-First Code Quality
- Keep error handling explicit and human-readable using named failure classes from `errors.py` (e.g. `AgentError("POLICY_VIOLATION", ...)` or `AgentError("APPROVAL_REQUIRED", ...)`).
- Provide plain-English, actionable error messages; avoid uninformative generic exceptions or silent error suppression.
- Keep all changes tested and verifiable offline using the existing test and evaluation suites (`python3 -m pytest -q`, `python3 evaluation.py --check`, `python3 investigation_eval.py --check`, `python3 agent_eval.py --check`).

## 5. Safety & Secrets
- Never commit secrets, tokens, private keys, or API keys (e.g. `XAI_API_KEY`, `.streamlit/secrets.toml`).
- The default practice model and fake client operate offline without external network or API keys. Never introduce unapproved external network calls or external side effects to the default test or evaluation path.

## 6. Visible Plan → Act → Evaluate Loop
- **Plan in the Open:** Always document the visible plan (intent, scope, success criteria, and rollback/escalation path) in the PR description using `.github/PULL_REQUEST_TEMPLATE.md`.
- **Branch and PR Only:** Always develop on an isolated feature branch and submit changes via pull request. Never push directly to `main`.
- **Objective Evaluation:** Evaluate changes using objective system signals (offline unit tests, evaluation baselines, CI checks, and reviewer feedback) rather than self-reported agent confidence.

## 7. Minimum Audit Trail & 6-Part Review Rubric
Every pull request—whether authored by a human or an AI agent—is evaluated by contributors against the same 6-part rubric to leave a clean, reconstructable audit trail:
1. **Intent:** Is the goal clearly stated and tied to a concrete problem or issue?
2. **Scope:** Is the changeset minimal and bounded strictly to files necessary for the goal?
3. **Evidence:** Are automated test runs, reproduction commands, and CI checks documented with actual output?
4. **Ownership:** Are code ownership boundaries (`.github/CODEOWNERS`) respected and appropriate reviewers assigned?
5. **Policy:** Are tool allow-lists, risk tiers, human approval gates, and least-privilege permissions (`permissions: contents: read`) preserved?
6. **Fallback:** Is there an explicit rollback or escalation path if the change fails or regresses?

## 8. Anti-Patterns to Avoid
- **Planless Execution:** Writing code or modifying files without an inspectable, upfront plan and explicit success criteria.
- **Over-Permissioned Workflows / Tokens:** Granting blanket or write permissions to CI workflows or tools when read-only access suffices.
- **Hidden Reasoning:** Making design choices, policy alterations, or dependency changes without documenting the rationale and trade-offs.
- **Blind Trust in Green CI:** Assuming that passing CI alone guarantees correctness without verifying edge cases, evaluation baselines, or policy audit gates.
