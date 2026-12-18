# Data Model: Owners and sources of a relationship on its tab

The feature only reads data. It adds one domain type and one response type, and reuses the types of the node and
the field popovers unchanged: `DataLineage`, `Ownership`, `OwnershipOrigin` and `MetadataNodes`
(`entities/nodes/object/domain/model/node-metadata.ts`).

## Domain type

| Type | File | Fields |
| --- | --- | --- |
| `RelationshipLineage` | `domain/model/node-metadata.ts` | `count: number`, and `ownership` and `sources` from `DataLineage` |

`ownership` stays nullable, as in `DataLineage`. The popover then shows only the label.

## Response type

| Type | File | Fields |
| --- | --- | --- |
| `RelationshipLineageResponse` | `api/get-relationship-lineage-from-api.ts` | `count: number`, and the fields of `DataLineageResponse` |

The request is in [contracts/relationship-lineage.graphql](contracts/relationship-lineage.graphql).

## Mapping

The use case `getRelationshipLineage` keeps `count`, and maps `ownership` and `sources` with `toDataLineage`, as for
the node and its fields. No mapper function of its own (research R3).

## Query key

| Key | Value |
| --- | --- |
| `objectQueryKeys.relationshipLineage` | `[...objectQueryKeys.lists(params), objectId, relationshipName, "lineage"]` |

## States of a relationship tab

| State | Badge | Info button | Link name |
| --- | --- | --- | --- |
| Request pending | Spinner on the object details tab, nothing on the IPAM tab | None | The label |
| At rest | Shown | Hidden | The label and the count |
| Hovered, focused inside, or popover open | Faded out, still in the link | Shown on top of the badge | The label and the count |
| Screen without hover | Shown | None | The label and the count |
