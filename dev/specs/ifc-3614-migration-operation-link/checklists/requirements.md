# Specification Quality Checklist: Link each migration and failed validation of a schema load to the operation that caused it

**Purpose**: Validate specification completeness and quality before proceeding to planning

**Created**: 2026-12-01

**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs)
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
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
- [x] No implementation details leak into specification

## Notes

- The specification names migration names (`attribute.unique.update`), operation types
  (`element_add`), the GraphQL query `InfrahubSchemaChange` and the map `MIGRATION_MAP`. They are
  the names that the brief uses in its requirements and its verification steps, and the names a
  user reads in the schema change history. The plan decides the classes, the queries and the edge.
- The readers of this specification are the owner of the work and the backend developers of the
  epic IFC-3590, so "non-technical stakeholders" is read as "a reader who has not read the code".
- The two open questions of the brief:
  - the number of steps of schema processing that need a record is kept under "Open points"
    without a `[NEEDS CLARIFICATION]` marker, because the first run of the matrix of FR-007 finds
    it, not a decision;
  - the merge order with IFC-3623 was decided by the owner on 2026-12-01: this work is merged
    first (see "Dependencies").
- The brief holds eight "Claude recommendation" statements. On 2026-12-01 the owner decided four
  of them (the mark for a migration with no cause, a link that cannot be written, the link for
  the core schema update, the contexts of the matrix). The other four are kept as written and
  marked "Proposed in the brief. The owner raised no objection on 2026-12-01".
- FR-007 was extended after the critique of 2026-12-01: one change for each property that schema
  processing reads as a source, and six required contexts. SC-003 gained two guards.
- FR-005 is listed after FR-006 and FR-008 after FR-005, to group the requirements by subject. The
  numbers are those of the brief.
