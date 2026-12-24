# Data model: Owner and source metadata (Community side), storage option E

The backend team named the vertex of sets `LineageSet`, with the edges `HAS_LINEAGE_SET` and `HAS_TARGET_LINEAGE_SET`, on 2026-12-01. The other names of labels, edge types and attributes are proposals. The API review and the engineering review fix them ([research.md](research.md), R-22).

## Graph structure

### Vertices

| Vertex | Status | Properties | Branch data |
|---|---|---|---|
| `Node` | existing | as today | as today |
| `Attribute` | existing | as today | as today |
| `LineageSet` (`OwnerSet` before 2026-12-01) | new | `attribute`, or `identifier` and `direction`, or none | none |
| `NoOwner` | new, one shared vertex. The upgrade and the first start of a new database create it | `uuid: "no-owner"` | none |

Key of a `LineageSet`:

| Set | Reached by | Key |
|---|---|---|
| Owners and sources of a relationship field of a node | `HAS_LINEAGE_SET` from the node | `identifier` and `direction` of the relationship |
| Owners that a profile or template gives to its nodes | `HAS_TARGET_LINEAGE_SET` from the profile or template | no key |
| Owners that a profile or template gives to an attribute | `HAS_TARGET_LINEAGE_SET` | `attribute` |
| Owners that a profile or template gives to a relationship field | `HAS_TARGET_LINEAGE_SET` | `identifier` and `direction` |

- Infrahub creates a `LineageSet` at the first owner or the first "no owner" of the set. Since 2026-12-01, the first source of a relationship field also creates the `LineageSet` of the field. Since 2026-12-11, the first "no source" also creates it (PD-19).
- A write first reuses a vertex with the same key under the same node, created by any branch.
- When the set goes back to inherit, its edges close and the vertex stays.

### Edges

All edges below carry the branch and time properties of Infrahub edges (`branch`, `branch_level`, `status`, `from`, `to`). No edge has another property.

| Edge | From | To | Status | Meaning |
|---|---|---|---|---|
| `HAS_OWNER` | `Attribute` | owner `Node` | existing, now several | Own owners of an attribute |
| `HAS_OWNER` | `Node` | owner `Node` | new use | Own owners of a node |
| `HAS_OWNER` | `LineageSet` | owner `Node` | new | Owners of the set |
| `HAS_OWNER` | `Node`, `Attribute`, `LineageSet` | `NoOwner` | new | The holder is set to "no owner". Decision of 2026-11-27: this was a separate `HAS_NO_OWNER` edge type before |
| `HAS_LINEAGE_SET` | `Node` | `LineageSet` | new | Owners and sources of one relationship of a node |
| `HAS_TARGET_LINEAGE_SET` | `Node` (profile or template) | `LineageSet` | new | Owners that it gives |
| `HAS_OWNER_SOURCE` | `Node`, `Attribute`, `LineageSet` | template `Node` | new | The owners are a copy from this template |
| `HAS_SOURCE` | `Node` | source `Node` | new use | Sources of a node |
| `HAS_SOURCE` | `Attribute` | source `Node` | existing, now several (decision of 2026-12-01) | Sources of an attribute. The single source of today is one of them |
| `HAS_SOURCE` | `LineageSet` of a relationship field | source `Node` | new (decision of 2026-12-01) | Sources of a relationship field |
| `HAS_OWNER` | `Relationship` | `Node` | existing. The upgrade closes these edges on every branch, and no write creates new ones (decision of 2026-12-01, D-9) | Owner of one link before the upgrade |
| `HAS_SOURCE` | `Relationship` | `Node` | existing, unchanged | Source of one link |

No two owner edges from a node vertex end at the same vertex, because the owners of fields and the given owners start at a `LineageSet`. Two edges of different types can end at the same vertex: for example, one account group can be an owner and a source of the same node, with a `HAS_OWNER` edge and a `HAS_SOURCE` edge.

### Owner state of a holder

A holder is a node vertex, an attribute vertex or a `LineageSet` vertex.

| Active edges of the holder | State |
|---|---|
| none | inherit |
| only a `HAS_OWNER` edge to `NoOwner` | no owner |
| one or more `HAS_OWNER` edges to owners | those owners. They win over an edge to `NoOwner` that a merge leaves active |
| `HAS_OWNER` edges and `HAS_OWNER_SOURCE` | template copy: the state reads as inherit, with the origin "template" |

State changes:

| From | Input | To | Edges |
|---|---|---|---|
| any | key left out | same | no change |
| any | list of owners | own owners | close the edge to `NoOwner` and `HAS_OWNER_SOURCE`, close removed owners, add new owners |
| any | `[]` | no owner | close all `HAS_OWNER` and `HAS_OWNER_SOURCE`, add a `HAS_OWNER` edge to `NoOwner` |
| any | `null` | inherit | close all `HAS_OWNER` and `HAS_OWNER_SOURCE` |
| new node | created from a template that gives owners | template copy | add `HAS_OWNER` and `HAS_OWNER_SOURCE` |

Since 2026-12-11, the sources of an attribute or a relationship field have three states too: inherit the sources of the node, own sources, or no source (FR-055). No `HAS_SOURCE` edge is inherit. How Infrahub stores "no source" is not decided (PD-19). The sources of a node have no state.

A write on a branch hides each owner edge that the branch inherits with a `deleted` edge, also when the branch has its own edge to the same owner.

### Indexes

| Index | Status |
|---|---|
| `owner_branch` on `HAS_OWNER(branch)` | existing in `core/graph/index.py` |
| `source_branch` on `HAS_SOURCE(branch)` | existing |
| `owner_source_branch`, `lineage_set_branch` and `target_lineage_set_branch` on `HAS_OWNER_SOURCE(branch)`, `HAS_LINEAGE_SET(branch)` and `HAS_TARGET_LINEAGE_SET(branch)` | new. The diff and the merge of owners read these edges by branch. They need no migration: the server creates each missing index of `core/graph/index.py` when it starts. Decision of 2026-11-27: "no owner" is a `HAS_OWNER` edge, so `owner_branch` serves it, and the index `no_owner_branch` that the spike measured is removed |
| `owner_source_from`, `owner_source_to`, `lineage_set_from`, `lineage_set_to`, `target_lineage_set_from` and `target_lineage_set_to` on `from` and `to` of `HAS_OWNER_SOURCE`, `HAS_LINEAGE_SET` and `HAS_TARGET_LINEAGE_SET` | new. The change count of a diff window on `develop` reads each edge type through a `from` index and a `to` index. They need no migration |
| An index for the lookup of a `LineageSet` by key | none. The spike decided that the lookup needs no index ([measurements.md](measurements.md)) |

### Graph migrations

The numbers are the next free numbers when the work starts. Since 2026-12-03, one graph migration, `m087`, runs the 4 steps of the owners and the sources in the same order, because these steps are not released and serve one upgrade. Since 2026-12-17, the numbers are `m087` and `m088`, because `develop` added its own `m085` and `m086`.

| Migration | Requirement |
|---|---|
| `m087` step 1: hide the attribute owner of the default branch that a branch replaced, and the global owner of a branch-local attribute of a branch-agnostic node that the default branch replaced. It runs before step 2, so a branch that replaced an account group with a repository reads as inherit | FR-037 |
| `m087` step 2: close the `HAS_OWNER` edges from attributes to repositories, on every branch, and add a `deleted` edge on each branch that still reads a closed edge of the default branch, and on the global branch for a closed global edge that a branch still reads | FR-036 |
| `m087` step 3: create the `NoOwner` vertex, so that two first "no owner" writes at the same time cannot each create one | none |
| `m087` step 4: close the `HAS_OWNER` edges from `Relationship` vertices on every branch, delete nothing and print the number of closed edges (decision of 2026-12-01, T158) | FR-036, D-9 |
| `m088`: set `applies_to = all_objects` on every object permission and recompute its human-friendly ID. It runs on the default branch at the upgrade, and on each other branch after the rebase of that branch | FR-047 |

The kind migration is not a graph migration, but it must change: it must keep one edge for each edge type between the node and each other vertex, and copy the owner and source edges that start at the node ([research.md](research.md), R-11).

## Resolution order

Owners that apply to a node (FR-004):

1. The own state of the node: own owners, or no owner.
2. Its profiles, by profile priority: the first profile that gives owners to its nodes.
3. The template copy on the node.
4. Its parent: the peer of the Parent relationship, else the hierarchy parent. Then the same order on the parent.

Owners that apply to a field (FR-005):

1. The own state of the field.
2. The owners that its profiles give to the field, by profile priority.
3. The template copy on the field.
4. The owners that apply to its node.

A deleted owner stays in the list with `is_deleted: true` and does not count as an owner (FR-008).

## Core schema changes

### `CoreObjectPermission` (changed)

| Attribute | Type | Default | Note |
|---|---|---|---|
| `namespace`, `name`, `action`, `decision` | as today | as today | `action` gets one new value: the action for changing owners |
| `applies_to` | Text enum | `all_objects` | `all_objects`, `owned_objects`, `objects_without_owners` |

- The human-friendly ID and the uniqueness constraint include `applies_to`.
- The display label adds `applies_to` only when it is not `all_objects`.
- Community accepts only `all_objects`, and refuses the action for changing owners.

### `CoreGlobalPermission` (changed)

- `action` gets one new choice: manage ownership. Community refuses to save it.

### Configuration

- One new setting on `SecuritySettings`: the account group tree, off by default.

## Domain model (Python)

| Type | Module | Fields |
|---|---|---|
| `OwnerState` | `core/ownership/models.py` | `INHERIT`, `OWNERS`, `NO_OWNER` |
| `OwnerOrigin` | same | `SELF`, `PROFILE`, `TEMPLATE`, `PARENT`, `OBJECT` |
| `HolderVertex` | same | `NODE`, `ATTRIBUTE`, `FIELD_SET`, `TARGET_SET` |
| `HolderList` | same | `OWNERS`, `SOURCES` |
| `HolderKey` | same | `vertex`, `holds`, `attribute`, `identifier`, `direction` |
| `StoredOwnerState` | same | `owner_ids` (None is inherit, empty is no owner), `template_id` |
| `Owner` | same | `id`, `liveness` (None when the read did not ask for it) |
| `StoredNodeOwnership` | same | `node_id`, `kind`, `holders`, `owners` by ID, `parent_id`, `profiles` with priority |
| `ResolvedOwnership` | same | `state`, `owners`, `origin`, `origin_node_id`. `owner_ids` and `live_owner_ids` are derived from `owners` |
| `OwnerReference` | same | `id`, `kind`, `display_label`, `hfid`, `is_deleted` |
| `PermissionAppliesTo` | `core/constants/__init__.py` | `ALL_OBJECTS`, `OWNED_OBJECTS`, `OBJECTS_WITHOUT_OWNERS` |
| `ObjectPermission` (changed) | `core/account.py` | adds `applies_to`, default `all_objects` |
| `ChangeSet` | `permissions/change_check/models.py` | see [contracts/change-check.md](contracts/change-check.md) |
| `Refusal` | same | see the contract |
| `ItemPermissions` | same | see the contract |

## Validation rules

| Rule | Requirement |
|---|---|
| An owner is an account or an account group | FR-003, D-4 |
| A link takes no owner: a write of a link owner is refused (decision of 2026-12-01) | FR-015, D-9 |
| An owner reference has an ID, or a kind with an HFID of the right length | FR-003 |
| A failed owner check refuses the whole mutation and changes nothing | FR-003 |
| `target_owners` and `target_field_owners` only on profiles and object templates | FR-012 |
| A field name in `target_field_owners` is an attribute or a relationship of the kind. `field_owners` is removed on 2026-11-30 | FR-013 |
| `target_sources` and `target_field_sources` only on profiles and object templates (decision of 2026-12-11, pull request 4) | FR-054 |
| A name in `target_field_sources` is an attribute or a relationship that the profile or the template can set (provisional PD-22) | FR-054 |
| A source is an account, an account group, a repository, a resource pool, a profile or an object template | FR-033 |
| In Community, `applies_to` is `all_objects` | FR-048 |
