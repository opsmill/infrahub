# Specification Quality Checklist: Replace the Schema Integrity check of a proposed change with the pre-merge schema checks

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-12-17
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

- The spec names GraphQL types, record kinds and existing components (`MergeSchemaPlanBuilder`,
  `MergeConstraintValidator`, the diff lock). This is deliberate and follows the IFC-3621 and
  IFC-3623 specs: the feature is backend only, its users read it through the GraphQL contract that
  the front-end team already builds on, and the owner's decisions in the brief name these
  components. No new technology choice is made in the spec.
- SC-001, SC-003 and SC-004 name records and tests because the outcome is defined on them; they
  name no framework or language.
- The name of the field of data-diff validations is an assumption (`data_validations`); the brief
  states that it is not decided. It can be changed at planning without changing a requirement.
- The access rule of the mutation that requests a calculation is an assumption (same as the query).
- The brief's statement that only Git checks send `infrahub.validator.*` events was corrected in the
  spec's assumptions: the artifact, generator and repository checks send them; the Schema Integrity
  check does not.
