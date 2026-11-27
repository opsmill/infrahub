# Implementation Plan: Collapsed-by-default groups in the menu file

**Branch**: `mla/collapsable-menu-default-1azn3` | **Date**: 2026-11-27 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `dev/specs/008-menu-collapsed-default/spec.md`

## Summary

Menu authors set `collapsed: true` on a nested group in a menu file so it starts collapsed in the object menu popover. The plan adds a `collapsed` Boolean (default `false`) to the `CoreMenu` core schema generic and copies it through the menu API models, so `GET /api/menu` returns it. In the frontend, the popover's tree computes its initially expanded groups from that value, plus every group that holds the current page. Docs, generated files and a changelog fragment complete the change.

## Technical Context

**Language/Version**: Python 3.14 (backend), TypeScript 6 / React 19 (frontend)

**Primary Dependencies**: FastAPI, Pydantic 2, react-aria-components (`NavigationTree`)

**Storage**: Neo4j via the core schema. One new attribute on existing `CoreMenuItem` nodes.

**Testing**: pytest (`backend/tests/unit/menu`, `backend/tests/component/menu`), Vitest browser tests (`sidebar-menu-section-object.test.tsx`)

**Target Platform**: Infrahub server and web UI

**Project Type**: Web application (backend + frontend)

**Performance Goals**: No measurable change. One more Boolean per menu item in a single query that already prefetches menu items.

**Constraints**: Additive API change. Existing menu files and existing menu items must behave as today.

**Scale/Scope**: About 10 files changed by hand, plus generated files and one submodule file.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
|-----------|--------|-------|
| I. Schema-Driven Integrity | Pass | The attribute is defined in the core schema. Generated files are regenerated, not edited. The upgrade relies on the `node.attribute.add` schema migration (research R2), which quickstart step 4 verifies. |
| II. Branch-Safe by Default | Pass | Standard node attribute. It follows branch, merge and temporal rules with no custom queries. |
| III. Type Safety & Explicit Contracts | Pass | Typed Pydantic field. The OpenAPI schema and TS types are regenerated. |
| IV. Test Discipline | Pass | Backend model and API tests plus frontend tests for each acceptance scenario. |
| V. Query Performance | Pass | No new queries. |
| VI. Security & Input Boundaries | Pass | Schema validation enforces the Boolean type. No permission change. |
| VII. Simplicity | Pass | One attribute, no new frontend state (research R5). |
| Ask First: database schema change | Flagged | A core schema attribute counts as "Ask first" in AGENTS.md. The user approved building it locally. Approval from the frontend owner (Bilal) is still to be requested before the PR. |
| Submodule rule | Flagged | The SDK `protocols.py` regenerates in `python_sdk`. The submodule commit must land upstream before this pointer bump merges (research R4). It stays local in this run. |

Post-design re-check: no new violations.

## Project Structure

### Documentation (this feature)

```text
dev/specs/008-menu-collapsed-default/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/menu-file-and-api.md
└── tasks.md
```

### Source Code (repository root)

```text
backend/infrahub/core/schema/definitions/core/menu.py   # new `collapsed` attribute
backend/infrahub/menu/models.py                         # field on MenuItem, MenuItemDefinition; copied in from_node/to_node/from_definition
backend/tests/unit/menu/test_models.py                  # field round trip and to_list output
backend/tests/component/menu/test_repository.py         # repository create/update keeps `collapsed`; menu output includes it
frontend/app/src/entities/navigation/ui/sidebar/sidebar-menu-section-object.tsx       # default expanded keys
frontend/app/src/entities/navigation/ui/sidebar/sidebar-menu-section-object.test.tsx  # scenarios from US1, US2
frontend/app/tests/fake/menu.ts                         # `collapsed: false` in the fake item
docs/docs/reference/menu.mdx                            # key table row
docs/docs/menu/nested-menus.mdx                         # behavior of groups
changelog/+menu-collapsed.added.md                      # fragment
# generated: backend/infrahub/core/protocols.py, python_sdk/infrahub_sdk/protocols.py,
#            schema/openapi.json, frontend/app/src/shared/api/rest/types.generated.ts,
#            docs/docs/reference/schema/*
```

**Structure Decision**: Existing backend and frontend layout. No new modules.

## Design Notes

- **Field order weight**: `9000`, after `section` (`8000`).
- **Frontend function**: `getDefaultExpandedKeys(items, pathname)` walks the tree. A group is expanded when it is not `collapsed`, or when any descendant's path matches the current pathname (research R5). The function stays in the component file because only this component uses it.
- **Path match**: compare `location.pathname` with the pathname part of `item.path`, as an exact match or as a prefix followed by `/`.
- **Built-in menu**: unchanged. `backend/infrahub/menu/menu.py` does not set the field.
- **Older servers**: the frontend treats any value except `true` as expanded, so a missing field behaves as `false`.
- **Removing the key from a file** (critique P4): a component test loads a menu item with `collapsed: true`, upserts it again without the key, and records the stored value. The docs state the observed behavior. If the value stays `true`, the docs tell authors to set `collapsed: false`.
- **Upgrade check** (critique E6): try a component test that runs the core schema update on a database holding a menu item created without the attribute. If the harness cannot do that, quickstart step 4 stays a manual check and the report marks it as not run.
- **Path matching tests** (critique E2): include an item path with a query string.
- **Docs version note** (critique P5): the reference row says the key is available from the release that ships it.
- **SDK submodule** (critique E8): separate task and commit in `python_sdk`, listed as a PR dependency.

## Complexity Tracking

No violations that need justification.
