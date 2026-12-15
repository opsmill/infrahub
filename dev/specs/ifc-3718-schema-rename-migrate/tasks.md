---

description: "Task list for renaming schema elements by previous name with a migrate block"
---

# Tasks: Rename schema elements by previous name with a `migrate` block

**Input**: Design documents from `dev/specs/ifc-3718-schema-rename-migrate/`: [spec.md](spec.md),
[plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md),
[contracts/schema-load.md](contracts/schema-load.md), [quickstart.md](quickstart.md).

**Tests**: Unit tests and `backend/tests/integration/schema_lifecycle/` tests only. No E2E, UI,
component or functional tests: this deviation from constitution principle IV is approved in the
spec (Constitution Alignment IV).

**Organization**: Phases follow "Implementation order" in plan.md. Each `###` phase is one chunk
for `/speckit-opsmill-implement`, run by a subagent that has not read the other phases. The
`[US1]`, `[US2]` and `[US3]` labels map tasks to the user stories of the spec; phases that every
story needs carry no label.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel with the other `[P]` tasks of the same phase (different files, no
  dependency on an unfinished task).
- **[Story]**: the user story the task serves (US1, US2, US3).
- Sites inside a file are named as `path::Symbol`, never by line number.

## Rules for every phase

- Work on branch `ifc-3738-schema-rename-migrate` ([IFC-3738](https://opsmill.atlassian.net/browse/IFC-3738)), started from the spec branch `feat-schema-rename-by-name-ifc-3718`; its pull request targets the spec branch. The SDK work in `python_sdk` uses branch `ihs-326-schema-migrate` ([IHS-326](https://opsmill.atlassian.net/browse/IHS-326)), started from `origin/infrahub-develop`. Do not push anything.
- Never stage the `python_sdk` submodule pointer in this repository. Phase 2 commits inside the
  submodule only; the pointer is bumped in the manual phase after the SDK pull request merges. Use
  `git add <paths>` with explicit paths, never `git add -A` or `git add .`.
- From Phase 3 on, the backend uses the local state of `python_sdk` that Phase 2 committed.
- Every test the phase adds must pass locally inside the phase. Unit tests run with
  `uv run pytest <path>`. Tests in `backend/tests/integration/schema_lifecycle/` start Neo4j and
  the other services through testcontainers, so **Docker is required** for them.
- Read before coding: `dev/knowledge/backend/schema-load.md`, `dev/knowledge/backend/schema-changes.md`,
  `dev/knowledge/backend/schema-change-candidates.md`, `dev/knowledge/backend/schema-change-merge.md`
  and `dev/knowledge/backend/schema-definitions.md`, and the guidelines that `AGENTS.md` lists for
  backend Python, tests and docstrings.
- Error and message texts are the ones in [contracts/schema-load.md](contracts/schema-load.md).

---

### Phase 1: Entry models and the `migrate` property definitions

**Purpose**: Define the two entry models and the stored `migrate` property on nodes, generics,
attributes and relationships (research Decision 2, FR-001, FR-012). This phase does **not** run
`uv run invoke backend.generate`: the generator only writes the SDK entry models after Phase 2, so
running it here would write SDK models that reference classes that do not exist yet.

- [X] T001 Create `backend/infrahub/core/schema/migrate_entry.py` with two frozen Pydantic models that are **not** `HashableModel` (research Decision 2): `KindMigrateEntry` with `name: str | None` and `namespace: str | None`, and `ElementMigrateEntry` with `name: str`. Each defines `__lt__` on `(namespace or "", name or "")` (for `ElementMigrateEntry`, on `name`) so that `HashableModel._get_signature_field` can sort a list of entries. Add field descriptions; the "at least one field" and "not a restricted namespace" rules are file checks (Phase 6), not model validators.
- [X] T002 In `backend/infrahub/core/schema/definitions/internal.py`, add a `migrate` attribute to `node_schema` and `generic_schema` defined as the `choices` attribute is: `kind="List"`, `internal_kind=KindMigrateEntry` (not `list[KindMigrateEntry]`, which `SchemaAttribute._external_internal_kind` would return as plain text before reading `fixed_types`; research Decision 3), `ordered=False`, `optional=True`, default `None`, `update: UpdateSupport.ALLOWED`, `visibility: Visibility.WRITE` and `keep_in_export: True` (data-model.md table: "`list[KindMigrateEntry] | None` | `None` | `allowed` | `write` | `True`"). `UpdateSupport.ALLOWED` gives no migration and no constraint check (FR-023).
- [X] T003 In the same file, add `migrate` to `attribute_schema` and `relationship_schema` with `internal_kind` `ElementMigrateEntry` and the same settings (data-model.md: "`list[ElementMigrateEntry] | None` | `None` | `allowed` | `write` | `True`"). Extend `internal.py::SchemaAttribute._external_internal_kind` `fixed_types` with `KindMigrateEntry: "list[KindMigrateEntry__VARIANT__]"` and `ElementMigrateEntry: "list[ElementMigrateEntry__VARIANT__]"` (research Decision 3), so the SDK models use the generated entry write and read models.
- [X] T004 [P] Add the `KindMigrateEntry` and `ElementMigrateEntry` imports that the generated backend schema files need to `backend/templates/nodeschema_imports.j2`, `backend/templates/genericschema_imports.j2`, `backend/templates/attributeschema_imports.j2` and `backend/templates/relationshipschema_imports.j2`, following the `DropdownChoice` import in `attributeschema_imports.j2` (plan.md, Project Structure).
- [X] T005 [P] Write unit tests in `backend/tests/unit/core/schema/test_migrate_entry.py`: both models are frozen; sorting a list of `KindMigrateEntry` with `None` fields orders them as `(namespace or "", name or "")`; `ElementMigrateEntry` requires `name`. Run: `uv run pytest backend/tests/unit/core/schema/test_migrate_entry.py`.

**Checkpoint**: the entry models exist and the internal definitions carry `migrate`; generated files are not refreshed yet.

---

### Phase 2: SDK entry write models and warning types (python_sdk submodule, local commit only)

**Purpose**: The SDK pull request content on `infrahub-develop` (plan.md, Implementation order step
0; research Decisions 3 and 8; FR-001, FR-019). Commits are made locally inside `python_sdk`; nothing
is pushed.

- [X] T006 Check the submodule state first: `git -C python_sdk status` must be clean, and `git -C python_sdk merge-base --is-ancestor HEAD origin/infrahub-develop` must succeed after `git -C python_sdk fetch origin infrahub-develop`. Create a local branch inside the submodule only, named after [IHS-326](https://opsmill.atlassian.net/browse/IHS-326): `git -C python_sdk switch -c ihs-326-schema-migrate`. Do not change the branch of this repository.
- [X] T007 In `tasks/backend.py::SdkSchemaGenerator`, write `KindMigrateEntryWrite` and `ElementMigrateEntryWrite` (and their read variants, if `_pre_families` emits a read variant for `DropdownChoice`) the way the generator writes `DropdownChoiceWrite`: field lists next to `SdkSchemaGenerator.dropdown_choice_fields`, families in `SdkSchemaGenerator._pre_families`, and internal counterparts in `SdkSchemaGenerator._value_model_read_only_fields` (research Decision 3). `KindMigrateEntryWrite` has optional `name` and `namespace`; `ElementMigrateEntryWrite` has required `name`. `tasks/backend.py::_sdk_extension_families` reuses the attribute and relationship write models, so the write contract accepts `migrate` on extension fields; do not change that (the server refuses it in Phase 6, research Decision 1).
- [X] T008 Run `uv run invoke backend.generate`. Check that `backend/infrahub/core/schema/generated/` and `python_sdk/infrahub_sdk/schema/generated/` (`write.py`, `read.py`, `contract.py`) now have `migrate` on nodes, generics, attributes and relationships, typed with the entry models, and that `NodeExtension` has no node-level `migrate` (data-model.md: "Node extensions (`extensions.nodes`) have no node-level `migrate`").
- [X] T009 [P] In `python_sdk/infrahub_sdk/schema/__init__.py`, add `RENAMED = "renamed"` and `MIGRATE_NOT_FOUND = "migrate_not_found"` to `SchemaWarningType`, and type `SchemaWarning.type` as `SchemaWarningType | str` so an unknown type parses as its string (research Decision 8, FR-019).
- [X] T010 [P] In `python_sdk/infrahub_sdk/ctl/schema.py::_display_schema_warnings`, print the type of an unknown warning as its string; today it reads `warning.type.value`, which fails on a `str`. Keep the output `<type>: <message> [<kinds>]` (contracts/schema-load.md, SDK and `infrahubctl`). Narrow with `isinstance`, no `cast()`.
- [X] T011 Write SDK unit tests (FR-019, FR-001): in `python_sdk/tests/unit/sdk/test_schema.py`, a `SchemaLoadResponse` (and the check response that `ctl/schema.py::check` parses) with `renamed`, `migrate_not_found` and an unknown type such as `future_type` parses, the known types become enum members and the unknown one stays a string; in `python_sdk/tests/unit/test_schema_generated_models.py`, the write models accept `migrate` on a node, a generic, an attribute and a relationship, accept a node entry with only `namespace`, and reject an attribute entry without `name`; in `python_sdk/tests/unit/ctl/test_schema_app.py`, `_display_schema_warnings` prints an unknown type. Run: `uv run pytest python_sdk/tests/unit/sdk/test_schema.py python_sdk/tests/unit/test_schema_generated_models.py python_sdk/tests/unit/ctl/test_schema_app.py`.
- [X] T012 Commit inside the submodule: `git -C python_sdk add infrahub_sdk/schema infrahub_sdk/ctl/schema.py tests/unit` then `git -C python_sdk commit` with a message that names the change and ends with `[IHS-326]`. Then commit in this repository `tasks/backend.py`, `backend/infrahub/core/schema/generated/` and any other regenerated backend file, **without** `python_sdk`. Do not push either repository.

**Checkpoint**: the submodule has a local commit with the SDK models and warning types; this repository has the generator change and the regenerated backend files.

---

### Phase 3: Backend warning types, Git log line and regenerated API, frontend and reference files

**Purpose**: The backend `SchemaWarningType` values (research Decision 8), the Git integration
reading unknown warning types (FR-018, FR-019), the replace behaviour of the stored list (FR-013),
and every generated file that depends on the property definitions.

- [X] T013 [P] [US1] In `backend/infrahub/core/schema/__init__.py`, add `RENAMED = "renamed"` and `MIGRATE_NOT_FOUND = "migrate_not_found"` to `SchemaWarningType` (data-model.md, Warning types).
- [X] T014 [P] [US2] In `backend/infrahub/git/integrator.py::import_schema_files`, the deduplication key reads `warning.type.value`; with the SDK `SchemaWarning.type` now `SchemaWarningType | str`, read the string for an unknown type (narrow with `isinstance`). `schema_load_warning_line` needs no change (research Decision 8).
- [X] T015 [US2] In `backend/tests/unit/git/test_integrator.py`, add tests next to `test_schema_load_warning_line_names_the_kinds_only_when_the_warning_has_some`: `schema_load_warning_line` gives `schema load: Renamed from 'InfraDevice' through 'migrate' (DcimDevice)` for a `renamed` warning, names every kind of a `migrate_not_found` warning, and works for a warning whose type is an unknown string (FR-018, quickstart.md, Git integration). Run: `uv run pytest backend/tests/unit/git/test_integrator.py`.
- [X] T016 [P] Write unit tests in `backend/tests/unit/core/schema/test_migrate_property.py` (plan.md step 1; research Decision 2; FR-013): `NodeSchema.update`, `GenericSchema.update`, `AttributeSchema.update` and `RelationshipSchema.update` with a new `migrate` list **replace** the stored list (an entry left out is removed); the schema hash is the same for two lists with the same entries in a different order and differs for different entries; an element without `migrate` has `None`. Run: `uv run pytest backend/tests/unit/core/schema/test_migrate_property.py`.
- [X] T017 [P] Run `uv run pytest backend/tests/unit/core/schema/test_generated_visibility.py backend/tests/unit/core/schema/test_write_json_schema.py` and extend them if they list write-visible fields field by field, so `migrate` is covered on the four holders and absent on `NodeExtension` (FR-001).
- [X] T018 Run `uv run invoke schema.generate-jsonschema` (updates `schema/openapi.json` with `migrate`, the two entry models and the two enum values), then `cd frontend/app && pnpm codegen` (updates `frontend/app/src/shared/api/rest/types.generated.ts`). Commit both generated files (contracts/schema-load.md, first section).
- [X] T019 Run `uv run invoke docs.generate`, check that the pages under `docs/docs/reference/schema/` list `migrate`, then run `uv run invoke docs.validate` and confirm it reports no stale file.

**Checkpoint**: all generated files match the property definitions and the new warning types.

---

### Phase 4: Graph migration m086

**Purpose**: Add `migrate` to every stored schema node, generic, attribute and relationship
without changing user data (FR-017, research Decision 9). Read
`dev/guides/backend/creating-migrations.md` first.

- [X] T020 Create `backend/infrahub/core/migrations/graph/m086_add_schema_migrate_attr.py` with `Migration086`, an `InternalSchemaMigration` with one `NodeAttributeAddMigration` each for `SchemaNode`, `SchemaGeneric`, `SchemaAttribute` and `SchemaRelationship`, following `backend/infrahub/core/migrations/graph/m022_add_generate_template_attr.py::Migration022`. `minimum_version` is 85 (m085 is `m085_rebase_open_branches_for_schema_changes.py` from IFC-3623). If a rebase has taken number 86, renumber as the guide describes.
- [X] T021 Set `GRAPH_VERSION = 86` in `backend/infrahub/core/graph/__init__.py`. `backend/infrahub/core/migrations/graph/__init__.py::MIGRATIONS` discovers the new module; confirm with `uv run pytest backend/tests/unit/core/graph/test_graph_version.py`.
- [X] T022 Create `backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py` with a class based on `backend/tests/integration/schema_lifecycle/shared.py::TestSchemaLifecycleBase` and a test for FR-017: with a loaded user schema and data, remove the stored `migrate` attribute from the schema vertices to stand for a database before the upgrade, run `Migration086`, check that the stored schema reads back with `migrate` set to `None` on each of the four holders and the user data is unchanged, then load a schema file that sets `migrate` and check that the load succeeds and stores the entries. Run (Docker required): `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py`.

**Checkpoint**: an upgraded database stores `migrate`; files without `migrate` still load (SC-005).

---

### Phase 5: Clearing `migrate` in the payload walk, the clearer and the operation builder

**Purpose**: `migrate: null` and `migrate: []` clear the stored list on all four holders, an absent
key keeps it with no `kept_value` warning, and both builds of PR 11640 agree (research Decisions 4
and 5, FR-013, FR-023).

- [X] T023 In `backend/infrahub/core/schema/cleared_fields.py`, add `MIGRATE_FIELD = "migrate"` and `REPLACED_LIST_FIELDS: Mapping[SchemaPathType, frozenset[str]]` with `migrate` for `SchemaPathType.NODE`, `SchemaPathType.ATTRIBUTE` and `SchemaPathType.RELATIONSHIP` (research Decision 4). Do **not** add `migrate` to `CLEARABLE_FIELDS` (research Decision 5): that table also feeds `SchemaFieldClearer._kept_field_paths` and `merge/cleared_value_resolver.py::ClearedValueResolver`, and would give a `kept_value` warning on every load without the key.
- [X] T024 In `cleared_fields.py::_PayloadWalk.walk_kind`, record a node- or generic-level `migrate` set to `null` or `[]` as a clear with `SchemaPath(path_type=NODE, schema_kind=<kind in the file>, property_name="migrate")` and no `field_name`, and any other value as a value set; it is no longer recorded as `ignored` (research Decision 4).
- [X] T025 In `cleared_fields.py::_PayloadWalk._walk_attribute` and `_PayloadWalk._walk_relationship`, record `migrate` set to `null` or `[]` as a clear and any other value as a value set, through `REPLACED_LIST_FIELDS` (research Decision 4).
- [X] T026 In `cleared_fields.py::SchemaFieldClearer._clear`, handle node paths: set `migrate` to `None` on the node or generic of a `NODE` clear path and on the attribute or relationship of an element clear path whose property is in `REPLACED_LIST_FIELDS`, and return each path in `cleared`. `[]` is stored as `None`, so "no entries" has one stored value (research Decision 4, data-model.md: "A load never stores `[]`"). `SchemaCandidateBuilder.from_schema_root` (`core/schema_change/candidate.py`) already calls `SchemaFieldClearer.apply` on the laid-over copy before processing and passes `clear_result.cleared` to the operation builder; do not change that call.
- [X] T027 In `backend/infrahub/core/schema_change/operation_builder.py`, make `SchemaOperationBuilder._is_cleared` take the path type, and make the node property loop of `SchemaOperationBuilder._changed_kind_operations` treat a node path in the `cleared` argument of `SchemaOperationBuilder.build` as stated, as the element loop does, so a cleared `migrate` gives a `node_property` operation with the value `None` (research Decision 4).
- [X] T028 [P] In `backend/tests/unit/core/schema/test_cleared_fields.py`, test the walk for `migrate` set to a list, `null`, `[]` and absent, on a node, a generic, an attribute and a relationship (parametrize): `null` and `[]` give a clear path, a list gives a value set, absent gives nothing, and a node-level `migrate: null` gives no `ignored` path. Run: `uv run pytest backend/tests/unit/core/schema/test_cleared_fields.py`.
- [X] T029 [P] In `backend/tests/unit/core/schema/test_cleared_fields_clearer.py`, test: a `NODE` clear path for `migrate` sets the node's and the generic's list to `None`; an element clear path sets the attribute's and the relationship's list to `None`; `[]` loaded over stored entries ends as `None`; a load **without** the key on an element with stored entries gives **no** `kept_value` warning (research Decision 5); `CLEARABLE_FIELDS` does not contain `migrate`. Run: `uv run pytest backend/tests/unit/core/schema/test_cleared_fields_clearer.py`.
- [X] T030 [P] In `backend/tests/unit/core/schema_change/test_operation_builder.py`, build the input with `LaidOverSchema.lay_over` and pass the cleared paths as `cleared`, as the existing tests there do, and test: a cleared node path gives one `node_property` operation for `migrate` with `None`; a cleared attribute and relationship path gives one `element_property` operation; a changed `migrate` list gives one operation and no migration or constraint check (FR-023). Run: `uv run pytest backend/tests/unit/core/schema_change/test_operation_builder.py`.
- [X] T031 [P] In `backend/tests/unit/core/schema_change/test_applier.py`, test `SchemaChangeApplier._set_property` for `migrate` set to a JSON list and to `None` on a node, a generic, an attribute and a relationship: the list becomes `KindMigrateEntry` or `ElementMigrateEntry` instances through `TypeAdapter`, equal to the merged build's value (research Decision 2). Run: `uv run pytest backend/tests/unit/core/schema_change/test_applier.py`.

**Checkpoint**: every FR-013 value gives the stored list of data-model.md in the unit tests.

---

### Phase 6: File checks before any lookup on the instance

**Purpose**: `SchemaRenameFileChecker` refuses the FR-008 cases from the submitted files alone,
before `SubmittedSchemaIdResolver` can remove an `id` copied from another instance (research
Decision 7). Messages are the "Errors: HTTP 422" table in contracts/schema-load.md, with
`<element>` as the kind, or `<kind>.<field>`.

- [X] T032 Create `backend/infrahub/core/schema/renames/__init__.py` and `backend/infrahub/core/schema/renames/file_checker.py` with `SchemaRenameFileChecker`, no constructor collaborators, and one entry method `check(branch_schema: SchemaBranch, schemas: Sequence[SchemaRoot], file_clears: Sequence[SchemaFieldClears]) -> list[str]` (data-model.md). `file_clears` holds one `SchemaFieldClears` per file, in the order of `schemas`: the parsed `SchemaRoot` cannot hold a `null`, because `api/schema.py::SchemaLoadAPI.build_internal_schema` dumps with `exclude_none=True` (research Decision 7). It reads no database and no raw payload; the branch schema is read in memory only for the fields of the generics that the nodes of the files inherit from. In the same task, add `backend/infrahub/core/schema/cleared_fields.py::SchemaFieldClearsReader.read_files(payloads) -> list[SchemaFieldClears]`, one result per file in load order, and make `SchemaFieldClearsReader.read` combine its output; add a test in `backend/tests/unit/core/schema/test_cleared_fields.py` that `read_files` keeps a `null` of file 1 that file 2 overrides with a list. Run: `uv run pytest backend/tests/unit/core/schema/test_cleared_fields.py`.
- [X] T033 In `SchemaRenameFileChecker`, refuse (FR-008): an element that sets both `id` and `migrate` (message tells the user to remove `id`); a node or generic entry with neither `name` nor `namespace`; an entry that resolves to the element's own new name, after the defaults of FR-002; a node or generic entry whose `namespace` is in `RESTRICTED_NAMESPACES` (`backend/infrahub/core/constants/__init__.py`), naming the namespace.
- [X] T034 In `SchemaRenameFileChecker`, refuse (FR-008): two elements that list the same previous name (kinds across the load; field names within one owner kind); a kind, or a field name within its owner kind, that one element takes while another element lists it in `migrate`. A field name listed on one node does not block the same field name on another node.
- [X] T035 In `SchemaRenameFileChecker`, refuse (FR-008): a `migrate` key with **any** value, `null` and `[]` included, on a node's attribute or relationship whose name an `inherit_from` generic defines, naming the generic (a generic's fields are those its files list plus those the branch schema holds, minus those its files mark `state: absent`); `migrate` set to a list or `[]` on an element with `state: absent` (read from the `SchemaRoot`; a `migrate: null` there is accepted, research Decision 7); two files that give different `migrate` lists for the same element, where `null` and `[]` count as the same empty list, an absent key does not count, and the same entries in a different order count as the same list; `migrate` on an attribute or relationship of `extensions.nodes`. A file states `migrate` on an element when that file's `SchemaFieldClears` has a path with the property `migrate` in `clears` (the empty list) or `values_set` (entries from the matching `SchemaRoot`); the walk keys a path by the kind in the file.
- [X] T036 [P] Create `backend/tests/unit/core/schema/renames/__init__.py` and `backend/tests/unit/core/schema/renames/test_file_checker.py` with one test per FR-008 refusal of T033, each asserting the contract message: `id` and `migrate` both set (with an `id` that does not exist on the branch, the cross-instance case); a node entry with neither field; a generic entry with neither field; an entry equal to the own new name for a node, a generic, an attribute and a relationship; a restricted namespace, parametrized over every value of `RESTRICTED_NAMESPACES`.
- [X] T037 [P] In the same test file, one test per FR-008 refusal of T034 and T035: the same previous kind listed by two nodes; the same previous field name listed by two attributes of one node; a kind reused while listed; a field name reused while listed in the same node; `migrate` on an inherited attribute at node level with a list, with `null` and with `[]` (generic in the files), and with a list when the generic is only on the branch schema; the same for an inherited relationship; `migrate` with `state: absent`; two files with different lists; two files where one has `[]` and the other has a list; `migrate` on an attribute and on a relationship of `extensions.nodes`.
- [X] T038 [P] In the same test file, the cases that pass: a field name listed on one node and used on another node; two files where one has `null` and the other `[]`; two files with the same entries in a different order; two files where one leaves out the key; a file with no `migrate` anywhere gives no error. Also, in `backend/tests/unit/api/test_schema_load_contract.py`, test that `SchemaLoadAPI` refuses a `migrate` key on a node of `extensions.nodes` itself, which the write contract does not hold (FR-008, contracts/schema-load.md). Run: `uv run pytest backend/tests/unit/core/schema/renames/test_file_checker.py backend/tests/unit/api/test_schema_load_contract.py`.

**Checkpoint**: every FR-008 case is refused with its message, from the files alone.

---

### Phase 7: Resolving entries to an `id`

**Purpose**: `SchemaRenameResolver` resolves each entry against the in-memory branch schema and
sets the matched `id` on copies of the files (research Decisions 1, 6 and 8; FR-002 to FR-007,
FR-009, FR-011, FR-014).

- [X] T039 Create `backend/infrahub/core/schema/renames/resolver.py` with the frozen dataclass `SchemaRenameResolution` (fields from data-model.md: `schemas: list[SchemaRoot]`, "Copies of the files, with `id` set on each matched element and every definition of it"; `resolved_ids: dict[SchemaPath, str]`, keyed "by path type, kind in the file and field name, as `SchemaFieldClears.stored_ids` is", with no property name, as `cleared_fields.py::_PayloadWalk._record_id`; `warnings: list[SchemaWarning]`; `errors: list[str]`) and `SchemaRenameResolver` with one entry method `resolve(branch_schema: SchemaBranch, schemas: list[SchemaRoot]) -> SchemaRenameResolution`. It never mutates the input files and never changes a `migrate` list (research Decision 4). It reads only the `migrate` entries of the loaded files, never stored entries (FR-014).
- [X] T040 In `SchemaRenameResolver`, match node and generic entries: the previous kind is `namespace` (default the definition's namespace) plus `name` (default the definition's name) (FR-002); it matches when the branch schema holds that kind with the same element type, through `SchemaBranch.has`, `SchemaBranch.get` and `SchemaBranch.get_schema_element_ids` (research Decision 1).
- [X] T041 In `SchemaRenameResolver`, match attribute and relationship entries on the owner's stored kind: the stored kind of the owner's `id`, else the kind the owner's own entries resolved to, else the owner's kind in the file; read `local_attributes` and `local_relationships` only. The new field name is looked up on the same stored kind. This covers several renames in one load (edge case) and fields of a generic (FR-011). Entries on `extensions.nodes` fields are never resolved (research Decision 1).
- [X] T042 In `SchemaRenameResolver`, apply the outcome rules of research Decision 1: one previous and no current sets `id` and adds one `renamed` warning naming the element (`SchemaWarningKind(kind=<new kind>, field=<field or None>)`, message `Renamed from '<previous kind or name>' through 'migrate'`) (FR-004); no previous and current sets nothing and reports nothing (FR-005); no previous and no current adds the element to the one `migrate_not_found` warning of the load (FR-006); previous and current, or two previous, add an FR-007 error with the contract message. Resolve each element once, keyed by element type, kind after the load and field name, and set the same `id` on every definition in every file (FR-009).
- [X] T043 [P] Create `backend/tests/unit/core/schema/renames/test_resolver.py` with tests on an in-memory `SchemaBranch` for: a node entry with only `namespace` and one with only `name` (FR-002); a generic renamed by kind; scenario 1 (node and attribute renamed, two `renamed` warnings, `id` set); scenario 2 (no `id`, no warning); scenario 3 (one `migrate_not_found` naming the node and the attribute); scenario 4 (previous and new both exist: error); edge case 7 (two previous names exist: error); a previous kind held by a generic when the element is a node does not match.
- [X] T044 [P] In the same test file, tests for: a node renamed in the same load as its attribute finds the attribute under the previous kind; an attribute and a relationship of a generic renamed (FR-011); the same kind in two files gets the same `id` in both, whatever the file order (FR-009); `resolved_ids` keys equal the keys `_PayloadWalk._record_id` gives for the same element; the input `SchemaRoot` list is not changed; the `migrate` lists of the returned files equal the input lists. Run: `uv run pytest backend/tests/unit/core/schema/renames/test_resolver.py`.

**Checkpoint**: the resolver gives the `id`, warnings and errors of every outcome in unit tests.

---

### Phase 8: Wiring the checks and the resolver into the load and check endpoints

**Purpose**: Run the file check, the resolver and the ID resolver in the order of plan.md "Load
path after the change", and pass the resolved IDs to the clearer (research Decisions 6 and 7,
FR-003, FR-010).

- [X] T045 In `backend/infrahub/api/schema.py`, add `rename_warnings: list[SchemaWarning]` to `SubmittedSchemaCandidate`.
- [X] T046 In `backend/infrahub/api/schema.py::build_candidate_from_submitted_schemas`, add a `file_clears: Sequence[SchemaFieldClears]` parameter (one per file, in the order of `schemas`), build `SchemaRenameFileChecker` and `SchemaRenameResolver` as `SubmittedSchemaIdResolver` is built, then: (1) run `SchemaRenameFileChecker.check(branch_schema, schemas, file_clears)` and raise `SchemaNotValidError` with the errors joined by `, ` when there are any; (2) run `SchemaRenameResolver.resolve` and raise `SchemaNotValidError` for its errors; (3) run `SubmittedSchemaIdResolver.resolve` on `resolution.schemas`; (4) pass the clears on as `dataclasses.replace(clears, stored_ids=(*clears.stored_ids, *resolved_ids.items()))` (match the actual type of `SchemaFieldClears.stored_ids`); (5) set `rename_warnings` from the resolution (research Decision 6 and 7).
- [X] T047 In the load and check endpoints of `backend/infrahub/api/schema.py` (the functions that add `submitted.id_warnings` to `warnings`), read the files once with `SchemaFieldClearsReader.read_files([schema.payload for schema in schemas.schemas])`, pass the combined result to the clearer as `clears` (as `SchemaFieldClearsReader.read` gives today) and the per-file list as `file_clears` to `build_candidate_from_submitted_schemas`, and add `submitted.rename_warnings` after `id_warnings` (research Decisions 7 and 8). Update every other caller of `build_candidate_from_submitted_schemas` and its tests.
- [X] T048 [P] In `backend/tests/unit/core/schema/test_cleared_fields_clearer.py`, test with `stored_ids` that hold a resolved `id` for a renamed attribute (Decision 6, FR-010): an optional attribute renamed with no `optional` key in the file stays optional; a renamed element with a clearable field left out of the file gives the `kept_value` warning, as the same rename by `id` does. Run: `uv run pytest backend/tests/unit/core/schema/test_cleared_fields_clearer.py`.
- [X] T049 In `backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py`, test the order of Decision 7: a file with `migrate` and an `id` copied from another instance (an `id` that no schema vertex holds) is refused with HTTP 422 and the "remove 'id'" message, both on `POST /api/schema/check` and `POST /api/schema/load`, and the load does not run. Run (Docker required): `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py`.
- [X] T050 In the same file, test that `check` and `load` of the scenario 1 file return the same two `renamed` warnings (User Story 1 scenario 4, FR-004), and that the `check` diff shows `migrate` as an added property of the node and the attribute (FR-022). Run (Docker required): `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py`.

**Checkpoint**: a load with `migrate` renames through the existing `id` path end to end.

---

### Phase 9: Rename scenarios through the full load

**Purpose**: The User Story 1 scenarios and the requirements of the rename itself, through the
load endpoint with data. All tests go in
`backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py` (or a second file in the
same directory if the first grows past one class) and run (Docker required) with
`uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py`.

- [X] T051 [US1] Scenario 1 (FR-004, SC-002): with `InfraDevice` holding an attribute `name` and two devices, load the file with `DcimDevice` `migrate: [{namespace: Infra}]` and `hostname` `migrate: [{name: name}]`; assert the node and attribute are renamed, both devices are listed under `DcimDevice` with their `hostname` values, and the response has one `renamed` warning per element. Load the same file again: no warning and no schema change.
- [X] T052 [US1] Scenario 2 (FR-005): on a branch that already has `DcimDevice` with `hostname`, the first load of the file renames nothing, gives no warning and changes only the `migrate` property (one recorded operation per holder); the second load changes nothing.
- [X] T053 [US1] Scenario 3 (FR-006, SC-003): on a branch with data but neither name, the load creates `DcimDevice` and returns one `migrate_not_found` warning that lists `DcimDevice` and `DcimDevice.hostname` with the contract message. Scenario 4 and edge case 7 (FR-007): previous and new kind both present, and two previous kinds present, each give HTTP 422 naming the elements.
- [X] T054 [US1] FR-003 equivalence: on two branches with the same data, rename once through `migrate` and once through `id`; assert the stored schemas are equal except `migrate`, the data is equal, and the recorded schema change operations are equal except the operation that sets `migrate`. Include an optional attribute with no `optional` key in the file, which must stay optional in both (FR-010, Decision 6).
- [X] T055 [US1] A generic renamed through `migrate`, modelled on `backend/tests/integration/schema_lifecycle/test_migration_generic_renaming.py::TestSchemaLifecycleGenericRenaming`: the generic kind changes, the nodes that inherit it keep their data, and an attribute of the generic renamed through `migrate` on the generic behaves as the same rename by `id` (FR-011). Do not assert on the profiles of the inheriting nodes or on a relationship rename on the generic: both are known limits of renaming by `id` (spec, Out of Scope).
- [X] T056 [US1] FR-009: the same kind defined in two files, one with the `migrate` entries, loaded in both file orders, gives the same stored schema and data. FR-023: a load that changes only a `migrate` list runs no data migration and no constraint check (assert on the migrations and validations the load response or the recorded schema change reports).

**Checkpoint**: User Story 1 holds through the full load.

---

### Phase 10: Stored entries across loads and branch merges

**Purpose**: Every FR-013 value through the full load, and the FR-015 merge behaviour. Tests run
(Docker required) with
`uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py`.

- [X] T057 [US1] FR-013 without a rename: for each of the four holders (node, generic, attribute, relationship), with stored entries, load the file with the key set to a new list, to an entry left out of the list, to `null`, to `[]`, and with the key absent; assert the stored list of data-model.md ("How a load changes the stored list") after each load, no `kept_value` warning for an absent key, and that every load passes the comparison of the merged and the replayed build (no `SchemaOperationsRebuildError`).
- [X] T058 [US1] FR-013 with a rename: the same five values on each of the four holders in a load that also renames the element through `migrate` (the new list replacing the old one is the list in the file), with the same assertions as T057.
- [X] T059 [US1] FR-013, a key with no value: read a YAML file with `migrate:` and no value through `infrahub_sdk.yaml.SchemaFile`, which drops a key with no value (IFC-3337 FR-013, `dev/knowledge/backend/schema-load.md`), load its content, and assert the stored entries are kept (data-model.md: "`migrate:` with no value, read by the SDK | nothing (the SDK drops the key) | Unchanged"). Load the same file with `migrate: null` and assert the entries are removed.
- [X] T060 Before the FR-015 test, confirm that the branch has the merge replay of IFC-3623 (#11943): `git merge-base --is-ancestor 01464e0240 HEAD && echo present`. Read `dev/knowledge/backend/schema-change-merge.md` (*The plan*, *The checks before the first write*) and record in the phase report that the test runs on that merge (spec Assumptions, research Decision 10). If the command prints nothing, stop and report it. Do not merge or rebase the branch.
- [ ] T061 [US1] FR-015: on the default branch and on a branch, change the `migrate` list of the same node and of the same attribute to different lists, then merge the branch without a proposed change; assert the merge is refused for the conflict (`RefuseEveryConflictGate` in `backend/infrahub/core/merge/conflict_gate.py`) and the default branch keeps its own lists. The expected behaviour was decided on 2026-12-15: a schema conflict that the user resolves before the merge. If the merge is not refused, keep the assertion failing, stop, and report it: the code then differs from the spec, and the test does not change.
- [X] T062 [US1] Clear on a branch, then merge (research Decisions 5 and 10): load `migrate: []` on a branch for a node, a generic and an attribute with stored entries on the default branch, merge, and assert the default branch's schema has no entries for any of them.

**Checkpoint**: storing and clearing hold through the full load and the branch merge.

---

### Phase 11: Read endpoint and schema export

**Purpose**: `migrate` in `GET /api/schema` and in `BRIEF` and `FULL` export (FR-012, FR-016,
User Story 3). `migrate` with no entries is read and exported like any other property with no
value (decided 2026-12-15).

- [X] T063 [US3] `migrate` with no entries gets no handling of its own in the read endpoints (decided 2026-12-15, contracts/schema-load.md "Read endpoints"); add no code for it. Write a unit test in `backend/tests/unit/schema/test_read_schema.py` that builds the read model with `backend/infrahub/schema/read_schema.py::build_read_schema` for a node, a generic, an attribute and a relationship with `migrate` `None` and with entries: the entries are returned, and `migrate: None` is returned the same way as `description: None` on the same element. Run: `uv run pytest backend/tests/unit/schema/test_read_schema.py`.
- [X] T064 [US3] In the assertions of T068 on the no-entries value, compare with how the same response returns `description` when it has no value, as T063 does, rather than a fixed `null` or a missing key.
- [X] T065 [P] [US3] In `backend/tests/helpers/schema/export_variations.py`, add a variation that sets `migrate` on a node, a generic, an attribute and a relationship, and an element without entries.
- [X] T066 [P] [US3] In `backend/tests/unit/schema/export/test_exporter.py`, test that `SchemaExporter` writes the stored `migrate` entries in `BRIEF` and in `FULL` mode, and leaves out the block for an element whose `migrate` is `None` (FR-016); and that entries on copies made by processing (inherited fields on nodes, profile and template kinds) are not exported (research Decision 2). Expected: no change in `backend/infrahub/schema/export/exporter.py` (plan.md); if a test fails, fix the exporter in `SchemaExporter._reduce` or `SchemaExporter._export_element` and say so in the phase report.
- [X] T067 [P] [US3] Run `uv run pytest backend/tests/unit/schema/export/` and update `backend/tests/unit/schema/export/test_field_coverage.py` and `backend/tests/unit/schema/export/test_variation_schemas.py` if they require each write-visible field to be covered, so `migrate` is covered.
- [X] T068 [US3] In `backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py`, test the FR-016 round trip (SC-004): on one branch, rename `InfraDevice` to `DcimDevice` through `migrate`; export in `BRIEF` and in `FULL` mode; load each export on a branch that still has `InfraDevice` with data; assert the node is renamed and no new node is created. Assert `GET /api/schema/DcimDevice` returns the entries, and after a load with `migrate: []` returns no entries, as T064 describes. Run (Docker required): `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py`.

**Checkpoint**: User Story 3 holds; the read contract matches the code.

---

### Phase 12: Documentation, knowledge notes and changelog fragments

**Purpose**: FR-020, FR-021 and the knowledge notes listed in plan.md. Write the `docs/docs/`
pages with the `opsmill-docs-writing-infrahub-docs` skill and the fragments with the
`creating-changelog-entries` skill. Grep the code for every identifier, message and condition a
page states before writing it (`AGENTS.md`, Always Do).

- [ ] T069 [US1] In `docs/docs/schema/migration.mdx`, replace the UUID procedure in "Rename existing elements" with `migrate` (FR-020): the block on nodes, generics, attributes and relationships; how long to keep entries; removing them with `migrate: []` in the release after the last instance has the rename; why deleting the key keeps the stored entries, so a previous name reused later makes the schema export fail to load; running `infrahubctl schema check` against each instance before merging a schema change that adds `migrate`, because a typo is reported on the first load only. Add two warnings for limits that renaming by `id` already has (spec, Out of Scope): renaming an attribute that a NumberPool uses leaves the pool on the previous attribute name; and load a rename on its own, before any constraint change to the same element, because a rename and a constraint change in one load are not checked against the data. Use the `opsmill-docs-writing-infrahub-docs` skill.
- [X] T070 [US1] In `docs/docs/learn/tutorials/build-your-first-schema.mdx`, update the rename step to use `migrate` (FR-020). Use the `opsmill-docs-writing-infrahub-docs` skill. Then run `uv run invoke docs.lint`.
- [X] T071 [P] In `dev/knowledge/backend/schema-definitions.md`, add renames by previous name next to "IDs in a submitted schema" (the file check, the resolver and the order before `SubmittedSchemaIdResolver`), and fix the stale line that says `SchemaWarningType` is the "only type the SDK accepts": the SDK now types `SchemaWarning.type` as `SchemaWarningType | str` (plan.md).
- [X] T072 [P] In `dev/knowledge/backend/schema-load.md`, describe `migrate` in the payload walk and the clearer: `REPLACED_LIST_FIELDS`, clear on `null` and `[]` on all four holders, no `kept_value` warning, and why `migrate` is not in `CLEARABLE_FIELDS` (plan.md; research Decisions 4 and 5).
- [X] T073 [P] In `dev/knowledge/backend/schema-change-candidates.md`, which describes `build_candidate_from_submitted_schemas` and `SubmittedSchemaIdResolver`, describe the step order in `build_candidate_from_submitted_schemas` (plan.md, "Load path after the change") and the resolved IDs passed into `SchemaFieldClears.stored_ids`.
- [X] T074 [P] In `dev/knowledge/backend/schema-export.md`, state that `migrate` is kept in `BRIEF` and `FULL` and left out when `None`, and that copies made by processing are not exported.
- [X] T075 Create a changelog fragment with the `creating-changelog-entries` skill for renaming by `migrate`, including how to remove stored entries with `migrate: []` (FR-021). Plain words on what users notice; no internal names.
- [X] T076 Create a second changelog fragment with the `creating-changelog-entries` skill that asks users to upgrade `infrahubctl` and the Python SDK together with Infrahub, because an earlier SDK reports an error on the new message types after Infrahub has already applied the load (FR-021).

**Checkpoint**: the docs, knowledge notes and changelog match the code that landed.

---

### Phase 13: Format, lint and final check of generated files

**Purpose**: The checks of `AGENTS.md` before pushing.

- [X] T077 Run `uv run invoke format` and commit any change it makes.
- [X] T078 Run `uv run invoke lint` and fix every finding in the code of this feature without adding a suppression (`.agents/rules/python-typing.md`).
- [X] T079 Run `uv run invoke backend.generate`, `uv run invoke schema.generate-jsonschema`, `cd frontend/app && pnpm codegen` and `uv run invoke docs.generate`, then `uv run invoke docs.validate`; commit any regenerated file (not `python_sdk`) and confirm `docs.validate` reports no stale file.
- [X] T080 Run the automated checks of [quickstart.md](quickstart.md): `uv run pytest backend/tests/unit/core/schema/renames/`, `uv run pytest backend/tests/unit/core/schema/test_cleared_fields.py backend/tests/unit/core/schema/test_cleared_fields_clearer.py`, `uv run pytest backend/tests/unit/core/schema_change/test_operation_builder.py backend/tests/unit/core/schema_change/test_applier.py`, `uv run pytest backend/tests/unit/schema/export/ backend/tests/unit/core/graph/test_graph_version.py`, and (Docker required) `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py`. Report each result.

**Checkpoint**: format, lint, tests and generated files are clean locally.

---

### Phase 14: Manual steps (not for a subagent)

**Purpose**: Steps that need a person: pushing, opening and merging the SDK pull request, and
`/pre-ci`, which only the user can start.

- [ ] T081 Manual: push the `python_sdk` branch `ihs-326-schema-migrate` to `opsmill/infrahub-sdk-python` and open its pull request against `infrahub-develop`, with `[IHS-326]` in the title (spec, Governance Gates: Submodule).
- [ ] T082 Manual: after the SDK pull request is merged, bump the `python_sdk` pointer in this repository to the merged commit on `origin/infrahub-develop` (not the SDK's own `develop`), run `uv run invoke backend.generate` and `uv run invoke docs.validate`, and commit the pointer.
- [ ] T083 Manual: run `/pre-ci` for the changed areas before pushing this branch.

---

## Dependencies & Execution Order

### Phase Dependencies

- Phase 1 has no dependency.
- Phase 2 depends on Phase 1: `backend.generate` reads the `migrate` definitions from `internal.py`.
- Phase 3 depends on Phase 2: the backend imports the SDK `SchemaWarning` with its new type.
- Phase 4 depends on Phase 3 (generated schema files).
- Phase 5 depends on Phase 3.
- Phase 6 and Phase 7 depend on Phase 3; Phase 7 does not need Phase 6.
- Phase 8 depends on Phases 5, 6 and 7.
- Phases 9, 10 and 11 depend on Phase 8 and Phase 4 (the lifecycle test file exists from Phase 4).
- Phase 12 depends on Phases 9 to 11, so the docs describe the behaviour that the tests confirm.
- Phase 13 depends on every earlier phase. Phase 14 follows Phase 13.

### User Story Dependencies

- **User Story 1 (P1)**: Phases 1 to 10.
- **User Story 2 (P2)**: needs the SDK of Phase 2 and the log line of Phase 3, and the warnings of Phase 8. No Git integration code beyond T014.
- **User Story 3 (P3)**: Phase 11, after Phase 8.

### Parallel Opportunities

- Phase 1: T004 and T005.
- Phase 2: T009 and T010.
- Phase 3: T013, T014, T016 and T017.
- Phase 5: the test tasks T028 to T031 after T023 to T027.
- Phase 6: the test tasks T036 to T038 after T032 to T035.
- Phase 7: T043 and T044 after T039 to T042.
- Phase 11: T065, T066 and T067.
- Phase 12: T071 to T074.

`/speckit-opsmill-implement` runs one phase at a time; the `[P]` markers are for the subagent of a
phase.

---

## Parallel Example: Phase 5

```bash
Task: "Walk tests for migrate in backend/tests/unit/core/schema/test_cleared_fields.py"
Task: "Clearer tests for migrate in backend/tests/unit/core/schema/test_cleared_fields_clearer.py"
Task: "Operation builder tests in backend/tests/unit/core/schema_change/test_operation_builder.py"
Task: "Applier tests in backend/tests/unit/core/schema_change/test_applier.py"
```

---

## Implementation Strategy

The three user stories are implemented in one run (spec, Delivery). User Story 1 is complete at the
end of Phase 10; User Story 2 needs no code beyond Phases 2, 3 and 8; User Story 3 is complete at
the end of Phase 11. The SDK pull request (T081) must merge before the pointer bump (T082), and the
pointer bump must land before this branch's pull request can pass CI.

## Notes

- Phase 1 comes before the SDK phase, although plan.md lists the SDK first: `backend.generate`
  writes the SDK models from the `migrate` definitions in `internal.py`, so those definitions must
  exist first.
- T014 changes `git/integrator.py`: typing the SDK `SchemaWarning.type` as
  `SchemaWarningType | str` breaks its `warning.type.value` read (research Decision 8).
