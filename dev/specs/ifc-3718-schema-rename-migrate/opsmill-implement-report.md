# Implementation report: rename schema elements by previous name with a `migrate` block

**Status: DONE.** Every task except the manual tasks T081 to T083 is ticked. T061 and T069 were
closed after the user's decision on 2026-12-15 (see "Decisions on T061 and T069").

- Feature: IFC-3718, Infrahub work in IFC-3738, SDK work in IHS-326
- Spec directory: `dev/specs/ifc-3718-schema-rename-migrate`
- Infrahub branch: `ifc-3738-schema-rename-migrate`, base `b6c17af3f4`, head before this report
  `cadfda870d` (20 commits)
- SDK branch: `ihs-326-schema-migrate` in `python_sdk`, base `167ceb6507`, commits `ccca704381`
  and `1c684b6d` (changelog fragments, added after the review)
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

- T081, T082, T083: manual steps, not run (see "Next steps").

## Decisions on T061 and T069

The user decided both tasks on 2026-12-15.

- T061 (FR-015): the merge plan's refusal is accepted.
  - The merge without a proposed change is refused, and the default branch keeps its own lists.
  - The refusal comes from the merge plan (`ConflictDecider`), which runs before
    `RefuseEveryConflictGate`: "Schema change 'testingdog_migrate_update_and_1_more' (version 3):
    The conflict on the property 'migrate' of the kind 'TestingDog' is not resolved. Select the
    branch to keep for this conflict in a proposed change, and merge the proposed change."
  - The refusal names only the node, not the attribute, because the plan keeps one refusal per
    schema change.
  - The test's message assertion now expects this text. Research Decision 10, the spec
    Assumptions and the T061 text now name `ConflictDecider`. No production code changed.
- T069: the NumberPool warning stays out of the docs page.
  - The code refuses renaming a kind or an attribute that a number pool uses
    (`backend/infrahub/core/validators/pool/rename.py::NumberPoolRenameChecker`), and the page's
    number pool section already describes that refusal.
  - The NumberPool line is removed from spec.md Out of Scope and from the bug tickets under
    Follow-ups, and the T069 text asks for one warning.

## Decision on an empty `migrate` with an `id` or on an inherited field

CI on pull request #12032 found that the file checker refused a schema read from
`GET /api/schema` and loaded back. That read gives every element an `id` and `migrate: null`, and
lists each node's inherited attributes and relationships. The checker counted the `null` as a
stated `migrate`, so it refused the `id` on every element and the `migrate` on every inherited
field. Seven functional and integration tests that load dumped schema models failed the same way.

The user decided on 2026-12-15 that the two checks refuse only a list with entries:

- `id` with `migrate: null` or `[]` is accepted.
- `null` or `[]` on a node's inherited attribute or relationship is accepted and changes nothing.
  This replaces the FR-008 refusal of any value. The message now reads "set 'migrate' on the
  generic".

FR-008, research.md, the error contract, the docs page and the knowledge docs say this.
`test_load_schema.py::TestLoadSchemaAPI::test_schema_read_from_the_api_loads_back` loads a generic
and a node read from the API. Without the change it fails with both refusals.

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
| `TestMigrateChangedOnBothBranchesMerge::test_step_02_merge_is_refused_for_the_conflict`, with the message assertion changed after the T061 decision | integration | `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate_stored.py -k TestMigrateChangedOnBothBranchesMerge -v` | 2026-12-15T13:49:36+00:00 | testcontainers, enterprise | `3 passed, 47 deselected` |
| `test_read_schema.py` (12 cases), `test_exporter.py[BRIEF\|FULL]`, `test_variation_schemas.py[migrate_entries]`, `test_field_coverage.py` | unit | `uv run pytest backend/tests/unit/schema/export/ backend/tests/unit/schema/test_read_schema.py -v -n 4` | 11:18:46 | n/a | `107 passed` |
| `test_schema_export.py` (changed round-trip test) | functional | `env -u PREFECT_API_URL -u PREFECT_API_DATABASE_CONNECTION_URL PREFECT_HOME=<scratch> uv run pytest backend/tests/functional/api/test_schema_export.py -n 0 -v` | 11:22:23 | testcontainers, enterprise | `40 passed` |
| `TestSchemaMigrateExportRoundTrip` (whole file) | integration | `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py -n 0 -v` | 11:23:46 | testcontainers, enterprise | `16 passed` |
| Review fix 1: `test_migrate_on_an_extension_field_is_checked_apart_from_the_node_defined_in_the_same_file` (3 cases), `test_read_records_each_null[null_on_migrate_of_a_node_extension_field_is_ignored]` | unit | `uv run pytest <ids> -v -p no:randomly -n 0` | 11:56:19 | n/a | `4 passed` |
| Review fix 2: `test_inherited_field_check_reads_the_stored_generic_when_the_files_define_it` (3 cases) | unit | `uv run pytest <ids> -v -p no:randomly -n 0` | 11:57:18 | n/a | `3 passed` |
| Review fix 3: `test_migrate_entry_refuses_an_unknown_key[kind_entry\|element_entry]`, `test_unknown_key_in_a_migrate_entry_is_rejected` | unit | `uv run pytest <ids> -v -p no:randomly -n 0` | 11:59:47 | n/a | `3 passed` |
| Follow-up fixes after the report: `test_empty_name_in_a_migrate_entry_is_rejected`, `test_migrate_property.py` (data changed to valid attribute names), `test_schema_load_log_lines_*` (3 tests), 6 new resolver tests | unit | `uv run pytest backend/tests/unit/core/schema backend/tests/unit/api backend/tests/unit/git backend/tests/unit/schema -q -n 8` | 2026-12-15T13:58:15+00:00 | n/a | `2061 passed` |
| `TestSchemaMigrateAttributeUpgrade::test_step_02_migration_adds_migrate_to_stored_schema`, with a second run of m086 | integration | `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py -n 0 -v -p no:randomly` | 2026-12-15T14:46:58+00:00 | testcontainers | `16 passed` |
| `test_previous_name_marked_absent_in_the_same_load_is_refused[node\|generic\|attribute\|relationship]`, `test_previous_name_marked_absent_in_another_file_of_the_load_is_refused`; all 5 fail without the check | unit | `uv run pytest backend/tests/unit/core/schema/renames/ -q -n 0 -p no:randomly` | 2026-12-15T14:57:01+00:00 | n/a | `82 passed` |
| Whole integration file, after review fix 1 | integration | `uv run pytest backend/tests/integration/schema_lifecycle/test_schema_rename_migrate.py -n 0` | 11:54:40 | testcontainers | `16 passed in 85.84s` |

The quickstart runs of T080 (11:35 to 11:40) also gave these results:

- `renames/`: 63 passed.
- The clearer tests: 104 passed.
- The operation builder and applier tests: 74 passed.
- The export and graph version tests: 99 passed.
- `unit/core/schema/`: 739 passed.
- `unit/api/`: 203 passed.
- The three SDK test files: 117 passed.
- The three integration files: 16 passed, 26 passed, and 49 passed with 1 failed (T061, which
  passes since the T061 decision).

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
| medium | `migrate_entry.py` | `name` and `namespace` accept `""` and any characters. `{name: ""}` gets the "own name" error instead of the "needs a field" error. | Fixed in `77c6cf4632`: entries use the name patterns of nodes, namespaces, attributes and relationships |
| medium | `migrate_entry.py`, `resolver.py`, `file_checker.py` | The rule that fills in the previous kind is coded twice, outside the entry type. | Not fixed |
| medium | `git/integrator.py:1252` | No test runs the Git import loop with a warning type the backend does not know. | Fixed in `f566e8cfba` |
| medium | `renames/test_resolver.py` | No unit test shows that stored entries are never read (FR-014). | Fixed in `a764e6f1c5` |
| medium | `renames/test_resolver.py` | The ambiguous-match errors are tested for nodes only, not for attributes or relationships. | Fixed in `a764e6f1c5` |
| medium | `renames/test_resolver.py` | No test covers an attribute renamed through `migrate` on a node renamed through `id`, or the fallback when that `id` is unknown. | Fixed in `a764e6f1c5`; the fallback is now tested, and its behaviour did not change |
| low | `file_checker.py` | A load with `DcimDevice` `migrate: [{namespace: Infra}]` and `InfraDevice` `state: absent` passes; the spec does not define the result. | Refused since a cubic review flagged it; see "Cubic review" |
| low | `api/schema.py` | Errors are joined with `, `, but the messages already contain commas. | Not fixed |
| low | `resolver.py` | A previous kind stored as the other element type (node or generic) is reported as not found. The `_stored_kind` fallback hides an owner `id` that is unknown or names the other element type. | Not fixed |
| low | `git/integrator.py:1255` | The `renamed` message is logged at warning level; the spec calls it an information message. | Fixed in `f566e8cfba` |
| low | `resolver.py` | `_PATH_TYPES` is a plain `dict`, while the guideline and the module next to it use `MappingProxyType`. | Not fixed |
| low | `resolver.py`, `cleared_fields.py`, `api/schema.py` | Type design: the frozen dataclass has mutable fields, owners are processed first only because of a `sorted` key, there are two private element types, the replaced-list and clearable fields are joined by hand, and two warning lists are joined at two call sites. | Not fixed |
| low | SDK `schema/__init__.py` | Callers narrow `SchemaWarning.type` in different ways. The public typing change belongs in an SDK changelog fragment. | Changelog fragment added in SDK `1c684b6d`; the narrowing differences are not fixed |
| low | `migrate_entry.py`, `api/schema.py`, `internal.py` | Comments: the comment on `frozen=True` gives the wrong reason; `__lt__` has no why-comment; the order comment is incomplete; the node and generic descriptions say "this schema". | The `frozen=True` comment and the descriptions are fixed in `77c6cf4632` and `357cdfc62b`; the `__lt__` and order comments are not |
| low | `docs/docs/schema/migration.mdx`, `dev/knowledge/backend/schema-change-candidates.md`, `changelog/+schema-rename-migrate-sdk-upgrade.changed.md` | Docs: the duplicate-name refusal reads as load-wide but applies per owner; one sentence's clause order makes an exception unclear; the `changed` fragment opens with "Added". | The per-owner refusal and the fragment are fixed in `357cdfc62b`; the knowledge doc sentence is not |
| low | tests | Assertions that are not exact (`in`, `!=`); tests of Pydantic behaviour; `pytest.param` instead of the dataclass pattern; the FR-003 comparison does not cover relationships; m086 is not tested on a second run or on holders that exist only on a branch. | The m086 second run is tested in `de6d5c7c58`; elements that exist only on a branch are a follow-up (see "Next steps"); the rest is not fixed |
| low | `file_checker.py`, `operation_builder.py` | Simplifier: the bare-name logic is written twice, and two skip conditions read more clearly with a named variable. | Edits discarded |

## Cubic review

The user asked for local reviews with the cubic CLI (1.14.2) on 2026-12-15, with the root
`REVIEW.md` of each repository passed as instructions. Only the Infrahub repository has one.

- SDK, `ihs-326-schema-migrate` compared with `origin/infrahub-develop`: no issues.
- Infrahub, `ifc-3738-schema-rename-migrate` compared with `feat-schema-rename-by-name-ifc-3718`:
  - P0: the code needs SDK warning types that the pinned `python_sdk` commit does not define. This
    is expected until T081 and T082; the pull request cannot pass CI before the pointer bump.
  - P2: the knowledge doc and the user docs describe SDK behaviour that is not released. Same
    cause as the P0.
  - P2: a load could list a previous name in `migrate` and mark that element `state: absent`.
    The user decided to refuse it. The file checker now refuses it, and FR-008, the error
    contract, the docs page and `dev/knowledge/backend/schema-definitions.md` list the refusal.
  - P3: the changes that need agreement first (m086, the internal schema, the REST contract). They
    were part of the approved plan; name them in the pull request description.
- A cubic agent checked out the pinned commit in `python_sdk`, which detached it from
  `ihs-326-schema-migrate`. The branch kept both commits, and it is checked out again.

## Review of pull request #12032 with `REVIEW.md`

The `reviewing-pull-requests` review found no correctness bugs and eight Nits. The user decided on
2026-12-15 to fix all of them:

- `docs/docs/schema/export.mdx`: a rename that still has its `migrate` entries renames the element
  on the target, and reusing the previous name is refused.
- `docs/docs/git-integration/develop-changes.mdx`: a rename that lists the previous name in
  `migrate` does not stay on the Infrahub branch.
- `docs/docs/schema/migration.mdx`:
  - lists the refusal of an entry with an unknown key
  - adds the known limitation for the Profiles of nodes that inherit a renamed generic attribute
  - says why the same file works on every instance
- Each refusal in the file checker and the resolver, and the `migrate_not_found` warning, now says
  what to do next. The error contract lists the new texts.
- The `added` changelog fragment is split into three sentences.
- The `migrate` field descriptions name the element that lists the entries. The SDK files
  generated from them are in SDK commit bfe241ca, and `python_sdk` points at it.

## Review comments on pull requests #12032 and #1622

Aaron McCarty and cubic reviewed both pull requests on 2026-12-16. The user decided to fix every
finding except one:

- An attribute or relationship that the stored node defines itself, overriding a generic's field,
  can now be renamed with `migrate` together with the generic's field. Before, the file checker
  refused it as inherited (Aaron McCarty). `TestSchemaMigrateOverriddenField` checks that the
  node keeps its data.
- The file checker looks up a generic renamed in the same load under its previous kind, so it
  reads the generic's stored fields (Aaron McCarty).
- An entry of a node field that names a field the stored node inherits now refuses the load.
  Before, the load created the field and returned `migrate_not_found` (Aaron McCarty).
- `migrate: []` on an element with `state: absent` is accepted, like `null` (Aaron McCarty).
- `docs/docs/schema/migration.mdx` lists the relationship rename on a generic as a known
  limitation and says that two branches with different `migrate` lists conflict (Aaron McCarty).
- `dev/knowledge/backend/schema-definitions.md` describes the `id` refusal and the warning types
  correctly (cubic).
- `infrahubctl` escapes a warning type it does not know, and the SDK models check the format of
  previous names (cubic, in the SDK).
- A second local review of these commits (a review agent and the cubic CLI) found that the first
  version of the override rule also accepted a node's own field renamed onto a name the node
  inherits, and that the new resolver refusal also refused files that keep their entries after
  the rename. Both are fixed, with tests that fail without the fix.
- The inherited-field check now reads only the stored node, because a schema file defines every
  field it lists on a node. An export that holds a renamed override failed to load on a new
  instance; the export round-trip tests now load one (`MIGRATE_ENTRIES_ON_AN_OVERRIDE`).
- Not fixed: cubic reported that `migrate: null` on an extension field with `state: absent` is
  accepted. A `null` there renames nothing, and an empty `migrate` gets no handling of its own.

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
- T061 and T069 stayed unticked until the user decided them; see "Decisions on T061 and T069".

## Next steps

1. Open a follow-up ticket for internal schema migrations on branches. An internal schema
   migration, m086 included, adds its attribute on the default branch only and has no step in the
   upgrade rebase, so a schema element that exists only on a branch from before the upgrade never
   gets the attribute. A load on that branch then stores no `migrate` entries for that element,
   with no error. m004 to m038 have the same gap. The test for this case belongs with that fix.
2. Open a bug ticket for a load that writes a property with no stored row: it stores nothing and
   returns no error.
3. Open a bug ticket for renaming a generic's kind and one of its attributes in the same load,
   which gives inheriting nodes duplicate attributes. Renaming by `id` has the same defect.
4. T081: push `ihs-326-schema-migrate` and open its pull request against `infrahub-develop`, with
   `[IHS-326]` in the title. The SDK changelog fragments are in `1c684b6d`.
5. T082: after that pull request merges, bump the `python_sdk` pointer, then run
   `uv run invoke backend.generate` and `uv run invoke docs.validate`.
6. Push `ifc-3738-schema-rename-migrate` and open its pull request against
   `feat-schema-rename-by-name-ifc-3718`, with `[IFC-3738]` in the title.
7. T083: run `/pre-ci`.
8. Decide whether to fix the medium review finding that is still open: the previous-kind rule is
   coded twice.
