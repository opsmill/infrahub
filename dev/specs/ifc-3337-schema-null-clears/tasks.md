---

description: "Task list for IFC-3337: clear a schema value by loading an explicit null"
---

# Tasks: Clear a schema value by loading an explicit null

**Input**: Design documents from `dev/specs/ifc-3337-schema-null-clears/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/schema-load.md](contracts/schema-load.md), [quickstart.md](quickstart.md)

**Tests**: Required. Every functional requirement in spec.md names its tests, and the constitution (Principle IV) requires an integration Docker test for `computed_attribute`. Write each test task before the implementation task it covers, and check that it fails first.

**Organization**: Phase 1 is the SDK pull request, in the `python_sdk` submodule, done outside the `/speckit-opsmill-implement` run of this repository. Phase 2 adds the backend warning type. Phase 3 builds the load-time mechanism that both user stories need: the payload walk, the clearer, and the operation builder of a schema load. Phase 4 (User Story 1) adds the regex and `parameters` cases and the merge, rebase and proposed-change checks. Phase 5 (User Story 2) covers the other allow-listed fields and `optional`. Phase 6 adds the repository sync logging, which serves both stories.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: The user story the task belongs to (US1, US2)
- Sites inside a file are named by module path and symbol, never by line number

## Rules that apply to every task

- Load `dev/guidelines/backend/python.md`, `dev/guidelines/backend/testing.md`, `dev/guidelines/backend/component-design.md` and `dev/guidelines/code-doc-style.md` before writing backend code or tests. Load `dev/guidelines/backend/exceptions.md` before writing a `try`/`except`. For SDK code, follow `python_sdk/AGENTS.md` and the rules in `python_sdk/.agents/rules/`.
- Read `dev/knowledge/backend/schema-changes.md` (*How a load, a check and a mutation build their schema*) before changing the schema load, and `dev/knowledge/backend/merge-schema-checks.md` before changing the merge, rebase or proposed-change checks.
- The allow-list (spec FR-001), used by every task below:
  - Attribute: `parameters` and each field directly inside it, except on a `NumberPool` attribute; `default_value`; `computed_attribute`; `enum`
  - Relationship: `common_parent`
- Never-set values (research Decision 3): `parameters: null` becomes `get_attribute_parameters_class_for_kind(kind)()`; every other allow-listed field becomes `None`.
- Warning types: `SchemaWarningType.IGNORED_VALUE` with value `"ignored_value"` for an ignored `null`, and `SchemaWarningType.KEPT_VALUE` with value `"kept_value"` for a stored value kept because the file leaves out its key. Messages, verbatim from [contracts/schema-load.md](contracts/schema-load.md):
  - FR-006 (`ignored_value`), one warning per field name, every `{kind, field}` in `kinds` (`field` is the attribute or relationship name, empty for a node or generic field): `'<field>' cannot be cleared with null, the submitted value is ignored`
  - FR-004 (`ignored_value`): `The parameters of the NumberPool attribute '<attribute>' cannot be cleared, the submitted value is ignored`
  - FR-012 (`kept_value`), one warning per field path such as `parameters.regex` or `default_value`, every `{kind, field}` in `kinds`: `'<field path>' is not in the file and keeps its stored value, set it to null to remove it`
- New internal data types are frozen dataclasses (constitution Principle III). New components take collaborators through `__init__` as required parameters.
- SDK version during the run: the backend returns the `ignored_value` and `kept_value` warning types from T006 onward, and an SDK without T001 fails to parse a load response that contains either type. Before the run starts, check out the head of the T004 SDK branch in the `python_sdk` submodule working tree, so tests that load a schema through the SDK (the Git repository sync, `client.schema.load`) parse the new types. During development the feature branch commits the pointer to the head of the SDK branch (decided 2026-12-02); T005 moves it to the merged commit on `origin/infrahub-develop` once the SDK pull request merges. If a test that loads a schema through the SDK fails with a validation error on `SchemaWarning.type`, check the submodule commit first; with the old commit this failure is expected and is not a regression.

---

## Phase 1: SDK pull request (outside the `/speckit-opsmill-implement` run)

**Purpose**: The SDK parses the two new warning types, and the schema formatter keeps `optional: false` on attributes (FR-011, research Decisions 5 and 6). Phase 8 adds the FR-013 changes to the same SDK branch.

**How to run**: Work in the `python_sdk` submodule on a new branch from `origin/infrahub-develop` (not the SDK's own `develop`). Do T001 to T004 by hand or with `speckit-implement` limited to these task IDs, and review the SDK diff inside the submodule before pushing. Tick T001 to T004 before starting `/speckit-opsmill-implement` in this repository. T005 is a manual step after the SDK pull request merges; the `/speckit-opsmill-implement` run leaves it open.

- [x] T001 [P] Add `IGNORED_VALUE = "ignored_value"` and `KEPT_VALUE = "kept_value"` to `SchemaWarningType` in `python_sdk/infrahub_sdk/schema/__init__.py`, and add a test in `python_sdk/tests/unit/sdk/test_schema.py` that a `SchemaLoadResponse` with one warning of each type parses.
- [x] T002 [P] Dropped on 2026-12-03: #11745 moved the schema export to the server and removed `schema_to_export_dict`, so the rebase of the SDK branch onto `infrahub-develop` removed this change and its test (research Decision 6). Original task: remove `"optional": False` from `_ATTR_EXPORT_DEFAULTS` in `python_sdk/infrahub_sdk/schema/export.py`, so `schema_to_export_dict` writes `optional` on every exported attribute. Keep `"optional": True` in `_REL_EXPORT_DEFAULTS`, because relationships are not affected. In `python_sdk/tests/unit/sdk/test_schema_export.py`, add a test that a required attribute is exported with `optional: false`, and update any existing assertion that expects the key to be missing.
- [x] T003 [P] Remove `"optional": False` from `ATTRIBUTE_DEFAULTS` in `python_sdk/infrahub_sdk/ctl/schema_format.py`, so `infrahubctl schema format --strip-defaults` keeps `optional: false` on attributes. Keep `"optional": True` in `RELATIONSHIP_DEFAULTS`. Update the module docstring, which gives `optional` on an attribute as an example of a stripped default. In `python_sdk/tests/unit/ctl/test_schema_format.py::test_strip_defaults_removes_only_default_values`, change the assertion that `optional` is removed from an attribute with `optional: false`, and check that the other attribute defaults are still removed.
- [x] T004 Add changelog fragments in `python_sdk/changelog/` following that repository's towncrier convention: one for the two new warning types, one for the schema formatter keeping `optional: false` (the export part was dropped with T002). Run `uv run invoke format lint-code` and `uv run invoke docs-generate` in `python_sdk/`, and commit any generated doc change. Ask the user before pushing the branch to `opsmill/infrahub-sdk-python` and opening a pull request against `infrahub-develop` (depends on T001, T002, T003).
- [X] T005 Manual, after the T004 pull request merges: move the `python_sdk` submodule pointer in this repository to the merged commit on `origin/infrahub-develop`, and commit the pointer change on the feature branch (depends on T004).

**Checkpoint**: The SDK pull request is open. Phase 2 onward does not wait for it, except T037.

---

## Phase 2: Backend setup (the `ignored_value` and `kept_value` warning types)

**Purpose**: Add the two new warning types to the backend, and regenerate the files that export them. Every later phase emits these types.

- [x] T006 Add `IGNORED_VALUE = "ignored_value"` and `KEPT_VALUE = "kept_value"` to `SchemaWarningType` in `backend/infrahub/core/schema/__init__.py`.
- [x] T007 Regenerate `schema/openapi.json` with `uv run invoke schema.generate-jsonschema`, then `frontend/app/src/shared/api/rest/types.generated.ts` with `cd frontend/app && pnpm codegen`. Check that the only change in both files is the `SchemaWarningType` enum (depends on T006).

**Checkpoint**: The backend accepts the `ignored_value` and `kept_value` warning types.

---

## Phase 3: Foundational (record the nulls and apply them on a schema load)

**Purpose**: The load-time mechanism of research Decisions 1 to 6 and 9. Both user stories depend on it.

**CRITICAL**: No user story work can begin until this phase is complete.

### Tests for Phase 3

- [x] T008 [P] Write unit tests for reading one file with `SchemaFieldClearsReader.read` in `backend/tests/unit/core/schema/test_cleared_fields.py`. Each test passes a raw payload dict (one schema file) and checks `clears`, `ignored`, `values_set`, `listed_elements` and `optional_keys`. Cases:
  - `parameters: {regex: null}` on an attribute of a node gives one clear with `path_type` `attribute`, `field_name` the attribute name, `property_name` `"parameters.regex"`, and `schema_kind` the node kind (namespace plus name).
  - `parameters: null` gives one clear with `property_name` `"parameters"`; `parameters: {}` gives no clear.
  - `default_value: null`, `computed_attribute: null` and `enum: null` on an attribute, and `common_parent: null` on a relationship (`path_type` `relationship`), each give one clear.
  - The same fields under `generics` and under `extensions.nodes` are recorded.
  - `branch: null` on an attribute is recorded in `ignored`, not in `clears`.
  - `human_friendly_id: null` on a node is recorded in `ignored` with `path_type` `node` and `field_name` and `property_name` both `"human_friendly_id"`.
  - A `null` on a read-only key (from `READ_ONLY_FIELDS` in `python_sdk/infrahub_sdk/schema/generated/contract.py`) is not recorded.
  - A deeper `null`, such as `start: null` inside a `parameters.ranges` item or a field inside `computed_attribute`, is not recorded.
  - `default_value: "up"` and `parameters: {regex: "^a"}` are recorded in `values_set` and not in `clears`.
  - A value on the deprecated top-level `regex`, `min_length` or `max_length` is recorded in `values_set` as `parameters.regex`, `parameters.min_length` or `parameters.max_length`.
  - `listed_elements` holds each attribute and relationship of the file, under `nodes`, `generics` and `extensions.nodes`, whatever keys it has.
  - `optional_keys` holds `(kind, attribute name, True)`, `(kind, attribute name, False)` or `(kind, attribute name, None)` for an attribute with `optional: true`, `optional: false` or no `optional` key.
  - The walk builds each `SchemaPath` directly and does not read any stored schema.
- [x] T009 Write unit tests for reading two files with `SchemaFieldClearsReader.read` in `backend/tests/unit/core/schema/test_cleared_fields.py` (same file as T008, so after it). Cases from research Decision 4 and the spec edge case on two files:
  - An earlier clear is dropped when the later file sets the same field to a value.
  - An earlier `parameters` clear is dropped when the later file sets any field inside `parameters`.
  - A later clear of a field that the earlier file sets is kept.
  - `ignored` of both files is kept.
  - `values_set` and `listed_elements` are the union of both files.
  - For `optional_keys`, the later value replaces the earlier one unless the later key is missing (`None`).
- [x] T010 [P] Write unit tests for `SchemaFieldClearer.apply` in `backend/tests/unit/core/schema/test_cleared_fields_clearer.py`. Build `before` and `candidate` `SchemaBranch` objects from existing schema fixtures where one fits, and check the returned `SchemaFieldClearResult`. Cases:
  - Each allow-listed field is set to its never-set value in `candidate`, and its path is in `cleared`.
  - `parameters.regex` cleared while the deprecated top-level `regex` is set: both are `None`, and `cleared` holds `parameters.regex` and `regex` (FR-005). Same for `min_length` and `max_length`.
  - `parameters: null` while the top-level `regex`, `min_length` and `max_length` are set: the parameters object has no values, all three top-level fields are `None`, and `cleared` holds each field inside `parameters` and each of the three top-level fields (FR-005).
  - `parameters: null` and `parameters.ranges: null` on a `NumberPool` attribute: the parameters are unchanged, `cleared` holds no path of the attribute, and `warnings` holds one FR-004 warning with the message above and `kinds` naming the attribute (FR-004).
  - A clear whose node, generic, attribute or relationship is not in `candidate` is skipped without error and is not in `cleared`.
  - `optional_keys` with `True` or `False` sets `optional` to that value. With `None`, an attribute that exists in `before` gets the `before` value, and a new attribute keeps the `candidate` value (FR-003, research Decision 6). `optional` is never in `cleared`.
  - `ignored` holding `branch` on two attributes of two kinds gives one FR-006 warning with both `{kind, field}` entries in `kinds`.
  - FR-012 (`kept_value`), with a stored regex and a stored `default_value` in `before`:
    - A listed attribute whose file leaves out `regex` gives one `kept_value` warning for `parameters.regex` naming the attribute. Two such attributes on two kinds give one warning with both entries.
    - A listed attribute whose file sets `parameters.max_length` and leaves out `regex` still gives the warning for `parameters.regex`.
    - A listed attribute whose file sets the deprecated top-level `regex` gives no warning for `parameters.regex`.
    - A listed attribute whose file leaves out `default_value` gives one warning for `default_value`; the same for `computed_attribute`, `enum`, and `common_parent` on a listed relationship.
    - No warning when the file states the key, as a value or as `null`; when the attribute is not in `listed_elements`; when the attribute is new (not in `before`); for a `NumberPool` attribute's parameters; or when the stored value is the never-set value.
- [x] T011 [P] Write unit tests in `backend/tests/unit/core/schema_change/test_applier.py` that `SchemaChangeApplier.apply` accepts an `element_property` operation with the value `None` for each allow-listed field (`parameters.regex`, `parameters.min_length`, `parameters.max_length`, the deprecated top-level `regex`, `default_value`, `computed_attribute`, `enum` on an attribute, and `common_parent` on a relationship): after the apply, the field is `None` and the processed schema has no error (research Decision 3). These tests may pass before any change, because `_set_property` already converts the value with a `TypeAdapter`; they guard the assumption that T015 depends on.

### Implementation for Phase 3

- [x] T012 Create `backend/infrahub/core/schema/cleared_fields.py` with the allow-list constant (one entry per element type, per data-model.md) and the frozen dataclass `SchemaFieldClears` with fields `clears: tuple[SchemaPath, ...]`, `ignored: tuple[SchemaPath, ...]`, `values_set: frozenset[SchemaPath]`, `listed_elements: frozenset[SchemaPath]`, `optional_keys: tuple[tuple[str, str, bool | None], ...]`, and the component `SchemaFieldClearsReader` with the entry method `read(payloads: Sequence[Mapping[str, Any]]) -> SchemaFieldClears`, which reads each file and combines the files in load order (revised on 2026-12-07; the first version put `from_payload` and `merge` on the dataclass). The walk reads `nodes`, `generics`, `extensions.nodes`, their `attributes` and `relationships`, and the keys directly inside `parameters`, and skips the keys in `READ_ONLY_FIELDS`. Make T008 and T009 pass (depends on T008, T009).
- [x] T013 Add the frozen dataclass `SchemaFieldClearResult` (`cleared: frozenset[SchemaPath]`, `warnings: list[SchemaWarning]`) and the component `SchemaFieldClearer` to `backend/infrahub/core/schema/cleared_fields.py`. `SchemaFieldClearer` takes no collaborators and exposes `apply(before: SchemaBranch, candidate: SchemaBranch, clears: SchemaFieldClears) -> SchemaFieldClearResult`, which runs the four steps of data-model.md in order: clears (with the FR-005 deprecated fields and the FR-004 NumberPool skip), then `optional`, then the grouped FR-006 warnings, then the grouped FR-012 `kept_value` warnings. `cleared` holds every path that step 1 set, as data-model.md describes. Make T010 pass (depends on T006, T010, T012).
- [x] T014 Write unit tests for the operation builder with clears (same test files as the existing builder tests, so not in parallel with T016):
  - In `backend/tests/unit/core/schema_change/test_operation_builder.py`, build the clears with `SchemaFieldClearsReader().read(payloads=[...])` on the same file as the `SchemaRoot`, and call `SchemaOperationBuilder(clearer=SchemaFieldClearer()).build(..., clears=...)`:
    - `parameters.regex: null` on an attribute with a stored regex gives one `element_property` operation on `parameters.regex` with the value `None` and the stored regex as the previous value. When the deprecated top-level `regex` is also stored, a second operation sets `regex` to `None`.
    - Each other allow-listed field gives one `element_property` operation with the value `None`.
    - `parameters: null` gives one operation for each field inside `parameters` that held a value, and one for each deprecated top-level field that held a value.
    - A clear of a field that is already never-set gives no operation.
    - An attribute stored with `optional: true` and loaded without an `optional` key gives no operation on `optional` (FR-003).
    - `SchemaOperationBuildResult.warnings` holds the clearer's FR-004, FR-006 and FR-012 warnings.
    - Without clears, the operations are the same as today (the existing tests cover this once they pass the clearer).
  - In `backend/tests/unit/core/schema_change/test_candidate.py`, `SchemaCandidateBuilder.from_schema_root(..., clears=...)` with `parameters.regex: null` returns a candidate whose attribute has no regex, does not raise `SchemaOperationsRebuildError`, and holds the clearer's warnings in `SchemaCandidate.warnings`. `from_operations` returns a candidate with empty `warnings`.
  - In the same file, loads that change nothing, so `from_schema_root` returns before it applies and compares the operations. Build `SchemaCandidateBuilder` with `RecordingSchemaChangeApplier` from `helpers.py`, as `test_a_file_that_changes_nothing_gives_an_empty_diff_and_applies_no_operation` does, and assert `applier.calls == []` in each case, so a change that sends these loads through the applier again fails the test:
    - A file whose only nulls are ignored (`human_friendly_id: null` on a node) or skipped (`parameters: null` on a NumberPool attribute) returns a candidate with no operations, and `SchemaCandidate.warnings` holds the FR-006 or the FR-004 warning.
    - A file with `null` on a field that was never set returns a candidate with no operations and no warnings.
    - An attribute stored with `optional: true` and loaded without an `optional` key, with no other change, returns a candidate with no operations (FR-003).
    - An attribute stored with a regex and loaded without the `regex` key returns a candidate with no operations, and `SchemaCandidate.warnings` holds the FR-012 `kept_value` warning.
    - Before relying on these tests, show that the never-set case fails when the builder makes an operation for every cleared path, including one the diff does not change, and state that check in the pull request.
  (depends on T013).
- [x] T015 Apply the clears in the operation builder of a schema load (research Decision 3, data-model.md *Where the clears are applied*):
  - In `backend/infrahub/core/schema_change/operation_builder.py`, give `SchemaOperationBuilder` a required constructor parameter `clearer: SchemaFieldClearer`. Give `build` a required keyword parameter `clears: SchemaFieldClears` (revised on 2026-12-07; the first version defaulted to `None`). Call `self.clearer.apply(before=branch_schema, candidate=direct_load_schema, clears=clears)` once, after `direct_load_schema.load_schema(schema=schema_root)` and before the `unprocessed` copies are taken.
  - In the element loop of `_collect_element_operations`, count a path as stated when `_states_property` returns true for a file element, as today, or when the `SchemaPath` of that kind, element and path is in the result's `cleared`. Match the kind and element by the names the file gives them, which are the names the payload walk recorded. `SchemaPath` compares every field, `schema_id` included, and the payload walk builds each path without a `schema_id`, so the path the builder checks must also leave `schema_id` empty; otherwise no clear matches, no operation is built and the load fails with `SchemaOperationsRebuildError`. The node-level loops do not change, because every allow-listed field is an attribute or relationship field.
  - Add `warnings: list[SchemaWarning]` to `SchemaOperationBuildResult`, set from the clearer's result.
  - In `backend/infrahub/core/schema_change/candidate.py`, add `warnings: list[SchemaWarning]` to `SchemaCandidate`. Give `from_schema_root` a required keyword parameter `clears: SchemaFieldClears`, pass it to `build`, and put `build_result.warnings` in the returned candidate. `from_schema_root` has two returns: one when the diff is empty and the file gives no operation, and one after the operations are applied and compared. Both build the candidate through `_validate`, so give `_validate` a keyword parameter `warnings` and pass `build_result.warnings` from both returns. `from_operations` passes an empty list.
  - In `backend/infrahub/core/schema_change/factory.py::build_schema_candidate_builder`, pass `SchemaFieldClearer()` to `SchemaOperationBuilder`.
  Make T011 and T014 pass (depends on T011, T013, T014).
  Later change ([IFC-3734](https://opsmill.atlassian.net/browse/IFC-3734)): `SchemaCandidateBuilder` now takes the clearer and runs it in `from_schema_root`; `SchemaOperationBuilder` has no constructor parameter, `build` takes the laid-over copy and the cleared paths, and `SchemaOperationBuildResult` has no `warnings`.
- [x] T016 Pass `clearer=SchemaFieldClearer()` where the existing unit tests build `SchemaOperationBuilder` directly: `backend/tests/unit/core/schema_change/conftest.py`, `test_operation_builder.py`, `test_candidate.py`, `test_applier_known_bugs.py` and `test_applier_changed_target.py` in the same directory, and `backend/tests/component/cli/test_core_schema_update.py` (the `SchemaOperationBuilder()` in the mismatch test; the builder that fails on purpose in the next test does not change). The tests and the benchmark that call `from_schema_root` through `build_schema_candidate_builder`, and the core schema update in `backend/infrahub/cli/db.py::update_core_schema`, pass an empty `SchemaFieldClears()` (revised on 2026-12-07, when `clears` became required; depends on T015).
- [x] T017 In `backend/infrahub/api/schema.py::SchemaLoadAPI.validate_write_contract`, which receives the raw dict of one schema file, keep the raw dict as a new private attribute next to `_contract_warnings`, with a matching read-only property `payload`, after `handler(data)` returns, when `data` is a dict (validation already raised otherwise). `SchemasLoadAPI.schemas` then holds one `SchemaLoadAPI`, and so one payload, per file, in file order (depends on T012). Revised on 2026-12-07; the first version read the clears in the validator.
- [x] T018 Wire the clears through the API in `backend/infrahub/api/schema.py`:
  - Give `build_candidate_from_submitted_schemas` and `build_candidate_from_schemas` a required keyword parameter `clears: SchemaFieldClears`, the clears of all the files combined in schema order. `build_candidate_from_submitted_schemas` passes them on with `resolution.schemas`, because `SubmittedSchemaIdResolver.resolve` returns one file per file received, in the same order (research Decision 4).
  - `build_candidate_from_schemas` passes the clears to `from_schema_root`.
  - In both endpoints (`load_schema` and `check_schema`), pass the `payload` of each file (the T017 property), in file order, to `SchemaFieldClearsReader().read`, pass the result, and add `candidate.warnings` to the endpoint's `warnings` list next to `submitted.id_warnings`, before the load returns early when the diff is empty, so the warnings are also returned when the load reports no changes.
  - Do not change `SchemaBranch.load_schema` or `HashableModel.update`.
  (depends on T015, T017).
- [x] T019 Write component tests for the cross-cutting load behavior in a new file `backend/tests/component/api/test_schema_load_null_clears.py`, following the client and schema fixtures of `backend/tests/component/api/test_40_schema.py`. Cases (all through `POST /api/schema/load`, read back with `GET /api/schema/<kind>`):
  - FR-002 and FR-012: load an attribute with `parameters.regex`, then load the file without the `regex` key. The regex stays, the response reports no change, and it holds one `kept_value` warning naming `parameters.regex` and the attribute. Load the same file with the `regex` key again: no `kept_value` warning.
  - FR-012: two files in one load, where the first sets `default_value` and the second lists the same attribute without it. No `kept_value` warning.
  - FR-006: load `branch: null` on an attribute. The response holds one `ignored_value` warning naming `branch`, and the schema is unchanged.
  - FR-006: load `human_friendly_id: null` on a node. The response holds one warning, and the schema is unchanged.
  - A misspelled key such as `defualt_value: null` fails with "Unknown field, it is not part of the schema", as today.
  - A `null` on a field that does not accept `null`, such as an attribute's `kind`, fails validation as today.
  - `POST /api/schema/check` with an allow-listed `null` reports the change in its diff and changes nothing (depends on T018).

**Checkpoint**: A schema load clears allow-listed fields, warns on the nulls it ignores, and warns on the stored values it keeps because a key is missing. User story work can start.

---

## Phase 4: User Story 1 - Remove an attribute parameter on a branch and merge the branch (Priority: P1) MVP

**Goal**: `parameters.regex: null` clears the regex on main and on a branch, and the proposed change, merge and rebase checks use the cleared value (FR-001, FR-004, FR-005, FR-007, FR-008).

**Independent Test**: Run quickstart.md Scenario 1 against a development instance, and run the tests of this phase.

### Tests for User Story 1

- [x] T020 [US1] Add component tests to `backend/tests/component/api/test_schema_load_null_clears.py` (same file as T019, so after it):
  - User Story 1 scenarios 1 and 5: load `parameters.regex: null` on a branch and on main. The regex is gone on each, and loading the same file again reports no changes (SC-001).
  - FR-004: `parameters: null` clears every parameter; `parameters: {}` changes nothing.
  - FR-004: `parameters: null` and `parameters: {ranges: null}` on a `NumberPool` attribute each return one `ignored_value` warning naming the attribute, the schema still holds the stored ranges, and the NumberPool node that Infrahub created for the attribute keeps its ranges (quickstart Scenario 5).
  - FR-005: `parameters.regex: null` while the top-level `regex` is set clears both; `parameters: null` clears the top-level `regex`, `min_length` and `max_length`.
  - Spec edge case: `regex: null` on the deprecated top-level field (not inside `parameters`) keeps the stored regex and returns one `ignored_value` warning naming `regex`.
  - FR-008: the response diff lists `parameters` under `changed` for the attribute.
  - The `InfrahubSchemaChange` GraphQL query of the branch returns the load's schema change with an `element_property` operation on `parameters.regex` whose value is `null` and whose previous value is the stored regex (research Decision 3, *Schema change history*). Follow `backend/tests/component/graphql/queries/test_schema_change.py` for the query.
  - FR-001: clear `parameters.regex` on a generic's attribute. Every node that inherits the attribute has no regex (quickstart Scenario 6).
  - Assumption in spec: clear `parameters.regex` on a node with `generate_profile: true` and a generated template. The profile and template schemas have no regex.
  - Two files in one load: one sets `parameters.regex`, a later one sets it to `null`. The regex is cleared. In the reverse order the regex is stored. A file with `parameters: null` followed by a file that sets `parameters.max_length` stores the later field, keeps the other stored parameters, and returns one `kept_value` warning for each of them that holds a value (FR-012).
- [x] T021 [P] [US1] Write unit tests for `ClearedValueResolver.resolve` in `backend/tests/unit/core/merge/test_cleared_value_resolver.py`, with in-memory `SchemaBranch` objects:
  - The destination equals the common ancestor and the source cleared `parameters.regex`: the candidate gets the source's `parameters`.
  - The destination changed `parameters` after the branch was created: the candidate keeps its value.
  - The source cleared `default_value`, `computed_attribute`, `enum` and `common_parent`: each is taken from the source when the destination equals the common ancestor.
  - `parameters` is compared as one value: a change to `max_length` on the destination keeps the destination's `parameters` even when the source cleared `regex`.
  - A `NumberPool` attribute's `parameters` is never changed.
  - The generated profile and template kinds of a node whose source branch cleared `parameters.regex` get the source's `parameters`, in the same way as the node kind.
  - A kind missing from any of the three schemas is skipped.
  - A field off the allow-list is never changed.
- [x] T022 [P] [US1] Write component tests for the merge and the rebase in a new file `backend/tests/component/core/merge/test_cleared_schema_values.py`, reusing the setup of `backend/tests/component/core/test_branch_merge.py` and `backend/tests/component/core/test_branch_rebase.py`:
  - Clear `parameters.regex` on a branch, create a node on the branch whose value the old regex rejects, merge. The merge succeeds and main has no regex (User Story 1, scenario 3).
  - Clear `parameters.regex` on a branch, then create a node on main whose value the old regex rejects, merge. The merge succeeds: the check of the branch's own schema changes against main's current data (`MergeSchemaAnalyzer.calculate_source_validations`) reads the cleared value.
  - Same setups, rebase the branch. The rebase succeeds.
  - Removed (decided 2026-12-02): a profile case. It passed without the resolver, because the constraint checks validate a profile's value against the node kind's regex.
  - Change an unrelated field on main after the branch was created. The merge check result and the rebase check result do not change.
  - Clear `parameters.regex` on the branch and change it on main. The diff reports a conflict on `parameters` and the merge is blocked. After the conflict is resolved, the merge succeeds when the branch data also satisfies main's value.
  - Clear `parameters.regex` on the branch and change `parameters.max_length` on main. The diff reports a conflict on `parameters`.
  - When `get_candidate_schema` is told the schemas do not differ, it does not call `SchemaManager.load_schema_from_db`. Build the analyzer with a `SchemaManager` adapter that records calls, not with a mock.
  - When the common-ancestor schema cannot be loaded, `get_candidate_schema` raises the error, and `get_candidate_schema_for_check` returns the candidate with the destination's value and logs a warning that names the source branch. Build the analyzer with a `SchemaManager` adapter whose `load_schema_from_db` raises the exception identified in T025. The proposed-change check reads the schemas from the global registry, so this case is tested on the analyzer that the check uses (T029), not through the check itself (spec FR-007).
  - With an adapter that fails only the first load of the past schema, a merge and a rebase of a branch whose schema differs from main stop with the exception (spec FR-007; decided 2026-12-02).
- [x] T023 [P] [US1] Write a functional test for the proposed-change schema integrity check in a new file `backend/tests/functional/proposed_change/test_schema_integrity_cleared_value.py`, using the setup in `backend/tests/integration/proposed_change/test_schema_integrity_relationship_constraints.py` as a reference. If the functional tier cannot run `run_proposed_change_schema_integrity_check`, put the test next to that reference file in `backend/tests/integration/proposed_change/` instead:
  - Clear `parameters.regex` on a branch, create a node that the old regex rejects, open a proposed change. The schema integrity check passes (User Story 1, scenario 2; SC-002).
  - Removed (decided 2026-12-02): a profile case, for the reason given in T022.
  - Change an unrelated field on main after the branch was created. The schema integrity check result does not change (FR-007).

### Implementation for User Story 1

- [x] T024 [US1] Create `backend/infrahub/core/merge/cleared_value_resolver.py` with the component `ClearedValueResolver`. It takes no collaborators and exposes `resolve(candidate: SchemaBranch, source: SchemaBranch, destination: SchemaBranch, common_ancestor: SchemaBranch) -> None`, which, for each kind present in all three schemas, the generated profile and template kinds included, and each allow-listed field (imported from `backend/infrahub/core/schema/cleared_fields.py`), sets the candidate's value to the source's value when the destination's value equals the common ancestor's. Compare `parameters` as one value and skip it on a `NumberPool` attribute. Make T021 pass (depends on T012, T021).
- [x] T025 [US1] Read `backend/infrahub/core/schema/manager.py::SchemaManager.load_schema_from_db` and the code it calls, and name the exceptions it raises when the schema at a past timestamp cannot be loaded (plan, "Exceptions not identified yet"). T026 catches these by name. Do not list them in a docstring, because `get_candidate_schema` catches them and does not raise them (`dev/guidelines/code-doc-style.md`).
- [x] T026 [US1] In `backend/infrahub/core/merge/schema_analyzer.py::MergeSchemaAnalyzer`, add `cleared_value_resolver: ClearedValueResolver` as a required constructor parameter. Make `get_candidate_schema` `async` and give it a keyword parameter that says whether the source and destination schemas differ. When it is true, call `get_common_ancestor_schema` and then `ClearedValueResolver.resolve` after `candidate_schema.update(schema=current_schema)`. When the common-ancestor load fails, `get_candidate_schema` raises the error, so the merge and the rebase stop (spec FR-007). The proposed-change check calls `get_candidate_schema_for_check`, which catches the T025 exceptions by name, logs a warning that names the source branch, and returns the candidate without the resolver step. Decided 2026-12-02; the first design caught the error for every caller (depends on T024, T025).
- [x] T027 [US1] Pass `ClearedValueResolver()` to `MergeSchemaAnalyzer` in `backend/infrahub/core/merge/builder.py::build_branch_merge_orchestrator`, and in `backend/infrahub/core/merge/graph_merger.py::GraphMerger._validate_constraints` await `get_candidate_schema()`. The existing `has_schema_changes()` condition for `calculate_validations` and `calculate_source_validations` stays as it is (depends on T026). Revised on 2026-12-07: `get_candidate_schema` decides itself whether to run the resolver, when the hashes of the source and destination schemas differ and `has_schema_changes()` finds a schema change on the source branch; the first version passed it the result of `has_schema_changes()`.
- [x] T028 [US1] In `backend/infrahub/core/branch/tasks.py::rebase_branch`, pass `ClearedValueResolver()` to `MergeSchemaAnalyzer` and await `get_candidate_schema()` (revised on 2026-12-07; the first version passed the branch's `schema_differs_from_default_branch` value). The candidate is also the target schema of `calculate_validations` and `calculate_source_validations`, so both read the cleared value (depends on T026).
- [x] T029 [US1] In `backend/infrahub/proposed_change/tasks.py::run_proposed_change_schema_integrity_check`, replace the inline `dest_schema.duplicate()` / `candidate_schema.update(schema=source_schema)` with a `MergeSchemaAnalyzer` built the same way as in `build_branch_merge_orchestrator`, and await `get_candidate_schema_for_check()`, which runs the resolver when the hashes of the source and destination schemas differ and `has_schema_changes()` finds a schema change on the source branch. Keep the rest of the check on the returned candidate as it is: the `schema.process.validation` conflict when processing a copy of the candidate raises, the diff, the validation, the constraints, and `_clear_schema_integrity_failure` when no constraint is left. Construct the collaborators at the top of the flow (depends on T026).
- [x] T030 [US1] Update the existing tests that build `MergeSchemaAnalyzer` to pass `cleared_value_resolver=ClearedValueResolver()` and await `get_candidate_schema`: `backend/tests/integration/schema_lifecycle/test_schema_rebase.py`, `backend/tests/component/core/test_branch_merge.py`, `backend/tests/component/core/diff/test_coordinator_lock.py`. Before editing, grep `backend/tests` for `MergeSchemaAnalyzer(` and `get_candidate_schema` again, because the list was taken before the rebase on `develop` (depends on T026).
- [x] T031 [US1] Run T020, T022 and T023 and make them pass (depends on T027, T028, T029, T030).

**Checkpoint**: User Story 1 works on its own: quickstart Scenarios 1, 5 and 6 pass.

---

## Phase 5: User Story 2 - Clear `default_value`, `computed_attribute`, `enum` or `common_parent` (Priority: P2)

**Goal**: A `null` on each of these fields clears it, and a missing `optional` key keeps the stored value (FR-001, FR-003).

**Independent Test**: For each field, load a value, load `null`, and read the schema with `GET /api/schema/<kind>` (quickstart Scenario 2).

### Tests for User Story 2

- [x] T032 [US2] Add component tests to `backend/tests/component/api/test_schema_load_null_clears.py` (same file as T020, so after it):
  - User Story 2 scenario 1 and FR-003: an attribute with `default_value: "up"` and no `optional` key; load `default_value: null` without an `optional` key, twice. The default is gone and the attribute is optional after both loads (SC-004).
  - User Story 2 scenario 2: a node created before the clear keeps `status = "up"`.
  - FR-003: an attribute without a default value stored with `optional: true`; remove the `optional` key and load. It stays optional.
  - FR-003: load the same attribute with `optional: false`. It is required.
  - User Story 2 scenario 4: `enum: null` removes the enum.
  - Spec edge case, with `config.SETTINGS.experimental_features.graphql_enums` set to `True` as in `backend/tests/component/graphql/test_graphql_query.py`: load an attribute with `enum`, then load `enum: null`. The load succeeds, and a GraphQL query of a node returns the attribute's value as a plain value, not as an enum member. Moved to a separate bug (decided 2026-12-02): with `graphql_enums` on, the GraphQL schema cannot be built from the core Number enums of `CoreObjectPermission.decision` and `CoreGlobalPermission.decision`, so this case cannot run until that bug is fixed.
  - User Story 2 scenario 5: `common_parent: null` on a relationship removes the common parent.
  - Each field: loading the same file again reports no changes (SC-001).
  - SC-005: export the `Test` namespace with `GET /api/schema/export` in the `FULL` mode, load the export on a new branch where the required attribute is stored as optional, and check that the attribute is required. Rewritten on 2026-12-03, after #11745 removed `infrahub_sdk.schema.export.schema_to_export_dict`, which the first version of this case used.
- [x] T033 [P] [US2] Add an integration Docker test for User Story 2 scenario 3 to `backend/tests/integration_docker/test_computed_attributes.py`: load an attribute with a Jinja2 `computed_attribute` and `read_only: true`, then load `computed_attribute: null` with `read_only` removed. The attribute has no computed attribute definition, and a node update no longer recomputes the value.

### Implementation for User Story 2

- [x] T034 [US2] Run T032 and T033. Fix any field whose never-set value or `optional` handling in `backend/infrahub/core/schema/cleared_fields.py::SchemaFieldClearer` does not match data-model.md, or whose clear the operation builder does not turn into an operation (depends on T032, T033). The `graphql_enums` case of T032 moved to a separate bug.

**Checkpoint**: User Stories 1 and 2 both work on their own.

---

## Phase 6: Repository sync logs the load warnings (FR-010)

**Purpose**: The schema author views the FR-004, FR-006 and FR-012 warnings in the task log of a Git repository sync. Serves both user stories.

- [x] T035 Write component tests in a new file `backend/tests/component/git/test_import_schema_warnings.py`, following `backend/tests/component/git/test_sync_repository.py` for the repository setup:
  - A repository whose schema file sets `branch: null` on an attribute. The task log of the sync holds the FR-006 warning at warning level.
  - A repository whose schema file sets a read-only field. The task log holds that warning once.
  - A repository synced once with `parameters.regex` set, then synced again after a commit that removes the `regex` key. The task log of the second sync holds the FR-012 `kept_value` warning at warning level.
- [x] T036 Decide how the sync recognizes the read-only field warnings, under the constraints of research Decision 8: `response.warnings` holds the SDK's `SchemaWarning`, the read-only field warnings share the `deprecation` type, and no module in `backend/infrahub/git/` imports from `infrahub.api`. If the sync reuses `read_only_field_warnings`, move it from `backend/infrahub/api/schema.py` to a module in `backend/infrahub/core/schema/` and update its importers.
- [x] T037 In `backend/infrahub/git/integrator.py::InfrahubRepositoryIntegrator.import_schema_files`, after `self.sdk.schema.load(...)`, log each item of `response.warnings` that is not a read-only field warning with the existing `get_run_logger()` logger at warning level, after the sync's own validation warnings and before the "loaded successfully" lines, in the format `schema load: <message> (<kind>.<field>, …)` from the contract (the quotes around the message were removed on 2026-12-03). Make T035 pass. The sync parses the response with the SDK, so T035 passes only once the submodule pointer includes T001; if T005 is still open, report this task as blocked on it (depends on T005, T035, T036).

**Checkpoint**: quickstart Scenario 4 passes.

---

## Phase 7: Polish and cross-cutting concerns

- [x] T038 [P] Update the section "Remove existing text field values" in `docs/docs/schema/migration.mdx` through the `opsmill-docs-writing-infrahub-docs` skill. It describes `null` for each allow-listed field, keeps the empty string for the text fields of a node or generic, and states:
  - `read_only` must also be removed when `computed_attribute` is cleared;
  - a field of an inherited attribute is cleared on the generic;
  - a `null` on the deprecated top-level `regex`, `min_length` or `max_length` is ignored, and the field inside `parameters` is cleared instead;
  - `NumberPool` parameters cannot be cleared;
  - a missing `optional` key keeps the stored value, and `optional: false` makes an attribute required;
  - removing a key keeps the stored value, and the load reports it with a `kept_value` warning; `null` removes the value;
  - loading `null` on a field inside `parameters` also replaces a value stored as an empty string, such as an earlier `regex: ""`;
  - `infrahubctl schema format --strip-defaults` keeps `optional: false` on attributes, and a `FULL` export keeps a required attribute required on an instance that holds the nodes, while `BRIEF` leaves `optional: false` out (FR-011); Phase 8 (T051) corrects the text written before #11745;
  - the file order of a load: `infrahubctl` sorts by full path, a repository sync follows the `schemas` list in `.infrahub.yml`, and the order inside one directory is not defined.
- [x] T039 [P] Update the internal docs, following `dev/guidelines/documentation.md`:
  - Write a note in `dev/knowledge/backend/` (new file, for example `schema-load.md`, linked from `backend/AGENTS.md` under Knowledge) on how a schema load combines a file with the stored schema: where a `null` was lost, the payload walk, the clearer, the `optional` rule, and how the merge, rebase and proposed-change checks resolve cleared values.
  - In `dev/knowledge/backend/schema-changes.md`, *How a load, a check and a mutation build their schema*, state that the operation builder runs the clearer after laying the file over the branch schema and counts the cleared paths as stated.
  - In `dev/knowledge/backend/merge-schema-checks.md`, *Limits* and the paragraph on `SchemaBranch.update`, state that for an allow-listed field the candidate takes the source branch's cleared value when the default branch did not change the field since the branch was created.
- [x] T040 [P] Add one towncrier fragment in `changelog/` with the `creating-changelog-entries` skill, stating the FR-009 changes in words a schema author notices: a `null` on an allow-listed field now clears the stored value and the next repository sync applies these clears; a load now warns when the file leaves out a key whose stored value is kept; making an attribute required now needs an explicit `optional: false`. Phase 8 (T052) updates the fragment for the FR-009 list of 2026-12-03.
- [x] T041 Run `uv run invoke format`, `uv run invoke lint`, `uv run invoke docs.lint` and `uv run invoke docs.validate`, and fix what they report.
- [X] T042 Run the unit tests and the component tests changed by this feature (with `INFRAHUB_USE_TEST_CONTAINERS=true`), including every test in `backend/tests/unit/core/schema_change/`, then walk quickstart.md Scenarios 1 to 9 against a development instance. Scenario 8 needs the Phase 8 SDK change in the submodule.
- [x] T043 Grep the diff for every claim in the changelog fragment, the docs page and the knowledge notes, and check that each matches what the code does.
- [x] T044 Measure the common-ancestor schema load that T029 adds to the proposed-change check, so the user can decide whether its condition must be narrowed (plan, Performance Goals). Time `MergeSchemaAnalyzer.get_common_ancestor_schema` on the largest schema the benchmark fixtures in `backend/tests/benchmark/` provide, with a branch created before a schema change on main, and compare it with the time of the rest of `run_proposed_change_schema_integrity_check`. Report the numbers, the schema size and the command in the final report. Do not change the condition: a narrower one, such as whether the branch itself changed the schema, is the user's decision (depends on T029).

---

## Phase 8: Empty keys in schema files (FR-013) and the schema export from #11745 (FR-011)

**Purpose**: A key with no value in a schema file counts as a missing key, so only a written `null` clears a value, and `infrahubctl schema format` keeps a `null` (spec FR-013, research Decision 10). Correct the texts that describe the SDK schema export, which #11745 moved to the server (FR-011, research Decision 6). Added on 2026-12-03.

**How to run**: T045 to T048 run in the `python_sdk` submodule on `ifc-3676-schema-null-clears`, which is rebased on `origin/infrahub-develop`, as in Phase 1. Then commit the submodule pointer on the feature branch (T049) before the backend tasks.

- [X] T045 [P] In `python_sdk/tests/unit/sdk/test_yaml.py`, add tests for `SchemaFile`, read both with `load_content` and with `load_from_disk`:
  - an attribute with `parameters:` has no `parameters` key in the payload;
  - `regex:` inside `parameters` is left out, and the other parameters stay;
  - `parameters: null`, `regex: ~`, `regex: NULL` and `description: ""` give `None`, `None`, `None` and `""`;
  - an empty key at the top level and inside a list item of `nodes` is left out;
  - a file with several documents follows the rule in every document;
  - `InfrahubFile` still reads an empty key as `None`.
- [X] T046 In `python_sdk/infrahub_sdk/yaml.py`, give `SchemaFile` a loader of its own: a subclass of `yaml.SafeLoader` whose mapping constructor leaves out each key whose value node is a plain scalar with the tag `tag:yaml.org,2002:null` and the value `''`. Use it in `SchemaFile` for both reading paths, `load_content` and `load_file_from_disk` (single and multiple documents), without changing `YamlFile` or `InfrahubFile`. Make T045 pass (depends on T045).
- [X] T047 [P] In `python_sdk/infrahub_sdk/ctl/schema_format.py`, make `format_schema_text` write each `null` it read as `null` and keep an empty value empty. Add a test to `python_sdk/tests/unit/ctl/test_schema_format.py`: a file with `parameters: null` on one attribute and `regex:` on another is formatted with both lines unchanged, with and without `--strip-defaults`. The test compares the text, because the guard reads both forms as `None`.
- [X] T048 Add a changelog fragment in `python_sdk/changelog/` for FR-013: a key with no value in a schema file is now left out when `infrahubctl` or a repository sync reads the file, so only a written `null` clears a value, and `infrahubctl schema format` writes a `null` as `null`. Run `uv run invoke format lint-code` and the SDK unit tests. Ask the user before pushing (depends on T046, T047).
- [X] T049 Commit the `python_sdk` pointer at the head of the SDK branch on the feature branch (depends on T048).
- [X] T050 In `backend/tests/component/git/test_import_schema_warnings.py`, add a case: a repository synced with `parameters.regex` set on an attribute, then synced again after a commit that leaves `parameters:` empty on that attribute. The regex stays, and the task log of the second sync holds the FR-012 `kept_value` warning for `parameters.regex` (depends on T049).
- [X] T051 [P] Update `docs/docs/schema/migration.mdx` through the `opsmill-docs-writing-infrahub-docs` skill:
  - replace the sentence that says `infrahubctl schema export` keeps `optional: false`: `infrahubctl schema format --strip-defaults` keeps it; a `FULL` export writes it and keeps a required attribute required on an instance that holds the nodes; `BRIEF` leaves it out (link to `docs/docs/schema/export.mdx`);
  - a key with no value counts as a missing key and does not clear the value; write `null` or `~` to clear it;
  - an export writes no `null`, so it does not carry a value cleared on the source to an instance that holds the nodes.
- [X] T052 [P] Update `changelog/+schema-load-null-clears.changed.md` with the `creating-changelog-entries` skill to state the five FR-009 changes of 2026-12-03. Grep the code for each claim (T043).
- [X] T053 [P] Update `dev/knowledge/backend/schema-load.md`: replace the sentence about `schema_to_export_dict` with the server export (`FULL` writes `optional: false`, `BRIEF` leaves it out), and add a paragraph on where the SDK drops empty keys and why the server cannot.
- [X] T054 Update `opsmill-implement-report.md` with Phase 8 and the 2026-12-03 merge of `develop` (depends on T045 to T053).

**Checkpoint**: quickstart Scenarios 7, 8 and 9 pass, and no text in the diff names `schema_to_export_dict` except as history in research Decision 6 and T002.

---

## Dependencies and execution order

### Phase dependencies

- **Phase 1 (SDK pull request)**: No dependencies. Runs outside the `/speckit-opsmill-implement` run. T005 waits on the SDK pull request review.
- **Phase 2 (Backend setup)**: No dependencies. Does not wait for Phase 1.
- **Phase 3 (Foundational)**: Depends on T006. Blocks both user stories.
- **Phase 4 (US1)**: Depends on Phase 3.
- **Phase 5 (US2)**: Depends on Phase 3. Independent of Phase 4, except that T032 appends to the file T020 also changes.
- **Phase 6 (Sync logging)**: Depends on Phase 3 and on T005, because the sync parses the response with the SDK.
- **Phase 7 (Polish)**: Depends on the phases it describes. The Infrahub pull request merges only after T005.
- **Phase 8 (FR-013 and the export from #11745)**: T045 to T048 in the SDK branch, then T049, then the backend test and the texts. T042 waits for T049 for Scenario 8.

### Within each phase

- Tests come before the implementation they cover and must fail first.
- `cleared_fields.py` (T012, T013) comes before the operation builder (T015), the API wiring (T017, T018) and the resolver (T024).
- The operation builder (T015) comes before the API wiring (T018), because every load that changes the schema compares the schema built from its operations with the directly loaded schema, and a clear without an operation fails the load. A clear of a stored value always changes the schema, so the comparison always runs for it.
- T026 comes before every caller change (T027 to T030).

## Parallel opportunities

- Phase 1: T001, T002 and T003 (different SDK modules).
- Phase 3: T008, T010 and T011 (different test files); T017 alongside T014 to T016.
- Phase 4: T021, T022 and T023 (different test files); T027, T028 and T029 after T026 (different modules).
- Phase 5: T033 alongside T032.
- Phase 7: T038, T039 and T040.

### Parallel example: User Story 1

```text
Task: "Unit tests for ClearedValueResolver in backend/tests/unit/core/merge/test_cleared_value_resolver.py"
Task: "Component tests for merge and rebase in backend/tests/component/core/merge/test_cleared_schema_values.py"
Task: "Functional test for the proposed-change check in backend/tests/functional/proposed_change/test_schema_integrity_cleared_value.py"
```

## Implementation strategy

### First delivery: User Story 1

1. Phase 1 up to the open SDK pull request, then Phases 2 and 3.
2. Phase 4. Stop and validate with quickstart Scenarios 1, 5 and 6.

### Incremental delivery

1. SDK pull request opened, then backend setup and Foundational: a load clears allow-listed fields, stores an operation for each clear, warns on the nulls it ignores, and warns on the stored values it keeps because a key is missing.
2. User Story 1: merge, rebase and proposed-change checks use the cleared value.
3. User Story 2: the other fields and `optional`.
4. Submodule pointer moved after the SDK pull request merges, then the repository sync logging, the docs, the knowledge notes and the changelog fragment.
