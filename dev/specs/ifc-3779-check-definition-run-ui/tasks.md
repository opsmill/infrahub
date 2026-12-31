---
description: "Task list for running user-defined checks from the UI"
---

# Tasks: Run user-defined checks from the UI

**Input**: Design documents from `dev/specs/ifc-3779-check-definition-run-ui/`

**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md),
[data-model.md](./data-model.md), [contracts/ui-actions.md](./contracts/ui-actions.md), [quickstart.md](./quickstart.md)

**Tests**: required. Constitution principle IV asks for tests first; each task writes or changes its test before
the code, at the level that research R8 gives.

**Organization**: the refactor that keeps generator behavior comes first (Phase 2), then one phase per user story.
Every task is one commit.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel: no shared file and no dependency on an unfinished task.
- **[Story]**: the user story of spec.md the task serves.
- Paths: `src/` means `frontend/app/src/`. Name the enclosing symbol, never a line number.

## Rules for every task that writes code

- Comments are silent by default; see `.agents/rules/code-doc-style.md`. Add one only for a constraint, an
  invariant, a workaround or a deliberate deviation, in one sentence.
- Follow `frontend/app/AGENTS.md` and the layer rules of `dev/knowledge/frontend/entities-structure.md`: a
  `domain/use-cases` file calls only its own `api/`; `ui/` may import another entity's `domain/` and `ui/`.
- Run `cd frontend/app && pnpm test <folder>` for the folders the task touches before committing.

---

## Phase 1: Setup

**Purpose**: confirm the starting point.

- [X] T001 Confirm the baseline on this branch: `cd frontend/app && pnpm test -- entities/generators entities/diff entities/tasks` passes, and `src/shared/api/graphql/generated/` contains `CoreCheckDefinitionRun` and the `CoreCheckDefinition.targets` relationship. Record the test output in the task's commit message if anything fails before changes.

---

## Phase 2: Foundational (refactor; generator behavior does not change)

**Purpose**: share the generator code that checks need (research R1 to R4). Each task keeps every existing test
passing without changes to its assertions; only import paths may change.

**⚠️ CRITICAL**: Phases 3 and 4 start after this phase.

- [X] T002 Write the characterization test `src/entities/generators/ui/generator-definition-run-button.test.tsx` for `GeneratorDefinitionRunButton` (research R2): "All targets" calls the run with no node IDs; "Selected targets" calls it with the chosen IDs and its "Run Generator" submit is disabled while no node is chosen; the button is disabled when signed out; the success notification links to the task. Follow `src/entities/generators/ui/node-generators-menu-section.test.tsx` (mock the use case, render with `tests/components/render.tsx`). It must pass on the current code.
- [X] T003 [P] Add the opt-in tooltip for enabled menu items (research R3, FR-011, FR-015). Test first in `src/shared/components/aria/menu-item-tooltip.test.tsx`: an enabled item with `tooltip` and no opt-in shows no tooltip; with `showTooltipWhenEnabled`, the tooltip shows on hover after its delay (`initPointerTracking`) and on keyboard focus (`userEvent.keyboard("{ArrowDown}")`), and the item has an accessible description with the same text; a disabled item shows its tooltip as before. Then change `frontend/packages/ui/src/components/menu/menu.tsx::MenuItem` and `::MenuItemWithTooltip` (controlled `isOpen` from the tooltip's `onOpenChange` and `renderProps.isFocusVisible`; a visually hidden `<Text slot="description">`), and add a story to `frontend/packages/ui/src/components/menu/menu.stories.tsx`.
- [X] T004 Move "definitions that target this node" to `src/entities/groups/` with `git mv` (research R4): `generators/api/get-target-group-kind-counts-from-api.ts` (+ test) to `groups/api/`; `generators/domain/model/node-generator-definition.ts` to `groups/domain/model/node-targeting-definition.ts` (`NodeGeneratorDefinition` → `NodeTargetingDefinition`); `generators/domain/rules/select-node-generator-definitions.ts` (+ test) to `groups/domain/rules/select-definitions-targeting-node.ts`; `generators/domain/use-cases/get-node-generator-definitions.ts` to `groups/domain/use-cases/get-definitions-targeting-node.ts`, taking a `definitionKind`; `generators/api/get-generator-definitions-for-node-from-api.ts` to `groups/api/get-definitions-targeting-node-from-api.ts`, holding the generator document (moved back after review: the generator document and use case are in `generators/api/get-generator-definitions-for-node-from-api.ts` and `generators/domain/use-cases/get-node-generator-definitions.ts`, and `groups/` keeps `groups/domain/use-cases/filter-definitions-targeting-node.ts::filterDefinitionsTargetingNode`; research R4). Name the kind-count GraphQL operation per definition kind and update the waits on `GetTargetGroupKindCounts` in `tests/e2e/objects/test_object_details_generators.py`. In the select rule test, add the case "a definition without a target group is dropped" (FR-009). Update imports in `src/entities/generators/ui/queries/get-node-generator-definitions.query.ts` and `src/entities/generators/ui/node-generators-menu-section.tsx`. Depends on T002 (baseline green).
- [X] T005 Extract the popover from `src/entities/generators/ui/generator-definition-run-button.tsx` (research R1): `GeneratorTargetSelectionForm` becomes `src/entities/groups/ui/target-group-member-selection-form.tsx::TargetGroupMemberSelectionForm` with a `submitLabel` prop, and the popover becomes `src/entities/groups/ui/target-group-run-button.tsx::TargetGroupRunButton` (props `copy`, `isPending`, `isDisabled`, `disabledReason`, `onRun(nodeIds?)`). `GeneratorDefinitionRunButton` keeps its text and notifications. T002 passes unchanged. Depends on T002, T004.
- [X] T006 Extract the node-page Run item from `src/entities/generators/ui/node-generators-menu-section.tsx::RunGeneratorMenuItem` into `src/entities/groups/ui/run-for-node-menu-item.tsx::RunForNodeMenuItem` (props: definition label, node label, group label, `isMember`, `isPending`, `onRun`). No scope tooltip yet; `node-generators-menu-section.test.tsx` passes unchanged. Depends on T004.
- [X] T007 Document the shared parts: one row each for `TargetGroupMemberSelectionForm`, `TargetGroupRunButton` and `RunForNodeMenuItem` in `dev/knowledge/frontend/shared-components.md`, and the `showTooltipWhenEnabled` prop of `MenuItem` (when to use it, and that it also opens on keyboard focus) in `dev/knowledge/frontend/design-system.md`. Depends on T003, T005, T006.

**Checkpoint**: generators behave as before; `pnpm test entities/generators entities/groups shared/components/aria` passes.

---

## Phase 3: User Story 1 - Run a check definition from its page (Priority: P1) 🎯 MVP

**Goal**: a Run action on a check definition's page (FR-001 to FR-006).

**Independent Test**: on a branch, run `check_device` for two selected targets from its page and open the task from
the notification (quickstart scenarios 1 to 4).

- [X] T008 [P] [US1] Create `src/entities/checks/` with `domain/model/check-definition.ts` (`CHECK_DEFINITION_KIND = "CoreCheckDefinition"`, `CHECK_INSTANCE_KIND = "CoreCheckInstance"`), `api/run-check-definition-from-api.ts` (the document of contracts/ui-actions.md, `wait_until_completion: false`, `nodes` omitted when no node ID is given), `domain/use-cases/run-check-definition.ts` (input `checkDefinitionId`, `targetNodeIds` "omitted for 'All targets' and for a global check"; returns `{ taskId }`; raises the backend's message on a GraphQL error and an error when no task ID comes back), `ui/queries/check.query-keys.ts` and `ui/queries/run-check-definition.mutation.ts` (invalidates the task queries on success). Tests first: `api/run-check-definition-from-api.test.ts` (variables sent) and `domain/use-cases/run-check-definition.test.ts`, following `src/entities/groups/api/get-target-group-kind-counts-from-api.test.ts` for the `graphqlClient` mock.
- [X] T009 [P] [US1] Create the permission rule `src/entities/checks/domain/rules/can-run-check-definitions.ts` and the hook `src/entities/checks/ui/hooks/use-can-run-check-definitions.ts` (research R5, data-model.md CheckRunPermission). Table test first in `domain/rules/can-run-check-definitions.test.ts`: signed out; create denied; update denied; create or update not loaded ("denied ... while loading"); default branch without `edit_default_branch`; merged branch (the decision's message); failed permission request read as allowed (critique E2); allowed. The hook uses `useAuth`, `useGetObjectPermissions(CHECK_INSTANCE_KIND)` and, on the default branch only, `useHasGlobalPermission(EDIT_DEFAULT_BRANCH)`.
- [X] T010 [US1] Create `src/entities/checks/ui/check-definition-run-button.tsx::CheckDefinitionRunButton` on `TargetGroupRunButton` (copy of contracts/ui-actions.md, "Check definition page"). With a target group: "All targets" and "Selected targets" (submit "Run check"). Without one: a plain "Run" button that runs at once. Disabled with a `Tooltip` giving the permission message (FR-005); disabled while the request is sent (FR-006). Notifications: "Check {definition} started." with "View task details", and "Could not start check {definition}: {reason}". Component test first in `ui/check-definition-run-button.test.tsx` covering US1 scenarios 1 to 5 (FR-001 to FR-006). Depends on T005, T008, T009.
- [X] T011 [US1] Render `CheckDefinitionRunButton` for `CHECK_DEFINITION_KIND` in `src/entities/nodes/object/ui/object-details/action-buttons/details-buttons.tsx::DetailsButtons`, passing `objectDetailsData.targets?.node?.id` (no guard exists today for generators; do not change their branch). Test first in `details-buttons.test.tsx`: a check definition with a target group and one without both render the button (critique E1). Depends on T010.

**Checkpoint**: US1 works on its own (quickstart scenarios 1 to 4).

---

## Phase 4: User Story 2 - Run a check for one node from the node's page (Priority: P2)

**Goal**: a "Checks" section in a node's Actions menu, and the scope tooltip on generator and check items
(FR-007 to FR-015).

**Independent Test**: on a member of `core_router`, run `check_device` from the Actions menu (quickstart scenarios 5
and 6).

- [X] T012 [US2] Add the scope tooltip to `src/entities/groups/ui/run-for-node-menu-item.tsx::RunForNodeMenuItem`: an enabled item passes `showTooltipWhenEnabled` with "Runs {definition} for {node} only, not for every member of {group}"; a disabled item keeps "{node} is not a member of the target group {group}" (FR-011, FR-012). Test first: change the member case of `src/entities/generators/ui/node-generators-menu-section.test.tsx` from "no tooltip" to the scope tooltip on hover and on keyboard focus. Depends on T003, T006.
- [X] T013 [US2] Add the `CoreCheckDefinition` document to `src/entities/groups/api/get-definitions-targeting-node-from-api.ts` (contracts/ui-actions.md) and its case in `src/entities/groups/domain/use-cases/get-definitions-targeting-node.ts` (moved after review to `src/entities/checks/api/get-check-definitions-targeting-node-from-api.ts` and `src/entities/checks/domain/use-cases/get-node-check-definitions.ts`; research R4); add `src/entities/checks/ui/queries/get-node-check-definitions.query.ts` under the check query keys, with the branch and time-machine date, enabled only when the permission of T009 allows a run. Test first: a use-case test that a check definition without a target group is not returned and that no kind-count request is sent when no definition has a group. Depends on T004, T008, T009.
- [X] T014 [US2] Create `src/entities/checks/ui/node-checks-menu-section.tsx::NodeChecksMenuSection` (title "Checks", one `RunForNodeMenuItem` per definition, run with `targetNodeIds: [node.id]`, notifications "Check {definition} started for {node}." with "View task" and "Could not start check {definition}: {reason}"; hidden when the user cannot run or no definition lists the node; after review, also hidden on a branch whose schema has no `CoreCheckInstance` kind, and a disabled "Could not load checks" item when the list fails to load) and mount it after `NodeGeneratorsMenuSection` in `src/entities/nodes/object/ui/object-details/object-details-menu.tsx`. Test first in `node-checks-menu-section.test.tsx`, copied from the generator section test: items listed; runs for this node only; notifications; only the item that sent the request is disabled; global check absent; not-member item disabled with its tooltip; section hidden when check instances are denied on a non-default branch while the Generators section stays (FR-007, FR-008, FR-009, FR-010, FR-013, FR-014). Depends on T012, T013.

**Checkpoint**: US1 and US2 work on their own.

---

## Phase 5: User Story 3 - CI Pipeline tab actions say what they run (Priority: P3)

**Goal**: FR-016 to FR-021 (research R6). Independent of Phases 2 to 4.

**Independent Test**: quickstart scenario 7.

- [X] T015 [P] [US3] In `src/entities/diff/domain/rules/check.ts`, make `checkTypesRunBy` return the requested type alone and `checkTypesToRun` only remove duplicates (FR-016, FR-017). Test first: change the two pairing cases of `check.test.ts` (the one where `checkTypesToRun` drops `REPOSITORY` when `USER` is requested, and the one where `checkTypesRunBy("REPOSITORY")` returns both) and add `checkTypesRunBy("USER")` → `["USER"]`.
- [X] T016 [US3] In `src/entities/diff/ui/checks/checks-text.ts`, add one map, `RUN_TEXTS`, giving each scope's label, description and notification text (table of research R6: validator rows per kind and the repository tests type, the four groups; summary unchanged); it replaces `RUN_KIND_DESCRIPTIONS`, so neither the USER nor the REPOSITORY text says it runs the other, and it says for USER that the run covers the checks the branch affects and can remove results of checks it no longer selects (FR-018, FR-019); move the group descriptions there from `use-check-actions.tsx::CATEGORY_RUN_DESCRIPTIONS`, fixing the System text; change `bannerText` so it names the new label instead of "Run all in its menu". Test first: a `test.each` over every scope in `checks-text.test.ts`.
- [X] T017 [US3] Use the map of T016 in `src/entities/diff/ui/checks/use-check-actions.tsx` (`validatorActions`, `categoryActions`, their notifications) and fix the sentence in `src/entities/diff/ui/checks/validator-details.tsx` that names "Run all in its menu". Test first in `checks.test.tsx`: the System checks group action is available while a user validator runs; the user row reads "Run all user-defined checks" and its notification "Running all user-defined checks again."; the request sent is `[{checkType: "USER"}]` and the check definition run is not called (FR-021); a user validator offers "Run again" and "Retry N failed" and its checks a "Retry" or "Run again" button (FR-020); update the existing matches on "Run all". Depends on T015, T016.

---

## Phase 6: User Story 4 - Readable task names for check runs (Priority: P4)

- [X] T018 [P] [US4] In `src/entities/tasks/domain/model/workflow-labels.ts`, map `request-check-definition-run`, `trigger-check-definition-run` and `user-check-definition-validation` to "Checks", and keep `git-repository-trigger-user-checks` and `git-repository-user-checks-definition-trigger` (FR-022, FR-023). Test first in `src/entities/tasks/domain/rules/get-workflow-label.test.ts`.

---

## Phase 7: Test data and end-to-end tests (FR-024, US1, US2)

- [X] T019 [P] Add the targeted check to `backend/tests/fixtures/repos/infrahub-demo-edge/initial__main/` (research R7): `checks/check_device.py` (class `InfrahubCheckDevice`, logs an error only when the device has no platform), `checks/check_device.gql` (query on `InfraDevice` by name: name, role, platform; no circuits), and in `.infrahub.yml` a `queries` entry and a `check_definitions` entry with `targets: core_router`, `parameters: {name: name__value}` and `watch: {files: []}`. Follow the existing `backbone_link_redundancy` entry.
- [ ] T020 Add a fixture to `tests/e2e/conftest.py` that depends on `demo_edge_repo` and waits with `Deadline` until every member of `core_router` has a `CoreCheckInstance` of `check_device` on main (critique E3); use it in `tests/e2e/proposed-changes/test_proposed_changes_checks.py`. Run that module with `--pdb` and confirm its user-validator assertion still lists only `backbone_link_redundancy`; if the import's instances lack the subscription that `MEMBERS_WITHOUT_SUBSCRIPTION` reads, change the assertion to accept `check_device` and record why in research R7. Depends on T019.
- [X] T021 [US1] Write `tests/e2e/objects/test_check_definition_run.py` on throwaway branches: "All targets" refreshes `last_run_at` of every `core_router` member; "Selected targets" with two members refreshes only those; `backbone_link_redundancy` runs without a popover; for a read-only account, Run is disabled with its reason. Compare `last_run_at` before and after, not with the local clock. Depends on T011, T020.
- [ ] T022 [US2] Write `tests/e2e/objects/test_object_details_checks.py`: on `atl1-core1`, the Checks section lists "Run check_device", hovering shows the scope tooltip, choosing it shows "Check check_device started for atl1-core1." and only that member's instance changes; on `atl1-edge1` the item is disabled with the tooltip naming `core_router`; `backbone_link_redundancy` is absent; for a read-only account on a branch the section is hidden while Generators stays (wait for `getObjectPermissions_CoreCheckInstance`). Add one hover test for the generator scope tooltip to `tests/e2e/objects/test_object_details_generators.py`. Depends on T014, T020.

---

## Phase 8: Polish and cross-cutting

- [ ] T023 Follow the notification's link on a development stack (quickstart scenario 1, research R9): confirm that each member's result is reachable from the task it opens. The fallback is already in the code: on the definition's page, the notification opens the task in the definition's Tasks tab through `src/entities/definition-runs/ui/run-started-alert.tsx::useShowDefinitionRunStartedAlert`, as `GeneratorDefinitionRunButton` does. Following the link on a running stack has not been done.
- [X] T024 Document both Run actions for users with the `opsmill-product-writing-infrahub-docs` skill (constitution, Documentation Requirements): in `docs/docs/checks/run-check-definition.mdx`, add how to run a check definition from its page ("All targets", "Selected targets", a global check) and from a node's Actions menu (runs for that node only), the permissions each needs, and where to read the result (the task log). Stay on this branch; run its docs lint (`uv run invoke docs.lint`) and stop before its commit and pull request steps. Depends on T011, T014, T023.
- [X] T025 Add the changelog fragments with the `creating-changelog-entries` skill: `changelog/+check-definition-run-ui.added.md` (the Run button on a check definition's page, and at first also the Checks section of an object's Actions menu); `changelog/+run-for-object-tooltip.changed.md` (the Run items of the Generators section say that they run for that object only); `changelog/+generator-run-started-link.changed.md` (the link style of the notification after running a Generator from its definition page); and an edit of `changelog/+ci-pipeline-retry.added.md`, which now says what each group item and validator item of the CI Pipeline tab runs (after review, that fragment, which comes from the base branch, is back to its base text; `changelog/+ci-pipeline-group-run-labels.changed.md` and `changelog/+ci-pipeline-validator-run-labels.changed.md` cover the labels, `changelog/+object-actions-checks-section.added.md` the Checks section, and `changelog/+object-actions-generators-load-failed.changed.md` and `changelog/+object-actions-generators-permission-unknown.changed.md` the Generators section changes of FR-012). No fragment covers the task names or the end of the wait between user-defined and system checks.
- [ ] T026 Verify and record the output: `cd frontend && pnpm biome:fix && pnpm exec biome ci .`; `cd frontend/app && pnpm test entities/groups entities/generators entities/checks entities/diff entities/tasks entities/nodes shared/components/aria`; `cd frontend/app && pnpm knip` (the moved and renamed exports); `uv run pytest -c tests/e2e/pytest.ini tests/e2e/objects/test_check_definition_run.py tests/e2e/objects/test_object_details_checks.py tests/e2e/objects/test_object_details_generators.py tests/e2e/proposed-changes/test_proposed_changes_checks.py -s --pdb`; quickstart scenarios 1 to 8, including the VoiceOver step; `uv run invoke docs.lint`.

---

## Dependencies and execution order

- Phase 1 → Phase 2 → Phases 3 and 4. Phase 4 needs T009 (Phase 3) for the permission rule.
- Phase 5 (T015 to T017) and Phase 6 (T018) depend on nothing in Phases 2 to 4 and can run at any time after T001.
- Phase 7: T019 at any time; T020 after T019; T021 after T011 and T020; T022 after T014 and T020.
- Phase 8 last: T023, then T024 (docs), T025 (changelog), T026 (verification).

Within Phase 2: T002 → T004 → T005, T006 → T007; T003 alongside T002 and T004 (no shared file).

## Parallel opportunities

- T003 with T002 (packages/ui and a generator test).
- T008 with T009 (different files in `entities/checks/`).
- T015, T018 and T019 with any task of Phases 2 to 4.

## Implementation strategy

1. MVP: Phases 1, 2 and 3 (US1). Stop and validate with quickstart scenarios 1 to 4.
2. Add US2 (Phase 4), then US3 and US4 (Phases 5 and 6), each validated on its own.
3. Phase 7 end-to-end, then Phase 8.

## Phase 9: Convergence

- [X] T027 When the Check Instance permission request or the edit-default-branch permission request fails, treat the result as allowed in `frontend/app/src/entities/checks/ui/hooks/use-can-run-check-definitions.ts::useCanRunCheckDefinitions` instead of showing "Loading permissions..." with no end, and test it through the hook with a failing request per plan: R5 "Failed permission request" and data-model.md CheckRunPermission (contradicts)
- [X] T028 Send the Check Instance permission request in `frontend/app/src/entities/checks/ui/hooks/use-can-run-check-definitions.ts::useCanRunCheckDefinitions` only when the user is signed in, and correct the request count in plan.md Performance Goals if it still differs per plan: Performance Goals (partial)
- [X] T029 Use a member of `core_router`, such as `atl1-core1`, as the example of an available item in `docs/docs/checks/run-check-definition.mdx` "Run a check for one object" per T024 (partial)

## Phase 10: Convergence

- [X] T030 Keep a loaded Check Instance or edit-default-branch permission when a later refetch fails in `frontend/app/src/entities/checks/ui/hooks/use-can-run-check-definitions.ts::useCanRunCheckDefinitions`, and read a failed request as allowed only when no result was loaded per plan: R5 (contradicts)
- [X] T031 Correct plan.md Performance Goals to the three requests a signed-in user's Actions menu sends (the CheckInstance permission, `GetCheckDefinitionsTargetingNode` and `GetTargetGroupKindCountsForCoreCheckDefinition`) per plan: Performance Goals (partial)
