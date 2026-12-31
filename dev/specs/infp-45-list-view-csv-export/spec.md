# Feature Specification: Export a List View to a CSV File

**Feature Branch**: `list-view-csv-export-infp-45`

**Created**: 2026-11-30

**Status**: Draft

**Jira**: [INFP-45](https://opsmill.atlassian.net/browse/INFP-45)

**Input**: User description: *"Export the current list view in the UI to a CSV file, taking into account the filters set on the list view and the columns currently displayed. Skip the CLI and SDK for now."* The idea was stress-tested in a grilling session that ended on 2026-11-30. The [INFP-45 card](https://opsmill.atlassian.net/browse/INFP-45) holds the original requirements; this spec records the decisions taken in that session.

## Background

Managers and network engineers who don't write Python need Infrahub data in a spreadsheet for analysis, reports and validation. The [INFP-45 card](https://opsmill.atlassian.net/browse/INFP-45) describes the problem:

- a CSV export requires downloading Emma as a separate container
- otherwise, someone has to write a Python script, which only technical staff can do
- prospects in proofs of concept can't extract data for testing without writing a script

Infrahub's command-line tool can also write a kind's nodes to a CSV file (`infrahubctl object get <Kind> --output csv`), with its own column rules.

This feature adds an Export action to list views. The user receives a CSV file with every node that matches the list view's filters and the columns the list view displays.

The spec differs from the card in these decisions:

- Cardinality-many relationships are exported, as one cell per relationship. The card excluded them.
- The file is produced while the user waits, and Infrahub keeps no copy of it. The card described a background task, a progress indicator and a notification when the file is ready.
- The limit is fixed at 10,000 nodes. The card asked whether to start with 10,000.
- Exporting takes two clicks: Export in the list view, then Export in the dialog. The card's success criteria ask for one click. The dialog holds the metadata option that the card also asks for, and the column separator.
- An empty list can't be exported, so the card's template generation use case (exporting an empty table to get the column headers for an import) is not served.
- Exporting from the command-line tool and the SDK is out of scope.

## Design Principles

**Export what the list view shows.** The file contains the nodes that match the list view's filters, in the list view's sort order, with its visible columns, on the branch and at the date the list view shows. Anything this spec does not state explicitly follows the list view.

**Keep nothing.** Infrahub produces the file while the user waits and hands it directly to the user's browser. It keeps no copy of the file and no record of the export.

## Clarifications

### Session 2026-11-30

- Q: Which character should separate the columns in the CSV file? → A: The dialog offers comma (the default) or semicolon, and the browser remembers the last choice. A cell that contains the separator, a double quote or a line break is always enclosed in double quotes, so no separate option for quoting is needed.
- Q: Should Infrahub record which account exported which list, so that an administrator can audit exports later? → A: No. An export leaves no more trace than viewing the list view. Because the browser builds the file, a record would be reported by the browser itself, and reading the same data through the API would leave none.
- Q: When the list view's filters match no nodes, what should Export do? → A: The Export action is disabled, with a tooltip stating that no nodes match the filters. No header-only file is produced.
- Q: Where in each row should the four metadata columns go when the user turns on the metadata option? → A: After the field columns, at the end of the row, so the field columns keep their positions whether the option is on or off.
- Q: How should the export handle metadata on IPAM lists, where the list query returns no node metadata? → A: The metadata option is disabled on the IPAM lists, with a tooltip stating that metadata is not available for IP prefixes and IP addresses. The feature stays a user interface change only. (Decided during planning, after research found the gap.)
- Q: Should the role management pages offer Export, given that their tables show a fixed set of columns and send no sort? → A: No. Export is hidden on those pages. (Decided during the review of the pull request.)

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Export a filtered list view (Priority: P1)

The user filters a list view and chooses its columns. They click Export, choose in the dialog the column separator and whether to add metadata columns, and click Export again. The dialog shows how many nodes have been read out of the total. When all nodes are read, the browser downloads the CSV file.

**Why this priority**: This is the feature: users get the data they view in a list into a spreadsheet without writing a script.

**Independent Test**: Filter the device list, export it, and compare the file with the list view: the same number of nodes, in the same order, with the same columns.

**Acceptance Scenarios**:

1. **Given** a signed-in user views the device list on branch `main`, filtered to site `ams1` (1,250 nodes), with the columns `name`, `role`, `status` and `site` visible, **When** they click Export and then Export in the dialog, **Then** the dialog shows progress, and the browser downloads `InfraDevice_main_2026-11-30T14-05-00Z.csv`. The file has a header row and 1,250 rows in the list view's sort order, with the columns `id`, `hfid`, `display_label`, `kind`, `name`, `role`, `status` and `site`.
2. **Given** the list view of the generic kind `InfraInterface`, which contains `InfraInterfaceL2` and `InfraInterfaceL3` nodes, **When** the user exports it, **Then** the `kind` column contains each node's own kind, and the field columns are the generic's visible fields.
3. **Given** the IP prefix list of a namespace, filtered by the user, **When** the user exports it, **Then** the file contains the prefixes of that namespace that match the filters, and no rows for available prefixes.
4. **Given** the filters match 12,000 nodes, **When** the user clicks Export, **Then** the dialog refuses before reading any node. The message states 12,000 and the 10,000 limit, and suggests adding filters.
5. **Given** a time-machine date is set, **When** the user exports, **Then** the file contains the data as of that date, and the file name contains that date.
6. **Given** an export is running, **When** the user closes the dialog, **Then** the export stops and no file is downloaded.
7. **Given** the user turns on the metadata option in the dialog, **When** the file is downloaded, **Then** it ends with the columns `created_at`, `updated_at`, `created_by` and `updated_by`.
8. **Given** the user picks semicolon as the separator in the dialog, **When** the file is downloaded, **Then** semicolons separate the columns, and a cell whose value contains a semicolon is enclosed in double quotes. **When** the user opens the dialog again, **Then** semicolon is preselected.

---

### User Story 2 - Export selected rows (Priority: P2)

The user selects rows in a list view with the checkboxes and exports only those rows from the selection toolbar.

**Why this priority**: Users sometimes want a few specific nodes that no filter isolates. The main export (User Story 1) delivers value without it.

**Independent Test**: Select three rows in a list view, export them from the selection toolbar, and verify that the file contains only those three nodes.

**Acceptance Scenarios**:

1. **Given** a user has selected 3 rows in a list view, **When** they click Export in the selection toolbar, **Then** the file contains only those 3 nodes, with the same columns and cell rules as the main export.
2. **Given** a user has selected 3 rows in a list view of 200 matching nodes, **When** they click Export in the list view toolbar, **Then** the file contains all 200 nodes.

---

### Edge Cases

- **No matching nodes.** The Export action is disabled, and its tooltip states that no nodes match the filters (FR-009).
- **Metadata on IPAM lists.** The metadata option is disabled, with a tooltip, because the IPAM lists return no node metadata (FR-017).
- **Generic list views.** The `kind` column tells the kinds apart; the field columns are the generic's fields.
- **Values that contain the separator, a double quote or a line break.** These are enclosed in double quotes (FR-019), so each value stays in one cell with either separator.
- **Values that start with a formula character.** These get a `'` prefix (FR-018). Numbers such as `-5` stay unchanged.
- **Hidden and revealed columns.** A column the user hid is not exported; a column the user revealed is exported.
- **Attribute kinds that are never exported.** Password, HashedPassword, JSON, List and Any attributes are not exported (FR-016).
- **Branch names with `/`.** In the file name, `feature/x` becomes `feature-x`.
- **Data that changes during the export.** It does not affect the file, because all nodes are read as of one moment (FR-005).
- **A closed dialog or browser tab.** The export stops and no file is downloaded.
- **A failed read.** The dialog states that the export failed, and no file is downloaded.
- **A busy server.** When the server refuses a request because it is busy, the request is retried as every request in the UI is. The export fails only when those retries run out.

## Requirements *(mandatory)*

### Functional Requirements

#### Which nodes the export contains

- **FR-001**: Users MUST be able to export these list views:
  - the list view of any node kind, including generic kinds, resource managers and repositories
  - the IP prefix list and the IP address list
  - the child prefixes tab and the IP addresses tab of a prefix
- **FR-002**: The export MUST contain every node that matches the list view's filters, in the list view's sort order, however many rows the list view has loaded.
- **FR-003**: On the IPAM lists, the export MUST apply the list's fixed scope (the namespace or the parent prefix) as well as the user's filters.
- **FR-004**: The export MUST NOT include the rows that IPAM lists show for available prefixes and addresses.
- **FR-005**: The export MUST read all nodes as of one moment, on the branch the list view shows: the time-machine date when one is set, otherwise the moment the export starts.
- **FR-006**: The Export action in the list view toolbar MUST export all matching nodes, even when rows are selected.
- **FR-007**: The Export action MUST be available only to signed-in users.
- **FR-008**: The file MUST contain only data that the user is allowed to view in the list view. The export adds no permission of its own.
- **FR-009**: When no node matches the list view's filters, the Export action MUST be disabled, with a tooltip stating that no nodes match the filters.

#### Columns and cell values

- **FR-010**: The file MUST have these columns, in this order:
  - `id`
  - `hfid`
  - `display_label`
  - `kind`
  - the visible field columns, in the order the list view shows them

  The file has no column for row actions.
- **FR-011**: The header row MUST contain field names, not field labels.
- **FR-012**: The `hfid` cell MUST contain the parts of the node's HFID joined by `__`. It is empty when the node's kind has no HFID.
- **FR-013**: A cardinality-one relationship cell MUST contain the peer's HFID with its parts joined by `__`, without the kind. If the peer has no HFID, the cell contains the peer's display label; if the peer has no display label either, the cell contains the peer's ID. If there is no peer, the cell is empty.
- **FR-014**: A cardinality-many relationship MUST be one cell. It lists each peer as FR-013 describes, separated by commas.
- **FR-015**: Attribute cells MUST contain the stored value:
  - Dropdown: the value, not the label
  - DateTime: ISO 8601 in UTC
  - Boolean: `true` or `false`
  - an empty value: an empty cell
- **FR-016**: The export MUST NOT include Password, HashedPassword, JSON, List or Any attributes.
- **FR-017**: The dialog MUST offer a metadata option that is off by default. When it is on, the file gets four more columns after the field columns:
  - `created_at` and `updated_at`, in ISO 8601 in UTC
  - `created_by` and `updated_by`, as the account's display label

  When the list's kind is `BuiltinIPPrefix` or `BuiltinIPAddress`, as on the IPAM lists (FR-001), the metadata option MUST be disabled, with a tooltip stating that metadata is not available for IP prefixes and IP addresses.
- **FR-018**: The export MUST put a `'` before every cell that starts with `=`, `+`, `-`, `@`, a tab or a carriage return, unless the whole cell is a number. A number here means digits with an optional leading sign and an optional decimal point. The rule applies to every cell, the header row included.
- **FR-019**: The file MUST be encoded as UTF-8 with a byte-order mark and end each line with a carriage return and a line feed. A cell that contains the column separator, a double quote or a line break MUST be enclosed in double quotes, with each double quote inside it doubled, as RFC 4180 specifies.
- **FR-027**: The dialog MUST offer the column separator: comma (the default) or semicolon. The browser MUST remember the last choice and preselect it the next time the dialog opens. The cell rules in FR-014 and FR-019 apply with either separator.

#### Limit, progress and the downloaded file

- **FR-020**: Before reading any node, the export MUST refuse when more nodes match than the limit allows. The message gives the number of matching nodes and the limit, and suggests adding filters.
- **FR-021**: The limit MUST be 10,000 nodes. Administrators cannot change it.
- **FR-022**: While the export runs, the dialog MUST show the number of nodes read out of the total. When all nodes are read, the browser MUST download the file.
- **FR-023**: When the user cancels the export, or it fails, no file MUST be downloaded. On a failure, the dialog states that the export failed.
- **FR-024**: Infrahub MUST NOT keep a copy of the file or a record of the export, in the graph or anywhere else.
- **FR-025**: The file name MUST be `<Kind>_<branch>_<timestamp>.csv`, where:
  - `<Kind>` is the kind of the list view; for a generic list view, the generic kind
  - characters that are not allowed in file names are replaced by `-`
  - the timestamp is the moment from FR-005, in UTC, with `-` in place of `:`

#### Exporting selected rows (P2)

- **FR-026**: Users MUST be able to export the selected rows from the selection toolbar. The file follows the same column and cell rules as the main export.

### Key Entities *(include if feature involves data)*

The feature adds no stored entity. It reads these existing ones:

- **List view**: the kind it lists, its filters, sort order and visible columns, the branch and the time-machine date. The export reproduces it.
- **Node**: one row in the file, identified by its ID, HFID, display label and kind.
- **Peer**: a node at the other end of a relationship, written into a relationship cell by its HFID, display label or ID.
- **IPAM list**: a list of IP prefixes or IP addresses with a fixed scope (namespace or parent prefix), which also shows rows for available prefixes and addresses.
- **Selection**: the rows the user selected with checkboxes, used only by the selection toolbar's Export (P2).

The CSV file and the export dialog are new, but nothing about them is stored.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A user exports a filtered list view of 10,000 nodes with the default columns in under 1 minute, from clicking Export to the downloaded file.
- **SC-002**: On every list in scope, the file contains the same number of nodes as the list view's total count, in the same order, with the same columns as on screen. The lists in scope are an object list, a generic list and the four IPAM lists. Acceptance tests check all of them.
- **SC-003**: A user gets the file in at most two clicks from a list view.
- **SC-004**: With the separator that their spreadsheet expects, the file opens in Excel, LibreOffice Calc and Google Sheets with every value in its own column and accented and non-Latin characters shown correctly. No cell value runs as a formula.

## Assumptions

- The feature changes only the user interface. It adds no change to the schema, to the API or to Infrahub's configuration, and it reads data with the same permission checks as the list view.
- The time an export of 10,000 nodes takes has not been measured. Planning measures it. If it takes more than 1 minute, the fixed limit is lowered so that SC-001 holds.
- A file of 10,000 nodes is a few MB. This has not been measured either.- Excel reads a UTF-8 CSV file correctly only when the file starts with a byte-order mark. Some scripts need to be told about the mark; for example, Python's `csv` module reads the first column name as `\ufeffid` unless the file is opened with the `utf-8-sig` encoding. The user documentation states this.
- Users who need more than 10,000 nodes use `infrahubctl object get <Kind> --output csv`, which applies different column rules. The user documentation points to it.

## Out of Scope

- Exporting from the relationship tabs on a node's page.
- Exporting from the role management pages (accounts, groups, roles, global permissions and object permissions). Their tables show a fixed set of columns and ignore the sort, so the file could not match the screen.
- Rows for available prefixes and addresses on IPAM lists.
- Showing metadata as list view columns. This is a candidate follow-up.
- Metadata on the IPAM lists. The query behind the IP prefix and IP address lists returns no node metadata today; making it return metadata is a backend change and a candidate follow-up.
- Exporting from the command-line tool and the SDK, including aligning `infrahubctl object get --output csv` with the rules in this spec.
- A limit that administrators can change. This is a candidate follow-up if a customer asks for it.
- Storing exports, a list of past exports and a retention period.
- Exporting an empty list to get the column headers for an import, the card's template generation use case.
- An audit record of exports. Infrahub records no event when someone reads data, and a reliable audit of reads is a separate feature.
- Running exports as background tasks.
- Formats other than CSV, such as YAML, which a comment on the card requested.
- The card's Phase 2:
  - transformations
  - saved export configurations
  - scheduled exports
  - remote destinations
