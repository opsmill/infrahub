# Implementation report: export the running schema

- Feature: export the running schema (`GET /api/schema/export` and `infrahubctl schema export`)
- Spec directory: `dev/specs/ifc-2964-schema-export`
- Infrahub repository, branch `po-ifc-3670-schema-export-endpoint`: base `91568a343a`, head `c2cb0e4242` at the end of the run, `80c4f0001a` after the fixes made after the run (before this update of the report)
- SDK submodule, branch `po-ifc-3669-schema-export-cli`: base `338fbdc188` (`origin/infrahub-develop`), head `e59fd9c8` at the end of the run, `efeebb71` after the fixes made after the run, `32c3902c` after the pull request reviews, `9cb60d54` after the line-width fix, `7f4a90d7`, `3dd712bf` and `0a5fd179` after the changes of 2026-12-01, `07b7f64d` after the local review of those changes, `b969aa34` after the local cubic review, `ee79914d` after the cubic review of the SDK pull request, `980d2b8f` after the cubic review of the Infrahub pull request
- Wall-clock time: about 3 hours
- Status: DONE. T052, T053 and T055 were out of scope for this run and are still open.

## Chunk ledger

| # | Chunk | Tasks | Done / partial / blocked | Commits |
| --- | --- | --- | --- | --- |
| 1 | Phase 1, setup | T001 to T003 | 3 / 0 / 0 | `1ab9153f42` |
| 2 | Phase 2, load contract | T004 to T009 | 6 / 0 / 0 | `047052e44e`, `0fe6ac3d31`, `7d62fbfad9`, `cea3377a6e`, `8beccf939a`; SDK `a327204b`, `2631a682` |
| 3 | Phase 2, models and helpers | T010 to T012 | 3 / 0 / 0 | `ddf451ba6f` |
| 4 | User Story 1, fixtures, coverage and reset | T013, T018, T019 | 3 / 0 / 0 | `5229ddbb79` |
| 5 | User Story 1, implementation | T015 to T017, T021 to T027 | 10 / 0 / 0 | `f061dcea2b`, `bcf4a0518c` |
| 6 | User Story 1, round trip and marks | T014, T020, T028 | 2 / 1 / 0 | `a0ba5b4cc2`, `f154250be1`; SDK `c405d508` |
| 7 | User Story 2, FULL mode | T029 to T033 | 5 / 0 / 0 | `878a50e917` |
| 8 | User Story 3, namespace filter | T034 to T037 | 4 / 0 / 0 | `2644e228e7` |
| 9 | User Story 4, SDK and CLI | T038 to T045 | 8 / 0 / 0 | SDK `3229eced`, `513bd033`; `6d758ff3b2` |
| 10 | Polish, generated files and changelog | T046, T047, T049, T051 | 4 / 0 / 0 | `3bfe7ed37f`, `f7e75cfe31`, `ef3085b0a0` |
| 11 | Polish, documentation | T048, T050 | 2 / 0 / 0 | `67b00a47a8`, `49efc3f3e4` |
| 12 | Older-server message fix, then T054 | T054 | 1 / 0 / 0 | SDK `e9b8eed4`; `fad9185370`, `71d13d4955` |
| Review | Fixes from the review | none | not applicable | SDK `e59fd9c8`; `c2cb0e4242` |

Decisions and surprises the chunks reported:

- Chunk 2: generic schemas have no `inherit_from` field, so only the node field has the mark. `POST /api/schema/check` returns 202, not 200, so the test asserts 202 and compares the `diff`, because that endpoint returns no hash. The new generated constant is `KEEP_IN_EXPORT_FIELDS`.
- Chunk 3: `ListAttributeParameters` has only `regex`. A List attribute therefore keeps a top-level `min_length` and `max_length`; only `regex` moves under `parameters`. FR-008 and data-model.md list List among the kinds that lose all three. Building the core baseline takes about 0.6 s per call.
- Chunk 4: the variation schemas are in `backend/tests/helpers/schema/export_variations.py`, so the functional tests can import them. There are 14, one more than the task list names: `relationship_settings` covers the relationship fields. The functional test app keeps the core schema in memory only, so `store_core_schema_of()` stores `BuiltinTag` before an extension to it can load.
- Chunk 5: the exporter leaves out a marked field, a pinned property or an empty list when it holds its default value. Without this, every node carried `inherit_from: []` and `relationships: []`.
- Chunk 6: the round trip of `models/base/` needed four marks that no variation schema needed. A schema read back from the database does not keep the order in which attributes and relationships were loaded, so the exporter now sorts them by `order_weight`, then by name. data-model.md and the text of T021 were updated to match. T014 is partial; see "Tasks not completed".
- Chunk 7: in FULL mode the load gives exactly the same deprecation warnings as in BRIEF mode.
- Chunk 8: a filter that names only restricted namespaces returns status 200 with empty `nodes` and `generics`. Changed after the run, in `31247b230c`: a restricted or unknown namespace now returns 404.
- Chunk 9: the SDK release constant is `SCHEMA_EXPORT_MIN_INFRAHUB_VERSION = "1.13.0"`. No source confirms it. The SDK also exports a `SchemaExportMode` enum, which the task list did not ask for.
- Chunk 10: the frontend REST types come from `pnpm codegen:openapi`, not `pnpm codegen` as T046 states. Neither generator found changes left over from the base branch.
- Chunk 11: the error texts in `docs/docs/schema/export.mdx` come from running each case. A test against a real 1.12.2 server found that the SDK never named the release for an older server. Chunk 12 fixed this.
- Chunk 12: a released server answers `GET /api/schema/export` with status 422 and the message `Unable to find the schema 'export' in the registry`. The spec had `Unable to find the schema export in the database.`, which is only the default text of the exception. The SDK now matches the real message exactly. tasks.md, research.md and contracts/schema-export-api.md were corrected.

## Fields that received a keep_in_export mark

| Write model | Field | Validation error without the mark |
| --- | --- | --- |
| `NodeSchemaWrite` | `inherit_from` | Set by the task list: processing cannot rebuild the list of generics a node inherits from |
| Attribute write models | `read_only` | "PoolCircuit.vlan_id is a NumberPool it has to be a read_only attribute" |
| Attribute write models | `choices` | "The property 'choices' is required for kind=Dropdown" |
| Attribute write models | `unique` | "HFID of InfraInterfaceL2 refers to peer InfraDevice with a non-unique combination of attributes" |
| `RelationshipSchemaWrite` | `identifier` | "Identifier of relationships must be unique for a given direction" (InfraBGPPeerGroup) |
| `RelationshipSchemaWrite` | `cardinality` | "relationship must be of cardinality one (`device`)" |
| `RelationshipSchemaWrite` | `optional` | "relationship must be mandatory (`device`)" |

Processing does derive an `identifier` and a `unique` value. Without the stored values, however, the BRIEF candidate fails validation before the loop can put them back, and the export falls back to FULL. The marks are on the field definitions in `backend/infrahub/core/schema/definitions/internal.py`; the generator writes them into `KEEP_IN_EXPORT_FIELDS` in the SDK's `contract.py`.

## Tasks not completed

- T052: not in scope for this run. Opening the SDK pull request is a manual step.
- T053: not in scope for this run. The `python_sdk` pointer can move only after the SDK pull request merges.
- T055: not in scope for this run. The quickstart scenarios are manual.
- T014 is marked done, with one assertion changed. It was to assert that BRIEF writes `unique`, `human_friendly_id` and `uniqueness_constraints` on the node with a unique attribute. T028 added the mark on `unique`, so processing derives the other two values again and the loop leaves them out. The test asserts only `unique`, and does not assert that the other two are left out. The loop has no second removal pass (A1). The example in research R3 and T013 expected all three values. The feature owner accepted the current behavior on 2026-11-27, and the test now asserts that the two derived values are left out.

## Local-pass evidence

| Test id | Type | Run command | Passed at (ISO 8601) | Environment | Pass line |
| --- | --- | --- | --- | --- | --- |
| Existing inheritance tests, `backend/tests/unit/core/schema/test_node_inheritance.py` | unit | `uv run pytest backend/tests/unit/core/schema/test_node_inheritance.py` | 2026-11-26T14:28Z | n/a | `5 passed, 1 warning in 0.06s` |
| `tests/unit/sdk/test_schema.py::test_validate_schema_accepts_infrahub_version` (SDK) | unit | `cd python_sdk && uv run pytest "tests/unit/sdk/test_schema.py::test_validate_schema_accepts_infrahub_version" -v` | 2026-11-26T14:30:37+00:00 | n/a | `1 passed in 0.03s` |
| `backend/tests/functional/api/test_load_schema.py::TestLoadSchemaWithInfrahubVersion` (2 tests) | functional | `uv run pytest "backend/tests/functional/api/test_load_schema.py::TestLoadSchemaWithInfrahubVersion" -v` | 2026-11-26T14:31:16+00:00 | Neo4j through testcontainers | `2 passed, 1 warning in 60.86s` |
| `backend/tests/unit/schema/export/test_exporter.py` (baseline, conversion, normalization, attribute order) | unit | `uv run pytest backend/tests/unit/schema/export/` | 2026-11-26T14:43:14Z | n/a | `15 passed, 1 warning in 3.92s` |
| `test_variation_schemas.py`, `test_field_coverage.py` | unit | `uv run pytest backend/tests/unit/schema/export/` | 2026-11-26T14:56:31Z | n/a | `34 passed, 1 warning in 16.32s` |
| `test_schema_export.py::TestResetToCoreSchema` (2 tests) | functional | `uv run pytest backend/tests/functional/api/test_schema_export.py` | 2026-11-26T14:56:52Z | Neo4j through testcontainers | `2 passed, 1 warning in 80.64s` |
| `test_brief_mode.py` (loop end, two fallbacks, memory, read-only), `backend/tests/unit/api/test_schema_export_route.py` | unit | `uv run pytest backend/tests/unit/schema/export/ backend/tests/unit/api/test_schema_export_route.py backend/tests/unit/api/test_schema_load_contract.py -q` | 2026-11-26T15:17:00Z | n/a | `79 passed, 2 warnings in 31.25s` |
| `test_brief_mode.py::test_brief_export_loads_to_the_same_schema_without_the_fallback[*]` (14 variations) and attribute order tests | unit | `uv run pytest backend/tests/unit/schema/export/ backend/tests/unit/api/test_schema_export_route.py -q -n 6` | 2026-11-26T15:58:13Z | n/a | `62 passed, 13 warnings in 111.31s` |
| `TestSchemaExportOfBaseModels`, `TestSchemaExportOfVariationSchemas` (BRIEF) | functional | `uv run pytest backend/tests/functional/api/test_schema_export.py -s -p no:randomly` | 2026-11-26T15:59:22Z | Neo4j through testcontainers | `19 passed, 1 warning in 178.20s` |
| `test_full_mode.py` (48 tests), route tests for FULL and an unknown mode | unit | `uv run pytest backend/tests/unit/schema/export/ backend/tests/unit/api/test_schema_export_route.py -q -n 4` | 2026-11-26T16:23:48Z | n/a | `112 passed, 9 warnings in 108.85s` |
| Both functional classes in BRIEF and FULL mode, `test_export_rejects_an_unknown_mode` | functional | `uv run pytest backend/tests/functional/api/test_schema_export.py -s -v -p no:randomly` | 2026-11-26T16:19:05Z | Neo4j through testcontainers | `36 passed, 1 warning in 228.92s` |
| Namespace filter tests in `test_brief_mode.py` and `test_full_mode.py` (4 tests) | unit | `uv run pytest backend/tests/unit/schema/export/ -k namespace -rA -q -p no:randomly` | 2026-11-26T16:32:41Z | n/a | `10 passed, 102 deselected, 1 warning in 27.51s` |
| `TestSchemaExportOfBaseModels::test_export_of_one_namespace_writes_its_entries_as_the_unfiltered_export[BRIEF,FULL]` | functional | `uv run pytest backend/tests/functional/api/test_schema_export.py -k TestSchemaExportOfBaseModels -q -rA` | 2026-11-26T16:33:29Z | Neo4j through testcontainers | `18 passed, 20 deselected, 1 warning in 139.54s` |
| SDK `tests/unit/sdk/test_schema_export.py` (11) and `tests/unit/ctl/schema/test_schema.py` export tests (8) | unit | `cd python_sdk && uv run pytest tests/unit/sdk/test_schema_export.py tests/unit/ctl/schema/test_schema.py -v` | 2026-11-26T16:40:13+00:00 | n/a | `32 passed, 4 warnings in 0.38s` |
| SDK older-server tests (`test_export_names_the_release_on_an_older_server`, `test_export_reports_other_errors_as_returned`, `test_schema_export_error_response`) | unit | `cd python_sdk && uv run pytest tests/unit/sdk/test_schema_export.py tests/unit/ctl/schema/test_schema.py -q -rA -k "older or other or error"` | 2026-11-26T17:03:37+00:00 | n/a | `11 passed, 23 deselected, 4 warnings in 0.11s` |
| Final rerun, backend export unit and route tests | unit | `uv run pytest backend/tests/unit/schema/export/ backend/tests/unit/api/test_schema_export_route.py -q -n 4` | 2026-11-26T17:06:33+00:00 | n/a | `116 passed, 9 warnings in 122.84s` |
| Final rerun, `test_schema_export.py` and `test_load_schema.py` | functional | `uv run pytest backend/tests/functional/api/test_schema_export.py backend/tests/functional/api/test_load_schema.py -q` | 2026-11-26T17:08:57+00:00 | Neo4j through testcontainers | `58 passed, 1 warning in 321.29s` |
| Final rerun, SDK unit suite | unit | `cd python_sdk && uv run pytest tests/unit/ -q -n 4` | 2026-11-26T17:08:40+00:00 | n/a | `3160 passed, 2 skipped, 1 xfailed, 29 warnings in 13.30s` |

Export time and pass count printed by the functional tests for `models/base/`:

- `TestSchemaExportOfBaseModels BRIEF: schema export in 2.808 s, 2 passes` (an earlier run printed 2.147 s, 2 passes)
- `TestSchemaExportOfBaseModels FULL: schema export in 0.003 s, 0 passes`

## Review findings

Review mode: plugin (pr-review-toolkit). Five agents reviewed both ranges: this repository from `91568a343a` and `python_sdk` from `origin/infrahub-develop`. Then code-simplifier ran. The Infrahub tree held only the `python_sdk` entry and the SDK tree was clean, so code-simplifier was not skipped. Its edits were recorded as low findings and then discarded.

| Severity | Repository, file | Summary | Outcome |
| --- | --- | --- | --- |
| high | Infrahub, `docs/docs/schema/export.mdx` | The BRIEF example shows `on_delete: cascade`, which the reviewer said BRIEF leaves out | Not changed: the real export writes it, because without `kind` processing derives `no-action`, so the loop puts both values back |
| high | Infrahub, `tasks/backend.py` | The docstring says the export never removes a marked field, but it does when the field holds its default | Fixed in `c2cb0e4242` |
| medium | Infrahub, `internal.py`, `tasks/backend.py`; SDK, generated `contract.py` | Comment says processing does not derive the marked fields and that an export without them fails to load | Fixed in `c2cb0e4242`, regenerated in SDK `e59fd9c8` |
| medium | Infrahub, `dev/knowledge/backend/schema-export.md` | Repeats the claim above | Fixed in `c2cb0e4242` |
| medium | SDK, `changelog/+schema-export-endpoint.changed.md` | Says lengths move under `parameters` for every kind except List; true only for Text and TextArea | Fixed in SDK `e59fd9c8` |
| medium | Infrahub, `exporter.py` | Docstring of `convert_deprecated_attribute_fields` misstates when the top-level value is dropped | Fixed in `c2cb0e4242` |
| medium | Infrahub, `api/schema.py`, `exporter.py` | The async route runs the export on the event loop; each BRIEF pass builds a 0.6 s baseline, so an export blocks the API worker for seconds | Fixed after the run in `61ff4d8b5e`: the export runs in a thread |
| medium | Infrahub, `exporter.py` | Looking up `KEEP_IN_EXPORT_FIELDS` by class name returns an empty set when a write class is renamed, and the export then falls back to FULL | Deferred |
| medium | Both | `SchemaExportMode` is defined in both repositories, so the two copies can drift | Deferred |
| medium | Infrahub, `exporter.py` | The fallback warning logs no exception type and no stack trace | Deferred |
| medium | SDK, generated write models and `schema/__init__.py` | `extra="ignore"` drops fields a newer server sends, and nothing warns the user | Fixed for the CLI after the run in SDK `efeebb71`; `export` in Python still drops them |
| medium | SDK, `ctl/schema.py` | `--namespaces` with a mistyped or restricted namespace prints "No user-defined schema found to export." and exits 0, with no message about the namespace | Fixed after the run in `31247b230c` and SDK `a5c82404`: the server returns 404 and the CLI prints one error per namespace |
| medium | Infrahub, `tests/unit/schema/export/conftest.py` | The round-trip check uses the same normalization function as the loop, so a bug there would be hidden in both | Deferred |
| medium | Infrahub, unit tests | The export unit tests take about 214 s; a module-scoped fixture would make the filter tests faster | Deferred |
| low | Infrahub, `exporter.py` | `ExportedField` allows `collection` without `element_name` | Deferred |
| low | Infrahub, `models.py` | `generics` and `nodes` repeat the parent's declarations | Deferred |
| low | SDK, `export.py` | `SchemaExportDocument` accepts `extensions`, and `split_by_namespace` drops them | Fixed after the run in SDK `efeebb71`: `split_by_namespace` copies every other top-level field |
| low | SDK, `export.py` | `split_by_namespace` assigns lists after construction and shares node instances with its input | Fixed after the run in SDK `efeebb71` for the assignment; the dicts of the nodes are still shared with the input |
| low | SDK, `schema/__init__.py` | `_parse_export_response` repeats the filter in `as_error_list` | Deferred |
| low | SDK, `schema/__init__.py` | The `Raises:` sections omit `JsonDecodeError` and the pydantic `ValidationError` | Deferred |
| low | SDK, `ctl/schema.py` | `--single-file` writes `generics: []` when a branch has no generics | Deferred |
| low | Infrahub, route and functional tests | Exact FastAPI 422 bodies, exact validator messages, exact BRIEF bodies and private attributes are asserted | Deferred |
| low | SDK tests | No test of a non-JSON 200 body, a 401 or 403 through the CLI, or a mode value that is not valid | Deferred |
| low | Infrahub tests | The marks on `identifier`, `cardinality`, `optional` and `unique` are tested only by the functional `models/base/` run | Deferred |
| low | Infrahub, `exporter.py` | The `_reduce` docstring overstates what the loop leaves out | Deferred |
| low | Infrahub, `export.mdx` | "writes to a new directory"; the command also writes to an existing directory | Deferred |
| low | Infrahub, `export.mdx`, knowledge doc | "Today this is" phrases will go out of date | Deferred |
| low | Infrahub, `exporter.py` | Code-simplifier: build the `namespace + name` kind string in one function | Deferred, discarded |
| low | Infrahub, `exporter.py` | Code-simplifier: use `PARAMETERS_FIELD` and `ATTRIBUTES_FIELD` instead of string literals | Deferred, discarded |
| low | Infrahub, `exporter.py` | Code-simplifier: one `_remove_ids` function instead of two copies of the loops | Deferred, discarded |
| low | Infrahub, `exporter.py` | Code-simplifier: pass the document to `_reduce` without copying it | Deferred, discarded |
| low | SDK, `export.py` | Code-simplifier: collect namespaces with `dict.fromkeys` | Deferred, discarded |

The code-reviewer also noted that `infrahub.api.schema` fails to import until the `python_sdk` pointer moves, because the exporter imports `KEEP_IN_EXPORT_FIELDS`. CI on the Infrahub pull request fails until T053.

## Autonomous decisions

- US1 was split into three chunks: T013, T018 and T019; then T015 to T017 with T021 to T027; then T014, T020 and T028. Each test had to pass before its chunk reported done, but the round-trip tests could pass only after the implementation and the marks.
- Polish was split into three chunks: the generated files with the changelog and the CSV page; the two documents; then T054.
- The older-server message was fixed although the spec stated the other message. The spec message never reaches the client, so FR-016 did not work.
- The `unique` mark and its effect on T014 were accepted rather than reverted. The mark follows the T028 rule; without it, the BRIEF export of `models/base/` falls back to FULL.
- The first high finding was not applied, because running the export showed the reviewer was wrong.
- Four medium findings that made false statements in comments, docs and a changelog fragment were fixed with the two high findings.
- Rule breaks by chunk agents: chunk 3 edited `exporter.py` once with an inline Python script, and chunk 8 appended tests to `test_full_mode.py` with a heredoc. Code-simplifier also used a script, but its edits were discarded. In each case the content is what the agent intended, and every later check passed.

## Fixes made after the run

A second review ran after the run: `/code-review` at `xhigh` with the rules in `REVIEW.md` on this repository (`git diff origin/schema-export-ifc-2964...HEAD`), and the same review on the SDK branch, because `REVIEW.md` leaves out changes inside `python_sdk`. Each fix below has a test that fails without it.

| Commit | Change |
| --- | --- |
| `61ff4d8b5e` | The route runs the export in a thread, so the API worker answers other requests during an export. |
| `31247b230c`, SDK `a5c82404` | A namespace that does not exist on the branch, or that is restricted, returns 404 before any work. Each error names its namespace in `extensions.namespace`, so a client can tell it from the 404 that an unknown URL returns. The CLI prints one error per namespace. |
| `d9fb426e5f` | The processed core schema is built once per process, and each pass loads into a copy of it. A repeated BRIEF export of `models/base/` takes 1.1 to 1.4 s instead of about 2.6 s. |
| `6132d64ba8` | The thread reads a copy of the branch schema with its own cache, so a schema change that purges the registry cache during an export cannot remove a kind the export reads. BRIEF also falls back to FULL when processing a candidate raises `SchemaNotFoundError` or `AttributePathParsingError`. |
| `80c4f0001a` | The export leaves out only the six relationships processing adds, matched by kind, name and identifier. A relationship the schema owner defined with kind `Group`, `Profile`, `Hierarchy` or `Template` was left out before. |
| SDK `90f49d42` | The SDK reports the errors of the export with its own exceptions: `AuthenticationError`, `BranchNotFoundError`, `VersionNotSupportedError`, `SchemaNamespaceNotFoundError`, `URLNotFoundError` and `InvalidResponseError`. The new exceptions can be pickled and copied. |
| SDK `58ced06a` | The CLI reports a rejected login as an authentication failure, and prints paths and names that contain square brackets as written. |
| SDK `efeebb71` | The CLI writes the JSON body the server returned, after the SDK has checked it, instead of the SDK write models. With an SDK older than the server, a field that a later Infrahub release adds was left out of the files with no message; it is now written. `split_by_namespace` takes and returns dicts and copies every other top-level field to each namespace document. `export` still returns a `SchemaExportDocument`, so Python code that calls it still drops unknown fields. |

## Fixes from the pull request reviews

The `reviewing-pull-requests` review of opsmill/infrahub#11772 and a `code-reviewer` review of SDK `efeebb71` ran after the pull requests were opened. Each code fix below has a test that fails without it.

- Infrahub: each API worker runs at most two exports at the same time (`SCHEMA_EXPORT_MAX_CONCURRENT` in `api/schema.py`), and further requests wait for a free slot.
- Infrahub: a `BRIEF` export of a branch with no user-defined nodes or generics returns without processing the core schema.
- Infrahub: the REST error handler ignores `error_extensions` whose length differs from the number of messages, instead of failing with a 500 that hides the error.
- Infrahub: a changelog fragment names the seven OpenAPI components split into `-Input` and `-Output`.
- Infrahub: the knowledge document lists the four errors that send `BRIEF` to the `FULL` fallback, and no longer says the loop never fails the request.
- SDK `32c3902c`: `split_by_namespace` accepts the `SchemaExportDocument` that `export` returns again, as well as a dict. The export response body is parsed once. The sync `_export_payload` is tested. The generated `contract.py` docstring describes `KEEP_IN_EXPORT_FIELDS`.
- SDK `9cb60d54`: `infrahubctl schema export` writes a value without a line break on one line, however long it is. PyYAML split values longer than 80 characters, such as a Jinja2 template, over several lines; the files loaded to the same values but were hard to read.
- Not changed: `GENERATED_RELATIONSHIPS` keeps its literal names and identifiers, because schema processing has no constants for them to import; adding them would change processing code.

## Decisions made after the run

- Concurrent exports (changed 2026-11-30): each API worker runs at most two exports at the same time, and further requests wait. The feature owner first left this out because few export requests are expected, then added the limit after the pull request review showed that the admission middleware does not shed `/api/schema` paths and that the exports share the default thread pool.
- OpenAPI component names (2026-11-30): in `schema/openapi.json`, seven write components (`NodeSchemaWrite`, `GenericSchemaWrite` and five attribute write components) are each split into an `-Input` and an `-Output` component, because the export uses the write models as a response. The JSON the API sends does not change. A changelog fragment names the rename for clients generated from the OpenAPI document.
- The 404 for a namespace is told apart from the 404 for an unknown URL by the `extensions.namespace` field, not by the status or the message.
- The core schema baseline is built once per process and reused, after a test showed that processing replaces the schema objects it changes instead of changing them in place.
- The list of relationships processing adds is kept by hand, matched by kind, name and identifier. A relationship the schema owner defined with the same kind, name and identifier as a generated one is still left out. The long-term fix is to record on each relationship, attribute and field whether processing added it.
- T014 (2026-11-27): the feature owner accepts that BRIEF writes `unique: true` and leaves out the `human_friendly_id` and `uniqueness_constraints` derived from it. The test now asserts that both are left out; it fails when the `unique` mark is removed. The spec documents were updated to match.
- SDK release constant (2026-11-27): the schema export ships with Infrahub 1.13.0, so `SCHEMA_EXPORT_MIN_INFRAHUB_VERSION = "1.13.0"` stays.
- SDK public API (2026-11-27): the feature owner accepts the removed names and the new return type of `export`. The `removed` changelog fragment lists the removed names for the SDK release notes.
- Changes from the pull request review on 2026-12-01, decided by Baptiste and Patrick (tasks T056 to T059):
  - Both modes leave out the `state` of every node, generic, attribute, relationship and dropdown choice (`exporter.py::INSTANCE_FIELDS`), because a stored element is always `present`.
  - `BRIEF` never writes `default_filter` (`exporter.py::FULL_MODE_ONLY_FIELDS`), and the reduction loop does not compare it. A `BRIEF` export therefore no longer loads to the same schema for this field, and the round-trip tests leave it out of the `BRIEF` comparison. A node that takes `default_filter` from a generic Infrahub defines, such as `IpamIPPrefix`, takes it again on load. Baptiste and Patrick accept this, because processing sets and changes `default_filter`, so the stored value is not always one the schema owner wrote.
  - SDK `7f4a90d7`: `infrahubctl schema export` passes each file through `format_schema_text`, and `infrahubctl schema format` writes `infrahub_version` after `version` and has no line-width limit.
- Local review of the 2026-12-01 changes (`pr-review-toolkit:code-reviewer`, one review per repository). Fixed:
  - When processing rejects the `BRIEF` candidate, the export returned the `FULL` document with `default_filter`. The fallback now leaves out `FULL_MODE_ONLY_FIELDS`, and the fallback test sets `default_filter`.
  - SDK `07b7f64d`: the CLI renders every file before it writes any, so a `FormatError` leaves no partial export; a list that holds no mapping is written inline, because the indentation of `schema format` wrote a nested list as `-   - device`; the long-value tests use values over 4096 characters.
  - Docs and changelog wording: the `---` marker, the inline lists, SC-002, and two assertions that used `.get()` where the key must be absent.
  - Not changed: Typer shows the custom `--directory` default in parentheses. Strings such as `1e3` and `0o17` are written without quotes, so a YAML 1.2 loader reads them as numbers; PyYAML, which `infrahubctl schema load` uses, reads them as strings, and the export behaved the same before these changes.
- Local cubic review of both pull requests on 2026-12-01. Fixed:
  - A cancelled export request gave its slot back while its thread kept running, so cancelled requests could run more than `SCHEMA_EXPORT_MAX_CONCURRENT` exports. The route now gives the slot back only when the export thread ends; a unit test cancels a request during an export and fails on the previous code.
  - The timing functional test checks `passes` and `duration_seconds`, and the knowledge doc says a `BRIEF` export processes the schema once or more.
  - SDK `b969aa34`: tests for a 200 response whose body is not JSON, for both clients and the CLI.
  - Not changed: the SDK export has no integration test against a running server, because no published Infrahub image has the endpoint yet.
- Cubic review of the [SDK pull request](https://github.com/opsmill/infrahub-sdk-python/pull/1554) on 2026-12-01. Fixed in SDK `ee79914d`:
  - `split_by_namespace` went through generics before nodes whatever the order of the input, so its docstring was wrong for an input that lists nodes first. It now goes through the sections in the order of the input; a unit test lists nodes first. The files that `infrahubctl schema export` writes do not change, because the CLI sorts the namespaces.
  - The SDK changelog said every value is written on one line. A value that holds a line break still takes several lines, so the changelog now says this of a value without a line break.
  - Not changed: the two comments that ask for a test against a running server. Patrick replied on the pull request that the test waits for a follow-up issue, because the integration tests run against a published Infrahub image.
- Cubic review of the [Infrahub pull request](https://github.com/opsmill/infrahub/pull/11772) on 2026-12-01:
  - Fixed: the user documentation called `IpamIPPrefix` and `IpamIPAddress` generics Infrahub defines; it now names the nodes that inherit from `BuiltinIPPrefix` or `BuiltinIPAddress`. The comment on `keep_in_export` now says a marked field is left out when it holds its default, and the comment the generator writes above `KEEP_IN_EXPORT_FIELDS` in the SDK no longer says the export writes every value (SDK `980d2b8f`).
  - Not changed: the knowledge document describes amendment A1 as accepted, which Patrick confirmed as settled on 2026-12-01. The `python_sdk` pointer names the head of the open SDK pull request until it merges (T053).
- Aaron's review of both pull requests on 2026-12-02 (approved, with comments). Changed (Phase 9, T060 to T062):
  - [Infrahub](https://github.com/opsmill/infrahub/pull/11772): a relationship the schema owner wrote with the kind, name and identifier of a generated one, such as `parent` with `optional: true`, was left out with no warning, so the target got the generated relationship. Both modes now write such a relationship when processing does not give it again with its stored values. `FULL` now processes the schema once, or twice when it adds such a relationship. Patrick decided to fix this so that the export is correct.
  - Infrahub: the export runs in `SchemaExportRunner`, on a thread pool of its own with two threads, instead of the module-level semaphore, task, `asyncio.shield` and done callback. An export cancelled while it waits for a thread now never runs. `SCHEMA_EXPORT_MAX_CONCURRENT` moved from `api/schema.py` to `schema/export/runner.py`. Patrick accepted this in his reply.
  - Infrahub: the performance measurement in the knowledge document is Aaron's, from his review comment; Patrick decided to keep the design because few export requests are expected.
  - A local review of this round's diff (a code review and a test-coverage review) found that a `BRIEF` export whose candidate failed before the generated relationships were compared fell back to a document without them. The fallback now returns what a `FULL` export returns. It also added tests for a relationship whose owner changed only its order weight, the `FULL` fallback, the order of the written relationships, and the runner's shutdown; each fails when the code it covers is broken.
  - [SDK](https://github.com/opsmill/infrahub-sdk-python/pull/1554) `4980fc50`: the changelog says which relationships of kind `Group`, `Profile`, `Hierarchy` or `Template` the export now writes.
  - Not changed: Aaron measured that an export slows down the other requests of the API worker by about 5 ms per `await` while it runs. Patrick replied that the design stays, because few export requests are expected, and that the endpoint will be watched. The knowledge document records the measurement.
- Cubic review of the [Infrahub pull request](https://github.com/opsmill/infrahub/pull/11772) on 2026-12-02 (T063):
  - Fixed: the runner copied the branch schema before an export waited for a thread, so every waiting request held a copy. The runner now takes one of `SCHEMA_EXPORT_MAX_CONCURRENT` slots first and keeps it until the export thread ends; the copy stays on the event loop, because a schema refresh changes the registry's schema branch there. Shutdown cancels the requests that wait for a slot. A unit test fails when the copy is taken before the slot.
  - Fixed: the user documentation listed the generated relationships the export writes under "Both modes leave out"; they are now in a paragraph after the list. The knowledge document says a `FULL` export processes the schema only when a stored node or generic holds a generated relationship. The changelog says Infrahub adds these relationships to nodes and generics.
- The four contract items below go into the Infrahub pull request description for the reviewers to agree.

## Plan for the findings that are still open

Planned as follow-up tickets:

- Record whether processing added a relationship, attribute or field, so the exporter no longer needs a list kept by hand.
- Tell the client when a BRIEF export falls back to FULL. Today only the server log shows it.
- Log each deprecation warning once per export. Today each pass of the BRIEF loop logs it again.
- After an Infrahub release includes the export endpoint: an SDK integration test that runs `infrahubctl schema export` against that release and loads the files again.
- Optional: stop an export when its client disconnects, and let the admission middleware shed exports when the server is overloaded.

Open questions for the pull request descriptions, because `backend/AGENTS.md` asks for agreement first or the design document says otherwise:

- the new REST endpoint `GET /api/schema/export` (`backend/AGENTS.md`, Ask First: new REST endpoints);
- the `keep_in_export` mark in the schema definitions (`backend/AGENTS.md`, Ask First: core schema definition changes);
- the `extensions.namespace` field in REST error responses.

Settled on 2026-12-01, as confirmed by Patrick: BRIEF can write a derived value next to the value it comes from, which the design document lists as left out (amendment A1), and the export leaves out `IpamNamespace` (amendment A2).

Other findings that are still open:

- The CLI leaves the files of an earlier export in a directory it writes to again.
- Loading an export that holds `infrahub_version` into a server without this change.
- No SDK integration test against a running server.
- The deferred rows of the first review table above.

## Suggested next steps

1. Create the follow-up tickets listed above.
2. Run `/pre-ci`, then open the SDK pull request (T052). Open the Infrahub pull request as a draft: its CI fails until the SDK pull request merges and the pointer moves (T053). Then run the quickstart (T055).
