# Shared Components Inventory

> Part of: `dev/knowledge/frontend/`

A discovery map of reusable primitives and entity components. **Look here before adding UI or changing the same behavior in several components.** Reuse includes composed controls, metadata displays, actions, and layouts as well as pickers and form inputs.

The dependency rule still applies: `app → pages → entities → shared`. Cross-entity reuse goes through another entity's `domain/` or `ui/` — never `api/`.

The [component extraction guidelines](../../guidelines/frontend/component-patterns.md#extract-repeated-ui-behavior-during-implementation)
define when repeated behavior needs a component and when similar markup should stay separate.

## When to use what

### Picking an existing object (single)

| Need | Use | Location |
|------|-----|----------|
| Pick a peer in a form (with `react-hook-form`) | `PeerField` | `shared/components/form/fields/peer.field.tsx` |
| Pick a peer outside a form | `PeerInput` | `shared/components/inputs/peer.tsx` |
| Resolve a single object by UUID | `useGetObject({ objectId, objectSchema })` | `entities/nodes/object/ui/queries/get-object.query.ts` |
| Searchable + paginated list of one peer kind | `RelationshipComboboxList` | `entities/nodes/relationships/ui/relationship-combobox-list.tsx` |
| Hierarchical (parent/child) peer list | `RelationshipHierarchicalComboboxList` | `entities/nodes/relationships/ui/relationship-hierarchical-combobox-list.tsx` |
| Add-relationship action button | `AddRelationshipAction` | `entities/nodes/relationships/ui/add-relationship-action.tsx` |

**Never** hand-build a `gql` query string + `graphqlClient.query` to resolve a single node. That bypasses caching, branch context, and the entity layer. Use `useGetObject`.

### Picking a node kind

| Need | Use | Location |
|------|-----|----------|
| Select a single schema kind in a form | `NodeKindField` | `shared/components/form/fields/node-kind.field.tsx` |
| Select a single schema kind outside a form | `NodeKindSelect` | `shared/components/inputs/node-kind-select.tsx` |
| Multi-select kinds (chips) | `KindMultiSelect` | `shared/components/inputs/kind-multi-select.tsx` |
| Filter system namespaces from a kind list | Use the schema metadata — **do not** hardcode `["Core", "Internal", ...]` on the client | The backend already filters |

### Picking primitive values

| Need | Use | Location |
|------|-----|----------|
| Combobox (single value) | `Combobox` | `shared/components/ui/combobox.tsx` |
| "Load more" option that fetches the next page at the end of a paginated `Combobox` or `Command` list | `ComboboxLoadMoreItem` — pass the infinite query's state as `hasNextPage={hasNextPage}`, `isFetchingNextPage={isFetchingNextPage}` and `onLoadMore={fetchNextPage}`. A react-aria `ListBox` uses `ListBoxLoadMoreItem` from `@infrahub/ui` instead | `shared/components/ui/combobox.tsx` |
| Command palette pattern | `Command` | `shared/components/ui/command.tsx` |
| Dropdown menu | `Menu`, `MenuTrigger` | `@infrahub/ui` |
| Date picker | `DatePicker` | `shared/components/inputs/date-picker.tsx` |
| Color picker | `ColorPicker` | `shared/components/inputs/color-picker.tsx` |
| Search input | `SearchInput` | `shared/components/inputs/search-input.tsx` |
| Pool select | `PoolSelect` | `shared/components/inputs/pool-select.tsx` |
| Enum select | `Enum` (plus `EnumAddAction`, `EnumDeleteButton`) | `shared/components/inputs/enum.tsx` |

### Form fields (`react-hook-form` integration)

All `.field.tsx` files in `shared/components/form/fields/` wrap a primitive in the `{ source, value }` form-value structure documented in `dev/guidelines/frontend/object-forms.md`.

| Field | Purpose |
|-------|---------|
| `input.field.tsx` | Text input |
| `number.field.tsx` | Numeric input |
| `textarea.field.tsx` | Multi-line text |
| `password-input.field.tsx` | Password with show/hide |
| `boolean.field.tsx` | Boolean (checkbox card) |
| `checkbox.field.tsx` | Boolean |
| `select.field.tsx` | Single-value dropdown |
| `enum.field.tsx` | Enum value |
| `dropdown.field.tsx` | Custom dropdown |
| `radio-card.field.tsx` | One value from a short list, shown as `RadioCard`s with every option visible |
| `datetime.field.tsx` | Date/time picker |
| `color.field.tsx` | Color picker |
| `file.field.tsx` | File upload (uses `FileDropzone`) |
| `json.field.tsx` | JSON editor |
| `list.field.tsx` | List of values |
| `peer.field.tsx` | Single relationship |
| `node-kind.field.tsx` | Schema kind selector |
| `relationships/relationship.field.tsx` | Dispatcher — picks generic or regular relationship field |
| `relationships/generic-relationship.field.tsx` | Relationship to a generic kind: the user picks a kind, then one node, or several nodes of that kind when the relationship is cardinality many. `DynamicForm` sends cardinality many to `relationship-many.field.tsx`, so render this field directly to get the kind picker for several nodes |
| `relationships/regular-relationship.field.tsx` | Relationship to a concrete node kind |
| `relationships/relationship-many.field.tsx` | Many-cardinality relationship |
| `relationships/relationship-hierarchical.field.tsx` | Hierarchical relationship |

**Use `.field.tsx` only inside a `<Form>` from `shared/components/ui/form.tsx`.** Outside a form, use the underlying input from `shared/components/inputs/` or the primitive from `shared/components/ui/`.

For the Cancel and submit buttons of a form that can scroll, use `FormActions` from the same file: see [Building forms](forms.md#keep-the-buttons-in-view-with-formactions).

### Tab bars

| Need | Use | Location |
|------|-----|----------|
| Tab item (active styling, optional scroll-on-active) | `LinkTab` | `shared/components/ui/link.tsx` |
| Whole tab-bar pattern (parent layout + Outlet + LinkTab) | See [route-architecture.md](../../guidelines/frontend/route-architecture.md) | — |

`LinkTab` derives active state from the URL via `useMatch({ path: to, end: true })`; styling, focus ring, and the optional `scrollIntoViewOnActive` flag live inside the component. Wrap the row of `LinkTab`s in `<nav aria-label="Tabs">` for accessibility and E2E selector stability.

When you wrap `LinkTab` for a feature (e.g. `ProposedChangeTab`), keep the prop name `to` — matching react-router's `NavLink`/`Link`. Don't rename to `href` (that's the rendered DOM attribute, not a prop).

### Detail-page outlet context hooks

Every detail page that has tabs exposes its parent-loaded data via a typed `useOutletContext` wrapper. Children read the wrapper, never `useOutletContext` directly:

| Family | Hook | Location |
|---|---|---|
| Generic objects | `useObjectDetailsOutlet()` | `entities/nodes/object/ui/routing/use-object-details-outlet.ts` |
| Branches | `useBranchDetailsOutlet()` | `entities/branches/ui/routing/use-branch-details-outlet.ts` |
| Proposed changes | `useProposedChangeOutlet()` | `entities/proposed-changes/ui/routing/use-proposed-change-outlet.ts` |

Each hook throws if used outside its parent route's `<Outlet>`, so misuse fails loudly during dev. The producer side uses `<Outlet context={... satisfies <Context>} />` to keep producer/consumer in lockstep.

### URL helpers

| Family | Helper | Location |
|---|---|---|
| Generic objects (incl. IPAM, resource manager) | `getObjectDetailsUrl(kind, id?, overrideParams?, tabSegment?)` | `entities/nodes/object/ui/routing/object-urls.ts` |
| Branches | `getBranchDetailsUrl(branchName, tab?, overrideParams?)` | `entities/branches/ui/routing/branch-urls.ts` |
| Proposed changes | `getProposedChangeDetailsUrl(id, tab?, overrideParams?)` | `entities/proposed-changes/ui/routing/proposed-change-urls.ts` |

The `tab` argument on each helper is a string-literal union (e.g. `BranchDetailsTab = "data" | "files" | …`) so callers can't pass an unknown tab.

### Diff rows

Use `DiffFieldRow` in `entities/diff/ui/node-diff/` for attributes and single-peer relationships.
Use `DiffLineageMetadataRows` in the same folder for owner and source changes on fields and peers.
Use `DiffLineageMetadataGroupRow` for the object's own changes and for a field whose only change
is its owners or sources: it shows them under a titled row.
Each change shows the columns that exist for the object, its conflict and, in a proposed change,
its discussions.

### Object field metadata

Render `FieldEditLock` and `FieldMetadata` from `entities/nodes/object/ui/metadata/` beside the value
of an attribute or a relationship of either cardinality. `FieldEditLock` shows the lock and explains
the restriction. `FieldMetadata` renders the info button and the metadata popover. For fields that
are not read-only, the popover includes an edit button that opens the form in place. The button
is disabled when the user cannot edit the field's metadata.

Use `FieldMetadataPopover` directly for a relationship tab or a profile or group in the Profiles
and Groups card. It renders its `children` below a header with an optional field label and action.
With `revealOnHover`, mark the enclosing row with `HOVER_REVEAL_AREA` to reveal the button on hover
or keyboard focus. The button stays visible while the popover is open and on devices without hover.

The content of these popovers, in the same folder:

| Content | Rows | Used by |
| --- | --- | --- |
| `AttributeMetadataList` | Updated, then the owners and the sources of an attribute | Attribute rows |
| `RelationshipMetadataList` | The owners and the sources of a relationship | Relationship rows, both cardinalities |
| `RelationshipPropertiesList` | The `properties` of one link to a peer: source, update time, owner | Profiles and Groups card |

### Owners and sources that a profile or an object template gives

On the details page of a profile or an object template, `TargetLineageMetadataCard`
(`entities/nodes/object/ui/object-details/`) loads the target lineage metadata with
`useGetTargetLineageMetadata` and fills two slots of `ObjectDetailsCard`:

| Slot | Content | Shown |
| --- | --- | --- |
| `summary`, between the card title and the fields | `TargetObjectLineageMetadata`: what each target node gets | Always, also when nothing is given; hidden only where owners do not apply |
| `renderFieldDetails`, under the value of a field | `TargetFieldLineageMetadata`: what that field of each target node gets | Under each field that the profile or the template sets on its target nodes (`isFieldSetOnObjects`, the rule of the form's target group), also when nothing is given |

Both render `TargetLineageMetadataDisclosure` (`entities/nodes/object/ui/metadata/`): the counts in
the trigger, and when open the owners and the sources in one column, or in two columns from the `sm`
breakpoint; a long list scrolls. Given owners have three states
(inherited, none, set). Given sources have two (none, set), because the API has no inherited state for
a list of given sources.

The two slots are generic: `ObjectDetailsCard` and `ObjectDataDisplay` pass `renderFieldDetails` down
to each field row, and `ObjectDataRow` renders the result in its `details` slot. Use them for any
content that belongs to one field of a details card, instead of a new row.

### Running a definition on its target group

Use these parts for a definition that runs on the members of its target group, such as a generator definition or a check definition. The caller keeps its query, its mutation, its query keys and the text of its notifications. The parts take plain values, so `entities/groups/` imports neither `entities/checks/` nor `entities/generators/`. The Run button parts and the run notifications are not about target groups, so they are in `entities/definition-runs/ui/`.

| Need | Use | Location |
|------|-----|----------|
| Run button on a definition's page, with an "All targets" and a "Selected targets" option | `TargetGroupRunButton` — `copy` gives the options menu label, the two option descriptions and the submit label. `onRun` receives no node IDs for "All targets" and the chosen IDs for "Selected targets". `isDisabled` with a `disabledReason` shows the reason in a tooltip; without a reason the button is only disabled | `entities/groups/ui/target-group-run-button.tsx` |
| Choose members of a target group and submit their IDs | `TargetGroupMemberSelectionForm` — searches the group's members, shows the chosen ones as removable badges, and keeps the submit button, named by `submitLabel`, disabled until a member is chosen | `entities/groups/ui/target-group-member-selection-form.tsx` |
| Section of a node's Actions menu that lists the definitions targeting the node | `RunForNodeMenuSection` — `isLoadFailed` and `loadFailedLabel` are required. It renders nothing when `isAllowed` is false. When `isLoadFailed` is true, it shows one disabled item with `loadFailedLabel`, such as "Could not load checks", and the tooltip "Open the menu again to retry." Otherwise it renders nothing when there is no definition, and one `renderItem` result per definition | `entities/groups/ui/run-for-node-menu-section.tsx` |
| "Run {definition}" item in a node's Actions menu | `RunForNodeMenuItem` — when the node is a member of the target group, shows the tooltip "Runs {definition} for {node} only, not for every member of {group}" on hover and on keyboard focus. Otherwise it is disabled with the tooltip "{node} is not a member of the target group {group}". It reads its pending state from the mutation cache with `mutationKey`, so it stays disabled when the menu opens again during the run: give the mutation a key that names the definition, the node and the branch | `entities/groups/ui/run-for-node-menu-item.tsx` |
| Notifications of a run started for one node | `getRunForNodeMutationCallbacks` — returns `onSuccess` and `onError` to pass to the mutation hook, not to `mutate`, because choosing the item unmounts it before the request returns. `onSuccess` calls `showRunForNodeStartedAlert`, which shows the message with a "View task" link; `onError` calls `showRunNotStartedAlert`, which shows "Could not start {run}: {reason}" | `entities/groups/ui/run-for-node-menu-item.tsx`, `entities/definition-runs/ui/run-started-alert.tsx`, `entities/definition-runs/ui/run-not-started-alert.tsx` |
| Notification that a run started from a definition's page | `useShowDefinitionRunStartedAlert` — returns a function that takes the message and the task ID and shows the message with a "View task details" link. On an object's page the link opens the task in the Tasks tab of that object; elsewhere it opens the task's page. Call the hook in the button, because the notification renders outside the page's route | `entities/definition-runs/ui/run-started-alert.tsx` |
| Disabled Run button with the reason in a tooltip | `DisabledRunButton` — stays focusable so the tooltip that shows `reason` opens on hover and on keyboard focus. `TargetGroupRunButton` renders it when it has a `disabledReason`; render it directly for a definition without a target group | `entities/definition-runs/ui/disabled-run-button.tsx` |
| Content of a Run button: a play icon and "Run" | `RunButtonLabel` — `children` replaces "Run"; `isPending` hides the icon while the button shows its pending spinner | `entities/definition-runs/ui/run-button-label.tsx` |

Each entity sends its own request for its definitions and their target groups, from its own `api/` and `domain/use-cases/`, and passes the definitions to `filterDefinitionsTargetingNode` (`entities/groups/domain/use-cases/filter-definitions-targeting-node.ts`). That function keeps the definitions whose target group holds a node of the node's kind. Its `definitionKind`, a plain string, only names the GraphQL operation of the kind-count request.

### Layout

| Need | Use | Location |
|------|-----|----------|
| Horizontal flex layout | `Row` | `shared/components/container.tsx` |
| Vertical flex layout | `Col` | `shared/components/container.tsx` |
| Resizable panels | `ResizablePanelGroup` | `@infrahub/ui` |
| Scrollable area | `ScrollArea` | `@infrahub/ui` |
| Pan/zoom viewport with zoom controls | `PanZoom` | `shared/components/display/pan-zoom.tsx` |
| Tooltip | `Tooltip` | `@infrahub/ui` |
| Popover | `Popover` | `shared/components/ui/popover.tsx` |
| Accordion | `Accordion` | `shared/components/ui/accordion.tsx` |
| Badge | `Badge` | `shared/components/ui/badge.tsx` |
| Before and after values with a change status | `DiffRow`, `DiffBadge`, `BadgeConflict` | `shared/components/display/diff.tsx` |
| Pill that does not link, to keep it out of the Tab order (a clipped table cell) | `Pill` | `shared/components/ui/link-pill.tsx` |
| Count in a rounded badge | `CountBadge` — `variant="raised"` (default) inside a control, such as the filter, sort or columns trigger; `variant="pill"`, smaller and flat, next to a card title or section heading. `hasMore` appends `+`. Place it next to text that names what is counted, because the badge shows only the number | `shared/components/display/count-badge.tsx` |
| Alert with a close button, such as in a toast | `Alert` | `shared/components/ui/alert.tsx` |
| Notice that stays on the page and has no close button | `Notice` — `variant="info"`, `"warning"` or `"danger"` sets the surface, border color and icon. Use `icon` to replace the icon or `icon={null}` to remove it. The caller sets the border sides through `className`, for example `border` for a box or `border-t` under a row | `shared/components/ui/notice.tsx` |
| Pagination (one list per page) | `Pagination` — bound to the page-global `pagination` query-string parameter (`usePagination`), so only one list per page can use it | `shared/components/ui/pagination.tsx` |
| Paginated table footer, one per table | `TablePagination` — controlled (`page`, `onPageChange`); give each pager an `aria-label`. Pair with `useTablePagination({ urlKey })` (`shared/hooks/use-table-pagination.ts`, page in `${urlKey}_page`, one key per table) and `shared/utils/table-pagination.ts` (`PAGE_SIZE`, `getOffset`) | `shared/components/table/table-pagination.tsx` |
| Card with a server-paged table | `PagedTableCard` — region labelled by its title, count badge, fixed-height body, `TablePagination`, and the loading, denied (`UnauthorizedScreen`), failed (`LoadFailedScreen` with "Go to first page" or "Try again"), empty (`NoDataFound`) and page-past-the-end states. Pair with `keepPreviousDataWithin(listKey, hasRows)` (`shared/api/keep-previous-data-within.ts`) as the query's `placeholderData` | `shared/components/table/paged-table-card.tsx` |
| List or table with no rows | `NoDataFound` — `title`, `message` and an optional `icon` | `shared/components/errors/no-data-found.tsx` |
| User has no permission to view the content | `UnauthorizedScreen` — `message` replaces the default text | `shared/components/errors/unauthorized-screen.tsx` |
| First load failed, nothing to show | `LoadFailedScreen` — `ErrorScreen` in a `role="alert"` region, with the message and one action button (`label`, `onPress`, and `isPending` while a retry runs) | `shared/components/errors/load-failed-screen.tsx` |
| Failed refresh or next page under rows that stay loaded | `RetryNotice` — a message and a "Retry" button below the rows. Props: `message`, `isRetrying` and `onRetry`; `label` replaces "Retry" where that word names another action on the page, and `className` adjusts the border and surface. It always renders when mounted, so the caller decides when to show it, for example from the query's `isRefetchError` or `isFetchNextPageError` | `shared/components/errors/retry-notice.tsx` |
| Read-only table that loads more rows as the user scrolls | `Table` with `TableLoadMoreItem` — virtualized, single-line rows; see the table note in `design-system.md` for when to pick it over `DataTable` | `@infrahub/ui` |
| Page header row (title, actions) | `HeaderContainer` | `shared/components/layout/header-container.tsx` |
| Refresh button with "Last data refresh" tooltip | `RefreshButton` — pass the `queryKeys` it invalidates | `shared/components/buttons/refresh-button.tsx` |
| Control shown only on hover or focus of its row or card | `HoverReveal` — put `HOVER_REVEAL_AREA` on the row or card; the content also shows while its menu or popover is open. `showOnTouch` shows it on screens without hover, or else hides it and ignores taps; `isShown` shows it without a hover | `shared/components/display/hover-reveal.tsx` |
| Disclosure in a row of text, whose trigger is as wide as its text | `TrayDisclosure` — the `trigger` text is always visible, and its pill background shows on hover; open, the pill widens into a tray that holds `children` in a card. It adds the chevron, and its negative side margin puts the trigger text in line with the text above it | `shared/components/display/tray-disclosure.tsx` |
| Value on a schema colour, with an optional tooltip | `ColorDisplay` — `className` adjusts its size | `shared/components/display/color-display.tsx` |
| Keyboard shortcut display | `Kbd` | `shared/components/ui/kbd.tsx` |
| Card surface | `Card`, `CardHeader`, `CardContent` | `@infrahub/ui` (see `design-system.md`) |
| Modal/dialog | `Modal`, `ModalOverlay` | `@infrahub/ui` |
| Label and value on one line inside a card, such as a version or an ID | `InfoRow` — `isLoading` shows a skeleton; `isCopyable` adds a copy button | `shared/components/display/info-row.tsx` |
| Button | `Button`, `LinkButton` | `@infrahub/ui` |
| Spinner | `Spinner` | `@infrahub/ui` |

Two limits worth knowing before you pick a paging primitive: `Pagination` always renders "of {count}" and cannot hide the total, so a list that must not show one (`entities/repository/ui/repository-commits-manager.tsx`) uses `DataTable` inside `InfiniteScroll` instead, passing `getRowId={(commit) => commit.hash}` because its rows are not nodes. `DataTable` keys node rows by their `id`; rows that are not nodes must pass `getRowId`, and passing it turns row selection off, because selection hands rows to the node toolbar. Row selection (`enableRowSelection`, `toolbarActions`) is therefore node-only, and the props reject it alongside `getRowId`. Second, `DataTable`'s `isLoading` renders `ObjectTableSkeleton`, whose first column is a checkbox, so a table without row selection shows its own spinner for a next-page fetch rather than passing `isLoading`.

More primitives (`Sheet`, `Tree`, `Menu`, `Select`, `ListBox`, `Autocomplete`, `SortableList`, `Checkbox`, `Popover`, `useDismissGuard`, …) live in `@infrahub/ui` — check `frontend/packages/ui/src/index.ts` first; `design-system.md` owns that inventory.

### Command dialog (`cmdk`)

The search dialog (`entities/search/ui/search-anywhere/`) and `shared/components/ui/command.tsx`
build on `cmdk` 1.1.1:

- `Command.List` is a listbox, and a `Command.Group` may contain only options. Put content that
  is not an option, such as a loading or end-of-list message, after the `Command.Group`, and
  announce it with `aria-live="polite"`, not with `role="status"`, which a listbox may not
  contain.
- `cmdk` keeps the item it selected first when other items mount later. An item that can be
  selected before asynchronous rows load, such as a fixed row, a documentation row or a row
  whose details are still loading, keeps the selection, so Enter opens it instead of the best
  match. Mount such an item after the rows load, or control the selected value.
- With `shouldFilter={false}`, `filtered.count` counts every registered item, the disabled
  loading rows included.
- `cmdk` does not register a `forceMount` item. When one is selected and unmounts, `cmdk`
  keeps its value and selects none of the rows that mount later. A row that shows only while
  `cmdk` counts no rows cannot be a registered item either, because it would count itself and
  hide, so render it as a plain `role="option"` element and open it on Enter from the field.
- When several rows unmount at once, `cmdk` selects the first row again only when the last row
  removed was the selected one, so a new set of rows that replaces the listed rows can leave no
  row selected.
- With a `value` prop, `cmdk` sets `aria-activedescendant` before the rows render the new
  selection, so screen readers are told about the previous row.

### Hooks

| Need | Use | Location |
|------|-----|----------|
| Read route params the route guarantees | `useRequiredParams("foo", "bar")` | `shared/hooks/use-required-params.ts` |
| URL query-param sync | `nuqs` directly (typed params). For filters, `useFilters` / `useSearch` from `entities/nodes/filters/ui/hooks/` | `nuqs` |
| Debounced value | `useDebounce` | `shared/hooks/useDebounce.ts` |
| Pagination state | `usePagination` | `shared/hooks/usePagination.ts` |
| Local-storage state | `useLocalStorage` | `shared/hooks/useLocalStorage.ts` |
| Copy to clipboard | `useCopyToClipboard` | `shared/hooks/useCopyToClipboard.ts` |
| Copy to clipboard outside a component, or once for many rows | `copyTextToClipboard` (resolves to whether the copy worked) | `shared/utils/clipboard.ts` |
| Announce a copy to screen readers | `CopiedAnnouncement` | `shared/components/a11y/copied-announcement.tsx` |
| Label of an attribute or relationship | `useFieldLabel` | `entities/schema/ui/hooks/use-field-label.ts` |
| Page title | `useTitle` (registers the page title; a single `DocumentTitle` owner in `entities/preferences/ui/document-title.tsx` writes `document.title` as `<instance label> · <page title>` when a label is set, otherwise `<page title>`; with no page title registered, `Infrahub` stands in for the page title) | `shared/hooks/useTitle.ts` |
| Branch context | `useCurrentBranch` | (entity hook) |
| Date context | `useAtomValue(datetimeAtom)` | `shared/stores/` |

### Domain helpers (cross-entity reuse)

Import another entity's `domain/` types and async functions, or its `ui/` hooks/components. Never import `api/`.

| Source entity | Useful exports |
|---|---|
| `entities/schema` | `useSchema` (`ui/hooks/useSchema.ts`), `useGetSchemaHash` (`ui/queries/get-schema-hash.query.ts`), `NodeSchema`/`GenericSchema`/`ModelSchema` types (`domain/model/schema.ts`) |
| `entities/branches` | `useGetBranches`, `BranchListItem` |
| `entities/nodes/object` | `useGetObject` from `ui/queries/get-object.query.ts` |
| `entities/nodes/relationships` | `RelationshipComboboxList`, `AddRelationshipAction` |
| `entities/search` | One search match as the search dialog and the search page show it: `SearchResultNodeContent` (`ui/search-result-node.tsx`; shows a skeleton while it loads the node, then its summary or an error); the end of a search list, `SearchListEnd` (`ui/search-list-end.tsx`); the case-sensitive search button `SearchCaseSensitiveToggle` (`ui/search-case-sensitive-toggle.tsx`), shown inside the search field of the dialog and of the page |

## Discovery checklist before writing new code

Before adding a component or changing repeated UI behavior:

1. Search the owning entity and all callers, including `pages/` and `app/`: `rg -i "<name-or-behavior>" frontend/app/src/`.
2. Search `frontend/app/src/shared/components/` and `frontend/packages/ui/src/components/` for an existing primitive.
3. Check the inventory above for the closest match, including entity components.
4. Apply the extraction guidelines when several callers implement the same responsibility.
5. Add new reusable components to this inventory with their location and intended callers.

## Anti-patterns observed in past PRs

| Anti-pattern | Replacement |
|---|---|
| Hand-rolled `gql` string + `graphqlClient.query(...)` for a single node read | `useGetObject({ objectId, objectSchema: { kind: "CoreNode" } })` |
| Reimplementing kind combobox + object combobox + UUID input | Wrap `PeerInput` and add a UUID-mode toggle |
| `<section className="rounded-md border bg-white p-4 shadow-lg">…</section>` | `Card` from `@infrahub/ui` |
| `<div className="flex items-center gap-2">` | `<Row>` from `shared/components/container` |
| Hardcoding system namespace lists on the client | Backend is authoritative; surface via schema if needed |
| Duplicating `useState` between page and selector | Single source of truth — see `dev/guidelines/frontend/page-architecture.md` |
| Repeating the lock and metadata controls in attribute or relationship rows | `FieldEditLock` and `FieldMetadata` inside a `HOVER_REVEAL_AREA` element |
| Hand-rolled tab bar with manual active-state CSS | `LinkTab` + `<nav aria-label="Tabs">` — see `dev/guidelines/frontend/route-architecture.md` |
| `useParams() as { foo: string }` for guaranteed params | `useRequiredParams("foo")` — runtime-checked, no type lie |
