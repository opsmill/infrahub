# Tasks: Collapsed-by-default groups in the menu file

**Input**: Design documents from `dev/specs/008-menu-collapsed-default/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/menu-file-and-api.md](contracts/menu-file-and-api.md), [quickstart.md](quickstart.md)

**Tests**: Included. AGENTS.md requires tests for new functionality, and the plan names them.

**Format**: `- [ ] [ID] [P?] [Story?] Description`. `[P]` means the task touches different files and does not depend on an unfinished task.

---

## Phase 1: Setup

- [X] T001 Confirm the worktree can run the backend menu tests and frontend sidebar tests before any change: `uv run pytest backend/tests/unit/menu -q` and `cd frontend/app && pnpm vitest run src/entities/navigation/ui/sidebar`. If `import infrahub_sdk` fails, run `uv sync --all-groups --reinstall-package infrahub-server`. Record the baseline result.

---

## Phase 2: Foundational (blocks all stories)

- [X] T002 Add the `collapsed` attribute to `generic_menu_item` in `backend/infrahub/core/schema/definitions/core/menu.py`: `Attr(name="collapsed", kind="Boolean", description="Whether the menu item starts collapsed when it is a nested group in the object menu", default_value=False, order_weight=9000)`. Not optional in the sense of nullable (it has a default), not `read_only`.
- [X] T003 Add `collapsed: bool = Field(default=False, description="Whether the group starts collapsed in the object menu")` to `MenuItem` and `collapsed: bool = False` to `MenuItemDefinition` in `backend/infrahub/menu/models.py`. Copy the field in `MenuItem.from_node` (`obj.collapsed.value`), `MenuItem.to_node` (`collapsed=self.collapsed`), `MenuItemDict.from_definition` (`collapsed=definition.collapsed`), `MenuItemDefinition.to_node` and `MenuItemDefinition.from_node`. Depends on T002.
- [X] T004 Regenerate the generated files: `uv run invoke backend.generate` (writes `backend/infrahub/core/protocols.py` and `python_sdk/infrahub_sdk/protocols.py`), `uv run invoke schema.generate-jsonschema` (writes `schema/openapi.json`), the frontend REST types in `frontend/app/src/shared/api/rest/types.generated.ts` (find the script in `frontend/app/package.json` that runs `openapi-typescript` on `schema/openapi.json`), and `uv run invoke docs.generate`. Check that `MenuItemList` in the TS types has `collapsed`. Depends on T003.
- [X] T005 Commit `python_sdk/infrahub_sdk/protocols.py` inside the `python_sdk` submodule on a local branch named `mla/menu-collapsed`, with message `feat: add collapsed attribute to CoreMenu protocols`. Do not push. Then stage the submodule pointer in the main repository. Depends on T004.
- [X] T006 [P] Add `collapsed: false` to `generateMenuItem` in `frontend/app/tests/fake/menu.ts` so the fake item matches the regenerated type. Depends on T004.

**Checkpoint**: `GET /api/menu` returns `collapsed` on every item. The UI is unchanged.

---

## Phase 3: User Story 1 - Menu author marks a group as collapsed (P1)

**Goal**: A nested group with `collapsed: true` starts collapsed when the user opens its top-level item.

**Independent test**: Render the object section with one collapsed group and one normal group, open the top-level item, and check which children are visible.

### Tests

- [X] T007 [P] [US1] In `backend/tests/unit/menu/test_models.py`, add tests showing that `MenuItemDict.from_definition` keeps `collapsed=True`, that `to_list()` output includes `collapsed` for parent and child, and that `diff_attributes` reports `{"collapsed": True}` when only that field changes.
- [X] T008 [P] [US1] In `backend/tests/component/menu/test_repository.py`, add a test that creates a menu with `MenuRepository.create_menu` from `MenuItemDefinition`s where a child group has `collapsed=True`, reads it back with `get_menu()`, and asserts `collapsed` is `True` on that group and `False` on the others in `to_rest()`. Add a second case where `update_menu` changes `collapsed` from `True` to `False` and the stored value follows.
- [X] T009 [P] [US1] In `frontend/app/src/entities/navigation/ui/sidebar/sidebar-menu-section-object.test.tsx`, add tests:
  - a nested group with `collapsed: true` hides its children when the top-level item opens, and a sibling group without it shows its children;
  - selecting the chevron on the collapsed group shows its children;
  - a collapsed group inside an expanded collapsed group stays collapsed after the outer group expands;
  - closing and reopening the popover collapses the group again;
  - a fixture group with 15 children set to `collapsed: true` shows none of the 15 links (SC-001).
  Follow the GIVEN/WHEN/THEN style already in the file.

### Implementation

- [X] T010 [US1] In `frontend/app/src/entities/navigation/ui/sidebar/sidebar-menu-section-object.tsx`, replace `collectGroupIdentifiers` with `getDefaultExpandedKeys(items, pathname)`. For now it returns the identifiers of groups (items with children) where `collapsed !== true`, recursing into all children regardless of the parent's state. Pass its result to `NavigationTree.defaultExpandedKeys` in `ObjectGroup`. Treat a missing `collapsed` as expanded. Make T009 pass.

**Checkpoint**: US1 works without US2.

---

## Phase 4: User Story 2 - The group that holds the current page opens (P2)

**Goal**: Groups that hold the current page are expanded even when `collapsed: true`.

**Independent test**: Set the router location to an item inside a collapsed group, open the top-level item, and check that the item link is visible.

### Tests

- [X] T011 [P] [US2] In `sidebar-menu-section-object.test.tsx`, add tests:
  - on the list page of an item inside a collapsed group, the group is expanded when the popover opens;
  - with two nested collapsed groups above the current page, both are expanded;
  - on an object detail page (`/objects/<Kind>/<id>`) of an item inside a collapsed group, the group is expanded;
  - an item path with a query string (`/objects/X?filter=1`) still matches the `/objects/X` page;
  - on a page outside every collapsed group, collapsed groups stay collapsed;
  - `/objects/SdwanNtpServer` does not match an item with path `/objects/SdwanNtp`.
  Set the location with `window.history.pushState` before rendering, or the router helper the test file already uses.

### Implementation

- [X] T012 [US2] In `sidebar-menu-section-object.tsx`, extend `getDefaultExpandedKeys` so a group is also expanded when any descendant item's path matches the current pathname. Match: take the pathname part of `item.path` (before `?`). It matches when it equals `location.pathname`, or when `location.pathname` starts with it followed by `/`. Read `location.pathname` from the `useLocation()` call already in `ObjectGroup`. Make T011 pass.

**Checkpoint**: US1 and US2 both pass.

---

## Phase 5: User Story 3 - Menu author learns about the key from the docs (P3)

**Goal**: Authors can find `collapsed` in the docs.

- [X] T013 [US3] Find out what a menu load does when `collapsed: true` is removed from a file (critique P4). Write a component test in `backend/tests/component/menu/` that loads a menu item with `collapsed: true` through the same path a menu file uses, which is an upsert of `CoreMenuItem`. Use the SDK client fixture with `infrahub_sdk.spec.menu.MenuFile` if the component tests provide one. Otherwise use the `CoreMenuItemUpsert` GraphQL mutation. Then upsert the same item again without `collapsed` and assert the stored value that results. Record the result for T014.
- [X] T014 [P] [US3] In `docs/docs/reference/menu.mdx`, add a row to the key table: `collapsed | boolean | when `true`, a nested group starts collapsed in the menu; has no effect on top-level items, items without children, or the internal section; default `false` | :x:`. Add a note naming the release that adds the key (check `pyproject.toml` for the next version). If T013 shows that removing the key keeps the value, add a sentence telling authors to set `collapsed: false` to undo it.
- [X] T015 [P] [US3] In `docs/docs/menu/nested-menus.mdx`, update the passage that says each group is expanded and can be collapsed with the arrow. State that groups are expanded unless the menu file sets `collapsed: true`, that the group holding the current page always opens, and give a short YAML example. Run `uv run invoke docs.lint`.

---

## Phase 6: Polish & Cross-Cutting

- [X] T016 Add the changelog fragment `changelog/+menu-collapsed.added.md` using the `creating-changelog-entries` skill. Content: menu files accept `collapsed: true` on a nested group so it starts collapsed in the object menu, and the group holding the current page still opens.
- [X] T017 Try the upgrade check (critique E6). Look in `backend/tests/component/` for an existing test that runs the core schema update (`update_core_schema`) on a database whose schema lacks an attribute. If the harness supports it, add a test that creates a `CoreMenuItem` without `collapsed`, runs the update, and asserts `collapsed.value is False`. If it does not, leave quickstart step 4 as a manual check and say so in the report.
- [X] T018 Run the formatters and linters: `uv run invoke format`, `uv run invoke lint`, `cd frontend && pnpm biome:fix`, `uv run invoke backend.validate-generated`, `uv run invoke docs.validate`. Fix the failures.
- [X] T019 Run the full validation from `quickstart.md` steps 1 and 2. Record the results in the implement report.

---

## Dependencies

- T001 → T002 → T003 → T004 → (T005, T006)
- Phase 3 (US1) depends on Phase 2. T007, T008 and T009 can run in parallel. T010 depends on T006 and T009.
- Phase 4 (US2) depends on T010, because it extends the same function.
- Phase 5 (US3): T013 depends on T003. T014 depends on T013. T015 is independent.
- Phase 6 runs last.

## Parallel Examples

- After T004: T005, T006, T007 and T008 together.
- US1: T007 (backend unit), T008 (backend component) and T009 (frontend tests).
- US3: T015 while T013 runs.

## Implementation Strategy

1. Phases 1 and 2 add the attribute and regenerate files. No visible change.
2. Phase 3 (US1) is the smallest version that delivers the request.
3. Phase 4 (US2) keeps the current page visible.
4. Phases 5 and 6 cover docs, changelog and checks.
