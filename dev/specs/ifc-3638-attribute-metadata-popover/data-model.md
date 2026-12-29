# Data Model: Owners and sources in the attribute metadata popover

The types of the node popover stay: `LineageMetadataNodes`, `Ownership`, `OwnershipOrigin` and `LineageMetadata` in
`entities/nodes/object/domain/model/node-metadata.ts`
([node data model](../ifc-3638-node-metadata-popover/data-model.md)). This feature changes `OwnershipOrigin`, and
adds `updated_by` and `LineageMetadata` to the metadata of an attribute.

## Changed: `OwnershipOrigin`

```ts
export type OwnershipOrigin =
  | { from: "self" }
  | { from: "object" }
  | {
      from: "profile" | "template" | "parent";
      /** Null when that profile, template or parent was deleted. */
      node: NodeCore | null;
    };
```

`{ from: "object" }` is the origin of the owners that an attribute takes from its node. It holds no node: the node is
the one that the page shows.

## Reused: `LineageMetadata`

The owners and the sources of a node or an attribute, in `node-metadata.ts`, from the node popover pull request
([#12096](https://github.com/opsmill/infrahub/pull/12096)). The user documentation calls them data lineage: "Data
lineage tracks the origin and ownership of the data" (`docs/docs/objects/metadata.mdx`).

```ts
export interface LineageMetadata {
  // Null where owners do not apply, such as on a branch.
  ownership: Ownership | null;
  sources: LineageMetadataNodes;
}

export interface NodeMetadata extends UserTimestampMetadata, LineageMetadata {}
```

- `ownership` is nullable, as it is in the API on `InfrahubNodeMetadata` and on the attribute types.
- An attribute always has a node to take owners from, so the backend gives it an `ownership` (research R5). Null
  reaches the branch header in practice, not an attribute.

## Changed: `NodeAttributeMetadata` and `NodeAttributeWithMetadata`

In `node.ts`, the metadata of an attribute gets `updated_by`, and the attribute with its metadata gets the lineage,
as the API's attribute types (`TextAttribute` and the others) carry them:

```ts
export interface NodeAttributeMetadata {
  updated_at: string;
  updated_by: NodeCore | null;
  // is_default, is_from_profile, is_protected, is_visible, source, owner: unchanged
}

export interface NodeAttributeWithMetadata
  extends NodeAttribute,
    NodeAttributeMetadata,
    LineageMetadata {}
```

`NodeObjectWithMetadata` is unchanged: it is what `getObject` and `getObjectForEditing` return, and what the details
page, the edit form and their callers already take.

## Wire types

Named after the domain type with `Response`, as `NodeMetadataResponse` is. `LineageMetadataResponse` comes from the node
popover pull request, in `api/get-node-metadata-from-api.ts`. The attribute and object types are new, in
`api/get-object-from-api.ts`:

```ts
export interface LineageMetadataResponse {
  ownership: OwnershipResponse | null;
  sources: MetadataNodeResponse[];
}

export interface NodeMetadataResponse extends UserTimestampMetadata, LineageMetadataResponse {}

export interface NodeAttributeWithMetadataResponse
  extends NodeAttribute,
    NodeAttributeMetadata,
    LineageMetadataResponse {}

export type NodeObjectWithMetadataResponse = NodeCore &
  Record<
    string,
    NodeAttributeWithMetadataResponse | NodeRelationshipWithMetadata | NodeCorePropertyValue
  >;
```

## Mapping rules

From the attribute part of the response to `NodeAttributeWithMetadata`, by
`api/node.mappers.ts::mapToNodeObjectWithMetadata`. The `ownership` and `sources` rows come from
`api/node-metadata.mappers.ts::toLineageMetadata`, which `mapToNodeMetadata` uses for the node too. This feature exports it:

| Response | Domain |
| --- | --- |
| `ownership` null | `null` |
| `ownership.origin` null | `{ status: "not-set" }` |
| `ownership.origin` `SELF`, no owners | `{ status: "no-owner", origin: { from: "self" } }` |
| `ownership.origin` `OBJECT`, no owners | `{ status: "no-owner", origin: { from: "object" } }` |
| `ownership.origin` `PROFILE` or `TEMPLATE` | `origin: { from, node }`, with `node` null when deleted |
| at least one owner | `{ status: "owners", origin, owners }` |
| `sources` | `LineageMetadataNodes`, deleted ones counted |
| `updated_by` | kept as `NodeCore` |

Owners and sources keep the order of the response, for the node and for the attribute. Every other field of the
attribute, and every field without `ownership`, is kept unchanged.
