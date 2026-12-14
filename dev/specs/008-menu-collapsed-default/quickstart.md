# Quickstart: validate collapsed-by-default menu groups

## 1. Automated tests

```bash
uv run pytest backend/tests/unit/menu backend/tests/component/menu -q
cd frontend/app && pnpm vitest run src/entities/navigation/ui/sidebar
```

Expected: all pass, including the new `collapsed` cases in the model tests and the sidebar tests.

## 2. Generated files are current

```bash
uv run invoke backend.validate-generated
uv run invoke docs.validate
git -C python_sdk diff --stat   # shows infrahub_sdk/protocols.py with the new attribute
```

## 3. Manual check in the UI

1. Start a dev stack and load a menu file with a nested group set to `collapsed: true`. See the example in [contracts/menu-file-and-api.md](contracts/menu-file-and-api.md).
2. Open the top-level item. The collapsed group shows only its label and chevron. The other groups are expanded.
3. Select the chevron, close the popover and open it again. The group is collapsed again.
4. Go to the list page of an item inside the collapsed group and open the top-level item. The group is expanded and the item is visible.
5. `curl -s localhost:8000/api/menu | jq '..|objects|select(.collapsed==true)|.identifier'` lists the group.

## 4. Upgrade adds the attribute to existing menu items

With `infrahub-testcontainers`, start the current release image, then load a menu file without the key. Switch to an image built from this branch and run `infrahub upgrade`. `GET /api/menu` returns `collapsed: false` on every item, and the UI shows every group expanded. This step verifies research R2.
