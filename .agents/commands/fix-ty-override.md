---
description: Find and fix the ty violations hidden by a [[tool.ty.overrides]] block in pyproject.toml
allowed-tools: Bash(uv run ty:*), Bash(uv run invoke backend.ty), Bash(uv run invoke backend.lint), Read, Edit, Glob
argument-hint: <rule-name and file or glob, e.g., missing-union-attribute backend/infrahub/core/node/**>
---

# Fix ty Override

Fix the ty violations that an override hides for: $ARGUMENTS

## Context

`pyproject.toml` turns ty rules off with `[[tool.ty.overrides]]` blocks. Each block has an `include` list of files or globs and a `[tool.ty.overrides.rules]` table that sets rules to `"ignore"`. The `include` list is the to-do list for those rules: when a file is fixed and removed from the list, ty enforces the rule on that file.

## Steps to Follow

1. **Locate the override**: Read `pyproject.toml` and find the `[[tool.ty.overrides]]` blocks whose `include` matches the file or glob in `$ARGUMENTS` and whose rules table ignores the requested rule. Note the comments above the block, which explain why it exists.

2. **Find the violations**: A block can ignore several rules for the same `include` list. First isolate the requested rule in its own `[[tool.ty.overrides]]` block, unless the block ignores only that rule. Then remove only the target file or glob from that rule's `include` list, and run:

   ```bash
   uv run ty check --output-format concise <path>
   ```

3. **Fix the source, not the checker**:
   - Fix the typing chain that ty reports. Do not widen a type to `Any`, do not add `cast()`, and do not add `# ty: ignore`.
   - Follow `dev/guidelines/backend/typing.md`.
   - Work in batches of about 10 files and re-run ty between batches.

4. **Clean up the override**: When the `include` list is empty, delete the whole block. When the rules table is empty, delete the rule table too.

5. **Validate**: Run the full check to confirm there are no regressions:

   ```bash
   uv run ty check .
   uv run invoke backend.lint
   ```

## Rules

- Suppress with `# ty: ignore[rule]` only for a pre-existing violation that is unrelated to the change and too wide to take on now, and add a reason after it. Never write a bare `# type: ignore` or a coded `# type: ignore[code]`.
- A warning from `unused-ignore-comment` means the ignore no longer suppresses anything: delete it.
