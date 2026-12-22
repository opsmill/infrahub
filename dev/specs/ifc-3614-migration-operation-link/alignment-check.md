# Alignment check: the specification against the idea brief

**Date**: 2026-12-01 | **Spec**: [spec.md](spec.md) | **Source**: [idea-brief.md](idea-brief.md)

## Source

The input of the preparation was the path of [idea-brief.md](idea-brief.md), a brief with user
journeys, eight functional requirements, a decided approach, edge cases, four success criteria,
assumptions and a list of what is out of scope. It is the only source of requirements. Its links
go to Jira issues and to documents of this repository, not to another requirements document, so
nothing was fetched.

The specification was read from its first line to its last and compared with the brief, section by
section.

## Verdict

⚠️ MINOR DRIFT (proceeding)

Nothing of the brief is missing, dropped or contradicted. The specification differs from the brief
in six places. Each difference is a decision that the owner took on 2026-12-01, or a correction
from the critique that was reported to the owner on that day. The brief itself is not changed.

## Findings

| Severity | Category | Brief reference | Spec reference | Description |
| --- | --- | --- | --- | --- |
| Minor | added | FR-007 | FR-007, third sub-item | The matrix also loads one change for each property that schema processing reads as a source (`human_friendly_id`, `default_value`, `deprecation`, `generate_template`, the `regex` and the lengths outside `parameters`). The brief asks for one change for each property that has a migration or a validation. Without the added rows the matrix does not reach the steps that read those properties, so FR-001 and SC-001 could not be verified. Found by the critique and reported to the owner. |
| Minor | added | FR-007, first "Claude recommendation" | FR-007, the contexts | A sixth context, a kind without a human-friendly ID, and the statement that the profile and the hierarchy contexts are required. Decision of the owner. |
| Minor | changed | Edge cases, "when a link cannot be written, the migration record is kept without it" (a Claude recommendation) | Edge Cases, "A link that cannot be written" | The links are written with the migration records in one write. A cause whose operation is not stored leaves the record without that link. A write that the database rejects stores neither, as today. Decision of the owner. |
| Minor | changed | SC-003 | SC-003 | The sentence of the brief is kept. The specification adds two guards and names the one case they do not detect: a new derivation inside an existing step, on a value that no scenario makes the step write. The brief states SC-003 without a limit. Decision of the owner, who chose the two guards after reading the limit. |
| Minor | added | "Decided approach" | "Constraints for the plan", FR-003, FR-006, FR-008, FR-005 | Five decisions that the brief did not hold: a step returns its records; each migration and each validation carries its causes; a record names one entry of a list where the step knows it; the value is named `cause` and is on the edge in GraphQL; the form of the refusal line. Each is a clarification of the owner and narrows how a requirement is met, without changing what it asks. |
| Minor | changed | "Open questions" | "Dependencies", "Open points" | Both open questions of the brief are closed or reframed. The merge order is decided: this work first. The number of steps that need a record is still not measured; the specification gives the estimate of about 12 from reading the code, where the brief knows five. |

Checked and found aligned:

- **Users, value and the two journeys**: the two user stories hold the two journeys of the brief,
  with their examples.
- **FR-001 to FR-008**: each is present with its verification. FR-004's recommendation (no mark in
  the query) and the assumption on the core schema update are now decisions of the owner, with the
  meaning they had in the brief.
- **The decided approach**: the four constraints and the four rejected approaches are carried
  whole. The owner asked twice on 2026-12-01 whether the operations could determine the
  migrations, and kept it out of this work.
- **Edge cases**: all ten of the brief are present.
- **SC-001, SC-002, SC-004**: unchanged. SC-002 gained its way of verification.
- **Out of scope**: the seven items of the brief are present, with no item added to the scope.
- **Constitution alignment and governance gates**: carried, with the E2E deviation accepted by the
  owner and the GraphQL shape approved.
- **Statements still not decided by the owner**: four recommendations of the brief are kept as
  written and marked as proposed, with no objection of the owner.

## Action

Proceed. No remediation pass was needed, so the counter of remediation passes is 0.

Two statements of the specification were made exact while this check was written, with no change
of meaning:

- FR-005 now says that the messages of a refusal are grouped by validation, which the brief's
  "start each failed validation with one line" implies;
- "Governance gates crossed" now says that the approved GraphQL shape adds one enumeration and two
  types beside the field.
