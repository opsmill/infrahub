# Contract: The CSV File

The file the browser downloads. Tests read it with Python's `csv` module, opening it with `encoding="utf-8-sig"` and `newline=""`.

## File name

`<Kind>_<branch>_<timestamp>.csv` (FR-025):

- `<Kind>` is the list's selected kind; for a generic list, the generic kind.
- Characters not allowed in file names (`/ \ : * ? " < > |` and control characters) are replaced by `-`.
- `<timestamp>` is the export's moment (FR-005) in UTC, as `YYYY-MM-DDTHH-mm-ssZ`.

**Examples:**

- `InfraDevice_main_2026-11-30T14-05-00Z.csv`
- `BuiltinIPPrefix_feature-x_2026-11-30T14-05-00Z.csv` for branch `feature/x`

## Encoding and layout

| Property | Value | Rule |
|---|---|---|
| Encoding | UTF-8, starting with a byte-order mark (`EF BB BF`) | FR-019 |
| Separator | `,` or `;`, as chosen in the dialog | FR-027 |
| Line end | `\r\n` after every line, including the last | FR-019 |
| First line | The header: column names | FR-011 |
| Other lines | One per node, in the list's sort order | FR-002 |

## Columns, in order

1. `id`
2. `hfid`
3. `display_label`
4. `kind`
5. The visible field columns, in screen order. Attributes of kind Password, HashedPassword, JSON, List or Any are never included (FR-016).
6. When the metadata option is on: `created_at`, `updated_at`, `created_by`, `updated_by` (FR-017).

## Cell values

| Column | Value | Rule |
|---|---|---|
| `id` | The node's ID | FR-010 |
| `hfid` | The HFID parts joined by `__`; empty when the kind has no HFID | FR-012 |
| `display_label` | The node's display label | FR-010 |
| `kind` | The node's own kind (`__typename`), also in generic lists | FR-010 |
| Text, Number and other attributes | The stored value as text | FR-015 |
| Dropdown attribute | The stored choice name, not its label | FR-015 |
| DateTime attribute | UTC ISO 8601 with seconds, for example `2026-11-30T14:05:00Z`. Written unchanged when the stored value can't be parsed as a date. | FR-015 |
| Boolean attribute | `true` or `false` | FR-015 |
| Empty attribute value | Empty cell | FR-015 |
| Cardinality-one relationship | The peer's HFID parts joined by `__`. If the peer has no HFID, its display label; if it has none either, its ID. Empty when there is no peer. | FR-013 |
| Cardinality-many relationship | Each peer as in the row above, joined by a comma and a space | FR-014 |
| `created_at`, `updated_at` | UTC ISO 8601 with seconds | FR-017 |
| `created_by`, `updated_by` | The account's display label; empty when unknown | FR-017 |

## Escaping, applied to every cell in this order

1. **Formula guard (FR-018):** If the value starts with `=`, `+`, `-`, `@`, a tab or a carriage return, a `'` is put before it, unless the whole value matches `^[+-]?\d+(\.\d+)?$`. The guard applies to every cell, the header row included.
2. **Quoting (FR-019):** If the value contains the separator, `"`, `\r` or `\n`, it is enclosed in `"`, and each `"` inside it is doubled.

| Value | Separator | Written as |
|---|---|---|
| `ams1-core1` | `,` | `ams1-core1` |
| `=1+1` | `,` | `'=1+1` |
| `-5` | `,` | `-5` |
| `- spare uplink` | `,` | `'- spare uplink` |
| `ams1, rack 4` | `,` | `"ams1, rack 4"` |
| `ams1, rack 4` | `;` | `ams1, rack 4` |
| `ams1; rack 4` | `;` | `"ams1; rack 4"` |
| `say "hi"` | `,` | `"say ""hi"""` |

## Example

A device list exported with the comma separator. Lines are shown without the byte-order mark and with `\r\n` as line breaks.

```text
id,hfid,display_label,kind,name,role,status,site
18a2c3e0-...,ams1-core1,ams1-core1,InfraDevice,ams1-core1,core,active,ams1
18a2c3e1-...,ams1-edge1,ams1-edge1,InfraDevice,ams1-edge1,edge,active,ams1
```
