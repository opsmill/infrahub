# Research: Run user-defined checks from the UI

Three planning framings (smallest change, shared structure, tests first) were compared and merged; each decision
below was checked against the code on this branch.

## R1. One shared target-group popover

- **Decision**: extract `TargetGroupMemberSelectionForm` and a presentational `TargetGroupRunButton` from
  `entities/generators/ui/generator-definition-run-button.tsx` into `entities/groups/ui/`. Props: `copy` (labels and
  descriptions), `isPending`, `isDisabled`, `disabledReason`, `onRun(nodeIds?)`. Each entity keeps its mutation and
  the text of its notifications. A global check renders a plain button in `CheckDefinitionRunButton`, outside the
  shared popover.
- **Shared run parts (decision after code review)**: the run-started and run-not-started notifications
  (`run-started-alert.tsx`, `run-not-started-alert.tsx`), `DisabledRunButton` and `RunButtonLabel` are shared, and
  live in a separate entity, `entities/definition-runs/ui/`. Checks and generators both use them, and they are not
  about target groups, so they do not belong in `entities/groups/`.
- **Rationale**: the generator button is about 200 lines; a second copy would duplicate the popover, the member
  picker and its filter. Both popovers say "All targets" and "Selected targets" (user decision), so the copy differs
  only in the submit label and the descriptions.
- **Alternatives**: a separate popover for checks (smallest diff, about 40 lines duplicated; rejected because the two
  would drift).

## R2. Refactor before features, behind a characterization test

- **Decision**: the first commit adds `generator-definition-run-button.test.tsx`, which pins today's behavior: "All
  targets" sends no node IDs; "Selected targets" sends the chosen IDs and its submit is disabled while none is chosen;
  the button is disabled when signed out; the notification links to the task. The extraction commits must keep it
  passing unchanged.
- **Rationale**: no test covers this button today, and the refactor changes its structure.
- **Alternatives**: mixing refactor and feature commits (rejected: a regression would hide in a feature diff).

## R3. Tooltip on an enabled menu item

- **Decision**: add a boolean `showTooltipWhenEnabled` to `MenuItem` in
  `frontend/packages/ui/src/components/menu/menu.tsx::MenuItemWithTooltip`. The caller always passes `tooltip` (the
  scope message for a member, the not-member message otherwise). For an item that opts in, the tooltip is
  controlled: open when the pointer has hovered for the tooltip's delay (`onOpenChange`) or when the item has visible
  keyboard focus (`renderProps.isFocusVisible`). The item also carries the message as a screen-reader description
  (`<Text slot="description">` hidden visually), so the menu item element gets a real `aria-describedby`. Items that
  do not opt in behave as before (FR-015).
- **Rationale**: the tooltip trigger is an inner span outside the tab order, and keyboard focus lands on the menu
  item, so today's tooltip opens on hover only. React-aria also focuses an item on hover; using `isFocused` would
  open every tooltip the pointer crosses with no delay, so `isFocusVisible` keeps the delay for pointer users.
- **Alternatives**: a message prop `enabledTooltip` (rejected: the caller already chooses the message); a visible
  second line under the label (rejected by the user); `aria-description` (rejected: not yet widely supported).
- **Test location**: `frontend/packages/ui` has no test runner, only Storybook, so the test goes in
  `frontend/app/src/shared/components/aria/`, which already tests `@infrahub/ui` parts.

## R4. Where "definitions that target this node" lives

- **Decision**: each entity owns its request, use case and query. `entities/checks/` sends
  `GetCheckDefinitionsTargetingNode` (`checks/api/get-check-definitions-targeting-node-from-api.ts`, use case
  `checks/domain/use-cases/get-node-check-definitions.ts::getNodeCheckDefinitions`, query
  `checks/ui/queries/get-node-check-definitions.query.ts`). `entities/generators/` sends
  `GetGeneratorDefinitionsForNode` (`generators/api/get-generator-definitions-for-node-from-api.ts`, use case
  `getNodeGeneratorDefinitions`). `entities/groups/` keeps only the parts that take plain values: the kind-count
  request (`groups/api/get-target-group-kind-counts-from-api.ts`, moved from generators), the
  `NodeTargetingDefinition` model, the selection rule and
  `groups/domain/use-cases/filter-definitions-targeting-node.ts::filterDefinitionsTargetingNode`, which each
  entity's use case calls with its definitions and its kind. The kind is a plain string that only names the
  kind-count GraphQL operation. The selection rule drops a definition without a target group, which covers FR-009.
- **Rationale**: follows "A new feature's data need gets its own query" in
  `dev/knowledge/frontend/entities-structure.md`: each entity has its own query, no flag selects the kind, and the
  dependency goes one way. Checks and generators import groups; groups imports neither.
- **Layer table**: the use cases call `filterDefinitionsTargetingNode`, another entity's `domain/use-cases`
  function. The "Cross-Entity Imports" section of `entities-structure.md` allows importing another entity's
  `domain/` async functions; its layer table lists only the entity's own `api/`, `domain/model` and `rules` for a
  `domain/use-cases` file.
- **Alternatives**: groups owning the two documents and one use case that took a `definitionKind` (first version,
  replaced after review: the flag switched the kind a shared query selected, and groups imported the check and
  generator kinds while both imported groups); a copy of the selection logic in checks (rejected: duplication).
- **Operation names**: name the kind-count GraphQL operation per definition kind. Once checks send the same request,
  an end-to-end wait on the shared name `GetTargetGroupKindCounts` could match the wrong request. Update the two
  waits in `tests/e2e/objects/test_object_details_generators.py`.

## R5. Permission rule for check runs

- **Decision**: `checks/domain/rules/can-run-check-definitions.ts` returns `{ isAllowed, message }` from: signed in,
  whether the schema of the branch has the `CoreCheckInstance` kind (a branch lacks it until it is rebased, and a
  permission request for a missing kind fails, so the hook sends no permission request and the rule returns
  "Rebase this branch to bring it up to date with the default branch, then run checks."), the create and update
  decisions on `CoreCheckInstance` (from `useGetObjectPermissions`, which queries the branch
  the user views and refuses edits on a merged branch), whether the branch is the default branch, and
  `EDIT_DEFAULT_BRANCH` (from `useHasGlobalPermission`). A permission that has not loaded yet counts as denied.
- **Rationale**: mirrors `backend/infrahub/graphql/mutations/check_definition.py::CheckDefinitionRequestRun.mutate`
  and the default-branch check that applies to every mutation.
- **Failed permission request**: a failed request enables the action only when no result was loaded before. The
  GraphQL client throws on a failed request; `checks/ui/hooks/use-can-run-check-definitions.ts` keeps the query's
  loaded data when a later request fails. With no loaded data and a failed request, it passes the allow-all of
  `entities/permission/domain/rules/get-permission.ts::getPermission` (which keeps the denial on a merged branch)
  for Check Instance, and `true` for `edit_default_branch`. The backend still refuses the run and FR-004 shows its
  reason. The rule's table test and the hook's test include these cases so the behavior is deliberate (critique
  E2).
- **Alternatives**: the generator rule (`EDIT_DEFAULT_BRANCH` only; rejected: does not match the backend for
  checks); no rule (rejected by FR-005).

## R6. CI Pipeline tab labels

- **Decision**: one map in `entities/diff/ui/checks/checks-text.ts` gives each action's label, description and
  notification:

  | Scope | Label |
  |---|---|
  | `CoreArtifactValidator` row | "Run all" (runs that definition only; unchanged) |
  | `CoreGeneratorValidator` row | "Run all Generator checks" |
  | `CoreUserValidator` row | "Run all user-defined checks" |
  | `CoreRepositoryValidator` row | "Run all repository checks" |
  | Repository tests row (check type `TEST`) | "Run all repository tests" |
  | `CoreDataValidator` row | "Run data integrity check" |
  | `CoreSchemaValidator` row | "Run schema integrity check" |
  | Groups | "Run all artifact checks", "Run all Generator checks", "Run all user-defined checks", "Run all system checks" |
  | Summary | "Run all checks again" (unchanged) |

  Each check type runs alone: `entities/diff/domain/rules/check.ts::checkTypesToRun` only removes duplicates, and
  the function that mapped a type to the types it runs was removed. `checks-text.ts::RUN_TEXTS` replaces
  `RUN_KIND_DESCRIPTIONS` and the group descriptions of `use-check-actions.tsx`, so no description says that one
  type runs the other. The sentences "Run all in its menu runs it again" in `checks-text.ts::bannerText` and
  `validator-details.tsx`, which named a label that changed, name the new labels.
- **Rationale**: the backend of #12068 runs each check type alone (`proposed_change/tasks.py::repository_checks`
  takes `run_internal_checks` and `run_user_checks`). The user asked for the scope at every level. Today the user row
  notification says `Running all ${name} checks again.` with the definition's name, which names a scope the action
  does not run.
- **FR-020** held while the backend refused these runs: `use-check-actions.tsx` offered retry and check-card actions
  for artifact validators only. IFC-3781 replaces it, and the same file now offers them for user validators too.

## R7. Fixture check and end-to-end race

- **Decision**: add `check_device` to `backend/tests/fixtures/repos/infrahub-demo-edge/initial__main/`: a Python
  check that reports an error only when a device has no platform, a query on `InfraDevice` (name and platform; no
  circuits), and an `.infrahub.yml` entry with `targets: core_router`, `parameters: {name: name__value}` and
  `watch: {files: []}`. A new fixture in `tests/e2e/conftest.py`, which depends on `demo_edge_repo`, waits with
  `Deadline` until every member of `core_router` has a `CoreCheckInstance` of `check_device` on main. Only the new
  modules and `test_proposed_changes_checks.py` use it, so the other 14 modules that use `demo_edge_repo` do not wait
  (critique E3).
- **Rationale**:
  - Without `watch`, the definition has no fingerprint and runs in every proposed change
    (`DEFINITION_MISSING_FINGERPRINT`), which breaks the assertion in
    `tests/e2e/proposed-changes/test_proposed_changes_checks.py` that the user validators are exactly
    `["backbone_link_redundancy"]`.
  - `core_router`, because `tests/e2e/objects/test_artifact_definition.py` adds a device to `edge_router`.
  - The import runs the check on main asynchronously; a branch created before every member has a check instance
    starts with members that have none (`MEMBERS_WITHOUT_CHECK_INSTANCE`), which selects the check at random.
- **Verified in a local run with `--pdb`**: the import's run creates every `check_device` instance with one query
  group subscription, so a proposed change does not select `check_device`. The only user validator of
  `test_proposed_changes_checks.py` is `backbone_link_redundancy`, and its assertion stays unchanged.
- **Alternatives**: `edge_router` (rejected, see above); a separate fixture repository (rejected: heavier, and the
  developer demo data would not show the feature).

## R8. Test matrix (lowest level that proves each requirement)

| Requirement | Test | Level |
|---|---|---|
| FR-011, FR-015 | `shared/components/aria/menu-item-tooltip.test.tsx` | Component |
| FR-012 | `entities/generators/ui/node-generators-menu-section.test.tsx` (the scope tooltip, the pending item, the failed load, the failed edit-default-branch permission request) | Component |
| FR-012, FR-014 (failed-load item) | `entities/groups/ui/run-for-node-menu-section.test.tsx` | Component |
| Refactor guard | `entities/generators/ui/generator-definition-run-button.test.tsx` | Component |
| FR-009 | `entities/groups/domain/rules/select-definitions-targeting-node.test.ts` (global definition dropped) | Unit |
| FR-004 | `entities/checks/api/run-check-definition-from-api.test.ts`, `domain/use-cases/run-check-definition.test.ts` | API, unit |
| FR-005, FR-014 | `entities/checks/domain/rules/can-run-check-definitions.test.ts` | Unit |
| FR-001 to FR-006 | `entities/checks/ui/check-definition-run-button.test.tsx` | Component |
| FR-001, FR-003 | `entities/nodes/object/ui/object-details/action-buttons/details-buttons.test.tsx` (check definition with and without a target group; critique E1) | Component |
| FR-007 to FR-014 | `entities/checks/ui/node-checks-menu-section.test.tsx` | Component |
| FR-016, FR-017 | `entities/diff/domain/rules/check.test.ts` | Unit |
| FR-018, FR-019 | `entities/diff/ui/checks/checks-text.test.ts` | Unit |
| FR-016, FR-019 to FR-021 | `entities/diff/ui/checks/checks.test.tsx` | Component |
| FR-022, FR-023 | `entities/tasks/domain/rules/get-workflow-label.test.ts` | Unit |
| FR-024, US1, US2 | `tests/e2e/objects/test_check_definition_run.py`, `tests/e2e/objects/test_object_details_checks.py` | End to end |

Browser-runner notes: tooltips open after 200 ms and close after 300 ms, so tests use `initPointerTracking` and
close the tooltip at the end; keyboard focus uses `userEvent.keyboard("{ArrowDown}")`, not `.focus()`. A Vite
reload during a run drops `vi.mock` registrations (`dev/guides/frontend/writing-component-tests.md`).

## R9. Where the user reads the result of a run

- **Decision**: the success notification links to the run's task. Before the link target is final, follow it on a
  development stack and confirm that each member's result ("The check passed", or the failures, logged by
  `backend/infrahub/git/tasks.py::run_user_check`) is reachable from it. If the task of
  `request-check-definition-run` does not lead to the member results, link the definition-page notification to the
  definition's Tasks tab instead, as the generator definition button does (critique P1).
- **Link in the code**: on the definition's page, the notification already opens the run's task in the
  definition's Tasks tab, through `definition-runs/ui/run-started-alert.tsx::useShowDefinitionRunStartedAlert`, which the
  generator definition button also uses. Following the link on a development stack has not been done (T023).
- **Rationale**: `CoreCheckInstance` is not in the menu and a results view is out of scope, so the task log is the
  only place a user reads pass or fail.
- **Not in this work**: a run from a node's page is tagged with the check definition only, so it does not appear in
  the node's Tasks tab. Tagging the members is a backend change, added to
  [IFC-3781](https://opsmill.atlassian.net/browse/IFC-3781) (critique P2).
