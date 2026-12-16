# Research: Run user checks only for the check definitions and members a proposed change affects

**Spec**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md) | **Jira**: [IFC-3720](https://opsmill.atlassian.net/browse/IFC-3720)

Sources: the [design document](https://app.notion.com/p/421228b8302581608143cac79873a3bc) (D1 to
D14), the code on this branch, `origin/develop` at the time of writing, and pull request
[#11724](https://github.com/opsmill/infrahub/pull/11724). Code locations name the module and symbol.
Paths are under `backend/infrahub/` unless stated.

The research read the code on `origin/develop`, which includes #11724. This branch is based on
`develop` at `728d8d2fc6` (2026-12-14).

## R1. What happens to check instances when a branch merges into the default branch

**Decision**: the check instance node (`CoreCheckInstance`) uses `BranchSupportType.LOCAL`, like
`CoreArtifact` and `CoreGeneratorInstance`. A merge never copies the check instances of the branch to
the default branch and never reports a conflict on them. The default branch gets its own check
instances from the post-merge selection (FR-015), as artifacts do.

**How artifacts behave today**:

- `CoreArtifact` (`core/schema/definitions/core/artifact.py::core_artifact`), `CoreGeneratorInstance`
  (`core/schema/definitions/core/generator.py::core_generator_instance`) and `CoreGraphQLQueryGroup`
  (`core/schema/definitions/core/group.py`) are `LOCAL`. Their definitions are `AWARE`.
- `SchemaBranch.process_branch_support` (`core/schema/schema_branch.py`) makes a relationship `LOCAL`
  when either end is `LOCAL`. So `CoreArtifact.object`, `CoreArtifact.definition` and the members and
  subscribers of a query group are `LOCAL` too.
- The diff queries in `core/query/diff.py` and every merge phase in `core/diff/query/bulk_merge.py`
  read only `branch_support = "aware"` (and agnostic fields). `LOCAL` vertices never enter the diff, so
  `ConflictsEnricher.add_conflicts_to_branch_diff` (`core/diff/conflicts_enricher.py`) never compares
  them and the merge never refuses them. Tests:
  `tests/component/core/diff/merge/test_branch_local_scope.py::test_local_and_aware_nodes_added_on_branch`
  and `tests/component/core/diff/diff_calculator/test_changed_nodes.py::test_branch_local_changes_are_not_listed`.
- The user documentation states the result (`docs/docs/artifacts/overview.mdx`, section "How artifacts
  reach the default branch"): each branch has its own version of an artifact, the merge does not copy
  it, and Infrahub regenerates the affected artifacts on the default branch. An artifact that existed
  on the default branch before the branch was created keeps its ID on both branches.
- `Branch.get_query_filter_path` (`core/branch/models.py`) has no case for `LOCAL` data, so a branch
  reads `LOCAL` data like `AWARE` data: its own changes, plus the default branch up to the branch point.
  This is inferred from the code, not tested here.

**Consequences for checks**:

- A proposed change run writes check instances and their query group subscriptions on the source
  branch only (FR-013). After the merge, the post-merge selection runs the affected members on the
  default branch and updates the check instances there (FR-015).
- When the default branch updates a check instance while the branch also updates it, nothing
  conflicts, because neither change is in the diff.
- A branch sees the check instances that the default branch had at its branch point, so the branch's
  member selection compares against that baseline (FR-002, FR-003). A check instance created on the
  default branch after the branch point is not visible on the branch until a rebase; R19 covers what
  that means at the upgrade.

**Alternatives considered**: `AWARE`. A merge would copy the branch's check instances, which hold the
branch's results, to the default branch. Each time both branches update the same check instance (for
example after a post-merge run on the default branch), the diff would show an attribute conflict that
a user must resolve before the merge, and no mechanism excludes or resolves such conflicts. Rejected,
and D1 already says "stored per branch, like `CoreArtifact` and `CoreGeneratorInstance`".

**Conflicts on the import attributes of a check definition**: `CoreCheckDefinition` is `AWARE`, and the
import writes `fingerprint`, `dependencies` and `dependencies_complete` on each branch from the commit
that branch imported. `conflicts_enricher.py::_IMPORT_COMPUTED_ATTRIBUTES` stops conflicts on
`fingerprint` of the other definition kinds (#11138): without `watch`, the fingerprint includes the
commit ID, so two branches with their own commits always store different values, and no person can
choose between them. The plan adds `(CoreCheckDefinition, "fingerprint")` to the list.
`dependencies` and `dependencies_complete` stay out of it, as they are for generator definitions:
they hold file paths, not commit content, and change only when the file path or the `watch` block of
the check changes. Two branches that set them differently made different changes to `.infrahub.yml`,
which is a real conflict, like one on `file_path` or `parameters`.

## R2. PR #11724 (INFP-778) and the FR-008 lock

**Finding**: #11724 merged into `develop` on 2026-12-13 as `728d8d2fc6`, as the spec now states.
Because it is already on `develop`, and this branch is based on it, no merge order between it and this
feature remains to decide.

**What #11724 changes in `proposed_change/tasks.py`**:

- `validate_artifacts_generation` (flow `artifacts-generation-validation`) is a thin wrapper. It
  validates the scope, adds tags, takes the lock and calls `_validate_artifacts_generation`.
- The member selection moved from the flow body into `_select_artifact_targets`, and a planner
  (`proposed_change/artifact_retry.py::ArtifactRunPlanner`) decides which checks to delete
  (`obsolete_check_ids`) and whether an old failure keeps the validator failed (`keeps_failure`).
- The previous validator is found with `client.filters(kind=CoreArtifactValidator,
  proposed_change__ids=..., definition__ids=...)` instead of walking `proposed_change.validations`.
- New helpers in the same module: `_validate_artifact_scope`, `_validator_passed`, `_delete_checks`,
  `_run_artifact_checks` and `_wait_for_check_run` (the shielded wait after a cancellation, so the lock
  is not released while checks still write).
- `refresh_artifacts` gained a failed-only retry path. The definition-level `DefinitionSelect` block is
  unchanged.

**The lock**:

```python
async with lock.registry.get(
    name=f"{model.proposed_change}:{model.artifact_definition.definition_id}", namespace="artifact-validation"
):
    await _validate_artifacts_generation(model=model, context=context)
```

- Taken from the lock registry (`lock.py::InfrahubLockRegistry.get`), distributed when a cache
  connection exists, with no TTL, so a second run waits.
- It covers the whole run of one definition: reading the validator and checks, planning, deleting
  checks, running the members and saving the validator.
- Only the per-definition flow takes it, so every run that reaches that flow (full pipeline, scoped
  run, failed-only retry) is serialized per proposed change and definition.

**Decision for FR-008**: the per-definition user check flow takes the same lock shape, and it is the
only flow that takes it:

```python
lock.registry.get(name=f"{proposed_change_id}:{check_definition_id}", namespace="user-check-validation")
```

- Deleting the validator of a check definition that a full run did not select also happens inside
  that flow (R14), so the pipeline flow never waits on a lock.
- It runs the member checks through `run_checks_until_drained`, which artifacts also use (moved with
  `wait_for_check_run` next to `run_checks_and_update_validator` in
  `core/validators/checks_runner.py`, because it then has two callers), so a cancelled run does not
  release the lock while member checks still write.
- A run from the UI or the API does not write to the proposed change (FR-022), so it does not take
  this lock.
- A separate namespace keeps the two kinds readable in the lock names. The IDs are UUIDs, so one
  namespace would also be safe.

**Alternatives considered**: a lock helper shared with artifacts. The pattern is one call; a helper
would add a function for one line. Not chosen.

**Difference from artifacts that stays**: #11724 keeps a failed result of a member that is not
selected and keeps the validator failed (`keeps_failure`). User checks delete it (D6, FR-006). The
spec records this under *Behavior compared with other validator types*.

## R3. Reusing the proposed change selection instead of a third copy (review finding 1)

**Finding**: on `develop`, the selection exists twice in `proposed_change/tasks.py`, once for each
kind, at two levels:

- Definition level: `refresh_artifacts` and `run_generators` each build `DefinitionSelect`
  (`core/regeneration/models.py`) from `query_changed`, `definition_changed`, `transform_changed`
  (`core/regeneration/predicates.py`) and `MODIFIED_KINDS`, computed from
  `InfrahubGraphQLQueryAnalyzer(...).query_report.impacted_models` and
  `SchemaProfileExpander(...).expand(get_modified_kinds(...))`.
- Member level: `_select_artifact_targets` (artifacts, after #11724) and the body of
  `request_generator_definition_check` (generators) each run `get_diff_summary_cache`,
  `FieldLevelImpactResolver.resolve` (`core/regeneration/impact.py`), compute "every member" from the
  three predicates, then call `should_render_artifact` or `run_generator`
  (`core/regeneration/members.py`), which contain the same logic under two names.

**Decision**: extract each level into one component in `core/regeneration/`, used by artifacts and
user checks in this feature:

- `DefinitionChangeSelector` (new, `core/regeneration/definition_selection.py`): takes one definition
  (any `RegenerationDefinition`) and the impacted kinds of its query, and returns
  `DefinitionSelection(flags: DefinitionSelect, reasons: list[RegenerationTrigger])`. The diff summary,
  the branch diff, the schema expander and the branch are constructor arguments. A change to a kind
  that the query reads sets `MODIFIED_KINDS` and adds no reason; the query, definition and file
  predicates each add their trigger. `refresh_artifacts` and the user
  check pipeline flow call it to select definitions. The per-definition flows of both kinds call it
  again to decide "every member", as `_select_artifact_targets` recomputes the predicates today,
  because the artifact request does not carry the selection and the failed-only retry skips
  `refresh_artifacts`.
- `MemberSelector` (new, `core/regeneration/member_selection.py`): takes the inputs that
  `FieldLevelImpactResolver.resolve` needs (the diff summary, the query branch, the subscriber kind,
  the query report) plus the definition selection, the existing subscribers by member, the
  subscribers that belong to at least one group (R10) and the member IDs. It returns a `MemberSelection` with one `MemberDecision(member_id, runs, reason)` for each member
  and the counts by reason. `_select_artifact_targets` and the user check definition flow call it. The
  reasons are what FR-024 needs.
- `should_render_artifact` and `run_generator` become one function, `member_run_reason`, that returns
  a `MemberRunReason`, including `NOT_IMPACTED`. Its callers are `MemberSelector`,
  `definition_selector/base.py` subclasses (`ArtifactSelector`, `GeneratorSelector`, `CheckSelector`)
  and `proposed_change/tasks.py::request_generator_definition_check`.
- The generator copies (`run_generators`, `request_generator_definition_check`) are not moved onto the
  two components in this feature. They work today, and `component-design.md` says not to refactor
  nearby code in an unrelated change. A follow-up ticket moves them.

**Rationale**: two callers (artifacts and checks) justify the extraction under constitution VII, and
SC-003 ("a check runs for the same members as an artifact definition would regenerate") is then true
by construction, because both kinds call the same code.

**Alternatives considered**: calling `_select_artifact_targets` from the check flow. It is private,
takes an artifact request model, and returns artifact targets. Rejected.

## R4. Post-merge selective regeneration: every place that names the two kinds (review finding 2)

The post-merge code knows two kinds. Each place below gains the check kind.

| Place | What names the kinds or assumes a target group today | Change |
|---|---|---|
| `core/merge/selective_regen/models.py` | `DefinitionModel` and `RegenerationRequest` unions; `LoadedDefinition.group_id: str` | add `CheckDefinitionModel` and `RequestCheckDefinitionRun`; `group_id: str \| None` |
| `core/merge/selective_regen/gate.py::DefinitionGate.evaluate` | `group_id: str` | `group_id: str \| None`; with `None`, skip the target group checks |
| `core/merge/selective_regen/definition_selector/base.py::DefinitionSelectorBase.select` | skips a definition with no members to render; maps subscribers by member; applies `forced_repositories` to every kind; `candidate_triggers` is a fixed list; `_should_render(subscriber_id, regenerate_all_members, impacted)` | an explicit branch for a definition without a target group, before `_map_subscribers_by_member`: selected by the gate or a forced trigger (such as `dependency_closure_trigger`), and a selected one gives a request with no members; `forced_repositories` applies only when `follows_repository_fallback` is set (R5); a hook for extra per-definition triggers, which `CheckSelector` uses for `DEFINITION_MISSING_FINGERPRINT`; `_should_render` gains a `subscribed` input (R10) |
| `core/merge/selective_regen/participant.py::CascadeParticipant` | keeps the selector private (`_selector`) | a public read-only property for `follows_repository_fallback`, which `_plan` reads |
| `core/merge/selective_regen/orchestrator.py::build_merge_selective_regeneration` | participant list `[CascadeSource(GeneratorSelector), CascadeTerminal(ArtifactSelector)]` | add `CascadeTerminal(CheckSelector)` |
| `core/merge/selective_regen/orchestrator.py::MergeSelectiveRegeneration._plan` | passes every definition to the missing-fingerprint fallback | pass only participants whose selector sets `follows_repository_fallback` (R5) |
| `core/merge/selective_regen/definition_selector/` | `ArtifactSelector`, `GeneratorSelector` | new `CheckSelector` (`check_selector.py`) |
| `core/merge/regeneration_dispatcher.py::submit_full_regeneration` | the two `TRIGGER_*` workflows; docstring | add `TRIGGER_CHECK_DEFINITION_RUN` |
| `core/merge/regeneration_dispatcher.py::PostMergeRegenerationDispatcher.dispatch_requests` | `generator_runs`, `artifact_generates` parameters | add `check_runs` |
| `core/merge/regeneration_dispatcher.py::_owned`, `_join_requests` | exhaustive `match` with `assert_never`; `_owned` reads the repository ID of each request | add the check case; `RequestCheckDefinitionRun` carries `repository_id` |
| `core/merge/regeneration_barrier.py::_candidates_by_identifier` | joins `held.artifact_definitions` and `held.generator_definitions` | add `held.check_definitions` |
| `core/merge/regeneration_release.py::HeldDefinitionSource`, `HeldDefinitionResolver` | `artifact_requests`, `generator_requests`; constructor takes two selectors | add `check_requests` and `check_selector` |
| `core/merge/regeneration_release.py::HeldRegenerationReleaser.release` | reads the two held tuples; builds the `unresolved` set from both; narrowing fields as text; in `terminals` mode, `submit_repository_regeneration(scope="terminals")` already submits every terminal; `_release_repository`; log line "Regenerating every artifact definition of the repository" | add checks to the held tuples, to `unresolved` and to `_release_repository` (narrowing field `target_members`); in `terminals` mode, held check items are not sent one by one, because the terminal regeneration already submits `TRIGGER_CHECK_DEFINITION_RUN`; the log line names artifact and check definitions |
| `core/merge/builder.py::build_held_regeneration_releaser` | builds two selectors | builds `CheckSelector` too |
| `git/writeback/models.py::HeldRegeneration` | fields `artifact_definitions`, `generator_definitions`; methods `is_empty`, `with_hold`, `lease_window`, `without_window`; `format: Literal[1]` | add `check_definitions`; see R6 for the format |
| `git/writeback/models.py::ReleaseLease` | same two fields; `over`, `window` | add `check_definitions` |
| `git/writeback/models.py::_cleaned_expired_leases` | `_still_named` once per field | add the check field |
| `git/writeback/models.py::HeldItem`, `HeldWiden` docstrings | "artifact or generator definition"; `terminals` "covers the artifact definitions only" | name check definitions; `terminals` covers artifact and check definitions |
| `git/writeback/abandoner.py` | log text "artifact and generator definitions" | add check definitions |
| `core/regeneration/models.py::RegenerationReason`, `RegenerationDefinition` docstring | `MISSING_FINGERPRINT` text "regenerating every definition of the repository" | add `DEFINITION_MISSING_FINGERPRINT` (R5) |
| `config.py` `selective_execution_after_merge` | description names generators and artifact definitions | add check definitions; regenerate the configuration reference |
| `core/branch/tasks.py::post_process_branch_merge` | blanket regeneration when the setting is off | covered through `submit_full_regeneration` |
| `workflows/catalogue.py` | the four artifact and generator workflows | add `TRIGGER_CHECK_DEFINITION_RUN`, `REQUEST_CHECK_DEFINITION_RUN` |

Places that need no change: `impacted.py`, `generator_output.py` (cascade source
only), `git/writeback/service.py`, `store.py`, `ports.py`, `factory.py`, `FullRegenerationReason`
and the merge trigger in `branch/triggers.py`.

`CheckSelector` sets `subscriber_kind = InfrahubKind.CHECKINSTANCE`,
`workflow = REQUEST_CHECK_DEFINITION_RUN`, `full_regeneration_workflow =
TRIGGER_CHECK_DEFINITION_RUN` and `follows_repository_fallback = False`. It consolidates requests by
joining `target_members` (an empty list means every member), as `GeneratorSelector.consolidate` does,
and its `full_regeneration_parameters` pass `source=CheckDefinitionRunSource.MERGE`, as the generator
selector passes its source. `CheckDefinitionModel` carries `query_payload`, which
`DefinitionSelectorBase.select` passes to `impacted_resolver.analyze`.

Because checks are a cascade terminal, the generator cascade
(`PostMergeRegenerationDispatcher._run_cascade`) selects checks again from the nodes that generators
wrote, with no change to the cascade code.

## R5. Missing fingerprint after a merge (review finding 3, FR-004)

**Finding**: `core/merge/selective_regen/fallbacks.py::repositories_forcing_full_regeneration` maps
the repository of every definition with `fingerprint is None` to a `MISSING_FINGERPRINT` trigger,
whatever its kind. `MergeSelectiveRegeneration._plan` passes it every definition of every
participant, and passes the one result to every participant. `DefinitionSelectorBase.select` applies
`forced_repositories.get(definition.repository_id)` to every definition, of every kind, with
`regenerate_all_members=True`.

**Decision**:

- `DefinitionSelectorBase` gains a class attribute `follows_repository_fallback: ClassVar[bool]`.
  `ArtifactSelector` and `GeneratorSelector` set it to `True`; `CheckSelector` sets it to `False`.
- `_plan` passes to `repositories_forcing_full_regeneration` only the definitions of participants
  with the attribute set, which it reads through a public property of `CascadeParticipant`. For
  artifact definitions and generators, the input and the result are the same as today.
- `select` reads the attribute before it looks up `forced_repositories`, so an artifact definition or
  generator without a fingerprint does not force the check definitions of its repository.
- `CheckSelector` adds a per-definition trigger, the same way as `dependency_closure_trigger`: a check
  definition with no fingerprint is selected with every member, reason
  `RegenerationReason.DEFINITION_MISSING_FINGERPRINT` ("has no fingerprint, every member of this
  definition runs").

The spec does not state the second case (an artifact definition or generator without a fingerprint
and the check definitions of its repository). The plan follows the reason in the spec's clarification
("a definition with a fingerprint is already selected when its own code changes, so running it adds
no safety"). The owner confirmed this on 2026-12-14.

In practice, a check definition without a fingerprint also has `dependencies=None`, so
`dependency_closure_trigger` (`DEPENDENCIES_NULL`) already forces every member of it;
`DEFINITION_MISSING_FINGERPRINT` gives the task log a clearer reason. Until the first import on the
default branch after the upgrade, every check definition there is in that state, so every merge runs
every member of every check definition of the repositories not yet imported. That matches FR-004,
and the release notes state it.

**Alternatives considered**: filtering by kind inside `repositories_forcing_full_regeneration`. That
puts knowledge of the participants into a function that is generic today. Rejected.

## R6. Stored format of held regeneration (review finding 2)

**Finding**: the versioned field is `HeldRegeneration.format: Literal[1] = 1`
(`git/writeback/models.py`). `ReleaseLease` has no version field; it is stored inside
`HeldRegeneration.release_leases`, so the format of `HeldRegeneration` covers it. The value is the
JSON attribute `delivery_held_regeneration` of the repository on the default branch, written and read
only by `git/writeback/store.py::WritebackIntentStore`. A value that fails validation raises
`DeliveryStateUnreadableError`. The models ignore unknown keys.

**Decision**: add `check_definitions: tuple[HeldItem, ...] = ()` to `HeldRegeneration` and
`ReleaseLease`, change the field to `format: Literal[1, 2] = 2`, and read format 1 as format 2 with no
held check definitions (a `model_validator(mode="before")` that sets the format). Every write stores
format 2.

**Rationale**: `dev/knowledge/backend/git-push-queue.md` says the field exists "for a later change of
their shape". Keeping format 1 with a default would let a process that runs the previous release read
a format-2 value, drop `check_definitions` without an error and save the value again, so held check
runs would be lost without any log. With format 2, that process raises `DeliveryStateUnreadableError`,
which names the repository. Mixed versions only exist during an upgrade, when all workers restart.

**Alternatives considered**: `Literal[2]` only, which makes every stored format-1 value unreadable
after the upgrade and fails deliveries. Rejected.

`NarrowedHoldCache` (`core/merge/regeneration_barrier.py`) stores narrowed requests as JSON keyed by
repository, hold sequence and definition ID, without the kind. It needs no change:
`HeldRegenerationReleaser._narrowed_request` reads it back with the model of the unnarrowed request,
which comes from the selector of the field the item came from.

## R7. Check fingerprint (review finding 4, FR-019)

**Decision**: `git/fingerprint/composer.py` gains `compose_check_definition(self, inputs:
CheckDefinitionFingerprintInput)`, following `compose_generator_definition`. The input is a
`kw_only` frozen dataclass shaped like `GeneratorDefinitionFingerprintInput` (dependencies as a tuple,
the canonical path check in `__post_init__`), with the inputs that apply to checks, plus the timeout:

- name, as the registry key only (not hashed, as for generators); the query fingerprint (the query
  name resolves through the same-import registry);
- the dependencies as (path, blob SHA) pairs through `GitBlobResolver`, and `dependencies_complete`;
- `watch`, `parameters`, the canonical `file_path`, `class_name`, `target_group_id`;
- `timeout` (new compared with generators);
- the commit ID through `fold_commit_id(watch_required=True)` when the closure is incomplete, the query
  fingerprint is not resolved, or there is no `watch` block.

`convert_query_response` is a generator attribute that checks do not have, so it is not an input.

The import builds the dependency closure in `git/integrator.py::_build_python_check_definitions`, as
`_build_generator_definitions` does. This needs the check config in the closure builder
(`git/closure_builder/protocols.py::TransformConfig`, `python_closure.py::PythonClosure::supports`
accepts only transform and generator configs today) and a pair type that carries the check's `watch`
block and closure into `ObjectImportPlan.check_definitions`. The fingerprint is composed in
`_apply_python_check_definitions`, before `check.query` is replaced by the query node ID, as
`_apply_generator_definitions` composes before it resolves references; the composer comes from
`apply_import_plan`. `create_python_check_definition` and `update_python_check_definition` store
`dependencies`, `dependencies_complete` and `fingerprint`, and `compare_python_check_definition` also
compares them, so a changed fingerprint updates the definition. `git/fingerprint/registry.py::FingerprintKind`
gains `CHECK_DEFINITION`.

**Finding**: the SDK at the current pointer, `80d5153d` (the same as `develop`'s), already has `watch`
on `InfrahubCheckDefinitionConfig` and the editor warning when it is missing (`REQUIRE_WATCH_JSON_SCHEMA`, commits `faf224b3` and `71e197c7`). The backend never reads it.
So the SDK pull request needs the subscriber registration (R10), not `watch` support. It also carries
the regenerated SDK protocols and schema files, because `uv run invoke backend.generate` writes
`python_sdk/infrahub_sdk/protocols.py` and `python_sdk/infrahub_sdk/schema/generated/`, and the
`validate-generated` CI job checks them.

**Finding**: `CoreCheckDefinition` also needs `dependencies_complete` (the spec's Key Entities now say
"whether that list is complete"), because the shared predicates (`RegenerationDefinition` protocol in `core/regeneration/models.py`)
and `dependency_closure_trigger` read it. It is optional, like the others.

## R8. Flows for the default branch (FR-015, FR-016, FR-017) and for runs from the UI or API (FR-020) (review finding 5)

**Decision**: two new flows in `checks/tasks.py` (new package `infrahub/checks/`). Both are
`WorkflowType.CORE`, like `REQUEST_GENERATOR_DEFINITION_RUN` and `TRIGGER_ARTIFACT_DEFINITION_GENERATE`
(`TRIGGER_GENERATOR_DEFINITION_RUN` is INTERNAL). They run no user code, so USER does not fit, and
unlike INTERNAL flows, CORE flows get the `infrahub.app` namespace tag
(`workflows/models.py::WorkflowDefinition.get_tags`):

- `REQUEST_CHECK_DEFINITION_RUN` (`request-check-definition-run`, flow
  `request_check_definition_run(model: RequestCheckDefinitionRun)`): runs one check definition on one
  branch for every member or for `target_members`. It:
  1. loads the member IDs of the target group and the existing check instances of the definition;
  2. under the lock `check-instance.<branch>:<definition id>`, loads the check instances again and
     creates the missing ones in one batch, so a UI run and a pipeline run on the same branch never
     create two instances for one member;
  3. in the same lock, and only when `target_members` is empty (FR-014, following
     `RequestArtifactDefinitionGenerate.evaluates_every_member`), deletes the check instances of
     members that left the target group, the instances that no longer match the definition (R9) and
     the duplicates described below. This flow is the only one that deletes check instances; a
     proposed change never does;
  4. runs each member through `GIT_REPOSITORY_USER_CHECK_RUN`, with the reason `REQUESTED` for a member
     named in `target_members` and `EVERY_MEMBER` otherwise;
  5. returns a `CheckDefinitionRunSummary` (counts).

  The lock order is always `user-check-validation` before `check-instance`, and this flow takes only
  `check-instance`, so the two flows cannot deadlock. Branch names cannot contain `:`
  (`Branch.validate_branch_name`), so the lock names are unambiguous. One instance per member relies on
  this lock; the schema has no uniqueness constraint for it.

  The lock does not cover a rebase. When the branch and the default branch each create an instance
  for the same member, a rebase can leave the branch with both (its own `LOCAL` instance and the
  default branch's). The check instance store therefore detects more than one instance for a member,
  always keeps the same one (the most recently updated, with the lowest ID breaking a tie), and in a
  run over every member of `REQUEST_CHECK_DEFINITION_RUN` deletes the others; a narrowed run and a
  proposed change use the kept one and delete nothing. These steps (load, create the missing ones,
  resolve duplicates, delete the obsolete ones) live in one component in `checks/`,
  `checks/instances.py::CheckInstanceStore`, that `REQUEST_CHECK_DEFINITION_RUN` and the proposed
  change definition flow both use. The proposed change definition flow calls it only to create the
  missing instances.

  The member IDs come from the group's `members` relationship only. The members that run are then
  loaded in one request with the attribute values that `definition.parameters` reads, so the variables
  are built with `member.extract(params=definition.parameters.value)` as today.

  Node IDs in `target_members` that are not members of the target group are ignored, as
  `request_generator_definition_run` ignores them. Callers: the run mutation, the import,
  `CheckSelector` and the held regeneration release.
- `TRIGGER_CHECK_DEFINITION_RUN` (`trigger-check-definition-run`): runs every check definition of a
  branch by submitting `REQUEST_CHECK_DEFINITION_RUN` once per definition that has a query (a
  definition without one is skipped with a log line, R9). Its parameters are
  `branch`, `source`, and `include_repository_ids` and `exclude_repository_ids` defaulting to `None`,
  because `_repository_filters` leaves out empty lists. It filters with
  `core/regeneration/definitions.py::selects_repository`. Used by `submit_full_regeneration` and the
  `terminals` widening.

**Changes to `run_user_check` and `UserCheckData`** (`git/tasks.py`, `git/models.py`), so that one
flow executes checks for every caller:

- `validator_id`, `validator_execution_id`, `check_execution_id`, `proposed_change` and `branch_diff`
  are removed. A new optional field `validation: UserCheckValidation | None` holds
  `proposed_change_id` and `validator_id`, and is set only for a run in a proposed change. Without
  it, the flow writes the check instance only and does not call `StoredUserCheckQuery`.
  `CheckRepositoryImportStatus` and `CheckRepositoryMergeConflicts` keep their required
  `validator_id`, `validator_execution_id` and `check_execution_id`.
- New fields: `check_instance_id: str | None` (empty only on a branch that is not rebased, R19) and
  `run_reason: MemberRunReason`.
- `add_tags(nodes=...)` renders one related-node tag per ID, so the flow passes the check instance ID
  and, when there is one, the proposed change ID, leaving out `None`. The task then appears on the
  Tasks tab of the check instance and of the proposed change.
- The check instance is `LOCAL`, so the flow writes it with `branch=model.branch_name`.
  `CoreStandardCheck` is `AGNOSTIC` and stays on the default-branch client, as today.
- When the check instance no longer exists (a run over every member deleted it while this member
  ran), the flow logs it and does not write the instance. When the instance was deleted before the
  check query ran, the query cannot subscribe it, so the check fails and the flow returns `FAILURE`;
  when it was deleted after the query ran, the flow returns the check's own conclusion.
- `execute_python_check` gains a `check_instance_id` parameter and sets `check.check_instance` after it
  builds the check. `run()` calls `collect_data()` only when no data is passed, which is the case here,
  so the subscription is registered.
- The flow keeps `WorkflowType.USER`, because it runs user code.

**Import triggers (FR-016, FR-017)**: `_apply_python_check_definitions` returns, for each created or
updated definition, why it changed. When the import runs on the default branch, the import submits
`REQUEST_CHECK_DEFINITION_RUN` with no `target_members` for each definition that:

- was created;
- changed its query, file path, class name, parameters, timeout, targets, dependencies or
  fingerprint;
- had no fingerprint before this import (first fingerprint, FR-017).

The task log of the import records the reason for each. On other branches it submits nothing (D5).
The submission happens in `git/integrator.py::InfrahubRepository::apply_import_plan`, after the import
succeeded, through `get_workflow()`. A definition without a query starts nothing and gets one log line
(R9). `compare_python_check_definition` returns a `bool`, so the reasons are computed in the loop over
definitions present in both, where the first fingerprint is `existing_check.fingerprint.value is None`.

For a check definition without `watch`, the fingerprint includes the commit ID, so every import on
the default branch that brings a new commit runs every member of it. Artifact definitions without
`watch` behave the same way today.

**Difference from the design**: D3 runs a check definition "when the definition is created or
updated", as the artifact definition mutation does (`graphql/mutations/artifact_definition.py` submits
regeneration on every create and update, on every branch). The spec (FR-016) limits this to a
repository import on the default branch, and the plan follows the spec, so the D5 branch rule lives in
one place. A check definition created or edited through the API or the UI does not start a run; it
has no fingerprint, so proposed changes run every member of it (D13).

## R9. Global checks (review finding 6)

A check definition without `targets` has no members, so the member selection does not apply.

- Check instance: one per check definition and branch, with no `object` peer.
- Proposed change: the definition-level selection (`DefinitionChangeSelector`) decides alone. The
  global check runs when it is selected, or when it has no check instance on the source branch
  (FR-003). `MemberSelector` is not called.
- Post-merge: `DefinitionSelectorBase.select` needs an explicit branch for a definition with no target
  group, before `_map_subscribers_by_member` (R4). Without it, `_fetch_member_ids` returns an empty
  list, nothing is rendered and the definition is skipped. In that branch the gate or a forced trigger
  decides, and a selected definition gives a request with no members. `DefinitionGate.evaluate` (`core/merge/selective_regen/gate.py`) already selects from the
  query, the definition and the kinds the query reads; with no target group, its group membership test
  is false and nothing else changes. Verified in the code.
- Cleanup in a proposed change (FR-006, FR-007): a selected global check always runs its one check
  instance, so the case "selected but no member runs" cannot happen for it. A global check that is not
  selected loses its validator, as a targeted one does.
- Task log (FR-024): the definition flow records a `MemberDecision` for the global check instance too,
  with a member reason: `NO_CHECK_INSTANCE` when it has no check instance, `EVERY_MEMBER` when the
  query, the definition or a file it depends on changed, `IMPACTED` when only a kind that its query
  reads changed, and `NOT_IMPACTED` otherwise. The task of the run and the counts ("1 member ran")
  then have the same shape as for a targeted check.
- Run action (FR-020): the mutation ignores `nodes`, and the Run button runs at once with no choice of
  members (R16).
- Held regeneration and narrowed requests: a global check never has `target_members`, so the release
  always runs it whole.
- `REQUEST_CHECK_DEFINITION_RUN` and the proposed change flow build one `UserCheckData` with no
  variables, as `trigger_repository_user_checks_definitions` does today.
- The query of a global check still registers the check instance as a subscriber, so all check
  instances have the same shape. The selection of a global check does not read the subscription.

**A check definition that changes between targeted and global**: when an import adds or removes
`targets`, the existing check instances no longer match the definition:

- Targeted to global: the instances of the former members remain, with an `object` peer.
- Global to targeted: the global instance remains, with no `object` peer.

The change of `targets` is a definition change, so every member runs (FR-001) and the run counts as a
run over every member. `REQUEST_CHECK_DEFINITION_RUN` therefore deletes, in a run over every member,
every check instance that does not match the current shape: instances with an `object` peer for a
global check, and the instance without one for a targeted check, in addition to the instances of
members that left the target group (FR-014). In a proposed change, the results of those instances are
not selected, so the full run deletes them (FR-006).

**Check definitions without a query** (owner decision, 2026-12-14): the schema makes
`CoreCheckDefinition.query` optional, while the import always sets it from the class's `query`
attribute, and the SDK refuses a check class without a query (`InfrahubCheck.__init__` raises
`ValueError("A query must be provided")`). Only a definition created through the API or the UI can lack
the relationship, and it still runs, because a check run reads the query from the Python class.

The shared code cannot take such a definition: the `RegenerationDefinition` protocol declares
`query_id: str` and `query_name: str`, `query_changed` reads `query_id`, and
`DefinitionSelectorBase.select` always calls `impacted_resolver.analyze(query_payload=...)`. So:

- In a proposed change, the loader (`GATHER_CHECK_DEFINITIONS` and its parse function) splits the
  definitions: a definition with a query becomes a `CheckDefinitionModel` with required query fields,
  and a definition without one becomes a `QuerylessCheckDefinition` (ID, name, repository, target
  group) that skips the shared selection. The pipeline flow always selects it with the definition
  reason `RegenerationReason.NO_QUERY`, and the definition flow runs every member with the member
  reason `EVERY_MEMBER` and the detail "the check definition has no query" (`NO_CHECK_INSTANCE` or
  `NO_SUBSCRIPTION` for a member without a check instance or without a subscription).
- After a merge and after an import, such a definition runs nothing: `CheckSelector.load_definitions`,
  `TRIGGER_CHECK_DEFINITION_RUN` and the import leave it out and log one line for it. It never gets a
  fingerprint or a baseline, so FR-004 and FR-018 already make every proposed change run every member
  of it, and a default-branch run would bring no reduction. `CheckSelector` needs no `select` override
  and `HeldDefinitionResolver` needs no change. The spec's FR-004 states this exception.

The protocol does not change.

## R10. Subscriber registration in the SDK (FR-012)

**Decision**: in `python_sdk/infrahub_sdk/checks.py`, `InfrahubCheck` gains an attribute
`check_instance: str | None`, set to `None` by the base class. When it is set, `collect_data` calls
`query_gql_query(..., update_group=True, subscribers=[check_instance])`, as
`InfrahubGenerator.collect_data` does with `generator_instance`. When it is not set (for example
`infrahubctl check`), nothing changes.

`git/integrator.py::InfrahubRepository.execute_python_check` sets the attribute after it builds the
check, instead of passing a constructor argument. A user check class that overrides `__init__` with a
fixed parameter list would fail with `TypeError` on a new keyword argument; no fixture repository has
such a class, so the tests would not catch it. This differs from the backend rule "configure at
construction" in `component-design.md`; the rule applies to backend components, and here the class is
user code that the SDK must keep working.

**User checks that override `collect_data`**: such a check never registers its subscription, so data
changes could never select its members. This also happens when a registration fails, because
`api/query.py` submits `GRAPHQL_QUERY_GROUP_UPDATE` (`groups/tasks.py::update_graphql_query_group`) as
a separate flow. The selection treats a check instance without a subscription as missing
(`MemberRunReason.NO_SUBSCRIPTION`), the same way as a member without a check instance:

- How it is known: every node has the `subscriber_of_groups` relationship (`SchemaBranch.add_groups`).
  The flows already load the check instances of the definitions with
  `client.filters(kind=CoreCheckInstance, definition__ids=[...])`; they add `subscriber_of_groups` to
  its `include`. This tests "subscriber of any group", not of a query group specifically, which is
  enough, because only query groups subscribe check instances. The cost is one relationship read per
  instance inside a query that runs anyway.
  `core/query_group/subscribers.py::fetch_subscriber_refs` cannot answer it, because it starts from
  changed members.
- Proposed change: the pipeline flow adds the definition-level reason "has members without a
  subscription", so such a definition runs even when the branch changes nothing it depends on, and
  `MemberSelector` runs those members.
- After a merge: `_should_render` gains a `subscribed` input, so an unsubscribed member runs when its
  check definition is selected. A merge that does not select the definition runs nothing for it, as
  FR-018 states for definitions without check instances.
- The documentation states that a check that overrides `collect_data` must pass `update_group` and
  `subscribers` itself.

The SDK pull request targets `infrahub-develop` of `opsmill/infrahub-sdk-python`. While both pull
requests are open, this repository points `python_sdk` at the pushed head of the SDK branch (plan.md,
"Integration and merge order"); before the backend pull request merges, the pointer moves from
`80d5153d` to the merge commit of the SDK pull request on `infrahub-develop`.

## R11. Linking a result to its check instance (review finding 7, FR-010)

**Decision**: `CoreStandardCheck` gains an optional Text attribute `check_instance_id`.

**Rationale**: `CoreStandardCheck` is `AGNOSTIC` and the check instance is `LOCAL` on the source
branch. A relationship between them would be `LOCAL` (R1) and would be written on the branch of the
SDK client that saves the result. The result is read from the proposed change, so the reference must
be readable from any branch. The two existing checks that point to a `LOCAL` record already store an
ID attribute: `CoreArtifactCheck.artifact_id` and `CoreGeneratorCheck.instance`
(`core/schema/definitions/core/propose_change_validator.py`).

The lookup (`git/graphql_queries.py`) becomes two queries in one request: by
`validator__ids` and `check_instance_id__value`; when nothing is found, by `validator__ids`,
`name__value` and `check_instance_id__isnull: true` (D7). A re-run updates `message`, `conclusion`,
`severity`, `created_at` and sets `check_instance_id` on a result found by label.

Two members with the same display label could both find the same result from before the upgrade,
because member runs execute at the same time, and one result would be lost. So the proposed change
definition flow matches the results without `check_instance_id` to members before the member runs
start: a result whose label belongs to exactly one member that runs gets that member's
`check_instance_id` set; any other result without `check_instance_id` is deleted with the other
results the full run does not keep (FR-006). The label fallback in the lookup then only serves a run
that did not go through that flow.

**Alternatives considered**: a relationship. Rejected for the branch reason above.

## R12. Permission check of the run mutation (review finding 8)

**Finding**: the GraphQL analyzer (`graphql/analyzer.py::_get_model_name`) maps a mutation to a kind
only when its name ends in `Create`, `Delete`, `Update` or `Upsert`. `CoreGeneratorDefinitionRun`
therefore gets no object permission check, and neither would `CoreCheckDefinitionRun`.

**Decision**: `CheckDefinitionRequestRun.mutate` (`graphql/mutations/check_definition.py`) checks the
object permission explicitly, as `api/artifact.py::generate_artifact` does:
`ObjectPermission(namespace="Core", name="CheckInstance", action=CREATE and UPDATE,
decision=ALLOW_DEFAULT on the default or global branch, otherwise ALLOW_OTHER)` through
`graphql_context.active_permissions.raise_for_permissions(permissions=[...])`. Like `generate_artifact`:

- the permission check runs first, before the definition is loaded, so an account without
  permission cannot learn which definitions exist from the error;
- the definition is then resolved with `get_one_by_id_or_default_filter`, so `id` accepts the ID or
  the name, which an external CI pipeline knows (the generator mutation accepts only an ID through
  `NodeManager.get_one`);
- the run uses the default workflow priority, not `WorkflowPriority.HIGH` as the generator mutation
  does, so the member runs of a large run started by a CI pipeline can still be shed under load.

The branch status check that `generate_artifact` runs is not repeated: the GraphQL middleware
`graphql/middleware.py::raise_on_mutation_for_branch_status` already applies it to every mutation.

**Finding to report**: the GraphQL checker chain (`graphql/api/dependencies.py`) also runs
`DefaultBranchPermissionChecker`, which requires the global permission `edit_default_branch` for any
mutation on the default branch. A run on the default branch through the mutation therefore needs that
permission in addition to the one in FR-020. Generator runs have the same requirement. The artifact
REST endpoint does not, because it is REST.

## R13. Separate retries for User checks and Repository checks (review finding 9, FR-023)

**Finding**:

- `run_proposed_change_pipeline` handles `CheckType.REPOSITORY` and `CheckType.USER` in one branch
  that submits `REQUEST_PROPOSED_CHANGE_REPOSITORY_CHECKS`, and `repository_checks` always submits both
  `GIT_REPOSITORY_INTERNAL_CHECKS_TRIGGER` and `GIT_REPOSITORY_USER_CHECKS_TRIGGER` for each
  repository.
- Before it reads `check_type`, `run_proposed_change_pipeline` returns early when a repository has
  merge conflicts, after it submits internal checks for every repository.

**Decision**:

- `RequestProposedChangeRepositoryChecks` gains `run_internal_checks: bool` and
  `run_user_checks: bool` (both required, so every caller states them). The pipeline sets
  `(True, False)` for `REPOSITORY`, `(False, True)` for `USER`, and `run_generators` sets
  `(True, True)` for `ALL`. `repository_checks` guards each submission with its flag.
- The early return on merge conflicts runs before the code reads `check_type`, so it serves every
  retry type. Owner decision, 2026-12-14: for `USER` it starts nothing and logs that user checks cannot
  run while a repository has merge conflicts, which is what a User retry does today apart from the
  internal checks. Every other `check_type` (`ALL`, `REPOSITORY`, `ARTIFACT`, `GENERATOR`, `DATA`,
  `SCHEMA`, `TEST`) keeps submitting internal checks as today.

**Interaction with PR #11868** (open, INFP-778, "retry failed checks from the CI Pipeline tab"): it
replaces the charts of the Checks tab with a "CI Pipeline" tab that groups validators under
Artifacts, Generators, User-defined checks and System checks, each with a "Run all" action. It
encodes today's coupling in three places, which the split changes:

- `frontend/app/src/entities/diff/domain/rules/check.ts::checkTypesRunBy` returns `["USER",
  "REPOSITORY"]` for either type, and the tab marks both groups busy while either runs;
- `dev/guidelines/checks-pipeline.md` gains the rule "Send `check_type: USER` or
  `check_type: REPOSITORY`, never both", because both requests run the same workflow;
- its tests assert that pairing.

Whichever of the two pull requests merges second updates these: after the split, `checkTypesRunBy`
returns the requested type alone, and the guideline rule is removed.

This change depends on nothing else. Once the user check pipeline flow exists (R14),
`repository_checks` submits that flow once, after its loop over repositories, when `run_user_checks` is
set. It is not submitted once per repository.

## R14. The user check path in a proposed change (FR-001 to FR-010)

**Decision**: replace `git/tasks.py::trigger_user_checks` and
`trigger_repository_user_checks_definitions` with two flows in `proposed_change/tasks.py`. Both are
`WorkflowType.INTERNAL`, like `REQUEST_PROPOSED_CHANGE_REPOSITORY_CHECKS` and
`REQUEST_ARTIFACT_DEFINITION_CHECK`:

- `REQUEST_PROPOSED_CHANGE_USER_CHECKS` (`proposed-changed-user-checks`), one per pipeline run:
  1. checks that the source branch schema has `CoreCheckInstance`; when it does not, takes the path
     for a branch that is not rebased (R19) and stops here;
  2. loads every check definition on the source branch with one GraphQL query
     (`GATHER_CHECK_DEFINITIONS`, shaped like `GATHER_ARTIFACT_DEFINITIONS`);
  3. loads the member IDs of every target group with one query that reads the group's `members`
     relationship only, without `_fetch_definition_targets` and its prefetch of every member node,
     and the check instances of every definition, with their `subscriber_of_groups`, with one
     `client.filters(kind=CoreCheckInstance, definition__ids=[...])`;
  4. calls `DefinitionChangeSelector` for each definition with a query, and adds the triggers
     `DEFINITION_MISSING_FINGERPRINT` (FR-004), `MEMBERS_WITHOUT_CHECK_INSTANCE` (FR-003, FR-018),
     `MEMBERS_WITHOUT_SUBSCRIPTION` (R10) and `MEMBERS_ADDED_TO_TARGET_GROUP` when the branch adds
     members to its target group (FR-003): for each target group whose `members` field the diff
     summary lists, the members on the source branch that are not members on the destination branch;
     a definition without a query is selected with `NO_QUERY` (R9);
  5. lists the `CoreUserValidator` nodes of the proposed change;
  6. submits `REQUEST_USER_CHECK_DEFINITION_CHECK` with a `RequestUserCheckDefinitionCheck` for each
     selected definition, and with a `RequestUserCheckValidatorDeletion` for each definition that has
     a validator but is not selected, including definitions and repositories deleted on the branch
     (FR-006);
  7. logs each definition that does not run, with the reason (FR-024).
- `REQUEST_USER_CHECK_DEFINITION_CHECK` (`user-check-definition-validation`), one per definition,
  under the FR-008 lock. A deletion request carries only the check definition ID and the validator
  ID, because a definition deleted on the source branch cannot be loaded there to build a
  `CheckDefinitionModel`, and the lock name needs only the ID:
  1. for a deletion request, deletes the validator and its results and returns; the validator may already
     be gone, because `CoreCheckDefinition.validators` cascades when the definition is deleted, so a
     missing validator is not an error;
  2. loads the existing check instances and the members (instances before members, as the generator
     flow does);
  3. calls `DefinitionChangeSelector` for "every member", then `MemberSelector`, which also marks
     members without a check instance (FR-003) or without a subscription (R10), and marks as
     `IMPACTED` every member that the branch adds to the target group, found the same way as in the
     pipeline flow (FR-003). That
     last rule keeps a member that joined the group on the branch running in every run: once the
     first run creates its check instance, it would otherwise count as not impacted, and a later full
     run would delete its failed result. A definition without a query or without a fingerprint, a
     global check and a branch that is not rebased skip `MemberSelector` (R9, R19);
  4. when no member runs, deletes the validator and its results and returns;
  5. otherwise finds the validator with `client.filters(kind=CoreUserValidator,
     proposed_change__ids=..., check_definition__ids=...)`, as #11724 does for artifacts, and passes
     it to `start_validator`, which resets or creates it;
  6. creates the missing check instances of the members that run through the check instance store
     (R8);
  7. matches the results without `check_instance_id` to the members that run (R11), then deletes, in
     one batch, every result of the validator that does not belong to a member that runs: results of
     members not selected, of members that left the target group, and results from before the
     upgrade that match no member (FR-006);
  8. runs the selected members through `GIT_REPOSITORY_USER_CHECK_RUN` and
     `run_checks_until_drained`, which updates the validator with `run_checks_and_update_validator`
     and, when the flow is cancelled, waits for the member checks with `wait_for_check_run`;
  9. logs how many members ran and did not run, for each reason (FR-024).

**Cost**: the pipeline flow's read of the member IDs and the check instances covers members and check instances for every check definition on
every pipeline run, not only for the selected ones, because FR-003 and FR-018 depend on them. Today
`trigger_repository_user_checks_definitions` already loads every member of every check definition,
with the full prefetch of member nodes, so the new flow reads less than today.

**Member without a check instance**: FR-003 and FR-018 make a check definition run in a proposed
change when one of its members has no check instance on the branch, even when the branch changes
nothing it depends on. Artifact definitions do not do this: `refresh_artifacts` selects a definition
only from the branch changes, and a member without an artifact runs only when its definition is
selected. The spec's *Behavior compared with other validator types* section lists this difference.

**When no user check runs**: a full run that selects no check definition leaves the proposed change
with no `CoreUserValidator`. On the Checks tab today, the User chart then shows as empty and
`checks-summary.tsx::canRetry` hides its retry button; with PR #11868, the "User-defined checks"
group is not shown, because the tab lists only the groups the proposed change has validators of
(and always System checks). In both cases the reviewer starts user checks again with "Retry all" or
"Run all" at the top, or by the next pipeline run. Artifacts and generators behave the same way when
none of their definitions is selected. The plan keeps this behavior; a run action for a group with no
validators belongs to the CI Pipeline tab work, not to this feature.

**FR-007 and D6, decided 2026-12-14**: when a check definition is selected at the definition level but
no member is selected (for example the branch changes a kind its query reads but no member is
affected), step 4 deletes the validator, following D6 ("a validator with no results is deleted") and
acceptance scenario 3 of User Story 1. The spec now says FR-007 applies only to check definitions for
which the full run runs at least one member (spec, Clarifications, session 2026-12-14).

**Rationale**: the selection must see every check definition on the branch at once to delete the
validators of the unselected ones (FR-006), which the per-repository trigger cannot do for deleted
repositories.

**Other code that names the removed workflows**: `GIT_REPOSITORY_USER_CHECKS_TRIGGER`,
`GIT_REPOSITORY_USER_CHECKS_DEFINITIONS_TRIGGER`, `TriggerRepositoryUserChecks` and
`UserCheckDefinitionData` appear in `git/models.py`, `git/tasks.py`, `proposed_change/tasks.py` and
`workflows/catalogue.py` (definitions and the list of workflows). The frontend maps both workflow
names to the label "Checks" in `frontend/app/src/entities/tasks/domain/model/workflow-labels.ts`; the
new workflows need labels there. Telemetry reads `git-repository-run-user-check` by name
(`tests/component/telemetry/test_task_manager.py`); its count will now include default-branch and UI
runs, which the release notes state. The test
`tests/integration/proposed_change/test_proposed_change_conflict.py::test_rerun_user_checks_runs_the_added_member_and_deletes_the_result_of_a_member_not_selected`
changes with the new lookup.

## R15. Task log (review finding 10, FR-024)

| Task | Records |
|---|---|
| `run_user_check` (one per member, or one for a global check) | why it ran: the `MemberRunReason` passed in `UserCheckData.run_reason`, also for a global check (R9) |
| `REQUEST_USER_CHECK_DEFINITION_CHECK` (one per definition) | one line with the members that ran and did not run, counted by the detail of each decision, for example "12 members ran: 1 impacted by the change, 11 without a check instance. 388 did not run: not impacted"; one line per deleted result |
| `REQUEST_CHECK_DEFINITION_RUN` (one per definition) | one line `<definition name> on <branch>: <N> ran: <count> <reason>, ...`, counted by `MemberRunReason`, for example "check_device on main: 400 ran: 400 every member"; one line per deleted check instance |
| `REQUEST_PROPOSED_CHANGE_USER_CHECKS` (pipeline) | one line per check definition that did not run, with the reason |
| Import on the default branch | one line per check definition that starts a run, with the reason |
| Post-merge selection | the existing `RegenerationTrigger` lines, plus `DEFINITION_MISSING_FINGERPRINT` |

The proposed change flow builds its line from the `MemberDecision.detail` of each decision
(`proposed_change/user_checks.py::describe_member_decisions`), and the run flow builds its line from
the counts by `MemberRunReason` (`checks/runner.py::describe_counts`). The reasons reuse
`RegenerationReason` and `WideningReason` (`core/regeneration/models.py`) and add `MemberRunReason`
(`NO_CHECK_INSTANCE`, `NO_SUBSCRIPTION`, `IMPACTED`, `EVERY_MEMBER`, `NOT_IMPACTED`,
`BRANCH_NOT_REBASED`, and `REQUESTED` for a member named in `target_members`). A member that the branch
added to the target group gets `IMPACTED` with the detail "joined the target group on this branch".

`RegenerationTrigger.code` is a `RegenerationReason`, so the definition-level reasons need codes
there: `DEFINITION_MISSING_FINGERPRINT`, `MEMBERS_WITHOUT_CHECK_INSTANCE`,
`MEMBERS_WITHOUT_SUBSCRIPTION`, `MEMBERS_ADDED_TO_TARGET_GROUP`, `NO_QUERY` and `BRANCH_NOT_REBASED`
(owner decision, 2026-12-14).

## R16. Run action and E2E tests (review finding 11)

These are frontend tasks, done after the backend pull request, possibly by the frontend team
([plan.md](./plan.md), *Pull requests*).

**Finding**: there is no E2E test of the generator Run button in `tests/e2e/`, and no unit test of
`GeneratorDefinitionRunButton`. The closest E2E test is
`tests/e2e/proposed-changes/test_proposed_changes_checks.py::TestProposedChangesChecks`. The fixture
repository `backend/tests/fixtures/repos/infrahub-demo-edge/initial__main` has one check definition,
`backbone_link_redundancy`, with no targets.

**Decision**:

- Frontend: `frontend/app/src/entities/checks/` (new entity) with `ui/check-definition-run-button.tsx`
  copied from `generator-definition-run-button.tsx` (popover, "All members" and "Selected members",
  `RelationshipComboboxList` filtered on `member_of_groups__ids`), `api/run-check-definition-from-api.ts`,
  `domain/use-cases/run-check-definition.ts` and `ui/queries/run-check-definition.mutation.ts`. For a
  global check, the button runs at once with no popover. `DetailsButtons`
  (`entities/nodes/object/ui/object-details/action-buttons/details-buttons.tsx`) renders it for
  `CoreCheckDefinition`. The frontend sends `wait_until_completion: false` and links to the task, as
  the generator button does. `workflow-labels.ts` gains labels for the new workflows (R14).
- E2E: `tests/e2e/checks/test_check_definition_run.py`. It covers both variants: the existing global
  check `backbone_link_redundancy` (Run starts at once) and a targeted check (all members and selected
  members). The fixture repository gains one check with `targets` and a `watch` block, and the target group it
  targets. Only `tests/e2e/conftest.py` and `tasks/dev.py::infra_git_import` load this fixture, so the
  E2E tests that count checks are updated in the same pull request and the demo data that developers
  load gains the check; the backend tests use `infrahub-demo-edge-integration` and do not change.
- Frontend unit tests (Vitest) for the use case and the button, following
  `entities/generators/ui/node-generators-menu-section.test.tsx`.

## R17. Database migration and upgrade (FR-025)

**Decision**: no graph migration. The changes add a node kind (`CoreCheckInstance`), optional
attributes on `CoreCheckDefinition` (`fingerprint`, `dependencies`, `dependencies_complete`) and an
optional attribute on `CoreStandardCheck` (`check_instance_id`). The core schema update of
`infrahub upgrade` (step 3) creates them on the default branch, as it did for the definition
fingerprint attributes (#9780), which landed without a graph migration. `GRAPH_VERSION` does not
change. R19 covers branches.

Open proposed changes keep their results; the next run updates each result through the display-label
fallback and sets `check_instance_id` (R11).

## R18. Release sequencing of the first fingerprint (FR-017)

**Finding**: FR-017 runs every member when a check definition gets its first fingerprint on the
default branch. If a release contains the fingerprint storage (R7) but not the import trigger (R8),
the first import after that upgrade writes the fingerprints without a run, and the next release finds
no definition without a fingerprint, so no baseline run happens. The two must reach users in the same
release. Both are in the backend pull request ([plan.md](./plan.md)).

## R19. Branches that are not rebased after the upgrade

**Finding**:

- `infrahub upgrade` writes the new core schema on the default branch only
  (`cli/db.py::update_core_schema` loads and updates the default branch's schema).
- A branch reads its schema like other branch-aware data, as of its branch point. Until it is rebased,
  its schema differs from the default branch (`Branch.schema_differs_from_default_branch` compares the
  two hashes), and it has no `CoreCheckInstance` kind and none of the new attributes.
- The upgrade marks open branches `NEED_UPGRADE_REBASE` only when `GRAPH_VERSION` changes
  (`cli/db.py::mark_branches_needing_rebase`). This feature adds no migration, so it does not cause
  that status. That status also blocks only the merge; imports and proposed change pipelines still run
  on such a branch (`docs/docs/deploy-manage/maintain-upgrade/upgrade/overview.mdx`).

Verified in the code by the second review: `SchemaNode` and `SchemaGeneric` are `AWARE`;
`Branch.is_isolated` defaults to `True`, so a branch reads the default branch only up to
`branched_from`; `SchemaManager.load_schema` copies the origin schema to a branch only when both
schema hashes match, so after the core schema update a branch that is not rebased loads its old schema
through `load_schema_from_db`, at startup (`core/initialization.py`) and on refresh
(`tasks/registry.py::update_branch_registry`). A rebase reloads the schema
(`core/branch/tasks.py`, `load_schema_from_db(db, branch=user_branch)`), and other workers learn of it
through the `RefreshRegistryRebasedBranch` message. No test or document states the rule directly.

**Consequences without a guard**: on a branch that is not rebased, the import would fail when it
reads or writes `fingerprint`, `dependencies` or `dependencies_complete`, and the proposed change
pipeline would fail when it queries those attributes or `CoreCheckInstance`, or creates a check
instance. Writing `check_instance_id` does not fail: `CoreStandardCheck` is `AGNOSTIC` and
`run_user_check` writes it through the default-branch client, where the attribute exists after the
upgrade. Rebasing is therefore required before the new behavior can work on a branch, whatever else
the release contains.

**Decision**:

- The schema check runs first in `REQUEST_PROPOSED_CHANGE_USER_CHECKS`, in
  `REQUEST_CHECK_DEFINITION_RUN` and in the mutation, before any query that names the new kind or
  attributes. `REQUEST_USER_CHECK_DEFINITION_CHECK` does not repeat it: it treats the branch as not
  rebased when its request carries the selection reason `RegenerationReason.BRANCH_NOT_REBASED`.
  It calls `await registry.get_branch(db=db, branch=name)`, which loads the branch and its schema in
  this process when they are missing, and then
  `registry.schema.get_schema_branch(name=name).has(name=InfrahubKind.CHECKINSTANCE)`. Calling
  `get_schema_branch` alone is not enough: for a branch that this process has not loaded, it creates
  and registers an empty schema, so `has` returns `False`, and `registry.schema.has(name, branch=...)`
  returns `True` on any branch, because it falls back to the default branch schema. The kind and the
  attributes arrive in the same core schema update, so the kind stands for all of them. A worker that
  has not yet received the refresh after a rebase takes the path below, which only runs more checks.
- The import, on such a branch, neither reads nor writes the three new check definition attributes
  (`compare_python_check_definition` and the update leave them out) and starts no run (it never does on
  other branches, D5). The import runs in the Git agent, which talks to Infrahub through the SDK client
  and has no database session for `registry.get_branch`. So, as the owner decided on 2026-12-14, it
  checks for `CoreCheckInstance` in the imported branch's schema as the SDK client loads it; the SDK
  client loads the schema of the branch it imports.
- `REQUEST_PROPOSED_CHANGE_USER_CHECKS`, on such a branch, runs every check definition for every
  member, writes no check instance, deletes no result, and logs that the branch must be rebased for
  selective checks. The backend pull request removes the old trigger flows, so this path lives in the new flows: it
  loads the definitions with a query that leaves out the new attributes, and submits
  `REQUEST_USER_CHECK_DEFINITION_CHECK` with the selection reason
  `RegenerationReason.BRANCH_NOT_REBASED`; the definition flow then runs every member with the member reason `BRANCH_NOT_REBASED`.
  `run_user_check` then writes the result without `check_instance_id`, found by display label as
  today.
- `CoreCheckDefinitionRun` on such a branch returns an error that tells the user to rebase the branch.

**Second consequence, the baseline**: a branch sees default-branch check instances only up to its
branch point (R1). The baseline is written by the first import on the default branch after the
upgrade (FR-017), so a branch rebased during `infrahub upgrade --rebase-branches`, before that import,
still sees no check instances and no fingerprints, so its proposed changes run every member until
the next rebase, because a check definition without a fingerprint runs every member (FR-004). The
release notes tell users to rebase open branches after the first import on the default branch has
finished, not only after the upgrade.
