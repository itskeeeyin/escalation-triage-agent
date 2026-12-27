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
  - Repository governance, CI workflows, and agent rules: `.github/`, `.github/workflows/`, `.github/CODEOWNERS`, `.github/copilot-instructions.md`, `.github/instructions/`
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
