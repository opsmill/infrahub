# Research: Collapsed-by-default groups in the menu file

## R1. Where the setting lives

- **Decision**: Add a `collapsed` Boolean attribute (default `false`) to the `CoreMenu` generic in `backend/infrahub/core/schema/definitions/core/menu.py::generic_menu_item`. `CoreMenuItem` inherits it.
- **Rationale**: A menu file item is loaded as a `CoreMenuItem` node through `infrahub_sdk/spec/menu.py::InfrahubMenuFileData`, which validates each item against the server schema. An attribute on the node is the only way a menu file can carry a per-item value. No SDK file-model change is needed.
- **Alternatives considered**:
  - A depth rule in the frontend only. Rejected by the user: authors need per-group control.
  - A separate menu-level setting (`spec.collapsed_groups: [...]`). Rejected: the menu file has no menu-level node to store it on.

## R2. Upgrade of existing menu items

- **Decision**: No hand-written graph migration. `infrahub upgrade` calls `update_core_schema`, which diffs the core schema and runs the `node.attribute.add` schema migration (`backend/infrahub/core/migrations/__init__.py`, `NodeAttributeAddMigration`). That migration creates the attribute on existing nodes with the default value.
- **Rationale**: Commit `0a875a4dfe` added `required_permissions` to the same generic with no graph migration and no `GRAPH_VERSION` bump.
- **Risk**: inferred from code and history, not yet observed. `quickstart.md` step 4 verifies it with an upgrade from the current release image.

## R3. Fields copied by hand in the menu models

- **Decision**: Add `collapsed: bool = False` to `backend/infrahub/menu/models.py::MenuItem` and `MenuItemDefinition`, and copy it in `MenuItem.from_node`, `MenuItem.to_node`, `MenuItemDict.from_definition`, `MenuItemDefinition.to_node` and `MenuItemDefinition.from_node`.
- **Rationale**: These methods list fields one by one. `MenuItemDict.to_list` and `diff_attributes` use `model_dump`, so they pick up the field without a change. `MenuRepository.update_menu_item` sets changed attributes by name with `getattr(node, attr_name)`, which works because the field name matches the schema attribute name.
- **Built-in menu**: `backend/infrahub/menu/menu.py` does not set `collapsed`, so the default menu sync finds no difference on existing installs.

## R4. Generated files

- **Decision**: Regenerate with `uv run invoke backend.generate` (backend protocols and the SDK protocols), `uv run invoke schema.generate-jsonschema` (`schema/openapi.json`), the frontend REST types (`frontend/app/src/shared/api/rest/types.generated.ts`), and `uv run invoke docs.generate` (schema reference docs).
- **SDK submodule**: `_generate_protocols` writes `python_sdk/infrahub_sdk/protocols.py`, and `backend.validate-generated` runs `git -C python_sdk diff --exit-code`. The change therefore needs a commit in the `python_sdk` submodule. Per AGENTS.md, that commit must reach `opsmill/infrahub-sdk-python` before the pointer bump merges here. In this run the submodule commit stays local and is not pushed.

## R5. Frontend default expansion

- **Decision**: In `sidebar-menu-section-object.tsx`, replace `collectGroupIdentifiers` with a function that returns the identifiers of nested groups that either have `collapsed !== true` or hold the current page. Pass the result to `NavigationTree.defaultExpandedKeys`.
- **Rationale**: The tree is uncontrolled and mounts each time the popover opens, so `defaultExpandedKeys` gives FR-007 (start from the default on every open) without new state.
- **Current page match**: an item holds the current page when the pathname part of `item.path` equals `location.pathname`, or `location.pathname` starts with it followed by `/` (object detail pages such as `/objects/SdwanNtp/<id>`). The query string of `item.path` is ignored. A group is expanded when any descendant matches.
- **Alternatives considered**: a controlled `expandedKeys` state. Rejected: it adds state for no requirement, and FR-007 says choices are not remembered.

## R6. Where the key has no effect

- **Decision**: Accept and store `collapsed` on every item. Only nested groups in the object section read it.
- **Rationale**: The user chose to ignore it silently. A top-level object item opens a popover. The internal section uses submenus with no expanded state. Leaf items have nothing to collapse.

## R7. Base branch

- **Decision**: Build on the current worktree branch, which is cut from `stable`. Feature work normally targets `develop` (constitution, Git Workflow). The PR author picks the target when opening the PR. The diff touches only menu files and generated files, so a rebase onto `develop` is expected to be simple.
