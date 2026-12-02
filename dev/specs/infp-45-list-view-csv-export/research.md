# Research: Export a List View to a CSV File

Phase 0 output for [plan.md](plan.md). Each entry records a decision, why it was taken, and what else was considered. Code locations are given as `path::symbol`; paths under `frontend/app/src/` are shortened to start at `entities/` or `shared/`.

## R1. Where the file is built

- **Decision**: The browser builds the CSV file. It reads the nodes through GraphQL, the way the list view does, and starts the download itself.
- **Rationale**:
  - The existing GraphQL permission checks apply unchanged (FR-008).
  - No REST endpoint is added. `backend/AGENTS.md` lists new REST endpoints under "Ask First" and asks to serve client needs through existing GraphQL queries first.
  - The browser knows how many nodes it has read, so the dialog can show accurate progress (FR-022).
  - The download is offered only after the last page has arrived, so no partial file is possible (FR-023).
- **Alternatives considered**: The API server builds the file and streams it through a new REST endpoint.
  - Rejected because it needs a new public contract and permission checks written by hand. The server would also have to rebuild the list view's query from its URL state.
  - A failure partway through can only break the connection, which conflicts with FR-023.
  - The grilling session that produced the spec compared the two paths and chose the browser.

## R2. The export's own GraphQL query

- **Decision**: Add `entities/nodes/object/api/get-objects-for-export-from-api.ts::getObjectsForExportFromApi`. It builds one page query:
  - Root field: the list's selected kind.
  - Arguments: the list's filters and sort, built with the existing `shared/api/graphql/utils.ts::addFiltersToRequest` and `::addOrderByToRequest`.
  - Selection, only for the export's columns:
    - `shared/api/graphql/fragments.ts::nodeCoreFragment` (`id`, `display_label`, `hfid`, `__typename`)
    - `{ value }` for each exported attribute
    - `{ node { id hfid display_label } }` for cardinality-one relationships, and `{ edges { node { id hfid display_label } } }` for cardinality-many
    - `node_metadata` on the edge, when the metadata option is on
  - Variables: `limit` and `offset` are GraphQL variables. `ids` is also a variable, for the selection export (R14).

  [contracts/graphql-requests.md](contracts/graphql-requests.md) has the shape.
- **Rationale**:
  - `dev/knowledge/frontend/entities-structure.md` says "A new feature's data need gets its own query", and values that change between requests are sent as variables.
  - The list view's selection is driven by list-view rules that differ per list:
    - the object list uses `entities/nodes/object/domain/use-cases/get-objects.ts::getObjects`
    - the IPAM lists use `entities/ipam/ip-prefixes/domain/use-cases/get-ip-prefix-list.ts::getIpPrefixList` and `entities/ipam/ip-addresses/domain/use-cases/get-ip-address-list.ts::getIpAddressList`, which add counts and the availability path
  - One export query driven by the exported columns covers every list with one code path.
- **Alternatives considered**:
  - Calling `getObjects` in a loop. It fetches what the list view's visibility rules select, not what the export needs. It has no `ids` support, and it doesn't serve the IPAM lists.
  - Calling the IPAM query functions for IPAM lists. This would add a second path, and they request counts the file doesn't contain.

## R3. Filters, including the fixed scope of the IPAM lists

- **Decision**: The export uses `[...baseFilters, ...filters]`, the same list the IPAM tables send:
  - `filters` comes from `entities/nodes/object/ui/object-table/object-table-context.tsx::useObjectTableContext`.
  - `baseFilters` is a new optional `ObjectsManagerToolbar` prop that `IpPrefixManager` and `IpAddressManager` pass along. It holds the IPAM lists' fixed filters: `ip_namespace__ids` on the list pages, and `parent__ids` or `ip_prefix__ids` on a prefix's tabs.

  The export also drops any `include_available` filter before building the query.
- **Rationale**:
  - The fixed scope is not in the table context today. The managers hand it only to their tables (`entities/ipam/ip-prefixes/ui/ip-prefix-table.tsx::IpPrefixTable`, which computes `allFilters`).
  - Without that scope the export would read the whole namespace, or every namespace, which breaks FR-003.
  - The backend adds available rows only when `include_available` is true (`backend/infrahub/graphql/resolvers/ipam.py::ipam_paginated_list_resolver`), so dropping the filter guarantees FR-004.
- **Alternatives considered**: Adding `baseFilters` to `ObjectTableProvider`'s context. This is equally small, but the tables don't need it, so it would widen a shared context for one reader.

## R4. Sort order

- **Decision**: The export sends the sort value the list's table sends: `customSort` from `entities/nodes/sort/ui/hooks/use-sort.ts::useSort`. When the user hasn't chosen a sort, it is `null`, and no `order` argument is sent, as in the list view (`entities/nodes/object/ui/object-table/object-table.tsx::ObjectTable`).
- **Rationale**: The same arguments give the same order, and offset pagination is stable when every page is read at one moment (R5).
- **Known difference**: Without a sort, a prefix's child prefixes and IP addresses tabs read through the "with availability" query (`entities/ipam/ip-availability/domain/rules/should-exclude-ip-availability.ts::shouldExcludeIpAvailability`). The export reads without it. The real rows are expected in the same order, and the IPAM E2E test checks it for SC-002.

## R5. One moment for every request

- **Decision**: At export start, the use case fixes `atDate` to the time-machine date when one is set (`shared/stores/time.atom.ts::datetimeAtom`), otherwise to `new Date()`. It passes `atDate` as `context.date` to the count request and to every page request, which adds `?at=` to the GraphQL URL (`shared/api/graphql/client.ts::createGraphqlClient`). The same moment goes into the file name (FR-025).
- **Rationale**: When `date` is null, each request resolves at the server's own "now", so a change made during the export could move a node between pages. A fixed `at` gives FR-005.
- **Risk**: The browser's clock sets the moment. If it runs behind the server's, the export misses changes from the last few seconds. No backend check rejects an `at` in the near future, and none was found in `backend/infrahub/core/timestamp.py`.

## R6. Count, limit and an empty result

- **Decision**:
  - **Count:** The use case first calls `entities/nodes/object/domain/use-cases/get-objects-count.ts::getObjectsCount`, with the export's filters and the fixed `atDate`.
    - Above `EXPORT_NODE_LIMIT` (10,000), it returns a refusal with the count and the limit (FR-020).
    - At 0, it returns "no nodes": the dialog states that no nodes match, and nothing is downloaded.
  - **The Export button** reads the list's cached count through `entities/nodes/object/ui/queries/get-objects-count.query.ts::useObjectsCount`, with the same filters. It is disabled at 0 (FR-009).
  - **Reading:** The page loop runs until the count is reached or a page returns fewer nodes than the page size.
- **Rationale**:
  - The list view's count uses the same filter helper, so the two agree.
  - Reading the count at the fixed moment settles the item the clarification session deferred: the count and the nodes come from the same moment.
  - The zero case at export time covers nodes deleted after the button was enabled.

## R7. Page size and request pattern

- **Decision**:
  - Pages are read one after another, starting at `EXPORT_PAGE_SIZE = 500` nodes.
  - The first implementation task measures an export of 10,000 nodes ([quickstart.md](quickstart.md), scenario 9) and tunes the page size.
  - If the export still takes more than 1 minute, the fixed limit is lowered, as the spec's Assumptions require.
- **Rationale**:
  - The backend sets no upper bound on `limit`: `backend/infrahub/graphql/resolvers/resolver.py::validate_offset_and_limit` rejects only negative values.
  - The list view uses at most 200 per page (`shared/utils/pagination.ts::MAX_PAGE_SIZE`), which would take 50 requests for 10,000 nodes.
  - Reading one page at a time keeps the load on the server like a user scrolling quickly.
  - Every GraphQL request already carries `X-Priority: high` (`shared/api/priority/index.ts::DEFAULT_PRIORITY`), and there is no per-request priority for GraphQL.
  - A request the server sheds because it is busy is retried by `shared/api/rate-limit/retrying-fetch.ts::retryingFetch`.
- **Alternatives considered**: Several pages at once, as `shared/libs/graphiql/use-graphiql-transport.ts::useGraphiqlTransport` does. This is kept as a tuning option if the measurement misses SC-001, but not as the starting point.

## R8. Which columns are exported

- **Decision**: The export button reads the list's visible fields in screen order from the hook the columns picker uses, `entities/nodes/columns/ui/hooks/use-column-visibility.ts::useColumnVisibility`, with the list's `columnSurface`:
  - The visible fields are `columnSchemas.filter((field) => columnVisibility[field.name] !== false)`.
  - Only lists whose table follows the column-visibility parameters (`supportsColumnVisibility`) offer the export (R15), so the visible fields always match the screen.
  - The IP prefix and IP address tables put some columns first (`IP_PREFIX_TABLE_COLUMN_ORDER`, `IP_ADDRESS_TABLE_COLUMN_ORDER`). The IPAM managers pass that order to the toolbar, and `entities/nodes/object/domain/rules/order-export-fields.ts::orderExportFields` applies it to the visible fields.
  - A new pure rule, `entities/nodes/object/domain/rules/get-export-columns.ts::getExportColumns`, builds the file's columns:
    - `id`, `hfid`, `display_label` and `kind`
    - then the visible fields, with Password, HashedPassword, JSON, List and Any attributes removed (FR-016)
    - then the four metadata columns when the option is on
- **Rationale**:
  - No single existing function returns the final visible list. `useColumnVisibility` returns the default and revealed fields, and the table hides the fields marked `false` when it renders.
  - The IPAM lists don't apply `entities/schema/domain/model/attribute-kind.ts::ATTRIBUTE_KINDS_FOR_LIST_VIEW` (`getPrefixAttributesVisibleInListView` removes fixed names only), so the export applies FR-016 itself.
  - `_resource_from_pool` relationships are already excluded from the candidates (`entities/nodes/columns/domain/rules/get-column-candidates.ts::getColumnCandidates`).
- **Note**: For an attribute allocated from a resource pool, the list cell shows the pool's peer (`getObjectFieldsColumns`). The export writes the attribute's stored value instead (FR-015).

## R9. Generic list views

- **Decision**: The query root is the list's `selectedSchema.kind`. The `kind` column is each node's `__typename`.
- **Rationale**: `ObjectTableProvider` resolves `selectedSchema` to the only inheriting kind, the `kind` URL parameter, or the generic itself. For a generic, only the generic's fields are requested, as in the list view. The backend sets `__typename` to the concrete kind (`backend/infrahub/graphql/types/interface.py::InfrahubInterface.resolve_type`).

## R10. Cell values

- **Decision**: A pure rule, `entities/nodes/object/domain/rules/get-export-cell-value.ts::getExportCellValue`, turns one node and one column into text. [contracts/csv-file.md](contracts/csv-file.md) has the full table. The values come from these sources:
  - `hfid` is a string array or null in GraphQL (`entities/nodes/object/domain/model/node.ts::NodeCore`); the export joins its parts with `__`.
  - A Dropdown's `value` is the stored choice name; `label` is separate and not requested.
  - DateTime attribute values come back as they were written (`backend/infrahub/core/attribute.py::DateTime` has no serializer). The rule parses them with `date-fns` (already a dependency) and writes UTC ISO 8601 (`2026-11-30T14:05:00Z`). It writes the value unchanged when it can't parse it.
  - Metadata `created_at` and `updated_at` are GraphQL `DateTime` scalars with an offset, converted the same way. `created_by` and `updated_by` are accounts, written as their display labels.
  - Booleans are written as `true` or `false`, and null or empty values as an empty cell.
- **Rationale**: The list view formats cells for display (labels, the user's date format and time zone, `-` for empty values). None of that suits a file that is read by tools. No helper joins HFID parts with `__` today; `entities/nodes/object/domain/rules/get-node-label.ts::getNodeLabel` joins with a comma and a space for display.

## R11. Writing the file

- **Decision**: A pure rule, `entities/nodes/object/domain/rules/build-csv-file.ts::buildCsvFile`, takes the header, the rows and the separator, and writes the file:
  1. It applies the formula guard (FR-018), then the quoting (FR-019), to every cell.
  2. It joins cells with the separator and lines with `\r\n`.
  3. It puts a byte-order mark (`﻿`) at the start.
- **Rationale**: The rules are small and pure, and Vitest unit tests cover them fully. The frontend has no CSV writer; `shared/components/editor/csv-table.tsx` only parses CSV for display. RFC 4180 output doesn't justify a new dependency (constitution VII).

## R12. Download, cancellation and progress

- **Download**:
  - **Decision**: `entities/nodes/object/ui/hooks/use-export-objects.ts` starts the download through a function local to that file:
    1. It creates a `Blob` of type `text/csv;charset=utf-8`.
    2. It creates an object URL, sets it on an anchor, adds the anchor to the page, clicks it and removes it. Some browsers ignore a click on a link that is not in the page.
    3. It revokes the object URL 40 seconds later, because some browsers read the file after the click returns.
  - **Rationale**: `shared/components/download.tsx::Download` always renders a link and never revokes its object URL. The only programmatic precedent is in the schema-visualizer submodule, which the app can't import. A shared helper would have one caller, and constitution VII asks for two before extraction.
- **Cancellation**:
  - **Decision**: The use case takes an `AbortSignal` and checks it before each page and before returning. Closing the dialog aborts it. A page request already sent completes, and its result is discarded.
  - **Rationale**: `shared/api/graphql/client.ts::graphqlClient` has no per-request `AbortSignal`. Adding one would change shared code for a request that ends within seconds anyway.
  - **Alternative**: Add an optional `signal` to `QueryArgs` and pass it as urql `fetchOptions`. This is deferred until another caller needs it.
- **Progress**:
  - **Decision**: The dialog shows a progress bar built on react-aria `ProgressBar`, kept inside the dialog's module.
  - **Rationale**: `@infrahub/ui` has no progress bar. Its `Meter` has `role="meter"`, which is meant for a level, not for a task in progress. One caller doesn't justify a design-system component yet; it moves to `@infrahub/ui` when a second caller appears.

## R13. Dialog building blocks and remembered separator

- **Decision**: The dialog uses these existing components:
  - the `Modal` from `@infrahub/ui`; its `onOpenChange(false)` cancels the export
  - `shared/components/aria/radio-group.tsx::RadioGroup` and `::Radio` for the separator
  - the `Checkbox` from `@infrahub/ui` for metadata
  - the `Tooltip` from `@infrahub/ui` and `Button` with `isDisabledAndFocusable`, for disabled controls that explain why, following `shared/components/form/object-create-form-trigger.tsx::ObjectCreateFormTrigger`, which sits in the same toolbar

  The separator is stored with jotai `atomWithStorage` and `getOnInit: true` in `entities/nodes/object/ui/object-export/csv-separator.atom.ts`. When the stored value is not `,` or `;`, the default is used.
- **Rationale**: These are the existing patterns, and the atom matches `entities/navigation/stores/search-case-sensitive.atom.ts::searchCaseSensitiveAtom`. The domain layer may not read browser storage, so the atom lives in `ui/`.

## R14. Exporting selected rows (P2)

- **Decision**:
  - The selection toolbar (`entities/nodes/object/ui/object-table/toolbar/object-table-toolbar.tsx::ObjectTableToolbar`) gets an Export action. It opens the same dialog with the selected node IDs.
  - The use case passes the IDs as the `ids` variable, together with the list's sort, so the file follows the list's order.
  - The count request also filters on those IDs, so nodes deleted since they were selected are left out.
  - The selection toolbar can't reach the IPAM base filters, so the selection export sends the IDs with the list's own filters only. The IDs already pin the nodes.
- **Rationale**:
  - The selected rows are already loaded (`table.getSelectedRowModel()`), but they lack metadata, and they were read at different moments.
  - Reading by ID at one moment keeps the rules identical to the main export.
  - `addFiltersToRequest` drops a top-level `ids` filter, because it accepts only `field__operator` names, so the IDs go in as a variable.

## R15. Where the Export button appears

- **Decision**: Add the button to `entities/nodes/object/ui/objects-manager-toolbar.tsx::ObjectsManagerToolbar`. It is shown only to signed-in users, read from `entities/authentication/ui/auth-provider.tsx::useAuth` (FR-007).
- **Rationale**: The toolbar serves all the lists in FR-001 at once:
  - the object list (`entities/nodes/object/ui/objects-manager.tsx`)
  - the IP prefix and IP address lists and a prefix's tabs (`entities/ipam/ip-prefixes/ui/ip-prefix-manager.tsx::IpPrefixManager`, `entities/ipam/ip-addresses/ui/ip-address-manager.tsx::IpAddressManager`)

  The toolbar also renders on the five role-management pages (`pages/role-management/*.tsx`). Their tables (for example `entities/role-manager/ui/account-table.tsx::AccountTable`) show a fixed set of columns and send no sort, so an export there would not match the screen. The button and the selection action therefore show only when the table context has `supportsColumnVisibility`, which is true for exactly the object list and the two IPAM managers. The same check hides the selection action on relationship tabs and on the proposed changes list.

## R16. Metadata on IPAM lists

- **Finding**: `backend/infrahub/graphql/manager.py` serves the top-level `BuiltinIPPrefix` and `BuiltinIPAddress` fields with `backend/infrahub/graphql/resolvers/ipam.py::ipam_paginated_list_resolver`. That resolver builds each edge as `{"node": ...}` without `node_metadata`, while `default_paginated_list_resolver` fills it. An IPAM export with metadata would therefore have empty metadata columns.
- **Decision**: The user chose to disable the metadata option on the IPAM lists, with a tooltip (FR-017, recorded in the spec's Clarifications). The dialog disables it when the list's kind is `BuiltinIPPrefix` or `BuiltinIPAddress` (`KINDS_WITHOUT_NODE_METADATA` in `entities/nodes/object/domain/model/object-export.ts`), the two kinds this resolver serves. This covers the IPAM lists, which always query these generics, and the object list views of the two generics, such as `/objects/BuiltinIPPrefix`.
- **Alternatives considered**:
  - Fill `node_metadata` in the IPAM resolver. This is a backend change, left as a follow-up.
  - Read metadata with a second query by node ID. This depends on view permission for the kind that query uses, which a user who can view the IPAM list may not have.

## R17. Tests

- **Decision**:
  - **Vitest unit tests** for each new rule:
    - `get-export-columns`
    - `get-export-cell-value`
    - `build-csv-file`
    - `get-export-file-name`
    - the `export-objects` use case, with the API module mocked
  - **Vitest component tests** for:
    - the Export button: hidden, disabled with tooltip, enabled
    - the dialog: options, the IPAM metadata tooltip, progress, refusal, failure, and cancel on close
  - **pytest-playwright E2E tests**, capturing the file with `page.expect_download()` and reading it with Python's `csv` module and the `utf-8-sig` encoding:
    - `tests/e2e/objects/test_object_list_export.py` (`shard_sites_b`, `data_sites`) for a filtered device list
    - `tests/e2e/ipam/test_ip_prefix_list_export.py` (`shard_foundation`, `data_ipam_pools`) for a prefix's child prefixes tab
- **Rationale**: Constitution IV requires E2E tests for user-facing features. No E2E test checks a download today, so these establish the pattern. The guides for unit and component tests are `dev/guides/frontend/writing-unit-tests.md` and `writing-component-tests.md`: one GIVEN, WHEN and THEN per test, and factories from `frontend/app/tests/fake/`.

## R18. Documentation and changelog

- **Decision**:
  - Add a new page, `docs/docs/objects/export-to-csv.mdx`, to the Objects group in `docs/sidebars.ts` and to the "In this section" list of `docs/docs/objects/overview.mdx`.
  - Add one `added` changelog fragment through the `creating-changelog-entries` skill.
- **Rationale**: No docs page describes the list view today. `docs/docs/objects/import-from-csv.mdx` covers the reverse direction, so an export page next to it is easy to find. The page covers:
  - the limit and the command-line alternative (`infrahubctl object get <Kind> --output csv`)
  - the separator choice
  - the byte-order mark note for scripts
  - that metadata is not available on IPAM lists
