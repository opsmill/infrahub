# Data Model: Collapsed-by-default groups in the menu file

## CoreMenu (generic) and CoreMenuItem (node)

One new attribute on `CoreMenu`, inherited by `CoreMenuItem`:

| Attribute | Kind | Optional | Default | Order weight | Description |
|-----------|------|----------|---------|--------------|-------------|
| `collapsed` | Boolean | no (has default) | `false` | 9000 | Whether a nested group starts collapsed in the object menu |

- Not `read_only`: menu files and the API can set it.
- Branch-aware like every other menu attribute. Merge follows standard attribute merge rules.
- Existing nodes receive `false` through the `node.attribute.add` schema migration on upgrade (research R2).

## Menu API models (`backend/infrahub/menu/models.py`)

| Model | Change |
|-------|--------|
| `MenuItem` | `collapsed: bool = False` with a description. Inherited by `MenuItemDict` and `MenuItemList`. |
| `MenuItemDefinition` | `collapsed: bool = False` |

The `GET /api/menu` response therefore includes `collapsed` on every item at every depth.

## Validation rules

- `collapsed` accepts only Boolean values. Schema validation rejects anything else when the menu file loads.
- No validation on where the key appears (FR-008).

## State

The frontend keeps no new state. The expanded groups at popover open are computed from `collapsed` and the current location. The user changes them with the chevron until the popover closes.
