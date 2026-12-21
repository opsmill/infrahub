# Data Model: Owners and sources in the relationship metadata popover

The feature only reads data. It changes the frontend types of relationships, and reuses the types of the node and
the attribute popovers unchanged: `LineageMetadata`, `Ownership`, `OwnershipOrigin` and `LineageMetadataNodes`
(`entities/nodes/object/domain/model/node-metadata.ts`).

## Domain types

All are in `entities/nodes/object/domain/model/node.ts`.

| Type | Fields | Change |
| --- | --- | --- |
| `NodeRelationshipMetadata` | `is_protected`, `updated_at`, `source`, `owner` | None. The metadata of one link |
| `NodeRelationshipEdgeWithMetadata` | `node`, `properties: NodeRelationshipMetadata` | New name for today's `NodeRelationshipOneWithMetadata` |
| `NodeRelationshipOneWithMetadata` | the edge fields, `ownership`, `sources` | Extends `NodeRelationshipEdgeWithMetadata` and `LineageMetadata` |
| `NodeRelationshipManyWithMetadata` | `edges: NodeRelationshipEdgeWithMetadata[]`, `ownership`, `sources` | Extends `LineageMetadata` |

`ownership` stays nullable, as in `LineageMetadata`. Every relationship that the request returns has an `ownership`
(research R1). Null is kept for a response without it, and the popover then shows only the label.

## Response types

All are in `entities/nodes/object/api/get-object-from-api.ts`.

| Type | Fields |
| --- | --- |
| `NodeRelationshipOneWithMetadataResponse` | `node`, `properties`, and the fields of `LineageMetadataResponse` |
| `NodeRelationshipManyWithMetadataResponse` | `edges: NodeRelationshipEdgeWithMetadata[]`, and the fields of `LineageMetadataResponse` |
| `NodeObjectWithMetadataResponse` | Its record takes these 2 types in place of `NodeRelationshipWithMetadata` |

## Mapping

`mapToNodeObjectWithMetadata` maps every field that has `ownership` the same way (research R4):

| Field in the response | Domain field |
| --- | --- |
| Attribute | `NodeAttributeWithMetadata`: the other fields unchanged, `ownership` and `sources` through `toLineageMetadata` |
| Relationship with one peer | `NodeRelationshipOneWithMetadata`: `node` and `properties` unchanged, `ownership` and `sources` through `toLineageMetadata` |
| Relationship with several peers | `NodeRelationshipManyWithMetadata`: `edges` unchanged, `ownership` and `sources` through `toLineageMetadata` |
| `id`, `hfid`, `display_label`, `__typename` | Unchanged |

`toLineageMetadata` maps the origins, the owners and the sources as it does for the node and the attributes.

## Popover rows

| Row | Shown when | Values |
| --- | --- | --- |
| Header | Always | Label of the relationship. The Edit button only for a relationship with one peer that users can edit |
| Owners | `ownership` is not null | As in the attribute popover |
| Sources | `ownership` is not null | As in the attribute popover |

## Rows filled from a resource pool

| Row | Peer shown | Owners and sources shown |
| --- | --- | --- |
| Attribute of an object template that a number pool fills | The pool, from `<attribute>_from_resource_pool` | The `<attribute>_from_resource_pool` relationship |
| Relationship of an object template without peer, set to come from a pool | The pool, from `<relationship>_from_resource_pool` | The `<relationship>_from_resource_pool` relationship |
