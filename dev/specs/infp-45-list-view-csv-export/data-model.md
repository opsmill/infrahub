# Data Model: Export a List View to a CSV File

The feature stores nothing: no graph node, no schema change, and no server-side record. This file describes the in-memory types the frontend uses while an export runs, and the one value kept in browser storage. Constants, `CsvSeparator` and `ExportColumn` live in `frontend/app/src/entities/nodes/object/domain/model/object-export.ts`. `ExportObjectsParams` and `ExportObjectsResult` are exported from the use-case module, as `dev/guidelines/frontend/naming-conventions.md` requires.

## Constants

| Name | Value | Rule |
|---|---|---|
| `EXPORT_NODE_LIMIT` | `10_000` | FR-020, FR-021. Lowered if the measurement in [quickstart.md](quickstart.md) scenario 9 misses SC-001. |
| `EXPORT_PAGE_SIZE` | `500` (initial) | Tuned by the same measurement ([research.md](research.md) R7). Lives in `ui/queries/object-export.constants.ts` and reaches the use case as `limit`. |
| `CSV_SEPARATORS` | `[",", ";"]` | FR-027. |
| `KINDS_WITHOUT_NODE_METADATA` | `BuiltinIPPrefix`, `BuiltinIPAddress` | FR-017. Their GraphQL resolver returns no node metadata ([research.md](research.md) R16). |
| `DEFAULT_CSV_SEPARATOR` | `","` | FR-027. |
| `EXPORT_METADATA_COLUMNS` | `["created_at", "updated_at", "created_by", "updated_by"]` | FR-017, in this order. |
| `NON_EXPORTABLE_ATTRIBUTE_KINDS` | `Password`, `HashedPassword`, `JSON`, `List`, `Any` | FR-016. |

## CsvSeparator

`type CsvSeparator = "," | ";"`.

The separator the user picks in the dialog. It is stored in browser storage under the key `csv-export-separator` by `entities/nodes/object/ui/object-export/csv-separator.atom.ts`. When the stored value is anything other than `,` or `;`, it reads as `DEFAULT_CSV_SEPARATOR`.

## ExportColumn

One column of the file, in file order. It is built by `getExportColumns` ([research.md](research.md) R8).

| Field | Type | Meaning |
|---|---|---|
| `name` | `string` | Header text: `id`, `hfid`, `display_label`, `kind`, a field name, or a metadata column name (FR-011). |
| `source` | `"core" \| "attribute" \| "relationship" \| "metadata"` | Where the cell value comes from. |
| `attributeKind` | `string \| undefined` | Set for attributes: Dropdown, DateTime, Boolean and others decide the formatting (FR-015). |
| `cardinality` | `"one" \| "many" \| undefined` | Set for relationships (FR-013, FR-014). |

**Rules:**

- The order is `id`, `hfid`, `display_label`, `kind`, the visible fields in screen order, then `EXPORT_METADATA_COLUMNS` when the metadata option is on (FR-010, FR-017).
- An attribute whose kind is in `NON_EXPORTABLE_ATTRIBUTE_KINDS` never becomes a column (FR-016).

## ExportObjectsParams

Input of the use case `entities/nodes/object/domain/use-cases/export-objects.ts::exportObjects`.

| Field | Type | Meaning |
|---|---|---|
| `kind` | `string` | The list's selected kind; the query root. |
| `columns` | `ExportColumn[]` | From `getExportColumns`. |
| `filters` | `Filter[]` | The base filters plus the user's filters, with any `include_available` filter removed ([research.md](research.md) R3). |
| `sort` | `Sort[] \| null` | The list's `customSort` (R4). |
| `ids` | `string[] \| undefined` | Set only by the selection export (R14). |
| `includeMetadata` | `boolean` | The dialog's metadata option; always `false` on IPAM lists. |
| `branchName` | `string` | The current branch. |
| `atDate` | `Date` | The time-machine date, or the moment the export starts (FR-005). |
| `limit` | `number` | The page size, `EXPORT_PAGE_SIZE`. |
| `signal` | `AbortSignal` | Aborted when the dialog closes (FR-023). |
| `onProgress` | `(read: number, total: number) => void` | Called after each page (FR-022). |

## ExportObjectsResult

Output of the use case. A failed request throws instead; the hook turns the error into the dialog's failure state.

| Variant | Fields | When |
|---|---|---|
| `completed` | `rows: string[][]`, `nodeCount: number` | All pages were read. The rows hold cell values, not yet escaped. |
| `refused` | `count: number`, `limit: number` | The count is above `EXPORT_NODE_LIMIT` (FR-020). |
| `empty` | (none) | The count at the fixed moment is 0 ([research.md](research.md) R6). |
| `cancelled` | (none) | `signal` was aborted. |

The hook builds the file with `buildCsvFile({ header, rows, separator })` and the file name with `getExportFileName(kind, branchName, atDate)` (FR-025), then starts the download.

## Export dialog states

The dialog's state lives in `entities/nodes/object/ui/hooks/use-export-objects.ts`.

```text
options ──Export──▶ counting ──▶ reading(read, total) ──▶ downloaded
                       │                 │
                       ├──▶ refused      ├──▶ failed
                       ├──▶ empty        └──(dialog closed)──▶ cancelled
                       └──▶ failed
```

| State | What the dialog shows ([contracts/export-dialog.md](contracts/export-dialog.md)) |
|---|---|
| `options` | Separator choice, metadata option, Export button. |
| `counting` | Progress bar without a value, "Counting nodes…". |
| `reading` | Progress bar with `read` of `total`. |
| `downloaded` | The browser downloads the file, and the dialog closes. The hook does not keep this state: closing the dialog returns it to `options`. |
| `refused` | The count, the limit and the suggestion to add filters. |
| `empty` | "No nodes match the filters." |
| `failed` | "The export failed." with the error message. Nothing is downloaded. |
| `cancelled` | The dialog is closed; the use case stops before the next page, and nothing is downloaded. The hook does not keep this state either: closing the dialog returns it to `options`. |

## Data read from the API (existing)

All of these exist today; the export only selects them. [contracts/graphql-requests.md](contracts/graphql-requests.md) has the requests.

- **Node**: `id`, `hfid: string[] | null`, `display_label`, `__typename` (`shared/api/graphql/fragments.ts::nodeCoreFragment`).
- **Attribute**: `{ value }`.
- **Peer**: `{ id, hfid, display_label }` under `node` for cardinality one, and under `edges[].node` for cardinality many.
- **Node metadata**: on the edge, `node_metadata { created_at, updated_at, created_by { display_label }, updated_by { display_label } }` (`schema/schema.graphql` type `InfrahubNodeMetadata`). It is empty on the IPAM lists ([research.md](research.md) R16).
