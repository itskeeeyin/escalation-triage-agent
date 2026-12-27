## Goal
<!-- What problem does this PR solve? Include links to any related issues (e.g. Closes #123). -->

## Plan
<!-- List visible, reviewable implementation steps undertaken in this change. -->
- [ ] 

## Scope
<!-- List files and directories expected to change. Keep diffs tightly scoped to the goal. -->

## Success Criteria
<!-- How do we know this change works as intended? What conditions or assertions verify success? -->

## Evidence
<!-- Provide test and evaluation commands run locally along with their outputs, plus CI workflow run links. -->
- Local test / eval commands:
  ```bash
  python3 -m pytest -q
  python3 evaluation.py --check
  python3 investigation_eval.py --check
  python3 agent_eval.py --check --trace-dir /tmp/agent-eval-traces
  ```
- CI run link:

## Sensitive Paths Touched & Rationale
<!-- Does this PR modify `.github/`, workflows, CODEOWNERS, policy files (`policy.json`, `tool_policy.py`), approval gates (`agent.py`), security/auth, or dependencies (`requirements.txt`)? Explain why each sensitive change is necessary and how it was verified. If none, write "None". -->

## Decisions & Assumptions
<!-- Note key design choices, trade-offs, and assumptions made during implementation. -->

## Rollback or Escalation Path
<!-- If this change introduces a regression or fails in production, how should it be reverted or escalated? -->
