# Research: Owners and sources of a relationship on its tab

Each entry states a decision, why it was taken, and the other options that were considered. The code locations
are on the branch of the relationship metadata popover (#12108), which this work is stacked on.

## R1 - What the API returns for the relationship of a tab

- **Decision**: Read `count`, `ownership` and `sources` on the relationship field of the node, with no `edges`.
- **Rationale**:
  - The relationships shown as tabs have several peers. Their field is a `NestedPaginated<Kind>` type, which has
    `count`, `edges`, `ownership` and `sources` (`schema/schema.graphql`).
  - The owners and the sources exist without peers, so a relationship with no peer returns them too (research R1
    of #12108).
  - The tab already asks for `count` on the same field, so the new request asks for the same field with 2 more
    selections.
- **Alternatives considered**: None. The API has no other place for the owners of a relationship.

## R2 - Which request loads the owners of a tab

- **Decision**: A new query for each tab returns the count, the owners and the sources of its relationship. Only the
  2 relationship tabs use it. The relationship count query does not change.
- **Rationale**:
  - The relationship count query and its cache entry are shared by 5 callers: the object details tab, the IPAM tab,
    the repository "Objects" tab, the relationship table and its paging
    (`entities/nodes/relationships/ui/queries/get-relationship-count.query.ts::useGetRelationshipCount`). The
    frontend guide says that a new data need gets its own query, and that an existing query must not change its
    result for one caller (`dev/knowledge/frontend/entities-structure.md`, "A new feature's data need gets its own
    query").
  - `toDataLineage` and `DataLineageResponse` are in `entities/nodes/object/api`. An `api/` file must not import
    from another entity, so the query lives in `entities/nodes/object`, which also owns both tab components.
  - The user picked this option on 2026-12-18 as the smallest change in code.
- **Alternatives considered**:
  - **Adding the owners to the count query**: the 5 callers would change, the repository "Objects" tab would ask for
    owners it never shows, and the count query in `entities/nodes/relationships` would need the mapper of
    `entities/nodes/object/api`, which the layer rules forbid.
  - **A second query for the owners only**: the same code as the chosen option, with 2 requests for each tab and 2
    loading states.
  - **Adding the tab relationships to the request of the details page**: no added request, but it changes the
    shared object request, its types and its mapper for every caller of `useGetObject`.
- **Cost**: the relationship open in the table now sends 2 requests, the tab query and the count of the table, where
  it sent 1. The other tabs send 1 request each, as today.

## R3 - Names

- **Decision**:
  - Domain type `RelationshipLineage extends DataLineage` with `count: number`, in
    `entities/nodes/object/domain/model/node-metadata.ts`.
  - `getRelationshipLineageFromApi`, `getRelationshipLineage` and `useGetRelationshipLineage`, after the stack of
    the node popover (`getNodeMetadataFromApi`, `getNodeMetadata`, `useGetNodeMetadata`).
  - No mapper function of its own: the use case returns `{ count, ...toDataLineage(field) }`.
  - Query key `objectQueryKeys.relationshipLineage`.
  - Component `RelationshipMetadataTab`, for both relationship tabs (R5).
- **Rationale**:
  - `DataLineage` is the name decided for owners and sources together. The type adds the count that the tab shows
    next to them.
  - The mapping is one line, and the guide allows a trivial mapping next to its only caller.
- **Alternatives considered**:
  - `RelationshipMetadata`, which reads as the metadata of one link, the meaning of the existing
    `NodeRelationshipMetadata`.
  - A `mapToRelationshipLineage` function next to `mapToNodeMetadata`, which would only wrap `toDataLineage`.
  - To confirm in review: whether the count belongs in a type named after the lineage.

## R4 - Query key and refresh

- **Decision**: `objectQueryKeys.relationshipLineage` returns
  `[...objectQueryKeys.lists(params), objectId, relationshipName, "lineage"]`.
- **Rationale**:
  - The key starts with `objectQueryKeys.all`, which the add and remove mutations of relationships invalidate
    (`add-relationships.mutation.ts`, `remove-relationships.mutation.ts`). The count and the owners of the tab then
    load again after a change of peers.
  - `objectQueryKeys.lists` holds the branch and the date, so the query follows the branch and the date that the
    user selected.
- **Alternatives considered**: A key under `relationshipsQueryKeys.lists`. `entities/nodes/object` would then
  build its key from the keys of `entities/nodes/relationships`, for a query that the relationships entity does not
  own.

## R5 - Tab markup

- **Decision**: `LinkTab` does not change. `RelationshipMetadataTab`, in
  `entities/nodes/object/ui/metadata/relationship-metadata-tab.tsx`, renders one box that holds:
  - the `LinkTab` with its content (the label, or the icon of the peer kind and the label on the IPAM tab) and the
    count badge, both inside the link as today
  - the info button, placed with absolute position on top of the badge, at the right padding of the tab, centered
    in a grid cell that holds an invisible copy of the badge so it takes the width of the count
  - the popover, which hangs from the box
- **Rationale**:
  - A button cannot sit inside a link, but it can sit on top of one. The link keeps its markup, its active state
    and its scrolling.
  - `LinkTab` has 54 callers, and `shared/` does not change.
  - The badge stays in the box as before, so the tab keeps its width.
  - The button covers the link, so the link loses its own `:hover` while the pointer is on the button. The box keeps
    the hover look of an inactive tab with a selector on its link,
    `[&:is(:hover,:has([aria-expanded=true]))>a:not([aria-current])]`. The same selector keeps that look while the
    popover is open.
- **Alternatives considered**:
  - A new shared tab component, `LinkTabWithAction`, with the link stretched behind the box and the button beside it
    (the prototype's markup, `tabs.tsx::TabFrame` and `TabLink`). The count then leaves the link, so the link needs
    a hidden copy of the count to keep its name, and the tab classes move out of `LinkTab`. Chosen first, then
    replaced on 2026-12-18 by this simpler markup.
  - An optional slot on `LinkTab` that changes its markup for every tab of the app.

## R6 - Count turns into info

- **Decision**: `RelationshipMetadataTab` takes `to`, `scrollIntoViewOnActive`, `label`, `badge`, `lineage` and the
  link content. `RelationshipTab` and the IPAM `ObjectDetailsTab` call the hook and pass their own badge.
  - When the box is hovered, holds a focused element or has its popover open, the badge fades out and scales to
    0.75, and the button fades in from a scale of 0.5. It enters in 250 ms with an ease-out curve and leaves in
    150 ms with an ease-in curve. With reduced motion, there is no transition.
  - The popover opens under the whole box (`triggerRef` of the box, placement `bottom start`), with the width of the
    field popovers, 20 rem. It shows the header of the field popovers and `RelationshipMetadataList`.
  - On a screen without hover, the button is hidden and the badge stays.
- **Rationale**: These are the values of the version "Count turns into info" that the user approved in the
  prototype on 2026-12-07 (`metadata.tsx::TabCountSwap`). `FieldMetadataHeader` is exported from
  `field-metadata-popover.tsx` so that the tab popover has the same header as the details card.
- **Alternatives considered**:
  - `FieldMetadataPopover` as it is. The popover would hang from the icon and not from the tab, and every tab button
    would be named "View metadata".
  - `FieldMetadataPopover` with a new trigger and a new placement. It would add 2 props that only the tab uses, to a
    component whose button the tab does not use.

## R7 - Accessible names

- **Decision**:
  - The link keeps its content and its accessible name, the label and the count. The badge only fades out.
  - The info button is named "View <label> metadata". The invisible copy of the badge is hidden from screen readers.
- **Rationale**:
  - The end-to-end tests open relationship tabs by their name with the count, such as `"Devices 10"` in
    `tests/e2e/objects/test_object_relationships.py` and `"Interfaces15"` in `test_object_details.py`.
  - Several tabs have a button on the same page, so the name of each button has to say which relationship it is
    for.
- **Alternatives considered**: Changing the tests to the label without the count. It changes what screen readers
  announce for every relationship tab.

## R8 - Loading

- **Decision**: While the query is pending, the tab shows the spinner of today's tab in place of the badge, and no
  button. The IPAM tab, which shows no spinner today, shows nothing.
- **Rationale**: FR-006. The popover shows data that comes with the count, so the button has nothing to show
  before.

## R9 - Tests

- **Decision**:
  - **Request**: `get-relationship-lineage-from-api.test.ts` checks that the request selects `count`, `ownership`
    and `sources` on the relationship, for the node ID, the branch and the date.
  - **Use case**: `get-relationship-lineage.test.ts` checks the count and the mapped owners, and the error when the
    node is not found.
  - **Key**: `object.query-keys.test.ts` adds a case for `relationshipLineage`.
  - **Object details tabs**: `object-details-tabs.test.tsx` mocks `getRelationshipLineageFromApi` in place of the
    count hook, and checks:
    - the tab link keeps its name with the count
    - the tab keeps its width when the button shows
    - the info button opens a popover with the label, the owner row and the source row
    - no info button while the request is pending
  - **IPAM tab**: a new `object-details-tab.test.tsx` checks the blue count and the popover.
  - **End-to-end**: `tests/e2e/objects/test_object_relationships.py` opens the info button of the "Devices" tab and
    checks the owner row and the source row.
- **Rationale**: The constitution requires an end-to-end test for a user-facing feature. The guide prefers
  extending an existing spec, and this one already opens the "Devices" tab.
