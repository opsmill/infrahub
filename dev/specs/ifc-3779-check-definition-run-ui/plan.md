# Implementation Plan: Run user-defined checks from the UI

**Branch**: `ple-check-definition-run-ifc-3779` | **Date**: 2026-12-17 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `dev/specs/ifc-3779-check-definition-run-ui/spec.md`

## Summary

Add a Run action to a check definition's page and a "Checks" section to a node's Actions menu, both calling the
`CoreCheckDefinitionRun` mutation that #12068 adds. Share the generator code that selects the definitions whose
target group holds nodes of the node's kind, and the target-group popover, so generators and checks use one
implementation of each; each entity keeps its own query for its definitions. Let an enabled menu item show a
tooltip, and use it to say that a Run item on a node's page covers that node only. In the CI Pipeline tab,
stop pairing user-defined and repository checks, and label every action with what it runs. Add readable task names
for the new check workflows, and a targeted check to the demo repository for the end-to-end tests.

The refactor lands first, in commits that keep generator behavior, starting with a test that pins the generator
definition page's Run button, which no test covers today. Decisions and rejected alternatives are in
[research.md](./research.md).

## Technical Context

**Language/Version**: TypeScript 6, React 19 (front end); Python 3.14 (end-to-end tests and the fixture check)

**Primary Dependencies**: react-aria-components (menu, tooltip), TanStack Query, gql.tada, `@infrahub/ui`
(`frontend/packages/ui`), pytest-playwright

**Storage**: N/A (no schema or backend change)

**Testing**: Vitest in browser mode (`cd frontend/app && pnpm test`); pytest-playwright end-to-end tests
(`uv run pytest -c tests/e2e/pytest.ini tests/e2e/<path> -s --pdb`)

**Target Platform**: The Infrahub web UI in a desktop browser

**Project Type**: Web application (front end only; the backend comes from #12068)

**Performance Goals**: Opening a node's Actions menu sends at most three more requests (the CheckInstance permission,
`GetCheckDefinitionsTargetingNode` and `GetTargetGroupKindCountsForCoreCheckDefinition`), and only when the user is
signed in and the schema of the branch has the `CoreCheckInstance` kind. The two check definition requests are sent only when the permission allows a run. On the default branch, the `edit_default_branch` request is not an extra
one: the "Generators" section sends the same query, with the same query key.

**Constraints**:

- `CoreCheckDefinitionRun` waits for the run by default, so the UI passes `wait_until_completion: false` to get the
  task ID.
- A check definition's `targets` is optional; a definition without it is a global check.
- The backend requires create and update on `CoreCheckInstance` for the branch, and `edit_default_branch` on the
  default branch.
- Layer rules of `dev/knowledge/frontend/entities-structure.md`: a `domain/use-cases` file calls only its own
  `api/`; a `ui/` file may import another entity's `domain/` and `ui/`, never its `api/`.
- gql.tada: one static document per definition kind.
- Generator behavior and copy stay as they are, apart from the node page's Generators section (spec FR-012): the
  scope tooltip and the pending state of its Run items, the "Could not load Generators" item, and staying shown when
  the request for the permission to edit the default branch fails.

**Scale/Scope**: About 25 front-end files (5 new in `entities/checks/`, about 8 moved or new in `entities/groups/`,
4 new in `entities/definition-runs/`),
one file in `frontend/packages/ui`, 3 files in the demo repository fixture, 4 end-to-end test modules plus `tests/e2e/conftest.py`, one user docs page.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-checked after Phase 1 design.*

| Principle | Status | Notes |
|---|---|---|
| I. Schema-Driven Integrity | Pass | Uses the generated types of `CoreCheckDefinitionRun` and `CoreCheckDefinition`, already in `frontend/app/src/shared/api/graphql/generated/` on this branch. No schema change. |
| II. Branch-Safe by Default | Pass | Every run applies to the branch the user views; the permission check uses the decision for that branch. No merge behavior changes. |
| III. Type Safety & Explicit Contracts | Pass | No `any`. Static gql.tada documents; UI contracts in [contracts/ui-actions.md](./contracts/ui-actions.md). |
| IV. Test Discipline | Pass | Tests first at the lowest level that proves each requirement (matrix in research.md R8), a characterization test before the refactor, end-to-end tests for the two run actions. |
| V. Query Performance & Efficiency | Pass | The membership question reuses one aliased count query per definition kind; requests run only when the user can run the action. |
| VI. Security & Input Boundaries | Pass | The UI mirrors the backend's permission rule; the backend still enforces it, and its refusal is shown. |
| VII. Simplicity & Maintainability | Pass | Shared code is limited to what generators and checks both use today; documents, use cases, mutations, query keys and copy stay in each entity. |
| Documentation Requirements | Pass | User docs: `docs/docs/checks/run-check-definition.mdx` describes both Run actions (task T024). Front-end architecture changes update `dev/knowledge/frontend/shared-components.md` and `design-system.md`. No layer rule changes (research R4). |

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-3779-check-definition-run-ui/
├── spec.md
├── plan.md              # This file
├── research.md          # Phase 0
├── data-model.md        # Phase 1: view models and their sources
├── quickstart.md        # Phase 1: validation scenarios
├── contracts/
│   └── ui-actions.md    # Phase 1: GraphQL documents, labels, tooltips, notifications
├── checklists/
│   └── requirements.md
└── tasks.md             # /speckit-tasks
```

### Source Code (repository root)

```text
frontend/packages/ui/src/components/menu/
├── menu.tsx                                  # showTooltipWhenEnabled on MenuItem
└── menu.stories.tsx

frontend/app/src/
├── shared/components/aria/
│   └── menu-item-tooltip.test.tsx            # new; packages/ui has no test runner
├── entities/groups/                          # shared parts that take plain values; imports neither checks nor generators
│   ├── api/
│   │   └── get-target-group-kind-counts-from-api.ts       # moved from generators; operation named per kind
│   ├── domain/
│   │   ├── model/node-targeting-definition.ts             # moved, renamed from NodeGeneratorDefinition
│   │   ├── rules/select-definitions-targeting-node.ts     # moved, renamed
│   │   └── use-cases/filter-definitions-targeting-node.ts # keeps the definitions whose group holds the node's kind
│   └── ui/
│       ├── target-group-member-selection-form.tsx         # extracted from the generator button
│       ├── target-group-run-button.tsx                    # extracted popover: All targets / Selected targets
│       ├── run-for-node-menu-item.tsx                     # extracted node-page Run item with scope tooltip
│       └── run-for-node-menu-section.tsx                  # node-page menu section, with the failed-load item
├── entities/definition-runs/ui/              # new; run parts shared by checks and generators, not about target groups
│   ├── disabled-run-button.tsx, run-button-label.tsx      # Run button parts
│   └── run-started-alert.tsx, run-not-started-alert.tsx   # run-started and run-not-started notifications
├── entities/generators/                      # keeps its document, use case, mutation, query keys and copy
│   ├── api/get-generator-definitions-for-node-from-api.ts
│   ├── domain/use-cases/get-node-generator-definitions.ts
│   └── ui/{generator-definition-run-button,node-generators-menu-section}.tsx
├── entities/checks/                          # new
│   ├── api/{run-check-definition-from-api,get-check-definitions-targeting-node-from-api}.ts
│   ├── domain/model/check-definition.ts      # CHECK_DEFINITION_KIND, CHECK_INSTANCE_KIND
│   ├── domain/rules/can-run-check-definitions.ts
│   ├── domain/use-cases/{run-check-definition,get-node-check-definitions}.ts
│   └── ui/{check-definition-run-button,node-checks-menu-section}.tsx, ui/queries/*, ui/hooks/*
├── entities/nodes/object/ui/object-details/
│   ├── action-buttons/details-buttons.tsx    # render CheckDefinitionRunButton
│   └── object-details-menu.tsx               # mount NodeChecksMenuSection after Generators
├── entities/diff/                            # CI Pipeline tab
│   ├── domain/rules/check.ts
│   └── ui/checks/{checks-text.ts,use-check-actions.tsx,validator-details.tsx}
└── entities/tasks/domain/model/workflow-labels.ts

backend/tests/fixtures/repos/infrahub-demo-edge/initial__main/
├── .infrahub.yml                             # check_device entry and query
└── checks/{check_device.py,check_device.gql}

tests/e2e/
├── conftest.py                               # new fixture: waits for check_device instances on main
├── objects/test_check_definition_run.py      # new
├── objects/test_object_details_checks.py     # new
└── objects/test_object_details_generators.py # per-kind operation name, scope tooltip
```

**Structure Decision**: front-end changes follow the entity layout (`api/`, `domain/{model,rules,use-cases}`, `ui/`).
Checks and generators each own the request, use case and query for "which definitions target this node";
`entities/groups/` holds the target-group parts both use, which take plain values, so imports go one way (research
R4). `entities/definition-runs/` holds the Run button parts and the run notifications that both use, which are not
about target groups (research R1).

## Delivery order

1. Refactor, each commit keeping behavior: characterization test of the generator definition button; the menu
   tooltip prop; the move to `entities/groups/`; the extracted popover; the extracted node-page item with the scope
   tooltip on generator items.
2. The checks entity: run API and use case, permission rule, definition-page button, node-page section.
3. CI Pipeline tab and workflow labels (independent of 1 and 2).
4. Fixture, end-to-end tests, user docs, changelog.

## Complexity Tracking

No constitution violations to justify.
