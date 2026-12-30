---
paths:
  - "**/*.py"
---

# Python typing discipline

Applies to all Python, production and tests. Full reference: `dev/guidelines/backend/typing.md`.

## Suppressions are tech debt, not a tool

The `[[tool.ty.overrides]]` blocks in `pyproject.toml` are existing tech debt, removed rule-by-rule. Treat each as a defect, never a pattern to copy.

- Do **not** add a new module/directory ignore, and do **not** extend an existing ignore list to cover a violation your change introduces.
- Do **not** add a new inline `# ty: ignore` to silence a new violation.
- If your change trips a checker, fix the code — do not silence it.

Two narrow exceptions:

- A linter/type-checker **version upgrade** introduces new rules the codebase has not yet met. Grandfather those as a scoped, commented step, then burn them down.
- Re-enabling a previously-disabled rule for a module, where a scoped `# ty: ignore[rule]  # reason` grandfathers unrelated pre-existing violations (a net reduction, per `typing.md`). This never applies to a new violation.

Never write a bare `# type: ignore` (ty reads it as a blanket ignore) or a coded `# type: ignore[code]` (ty does not read it). Suppress with `# ty: ignore[rule]` and name the rule. See `dev/guidelines/backend/typing.md`.

## Fix the type, don't discard it

When the checker warns, find the approach that is actually correct — a Pydantic-native shape, a proper model/field type, or `isinstance` narrowing — rather than defeating the check.

- **No `cast()`.** It asserts a type without verifying it, turning type checking off exactly where a bug would hide. Narrow with a positive `isinstance` that returns the value instead — a `cast()` that only "records" what a check above established is still a `cast()`, and when the real check trips the checker in files you did not touch, root-cause that (usually an import) rather than falling back.
- **No widening to `Any`.** Replacing a wrong annotation with `Any` (or `Sequence[Any]`) clears the checker the way `cast()` does — by giving up on the value — and nothing flags it afterwards. Collecting a call's arguments in a `dict[str, Any]` and splatting it with `**` is the same widening: call through a small typed helper or `functools.partial` instead. Declare the closed set the value can actually hold, as a union or alias of the domain/driver types, and narrow at the typed accessors; a library typing a value as `Any` describes its contract, not yours. When the honest type cascades into callers beyond your change, keep the cascade visible — measure it, leave the caller-facing annotation as it is, file the follow-up — rather than hiding it under `Any`.
- **Prefer `isinstance` over `getattr()`.** `getattr(obj, "x", default)` hides the read from the checker and from grep. Narrow with `isinstance` (cover the whole family carrying the attribute) or use the typed, named accessor.
