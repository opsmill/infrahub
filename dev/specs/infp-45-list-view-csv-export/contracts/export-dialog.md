# Contract: Export Button and Dialog

The user-facing behavior that tests and reviewers check. The Export button sits in the list view toolbar (`ObjectsManagerToolbar`), which these pages share:

- object list views
- the IP prefix list, the IP address list and a prefix's child prefixes and IP addresses tabs

The role-management pages (accounts, groups, roles, global permissions and object permissions) render the same toolbar without the Export button, because their tables ignore the column-visibility parameters.

## Export button in the list view toolbar

| Condition | Result |
|---|---|
| User not signed in | No button (FR-007). |
| Signed in, the list's count is 0 | Button disabled; tooltip `No nodes match the filters` (FR-009). |
| Signed in, the list's count is above 0 | Button enabled. Clicking it opens the dialog. |

The button label is `Export`. It sits before the create button, which stays aligned to the right.

## Export action in the selection toolbar (P2)

When rows are selected, the selection toolbar shows an `Export` action. It opens the same dialog, limited to the selected nodes (FR-026). The main Export button keeps exporting all matching nodes (FR-006).

## Dialog

**Title:** `Export to CSV`. For the selection export: `Export selected nodes to CSV`.

**Options** (state `options`):

| Control | Content | Rule |
|---|---|---|
| Radio group `Column separator` | `Comma (,)`, `Semicolon (;)` | Preselects the last choice stored in the browser, otherwise comma (FR-027). |
| Checkbox `Include metadata` | Description: `Adds created_at, updated_at, created_by and updated_by columns.` | Off each time the dialog opens (FR-017). |
| Checkbox when the kind is `BuiltinIPPrefix` or `BuiltinIPAddress` (the IPAM lists) | Disabled; tooltip `Metadata is not available for IP prefixes and IP addresses.` | FR-017. |
| Buttons | `Cancel`, `Export` | `Export` starts the export. |

**While the export runs:**

| State | Content |
|---|---|
| `counting` | Progress bar without a value; text `Counting nodes…` |
| `reading` | Progress bar; text `Read <read> of <total> nodes` (FR-022). Numbers use the browser locale's digit grouping. |

Only `Cancel` is available while the export runs. Cancelling, pressing Escape or closing the dialog stops the export, and nothing is downloaded (FR-023).

**Outcomes:**

| State | Content |
|---|---|
| `downloaded` | The browser downloads the file ([csv-file.md](csv-file.md)), and the dialog closes. |
| `refused` | `<count> nodes match the filters, more than the limit of 10,000. Add filters to export fewer nodes.` with a `Close` button. Nothing is read (FR-020). |
| `empty` | `No nodes match the filters.` with a `Close` button. This can happen when nodes were deleted after the button was enabled. |
| `failed` | `The export failed: <error message>` with a `Close` button. Nothing is downloaded (FR-023). |

## What the export reads

- **Kind**: the list's selected kind. For a generic list, the generic or the kind chosen in the schema selector.
- **Filters**: the list's fixed filters (IPAM lists) followed by the user's filters, without `include_available` (FR-003, FR-004).
- **Sort**: the sort the user chose in the list; none when the user hasn't chosen one (FR-002).
- **Columns**: the visible columns in screen order ([csv-file.md](csv-file.md)).
- **Branch and moment**: the current branch, and the time-machine date if set, otherwise the moment the user clicked `Export` in the dialog (FR-005).
