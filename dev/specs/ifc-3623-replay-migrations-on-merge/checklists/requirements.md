# Specification Quality Checklist: Ordered schema changes at merge, with their records and a before-merge result

**Purpose**: Validate specification completeness and quality before planning
**Created**: 2026-11-25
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

Four items are partial, for one reason. The spec names:

- `branched_from` and the four schema vertex kinds (`SchemaNode`, `SchemaGeneric`,
  `SchemaAttribute`, `SchemaRelationship`);
- the statuses of an application and of a step;
- the GraphQL contract as the place where FR-013 and FR-019 are verified;
- the Jira issues whose steps to reproduce are the test set of SC-001 and SC-003.

The idea brief and IFC-3623 state each of these as a requirement, so leaving them out would drop a
requirement. The readers of this spec are the backend team and the front-end developer who waits
for the contract.

The spec does not name modules, classes or functions. Those are in `plan.md`.

The critique of 2026-11-25 raised seven points that the brief does not decide. The owner of
IFC-3623 answered each one on 2026-11-26. The answers are in the spec, "Clarifications", and gave
FR-026, FR-027 and FR-028, and changes to FR-002, FR-003, FR-015 and FR-022.

Both `[NEEDS CLARIFICATION]` markers of the brief are resolved:

- the conversion of applications stored on development databases: answered by the owner on
  2026-11-25, no conversion;
- a message for each failing node: the validators were read ([research.md](../research.md), R12).
  Their messages do hold content that the node ID does not give, so FR-010 stores a detail text for
  each stored failing node. This replaces the brief's assumption.

Decisions taken during specification that the brief does not state, each recorded in the spec
under "Assumptions", "Clarifications" or "Edge Cases":

- a merge stores an application when it has only steps for the default branch's schema changes;
- a kind renamed on both branches follows the rule of FR-021 for an attribute;
- the type of the application of a dropdown or enum mutation and of the core schema update;
- when the application of a merge reads `failed` and when it reads `rolled back`;
- FR-020 to FR-025 restate, for the merge only, the scope items of IFC-3623 that the brief carries
  "unchanged" or does not move out.
