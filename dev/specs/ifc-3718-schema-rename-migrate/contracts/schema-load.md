# Contract: `migrate` in schema files, the load and check endpoints, and the read endpoints

The request and response shapes of `POST /api/schema/load` and `POST /api/schema/check` do not
change. What changes:

- the schema file accepts `migrate` (FR-001);
- `warnings` holds two new `type` values (FR-004, FR-006);
- the load and check refuse more files with HTTP 422 (FR-007, FR-008);
- `GET /api/schema`, `GET /api/schema/{kind}` and `GET /api/schema/export` return the stored
  entries (FR-012, FR-016).

`schema/openapi.json` gains the `migrate` properties, the two entry models and the two enum values.

## Request: the `migrate` block

```yaml
version: "1.0"
nodes:
  - name: Device
    namespace: Dcim
    migrate:
      - namespace: Infra          # previous kind InfraDevice; name taken from the definition
    attributes:
      - name: hostname
        kind: Text
        migrate:
          - name: name            # previous attribute name
    relationships:
      - name: site
        peer: LocationSite
        migrate:
          - name: location
```

| Where | Entry fields | Default for a left-out field |
|-------|--------------|------------------------------|
| `nodes[]`, `generics[]` | `name`, `namespace`, both optional, at least one set | The definition's `name` or `namespace` |
| `attributes[]`, `relationships[]` of nodes and generics | `name`, required | Not applicable |
| `extensions.nodes[]` itself | Not accepted (the write contract has no such key) | Not applicable |
| `attributes[]`, `relationships[]` of `extensions.nodes[]` | Refused with HTTP 422 | Not applicable |

Values of the key, as stored after the load (FR-013):

| Value | Stored list |
|-------|-------------|
| Key absent, or `migrate:` with no value read by the SDK | Unchanged, no warning |
| `null`, `~`, `[]` | Removed |
| A list | Replaces the stored list |

## Response: new message types

All messages go into `warnings`. Each names one element in `kinds`, with `field` empty for a node
or generic. The texts are the planned wording.

| Requirement | `type` | `kinds` | `message` |
|-------------|--------|---------|-----------|
| FR-004 | `renamed` | `{kind: <new kind>, field: <new name or empty>}` | `Renamed from '<previous kind or name>' through 'migrate'` |
| FR-006, at most one per load | `migrate_not_found` | every `{kind: <new kind>, field: <new name or empty>}` whose entries match nothing | `No previous name in 'migrate' was found, so the elements are created. This is expected on a new environment; on an environment that has the previous names, check the entries for a typo` |

Example response of `schema check` for scenario 1 of User Story 1:

```json
{
  "diff": {"...": "..."},
  "warnings": [
    {
      "type": "renamed",
      "kinds": [{"kind": "DcimDevice", "field": null}],
      "message": "Renamed from 'InfraDevice' through 'migrate'"
    },
    {
      "type": "renamed",
      "kinds": [{"kind": "DcimDevice", "field": "hostname"}],
      "message": "Renamed from 'name' through 'migrate'"
    }
  ]
}
```

## Errors: HTTP 422 (`SchemaNotValidError`)

Raised before any lookup on the database (FR-008), in the order of the list, all errors of one
file joined with `, ` as the existing endpoint does:

| Case | Planned message |
|------|-----------------|
| `id` and a `migrate` list with entries on one element (`null` and `[]` are accepted) | `<element>: 'id' and 'migrate' are both set, remove 'id'` |
| Node or generic entry with neither field | `<element>: a 'migrate' entry needs 'name' or 'namespace'` |
| Entry equal to the element's own new name | `<element>: 'migrate' lists the element's own name '<name>', remove the entry` |
| Two elements list the same previous name | `<element>: '<previous>' is also listed in 'migrate' of '<other element>', remove it from one of the lists` |
| A name reused while listed in `migrate` | `<element>: '<name>' is listed in 'migrate' of '<other element>', remove it from 'migrate' before reusing the name` |
| A `migrate` list with entries on an inherited attribute or relationship at node level (`null` and `[]` are accepted, and so is a list on a field that the stored node defines itself, under the new name or a previous name, to override a stored generic field of the same name) | `<element>: '<field>' is inherited from '<generic>', set 'migrate' on the generic` |
| A `migrate` list with entries on an element with `state: absent` (`null` and `[]` are accepted) | `<element>: 'migrate' cannot be set on an element marked absent, remove 'migrate'` |
| A previous name that the load marks `state: absent` | `<element>: '<name>' is listed in 'migrate' of '<other element>' and has 'state: absent', remove one of them` |
| Two files give different lists | `<element>: the files give different 'migrate' lists, give the same list in every file` |
| Entry names a restricted namespace | `<element>: 'migrate' cannot name the restricted namespace '<namespace>', remove the entry` |
| `migrate` on an extension's attribute or relationship | `<element>: 'migrate' is not accepted in 'extensions', set it on the node or generic definition` |

Raised after the lookup on the branch schema (FR-007):

| Case | Planned message |
|------|-----------------|
| A previous name and the new name both exist | `<element>: both '<previous>' and '<new>' exist, remove one of them or the 'migrate' entry` |
| Two previous names exist | `<element>: 'migrate' matches both '<previous 1>' and '<previous 2>', keep only the entry of the element to rename` |
| An entry of a node field names a field that the stored node inherits | `<element>: '<previous>' is inherited from '<generic>', and 'migrate' cannot move a field from a generic to a node, remove the entry` |

`<element>` is the kind, or `<kind>.<field>` for an attribute or relationship.

## Read endpoints

- `GET /api/schema` and `GET /api/schema/{kind}`: `migrate` on each node, generic, attribute and
  relationship. With no entries, `migrate` is returned as any other property with no value is,
  with no handling of its own (decided 2026-12-15).
- `GET /api/schema/export`, `BRIEF` and `FULL`: `migrate` written when stored, and handled like
  any other property with no value when `None`, which the exporter leaves out.

## SDK and `infrahubctl`

- The write models accept `migrate` as above; an older `infrahubctl` rejects the key before it
  sends the file (spec Edge Cases).
- `SchemaWarning.type` accepts unknown values (`SchemaWarningType | str`) and prints them as `<type>: <message> [<kinds>]`
  (FR-019).
