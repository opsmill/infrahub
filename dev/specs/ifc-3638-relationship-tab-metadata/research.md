# Research: Owners and sources of a relationship on its tab

Each entry states a decision, why it was taken, and the other options that were considered. The code locations
are on the branch of the relationship metadata popover (#12108), which this work is stacked on.

## R1 - What the API returns for the relationship of a tab

- **Decision**: Read `ownership` and `sources` on the relationship field of the node, with no `edges` and no
  `count`.
- **Rationale**:
  - The relationships shown as tabs have several peers. Their field is a `NestedPaginated<Kind>` type, which has
    `count`, `edges`, `ownership` and `sources` (`schema/schema.graphql`).
  - The owners and the sources exist without peers, so a relationship with no peer returns them too (research R1
    of #12108).
- **Alternatives considered**: None. The API has no other place for the owners of a relationship.

## R2 - Which request loads the owners of a tab, and when

- **Decision**: Each tab sends a request of its own for the owners and the sources of its relationship, the first
  time the tab is hovered or receives the keyboard focus. The relationship count query does not change.
- **Rationale**:
  - The count is not part of the owners, so the count query stays as it is for its 5 callers: the object details
    tab, the IPAM tab, the repository "Objects" tab, the relationship table and its paging
    (`entities/nodes/relationships/ui/queries/get-relationship-count.query.ts::useGetRelationshipCount`).
  - Starting on hover, before the click, gives the request the time the pointer takes to reach the button.
  - A page with many tabs sends no request for the tabs that users never hover.
  - `toLineageMetadata` and `LineageMetadataResponse` are in `entities/nodes/object/api`. An `api/` file must not import
    from another entity, so the query lives in `entities/nodes/object`, which also owns both tab components.
  - The user picked this option on 2026-12-18.
- **Alternatives considered**:
  - **One request for each tab with the count and the owners**: implemented first. The query then did two things,
    and the open relationship fetched its count twice, for the tab and for the table.
  - **The owners in the request of the details page**: the tab relationships are not in that request. Their field
    type requires the peers, so adding them without peers needs a new kind of field in `NodeFieldsWithMetadata`.
    That type change broke about 25 files that read `field.value` or pass the object data as `NodeObject`.
  - **One request for the owners of every tab relationship, sent by the tab bar**: one request for each page, even
    when no tab is hovered.
- **Cost**: the popover shows a loading indicator when it opens before the request ends (FR-012).

## R3 - Names

- **Decision**:
  - `getRelationshipLineageMetadataFromApi`, `getRelationshipLineageMetadata` and `useGetRelationshipLineageMetadata`, after the stack of
    the node popover (`getNodeMetadataFromApi`, `getNodeMetadata`, `useGetNodeMetadata`). They return a
    `LineageMetadata`.
  - No mapper function of its own: the use case returns `toLineageMetadata(field)`.
  - Query key `objectQueryKeys.relationshipLineageMetadata`.
  - Component `RelationshipMetadataTab`, for both relationship tabs (R5).
- **Rationale**: `LineageMetadata` is the name decided for owners and sources together, and the query returns nothing
  else.
- **Alternatives considered**: `RelationshipMetadata`, which reads as the metadata of one link, the meaning of the
  existing `NodeRelationshipMetadata`.

## R4 - Query key and refresh

- **Decision**: `objectQueryKeys.relationshipLineageMetadata` returns
  `[...objectQueryKeys.lists(params), objectId, relationshipName, "lineage"]`.
- **Rationale**:
  - The key starts with `objectQueryKeys.all`, which the add and remove mutations of relationships invalidate
    (`add-relationships.mutation.ts`, `remove-relationships.mutation.ts`). The owners of the tab then load again
    after a change of peers, once they were loaded.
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

- **Decision**: `RelationshipMetadataTab` takes `objectKind`, `objectId`, `relationshipName`, `to`,
  `scrollIntoViewOnActive`, `label`, `badge` and the link content. `RelationshipTab` and the IPAM `ObjectDetailsTab` call the hook and pass their own badge.
  - When the box is hovered, holds a focused element or has its popover open, the badge fades out and scales to
    0.75, and the button fades in from a scale of 0.5. It enters in 250 ms with `ease-out` and leaves in 150 ms with
    `ease-in`, theme values because the lint rule forbids arbitrary ones. The reveal on hover uses `group-hover`,
    which applies only on screens with hover, so a tap never hides the count. With reduced motion, there is no
    transition.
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

- **Decision**:
  - `RelationshipMetadataTab` calls `useGetRelationshipLineageMetadata` with `enabled` set once the box receives a
    `pointerenter` or a `focus` event. The popover content shows `LoadingIndicator` while the request is pending and
    `ErrorScreen` when it fails, as the node popover does.
  - The badge is unchanged: the spinner while the count loads on the object details tab, an empty blue badge on the
    IPAM tab, as today. The info button shows on hover in both cases.
- **Rationale**: FR-006, FR-011 and FR-012. The query runs in the tab, not in the popover content, because the
  content only mounts when the popover opens.

## R9 - Tests

- **Decision**:
  - **Request**: `get-relationship-lineage-metadata-from-api.test.ts` checks that the request selects `ownership` and
    `sources` on the relationship, without its peers, for the node ID, the branch and the date.
  - **Use case**: `get-relationship-lineage-metadata.test.ts` checks the mapped owners and sources, and the error when the
    node is not found.
  - **Key**: `object.query-keys.test.ts` adds a case for `relationshipLineageMetadata`.
  - **Object details tabs**: `object-details-tabs.test.tsx` mocks the use case `getRelationshipLineageMetadata`, which
    returns domain data, and keeps the mock of the count query. Component tests mock the use case, never the `api/`
    function, which only its own test and the use case test mock. It checks:
    - the tab link keeps its name with the count
    - no request before the tab is hovered, and one request after
    - the info button opens a popover with the label, the owner row and the source row, and no Edit button
    - the tab keeps its width when the button shows
    - the "Objects" tab of a repository has no info button
  - **IPAM tab**: `object-details-tab.test.tsx` checks the link name and the popover rows.
  - **End-to-end**: `tests/e2e/objects/test_object_relationships.py` opens the info button of the "Devices" tab and
    checks the owner row and the source row.
- **Rationale**: The constitution requires an end-to-end test for a user-facing feature. The guide prefers
  extending an existing spec, and this one already opens the "Devices" tab.
