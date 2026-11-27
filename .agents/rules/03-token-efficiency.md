---
trigger: always_on
---

# Token Efficiency Protocol

Optimize every turn for maximum verified engineering output per token.

## Context & Planning

- Start from `AGENTS.md`, `docs/PROJECT_STATE.md`, and `docs/TODO.md` instead of re-scanning the repository.
- Use targeted searches (`rg`) and line-range reads rather than dumping unrelated files.
- Activate `.agents/skills/*/SKILL.md` and lazy MCP tools only when the task enters that domain.
- **Task sizing:** Implement small fixes directly; give a brief plan for medium tasks; break large work into clear, independent milestones before coding.

## Tool & Output Efficiency

- Prefer local deterministic Python scripts over external lookups when local code already answers the question.
- Do not repeat unchanged documentation, print full files when concise diffs suffice, or output raw multi-hundred-line logs—summarize pass/fail counts and actionable errors only.
- Avoid speculative future features outside the requested scope while never sacrificing correctness or verification for brevity.

## Session Continuity

- At major milestones, update `docs/PROJECT_STATE.md`, `docs/DECISIONS.md`, and `docs/TODO.md` with verified status, test results, known bugs, and the exact next task so future sessions need minimal context recovery.
