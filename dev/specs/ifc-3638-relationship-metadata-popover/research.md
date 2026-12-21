# Research: Owners and sources in the relationship metadata popover

Each entry states a decision, why it was taken, and the other options that were considered. The code locations
are on the branch of the attribute metadata popover (#12106), which this work is stacked on.

## R1 - What the API returns for a relationship

- **Decision**: Read `ownership` and `sources` on the field of the relationship itself. Do not read them on the
  `edges` of a relationship with several peers.
- **Rationale**:
  - A relationship with one peer is a `NestedEdged<Kind>` type. It has `node`, `properties`,
    `relationship_metadata`, `ownership` and `sources` side by side.
  - A relationship with several peers is a `NestedPaginated<Kind>` type. It has `count`, `edges`, `ownership` and
    `sources`. Each of its `edges` is a `NestedEdged<Kind>` too, so the API also accepts `ownership` and `sources`
    there. The owners of one edge would be the owners of the whole relationship again.
  - `backend/infrahub/graphql/resolvers/single_relationship.py::SingleRelationshipResolver.resolve` returns
    `ownership` and `sources` with `node: None` when the relationship has no peer. A query that asks only for them
    reads no peer.
  - `backend/infrahub/core/ownership/resolution.py::resolve_field_ownership` resolves the owners of attributes and
    of relationships the same way. A relationship gets the same origins as an attribute: `SELF`, `PROFILE`,
    `TEMPLATE` and `OBJECT`, never `PARENT`.
- **Alternatives considered**: Reading `ownership` on each edge and taking the first one. It repeats the same value
  for every peer, and it gives nothing for a relationship without peers.

## R2 - Request

- **Decision**: When `withMetadata` is set, `shared/api/graphql/utils.ts::addRelationshipsToRequest` adds
  `lineageMetadataFragment` next to `node` for a relationship with one peer, and next to `edges` for a relationship with
  several peers. It keeps `properties` on every peer.
- **Rationale**:
  - The attribute pull request changed `withMetadata` in place for attributes. The same option now covers
    relationships, so the 4 requests that ask for metadata stay in step: the details page, the object form, the
    profiles and the template picker.
  - `properties` stays, because the lock icon and the edit panel of a relationship with one peer read it, and so do
    the popovers of the Profiles and Groups card.
- **Alternatives considered**:
  - A new option, such as `withLineageMetadata`, that only the details page passes. Only the details card shows the
    owners and the sources, but the object form, the profiles and the template picker keep receiving them: this was
    decided in review on 2026-12-18.
  - Removing `properties` from the edges of a relationship with several peers. The Profiles and Groups card still
    reads them.

## R3 - Domain types

- **Decision**: The owners and the sources belong to the relationship, not to its edges:
  - `NodeRelationshipEdgeWithMetadata`: `node` and `properties`. It is today's `NodeRelationshipOneWithMetadata`
    under a new name.
  - `NodeRelationshipOneWithMetadata` extends `NodeRelationshipEdgeWithMetadata` and `LineageMetadata`.
  - `NodeRelationshipManyWithMetadata` extends `LineageMetadata`, with `edges: NodeRelationshipEdgeWithMetadata[]`.
- **Rationale**:
  - The edges of a relationship with several peers have the same shape as a relationship with one peer, but
    without owners. One edge type keeps that shape in one place.
  - `LineageMetadata` is the type that the node and the attributes already use, so the popover reuses
    `LineageMetadataRows` unchanged.
  - The next pull request, the edit panel for several owners and sources, reads the owners of a relationship from
    these types.
  - "Edge" is the name that the API gives to this level (`edges`).
- **Alternatives considered**:
  - Making `LineageMetadata` optional on the relationship types. Owners are required in every type that carries them,
    as decided for attributes.
  - Naming the edge type `NodeRelationshipLinkWithMetadata`, after the word "link" of the user documentation. To
    decide during review if "edge" reads worse.

## R4 - Mapper

- **Decision**: `entities/nodes/object/api/node.mappers.ts::mapToNodeObjectWithMetadata` maps every field that has
  `ownership` the same way, attribute or relationship: it keeps the other fields unchanged and replaces `ownership`
  and `sources` with `toLineageMetadata`. One type guard, `hasLineageMetadata`, replaces `isNodeAttributeWithMetadataResponse`.
- **Rationale**:
  - The mapper recognised an attribute by its `ownership` field. Once relationships carry `ownership` too, the same
    test finds every field to map, and the mapping is the same for all three kinds of field.
  - TypeScript keeps each member of the union when the mapper takes `ownership` and `sources` out of the field, so
    one mapping returns the right type for an attribute, a relationship with one peer and one with several peers.
- **Alternatives considered**:
  - One type guard and one mapping function for each kind of field, by its shape (`value`, `node` or `edges`). The 3
    functions would do the same thing, only to name a type.
  - Passing the schemas of the fields to the mapper to know which field is which. The response is enough, and the
    mapper stays free of the schema.

## R5 - Popover content

- **Decision**:
  - Rename `RelationshipMetadataList` to `RelationshipPropertiesList`, and its prop `metadata` to `properties`. It
    keeps today's rows: Source, Updated at, Update time, Owner and Is protected. Only the Profiles and Groups card
    uses it. Its table fills the width of the popover, which is 20 rem since the attribute pull request.
  - A new `RelationshipMetadataList` takes a `LineageMetadata` and renders `LineageMetadataRows` in a `MetadataList`. Both
    relationship rows use it.
- **Rationale**:
  - The old rows describe one link, and the new rows describe the relationship. The names then say which is
    which.
  - The API calls the metadata of one link `properties` (`RelationshipProperty`), which the card passes as
    `edge.properties`.
  - It mirrors `AttributeMetadataList` from the attribute pull request.
- **Alternatives considered**:
  - `LinkMetadataList`, `EdgeMetadataList` and `PeerMetadataList` for the old rows, rejected in review on 2026-12-18.
    `RelationshipPropertiesList` uses the name that the API gives to these fields.
  - Writing `<MetadataList><LineageMetadataRows /></MetadataList>` in both rows. It repeats the same 3 lines in 2
    places, and the old name would still say "relationship" for metadata that belongs to a link.

## R6 - Rows of the details card

- **Decision**:
  - **Relationship with one peer**: it keeps `FieldMetadata`, with the lock icon and the Edit button read from
    `properties`, as today. It passes the new `RelationshipMetadataList` as content.
  - **Relationship with several peers**: the info button and the lock icon of each peer are removed. The row has one
    `FieldMetadataPopover` with the label of the relationship and no action, after the list of peers. It reveals on
    hover of the whole row, as the attribute row does. The row centres everything it holds, so the button sits level
    with the middle of the list. This position was kept in review on 2026-12-18.
  - **Relationship with several peers and no peer**: the row shows "-" and the same info button.
- **Rationale**: These are FR-001, FR-002, FR-003 and FR-009 of the spec. The layout follows the prototype
  `metadata-popover` on `bab-proto-lineage-filters`, whose many-peer row puts the info button after the list of
  peers.
- **Alternatives considered**: An info button beside the first peer. It reads as the metadata of that peer.

## R7 - Rows filled from a resource pool

- **Decision**: `ObjectRelationshipRow` shows the owners and the sources of the `relationshipData` it receives, for
  every row. On an object template, a row that a pool fills shows those of its `_from_resource_pool` relationship.
- **Rationale**:
  - These rows exist only on object templates. The backend creates the `_from_resource_pool` relationships there
    (`backend/infrahub/core/migrations/graph/m064_template_ip_pool_relationship_cleanup.py`).
  - `relationshipData` already holds the owners and the sources, so the row needs no other prop, and
    `ObjectDataDisplay` does not change.
- **Alternatives considered**:
  - A `lineage` prop with the owners of the field named in the label: the attribute, or the relationship that the
    pool stands in for. It was implemented first, then rejected in review on 2026-12-18 for a simpler row.
  - Copying the `ownership` and `sources` of the named field into the data of the pool relationship before passing
    it. It hides the switch inside the data, and the type would claim that the pool relationship has these owners.

## R8 - Tests

- **Decision**:
  - **Mapper**: `node.mappers.test.ts` adds a relationship with one peer, one with several peers and one without
    peers, in the API shape.
  - **Request**: `utils.test.ts` checks where `addRelationshipsToRequest` puts the owners and the sources for each
    cardinality.
  - **Rows**: `object-relationship-row.test.tsx` replaces the test of the info button of each peer with these
    checks:
    - one info button for the row
    - the rows of the popover
    - a relationship without peers
  - **Old rows**: `relationship-metadata-list.test.tsx` becomes `relationship-properties-list.test.tsx`, with only
    the names changed.
- **Rationale**: These are the tests of the attribute pull request, applied to relationships.
- **Browser tests**: No test in `tests/e2e/` opens the popover of a relationship row. The tests that open a popover
  were checked: `test_object_metadata.py`, `test_number_pool.py`, `test_template_with_number_pool.py`,
  `test_template_with_profiles.py`, `test_core_graphql_query.py` and the lineage tutorial. Each opens the popover of
  an attribute row.

## R9 - Performance

- **Decision**: Accept the added fields in the 4 requests that ask for metadata.
- **Rationale**:
  - The backend starts the read of the owners of every relationship before it reads the peers, and batches them for
    the whole request (`dev/knowledge/backend/ownership-graphql.md`).
  - A separate request for each popover was rejected for attributes, unless a page is measured as slow.
- **Alternatives considered**: Asking for the owners of relationships only on the details page, with a separate
  option. See R2.
