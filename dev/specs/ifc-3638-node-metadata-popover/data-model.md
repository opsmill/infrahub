# Data model: Owners and sources in the node metadata popover

The feature reads data. It stores nothing and changes no schema. The types below are frontend types in
`frontend/app/src/entities/nodes/object/domain/model/`. The names follow the API where the meaning is the same.

## Types that the API generates

| Type | Fields that the popover reads |
| --- | --- |
| `InfrahubNodeMetadata` | `created_at`, `created_by`, `updated_at`, `updated_by`, `ownership`, `sources` |
| `InfrahubOwnership` | `origin`, `origin_node`, `owners`. `state` is not read ([research.md](research.md), R4) |
| `InfrahubMetadataNode` | `id`, `kind`, `display_label`, `hfid`, `is_deleted` |
| `OwnerOrigin` | `SELF`, `PROFILE`, `TEMPLATE`, `PARENT`. `OBJECT` is refused for a node (R4) |

## Types that this feature adds

```ts
/** What applies to the node after inheritance, which the API's `state` does not say. */
type Ownership =
  | { status: "not-set" }
  | { status: "no-owner"; origin: OwnershipOrigin }
  | { status: "owners"; origin: OwnershipOrigin; owners: LineageMetadataNodes };

/** `node` is null when that profile, template or parent was deleted. */
type OwnershipOrigin =
  | { from: "self" }
  | { from: "profile" | "template" | "parent"; node: NodeCore | null };

/** Owners or sources, without the deleted ones, which come with their ID only. */
interface LineageMetadataNodes {
  nodes: NodeCore[];
  deletedCount: number;
}

/** Who created and last changed a node, and when. */
interface UserTimestampMetadata {
  created_at: string | null;
  created_by: NodeCore | null;
  updated_at: string | null;
  updated_by: NodeCore | null;
}

interface LineageMetadata {
  // Null where owners do not apply, such as on a branch.
  ownership: Ownership | null;
  sources: LineageMetadataNodes;
}

interface NodeMetadata extends UserTimestampMetadata, LineageMetadata {}
```

| Type | File | Change |
| --- | --- | --- |
| `UserTimestampMetadata`, `LineageMetadataNodes`, `Ownership`, `OwnershipOrigin`, `LineageMetadata`, `NodeMetadata` | `node-metadata.ts` | New file. It imports `NodeCore` from `node.ts`, so the import goes one way |
| `NodeMetadata` (dates only) | `node.ts` | Removed. Its fields are now `UserTimestampMetadata`, which proposed changes use: their queries do not read owners. `NodeMetadata` names the full metadata, as `InfrahubNodeMetadata` does in the API |
| `SYSTEM_ACCOUNT_ID` | `entities/role-manager/domain/model/account.ts`, after the account kinds | New constant, `"__system__"`, moved out of the popover |

## Mapping rules

| API | Domain |
| --- | --- |
| `origin` null | `{ status: "not-set" }` |
| `origin` set, no owner at all | `{ status: "no-owner", origin }` |
| `origin` set, at least one owner, deleted or not | `{ status: "owners", origin, owners }` |
| `origin` `SELF` | `{ from: "self" }`. `origin_node` is the node itself and is dropped |
| `origin` `PROFILE`, `TEMPLATE`, `PARENT` | `{ from, node }`, with `node` null when `origin_node.is_deleted` |
| `origin` `OBJECT` | Error |
| Metadata node with `is_deleted` false and a `kind` | `NodeCore` with `__typename: kind` |
| Metadata node with `is_deleted` true | Counted in `deletedCount` of the owners or of the sources |
| `ownership` null | `ownership: null`. `sources` is mapped as usual, and is empty |

The mapper keeps `owners` and `sources` in the order Infrahub returns them ([research.md](research.md), R7).

## What the rows show

The total is the number of owners or sources that exist, plus the deleted ones.

| Owners | Row | Card |
| --- | --- | --- |
| `not-set` | "-" | None |
| `no-owner` | "No owner" | Origin only |
| `owners`, total 1, existing | Icon and name of the owner | Origin, then the owner |
| `owners`, total 1, deleted | "Deleted owner", muted | Origin, then "1 deleted owner" |
| `owners`, total 2 or more | "N owners" | Origin, the owners, then "N deleted owners" when some were deleted |

| Origin | Card heading |
| --- | --- |
| `self` | Set directly |
| `profile`, `template` | Inherited from, with the badge of the profile or the template |
| `parent` | Inherited from parent, with a link to the parent |
| `profile`, `template`, `parent` with `node` null | Inherited from a deleted profile, template or parent |

| Sources | Row | Card |
| --- | --- | --- |
| Total 0 | "-" | None |
| Total 1, existing | Icon and linked name, or the badge of a profile or a template | None |
| Total 1, deleted | "Deleted source", muted | None |
| Total 2 or more | "N sources" | The sources, then "N deleted sources" when some were deleted. No origin |
