---
paths:
  - "backend/**/*.py"
  - "python_testcontainers/**/*.py"
---

# Python data structures

Applies when adding or changing a dataclass or a Pydantic model.

- A dataclass's `__post_init__` checks only how its fields relate to each other (an end before its start). It never checks a field's own type with `isinstance`.
- When a value must be type-checked at runtime, because it comes from code the type checker does not cover (API input, configuration, a service an edition replaces), make the structure a Pydantic model, with `strict=True` when a value of another type must fail rather than be converted.

Full reference: `dev/guidelines/backend/python.md` §"Data Structures".
