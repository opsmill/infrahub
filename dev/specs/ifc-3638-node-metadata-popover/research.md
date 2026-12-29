# Research: Owners and sources in the node metadata popover

The facts about the API come from the code of the backend branch that this work is stacked on, and from
`schema/schema.graphql` on this branch. The code decisions were taken with the user during the idea review of
2026-12-17, before this spec.

## R1: Where the code lives

- **Decision**: In `entities/nodes/object`, with the ownership vocabulary in its own files of `domain/model/`, its
  rules in `domain/rules/`, and the rows in `ui/metadata/`.
- **Rationale**: `nodes/object` already owns the popover of a node, the `NodeMetadata` type and the metadata filter
  definitions. The entity rules (`dev/knowledge/frontend/entities-structure.md`, "When to split a concept out") give
  a new concept its own files inside the layer folders.
- **Alternatives considered**: A new entity `entities/nodes/metadata`, which would own the query, the rows and both
  popovers. A new entity `entities/ownership`, for the owners and the sources only. Both need the URL and label
  helpers of `nodes/object`, while the field rows of `nodes/object` would need their rows, so the two entities would
  import each other.

## R2: How the popover loads the owners and the sources

- **Decision**: Keep the query that `api/get-node-metadata-from-api.ts` builds for each kind, and add `ownership`
  and `sources` to its selection. Type the response by hand as `NodeMetadataResponse` and convert it in a mapper in
  `api/`. The type takes the metadata node from the generated `InfrahubMetadataNode` and the origin from the
  generated `InfrahubOwnership`.
- **Rationale**: The popover keeps one request, sent when it opens, with its query key and its loading state. The
  response of a query built at runtime is `any` (`shared/api/graphql/client.ts::graphqlClient.query`), so the
  response type is written by hand. A renamed field of the metadata node, or a renamed origin, fails to compile in
  the mapper. A renamed `ownership`, `sources`, `owners` or `origin_node` still compiles.
- **Alternatives considered**: One fixed `graphql()` query on the generic `CoreNode` query, which gql.tada types from
  `schema/schema.graphql`. It removes the `any` and sends the same query text for every kind, but a branch is not a
  `CoreNode`, so the branch header would need its own popover. The user chose the query for each kind.

## R3: Where the selection of the metadata lives

- **Decision**: Keep `nodeMetadataFragment` in `shared/api/graphql/fragments.ts`, next to `nodeCoreFragment`, and
  add the owners and the sources to it there, as `lineageMetadataFragment`, which `nodeMetadataFragment` spreads.
  `lineageMetadataFragment` selects what `LineageMetadataResponse` types and `toLineageMetadata` maps (R6).
- **Rationale**: Every node has `node_metadata`, so its selection knows no entity, and other queries can reuse it.
- **Alternatives considered**: Moving it into `get-node-metadata-from-api.ts`, its only importer today. A shared
  fragment of the dates, extended with the owners and the sources in the entity: two places for one selection.

## R4: What the API returns, and what the mapper makes of it

- **Decision**: The mapper returns one of three owner statuses, from `origin` and `owners` only:

  | API `origin` | API `owners`, deleted ones included | `status` |
  | --- | --- | --- |
  | null | empty | `not-set` |
  | not null | empty | `no-owner` |
  | not null | at least one | `owners` |

  The mapper does not read `state`.
- **Rationale**:
  - `backend/infrahub/core/ownership/resolution.py::resolve_node_ownership` returns the owners of the first level
    of the lineage that has owners or "no owner": the node, its profiles by priority, its copy from an object
    template, then each parent. It gives `origin` `SELF`, `PROFILE`, `TEMPLATE` or `PARENT`, and null when no level
    sets anything.
  - A node set to no owner has the origin `SELF` and no owners. A node whose parent is set to no owner has the
    origin `PARENT` and no owners.
  - `state` says what a user set on the node itself: `INHERIT` covers both "nothing set" and "inherits from a
    parent", which the popover shows differently.
- **`origin_node`**: For `SELF` it is the node itself, so the mapper drops it. For the other origins it is the
  profile, the template or the parent.
- **`OBJECT`**: The origin that a field takes from its node. A node never has it, so the mapper throws an error
  that the popover shows, instead of showing a wrong origin.

## R5: Owners, sources and origin nodes as `NodeCore`

- **Decision**: The mapper converts each existing owner, source and origin node to a `NodeCore`, with `kind` as
  `__typename`. It counts the deleted ones instead of listing them. A deleted origin node becomes null.
- **Rationale**:
  - The existing helpers then work unchanged: `domain/rules/get-node-label.ts::getNodeLabel`,
    `ui/routing/object-urls.ts::getObjectDetailsUrl`, and `useSchema(__typename)` for the icon and the badge of a
    profile or a template.
  - `backend/infrahub/graphql/resolvers/ownership.py` returns a deleted node with its ID only, and `kind`,
    `display_label` and `hfid` all null. A deleted node has no `__typename`, so it cannot be a `NodeCore`, and users
    view nothing of it but "Deleted owner".
  - The origin enum still gives the word for a deleted origin node: "Inherited from a deleted template".
- **Alternatives considered**: `NodeCore | { id: string; is_deleted: true }` in the lists. It keeps the IDs, but
  every caller handles the deleted case.

## R6: The branch case

- **Decision**: The domain type has `ownership: Ownership | null` and `sources`, as the API does. `ownership` is
  null for a node that cannot have owners or sources, and the popover then shows neither row. The two fields form
  `LineageMetadata`, which `NodeMetadata` extends next to `UserTimestampMetadata`:
  - the response has `LineageMetadataResponse`, and `toLineageMetadata` maps one to the other
  - `LineageMetadataRows` renders the owner row and the source row, or nothing when `ownership` is null
- **Rationale**:
  - The branch query returns the same `InfrahubNodeMetadata` type (`schema/schema.graphql::InfrahubBranchEdge`). Its
    `ownership` is nullable, and
    `backend/infrahub/graphql/resolvers/ownership.py::OwnershipGraphqlResolver.resolve_ownership` returns null when
    the parent holds no reference to a node, as for a branch. `sources` is then empty.
  - The user documentation calls owners and sources together data lineage: "Data lineage tracks the origin and
    ownership of the data" (`docs/docs/objects/metadata.mdx`). The attribute types of the API carry the same
    `ownership` and `sources`, so the same types, mapper and rows can serve them.
- **Alternatives considered**: One `ownersAndSources` field, null for a branch. It names the case in the type, but
  it nests "owner" three levels deep, keeps the deleted counts in two places, and departs from the API's shape.

## R7: Order of owners and sources

- **Decision**: The popover keeps the order in which Infrahub returns the owners and the sources. Nothing sorts them.
- **Rationale**: Decided with the user after review: the popovers of fields keep the order of the API too, so the
  same owners show in the same order everywhere.
- **Alternatives considered**: Sorting by display label in the mapper, built first and then removed. A sort by code
  unit put capitalised names before lowercase ones, and a sort with `localeCompare` fixed that, but the order still
  differed from the rest of the API.

## R8: Layout of the rows

- **Decision**: A description list (`dl`) in which a row can turn its value into a button that opens a card under
  the row, inside the popover. Each row is a `Disclosure` from `react-aria-components`, built from parts as
  React Aria builds its own: `MetadataRowValue` for a value that opens nothing, or `MetadataRowTrigger` (the
  `Button slot="trigger"`) and `MetadataRowPanel` (the `DisclosurePanel`, in a `dd` of its own because the panel
  renders a `div`). `Disclosure` keeps the open state and sets `aria-expanded` and `aria-controls`.
- **Alternatives considered** for the API of a row: `value` and `details` props, and two components, one for each
  shape of row.
- **Rationale**: This is the layout of the chosen prototype. `shared/components/table/property-list.tsx::PropertyList`
  is a table, and a table row cannot hold a card that uses the full width. `shared/components/display/detail-row.tsx::DetailRow`
  has no card either, and `shared/components/ui/accordion.tsx::Accordion` puts its title and its chevron across the
  full width, so the label and the value would not align with the rows that do not open.

## R8b: Long lists in a card

- **Decision**: The names of a card scroll inside it after about 6 lines (`max-h-52`). The origin line above them and
  the line of the deleted ones below them stay in view.
- **Rationale**: When the whole popover scrolls, the dates and the row that the user opened leave the view.
  `max-h-52` is the Tailwind height closest to 6 lines of 33 px; Biome refuses an arbitrary value.
- **Alternatives considered**: Scrolling the whole popover, as the prototype does.

## R9: Long names

- **Decision**: The name truncates on one line, and its `title` attribute holds the full name.
- **Rationale**: The browser shows the full name on hover with no code.
- **Alternatives considered**: A component that opens a `Tooltip` from `@infrahub/ui` only when the name is cut off,
  as the prototype does. It needs a ref, state and a width check for the same information.

## R10: Dates

- **Decision**: Each date row shows `formatDate(date, "relative")`, "by" and the account, then
  `formatDate(date, "datetime")` under it, through `useFormatDate`.
- **Rationale**: `dev/knowledge/frontend/date-rendering.md` allows `useFormatDate` when the code needs a date as a
  string. `DateDisplay` shows the full date in a tooltip only, and the prototype shows it on a second line.
- **System account**: The backend names it `SYSTEM_USER_ID = "__system__"` (`backend/infrahub/core/constants/__init__.py`).
  The popover keeps showing its name without a link, as today. The ID moves from the component to a constant in
  `domain/model/`.

## R11: Badges of profiles and templates

- **Decision**: Extract the badges of a profile and of an object template from
  `ui/metadata/field-metadata-popover.tsx` into `ui/metadata/` components that both popovers use.
- **Rationale**: The new rows show the same badges (FR-009). One copy avoids two looks for the same source until the
  field popovers change in the next pull request.

## R12: Tests

- **Decision**:
  - The mapper has a unit test for each row of the table in R4, for deleted owners, sources and origin nodes, for
    keeping the order of the API, and for the branch case.
  - The component test of the popover mocks `graphqlClient.query` with responses in the API's shape, as
    `entities/repository/api/*-from-api.test.ts` do, opens the popover and checks the rows. It runs the query hook,
    the use case and the mapper for real. It does not mock the query hook.
  - The browser tests that read "Created at", "Created by", "Updated at" or "Updated by" in the popover change to the
    new rows: `tests/e2e/objects/test_object_details.py`, `tests/e2e/objects/test_artifact.py`,
    `tests/e2e/branches/test_branches.py`, `tests/e2e/branches/test_branch_details.py` and
    `tests/e2e/resource-manager/test_resource_pool.py`. The other tests that match these words read filters and
    sort options, not the popover.
  - One browser test sets 2 owners on a node, opens the popover and checks "2 owners" and the card.
- **Rationale**: The constitution allows mocks for an external HTTP API, and the GraphQL client is that boundary.
  The display part of the popover is not exported, so the component test goes through the popover, as a user does.
