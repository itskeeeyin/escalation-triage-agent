---
applyTo: ".github/**"
---

# Instructions for `.github/**` SDLC & Governance Files

This directory contains repository automation, CI/CD pipelines, code ownership rules, and AI agent instructions.

## Governance & Safety Rules
- **Explicit Rationale Required:** Any change to `.github/workflows/`, `.github/CODEOWNERS`, or `.github/instructions/` must be justified in the pull request description with a detailed breakdown of what changed and why.
- **No CI Step Weakening:** Never remove, disable, or relax verification steps in `.github/workflows/tests.yml`. CI must enforce full offline test suites (`pytest`), baseline evaluations (`evaluation.py --check`, `investigation_eval.py --check`), agent evaluations (`agent_eval.py --check`), and policy audit gates (`failure_analysis.py`).
- **Owner Consistency:** Ensure all sensitive SDLC assets in `.github/CODEOWNERS` are explicitly mapped to `@itskeeeyin`.
- **No Secrets Exposure:** Never hardcode or echo secrets, tokens, or credentials in GitHub Actions workflow definitions.
