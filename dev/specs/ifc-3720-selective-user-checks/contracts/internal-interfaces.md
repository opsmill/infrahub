# Internal interfaces: selective user checks

**Spec**: [spec.md](../spec.md) | **Research**: [research.md](../research.md) | **Data model**: [data-model.md](../data-model.md)

Signatures are the target shape. Paths are under `backend/infrahub/` unless stated.

## Workflows (`workflows/catalogue.py`)

| Constant | Name | Function | Parameters | Type |
|---|---|---|---|---|
| `REQUEST_PROPOSED_CHANGE_USER_CHECKS` (new) | `proposed-changed-user-checks` | `proposed_change.tasks.request_proposed_change_user_checks` | `model: RequestProposedChangeUserChecks` | INTERNAL |
| `REQUEST_USER_CHECK_DEFINITION_CHECK` (new) | `user-check-definition-validation` | `proposed_change.tasks.validate_user_check_definition` | `model: RequestUserCheckDefinitionCheck \| RequestUserCheckValidatorDeletion` | INTERNAL |
| `REQUEST_CHECK_DEFINITION_RUN` (new) | `request-check-definition-run` | `checks.tasks.request_check_definition_run` | `model: RequestCheckDefinitionRun` | CORE |
| `TRIGGER_CHECK_DEFINITION_RUN` (new) | `trigger-check-definition-run` | `checks.tasks.run_check_definitions` | `branch: str`, `source: CheckDefinitionRunSource`, `include_repository_ids: list[str] \| None = None`, `exclude_repository_ids: list[str] \| None = None` | CORE |
| `GIT_REPOSITORY_USER_CHECK_RUN` (changed) | `git-repository-run-user-check` | `git.tasks.run_user_check` | `model: UserCheckData`; returns `ValidatorConclusion` | USER |
| `GIT_REPOSITORY_USER_CHECKS_TRIGGER` (removed) | | `git.tasks.trigger_user_checks` | | |
| `GIT_REPOSITORY_USER_CHECKS_DEFINITIONS_TRIGGER` (removed) | | `git.tasks.trigger_repository_user_checks_definitions` | | |

The types follow the counterparts: `REQUEST_PROPOSED_CHANGE_REPOSITORY_CHECKS` and
`REQUEST_ARTIFACT_DEFINITION_CHECK` are INTERNAL; `REQUEST_GENERATOR_DEFINITION_RUN` and
`TRIGGER_ARTIFACT_DEFINITION_GENERATE` are CORE (`TRIGGER_GENERATOR_DEFINITION_RUN` is INTERNAL); USER
is kept for the one flow that runs user code. The removed workflows also leave the workflow list in
`catalogue.py`, and `frontend/app/src/entities/tasks/domain/model/workflow-labels.ts` gains labels for
the new ones (research R14).

`run_user_check` behavior after the change:

1. Receive the ID of an existing check instance (the calling flow creates missing instances, research
   R8), or none on a branch that is not rebased (R19).
2. Run the check through `execute_python_check(..., check_instance_id=...)`, which sets
   `check.check_instance` after it builds the check, so its query registers the subscriber.
3. Write conclusion, severity, message and `last_run_at` on the check instance, with
   `branch=model.branch_name`, because the instance is `LOCAL`. When the instance no longer exists,
   log it and continue. An instance deleted before the check query ran cannot be subscribed, so the
   check fails and the conclusion is `FAILURE`.
4. When `validation` is set (a run in a proposed change), upsert the `CoreStandardCheck` found by
   `check_instance_id`, or by display label among results with no `check_instance_id` (D7), and set
   `check_instance_id`.
5. Tag the check instance and, when there is one, the proposed change as related nodes of the task
   (`add_tags(nodes=[...])` without `None` entries).
6. Log `run_reason`.

## Selection components (`core/regeneration/`)

```python
class DefinitionChangeSelector:
    def __init__(
        self,
        *,
        diff_summary: list[NodeDiff],
        branch_diff: ProposedChangeBranchDiff,
        schema_expander: SchemaProfileExpander,
        branch: str,
    ) -> None: ...

    def select(self, *, definition: RegenerationDefinition, query_kinds: set[str]) -> DefinitionSelection: ...
```

`query_kinds` is `InfrahubGraphQLQueryAnalyzer(...).query_report.impacted_models` for the definition's
query, which the caller computes as `refresh_artifacts` does today. It takes only definitions with a
query; callers keep a definition without one out of it (research R9). The constructor computes the
changed kinds of `branch` once, widened by the expander. When the branch changes a kind that the query
reads, `select` sets the `MODIFIED_KINDS` flag and adds no reason; only the query, definition and file
predicates add a `RegenerationTrigger`.

```python
class MemberSelector:
    def __init__(self, *, impact_resolver: FieldLevelImpactResolver) -> None: ...

    async def select(
        self,
        *,
        definition_selection: DefinitionSelection,
        diff_summary: list[NodeDiff],
        query_branch: str,
        subscriber_kind: str,
        query_report: GraphQLQueryReport,
        subscriber_ids_by_member: dict[str, str],
        subscribed_ids: set[str],
        member_ids: list[str],
        added_member_ids: set[str],
    ) -> MemberSelection: ...
```

`subscribed_ids` holds the subscribers that belong to at least one query group; a member whose
subscriber is not in it gets `NO_SUBSCRIPTION` (research R10). `added_member_ids` holds the members
that the branch adds to the target group: for each target group whose `members` field the diff
summary lists, the members on the source branch that are not members on the destination branch. A
member in it that would otherwise get `NOT_IMPACTED` gets `IMPACTED` in every run (FR-003, research
R14). Artifact callers pass an empty set, so their behavior does not change. The per-definition flow
computes `definition_selection` again with `DefinitionChangeSelector`, as `_select_artifact_targets`
recomputes the predicates today (research R3).

```python
def member_run_reason(
    *, subscriber_id: str | None, subscribed: bool, every_member: bool, impacted_ids: Collection[str]
) -> MemberRunReason: ...
```

Callers:

| Caller | Uses |
|---|---|
| `proposed_change/tasks.py::refresh_artifacts` | `DefinitionChangeSelector` |
| `proposed_change/tasks.py::_select_artifact_targets` | `DefinitionChangeSelector`, `MemberSelector` |
| `proposed_change/tasks.py::request_proposed_change_user_checks` | `DefinitionChangeSelector` |
| `proposed_change/tasks.py::validate_user_check_definition` | `DefinitionChangeSelector`, `MemberSelector` |
| `core/merge/selective_regen/definition_selector/artifact_selector.py`, `generator_selector.py`, `check_selector.py` | `member_run_reason` |
| `proposed_change/tasks.py::request_generator_definition_check` | `member_run_reason`, replacing `run_generator` |

## Lock names

| Namespace | Name | Taken by |
|---|---|---|
| `artifact-validation` (exists, #11724) | `<proposed change id>:<artifact definition id>` | `validate_artifacts_generation` |
| `user-check-validation` (new) | `<proposed change id>:<check definition id>` | `validate_user_check_definition`, including its deletion requests |
| `check-instance` (new) | `<branch>:<check definition id>` | reloading the check instances of a definition and creating the missing ones, in `validate_user_check_definition` and `request_check_definition_run`; deleting the obsolete ones, which only `request_check_definition_run` does, in a run over every member. A proposed change never deletes a check instance |

The lock order is always `user-check-validation` before `check-instance`. Branch names cannot contain
`:`, so the names are unambiguous.

All taken through `lock.registry.get(name=..., namespace=...)`.

## Post-merge selection (`core/merge/selective_regen/`)

```python
class CheckSelector(DefinitionSelectorBase[CheckDefinitionModel, RequestCheckDefinitionRun]):
    subscriber_kind = InfrahubKind.CHECKINSTANCE
    workflow = REQUEST_CHECK_DEFINITION_RUN
    full_regeneration_workflow = TRIGGER_CHECK_DEFINITION_RUN
    follows_repository_fallback = False
```

- `DefinitionSelectorBase` gains `follows_repository_fallback: ClassVar[bool]`; `ArtifactSelector` and
  `GeneratorSelector` set it to `True`.
- `MergeSelectiveRegeneration._plan` passes to `repositories_forcing_full_regeneration` only the
  definitions of participants that set it.
- `CascadeParticipant` exposes `follows_repository_fallback` as a public read-only property, which
  `_plan` reads.
- `DefinitionSelectorBase.select` applies `forced_repositories` only when it is set, and has an
  explicit branch, before `_map_subscribers_by_member`, for a definition with `group_id is None`: the
  gate or a forced trigger decides, no subscribers are mapped, and a selected definition gives a
  request with no members.
- `DefinitionSelectorBase` gains a hook for extra per-definition triggers next to the fixed
  `candidate_triggers`; `CheckSelector` uses it for `DEFINITION_MISSING_FINGERPRINT`.
- `_should_render(subscriber_id, subscribed, regenerate_all_members, impacted)`: an unsubscribed member
  of a selected definition runs (research R10).
- `CheckSelector.load_definitions` leaves check definitions without a query out and logs one line for
  each; no request is made for them after a merge (research R9).
- `_map_subscribers_by_member` includes `subscriber_of_groups` and returns, for each member, its
  subscriber ID and whether it is subscribed; the artifact and generator selectors pass
  `subscribed=True`.
- `DefinitionSelectorBase` subclasses in the tests (`tests/helpers/selective_regen.py` and the stubs in
  the selector unit tests) set `follows_repository_fallback`.
- `DefinitionGate.evaluate(group_id: str | None)`: only the type changes; with `None`, its group
  membership test is false.
- `CheckSelector.full_regeneration_parameters` pass `source=CheckDefinitionRunSource.MERGE`.
- `HeldRegenerationReleaser.release` includes held check definitions in `unresolved` and in
  `_release_repository`, and in `terminals` mode does not send them one by one, because the terminal
  regeneration already submits `TRIGGER_CHECK_DEFINITION_RUN`.

`PostMergeRegenerationDispatcher.dispatch_requests(*, generator_runs, artifact_generates, check_runs)`.

`HeldDefinitionSource.check_requests(...)` and `HeldDefinitionResolver(*, artifact_selector,
generator_selector, check_selector)`.

## Fingerprint (`git/fingerprint/composer.py`)

```python
@dataclass(frozen=True, kw_only=True)
class CheckDefinitionFingerprintInput:
    name: str
    query_name: str | None
    dependencies: tuple[str, ...]
    dependencies_complete: bool
    watch: InfrahubWatchConfig | None
    parameters: dict[str, Any] | None
    file_path: str
    class_name: str
    target_group_id: str | None
    timeout: int

    def __post_init__(self) -> None: ...  # same canonical path check as GeneratorDefinitionFingerprintInput


def compose_check_definition(self, inputs: CheckDefinitionFingerprintInput) -> str: ...
```

The commit ID is folded in under the same conditions as for generator definitions (research R7).

## Repository import (`git/integrator.py`)

`_apply_python_check_definitions` composes the fingerprint before it replaces the query name with the
query node ID, and returns `CheckDefinitionImportResult` with, for each check definition that was
created or changed, its ID and the reasons (`CREATED`, `DEFINITION_CHANGED`, `DEPENDENCIES_CHANGED`,
`FINGERPRINT_CHANGED`, `FIRST_FINGERPRINT`). On the default branch, `apply_import_plan` submits
`REQUEST_CHECK_DEFINITION_RUN` with `source=IMPORT` and no `target_members` for each of them that has
a query, through `get_workflow()`, and logs one line for each definition without a query. On a branch
whose schema, as the SDK client loads it, has no `CoreCheckInstance`, the import neither reads nor
writes the three new attributes (research R19).

## Schema check for branches that are not rebased (research R19)

```python
await registry.get_branch(db=db, branch=branch_name)
has_check_instances = registry.schema.get_schema_branch(name=branch_name).has(name=InfrahubKind.CHECKINSTANCE)
```

The first call loads the branch and its schema in this process when they are missing; without it,
`get_schema_branch` registers an empty schema for an unknown branch. It runs before any query that
names the new kind or attributes, in `request_proposed_change_user_checks`,
`request_check_definition_run` and the mutation. The plan of a branch that is not rebased selects
every check definition with the reason `RegenerationReason.BRANCH_NOT_REBASED`, and
`validate_user_check_definition` reads that reason from its request instead of checking the schema
again. The import has no database
session, so it checks for the kind in the branch schema that its SDK client loads.

## SDK (`python_sdk/infrahub_sdk/checks.py`)

```python
class InfrahubCheck:
    check_instance: str | None = None
```

When `check_instance` is set, `collect_data` passes `update_group=True` and
`subscribers=[check_instance]` to `query_gql_query`. `execute_python_check` sets the attribute after
it builds the check, so user subclasses that override `__init__` keep working (research R10). A
subclass that overrides `collect_data` registers nothing; the member selection then runs that member
every time (`NO_SUBSCRIPTION`).

## Retry split (`proposed_change/`)

| `check_type` of `CoreProposedChangeRunCheck` | `run_internal_checks` | `run_user_checks` | Merge-conflict early return |
|---|---|---|---|
| `ALL` (through `run_generators`) | true | true | submits internal checks |
| `REPOSITORY` | true | false | submits internal checks |
| `USER` | false | true | submits nothing, logs why |
| `ARTIFACT`, `GENERATOR`, `DATA`, `SCHEMA`, `TEST` | not used | not used | submits internal checks, as today |

`repository_checks` submits internal checks per repository, and, once the user check pipeline flow
exists, submits `REQUEST_PROPOSED_CHANGE_USER_CHECKS` once after the loop.
