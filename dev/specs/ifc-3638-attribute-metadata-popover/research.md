# Research: Owners and sources in the attribute metadata popover

The facts about the API come from the backend code on this branch and from `schema/schema.graphql`. The code
decisions were taken with the user during the idea review of 2026-12-18, before this spec. This feature reuses the
rows, the domain types and the mapper of the node popover ([node research](../ifc-3638-node-metadata-popover/research.md)).

## R1: What the request selects for an attribute

- **Decision**: The attribute part of `addAttributesToRequest(..., { withMetadata: true })` in
  `shared/api/graphql/utils.ts` adds `updated_by`, `ownership` and `sources`. It keeps `updated_at`, `is_default`,
  `is_from_profile`, `is_protected`, `owner` and `source`. The relationship part of `addRelationshipsToRequest` does
  not change.
- **Rationale**:
  - The user chose to replace what `withMetadata` selects instead of adding an option.
  - Two readers still need the deprecated fields until the new edit panel: the edit panel reads `owner`, `source` and
    `is_protected` as its starting values (`ui/metadata/field-metadata-form.tsx`), and the object form disables a
    protected field owned by someone else (`shared/components/form/utils/isFieldDisabled.ts`). The lock icon reads
    `is_protected`.
  - Relationship rows keep today's rows, which read `properties`.
- **Alternatives considered**: A new option used only by the details request. Removing the deprecated fields now,
  which would empty the edit panel and stop disabling protected fields.

## R2: Where the selection of owners and sources lives

- **Decision**: The node popover pull request extracts the `ownership` and `sources` selections of
  `nodeMetadataFragment` into `lineageMetadataFragment`, in `shared/api/graphql/fragments.ts`. This feature exports it and
  spreads it in `addAttributesToRequest` too. `metadataNodeFragment` stays private to the file.
- **Rationale**: One selection for what `LineageMetadataResponse` types and `toLineageMetadata` maps (R12), in the file that
  already holds the shared selections. The node request and the attribute request cannot select different fields
  for owners and sources. `nodeMetadataFragment` stays whole in the same file.
- **Alternatives considered**:
  - Repeating the selection in `utils.ts`: two copies that the mapper depends on.
  - An `ownershipFragment` for `ownership` alone, with `metadataNodeFragment` exported for `sources`: two exports
    for one idea.

## R3: Who pays for the added fields

- **Decision**: Accept the added fields in every request that uses `withMetadata`:
  - `api/get-object-from-api.ts`, the details request, which this feature needs.
  - `api/get-object-for-editing-from-api.ts`, the object form.
  - `nodes/profiles/api/get-profiles-from-api.ts`.
  - `ui/object-template/object-template-autocomplete.tsx`, through `getObjectsFromApi`, for a list of templates.
- **Rationale**: The user chose to replace what `withMetadata` selects (R1). The details request and the object form
  map the fields (R4), because both return `NodeAttributeWithMetadata`. Profiles type their fields as `unknown` and the
  template picker as `NodeObject`, so they receive the fields and do not read them.
- **Risk**: The template picker asks for the owners and the sources of every attribute of every template it lists.
  The cost is not measured. A separate request for each popover stays rejected unless pages are measured as slow.

## R4: Where the API's shape becomes the domain's

- **Decision**: A new mapper, `api/node.mappers.ts::mapToNodeObjectWithMetadata`, takes the node of the response.
  For each field that holds `ownership`, which only attributes do in these requests, it replaces `ownership` and
  `sources` with the domain `Ownership` and `LineageMetadataNodes`, and keeps every other field.
  `api/get-object-from-api.ts` types the response with `NodeObjectWithMetadataResponse`. Two use cases call the
  mapper, as `getNodeMetadata` calls its mapper, and return `NodeObjectWithMetadata`:
  - `domain/use-cases/get-object.ts`, for the details page.
  - `domain/use-cases/get-object-for-editing.ts`, for the object form. It reads the profiles of the object from the
    response before mapping, and its `objectDetails` is now a `NodeObjectWithMetadata`: no caller read `profiles`
    from it.
- **Rationale**:
  - The response of a query built at runtime is `any`. The mapper types the attribute part with the generated types,
    so a field that the API renames fails to compile in the mapper.
  - Recognising an attribute by its `ownership` field lets a type guard narrow each field, so the mapper needs no
    `as` and no attribute schemas. Relationships in these requests carry `properties`, never `ownership`.
  - `NodeAttributeWithMetadata` now holds the domain lineage (R12), so every request whose result has that type maps
    it. Otherwise the object form would hold the API's shape under the domain's type.
  - Every page that shows attribute rows gets its data from `useGetObject`: the object details card and the convert
    page, through `ObjectDataDisplay`.
- **Alternatives considered**: Mapping inside `getObjectFromApi`: the use case would no longer read the raw response,
  but the API function would carry the error for a missing node. Passing the visible attribute schemas to the mapper:
  it still needs a type guard to narrow each field. Mapping in the row: the UI would know the API's shape.

## R5: Origins of the owners of an attribute

- **Decision**: The shared `toOrigin` maps `OBJECT` to `{ from: "object" }` and no longer throws. `toLineageMetadata`
  maps `ownership` and `sources` together, and both `mapToNodeMetadata` and `mapToNodeObjectWithMetadata` use it. A null `ownership` on an attribute stays null, as
  on the node, and the attribute popover then hides the owner and source rows, as the node popover does.
- **Rationale**:
  - `backend/infrahub/core/ownership/resolution.py::resolve_field_ownership` looks at the field itself, its profiles
    by priority, its copy from an object template, then the owners that apply to its node. For the last level it
    gives `OBJECT` with the node as `origin_node`, also when the node takes its owners from its parent. So an
    attribute never has the origin `PARENT`, and the mapper drops `origin_node` for `OBJECT` as it does for `SELF`.
  - `ownership` is nullable in the schema. An attribute always holds a reference to its node, so the resolver
    returns a value and null does not reach an attribute in practice.
  - Keeping null as null gives the node and the attribute one type, `LineageMetadata` (R12), and one mapping rule.
- **Alternatives considered**: Mapping a null `ownership` on an attribute to `not-set`, which shows "-" instead of
  hiding the rows: it needs a second lineage type, or a second rule, for a case that does not happen.

## R6: Order of owners and sources

- **Decision**: The attribute reuses `toLineageMetadataNodes`, which keeps the order of the response for the node too.
- **Rationale**: The user chose the order that the backend returns everywhere. For an attribute, a number pool that
  tracks the value comes first, as `schema/schema.graphql` documents on `sources`.

## R7: The words of the origin line

- **Decision**: `SELF` reads "Set directly", in the node popover and in the attribute popover. The node popover pull
  request made this change, so that the attribute popover needs no word for what holds the owners. `{ from: "object" }`
  reads "Inherited from the object", without a link, because the object is the page that the user views.
- **Rationale**:
  - The origin line is then the same for the node and the attribute, so `OwnersRow` needs no prop to say what holds
    the owners. The data cannot tell it: for `SELF`, the backend gives the node as `origin_node` for the node and for
    its fields.
  - "Set directly" reads next to the other origin lines, which all start with "Inherited from".
- **Alternatives considered**:
  - "Set on this object" and "Set on this attribute", as in the prototype, with a prop for the word: the user did not
    want the prop.
  - The same words with the word given by the popover through a React context: the dependency is hidden, and the
    popover frame does not know whether it holds an attribute or a relationship.

## R8: How the popover is composed

- **Decision**: `FieldMetadataPopover` becomes the frame of every field popover: the info button, the popover and the
  header with the label and an optional action. It takes its content as `children`. The rows of today move into
  `RelationshipMetadataList`, in `ui/metadata/relationship-metadata-list.tsx`, which relationship rows and the
  Profiles and Groups card pass to it. A new
  `AttributeMetadataList` renders `MetadataList` with `MetadataDateRow` and `LineageMetadataRows`. `LineageMetadataRows`
  renders `OwnersRow` and `SourcesRow` when `ownership` is not null, for the node popover and for the attribute.
  `FieldMetadata` takes the content as `children` too, and always passes the label, with the Edit button only when
  the field is not read-only.
- **Rationale**:
  - The button, the hover reveal, the header and the edit panel are the same for attributes and relationships. Only
    the content differs, and only the row knows which kind of field it shows.
  - The old rows become relationship rows only, so their name says so. They get a file and a test of their own, as
    `AttributeMetadataList` does, so the frame's file and test hold only the frame.
- **Alternatives considered**:
  - `RelationshipMetadataList` as a second export of the frame's file: the relationship pull request would have no
    file to delete, but the frame's file and test would mix the frame and the relationship rows.
  - A second popover component for attributes: two copies of the button and the header.
  - `FieldMetadata` deciding on the kind of the field: it would take the union of both metadata types and narrow it.

## R9: Width of the field popovers

- **Decision**: The `Popover` of `FieldMetadataPopover` takes the classes of the node popover, `w-80 overflow-y-auto`:
  20 rem wide, and it scrolls when React Aria limits its height. `AttributeMetadataList` sets no width. The
  relationship popovers and the Profiles and Groups badges get the same width.
- **Rationale**:
  - The rows and the cards are the same as in the node popover, so a card does not change the width of the popover
    when it opens (FR-011 of the node spec).
  - The container sets the width, as the node popover does, so the content only lists rows.
- **Alternatives considered**:
  - The width on a `div` in `AttributeMetadataList`, with the relationship popovers keeping the width of their
    content: the content sets the size of its container.
  - A width prop on the frame, passed through `FieldMetadata`: a prop for one class.

## R10: Saving the unchanged edit panel

- **Decision**: Saving the edit panel unchanged keeps the owners of the attribute. This is checked in the code, not
  on a running stack. No code changes for it.
- **Facts**:
  - The deprecated `owner` that fills the owner field of the panel is the attribute's own owner only when it has
    exactly one, not copied from an object template. With several own owners, "no owner" or only inherited owners it
    is null (`backend/infrahub/core/query/node.py::NodeListGetAttributeQuery._add_owner_to_query`).
  - The panel then sends `owner: null`, because `ui/metadata/build-field-metadata-mutation.ts` keeps null values.
    With one own owner it sends that owner.
  - The backend writes `owner` only when it differs from `owner_id`
    (`backend/infrahub/core/attribute.py::BaseAttribute.from_graphql`), and `owner_id` is loaded from the same single
    owner. The value sent is therefore always equal to `owner_id`, and the owners do not change.

## R11: Tests

- **Decision**:
  - `node-metadata.mappers.test.ts`: the `OBJECT` origin.
  - `node.mappers.test.ts`, new: an attribute with owners and sources, an attribute with a null
    `ownership`, the core fields and the relationships left unchanged.
  - `shared/api/graphql/utils.test.ts`: the existing test of `withMetadata` checks `updated_by`, `ownership` and
    `sources` for each attribute, next to the deprecated fields.
  - `object-attribute-row.test.tsx`: the cases of the spec, from data in the domain's shape: each origin, "No
    owner", nothing set, several owners, a pool first among the sources, "Updated … by", a read-only attribute, and
    a null `ownership` that leaves only "Updated".
  - `field-metadata-popover.test.tsx`: keeps the checks of the frame.
  - `relationship-metadata-list.test.tsx`, new: the checks of the relationship content, moved from
    `field-metadata-popover.test.tsx`.
  - Browser tests in `tests/e2e/` that read the attribute popover:
    - `objects/test_object_metadata.py::test_read_only_attribute_should_not_have_metadata_edit_button` reads the
      cell "Source", which becomes a term of a description list.
    - `tutorial/tutorials/test_tutorial_2_data_lineage_and_metadata.py` reads "Is protectedFalse" and, after the
      protection is saved, "Is protectedTrue". Both rows are removed.
    - `objects/profiles/test_profiles.py` reads "Source-" and a link to the profile.
    - `resource-manager/test_number_pool.py`, `object-template/test_template_with_profiles.py` and
      `object-template/test_template_with_number_pool.py` read a link to the pool or the profile in the popover,
      which a closed card hides when the attribute has several sources. Only `test_template_with_number_pool.py`
      changed: it read the pool in a table cell of the old popover.
- **Rationale**: The component test of the row covers the popover as users view it. The mapper tests cover the
  shapes of the API without rendering.

## R12: Names of the new types

- **Decision**: The owners and the sources of a node or an attribute are `LineageMetadata`, in
  `domain/model/node-metadata.ts`, with a nullable `ownership` (R5). `NodeMetadata` and `NodeAttributeWithMetadata`
  extend it, and `NodeAttributeMetadata` gets `updated_by`. No new type for the
  attribute or the object. The wire types are `NodeAttributeWithMetadataResponse` and
  `NodeObjectWithMetadataResponse`, and the mapper is `mapToNodeObjectWithMetadata`.
- **Rationale**:
  - The node popover names domain types after the API's: `NodeMetadata` for `InfrahubNodeMetadata`. The API has no
    separate type for the metadata of an attribute: the attribute types carry `updated_by`, `ownership` and `sources`
    next to the fields that `NodeAttributeMetadata` already holds.
  - The user documentation defines data lineage as "the origin and ownership of the data"
    (`docs/docs/objects/metadata.mdx`), and the FAQ lists it as "the source and owner for each piece of
    infrastructure data" (`docs/docs/faq/faq.mdx`). The API deprecates the types `LineageOwner` and `LineageSource`,
    not the term.
- **Alternatives considered**:
  - `NodeAttributeDetails` and `NodeObjectDetails`: "details" names the page, and domain names stay free of the UI.
  - `…WithOwners`: the node popover dropped `NodeMetadataWithOwners` for `NodeMetadata`.
  - A separate `NodeAttributeWithOwnership` or `NodeAttributeWithLineage`: only the details page would map, but a
    second attribute type changes the types of about 15 files on the page, and the name of the first does not cover
    the sources.
  - `OwnersAndSources`, `Provenance`, `Lineage`: the first names the fields and not the idea, the second is used
    neither in the documentation nor in the code, and the third reads as the schema namespace `Lineage`.
