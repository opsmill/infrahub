# Data Model: Owners and sources of a relationship on its tab

The feature only reads data. It adds no domain type: the query returns a `LineageMetadata`, and reuses the types of the
node and the field popovers unchanged: `LineageMetadata`, `Ownership`, `OwnershipOrigin` and `LineageMetadataNodes`
(`entities/nodes/object/domain/model/node-metadata.ts`).

`ownership` stays nullable, as in `LineageMetadata`. The popover then shows only the label.

## Response type

The relationship field in the response is a `LineageMetadataResponse` (`api/get-node-metadata-from-api.ts`). The request
is in [contracts/relationship-lineage.graphql](contracts/relationship-lineage.graphql).

## Mapping

The use case `getRelationshipLineageMetadata` maps the field with `toLineageMetadata`, as for the node and its fields. No mapper
function of its own (research R3).

## Query key

| Key | Value |
| --- | --- |
| `objectQueryKeys.relationshipLineageMetadata` | `[...objectQueryKeys.lists(params), objectId, relationshipName, "lineage"]` |

## States of a relationship tab

| State | Badge | Info button | Link name |
| --- | --- | --- | --- |
| At rest | Shown | Hidden | The label and the count |
| Hovered, focused inside, or popover open | Faded out, still in the link | Shown on top of the badge | The label and the count |
| Count loading | Spinner on the object details tab, an empty blue badge on the IPAM tab, as today | Shown on hover | The label |
| Screen without hover | Shown | None | The label and the count |

## States of the popover

| Owners request | Content under the label |
| --- | --- |
| Pending | `LoadingIndicator` |
| Failed | `ErrorScreen` with the error message |
| Done | `RelationshipMetadataList`: the owner row and the source row |
