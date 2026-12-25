---
description: Run the full audit suite on the requested scope(s)
---

# /audit-all

Run the full audit suite on the requested scope(s).

For each skill below, in order, delegate to its agent (or execute the
skill in-session if sub-agents are unavailable) with the scope(s)
given as arguments:

1. `architecture-audit` — `.agents/skills/architecture-audit/SKILL.md`
2. `bug-audit` — `.agents/skills/bug-audit/SKILL.md`
3. `logic-audit` — `.agents/skills/logic-audit/SKILL.md`
4. `security-audit` — `.agents/skills/security-audit/SKILL.md`
5. `ux-audit` — `.agents/skills/ux-audit/SKILL.md`
6. `i18n-audit` — `.agents/skills/i18n-audit/SKILL.md`
7. `performance-audit` — `.agents/skills/performance-audit/SKILL.md`
8. `test-audit` — `.agents/skills/test-audit/SKILL.md`
9. `packaging-audit` — `.agents/skills/packaging-audit/SKILL.md`
10. `theme-audit` — `.agents/skills/theme-audit/SKILL.md`

Rules:

- Each agent reads its SKILL.md first and follows its protocol exactly.
- Architecture-audit is report-only; the others may apply minimal fixes.
- Run agents sequentially on overlapping scopes to avoid edit conflicts,
  or partition scopes so no two agents touch the same files.
- Collect every agent's report and present a consolidated summary.
