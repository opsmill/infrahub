# Implement Report: Collapsed-by-default groups in the menu file

- **Status**: DONE
- **Spec dir**: `dev/specs/008-menu-collapsed-default`
- **Branch**: `mla/collapsable-menu-default-1azn3` (cut from `stable`, not pushed)
- **Base commit**: `9cd2ef68e6`
- **Head commit**: `7c35f5b24a` (before this report)
- **SDK submodule**: local commit `7c244a76` on branch `mla/menu-collapsed`, not pushed

## 1. Chunk ledger

| # | Chunk | Tasks | Outcome | Commit | Flagged upward |
|---|-------|-------|---------|--------|----------------|
| 1 | Phase 1: Setup | T001 | 1 ✅ | `ad976d542e` | Baseline green: 5 unit, 7 component, 11 frontend tests passed. |
| 2 | Phase 2: Foundational | T002–T006 | 5 ✅ | `6798094520`, submodule `7c244a76` | `backend/tests/protocols.py` also regenerates. `tsc --noEmit` has 176 errors before and after the change (none from it). |
| 3 | Phase 3: US1 | T007–T010 | 4 ✅ | `856e846336` | `MenuRepository.get_menu_db` reads only `Builtin` nodes, so the repository tests use that namespace. |
| 4 | Phase 4: US2 | T011–T012 | 2 ✅ | `f96910ddd5` | None. |
| 5 | Phase 5: US3 | T013–T015 | 3 ✅ | `812a2b7d93` | Removing `collapsed: true` from a menu file keeps the stored value (tested through `MenuFile.process`). The docs version note says "Infrahub 1.13", which is not confirmed. |
| 6 | Phase 6: Polish | T016–T019 | 4 ✅ | `93e5911255` | The upgrade check is a component test, not a manual step. |
| R | Review fixes | 3 fixes | 3 ✅ | `7c35f5b24a` | See section 5. |

## 2. Tasks not completed

None. All 19 tasks in `tasks.md` are `[X]`.

## 3. Local-pass evidence

| Test id | Type | Run command | Passed at | Environment | Verbatim pass line |
|---------|------|-------------|-----------|-------------|--------------------|
| `backend/tests/unit/menu/test_models.py::test_menu_item_dict_keeps_collapsed_from_definition` | unit | `uv run pytest backend/tests/unit/menu -q -v` | 2026-11-27T15:17:57Z | local | `PASSED` |
| `backend/tests/unit/menu/test_models.py::test_menu_item_to_list_includes_collapsed_for_parent_and_child` | unit | same | 2026-11-27T15:17:57Z | local | `PASSED` |
| `backend/tests/unit/menu/test_models.py::test_menu_item_diff_attributes_reports_only_collapsed` | unit | same | 2026-11-27T15:17:57Z | local | `PASSED` |
| `backend/tests/component/menu/test_repository.py::test_create_menu_stores_collapsed` | integration | `uv run pytest backend/tests/component/menu -v -p no:cacheprovider` | 2026-11-27T15:22:33Z | testcontainers | `PASSED` |
| `backend/tests/component/menu/test_repository.py::test_update_menu_applies_collapsed_change` | integration | same | 2026-11-27T15:22:33Z | testcontainers | `PASSED` |
| `backend/tests/component/menu/test_menu_file_reload.py::TestMenuFileReload::test_menu_reload_without_collapsed_keeps_stored_value` | integration | same | 2026-11-27T15:28:42Z | testcontainers (neo4j 2026.05.0-enterprise) | `PASSED [ 50%]` |
| `backend/tests/component/menu/test_legacy_schema.py::test_menu_item_dict_from_node_without_collapsed_attribute` | integration | `uv run pytest backend/tests/unit/menu backend/tests/component/menu backend/tests/component/cli/test_core_schema_diff.py -v -p no:cacheprovider` | 2026-11-27T15:47:26Z–15:51:12Z | testcontainers | `PASSED [ 54%]` |
| `backend/tests/component/menu/test_legacy_schema.py::test_menu_item_definition_from_node_without_collapsed_attribute` | integration | same | same | testcontainers | `PASSED [ 58%]` |
| `backend/tests/component/cli/test_core_schema_diff.py::TestCoreSchemaUpdateOnExistingMenuItems::test_update_core_schema_defaults_collapsed_to_false_on_existing_menu_items` | integration | same | same | testcontainers | `PASSED [100%]` |
| `sidebar-menu-section-object.test.tsx > groups with collapsed set` (5 tests: hides children / chevron shows children / nested stays collapsed / reopen collapses again / 15 links hidden) | unit (browser) | `cd frontend/app && pnpm vitest run src/entities/navigation/ui/sidebar --reporter=verbose` | 2026-11-27T15:19:29Z | vitest browser, chromium | `✓ \|chromium\| ...` per test |
| `sidebar-menu-section-object.test.tsx > collapsed groups holding the current page` (6 tests: list page / two nested groups / detail page / query string / outside page / prefix non-match) | unit (browser) | same | 2026-11-27T15:25:03Z | vitest browser, chromium | `✓ \|chromium\| ...` per test |
| same block, 3 tests: fragment / trailing slash on list page / trailing slash on detail page | unit (browser) | same | about 2026-11-27T15:52Z (exact time not captured) | vitest browser, chromium | `✓ \|chromium\| ... matches an item path that carries a fragment 35ms` and two more |

The latest full runs were `24 passed` for the backend (menu unit tests, menu component tests and `test_core_schema_diff.py`) and `Tests 25 passed (25)` for the frontend sidebar folder.

Each new test was observed failing before its implementation:
- The 5 US1 tests and the 4 US2 tests that check new behavior.
- The 3 path-normalization tests.
- The 2 tests for a schema without `collapsed`, which raised `AttributeError`.
- The upgrade test's stored-value assertion, checked with the migration step removed: `assert [] == [False]`.

## 4. Review findings

Review mode: dual review under the user's CLAUDE.md, run in parallel: one Opus subagent pass plus the Codex adversarial review. This is neither the `pr-review-toolkit` plugin nor `/code-review`.

| Severity | Found by | File | Summary | Status |
|----------|----------|------|---------|--------|
| high | Codex | `backend/infrahub/menu/models.py` | `from_node` reads `collapsed` unconditionally. A branch with the schema from before the upgrade (not rebased yet) would fail `GET /api/menu` and render no menu. | Fixed in `7c35f5b24a`, with a test that reproduced the error |
| medium | Opus | `backend/tests/component/cli/test_core_schema_diff.py` | The upgrade test's final assertion cannot fail, because missing values load as the schema default. | Fixed: a Cypher query checks the stored value, and the assertion fails when the migration is removed |
| medium | Codex, and Opus as low | `sidebar-menu-section-object.tsx` | A path with a trailing slash or a `#fragment` never matches the current page. | Fixed, with 3 tests |
| medium | Opus | `docs/docs/reference/menu.mdx` | The docs say "available from Infrahub 1.13", but the branch is cut from `stable`, where the next release would be 1.12.4. | Deferred: depends on the target branch |
| low | Opus | `sidebar-menu-section-object.tsx` | A menu entry for a generic kind does not open its group on a node's detail page, because the detail URL uses the concrete kind. | Deferred |
| low | Opus | `backend/infrahub/menu/repository.py` | The built-in menu sync resets `collapsed` on `Builtin*` groups at startup. Labels and icons already behave this way. | Deferred: docs could mention it |
| low | Opus | `sidebar-menu-section-object.test.tsx` | The 15-links test repeats the "hides children" test. | Deferred |
| low | Opus | `sidebar-menu-section-object.test.tsx` | The prefix non-match test would also pass with no matching at all. It is still useful against a naive `startsWith`. | Deferred |

## 5. Autonomous decisions

- **Ticket hook:** skipped the `speckit-git-feature` hook because there is no ticket. Work stayed on the existing worktree branch.
- **`.gitignore`:** the user's existing `.gitignore` change was treated as expected. Every commit used explicit paths, so it stays uncommitted.
- **Review mode:** the user's CLAUDE.md rule (Opus pass plus Codex) replaced `/code-review`. The status line reports `fallback` because the enum has no value for this mode. It is a full dual review, not a reduced one.
- **Fixed findings:** the Codex high finding and both medium code findings were fixed. The version note was left for the user.
- **Core schema change:** made on the user's instruction ("just let it rip"). The AGENTS.md "Ask first" step with the frontend owner (Bilal) has not happened, and the Slack draft has not been sent.

## 6. Suggested next steps

1. Send the Slack message to Bilal about the core schema change.
2. Decide the target branch. Feature work normally targets `develop`. If it does, rebase onto `develop` and keep "1.13" in the docs. If it targets `stable`, change the version note.
3. Push `python_sdk` branch `mla/menu-collapsed` and open the SDK PR against `infrahub-develop` (or `stable`). Only then open this PR, because the submodule pointer must reference an upstream commit.
4. Decide on the deferred low findings, especially a docs note for generic-kind menu entries.
5. Run `/pre-ci` before pushing.

## Erratum (2026-11-30)

This report records the state at commit `228b6a9089`. These changes came later:

- **Target branch:** the PR targets `stable` ([#11800](https://github.com/opsmill/infrahub/pull/11800)), so `docs/docs/reference/menu.mdx` names Infrahub 1.12.6, not 1.13. 1.12.5 was released on 2026-12-02, before the PR merged on 2026-12-07.
- **`/pre-ci` fixes (`fd4e8dc75f`):** the path-matching fix added one TypeScript error, and Betterer counted 168 issues instead of 167. A `?? ""` fallback fixed it. T004 missed `schema/schema.graphql` and the frontend GraphQL types, so both were regenerated.
- **Generic-kind entries:** the low finding on generic kinds is now documented, not fixed. `nested-menus.mdx` and the changelog fragment no longer say the group holding the current page "always opens". They state that a node's detail page opens the group only when the item's `kind` is the node's own kind.
- **Branches created before the upgrade:** the PR review found that a menu item created on a branch before the upgrade has no `collapsed` attribute after that branch merges without a rebase. A component test confirmed it: the stored value is missing, and setting `collapsed: true` later is lost without an error. A rebase before the merge adds the attribute, which `test_core_schema_diff.py::TestCoreSchemaUpdateOnMenuItemsCreatedOnABranch` checks. The user chose to document the merge without a rebase rather than force a rebase with a `GRAPH_VERSION` bump, so `menu.mdx` now tells readers to rebase such branches before merging them.
- **Typing:** `test_legacy_schema.py` no longer uses `# type: ignore`. It loads the node through `NodeManager.get_one` with the `CoreMenuItem` protocol.

## Erratum (2026-12-02)

The PR review on [#11800](https://github.com/opsmill/infrahub/pull/11800) changed the tests and the path matching:

- **Tests removed:** both tests in `test_core_schema_diff.py` and `test_menu_file_reload.py`. The reviewer said they test `update_core_schema` and the SDK upsert, which existing tests cover. The rebase test named in the erratum above is gone with them.
- **`test_legacy_schema.py`:** one test now builds the menu item in memory without `load_schema_to_db`. It still fails with `AttributeError` when the guard is removed.
- **`test_repository.py`:** the two `collapsed` tests are now `TestMenuCollapsed`, which creates the menu once in a class-scoped fixture.
- **Path matching:** the sidebar uses `matchPath` from React Router instead of a hand-written matcher.
