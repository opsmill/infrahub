# Implementation report: rename schema elements by previous name with a `migrate` block

**Status: INCOMPLETE.** T061 fails on purpose and T069 is partial; both need a decision from the
user (see "Tasks not completed").

- Feature: IFC-3718, Infrahub work in IFC-3738, SDK work in IHS-326
- Spec directory: `dev/specs/ifc-3718-schema-rename-migrate`
- Infrahub branch: `ifc-3738-schema-rename-migrate`, base `b6c17af3f4`, head before this report
  `cadfda870d` (20 commits)
- SDK branch: `ihs-326-schema-migrate` in `python_sdk`, base `167ceb6507`, one commit `ccca704381`
- Nothing is pushed in either repository. The `python_sdk` pointer is not staged or committed.
- Wall-clock time: from 09:23 to 12:02 UTC on 2026-12-15

## Results by phase

| Phase | Tasks | Done / partial / blocked | Commits |
|---|---|---|---|
| 1. Entry models and `migrate` definitions | 5 | 5 / 0 / 0 | `04f7d3591a` |
| 2. SDK entry models and warning types | 7 | 7 / 0 / 0 | `98cb62b809`; SDK `ccca704381` |
| 3. Warning types, Git log line, regenerated files | 7 | 7 / 0 / 0 | `e3cf908502`, `5c4ee480d8` |
| 4. Graph migration m086 | 3 | 3 / 0 / 0 | `180450156e`, fixup `c3110abbae` |
| 5. Clearing `migrate` | 9 | 9 / 0 / 0 | `7bd10dc21e` |
| 6. File checks | 7 | 7 / 0 / 0 | `8aff0ccb52` |
| 7. Resolver | 6 | 6 / 0 / 0 | `42a295d0c7` |
| 8. Wiring into load and check | 6 | 6 / 0 / 0 | `91e81fe84d` |
| 9. Rename scenarios | 6 | 6 / 0 / 0 | `8ba6918de6` |
| 10. Stored entries and merges | 6 | 5 / 1 / 0 | `e9a0af83a0` |
| 11. Read endpoint and export | 6 | 6 / 0 / 0 | `524a34b717` |
| 12. Documentation and changelog | 8 | 7 / 1 / 0 | `aeb9c87e1f`, `3886d4ce11`, `9d6daf247b` |
| 13. Format, lint, final checks | 4 | 4 / 0 / 0 | `8c95ff4306` |
| Review fixes | n/a | n/a | `71c7158017`, `fe4411bd6b`, `cadfda870d` |

Points that the phase subagents reported:

- Phase 1: the test that checks the models cannot be changed sets the field through `setattr`,
  because direct assignment fails mypy's Pydantic plugin.
- Phase 2:
  - `SchemaWarning.type: SchemaWarningType | str` needed `union_mode="left_to_right"`. Without
    it, Pydantic turns `"renamed"` into a plain string instead of the enum member.
  - The SDK branch starts from the submodule's pinned commit `167ceb65`, as T006 says, not from
    the newer tip of `origin/infrahub-develop` (`6aa0b962`).
  - No SDK changelog fragment was written; the SDK pull request probably needs one.
- Phase 3: the REST types are regenerated with `pnpm codegen:openapi`, not `pnpm codegen`.
  `schema/schema.graphql` did not change.
- Phase 4: m086 gives each holder its own schema kind. m022, the model, uses `SchemaNode` for the
  generic step.
- Phase 4 regression, fixed by the orchestrator in `c3110abbae`:
  `backend/tests/component/core/test_rebase_schema_change_records.py` expected graph version 85
  after a rebase. A rebase sets the branch to `GRAPH_VERSION`, now 86, so the test now compares
  with `GRAPH_VERSION`.
- Phase 6: the subagent chose these rules where the plan does not settle them:
  - the `id` and `migrate` refusal applies to any value, `null` included;
  - elements marked `state: absent` are left out of every check except the absent check;
  - attribute and relationship names share one set of names per owner;
  - errors are listed in the order of the contract table.
- Phase 7: when more than two names match, the resolver gives one error per extra match.
- Phase 8:
  - The `check` diff lists `migrate` under `changed`, not `added`, because the field exists on
    both sides. FR-022 accepts either, so the test checks `changed`.
  - A public `SchemaFieldClearsReader.combine` was added.
- Phase 9, a defect in the existing rename by `id`, not in this feature: renaming a generic's kind
  and one of its attributes in the same load gives the inheriting nodes two attributes with that
  name, their values read as `None`, and `verify_graph` reports `duplicate_attributes`. A rename
  through `migrate` takes the same path, so it gives the same result. The spec's Out of Scope list
  does not name this case, and it needs its own bug ticket. The T055 test does the two renames in
  separate loads.
- Phase 9: a load records validations only during a merge. So the T056 test checks that the
  candidate built by `build_candidate_from_submitted_schemas` holds no constraints and no
  migrations, and that the recorded step holds no migrations and no validations.
- Phase 11:
  - `exporter.py` needed no change.
  - The round-trip test of `backend/tests/functional/api/test_schema_export.py` now expects
    `migrate_not_found` warnings for the new export variation.
- Phase 13: `uv run invoke lint` stops at ruff, which reports 189 errors in two benchmark files
  under `dev/specs/ifc-2167-placeholder-automations/`. This feature did not touch those files.
  ty and mypy, run on their own, report no issue.

## Tasks not completed

- T061 (FR-015): the test fails on purpose, and the task is left unticked.
  - The merge without a proposed change is refused, and the default branch keeps its own lists.
    The behaviour decided on 2026-12-15 holds.
  - The refusal comes from the merge plan (`ConflictDecider`, `MergeSchemaChangesRefusedError`):
    "Schema change 'testingdog_migrate_update_and_1_more' (version 3): The conflict on the
    property 'migrate' of the kind 'TestingDog' is not resolved. Select the branch to keep for
    this conflict in a proposed change, and merge the proposed change."
  - Research Decision 10 and the spec Assumptions name `RefuseEveryConflictGate`. That gate runs
    after the plan, so its message never appears, and the test asserts the gate's message.
  - The refusal names only the node, not the attribute, because the plan keeps one refusal per
    schema change.
  - Decision needed: accept the merge plan's refusal and update the assertion and the spec
    documents, or change the code.
- T069: the page was updated except for the NumberPool warning.
  - The task asks to warn that renaming an attribute used by a NumberPool leaves the pool on the
    previous name.
  - The code refuses that rename instead
    (`backend/infrahub/core/validators/pool/rename.py::NumberPoolRenameChecker`). The page's
    existing number pool section already says so.
  - spec.md Out of Scope states the limit, but its own text asks to "check first whether
    Infrahub 1.12 already" handles it.
  - Decision needed: confirm that the warning is left out, and correct spec.md Out of Scope.
- T081, T082, T083: manual steps, not run (see "Next steps").

## Local test results

All runs are on 2026-12-15. Integration and functional tests ran under testcontainers with
`INFRAHUB_USE_TEST_CONTAINERS=true` (image `neo4j:2026.10.1-enterprise`, except one run on
`neo4j:2026.10.1-community`). Unit tests need no environment unless the table says so.

| Test | Type | Run command | Passed at | Environment | Runner output |
|---|---|---|---|---|---|
| `test_migrate_entry.py` (6 tests) | unit | `uv run pytest backend/tests/unit/core/schema/test_migrate_entry.py -v` | 09:36:15 | n/a | `6 passed in 0.04s` |
| SDK: 5 new tests in `test_schema.py`, `test_schema_generated_models.py`, `ctl/test_schema_app.py` | unit | `uv run pytest python_sdk/tests/unit/sdk/test_schema.py python_sdk/tests/unit/test_schema_generated_models.py python_sdk/tests/unit/ctl/test_schema_app.py -v` | 09:39:32 | n/a | `117 passed in 2.38s` |
| `test_integrator.py`: 3 new `schema_load_warning_line` tests | unit | `uv run pytest backend/tests/unit/git/test_integrator.py -v` | 09:46:42 | n/a | `21 passed` |
| `test_migrate_property.py` (16 cases) | unit | `uv run pytest backend/tests/unit/core/schema/test_migrate_property.py -v` | 09:43:51 | n/a | `16 passed in 0.05s` |
| `test_write_json_schema.py`: 10 new `migrate-on-*` cases | unit | `uv run pytest backend/tests/unit/core/schema/test_generated_visibility.py backend/tests/unit/core/schema/test_write_json_schema.py -v` | 09:44:23 | n/a | `79 passed` |
| `test_graph_version.py` (4 tests) | unit | `uv run pytest backend/tests/unit/core/graph/test_graph_version.py -v` | 09:54:00 | n/a | 4 `PASSED` |
| `TestSchemaMigrateAttributeUpgrade` (4 tests) | integration | `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py -n 0 -v` | 09:51:31 | testcontainers, enterprise | `4 passed in 77.85s` |
| `test_cleared_fields.py`: 16 new `migrate` cases | unit | `uv run pytest backend/tests/unit/core/schema/test_cleared_fields.py -v -p no:randomly` | 09:59:46 | n/a | `59 passed in 0.08s` |
| `test_cleared_fields_clearer.py`: 5 new tests | unit | `uv run pytest backend/tests/unit/core/schema/test_cleared_fields_clearer.py -v -p no:randomly` | 09:59:50 | n/a | `42 passed in 0.68s` |
| `test_operation_builder.py`: 12 new cases | unit | `uv run pytest backend/tests/unit/core/schema_change/test_operation_builder.py -v -p no:randomly` | 09:59:55 | n/a | `38 passed in 2.24s` |
| `test_applier.py`: 8 new cases | unit | `uv run pytest backend/tests/unit/core/schema_change/test_applier.py -v -p no:randomly` | 10:00:02 | n/a | `36 passed in 1.12s` |
| `renames/test_file_checker.py` (48 cases), `test_read_files_keeps_a_null...`, `test_migrate_on_a_node_extension_is_rejected` (3 cases) | unit | `uv run pytest backend/tests/unit/core/schema/renames/test_file_checker.py backend/tests/unit/api/test_schema_load_contract.py backend/tests/unit/core/schema/test_cleared_fields.py backend/tests/unit/core/schema/test_cleared_fields_clearer.py -v -p no:randomly` | 10:14:36 | n/a | `193 passed in 0.79s` |
| `renames/test_resolver.py` (15 tests) | unit | `uv run pytest backend/tests/unit/core/schema/renames/test_resolver.py -v` | 10:19:42 | n/a | `15 passed in 0.06s` |
| `test_cleared_fields_clearer.py`: 2 new tests for a rename through `migrate` | unit | `uv run pytest backend/tests/unit/core/schema/test_cleared_fields_clearer.py -v -p no:randomly` | 10:22:29 | n/a | `44 passed` |
| `TestSchemaMigrateWithCopiedId[check\|load]`, `TestSchemaMigrateRenameWarnings` | integration | `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py -n 0 -v -p no:randomly` | 10:34:35 | testcontainers, community | `10 passed in 74.06s` |
| `test_rebase_schema_change_records.py` (4 tests, changed by the orchestrator) | component | `env -u PREFECT_API_URL -u PREFECT_API_DATABASE_CONNECTION_URL PREFECT_HOME=<scratch> uv run pytest backend/tests/component/core/test_rebase_schema_change_records.py -n 0 -v` | 10:38:40 | testcontainers | `4 passed in 103.46s` |
| `test_schema_rename_migrate_scenarios.py` (7 classes, 26 tests) | integration | `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate_scenarios.py -n 0 -v` | 10:54:32 | testcontainers, enterprise | `26 passed in 125.04s` |
| `test_schema_rename_migrate_stored.py`: 49 tests | integration | `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate_stored.py -n 0 -v -p no:clarity` | 11:09:49 | testcontainers, enterprise | `1 failed, 49 passed in 142.07s` |
| `TestMigrateChangedOnBothBranchesMerge::test_step_02_merge_is_refused_for_the_conflict` | integration | same as the row above | fails on purpose (T061) | testcontainers, enterprise | `FAILED` |
| `test_read_schema.py` (12 cases), `test_exporter.py[BRIEF\|FULL]`, `test_variation_schemas.py[migrate_entries]`, `test_field_coverage.py` | unit | `uv run pytest backend/tests/unit/schema/export/ backend/tests/unit/schema/test_read_schema.py -v -n 4` | 11:18:46 | n/a | `107 passed` |
| `test_schema_export.py` (changed round-trip test) | functional | `env -u PREFECT_API_URL -u PREFECT_API_DATABASE_CONNECTION_URL PREFECT_HOME=<scratch> uv run pytest backend/tests/functional/api/test_schema_export.py -n 0 -v` | 11:22:23 | testcontainers, enterprise | `40 passed` |
| `TestSchemaMigrateExportRoundTrip` (whole file) | integration | `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py -n 0 -v` | 11:23:46 | testcontainers, enterprise | `16 passed` |
| Review fix 1: `test_migrate_on_an_extension_field_is_checked_apart_from_the_node_defined_in_the_same_file` (3 cases), `test_read_records_each_null[null_on_migrate_of_a_node_extension_field_is_ignored]` | unit | `uv run pytest <ids> -v -p no:randomly -n 0` | 11:56:19 | n/a | `4 passed` |
| Review fix 2: `test_inherited_field_check_reads_the_stored_generic_when_the_files_define_it` (3 cases) | unit | `uv run pytest <ids> -v -p no:randomly -n 0` | 11:57:18 | n/a | `3 passed` |
| Review fix 3: `test_migrate_entry_refuses_an_unknown_key[kind_entry\|element_entry]`, `test_unknown_key_in_a_migrate_entry_is_rejected` | unit | `uv run pytest <ids> -v -p no:randomly -n 0` | 11:59:47 | n/a | `3 passed` |
| Whole integration file, after review fix 1 | integration | `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py -n 0` | 11:54:40 | testcontainers | `16 passed in 85.84s` |

The quickstart runs of T080 (11:35 to 11:40) also gave these results:

- `renames/`: 63 passed.
- The clearer tests: 104 passed.
- The operation builder and applier tests: 74 passed.
- The export and graph version tests: 99 passed.
- `unit/core/schema/`: 739 passed.
- `unit/api/`: 203 passed.
- The three SDK test files: 117 passed.
- The three integration files: 16 passed, 26 passed, and 49 passed with 1 failed (T061).

After the review fixes, `backend/tests/unit/core` and `backend/tests/unit/api` gave 4088 passed and
10 xfailed.

Already failing on the base commit, not caused by this work: `test_cause_matrix.py` fails 277
cases when the whole file runs, and each case passes when run alone.

## Review findings

Review mode: plugin (pr-review-toolkit)

Five agents reported findings only: `code-reviewer`, `pr-test-analyzer`, `silent-failure-hunter`,
`type-design-analyzer` and `comment-analyzer`. `code-simplifier` ran after them. Its two edits
are recorded below as low findings and were discarded.

None of the agents rated a finding high. Two medium findings are FR-008 requirements that the
code does not meet, and a test script confirmed the first one. The orchestrator treated both as
high and fixed them, together with a third finding that two agents reported.

| Severity | File | Finding | Outcome |
|---|---|---|---|
| high (raised from medium) | `renames/file_checker.py`, `cleared_fields.py` | A load accepts `migrate: null` on an extension field when the same file defines that field on a node, and then clears the node field's stored entries. | Fixed in `71c7158017` |
| high (raised from medium) | `renames/file_checker.py` | When the files define a generic, the inherited-field check ignores the generic's stored fields, so it accepts `migrate` on an inherited field that the generic file leaves out. | Fixed in `fe4411bd6b`; research.md, tasks.md and `dev/knowledge/backend/schema-definitions.md` updated to match |
| medium | `migrate_entry.py` | Entries ignore unknown keys. The REST load already refuses them through the SDK write contract; only code that builds the models directly dropped them. | Fixed in `cadfda870d` (`extra="forbid"`) |
| medium | `migrate_entry.py` | `name` and `namespace` accept `""` and any characters. `{name: ""}` gets the "own name" error instead of the "needs a field" error. | Not fixed |
| medium | `migrate_entry.py`, `resolver.py`, `file_checker.py` | The rule that fills in the previous kind is coded twice, outside the entry type. | Not fixed |
| medium | `git/integrator.py:1252` | No test runs the Git import loop with a warning type the backend does not know. | Not fixed |
| medium | `renames/test_resolver.py` | No unit test shows that stored entries are never read (FR-014). | Not fixed |
| medium | `renames/test_resolver.py` | The ambiguous-match errors are tested for nodes only, not for attributes or relationships. | Not fixed |
| medium | `renames/test_resolver.py` | No test covers an attribute renamed through `migrate` on a node renamed through `id`, or the fallback when that `id` is unknown. | Not fixed |
| low | `file_checker.py` | A load with `DcimDevice` `migrate: [{namespace: Infra}]` and `InfraDevice` `state: absent` passes; the spec does not define the result. | Not fixed |
| low | `api/schema.py` | Errors are joined with `, `, but the messages already contain commas. | Not fixed |
| low | `resolver.py` | A previous kind stored as the other element type (node or generic) is reported as not found. The `_stored_kind` fallback hides an owner `id` that is unknown or names the other element type. | Not fixed |
| low | `git/integrator.py:1255` | The `renamed` message is logged at warning level; the spec calls it an information message. | Not fixed |
| low | `resolver.py` | `_PATH_TYPES` is a plain `dict`, while the guideline and the module next to it use `MappingProxyType`. | Not fixed |
| low | `resolver.py`, `cleared_fields.py`, `api/schema.py` | Type design: the frozen dataclass has mutable fields, owners are processed first only because of a `sorted` key, there are two private element types, the replaced-list and clearable fields are joined by hand, and two warning lists are joined at two call sites. | Not fixed |
| low | SDK `schema/__init__.py` | Callers narrow `SchemaWarning.type` in different ways. The public typing change belongs in an SDK changelog fragment. | Not fixed |
| low | `migrate_entry.py`, `api/schema.py`, `internal.py` | Comments: the comment on `frozen=True` gives the wrong reason; `__lt__` has no why-comment; the order comment is incomplete; the node and generic descriptions say "this schema". | Not fixed |
| low | `docs/docs/schema/migration.mdx`, `dev/knowledge/backend/schema-change-candidates.md`, `changelog/+schema-rename-migrate-sdk-upgrade.changed.md` | Docs: the duplicate-name refusal reads as load-wide but applies per owner; one sentence's clause order makes an exception unclear; the `changed` fragment opens with "Added". | Not fixed |
| low | tests | Assertions that are not exact (`in`, `!=`); tests of Pydantic behaviour; `pytest.param` instead of the dataclass pattern; the FR-003 comparison does not cover relationships; m086 is not tested on a second run or on holders that exist only on a branch. | Not fixed |
| low | `file_checker.py`, `operation_builder.py` | Simplifier: the bare-name logic is written twice, and two skip conditions read more clearly with a named variable. | Edits discarded |

## Decisions made without the user

- The review fix to the inherited-field check changed one sentence in research.md Decision 7 and
  in tasks.md T032 and T035. The branch schema is now read for every inherited generic, not only
  for generics the files do not define. FR-008 needs this, and it is still read from memory with
  no database query.
- As a side effect, a node field named like a generic field that the files mark `state: absent`
  is now accepted. It was refused before.
- The code-simplifier ran even though `git status` listed the `python_sdk` pointer. That pointer
  is expected, and `git restore` does not touch it. `python_sdk` stayed clean.
- The orchestrator fixed the component test regression from m086 (`c3110abbae`) without
  dispatching a subagent, because the change was three lines in one test file.
- T061 and T069 stay unticked so that the user decides; see "Tasks not completed".

## Next steps

1. Decide on T061: accept the merge plan's refusal and update the assertion and the spec
   documents, or change the code.
2. Decide on T069: confirm that the NumberPool warning stays out, and correct spec.md Out of
   Scope.
3. Open a bug ticket for renaming a generic's kind and one of its attributes in the same load,
   which gives inheriting nodes duplicate attributes. Renaming by `id` has the same defect.
4. T081: push `ihs-326-schema-migrate` and open its pull request against `infrahub-develop`, with
   `[IHS-326]` in the title. Add an SDK changelog fragment first.
5. T082: after that pull request merges, bump the `python_sdk` pointer, then run
   `uv run invoke backend.generate` and `uv run invoke docs.validate`.
6. Push `ifc-3738-schema-rename-migrate` and open its pull request against
   `feat-schema-rename-by-name-ifc-3718`, with `[IFC-3738]` in the title.
7. T083: run `/pre-ci`.
8. Fix the medium review findings that are still open, as you choose.
