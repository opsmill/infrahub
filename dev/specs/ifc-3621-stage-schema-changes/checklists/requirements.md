# Specification Quality Checklist: Stage a schema change on a branch, view its impact, then apply or discard it

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-12-11
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs) — deliberate exception, see Notes
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders — the readers are schema owners who use the APIs, see Notes
- [x] All mandatory sections completed

## Requirement Completeness

- [x] No [NEEDS CLARIFICATION] markers remain
- [x] Requirements are testable and unambiguous
- [x] Success criteria are measurable
- [x] Success criteria are technology-agnostic (no implementation details)
- [x] All acceptance scenarios are defined
- [x] Edge cases are identified
- [x] Scope is clearly bounded
- [x] Dependencies and assumptions identified

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria
- [x] User scenarios cover primary flows
- [x] Feature meets measurable outcomes defined in Success Criteria
- [x] No implementation details leak into specification — deliberate exception, see Notes

## Notes

- The feature is backend only, and its users call the REST and GraphQL APIs, so the endpoints,
  mutations, `force` and `staged=true` are the interface the schema owner uses, not implementation
  details.
- FR-005, FR-012, FR-013, FR-018 and FR-020 name existing components (`SchemaChangeApplier`,
  `BranchStatusChecker.check`, the impact repository and builder). They record decisions of the
  owner on reuse and on how the work is split with project N, and follow the convention of
  `dev/specs/ifc-3623-replay-migrations-on-merge/spec.md`.
- SC-001 and SC-003 name the benchmark directory and the schemas measured, because the owner set
  those as the measurement method.
- Each code reference was checked on 2026-12-11. One reference in the brief was out of date: a
  checker exception is recorded as a failing node `"unknown"` in
  `backend/infrahub/core/merge/constraints.py:97`, no longer in `core/validators/tasks.py`. The
  spec cites the current location.
