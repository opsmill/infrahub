# Contract: `POST /api/schema/load` and `POST /api/schema/check`

The request and response shapes do not change. What changes is the meaning of a `null` in the request, the content of `warnings` in the response, and two new values of the warning `type`. `schema/openapi.json` changes only in the `SchemaWarningType` enum.

## Request: meaning of each value

The allow-list holds the attribute fields `parameters` (and each field inside it), `default_value`, `computed_attribute` and `enum`, and the relationship field `common_parent` (spec FR-001).

| Value in the file | Field on the allow-list | Field off the allow-list |
|-------------------|-------------------------|--------------------------|
| key missing | stored value kept, warning added when a value is stored and the file lists the attribute or relationship, with the exceptions in spec FR-012 | stored value kept |
| `null` | stored value cleared | stored value kept, warning added |
| value | value stored | value stored |
| `""` on an `OPTIONAL_TEXT_FIELDS` field of a node or generic | not applicable | stored value cleared (unchanged) |

Special cases:

- `parameters: null` clears every parameter and the deprecated top-level `regex`, `min_length` and `max_length`. `parameters: {}` changes nothing.
- On a `NumberPool` attribute, `parameters: null` and a `null` directly inside `parameters` are ignored with a warning.
- A missing `optional` key on an existing attribute keeps the stored value. `optional: false` makes the attribute required.
- A field of an attribute that a node inherits from a generic is cleared on the generic, and the clear reaches every node that inherits the attribute.
- A `null` is recorded only on a key of a node, generic, attribute or relationship, or directly inside `parameters`. A deeper `null`, such as `start: null` in a NumberPool range, keeps today's meaning.

Example request body that clears a regex and a default value:

```json
{
  "schemas": [
    {
      "version": "1.0",
      "nodes": [
        {
          "name": "Device",
          "namespace": "Infra",
          "attributes": [
            {"name": "name", "kind": "Text", "parameters": {"regex": null}},
            {"name": "status", "kind": "Text", "default_value": null}
          ]
        }
      ]
    }
  ]
}
```

## Response: new warnings

The new warnings use two new values of `type`: `ignored_value` for a submitted `null` that the load ignores, and `kept_value` for a stored value that the load keeps because the file leaves out its key. SDK clients released before this change cannot parse them and need the matching SDK release (research Decision 5). The `message` texts below are the planned wording.

| Requirement | `type` | `kinds` | `message` |
|-------------|--------|---------|-----------|
| FR-006, one warning per field name | `ignored_value` | every `{kind, field}` that set the field to `null`; `field` is the attribute or relationship name, or empty for a field of the node or generic | `'<field>' cannot be cleared with null, the submitted value is ignored` |
| FR-004, NumberPool | `ignored_value` | `{kind, field: <attribute>}` | `The parameters of the NumberPool attribute '<attribute>' cannot be cleared, the submitted value is ignored` |
| FR-001, a `null` on the node's copy of an inherited attribute or relationship | `ignored_value` | `{kind, field: <element>}` | `The attribute '<element>' is inherited from a generic and can be cleared only on the generic, the submitted value is ignored` (`relationship` for a relationship) |
| FR-012, one warning per field path | `kept_value` | every `{kind, field}` whose attribute or relationship keeps a stored value for that path | `'<field path>' is not in the file and keeps its stored value, set it to null to remove it`, where the field path is for example `parameters.regex` or `default_value` |

Example warning after loading a file that lists the attribute `name` without its `regex` key, while a regex is stored:

```json
{
  "type": "kept_value",
  "kinds": [{"kind": "InfraDevice", "field": "name"}],
  "message": "'parameters.regex' is not in the file and keeps its stored value, set it to null to remove it"
}
```

Example response after loading `branch: null` on an attribute:

```json
{
  "hash": "…",
  "previous_hash": "…",
  "diff": {"added": {}, "changed": {}, "removed": {}},
  "warnings": [
    {
      "type": "ignored_value",
      "kinds": [{"kind": "InfraDevice", "field": "name"}],
      "message": "'branch' cannot be cleared with null, the submitted value is ignored"
    }
  ],
  "schema_updated": false
}
```

The schema diff in the response lists each cleared field under `changed` for its attribute or relationship (FR-008).

## Git repository sync task log

`InfrahubRepositoryIntegrator.import_schema_files` logs each response warning that its own validation has not already logged (the read-only field warnings) at warning level, after its own validation warnings and before the "loaded successfully" lines. The message is not quoted, because each warning message already quotes the field it names. Format:

```text
WARNING  schema load: <message> (<kind>.<field>, …)
```
