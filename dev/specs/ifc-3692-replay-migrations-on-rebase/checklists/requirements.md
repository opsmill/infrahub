# Specification Quality Checklist: Ordered schema changes at rebase, with their records and a rollback

**Purpose**: Validate specification completeness and quality before planning

**Created**: 2026-12-21

**Feature**: [spec.md](../spec.md)

## Content Quality

- [~] No implementation details (languages, frameworks, APIs) — see Notes
- [x] Focused on user value and business needs
- [~] Written for non-technical stakeholders — see Notes
- [x] All mandatory sections completed

## Requirement Completeness

- [x] No [NEEDS CLARIFICATION] markers remain
- [x] Requirements are testable and unambiguous
- [x] Success criteria are measurable
- [~] Success criteria are technology-agnostic (no implementation details) — see Notes
- [x] All acceptance scenarios are defined
- [x] Edge cases are identified
- [x] Scope is clearly bounded
- [x] Dependencies and assumptions identified

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria
- [x] User scenarios cover primary flows
- [x] Feature meets measurable outcomes defined in Success Criteria
- [~] No implementation details leak into specification — see Notes

## Notes

Four items are partial, for one reason. The specification names:

- `branched_from`, the branch statuses `OPEN`, `NEED_REBASE` and `NEED_UPGRADE_REBASE`, and the
  statuses of an application and of a step;
- the edges of a branch and their start times, because the rollback of FR-008 is stated on them;
- the Jira issues and the test files whose cases are the test set of SC-001 and FR-014;
- under "Points that the plan must settle", the existing classes that the brief names for reuse.

The idea brief states each of the first three as a requirement, so leaving them out would drop a
requirement. The readers of this specification are the backend team. The requirements themselves
name no module, class or function.

The brief holds no `[NEEDS CLARIFICATION]` marker and lists no open question. This specification
held one, in FR-003, from the owner's comments of 2026-12-22. The owner answered it the same day:
a rebase keeps today's single rule for every conflict, and lets through only a conflict resolved
in favour of the branch.

Decisions taken during specification that the brief does not state, each recorded in the
specification under "Assumptions":

- the default branch's steps run before the branch's steps in every rebase;
- a rebase refused before any write records an application with the status `refused`;
- the statuses of the steps of a rolled-back application follow the merge;
- the reviewer reads the application of a rebase through the existing read of the schema change
  history;
- the permission to rebase, the events and the tasks after a rebase do not change.

The four runs that the brief requires were made on 2026-12-21, and their results are in the
specification under "Runs made for this specification". They added to the specification:

- the last case of FR-004;
- three edge cases: the two migrations that replace a vertex, an attribute removed on the default
  branch, and a kind removed on the default branch;
- six points under "Points that the plan must settle".

The owner's comments of 2026-12-22 added:

- FR-015 and FR-016, two defects of a schema load on a branch that this feature fixes;
- the refusal of FR-004 when the default branch removed a kind of a node that the branch changed;
- the statement in FR-006 that a node set holds nodes, not edges.

The owner confirmed on 2026-12-22 the refusal of FR-004 for a kind renamed on the default branch
with a peer changed on the branch, which run 2 found.

The owner also decided on 2026-12-22 that the fix of the update of the diff for a removed kind
that has relationships is part of this feature (FR-004).
