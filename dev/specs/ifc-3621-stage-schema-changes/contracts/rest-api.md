# REST contract: staging, the staged schema view, and `force` on a schema load

Paths are those of `backend/infrahub/api/schema.py`. `schema/openapi.json` is regenerated.

## `POST /api/schema/stage` (new)

Stores the operations of a schema file as the staged schema change of a branch, and starts the
calculation of its impact. Writes no schema and no data.

Query parameters:

| Name | Type | Default | Notes |
| --- | --- | --- | --- |
| `branch` | string | the default branch | as on `POST /api/schema/load` |

Body: `SchemaLoadAPI`, the body of `POST /api/schema/load`.

Access: an authenticated account with `manage_schema` on the branch, and `edit_default_branch` on
the default branch or the global branch.

Response `202`, `SchemaStageResponse`:

```json
{
  "schema_change_id": "18b6a0a2-...",
  "task_id": "4f2c9d1e-...",
  "diff": {"added": {}, "changed": {"DcimDevice": {}}, "removed": {}},
  "warnings": []
}
```

When the file changes nothing compared with the branch's current schema, `schema_change_id` and
`task_id` are `null`, the diff is empty, and the staged change already on the branch is kept
(spec FR-003). When the calculation could not be started and the impact was set to `failed` with
"The calculation could not be started.", `schema_change_id` holds the staged change and `task_id`
is `null`. When setting the impact to `failed` also raises, the impact stays `waiting`, the request
fails with `StagedImpactNotSubmittedError` (503), and the change stays staged (spec FR-010).

Errors:

| Status | When |
| --- | --- |
| `401`, `403` | not authenticated, or a permission is missing |
| `422` | the branch needs a rebase, is merged, or a merge runs: the `BranchStatusError` turned into a `ValidationError`, as `_refuse_blocked_branch` does for a load |
| `422` | an apply of the branch's staged change runs |
| `422` | an apply of the branch's staged change stopped; the message names `infrahub recover apply <branch>` |
| `422` | the file is not valid, as for a load: reserved names, an ID the branch does not hold, a reused name, a rebuild error of the operations |
| `422` | the diff is not empty but the changes gave no operation (`SchemaChangeWithoutOperationError`), an error in Infrahub to report |
| `503` | the calculation could not be submitted and the impact could not be set to `failed` (`StagedImpactNotSubmittedError`) |

## `GET /api/schema`, `GET /api/schema/summary`, `GET /api/schema/{schema_kind}` (changed)

New query parameter:

| Name | Type | Default | Notes |
| --- | --- | --- | --- |
| `staged` | boolean | `false` | when true, the response describes the schema that the staged schema change of the branch would produce |

The response model of each endpoint is unchanged. The body is the one that the same call without
`staged` returns after the apply of the staged change: a kind, attribute or relationship that the
change removes is left out, and the profile and template of a removed kind with it. A kind, attribute
or relationship that the change adds has no ID (`id` is `null`), because the database gives it one
when the apply stores it. `id` is part of the hash of a kind (only `attributes` and `relationships`
are left out of it), so the hash of an added kind, the hash of a kind that gains an attribute or
relationship, and the `main` hash differ from the ones after the apply. The order of `attributes` and
`relationships` can differ too: the applier appends an element that the change adds to its section,
and after the apply a process that reads the kind from the database again lists its elements in no
fixed order. One call differs too: on a
branch other than the default branch, `GET /api/schema/{schema_kind}` for a kind that the change
removes returns 422 with `staged=true`, while after the apply the call without `staged` returns the
default branch's definition of that kind when the default branch has it (`SchemaManager.get` reads a
kind that the branch lacks from the default branch). Access is
unchanged: anonymous sessions are accepted when anonymous read access is on.

Errors with `staged=true`:

| Status | When |
| --- | --- |
| `404` | the branch has no staged schema change |
| `422` | `GET /api/schema/{schema_kind}`: the staged schema has no such kind, a kind that the staged change removes included, with the message of the call without `staged` ("Unable to find the schema '<kind>' in the registry") |
| `422` | the staged schema change is invalid; the body lists each invalid operation with its position, reason and the branch's current value, or holds the schema error. Each message ends with the next step: "Stage the file again against the current schema of the branch, or discard the staged schema change." |

## `POST /api/schema/load` (changed)

New query parameter:

| Name | Type | Default | Notes |
| --- | --- | --- | --- |
| `force` | boolean | `false` | load the schema although a schema change is staged on the branch |

Without `force`, a load that changes the schema of a branch that holds a staged schema change is
refused with `422` and the message of spec FR-015 for a schema load and the dropdown and enum
mutations, which gives no detail of the staged change: "A schema change is staged on branch '<branch>'. Apply it with
SchemaChangeStagedApply or discard it with SchemaChangeStagedDiscard, or retry with force set to
true." The check runs under the schema lock, after the candidate schema is built and before the
validation, the migrations and any write, so a load that changes nothing is accepted with `200` and
the unchanged hash. The staged change stays staged after a forced load, and when the load changes
the schema of the branch, its impact then reads `out_of_date`.

## SDK (separate pull request on `opsmill/infrahub-sdk-python`)

`InfrahubSchema.load` and `InfrahubSchemaSync.load` gain `force: bool = False`, sent as the query
parameter `force=true` when true. The Git repository sync passes `force=True` (spec FR-016).
`infrahubctl schema load` gains `--force`, passed to `schema.load`, and the SDK's CLI reference is
regenerated in that repository. No other SDK method or CLI command changes.
