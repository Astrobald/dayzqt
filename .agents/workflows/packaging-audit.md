---
description: Run the packaging-audit protocol on the requested scope(s)
---

# /packaging-audit

Run the packaging-audit audit protocol on the requested scope(s).

1. Read `.agents/skills/packaging-audit/SKILL.md` and follow it exactly —
   including its scope semantics, fix policy and report format.
2. Scope(s): the arguments provided (`$ARGUMENTS`)
   - If arguments are provided, treat each token/path as a scope in
     order.
   - If empty, ask which file, directory or global scope to audit,
     or propose the standard scope list for this skill.
