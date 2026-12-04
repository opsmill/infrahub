# Research: Clear a schema value by loading an explicit null

All findings were checked against the code on branch `schema-null-clears-ifc-3337` between 2026-11-16 and 2026-11-18. Decisions 2, 3, 4 and 7 were checked again on 2026-11-25, after the branch was rebased on `develop` with [PR #11640](https://github.com/opsmill/infrahub/pull/11640) (a load builds its candidate schema from stored operations), [PR #11570](https://github.com/opsmill/infrahub/pull/11570) (merge and rebase check the branch's own schema changes against the default branch's current data) and [PR #11571](https://github.com/opsmill/infrahub/pull/11571) (the Schema Integrity check clears an earlier failure). Decision 3 was checked again on 2026-11-30, after the rebase that brought [PR #11728](https://github.com/opsmill/infrahub/pull/11728) (a load that changes nothing returns early). Decision 9 was added on 2026-11-30.

## Where a `null` is lost today

Three places drop a `null` before it can reach the stored schema:

- `backend/infrahub/api/schema.py::SchemaLoadAPI.build_internal_schema` builds the internal `SchemaRoot` from `self.model_dump(exclude_none=True)`. After this step a `null` and a missing key are the same.
- `backend/infrahub/core/models.py::HashableModel.update` skips every field where the incoming value is `None` (`if attr_other is None or attr_local == attr_other: continue`). `SchemaBranch.load_schema` uses this method to combine the stored schema with the file. The branch merge and the proposed-change check use the same method (Decision 7).
- `python_sdk/infrahub_sdk/utils.py::deep_merge_dict`, which `SchemaRoot.merge` uses to combine several files in one load, keeps the earlier value when the later file has `None`.

The SDK and `infrahubctl` send the YAML content unchanged, so an explicit `null` reaches `POST /api/schema/load` (`python_sdk/infrahub_sdk/schema/__init__.py::InfrahubSchema.load` posts the dicts without a `model_dump`; `yaml.safe_load` keeps `key: null` as `{"key": None}`).

## Decision 1: Record the explicit nulls from the raw request payload

- **Decision**: In `SchemaLoadAPI.validate_write_contract`, which already receives the raw payload dict, walk the payload once and record:
  - each attribute or relationship field set to `null`, with its location (kind, attribute or relationship name, field path such as `parameters.regex`), split into allow-listed fields and other fields (FR-006);
  - each node or generic field set to `null`, as a field off the allow-list (FR-006);
  - the `optional` key of each attribute, or that the key is missing (FR-003, Decision 6);
  - each allow-listed field that the file sets to a value, where a value on the deprecated top-level `regex`, `min_length` or `max_length` counts as the matching field inside `parameters`, and each attribute and relationship that the file lists (FR-012, Decision 9).

  The walk reads only the keys of nodes, generics, attributes and relationships, and the keys directly inside `parameters`. It skips the read-only keys (`READ_ONLY_FIELDS` in `python_sdk/infrahub_sdk/schema/generated/contract.py`), which already get the read-only field warning. A `null` deeper than that, such as `start: null` in a NumberPool range or a field inside `computed_attribute`, is not recorded and keeps today's behavior. The walk runs after the write contract validation succeeds, so a payload that fails validation today still fails with the same error.
- **Rationale**: The raw dict is the only place where a `null` and a missing key are still different. The wrap validator already walks the raw payload for the read-only field warnings, so the new walk follows an existing pattern.
- **Alternatives considered**:
  - Read `model_fields_set` on the parsed write models. This works for nulls, but the computed attribute and parameters fields are unions of several models, and the walk would have to know each variant. The raw dict has one shape.
  - Change `exclude_none=True` to `exclude_unset=True`. The `None` values then reach `SchemaRoot`, but the field validators turn `parameters: None` into an empty parameters object, so `parameters: null` and `parameters: {}` become the same value (spec edge case), and `HashableModel.update` still skips them.

## Decision 2: Carry the clears next to `SchemaRoot`, not inside it

- **Decision**: Hold what the walk records for each file in a new value object (`SchemaFieldClears`, see [data-model.md](data-model.md)) that travels next to that file's `SchemaRoot` from the API through `api/schema.py::build_candidate_from_submitted_schemas` and `build_candidate_from_schemas` to `SchemaCandidateBuilder.from_schema_root` and `SchemaOperationBuilder.build` (Decision 3).
- **Rationale**:
  - `SchemaRoot.merge` and `SchemaRoot.duplicate` rebuild the object from `model_dump(exclude_unset=True)`, so a private attribute on `SchemaRoot` would be lost.
  - A public field on `SchemaRoot` or on the attribute and relationship models would change the schema contract and the hash.
  - `HashableModel.update` is shared with the branch merge, where `None` must keep meaning "not set". Changing its rule would change every merge.
- **Alternatives considered**: A sentinel value (for example a `CLEARED` object) in the model fields. Rejected because the Pydantic field types would have to accept it, and it would leak into the hash and the diff if any step forgot to replace it.

## Decision 3: Apply the clears in the operation builder, after `SchemaBranch.load_schema` and before `process`

How a load builds its candidate schema since PR #11640 (`dev/knowledge/backend/schema-changes.md`, *How a load, a check and a mutation build their schema*):

- `POST /api/schema/load` and `POST /api/schema/check` call `api/schema.py::build_candidate_from_submitted_schemas`, which resolves the IDs of the files and calls `build_candidate_from_schemas`. That function merges the files (`_merge_candidate_schemas`) and calls `core/schema_change/candidate.py::SchemaCandidateBuilder.from_schema_root`.
- `core/schema_change/operation_builder.py::SchemaOperationBuilder.build` lays the merged file over a copy of the branch schema with `load_schema`, keeps an unprocessed copy of each kind the file states, runs `process`, diffs the result (the direct-load schema) against the branch schema, and keeps as an operation each changed path that the file states. The value of each operation is read from the unprocessed copy.
- `SchemaChangeApplier` applies the operations to the branch schema, and `SchemaCandidateComparer` compares the result with the direct-load schema, kind by kind. When a kind differs, the load fails with `SchemaOperationsRebuildError` (HTTP 422). The candidate schema of the load is the applied schema, not the direct-load schema.
- When the diff is empty and the file gives no operation, `from_schema_root` returns early: it skips the applier and the comparer and returns the direct-load schema as the candidate, because applying no operation would rebuild the branch schema, which the direct-load schema then equals. Both returns build the candidate through `SchemaCandidateBuilder._validate`.
- `SchemaOperationBuilder._states_property` counts a path as stated only when the file's value at that path is not `None`, or, for a path inside a nested model, when another field of that model is not `None`. A cleared field is `None` in the parsed file, and a cleared `parameters` is a parameters object with no values (Decision 1, alternatives).

Consequence: when the clears are applied to the direct-load schema but the builder does not count them as stated, no operation sets the field, the applied schema keeps the old value, the comparer finds a difference, and every load with an allow-listed `null` fails with `SchemaOperationsRebuildError`.

- **Decision**: `SchemaOperationBuilder` takes a new component (`SchemaFieldClearer`) as a constructor parameter, which `core/schema_change/factory.py::build_schema_candidate_builder` passes. `SchemaOperationBuilder.build` takes the combined clears (Decision 4) and calls the clearer once, after `direct_load_schema.load_schema(schema=schema_root)` and before it keeps the unprocessed copy of each kind, so the unprocessed copies and the operation values hold the cleared values. It passes the branch schema as it was before the load (`branch_schema`), the direct-load schema and the clears. The clearer:
  1. sets each cleared field to the value that a never-set field holds, skipping a `parameters` clear on a `NumberPool` attribute and a path whose element is not in the direct-load schema;
  2. sets the `optional` value of each attribute (Decision 6);
  3. builds the FR-004 and FR-006 warnings, and the FR-012 warnings for stored values that a listed element keeps because no file states the key (Decision 9);
  4. returns the warnings and the set of paths it cleared, including each field inside a cleared `parameters` and each deprecated top-level field it set to `None` (FR-005).

  The builder counts a path as stated when the file states it, as today, or when it is in the set of cleared paths. The applier then sets the field to `None` through `SchemaChangeApplier._set_property`, which converts the value to the type of the field with a Pydantic `TypeAdapter`; every allow-listed field accepts `None`, and a test confirms it for each field.

  The warnings travel back in `SchemaOperationBuildResult` and in a new `warnings` field of `SchemaCandidate`, which `from_operations` leaves empty. `from_schema_root` passes them on both of its returns, because a file whose only nulls are ignored (FR-006) or skipped (FR-004), or whose only effect is a kept value (FR-012), changes nothing and takes the early return. The load and check endpoints add `candidate.warnings` to the `warnings` list they already build. `SchemaBranch.load_schema` does not change.

  `build` and `from_schema_root` take the clears as a keyword parameter that defaults to no clears, so their other callers (the dropdown and enum mutation goes through `from_operations`; the core schema update in `cli/db.py::update_core_schema`, the tests and the benchmark call `from_schema_root` directly) do not change. `build_candidate_from_schemas` and `build_candidate_from_submitted_schemas` take them as a required parameter, because only the two endpoints call them.
- **Rationale**:
  - Applying the clears after `load_schema` means `HashableModel.update` does not change, and the rest of the processing (`process_pre_validation`, validation, profile and template generation) sees a schema where the value is gone, exactly as if the file had never set it.
  - A step inside the `load_schema` loop would not work: `extensions.nodes` are loaded in a second loop, and `update` has already overwritten `optional` with `False`, so the stored value is gone.
  - `load_schema` has other callers (`core/initialization.py`, graph migrations, `cli/db.py`, `cli/dev.py`, `cli/recover.py`, `SchemaManager`) that never carry clears.
  - Returning the cleared paths from the clearer keeps one owner for the rule of which paths a clear changes (the `parameters` leaves and the FR-005 deprecated fields), instead of repeating it in the builder.
- **Schema change history**: a load that clears a field stores an operation whose value is the JSON `null` and whose previous value is the stored value, and the `InfrahubSchemaChange` query returns it. The stored operation keeps `null` apart from a field that is not set (`schema-changes.md`, *The records and their edges*).
- **FR-003 and the operations**: today a missing `optional` key arrives as `False`, the file states it, and the builder makes an operation that sets `optional` to `false`. When the clearer restores the stored `true`, the diff has no change on `optional`, so no operation is built. When that is the only effect of the file, the diff is empty and `from_schema_root` takes its early return.
- **Never-set values** (FR-001):
  - `parameters: null`: `get_attribute_parameters_class_for_kind(kind)()`, the object that `AttributeSchema.set_parameters_type` creates for a missing value.
  - A field inside `parameters`, `default_value`, `computed_attribute`, `enum` and `common_parent`: `None`.
- **Deprecated top-level fields** (FR-005): `SchemaBranch._reconcile_legacy_attr_params` copies `regex`, `min_length` or `max_length` back into `parameters` when the parameter is `None`. The clearer therefore also sets the matching top-level field to `None`, and `parameters: null` sets all three to `None`.
- **NumberPool** (FR-004): the walk records a `null` on `parameters` or directly inside it as a clear on every attribute. The clearer reads the kind of the attribute in the candidate schema. On a `NumberPool` attribute it skips the clear and adds the FR-004 warning, which is separate from the grouped FR-006 warning.
- **Element missing from the candidate**: the walk does not read any stored schema, so it records every `null` it finds. The clearer skips a path whose node, generic, attribute or relationship is not in the direct-load schema.
- **Attributes inherited from a generic**: `NodeInheritanceHandler.inherit_from_interface` skips an attribute that the node defines itself, and calls `AttributeSchema.update_from_generic` for each attribute the node inherits. That method copies every field from the generic's attribute, `None` included. A clear on a generic's attribute therefore reaches the nodes without extra code, and a clear on a node's inherited attribute is replaced by the generic's value on the same load. A test confirms the first case.

## Decision 4: Combine the clears of several files in one load

- **Decision**: `build_candidate_from_schemas` receives one `SchemaFieldClears` for each file, in the same order as the schemas, and combines them where it combines the schemas (`_merge_candidate_schemas`). `core/schema/submitted_ids/resolver.py::SubmittedSchemaIdResolver.resolve` runs before it and returns one file for each file it received, in the same order (a copy of each when a file holds an ID), so the clears can be matched to the files by position. When the resolver skips an element, the clearer skips that element's clears, because the element is not in the direct-load schema.
  - A clear from a file is kept unless a later file sets the same field to a value. Whether a later file sets a field is read from the keys its payload walk recorded, not from the parsed `SchemaRoot`, because a parsed attribute without a `parameters` key already holds a default parameters object (`AttributeSchema.set_parameters_type`).
  - A clear of `parameters` is dropped when a later file sets any field inside `parameters`. The later file's fields are stored and the other parameters keep their stored values (spec edge case).
  - A clear from a later file removes a value that an earlier file sets, because the clears are applied after all values are loaded.
  - The nulls off the allow-list of all files are reported together.
- **Two values in two files**: `SchemaRoot.merge` uses `deep_merge_dict`, which concatenates the `nodes` and `generics` lists (`python_sdk/infrahub_sdk/utils.py::deep_merge_dict`). Both files' entries for a node are kept, and `load_schema` applies them in order, so the later file's value is stored. `deep_merge_dict` raises `ValueError("Conflict at ...")` only for a top-level value such as `version`. This does not change.
- **File order**: `infrahubctl` sorts the files by full path (`python_sdk/infrahub_sdk/ctl/utils.py::load_yamlfile_from_disk_and_exit`). A Git repository sync loads them in the order of the `schemas` list in `.infrahub.yml`, and does not sort the files inside one directory: `backend/infrahub/git/base.py::find_files` returns them in the order `Path.glob` produces. The order inside a directory therefore stays undefined for a sync, and the docs state it.

## Decision 5: Two new warning types

- **Decision**: Add two values to `SchemaWarningType`, in the backend (`backend/infrahub/core/schema/__init__.py::SchemaWarningType`) and in the SDK (`python_sdk/infrahub_sdk/schema/__init__.py::SchemaWarningType`):
  - `ignored_value`, for a submitted `null` that the load ignores (FR-004, FR-006);
  - `kept_value`, for a stored value that the load keeps because the file leaves out its key (FR-012, Decision 9).

  The FR-006 and FR-012 warnings are grouped by field, one warning per field with every kind and element in `kinds`, in the same way as `api/schema.py::read_only_field_warnings`.
- **Rationale**: An ignored value means the file does not do what it says, and a kept value means the file no longer describes the stored schema; `deprecation` describes neither. Two types let a client tell the two apart. The SDK parses each warning into `infrahub_sdk.schema.SchemaWarning`, whose `type` is a strict enum, so an SDK released before this change fails to parse a load response that contains either new type. This is accepted: users are expected to update the SDK and `infrahubctl` to the release that matches this change. The failure happens when a file sets a field off the allow-list to `null`, or when a file leaves out a key whose value is stored. The second case is more common, because removing a key is how a schema author tries to remove a value today; the load changes nothing in that case, and the response the old client cannot parse is the only thing it misses. Grouping keeps the response proportional to the number of distinct fields when the payload is a schema read back with `GET /api/schema`, which holds many `null` values. A schema written by `infrahubctl schema export` holds no `null` values (`python_sdk/infrahub_sdk/schema/export.py::schema_to_export_dict` uses `exclude_none=True`).
- **Generated files**: the backend enum change updates `schema/openapi.json` and `frontend/app/src/shared/api/rest/types.generated.ts` (`SchemaWarningType`), regenerated with `uv run invoke schema.generate-jsonschema` and `pnpm codegen`.
- **Alternatives considered**: `SchemaWarningType.DEPRECATION`. Rejected because the warnings do not describe a deprecation.

## Decision 6: `optional` keeps its stored value when the key is missing (FR-003)

- **Finding**: the write model declares `optional: bool = False` (`python_sdk/infrahub_sdk/schema/generated/write.py`, `AttributeSchemaBaseWrite.optional`), so a missing key arrives as `False`, and `HashableModel.update` overwrites a stored `True` because the value is a `bool`. `SchemaBranch.process_default_values` then sets `optional: True` again on every attribute with a default value.
- **Decision**: The payload walk (Decision 1) records the `optional` key of each attribute, or that it is missing. When several files set the same attribute, the last file that has the key decides. After `load_schema`, the clearer sets `optional` to that value. When no file has the key, it sets the value from the branch schema before the load, for an attribute that already existed there. A new attribute without the key keeps today's behavior.
- **Effect on the SDK tools that write schema files** (FR-011): two SDK tools leave out `optional: false` on attributes because it was the value of a missing key.
  - `python_sdk/infrahub_sdk/schema/export.py::schema_to_export_dict` skips every attribute value listed in `_ATTR_EXPORT_DEFAULTS`, which includes `"optional": False`. After this change an exported file loaded on an instance where the attribute is optional leaves it optional. The decision is to remove `optional` from `_ATTR_EXPORT_DEFAULTS`.
  - `python_sdk/infrahub_sdk/ctl/schema_format.py::ATTRIBUTE_DEFAULTS` lists `"optional": False`, so `infrahubctl schema format --strip-defaults` removes the line. The module states that the option removes only keys whose value equals the default, which is no longer true for this key. The decision is to remove `optional` from `ATTRIBUTE_DEFAULTS`.
  - Both changes produce files that every Infrahub release loads with the same result as today, because an explicit `optional: false` already means `false`.
  - Relationships are not affected: FR-003 applies only to attributes, and both modules keep the relationship default `optional: True`.

## Decision 7: Merge, rebase and proposed-change checks use the cleared value (FR-007)

Findings:

- `backend/infrahub/core/merge/schema_analyzer.py::MergeSchemaAnalyzer.get_candidate_schema` builds the candidate with `destination.duplicate().update(source)`. Because `HashableModel.update` skips `None`, the candidate keeps the destination's regex. The merge constraint check (`backend/infrahub/core/merge/graph_merger.py::GraphMerger._validate_constraints`) and the rebase (`backend/infrahub/core/branch/tasks.py::rebase_branch`) both use this candidate. The regex checker in `backend/infrahub/core/validators/attribute/regex.py` then validates the branch data against the destination's regex.
- Since PR #11570, the merge and the rebase also check the constraints of the source branch's own schema changes against the default branch's current data (`MergeSchemaAnalyzer.calculate_source_validations`, `dev/knowledge/backend/merge-schema-checks.md`). These constraints also run against the same candidate. A regex cleared on the source branch is a schema change of the source branch, so without the resolver this check reads the default branch's current data, nodes created there after branching included, against the destination's regex. `merge-schema-checks.md` already lists, as a limit, that `SchemaBranch.update` keeps the default branch's value where the source branch leaves a field unset.
- `backend/infrahub/proposed_change/tasks.py::run_proposed_change_schema_integrity_check` repeats the same logic inline and uses a two-way diff. It does not load the common-ancestor schema. It runs when the branch has data changes. Since PR #11571 it also replaces an earlier Schema Integrity failure with a passing result when it has no constraint left to check (`_clear_schema_integrity_failure`), and it records a `schema.process.validation` conflict when processing a copy of the candidate raises.
- `MergeSchemaAnalyzer.get_common_ancestor_schema` loads the destination schema at `source_branch.branched_from` with `SchemaManager.load_schema_from_db`. The merge calls it only when `MergeSchemaAnalyzer.has_schema_changes` is true, through `calculate_validations` and `calculate_source_validations`. The rebase calls it only when `schema_differs_from_default_branch` is true on the branch, through the same two methods.
- After the graph merge, `backend/infrahub/core/merge/orchestrator.py::BranchMergeOrchestrator.merge` reloads the destination schema from the database. `SchemaAttribute.parameters` is one `JSON` attribute in the graph, so the merge writes the branch's whole `parameters` value. Main therefore loses the regex once the merge runs (User Story 1, scenario 3).
- `backend/infrahub/core/diff/conflicts_enricher.py::ConflictsEnricher` reports a conflict when both branches change the same attribute of a schema node, `parameters` included, and `GraphMerger._validate_no_unresolved_conflicts` blocks the merge until it is resolved.

Decision:

- Add a step after `candidate.update(source)`, in a new component `ClearedValueResolver`. For each allow-listed field (the same list as Decision 3) on each kind present in the source, destination and common-ancestor schemas, including the generated profile and template kinds, when the destination's value equals the common-ancestor value, the resolver sets the candidate's value to the source's value. Where the source branch did not set a `None`, the candidate already holds that value, so the step changes nothing. `parameters` is compared as one field, because the graph stores it as one JSON attribute and the branch diff reports conflicts on it as one attribute. On a `NumberPool` attribute the resolver skips `parameters`, as the clearer does (FR-001).
- **Profile and template kinds**: `get_candidate_schema` does not process the candidate after `update`, so the profile and template kinds in it are not generated again from the nodes. They copy `parameters` and the other allow-listed fields from the node (*Fields that templates and profiles copy from a node*), so after `update` they hold the destination's regex in the same way as the node kind. The three-way diff covers every kind, so without the resolver the merge-view constraints would check profile and template data against the destination's regex. This was found by reading the code; a merge test with a profile confirms it. The proposed-change check has the same gap: it processes a copy of the candidate only to detect a processing error, discards that copy, and runs the diff, the validation and the constraints on the unprocessed candidate (`run_proposed_change_schema_integrity_check`). Once it uses `get_candidate_schema` (below), the resolver covers it too.
- For every other field the candidate already holds the source's value or a value that both branches changed, so the result does not change (FR-007, "every other field").
- `MergeSchemaAnalyzer.get_candidate_schema` becomes `async` and takes a flag that says whether to run the resolver. Each caller passes a condition that it already checks or that needs no query, so deciding whether to load the common-ancestor schema adds no query. The proposed-change check loads that schema when the condition holds, which it does not do today:
  - the merge (`GraphMerger._validate_constraints`): `has_schema_changes`, which it already calls;
  - the rebase (`rebase_branch`): `schema_differs_from_default_branch`;
  - the proposed-change check: whether the source and destination schemas it already holds have different hashes (`SchemaBranch.get_hash`).

  In `GraphMerger._validate_constraints`, the call to `has_schema_changes` moves before the call to `get_candidate_schema`, so that its result can be passed.
- `ClearedValueResolver` takes no collaborators. `MergeSchemaAnalyzer` takes it as a required constructor parameter (`dev/guidelines/backend/component-design.md`). Every place that builds a `MergeSchemaAnalyzer` passes it: `build_branch_merge_orchestrator`, `rebase_branch`, the proposed-change check, and the existing tests that build one.
- `run_proposed_change_schema_integrity_check` builds a `MergeSchemaAnalyzer` the same way `backend/infrahub/core/merge/builder.py::build_branch_merge_orchestrator` does and uses `get_candidate_schema` instead of its inline copy, so the merge, the rebase and the proposed change share one rule. The processing error handling and the clearing of an earlier failure (PR #11571) stay as they are.
- When the common-ancestor schema cannot be loaded, `get_candidate_schema` logs a warning that names the source branch and returns the candidate without the resolver step. For the proposed-change check this is today's result. The merge and the rebase then stop in `MergeSchemaAnalyzer.calculate_validations`, which loads the same schema under the same condition, as they do today. The exceptions to catch are the ones `SchemaManager.load_schema_from_db` raises; they must be identified during implementation and caught by name (`dev/guidelines/backend/exceptions.md`).

When both branches change the field, the pre-merge check uses the destination's value whichever branch the conflict resolution selects, because `get_candidate_schema` does not read conflict selections. This is today's behavior for every schema field, and the spec keeps it out of scope. The FR-007 conflict test therefore uses branch data that also satisfies the destination's value.

Stored schema changes do not change this decision. `schema-changes.md` states that a merge and a rebase neither read nor copy the stored schema changes, and apply their migrations with `application_id=None`. The description of PR #11640 names the replay of stored schema changes by merge and rebase as a later project ("project F2"). When the merge and the rebase replay the source branch's stored operations, a stored `null` carries a clear to the destination by itself, and `ClearedValueResolver` can then be removed. When that project lands is not known.

## Decision 8: Git repository sync logs the load warnings (FR-010)

- `backend/infrahub/git/integrator.py::InfrahubRepositoryIntegrator.import_schema_files` logs its own validation warnings with `log = get_run_logger()` and `log.warning(...)`, which reach the Prefect task log. After `self.sdk.schema.load(...)` it reads only `response.errors`.
- **Decision**: After the load, log each item of `response.warnings` with the same logger at warning level, except the read-only field warnings, which the sync's own validation (`validate_write_schema`) already logged. The SDK already returns the warnings (`InfrahubSchema._validate_load_schema_response` fills `SchemaLoadResponse.warnings`), so no SDK change is needed to return them. The SDK change for the two new warning types is in Decision 5.
- **Constraints on how the sync recognizes the read-only field warnings**, which the implementation must respect:
  - `response.warnings` holds the SDK's `infrahub_sdk.schema.SchemaWarning`, not the backend's `SchemaWarning`, so the two cannot be compared as objects.
  - The server builds the read-only field warnings with `api/schema.py::read_only_field_warnings`, as type `deprecation`, which other warnings also use. The read-only field name appears only in the message text.
  - No module in `backend/infrahub/git/` or `backend/infrahub/core/` imports from `infrahub.api`. If the sync reuses `read_only_field_warnings`, the function moves out of `api/schema.py`, for example to `core/schema/`.
- `infrahubctl schema load` already prints the response warnings (`python_sdk/infrahub_sdk/ctl/schema.py::_display_schema_warnings`), also after it reports that the schema was already up to date.

## Decision 9: Warn when a missing key keeps a stored value (FR-012)

- **Finding**: IFC-3337 reports that removing a key, the more natural way to remove a value, gives the schema author "no signal that the file and the loaded schema now differ": `infrahubctl` reports that the schema was already up to date. This feature keeps the stored value for a missing key (FR-002), so the signal has to come from the response.
- **Decision**: The clearer adds a `kept_value` warning for each allow-listed field path that a listed attribute or relationship keeps because no file of the load states its key (data-model.md, `SchemaFieldClearer`, step 4). It reads `before` and the walk's `values_set` and `listed_elements`, which it already receives.
- **Why it rarely fires without reason**:
  - An element that no file lists gets no warning, so a file that adds one attribute to an existing node does not report the node's other attributes. This keeps the incremental format of the schema files (`docs/docs/schema/migration.mdx`).
  - An attribute inherited from a generic is not listed by the node's file.
  - Two files that split one attribute are covered by the union of `values_set`.
  - None of the allow-listed fields gets a value during processing: `default_value`, `computed_attribute`, `enum`, `common_parent` and every field of `TextAttributeParameters`, `NumberAttributeParameters` and `ListAttributeParameters` default to `None` (`backend/infrahub/core/schema/generated/attribute_schema.py`, `generated/relationship_schema.py`, `attribute_parameters.py`). The exception is the deprecated top-level `regex`, `min_length` and `max_length`, which `_reconcile_legacy_attr_params` copies into `parameters`; the walk therefore records a value on them as the matching field inside `parameters`. A stored value therefore comes from a file, a merge or a mutation.
  - It still fires for a file that lists an existing attribute only to change another field while a value is stored. The warning is true in that case: the file does not describe the stored value.
- **Alternatives considered**:
  - An information message instead of a warning. Rejected for this feature, because the response has no field for it, and the field is deferred (spec Out of Scope); see the 2026-11-30 clarification.
  - A hint printed by `infrahubctl` next to "already up to date". Rejected, because a Git repository sync would not show it, and it cannot name the fields.
  - Documentation only. Rejected, because it leaves the reported missing signal in place.

## Fields that templates and profiles copy from a node

`SchemaBranch.generate_object_template_from_node` copies every attribute field except `id`, `unique`, `optional`, `read_only` and `order_weight`, so `parameters`, `default_value`, `enum` and `computed_attribute` are copied, and a clear on a node reaches its template. Profiles (`SchemaBranch.generate_profile_from_node`) also exclude `default_value` and `inherited`.

## Constraint checks when a value is cleared

A schema change to some allow-listed fields runs a check of the existing data (`backend/infrahub/core/validators/__init__.py::CONSTRAINT_VALIDATOR_MAP`). Each was read for the case where the new value is `None`: `AttributeRegexChecker`, `AttributeLengthChecker`, `AttributeNumberChecker`, `AttributeEnumChecker` and `RelationshipPeerParentChecker` (for `common_parent`) return no violation. Clearing these fields only removes a rule.

## User documentation

`docs/docs/schema/migration.mdx`, section "Remove existing text field values", tells the schema author to load an empty string. This section becomes the place that describes `null` for every allow-listed field and keeps the empty string for the text fields of a node or generic. It states that `read_only` must also be removed when `computed_attribute` is cleared, that a field of an inherited attribute is cleared on the generic, the file order of a load (Decision 4), that removing a key keeps the stored value and adds a `kept_value` warning (Decision 9), and that loading `null` on a field inside `parameters` replaces a value stored as an empty string, such as an earlier `regex: ""`. Every edit to `docs/docs/` goes through the `opsmill-docs-writing-infrahub-docs` skill.
