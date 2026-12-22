# Internal interfaces

These are the back-end components that this feature adds or changes. The following task, the
ordered application at rebase, uses the planner, the step runner and the records, so their
contracts are written here. Signatures are indicative; the behaviour is the contract.

Each component receives its collaborators as required constructor arguments
(`dev/guidelines/backend/component-design.md`). The factories at the end of this document build
them.

Paths are relative to `backend/infrahub/`.

## New package `core/schema_change/replay/`

### `SchemaNameLineage` and `SchemaNameLineageBuilder`

`SchemaNameLineage` holds the current names, on one side, of the kinds and elements that the
schema at `branched_from` has, and their lookups. `SchemaNameLineageBuilder` builds it. Both are in
`core/schema_change/replay/name_lineage.py`. No database access.

```python
@dataclass(frozen=True)
class SchemaElementKey:
    kind: str
    section: SchemaOperationSection | None      # None for the kind itself
    name: str | None


class SchemaNameLineage:
    def before(self, *, schema_change_id: str) -> SchemaNameLineage: ...
    def current(self, *, origin: SchemaElementKey) -> SchemaElementKey | None: ...
    def origin(self, *, current: SchemaElementKey) -> SchemaElementKey | None: ...
    def renamed(self) -> dict[SchemaElementKey, SchemaElementKey]: ...


class SchemaNameLineageBuilder:
    def build(self, *, schema_changes: Sequence[StoredSchemaChange]) -> SchemaNameLineage: ...
```

- `SchemaNameLineageBuilder.build` reads the schema changes in version order, and the names after each one
  with `core/schema_change/operation_names.py::operation_names_after_load`: a `node_rename`, and
  an `element_property` operation on `name`, move a key; a removal ends it. Inside one schema
  change, an operation holds the names from before that schema change (research, R5).
- `before` returns the lineage of the schema changes before the one given, which holds the names
  that the operations of that schema change use.
- `current` returns `None` for an element that the side removed.
- `origin` returns `None` for an element that the side added.
- `renamed` returns the keys whose name changed, which the planner compares between the two sides.

### `SchemaOperationNameMover`

Rewrites operations from one side's names to another's. No database access.

```python
@dataclass(frozen=True)
class OwnSideNames:
    before: SchemaNameLineage      # the own side's lineage before the schema change of the operations
    after: SchemaNameLineage       # the own side's lineage after that schema change


class SchemaOperationNameMover:
    def move(
        self,
        *,
        operations: Sequence[SchemaOperation],
        lineage: SchemaNameLineage,
        ancestor_schema: SchemaBranch,
        own_names: OwnSideNames | None = None,
    ) -> list[SchemaOperation]: ...
```

- Rewrites the kind and the element name of each operation, and the names inside the values that
  research, R5 lists. `lineage` is the lineage of the other side: the side whose names the
  operations take.
- Without `own_names`, the operations name each kind and element as the schema that `lineage`
  started from does. The rebase calls it this way (research, R26).
- With `own_names`, the side that made the operations renamed kinds or elements too. Each kind
  and element is found by the name it had in the schema that both lineages started from. It takes
  the name of `lineage` when `lineage` renamed it, and keeps the name of the operation otherwise.
  `own_names.before` gives the first name of the kind and the element of the operation and of the
  names inside its `previous_value`. `own_names.after` gives the first name of the names inside
  its `value`, because a value holds the names after its schema change
  (`dev/knowledge/backend/schema-change-causes.md`, "Names before and after the load"). The
  planner calls it this way, with the lineage of the operation's own side before and after the
  schema change of the operation (decided without the owner on 2026-12-07; research, R5,
  "Choices where the rules above are open").
- `ancestor_schema` gives the kinds that inherit an element from a generic.
- An operation on an element that `lineage` did not rename is returned unchanged.
- Used by the planner for both directions, and by the rebase (research, R26).

### `SchemaConflictResolutionReader`

```python
class ConflictSide(Enum):
    BRANCH = "branch"
    DEFAULT_BRANCH = "default_branch"


@dataclass(frozen=True)
class SchemaPropertyResolution:
    element: SchemaElementKey        # names at `branched_from`
    property_name: str | None        # the attribute or relationship of the schema vertex; None for a conflict on the vertex itself
    selected: ConflictSide | None    # None when the conflict is not resolved, or cannot be resolved


class SchemaConflictResolutionReader:
    def __init__(self, diff_reader: BranchDiffReader) -> None: ...   # DiffRepository
    async def read(self, *, branch: Branch, ancestor_schema: SchemaBranch) -> SchemaConflictResolutions: ...
```

- Reads the conflicts of the branch's diff on the kinds `SchemaNode`, `SchemaGeneric`,
  `SchemaAttribute` and `SchemaRelationship`.
- Finds the kind and element of each conflict by the vertex ID in `ancestor_schema`
  (`SchemaBranch.get_schema_element_ids`). A conflict on a vertex that `ancestor_schema` does not
  hold is a conflict on data, and is left out.
- A conflict on a calculated property, such as `used_by`, is returned as any other. The planner
  matches a resolution to an operation by element and property, and no operation names such a
  property (research, R6).
- `SchemaConflictResolutions` holds the resolutions and `hash()`, a stable hash of the sorted
  resolutions (research, R14).
- A conflict that is not resolved, or that cannot be resolved, is returned with no selection. The
  planner gives its step a refusal.

### `SchemaReplayPlanner`

Builds the steps of both directions. No database access.

```python
@dataclass(frozen=True)
class StoredSchemaChange:
    schema_change_id: str
    version: int
    summary: str
    source: SchemaChangeSource
    operations: tuple[SchemaOperation, ...]


@dataclass(frozen=True)
class LeftOutOperation:
    position: int
    operation: SchemaOperation
    reason: SchemaChangeLeftOutReason


@dataclass(frozen=True)
class PlannedStep:
    direction: SchemaChangeStepDirection
    schema_change: StoredSchemaChange
    operations: tuple[SchemaOperation, ...]        # in the names of the target side
    operation_positions: tuple[int, ...]           # the stored position of each operation in `operations`
    left_out: tuple[LeftOutOperation, ...]
    candidate: SchemaCandidate | None              # causes at the stored positions; None when `refusal` is set or the step is not checked
    replaced_constraints: frozenset[SchemaPath]    # the `skip` of the check before the merge: a later step of the same direction replaces them
    refusal: str | None
    checked: bool

    def __post_init__(self) -> None: ...           # refuses a candidate with a refusal, and a candidate on a step that is not checked


@dataclass(frozen=True)
class SchemaReplayPlan:
    default_on_branch: tuple[PlannedStep, ...]
    branch_on_default: tuple[PlannedStep, ...]
    final_schema: SchemaBranch | None              # the schema after the last step "branch on default"; None when refused

    @property
    def refusals(self) -> list[PlannedStep]: ...


class SchemaReplayPlanner:
    def __init__(
        self,
        side_reader: SchemaReplaySideReader,
        deciders: list[Decider],                   # in order: an earlier decision wins (`Decisions.followed_by`)
        step_builder: SchemaReplayStepBuilder,
    ) -> None: ...

    def plan(
        self,
        *,
        ancestor_schema: SchemaBranch,
        default_branch_schema: SchemaBranch,
        branch_schema: SchemaBranch,
        default_branch_changes: Sequence[StoredSchemaChange],
        branch_changes: Sequence[StoredSchemaChange],
        resolutions: SchemaConflictResolutions,
    ) -> SchemaReplayPlan: ...

    def plan_direction(
        self,
        *,
        direction: SchemaChangeStepDirection,
        saves_schema: bool,
        base_schema: SchemaBranch,                          # the schema that both sides started from
        target_schema: SchemaBranch,                        # the schema of the target side now
        target_changes: Sequence[StoredSchemaChange],       # the target side's schema changes since `base_schema`
        changes: Sequence[StoredSchemaChange],              # the schema changes to apply, in order
        resolutions: SchemaConflictResolutions,
    ) -> tuple[PlannedStep, ...]: ...
```

`PlannedStep` also holds `saves_schema: bool`, copied from the argument of `plan_direction`.
`PlannedStep.__post_init__` raises `ValueError` when `candidate` is set together with `refusal`,
or when `checked` is false and `candidate` is set.

`PlannedStep` also holds `origin_schema: SchemaBranch | None`, after `left_out` (decided without
the owner on 2026-12-07, with T069): the schema that the step starts from, which is the target
side's schema for the first step and the candidate schema of the step before it for the others.
It is the same object, not a copy. It is `None` for a step that is not checked; a refused step
holds it. `__post_init__` raises `ValueError` for a `candidate` without an `origin_schema`. The
step runner passes it as the previous schema of the migrations of a step that saves no schema,
because no registry holds that schema.

- `plan_direction` holds every rule below for one direction. `plan` calls it twice, with
  `ancestor_schema` as `base_schema`:
  - "default branch on branch": `branch_schema` as the target, `branch_changes` as the target's
    changes, `default_branch_changes` as the changes to apply, and `saves_schema=False`;
  - "branch on default branch": `default_branch_schema` as the target, `default_branch_changes`
    as the target's changes, `branch_changes` as the changes to apply, and `saves_schema=True`.

  The ordered application at rebase and project D1 call `plan_direction` for one direction
  (research, R28).
- Never raises for a schema change that cannot be applied: the step holds `refusal`, and the
  steps after it in the same direction have `checked=False`.
- Plans the schema changes in version order, whatever the order of `changes`.
- With the direction `direct`, the schema changes are read as the branch's and the schema as the
  default branch's, for the reasons and the texts that name a side. With no `target_changes`,
  only a conflict without a selection and an operation that the schema cannot take give a
  refusal (decided without the owner on 2026-12-07).
- Refuses, before the step's candidate is built, an addition of a `NumberPool` attribute to a
  kind that the target side renamed, or to a generic that a kind that the target side renamed
  inherits (research, R5 and R8, "The number pool path").
- Applies the rules of research, R5: names moved through the lineage of the target side, the
  left-out cases of its table, and the refusals: an attribute or a relationship that both sides
  renamed, a kind that both sides renamed to different last names, a rename of an attribute or a
  relationship to a name that the target side gave another element of the kind, a change to a
  kind or an element that the target side removed and that the source side does not remove later,
  an attribute or a relationship that both sides add
  under one name, a kind that both sides add with a different definition, a
  conflict that is not resolved, a rename of an attribute or a relationship of a kind that the
  target side renamed or of a generic that such a kind inherits (decision 78), and a `peer`, an `inherit_from` or another property that names a
  kind the other side renamed (FR-036). The last one is decided before the step's candidate is
  built, from the kinds that the side renamed and the values of the target side's schema that
  name a kind and that the schema at `branched_from` does not hold: `inherit_from`, `hierarchy`,
  `parent` and `children` of a kind, `peer` and `hierarchical` of a relationship that the kind
  does not inherit. `used_by` is not checked, because schema processing calculates it again
  (research, R5, "Decided without the owner while implementing the refusal for a reference to a
  renamed kind").
- Reads an addition that the target side already has together with the later operations of the
  same side on the kind or the element (research, R5, "Additions that the target side already
  has"). For an attribute or a relationship, "already has" covers an element that the target side
  added and a name that the target side gave another element by a rename (owner, 2026-12-08):
  - a later removal leaves the addition, the later operations and the removal out;
  - a later rename to a name that the target side did not give applies the addition under its
    last name;
  - otherwise an attribute or a relationship gives the step of its addition a refusal, whatever
    the two definitions (owner, 2026-12-07), and a kind is compared once with the kind of the
    target side, as it is after the later operations.
- Marks on each step the constraints that a later step of the same direction replaces (research,
  R9, rule 2): a later step's candidate changes the value at the constraint's `target_path`,
  in the later step's names, or the later step renames or removes the element or its kind. A
  value that schema processing derived counts. Only the check before the merge reads them, as the
  `skip` of `StepValidationRunner.run`; a step of a merge validates no constraint.
- Builds each candidate with `SchemaCandidateBuilder.from_operations`, with
  `enforce_update_support=False` for a schema change whose source is `core_schema_update`, and
  with the step's `operation_positions`, so the builder puts each cause of each migration and
  constraint at the stored position (research, R8). The step runner passes the same argument for
  the candidate it builds again.
- Passes the schema that the step starts from as `default_branch_schema` of `from_operations`,
  because `plan_direction` receives no schema of the default branch. Schema processing therefore
  does not compare a new `NumberPool` attribute with the scoped pool of the default branch in a
  planned step (decided without the owner on 2026-12-07).
- `replaced_constraints` holds the `path` of each replaced constraint of `candidate`.
- The side reader builds each side's lineage with `lineage_builder`, and the target namer moves
  the operations with `name_mover`.
- Components (T106, owner decision 8 of 2026-12-08), all in `core/schema_change/replay/` and built
  by `build_schema_replay_planner`:
  - `SchemaReplaySideReader(lineage_builder, schema_reader)` (`side_reader.py`):
    `read(*, direction, base_schema, target_schema, target_changes, changes, resolutions) -> Replay`,
    the schema changes in version order, with the kind and the element of each operation.
  - `Replay`, `SideOperation`, `AddedKey`, `Identity` and `Decisions` (`side_replay.py`), data.
    `Replay` holds the lookups that read only its own data: `undecided(*, decided)`,
    `is_removed_later(*, after, identities)`, `renamed_kind_inheriting(*, generic)`.
    `Decisions.followed_by(later)` keeps the earlier decision.
  - `Decider` (`deciders/decider.py`), an ABC with `decide(*, replay, decided) -> Decisions`. The
    factory passes eight, in this order, one module each in `deciders/`: `AdditionDecider(candidate_builder,
    target_namer, schema_reader, refusal_writer)`, `RemovalDecider()`, `RenameDecider()`,
    `TakenNameDecider(schema_reader, refusal_writer)`, `ConflictDecider()`, `NumberPoolDecider()`,
    `KindReferenceDecider(schema_reader)`, `RenamedKindFieldDecider()`.
  - `ReplaySchemaReader()` (`schema_reader.py`), the lookups that several components share:
    `holds_kind`, `holds`, `definition`, `is_named_by_target`.
  - `SchemaReplayTargetNamer(name_mover)` (`target_namer.py`): `on_target_names(*, replay, operation,
    last_kind_names, last_element_names) -> SchemaOperation`.
  - `ReplayRefusalWriter()` (`refusals.py`): the refusal of two elements under one name and the
    text of an error of operations that the schema cannot take; the module also holds the side
    texts and the advice that several deciders use.
  - `SchemaReplayStepBuilder(candidate_builder, target_namer, refusal_writer)` (`step_builder.py`):
    `build(*, replay, decisions, saves_schema) -> tuple[PlannedStep, ...]`, the candidates, the
    refusals of the schema changes that the schema cannot take, and `replaced_constraints`.
  - `SchemaOperation.is_rename` (`core/schema_change/operations.py`): a kind rename or a change of
    the `name` of an attribute or a relationship.
- A step with no operation to apply has an empty `operations`, and `candidate` holds the schema
  of the step before it with an empty difference.
- Changes none of the schemas it receives.

### `SchemaReplayStepRunner`

Runs one step on its target branch and keeps the step's records in step with the result.

```python
@dataclass(frozen=True)
class StepRun:
    step_id: str
    at: Timestamp


class SchemaReplayStepRunner:
    def __init__(
        self,
        candidate_builder: SchemaCandidateBuilder,
        executor: StepSchemaUpdateExecutor,          # SchemaUpdateCoordinator, for the steps that save a schema
        migration_runner: SchemaUpdateMigrationRunner,   # for the steps that save no schema
        step_records: StepRecordStore,               # MergeApplicationRepository
        schema_manager: SchemaManager,
    ) -> None: ...

    async def run(
        self,
        *,
        step_id: str,
        step: PlannedStep,
        target_branch: Branch,
        at: Timestamp,
        node_scope: MigrationNodeScope,
        operation_ats: Sequence[Timestamp],
        context: InfrahubContext,
        user_id: str,
    ) -> StepRun: ...
```

- Order: store `running` with the timestamp `at` that the caller gives; take the step's candidate; save and migrate when
  `step.saves_schema` is true, or migrate only; store `applied` (research, R8). It validates no
  constraint (research, R9, rule 3).
- The candidate depends on `step.saves_schema`, not on the direction:
  - a step that saves the schema ("branch on default branch" in a merge): built again by applying
    the step's operations to the registry schema of `target_branch`, as the step before it saved
    it, read from `schema_manager`, by `SchemaCandidateBuilder.from_operations` with
    `operation_positions=step.operation_positions`, as the planner builds its candidates;
  - a step that only migrates ("default branch on branch" in a merge): `step.candidate`, which the
    planner built on the target's schema and the schemas of the steps before it. These schemas are
    never saved and never put in the registry.
- `target_branch` is the branch whose graph the step writes: the default branch, for both
  directions of a merge.
- Returns `StepRun`, with the step's ID and `at`. The caller creates `at` before the call, so it
  holds the timestamp of a step that fails too. It adds `at` to `operation_ats` for the next step
  and to the timestamps of the rollback.
- Raises the error of the save or of the migrations unchanged. A step that only migrates raises
  `MigrationError`, with the messages joined by `,\n`, when the migrations return error messages
  without an exception.
- Never rolls back. The caller owns the rollback of the whole merge.
- A write of the status `running` that fails raises before any graph write of the step.
- A step with no operation to apply, which the gate stored as `skipped`, stores no status and
  runs nothing; `run` returns its `StepRun` (research, R8).

Decided without the owner on 2026-12-07 (T069), for the owner to verify:

- A step that only migrates gives `SchemaUpdateMigrationRunner.run` its `origin_schema`
  (`PlannedStep.origin_schema`) as the previous schema and `step.candidate.schema` as the new one.
  `run` raises `ValueError`, before any write, when such a step holds no candidate.
- A step that saves the schema calls the executor with a copy of the registry schema of
  `target_branch` as `origin_schema` and `rollback_schema`, the candidate's difference as `diff`,
  the kinds of that difference as `limit`, as a schema load does, and `manage_rollback=False`.
  The copy is required (changed on 2026-12-07, after the first merges with steps):
  `SchemaManager.update_schema_to_db` writes each changed kind into the schema object that the
  registry holds for the branch, so without a copy the migrations compared the new schema with
  itself, and a migration that removes an attribute or a relationship did not find it. A schema
  load passes a copy for the same reason (`api/schema.py`). The candidate is still built on the
  registry schema itself, which the applier copies.
  The candidate is built with the registry schema as `default_branch_schema` too, and with
  `enforce_update_support=False` for a schema change whose source is `core_schema_update`, as the
  planner builds it.
- When the candidate built on the registry schema holds a validation error, `run` raises
  `ValidationError` with the errors joined by `; `, after the status `running` and before any
  graph write.
- `mark_step_running` or `mark_step_applied` that returns false raises
  `SchemaChangeStepNotFoundError(step_id, status)` (`backend/infrahub/exceptions.py`), with the
  text `The step <id> is not stored, so its status '<status>' was not written.`. For `running`
  this is before any graph write; for `applied` the step has run.
- The errors reach the caller with their own types, so the caller cannot tell a failed write of
  the status from a failed save by the type of a database error. `MergeSchemaStepApplier` (T072)
  names the failed part.
- `StepSchemaUpdateExecutor.execute(*, branch, origin_schema, rollback_schema, candidate_schema,
  at, context, diff, migrations, limit, user_id, manage_rollback, step_id, node_scope,
  operation_ats) -> str`. `SchemaUpdateCoordinator` and `MergeApplicationRepository` satisfy the
  two protocols; mypy and ty check it.
- `core/schema_change/factory.py::build_schema_replay_step_runner(db, executor, migration_runner,
  schema_manager)` builds the step runner with `MergeApplicationRepository` as its record store.

### `StepValidationRunner`

```python
@dataclass(frozen=True)
class ValidationOutcome:
    constraint_name: str                 # the name of the checker
    schema_path: SchemaPath
    result: SchemaChangeValidationResult
    error: str | None
    failing_nodes_total: int
    failing_node_ids: tuple[str, ...]    # at most SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES
    failing_node_details: tuple[str, ...]
    causes: tuple[SchemaItemCause, ...]  # at the stored positions of the operations; empty for the final check


class StepValidationRunner:
    def __init__(self, migration_validator: MigrationValidator) -> None: ...   # WorkflowMigrationValidator

    async def run(
        self,
        *,
        branch: Branch,
        schema: SchemaBranch,                        # the schema that the constraints are checked against
        validation: SchemaUpdateValidationResult,
        skip: frozenset[SchemaPath],
        is_isolated: bool,
    ) -> list[ValidationOutcome]: ...
```

- Runs the constraints of `validation`, with the validators that the migrations need and without
  the constraints in `skip`, through `schema_validate_migrations` with `schema`, and turns each
  response into one outcome
  ([research.md](../research.md), R12).
- Gives each outcome the causes of the constraint of `validation` with the same name, path type,
  kind, field name and property name, as they are (research, R12). A step's candidate already
  holds them at the stored positions; a validation that no candidate built has none.
- Stores nothing. The final check of a merge stores its outcomes with
  `MergeApplicationRepository.create_final_validation_records`. The outcomes of the check before
  the merge are not stored: a refused merge stores no validation record.
  `MergeApplicationRepository.create_validation_records`, which stores the outcomes of a step,
  has no caller in this pull request.
- `ValidationOutcome.describe(*, operations)` returns the sentence that a user reads for the
  outcome (`core/schema_change/validation_phrases.py::describe_validation_outcome`), without the
  value of a node and without the error of the validation.
- Decided without the owner on 2026-12-07:
  - `run` returns the outcomes ordered by schema kind, field, property and constraint name, which
    is the order of `position` in data-model.md. The repository takes the index of an outcome as
    its position.
  - It leaves out a constraint whose `path` is in `skip`, and sends each other constraint with
    `node_uuids` set to none, so no node list is a parameter of the flow.
  - The details of several violations of one node are joined with `; `
    (`FAILING_NODE_DETAIL_SEPARATOR`), each distinct detail once, without the empty ones.
  - A response that matches no constraint of `validation` gives an outcome with no cause.
  - `WorkflowMigrationValidator` takes no argument and calls the flow `schema_validate_migrations`
    directly, in the process of the merge, as today's merge and rebase do. It does not go through
    the workflow adapter.
- It reads every node of each constrained kind.
- The check before the merge runs it for each planned step "branch on default branch", with the
  step candidate's `schema` and `validation`, the constraints that a later step replaces in
  `skip`, and `is_isolated=False`. The runs of the planned steps do not depend on each other, so
  they run with bounded concurrency, limited by `SCHEMA_CHANGE_STEP_VALIDATION_CONCURRENCY` in
  `core/schema_change/constants.py`, whose value is 2; T098 reports the merge time with it.
- The final check of a merge runs it once, with the default branch's schema after the last step
  as `schema`, the result of `validate_update` from its schema at `branched_from` to that schema
  as `validation`, an empty `skip`, and `is_isolated=True`
  (research, R9, rule 4). Its constraints hold no causes.

### `RenamedFieldChangeDetector`

The one detection of the two cases of FR-034 (research, R29), which the merge and the
before-merge result both run (owner, 2026-12-06). In
`core/schema_change/replay/renamed_field_detector.py`.

```python
@dataclass(frozen=True)
class RenamedFieldRefusal:
    field: SchemaElementKey             # named as the side that changed its value names it
    new_name: str
    renamed_by: ConflictSide
    schema_change: StoredSchemaChange   # the schema change that gave the field its new name
    node_ids: tuple[str, ...]           # at most SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES, in the order of the IDs
    nodes_total: int
    message: str


class RenamedFieldChangeDetector:
    def __init__(
        self,
        diff_reader: BranchDiffReader,              # DiffRepository
        lineage_builder: SchemaNameLineageBuilder,
    ) -> None: ...

    async def detect(self, *, plan: SchemaReplayPlan, branch: Branch) -> list[RenamedFieldRefusal]: ...
```

- The first case: the default branch's renames, read from the steps "default branch on branch"
  of `plan`, intersected with the fields that `get_node_field_summaries` lists as changed on the
  branch, without the nodes that `get_created_node_uuids` returns (T073e).
- The second case: the conflicts of the branch's diff on a field that the branch renamed.
- It reads all three from the diff and runs no query on the nodes.
- Each `RenamedFieldRefusal` holds the field, both names, the schema change of the rename, the
  IDs of the nodes (at most `SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES`), their total,
  and the message of FR-034.

Decided without the owner on 2026-12-07 (T073b and T073e), for the owner to verify; research,
R29 holds the two message texts, the reasons and the open issue:

- The constructor takes `lineage_builder`, which the contract did not state: the renames of each
  side are read with `SchemaNameLineageBuilder`, so a chain of renames gives one refusal.
- `detect` returns the refusals of the fields that the default branch renamed, then those of the
  fields that the branch renamed, each in the order of kind and name. It reads the field
  summaries only when a side renamed a field, the created nodes only when the field summaries
  list a change on a field that the default branch renamed, and the conflicts only when the
  branch renamed one.
- A rename made on a generic covers the nodes of the kinds that inherit it.
- The first case leaves out the nodes that the branch created (T073e), because the field
  summaries list every field of a created node as changed and the step "default branch on
  branch" renames the field on it (FR-002). `DiffRepository.get_created_node_uuids(diff_branch_name,
  tracking_id) -> list[str]` returns the UUIDs that the unmerged diff of the branch holds with the
  action "added" and no other action, each once and in order, from the stored diff only
  (`core/diff/query/created_node_uuids.py::DiffCreatedNodeUuidsQuery`). A node whose kind a
  migration of the branch changed is not left out, but the diff lists no field of it, so the
  planner refuses a rename of a field of a renamed kind instead (R5; T073g).
- The second case refuses each conflict on a field that the branch renamed. It compares no
  value, so the exit of FR-034 for this case is not built (open issue).
- `core/schema_change/factory.py::build_renamed_field_change_detector(diff_reader)` builds it.
- `SchemaElementKey.description` (`replay/name_lineage.py`) gives the phrase that names a kind or
  an element in a text, such as "the attribute 'serial' of 'InfraDevice'". The planner's refusals
  and the detector's messages use it.

### `RenamedKindNodeChangeDetector`

The refusal of a merge in which one side renamed a kind and the other side changed, after
`branched_from`, a node of that kind that was on the default branch at `branched_from` (FR-036,
"Nodes of a renamed kind"; owner, 2026-12-08; T073h). In
`core/schema_change/replay/renamed_kind_node_detector.py`.

```python
@dataclass(frozen=True)
class RenamedKindNodeRefusal:
    kind: str                           # the name at branched_from
    new_name: str
    renamed_by: ConflictSide
    node_ids: tuple[str, ...]           # at most SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES, in the order of the IDs
    nodes_total: int
    message: str


class RenamedKindNodeChangeDetector:
    def __init__(
        self,
        node_change_reader: RenamedKindNodeChangeReader,   # KindNodeChangeRepository
        lineage_builder: SchemaNameLineageBuilder,
    ) -> None: ...

    async def detect(self, *, plan: SchemaReplayPlan, branch: Branch) -> list[RenamedKindNodeRefusal]: ...
```

- It reads the kind renames of each side from the steps of `plan` with `SchemaNameLineageBuilder`,
  and reads the nodes only when a side renamed a kind: one query for each side that did.
- The branch renamed the kind: `get_nodes_changed_on_default_branch` counts a node whose old vertex
  has an `IS_PART_OF` or `IS_RELATED` edge, active or deleted, or an active `HAS_ATTRIBUTE` edge,
  that the default branch wrote after `branched_from`. A deleted `HAS_ATTRIBUTE` edge does not
  count: only a schema change removes an attribute, and the merge replays it on the new vertex
  (owner, 2026-12-08).
- The default branch renamed the kind: `get_nodes_given_an_attribute_on_branch` counts a node
  whose old vertex has an active `HAS_ATTRIBUTE` edge on the branch. A peer set, a node deleted
  and a value changed on the branch merge correctly (run on 2026-12-08), so they are not counted.
- A new value of an attribute writes only on the attribute's vertex, which both vertices of the
  node share, so it is never counted.
- `KindNodeChangeRepository(db, default_branch)` in
  `core/schema_change/kind_node_change_repository.py` runs `KindNodeChangesQuery`, which starts
  from the `node_kind` index, takes the statuses that count for each edge type
  (`edge_statuses: Mapping[DatabaseEdgeType, Sequence[RelationshipStatus]]`) and returns, for each
  kind, the first IDs and the total.
- The diff of the merge cannot answer this: its default branch side covers only the fields that
  the branch changed, and its branch side holds a node whose kind the branch changed as removed and
  added.
- `detect` returns the refusals of the kinds that the default branch renamed, then those that the
  branch renamed, each in the order of the kind's name. Texts: R5, "Nodes of a renamed kind".
- `core/schema_change/factory.py::build_renamed_kind_node_change_detector(db, default_branch_name)`
  builds it; `build_merge_schema_gate` calls it.

## New in `core/migrations/schema/`

### `MigrationNodeScope` and `MigrationNodeScopeResolver`

```python
class CreatedNodesScope(BaseModel):
    branches: list[str]              # the default branch and the global branch, in a merge
    created_from: Timestamp          # inclusive
    created_to: Timestamp            # exclusive


class BranchDiffNodesScope(BaseModel):
    diff_branch: str                 # the branch whose diff against the default branch names the nodes


MigrationNodeScope = CreatedNodesScope | BranchDiffNodesScope


class MigrationNodeScopeResolver:
    def __init__(self, db: InfrahubDatabase, diff_repository: DiffRepository) -> None: ...
    async def resolve(self, *, scope: MigrationNodeScope) -> list[str]: ...
```

- `CreatedNodesScope`: the distinct UUIDs of the nodes that have an `IS_PART_OF` edge on one of
  `branches` whose `from` is in the window, without the UUIDs that have an earlier `IS_PART_OF`
  edge on that branch. An edge that is closed still counts. The global branch holds the nodes of
  the branch-agnostic kinds (research, R7). The resolver sends one statement,
  `CreatedNodeUuidsQuery`, which runs one read for each branch (`UNWIND $branches`, then a `CALL`
  subquery for each branch). Each read seeks the index on `IS_PART_OF(from)` with
  `USING INDEX SEEK r:IS_PART_OF(from)`. The query returns every node kind, the schema kinds
  included: each migration selects the nodes of its own kinds.
- `BranchDiffNodesScope`: the UUIDs of the nodes of the branch's diff, without the four schema
  kinds. The resolver reads `DiffRepository.get_affected_node_uuids`, which returns the nodes of
  every action except `unchanged` (added, updated and removed), with
  `exclude_kinds=INTERNAL_SCHEMA_NODE_KINDS` (`core/schema/constants.py`).
- `resolve` uses an exhaustive `match` on the two forms, and returns each UUID once, in the order
  of the UUIDs.
- `SchemaApplyMigrationData` gains `node_scope: MigrationNodeScope | None = None`. `None` means
  every node, as today. The validations take no scope (research, R9).
- `MigrationScopeSelector`, in `core/migrations/schema/node_scope.py`, holds the rule that chooses
  which migrations take the scope, injected into `TaskSchemaPathMigrator`:

  ```python
  class MigrationScopeSelector:
      def scope_for(
          self, *, migration: SchemaUpdateMigrationInfo, data: SchemaApplyMigrationData, node_ids: list[str]
      ) -> list[str] | None: ...
  ```

  The selector reads the direction of the step from the form of `data.node_scope`:
  `CreatedNodesScope` is a step "branch on default branch", `BranchDiffNodesScope` is a step
  "default branch on branch", and with no scope it returns `None`.
  In a step "branch on default branch", it returns `node_ids` for each migration whose
  data is branch-aware or of a branch-agnostic kind, and `None`, for every node, for a migration whose data is
  branch-local. In a step "default branch on branch", it returns `node_ids` (the
  `BranchDiffNodesScope`) for every migration. A migration's data is branch-local when the kind
  is branch-local, or the attribute or relationship of the migration is. The branch support is
  read from the new schema of the migration, or from the previous schema when the new schema no
  longer holds the kind or the element, as after a removal (research, R7). The previous schema of
  a renamed kind is found by its ID (`SchemaMigration.get_previous_node_schema`).
- Every migration reads the schemas of its kinds, and of the kinds that inherit from them, only
  from the `previous_schema` and `new_schema` of its input, never from the schema that the branch
  it writes holds in memory (FR-031; research, R8). How the schemas reach a migration:
  - the kind of the migration: `SchemaMigration.previous_node_schema` and `new_node_schema`, as
    today;
  - the other kinds: `MigrationInput.new_schema_branch: SchemaBranch | None = None`, the new
    schema of the flow's payload. `TaskSchemaPathMigrator` passes it to `schema_path_migrate`
    inside `quote()`. `MigrationInput.get_new_schema_branch()` raises `ValueError` when a
    migration needs the schema and its input holds none;
  - no migration reads the previous `SchemaBranch`, so `MigrationInput` does not hold it.
- Which migration reads `MigrationInput.new_schema_branch`:
  - `NodeAttributeRemoveMigration`, for a generic with inheriting kinds: the query receives the
    schema and reads whether each inheriting kind defines the attribute itself;
  - `NodeRelationshipRemoveMigration`, always: the kinds that still declare the relationship;
  - `AttributeSupportsGeneratedSchemaMigration`, for a kind that does not generate a template
    and whose attribute changes its support of templates: whether the kind has a template kind;
  - `NodeAttributeAddMigration`, for a `NumberPool` attribute: it passes the schema to
    `SchemaNumberPoolUpserter.upsert_number_pool(schema_branch=...)`.
- Not changed (research, R8, "The number pool path"): the number pool path of
  `NodeAttributeAddMigration` still reloads the schema that the branch holds in memory
  (`update_branch_registry`) and allocates the numbers of the existing nodes through
  `NodeManager`, which reads that schema. `SchemaReplayPlanner` refuses the merge that would
  reach it with a kind that only the given schemas hold (T032a; owner, 2026-12-06).
- `SchemaApplyMigrationData` gains `operation_ats: list[Timestamp]`, which the flow puts in
  `MigrationInput.operation_ats`.
- The flow `schema_apply_migrations` resolves the database at its top, builds `DiffRepository`
  and `MigrationNodeScopeResolver`, and injects the resolver into `SchemaMigrationRunner`
  (`core/migrations/schema/runner.py`) and `MigrationScopeSelector` into
  `TaskSchemaPathMigrator`. The runner resolves the scope once, after it registered the
  migrations, and resolves nothing when the payload has no scope or no migration. It passes the
  IDs to `SchemaPathMigrator.migrate(migration, data, node_ids)`, where `node_ids` is `None`
  when the payload has no scope. The migrator passes the IDs that the selector returns to
  `schema_path_migrate` inside `quote()`, and `data.operation_ats` as the task's
  `operation_ats`.

## Changed in `core/schema/update_coordinator.py`

`SchemaUpdateCoordinator.execute`:

- `application_id` becomes `step_id: str | None`, with the same meaning: the record that the
  migrations report to.
- New keyword arguments `node_scope: MigrationNodeScope | None = None` and
  `operation_ats: Sequence[Timestamp] = ()`. Both go to the migrations only. The schema save
  stamps the step's timestamp with today's node write queries (research, R8).
- The coordinator takes a `SchemaUpdateMigrationRunner` at construction and stops taking
  `migration_executor` per call. Its private `_run_migrations`, `_run_migrations_via_workflow` and
  `_run_migrations_directly` move to the runner. The coordinator has no public `run_migrations`
  method, so it keeps one entry point (owner, 2026-12-06).

New component, in `core/schema/migration_runner.py`:

```python
class SchemaUpdateMigrationRunner:
    def __init__(
        self,
        executor: MigrationExecutor,       # WORKFLOW or DIRECT, chosen by the entry point
        workflow: InfrahubWorkflow | None = None,   # required for WORKFLOW
    ) -> None: ...

    async def run(
        self,
        *,
        branch: Branch,
        origin_schema: SchemaBranch,
        candidate_schema: SchemaBranch,
        at: Timestamp,
        migrations: list[SchemaUpdateMigrationInfo],
        context: InfrahubContext | None,
        user_id: str,
        step_id: str | None,
        node_scope: MigrationNodeScope | None,
        operation_ats: Sequence[Timestamp],
    ) -> tuple[list[str], Exception | None]: ...
```

- Runs the migrations through the workflow or directly, as the private path of the coordinator
  does today, and returns the error messages and the exception that they raised. It raises
  `RuntimeError` when the executor is `WORKFLOW` and the workflow or the context is missing: for
  a missing workflow when it is built, and for a missing context in `run`.
- `MigrationExecutor` moves to `core/schema/migration_runner.py` with the runner.
- The property `requires_context` is true when the executor is `WORKFLOW`.
  `SchemaUpdateCoordinator.execute` reads it before any write and raises `RuntimeError` when the
  update has migrations and no context, as it does today.
- It writes no schema, changes no registry schema and no branch hash, and never rolls back.
  `SchemaUpdateCoordinator.execute` rolls back on the result; `SchemaReplayStepRunner` raises
  `MigrationError`, or the exception of the migrations, for a step that saves no schema.

## Changed in `core/schema_change/`

### `SchemaCandidateBuilder.from_operations`

- Gains `enforce_update_support: bool = True`, passed to `validate_update`.
- Gains `operation_positions: Sequence[int] | None = None`. When it is given, the builder sets
  the `operation_position` of each cause of each migration and constraint to the stored position
  at that index, so a step that leaves out an operation links its records to the right operation
  (research, R8). The planner and the step runner both pass it. It raises `ValueError` when
  `operation_positions` does not hold one position for each operation.

### The repositories of the records

The records are written by three repositories, one for each record, each built with `db`. Each
protocol of "Protocols" below maps to one of them. This pull request holds the first two;
`SchemaChangeImpactRepository` moved to a following pull request with the before-merge result
(owner, 2026-12-07).

#### `SchemaChangeRepository` (`core/schema_change/repository.py`)

The loads, the reads of applied schema changes, and the writes of the rebase.

Changed methods: `create_schema_change` creates the application, one step with the direction
`direct`, and the edges of data-model.md. `mark_applied`, `mark_failed`,
`mark_failed_if_running`, `create_migration_records` and `set_migration_records_status` take a
`step_id` where they took an `application_id`, and set the step's status with the application's.
`create_migration_records` links each record to the operations of its causes, found through the
step's schema change and matched by their stored `position` (research, R1).

New methods:

| Method | Behaviour |
| --- | --- |
| `list_applied_schema_changes(*, ranges: Sequence[AppliedSchemaChangeRange]) -> dict[str, AppliedSchemaChanges]` | One query for every range. A range names a branch, `applied_after` (or none) and `applied_at_or_before` (or none). For each branch, it returns the applied schema changes in the range, in version order, with their operations, and the highest applied version of the branch, which is one fact of research, R13. The merge passes the branch with no bound and the default branch with `applied_after=branched_from`; the rebase passes the default branch with its old and new `branched_from`. |
| `move_operation_names(*, branch: str, operations_by_schema_change: Mapping[str, Sequence[SchemaOperation]]) -> None` | Rewrites the stored operations and the summaries of the branch's schema changes. Each schema change is given with all its operations in their stored order. The write changes only `kind`, `element_name`, `value` and `previous_value` of an operation, and `summary` of a schema change. It leaves `updated_at` and `updated_by` of the schema change, and the `summary` of its steps, as they are (decided without the owner on 2026-12-07). It leaves a schema change of another branch, or one that is not `applied`, as it is. For the rebase; it runs in the caller's transaction. |
| `replace_with_upgrade_schema_change(*, branch: str, operation_groups: Sequence[Sequence[SchemaOperation]], version: int, parent_id: str \| None, at: Timestamp) -> list[str]` | Deletes the branch's schema changes with their steps and records, and creates one applied schema change with the source `upgrade` and no step for each group of `operation_groups` that is not empty: the renames first, then every other operation (research, R18). For the rebase; it runs in the caller's transaction. The deletion runs without batches, because `CALL { ... } IN TRANSACTIONS` needs an auto-commit transaction; the branch holds only the schema changes loaded between the upgrade and its rebase (research, R18, "Why replaces"). Returns the ID of each schema change created, in the order of the groups. Decided without the owner on 2026-12-07: the first schema change created takes `version` and `parent_id`, and the second takes `version + 1` and the first as its parent; both are created and applied at `at` by the system user (`SYSTEM_USER_ID`), because the method takes no user; the deletion takes every schema change of the branch, whatever its status, with its operations, and the applications of its loads (the applications whose `branch` is the branch) with their steps and records; a step of a merge application or of an impact that is linked to a deleted schema change is kept and loses that edge, as the deletion of a branch does for an applied merge. |

`AppliedSchemaChangeRange(branch: str, applied_after: Timestamp | None = None, applied_at_or_before:
Timestamp | None = None)` and `AppliedSchemaChanges(schema_changes: tuple[StoredSchemaChange, ...],
highest_version: int | None)` are frozen dataclasses of `core/schema_change/repository.py`.
`highest_version` is the highest applied version of the branch whatever the range, and none for a
branch with no applied schema change. The result has one entry for each range, by branch name.
`list_applied_schema_changes` raises `ValueError` when two ranges name the same branch (decided
without the owner on 2026-12-07).

`delete_branch_schema_changes` follows "What the deletion of a branch deletes" in data-model.md.

#### `MergeApplicationRepository` (new, `core/schema_change/merge_application_repository.py`)

The application of a merge, its steps, their validation records, the copies and the recovery.

| Method | Behaviour |
| --- | --- |
| `create_merge_application(*, branch: str, source_branch: str, at: Timestamp, steps: Sequence[PlannedStep], user_id: str) -> CreatedMergeApplication` | Creates the application `running` and its steps, each linked to its schema change. Returns the ID of the application and of each step. One statement. Decided without the owner on 2026-12-07: `steps` holds the planned steps in their order, and the repository takes from each one its direction, the summary and the ID of its schema change, and its left-out operations; a step with no operation is stored as `skipped`, every other step as `waiting`; it raises `ValueError` for no step, and `QueryError`, with nothing created, when the schema change of a step is not stored. |
| `mark_step_running(*, step_id, at) -> bool` | Sets `running` and `at`. False when the step is not stored. |
| `mark_step_applied(*, step_id) -> bool` | |
| `create_validation_records(*, step_id: str, validations: Sequence[ValidationOutcome]) -> None` | One statement, which also links each record to the operations of its causes, found through the step's schema change. Raises `QueryError` when the step is not stored. The position of a record is the index of its outcome. |
| `create_final_validation_records(*, application_id: str, validations: Sequence[ValidationOutcome]) -> None` | The same, under the application of a merge, with no link. Raises `QueryError` when the application is not stored. |
| `complete_merge_application(*, application_id: str, default_branch: str, copies: Sequence[SchemaChangeCopy], parent_id: str \| None, user_id: str) -> bool` | The statement of research, R3. `copies` holds, for each applied step "branch on default branch", in version order, the ID of its step, its version and its applied operations as `PlannedStep.operations` holds them, in the default branch's names, with their stored positions. It also moves the links of each step's migration records to the copy's operations. Decided without the owner on 2026-12-07: `parent_id` is the parent of the first copy, and each next copy has the copy before it as its parent, because the repository creates the IDs of the copies; the repository builds the summary of each copy from the copy's operations, as its other writes do; it reads the steps of the application before the statement, takes the `at` of each step as `created_at` and `applied_at` of its copy and of the copy's operations, takes the `source` of the schema change that the step read, and sets `updated_at` to the time of the write; it raises `ValueError`, with nothing written, for a copy whose step is not an applied step "branch on default branch" of the application that is still linked to the schema change in `source_schema_change_id`; it returns False when the application is not stored. |
| `close_merge_application(*, application_id: str, status: SchemaChangeApplicationStatus, error: str, user_id: str) -> bool` | Sets `refused`, `failed` or `rolled_back`, and the steps and migration records as data-model.md states. `MergeSchemaGate` calls it with `refused` right after `create_merge_application` to store a refused application. The orchestrator calls it after the rollback of a failed merge. Decided without the owner on 2026-12-07: each step and record changes by the status that it has: a `waiting` step becomes `not_reached`, a `running` step `failed` with the error, a `waiting` migration record `cancelled`, a `running` one `failed` with the error added to its errors; an `applied` step and an `applied` migration record become `rolled_back` only when the status given is `rolled_back`, so a later call with `rolled_back` on a `failed` application rolls them back; a `skipped` step stays `skipped`; any other status raises `ValueError`; it returns False when the application is not stored. |
| `undo_merge_completion(*, application_id: str) -> bool` | Moves the steps of an `applied` application back to the schema changes in `source_schema_change_id`, with the links of their migration records mapped back to the stored positions, then deletes the copies. For the recovery. Can run twice. Decided without the owner on 2026-12-07: it reads the steps first, and the stored position of the n-th operation of a copy is the n-th position from 0 that the step's `left_out_operations` does not hold; it changes no status; it returns True when the application is stored, whether or not a step was moved; a step whose schema change in `source_schema_change_id` is no longer stored is left with no schema change. |
| `delete_unapplied_merge_applications(*, source_branch: str, batch_size: int) -> int` | FR-011. Returns the number of applications deleted. Decided without the owner on 2026-12-07: it deletes every application of the branch whose status is not `applied`, a `running` one included, as the deletion of a branch does; it runs `CALL { ... } IN TRANSACTIONS`, so it needs an auto-commit transaction and has no form for a caller's transaction. |
| `get_merge_application(*, source_branch: str, merge_at: Timestamp) -> MergeApplicationRecord \| None` | The application of the merge of `source_branch` whose `at` is `merge_at`, with the `at` of each step. The recovery uses it. |
| `get_failed_migration(*, step_id: str) -> SchemaChangeMigration \| None` | New. The first migration record of the step, by position, whose status is `failed` or `running`: the migration that returned errors, or the migration that raised. Nothing when there is none. `MergeSchemaStepApplier` reads it after a step fails in its migrations, before the rollback. |
| `get_latest_merge_application(*, source_branch: str, not_before: Timestamp \| None = None) -> MergeApplicationRecord \| None` | The most recent application of a merge of the branch whose `at` is not earlier than `not_before`, for the query of FR-029 (`InfrahubSchemaChangeMergeApplication`, `graphql/queries/schema_change.py`) and, in a following pull request, the `merge_application` field of the before-merge result. |

The frozen dataclasses of `core/schema_change/merge_application_repository.py` (decided without the
owner on 2026-12-07):

- `CreatedMergeApplication(application_id: str, step_ids: tuple[str, ...])`, with the step IDs in
  the order of the steps given.
- `SchemaChangeCopy(step_id: str, version: int, operations: tuple[SchemaOperation, ...],
  operation_positions: tuple[int, ...])`. It raises `ValueError` with no operation, or without one
  stored position for each operation.
- `MergeApplicationRecord(application: SchemaChangeApplication, steps: tuple[SchemaChangeStep, ...])`,
  with the steps in the order of their position, and the property `step_timestamps`, the `at` of
  each step that started.

`mark_step_running(*, step_id: str, at: Timestamp) -> bool` and
`mark_step_applied(*, step_id: str) -> bool` change the step whatever its status.
`core/schema_change/factory.py::build_merge_application_repository(db)` builds the repository.
`SchemaChangeRecordSerializer` gains `left_out_operations_to_text` and
`validation_to_create_parameter`.

#### `SchemaChangeImpactRepository` (new, `core/schema_change/impact_repository.py`)

Moved to a following pull request with the before-merge result (owner, 2026-12-07; T088).

| Method | Behaviour |
| --- | --- |
| `replace_impact(*, impact) -> str` | Creates the impact with its steps, migration records and validation records, with the links of the migration and validation records to the operations of each step's schema change, and deletes the impact of the same branch and `impact_type` before it, in one transaction. Returns the ID of the new impact. |
| `get_impact(*, branch, impact_type) -> SchemaChangeImpactRecord \| None` | The impact of a branch and type, with its facts and the ID of each step. Every other read of the impact's steps and records takes its ID. |

### `SchemaChangeHistoryReader`

- `list_applications` follows the two step edges from a schema change, and returns each
  application once.
- New: `list_steps(*, parent_ids, limit, offset)` for applications,
  `list_impact_steps(*, impact_ids, limit, offset)` for impacts (moved to a following pull
  request with the before-merge result; T088),
  `list_validations(*, step_ids, limit, offset)` for the validations of steps, and
  `list_parent_validations(*, parent_ids, limit, offset)` for the validations that hang from an
  application directly, which the final check of a merge writes.
- `list_migrations` takes `step_ids`.
- New: `list_step_schema_changes(*, step_ids) -> dict[str, SchemaChange]`, which returns the
  schema change that each step is linked to. A step that is linked to none has no key. The
  GraphQL field `schema_change` of a step reads it through a loader.
- `list_operation_migrations` keeps its signature and reads the records through the step and its
  application (research, R1). It never reads a planned record of an impact.
- New: `get_failing_nodes(*, validation_ids) -> dict[str, StoredFailingNodes]`, which returns the
  total and the two lists of each validation: `StoredFailingNodes(total, node_ids, details)`. A
  validation that is not stored has no key. It raises `ValueError` for a record whose two lists
  differ in length.
- `list_validations` and `list_parent_validations` return
  `SchemaChangeValidationPage(count, validations: list[SchemaChangeValidationSummary])`
  (owner, 2026-12-08, T080a). `SchemaChangeValidationSummary` (`core/schema_change/models.py`,
  frozen) holds the fields of `SchemaChangeValidation` without `failing_node_ids` and
  `failing_node_details`, so a caller cannot read an empty list while `failing_nodes_total` is
  above 0. The page queries project the other properties only, so a page of 500 validations does
  not read up to 1,000 IDs and details for each record, and
  `SchemaChangeRecordSerializer.validation_summary_from_properties` builds each summary. Only
  `get_failing_nodes` reads the lists. The serializer has no method that reads a whole
  `SchemaChangeValidation`, since no caller reads one.
- New: `list_validation_causes(*, validation_ids) -> dict[str, list[StoredRecordCause]]` and
  `list_migration_causes(*, migration_ids) -> dict[str, list[StoredRecordCause]]`, which return,
  for each record, its `cause` and the key of each linked operation, in the order of the
  operation's position. Both moved to a following pull request with the before-merge result
  (T088).

## New in `core/merge/`

### `MergeSchemaGate`

The checks of the schema changes before any write of one merge, in the order of research, R11.
One call from `GraphMerger.merge`, under the diff lock, in `core/merge/schema_gate.py`.

```python
@dataclass(frozen=True)
class MergeSchemaGateResult:
    plan: MergeSchemaPlan
    application_id: str | None                  # None when the plan has no step
    step_ids: tuple[str, ...]                   # in the order of the plan's steps


class MergeSchemaGate:
    def __init__(
        self,
        plan_builder: MergeSchemaPlanSource,         # MergeSchemaPlanBuilder
        renamed_field_detector: RenamedFieldChangeDetector,
        renamed_kind_detector: RenamedKindNodeChangeDetector,
        conflict_gate: DataConflictGate,
        before_merge_check: BeforeMergeCheck,
        records: MergeApplicationStore,              # MergeApplicationRepository
        source_branch: Branch,
        destination_branch: Branch,
    ) -> None: ...

    async def check(self, *, merge_at: Timestamp, user_id: str) -> MergeSchemaGateResult: ...
```

`check` runs, in this order:

1. It deletes the application of the previous merge that is not `applied`, and builds the plan.
   When a step has a refusal, it stores the application as `refused` with its steps and raises
   `MergeSchemaChangesRefusedError`.
2. It refuses the two cases of FR-034 with `renamed_field_detector` (research, R29), and the nodes
   of a renamed kind that the other side changed with `renamed_kind_detector` (T073h); both run,
   and one refusal lists the texts of both, those of FR-034 first. Such a refusal belongs to no step. It is stored as every refusal of the plan: the application
   `refused` with the text of FR-034 as its `error`, its steps `not_reached`, and
   `MergeSchemaChangesRefusedError` raised.
3. It calls `conflict_gate.check`, so that a merge refused by a conflict on data runs no
   validation and stores no application.
4. It asks `before_merge_check` for the outcome of the plan's validations.
   - `BeforeMergeCheck` is a protocol with one method,
     `outcomes(*, branch, default_branch, plan, user_id) -> dict[str, list[ValidationOutcome]]`,
     keyed by the ID of the schema change.
   - User Story 1 gives it `UnstoredBeforeMergeCheck`, which runs `StepValidationRunner` for each
     planned step and stores nothing.
   - User Story 2 gives it `BeforeMergeResultCalculator`, which uses or calculates the stored
     result (research, R14).

   It raises `MergeSchemaChangesRefusedError`, after storing the application as `refused`, when
   a validation failed. Otherwise it creates the application and its steps.

To store the application as `refused`, `check` calls `create_merge_application`, then
`close_merge_application` with `refused` and the refusal text.

Decided without the owner on 2026-12-07 (T072), for the owner to verify:

- `check` takes `merge_at`, which the contract did not state: `create_merge_application` needs
  the merge timestamp as the `at` of the application, which the recovery matches with the
  branch's `merge_started_at` (research, R10). `GraphMerger.merge` passes its `at` (T073).
- The data conflict gate runs for every merge, also when the plan has no step: it replaces
  `GraphMerger._validate_no_unresolved_conflicts`. `before_merge_check` is not asked for a plan
  with no step.
- A validation failed when its outcome's `result` is not `passed`.
- The text of `MergeSchemaChangesRefusedError` is the `error` of the refused application. A plan
  in which both sides renamed an element holds the refusal on a step of each direction, so the
  text has one line for each.
- The previous application is deleted with the batch size
  `SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE = 500` (`core/schema_change/constants.py`).
- The gate writes no log. `MergeSchemaChangesRefusedError` is registered with
  `@suppress_traceback_in_logs`.
- `core/merge/builder.py::build_merge_schema_gate(*, db, plan_builder, renamed_field_detector,
  conflict_gate, before_merge_check, source_branch, destination_branch)` builds it with
  `MergeApplicationRepository`. `build_branch_merge_orchestrator` calls it with
  `build_unstored_before_merge_check()` and passes the gate to `GraphMerger` (T078).

With no step in either direction, `check` stores nothing and returns an empty plan with no
application ID. `GraphMerger.merge` returns the result to the orchestrator.
`MergeSchemaChangesRefusedError` is a `MergeRefusedError`, so the merge of a proposed change
returns its message with no change (research, R11).

### `MergeSchemaStepApplier`

Runs the steps of one merge after the graph merge, then the final check and the completion, in
`core/merge/schema_step_applier.py`.

```python
class MergeSchemaStepApplier:
    def __init__(
        self,
        step_runner: SchemaReplayStepRunner,
        validation_runner: StepValidationRunner,     # the final check
        records: MergeApplicationStore,              # MergeApplicationRepository
        metadata_store: SchemaVertexMetadataStore,   # SchemaVertexMetadataRepository
        version_resolver: SchemaChangeVersionResolver,
        lock_registry: InfrahubLockRegistry,
        schema_manager: SchemaManager,
        source_branch: Branch,
        destination_branch: Branch,
    ) -> None: ...

    async def apply(
        self, *, gate_result: MergeSchemaGateResult, merge_at: Timestamp, context: InfrahubContext, user_id: str
    ) -> SchemaDiff | None: ...
```

- Returns `None`, and does nothing, when `gate_result` holds no application.
- Before the first step that saves the schema, it calls `metadata_store.copy_previous_metadata()`
  once (research, R8; FR-033). `SchemaVertexMetadataRepository.copy_previous_metadata`
  (`core/merge/schema_vertex_metadata.py`) runs `SchemaVertexMetadataCopyQuery`.
- It runs the steps "default branch on branch", then the steps "branch on default branch". It
  creates each step's timestamp, passes it to `SchemaReplayStepRunner.run(..., at=...)`, and
  keeps the timestamp of each step that started.
- It then runs the final check (research, R9, rule 4) with `validation_runner`, on the default
  branch's schema after the last step, read from `schema_manager`, and stores its outcomes under
  the application with `create_final_validation_records`.
- It then calls `complete_merge_application` under `lock_registry.global_schema_lock()`.
- It returns the difference between the default branch's schema before the merge and after it,
  for the event of the merge.
- Errors, each raised `from` its cause, each holding `step_timestamps`, the timestamp of each step
  that started, so the orchestrator receives them as a value for the rollback:
  - `MergeSchemaStepFailedError(schema_change_summary, version, failed_part, schema_path,
    step_timestamps)` when a step fails. `failed_part` names the save, the write of the step's
    status, or the migration that failed, with its name and `schema_path`. The error that reaches
    the applier does not hold them: `MigrationError` holds only a message
    (`backend/infrahub/exceptions.py`), and `SchemaUpdateMigrationRunner.run` returns messages and
    an exception. They come from the step's migration records: the migration flow writes one
    record for each migration of the step, with its `migration_name` and its schema path
    (`core/schema_change/application_migration_recorder.py::ApplicationMigrationRecorder`), sets a
    migration that returns errors to `failed`, and leaves a migration that raises `running`. After
    a step fails in its migrations, the applier reads that record with the new method
    `get_failed_migration`. The recorder logs a record that it cannot write and does not raise, so
    when no record is found, `failed_part` names the migrations of the step with no name and path.
    It is also raised, with the completion as its `failed_part` and no schema change, when
    `complete_merge_application` fails;
  - `MergeFinalCheckFailedError(outcomes, step_timestamps)` when the final check fails. It holds
    the failed outcomes.

  Neither is a `MergeFailedError`, and neither reaches the user: the orchestrator builds the
  reason of the `MergeFailedError` of research, R10, from these errors only, after the rollback.

  Decided without the owner on 2026-12-07 (`backend/infrahub/exceptions.py`):

  - `MergeSchemaStepFailedError(schema_change_summary: str | None, version: int | None,
    failed_part: str, schema_path: SchemaPath | None, step_timestamps: Sequence[Timestamp])`.
    `failed_part` is a phrase that the applier writes, never the text of an error. The unit tests
    use these phrases: "the save of the schema", "the write of its status", "the migration
    <migration name>", "its migrations", and, with no schema change, "the write of the schema
    changes of the default branch". Its text is `the schema change '<summary>' (version <n>)
    failed in <failed_part>`, followed by ` on <schema path>` when `schema_path` is given, or
    `<failed_part> failed` with no schema change.
  - `MergeFinalCheckFailedError(outcomes: Sequence[ValidationOutcome], step_timestamps:
    Sequence[Timestamp])`. Its text is `the final check failed.` followed by the sentence of each
    outcome, joined with a space: `The validation <constraint> of <element> failed for <total>
    nodes.`, or `The validation <constraint> of <element> could not run.` for an outcome with an
    error, where `<element>` reads "the attribute 'serial' of 'InfraDevice'" or "the kind
    'InfraDevice'". The text holds no detail of a node and no error text of a validation.
  - `ValidationOutcome.describe(*, operations: Sequence[SchemaOperation]) -> str` writes that
    sentence, followed by its causes ("Cause: the change of 'optional' on the attribute 'serial'
    of 'InfraDevice'.") when `operations`, the stored operations of the schema change, index them.
    It calls `core/schema_change/validation_phrases.py::describe_validation_outcome`, whose
    `OperationPhraser(quote_kinds)` holds the phrases that `ValidationRefusalRenderer` uses too.
  - A schema path is written with `SchemaPath.get_path()`, for example
    `schema/InfraDevice/serial/optional`.
  - `MergeFailedError(branch_name: str, reason: str | None = None, advice: str | None = None)`:
    its text is `Failed to merge branch '<name>'`, followed by `: <reason>` when a reason is
    given, then by a full stop and the advice when an advice is given. It keeps `reason` as an
    attribute. `GraphMerger.merge` raises it for a failed graph merge with the reason
    `GRAPH_MERGE_FAILED_REASON` ("the merge of the branch's data failed, and the task log of the
    merge holds its error"; decision 94).
    `orchestrator.build_merge_failed_error(*, branch_name, error, rolled_back)` gives the advice
    "The merge was rolled back and the default branch is unchanged. Fix the cause and merge
    again." when the rollback succeeded, and "The merge could not be rolled back. An
    administrator runs `infrahub recover merge`." when it did not run or failed.
  - `MergeSchemaChangesRefusedError(steps: Sequence[PlannedStep], refusals: Sequence[str],
    validations: Mapping[str, Sequence[ValidationOutcome]])`. `steps` holds the planned steps in
    their order, `refusals` the refusals that belong to no step, and `validations` the outcomes of
    each schema change by its ID. Its text has one line for each refused step
    (`Schema change '<summary>' (version <n>): <refusal>`), then each refusal of `refusals`, then
    one line for each outcome that did not pass
    (`Schema change '<summary>' (version <n>): ` and the sentence of `ValidationOutcome.describe`
    with the step's stored operations), then, after those lines, "Fix the nodes that the merge
    application lists, and merge again.". It raises `ValueError` when it has nothing to list. It
    keeps only its text, because Prefect pickles it when it leaves the flow `merge_branch`.

  Decided without the owner on 2026-12-07 (T072), for the owner to verify:

  - A step with no operation, which the gate stored as `skipped`, is not given to the step
    runner, gets no timestamp and gets no copy.
  - The timestamp of a step is the current time, or one microsecond after the timestamp before
    it (the merge timestamp for the first step) when the clock does not read later. The
    timestamps of a merge are then distinct and in the order of the steps.
  - Node scopes (research, R7): `BranchDiffNodesScope(diff_branch=<source branch>)` for a step
    "default branch on branch"; `CreatedNodesScope(branches=[<default branch>, "-global-"],
    created_from=<branched_from of the plan> + 1 microsecond, created_to=<merge timestamp>)` for
    a step "branch on default branch".
  - `operation_ats` of a step holds the merge timestamp, then the timestamp of each earlier step
    that started.
  - `failed_part` of a failed step: "the write of its status" for
    `SchemaChangeStepNotFoundError`; otherwise "the migration <name>", with its schema path, when
    `get_failed_migration` returns a record; otherwise "the save of the schema" for a step that
    saves the schema and "its migrations" for a step that only migrates. A write of the status
    that raises a database error is therefore named as the save or the migrations. When
    `get_failed_migration` raises, the applier logs the error and names no migration.
  - Two more failures are raised as `MergeSchemaStepFailedError` with no schema change, because
    the rollback needs the timestamps: the copy of the metadata ("the copy of the metadata of
    the schema failed"), and a final check that could not run or whose records could not be
    written ("the final check failed"). These are two phrases more than the five of T067.
  - The final check builds its validation with `ancestor_schema.validate_update(other=<schema
    after the last step>, diff=..., enforce_update_support=False)`, so a change of the default
    branch to a property that has no migration, as a core schema update makes, gives no error
    and no constraint. It runs on the default branch with `is_isolated=True`. Its outcomes are
    stored before `MergeFinalCheckFailedError` is raised.
  - The completion reads the next version with `version_resolver.resolve_next(branch=<default
    branch>)` and calls `complete_merge_application` inside one hold of
    `lock_registry.global_schema_lock()`. The copies take that version and the following ones,
    and `parent_id` is the parent that the resolver returns. A completion that returns False
    (the application is not stored) raises the same error as one that raises.
  - `apply` raises `ValueError`, before any step, when the plan holds an application and no
    `ancestor_schema`.
  - A cancellation is not caught, so it reaches the orchestrator without the timestamps of the
    steps. T074 can read them with `get_merge_application`, as the recovery does.
  - `core/merge/builder.py::build_merge_schema_step_applier(*, db, step_runner, lock_registry,
    schema_manager, source_branch, destination_branch)` builds it with
    `MergeApplicationRepository`, `SchemaVertexMetadataRepository`, a `StepValidationRunner` on
    `WorkflowMigrationValidator`, and `build_schema_change_version_resolver`.
    `build_branch_merge_orchestrator` calls it and passes the applier to the orchestrator (T078).

### `MergeSchemaPlanBuilder`

Reads what the planner needs and calls it.

```python
class MergeSchemaPlanBuilder:
    def __init__(
        self,
        schema_source: MergeSchemaSource,            # SchemaManager
        schema_reader: StoredSchemaReader,           # DatabaseStoredSchemaReader
        records: StoredSchemaChangeReader,           # SchemaChangeRepository
        resolution_reader: SchemaConflictResolutionReader,
        planner: SchemaReplayPlanner,
    ) -> None: ...

    async def build(self, *, source_branch: Branch, destination_branch: Branch) -> MergeSchemaPlan: ...
```

- `MergeSchemaPlan` holds the `SchemaReplayPlan`, the resolutions and the three facts of
  research, R13.
- `MergeSchemaPlan(plan: SchemaReplayPlan, resolutions: SchemaConflictResolutions,
  ancestor_schema: SchemaBranch | None, branch_version: int | None,
  default_branch_version: int | None, branched_from: str)`, a frozen dataclass (decided without
  the owner on 2026-12-07, with T070):
  - `ancestor_schema` is the schema of the default branch at `branched_from`, which the final
    check of `MergeSchemaStepApplier` compares with the schema after the last step; the applier
    has no database session to read it again. It is `None` when neither side has a schema change.
  - `branch_version` and `default_branch_version` are the highest applied version of each side,
    whatever the range, and `None` for a side that applied no schema change.
  - When neither side has a schema change, the builder does not call the planner: the plan has no
    step, its `final_schema` is the registry schema of the default branch, and the resolutions
    are empty, because the conflicts are read against the schema at `branched_from`.
- The schemas of both sides are the registry schemas, without a copy: the planner changes none of
  the schemas it receives.
- `core/merge/builder.py::build_merge_schema_plan_builder(*, db, diff_repository, schema_reader)`
  builds it with `registry.schema`, the reader it is given, `SchemaChangeRepository`,
  `SchemaConflictResolutionReader` and the planner.
- Reads the schema changes of both branches, and the highest applied version of each, in one call
  of `list_applied_schema_changes`, with the branch and with the default branch from
  `branched_from`.
- Loads the schema at `branched_from` with `StoredSchemaReader.load_schema`, only when at least one
  side has a schema change.

### `StoredSchemaReader` and `DatabaseStoredSchemaReader`

Built by T107 (owner, 2026-12-08, decision 53).

```python
# core/schema_change/protocols.py
class StoredSchemaReader(Protocol):
    async def load_schema(self, *, branch: Branch, at: Timestamp | None = None) -> SchemaBranch: ...

# core/merge/stored_schema_reader.py
class DatabaseStoredSchemaReader(StoredSchemaReader):
    def __init__(self, db: InfrahubDatabase, schema_manager: SchemaManager) -> None: ...
```

- `DatabaseStoredSchemaReader` calls `SchemaManager.load_schema_from_db`.
- The component registry builds it (`dependencies/builder/merge/stored_schema_reader.py`,
  `StoredSchemaReaderDependency`, on `registry.schema`). The registry key is the concrete class,
  because mypy refuses a protocol as `type[T]` (`type-abstract`); a test reader subclasses it.
- `build_branch_merge_orchestrator` gets it from the component registry and gives the same
  instance to the plan builder and to `DestinationSchemaRealigner`, which it builds. The
  realigner itself is not in the component registry.
- `infrahub recover merge` builds `DatabaseStoredSchemaReader` on its own schema manager, which
  holds the internal and core schema without the registry.
- Test reader: `tests/component/core/merge/memory_kinds_schema_reader.py`,
  `StoredSchemaReaderWithMemoryKinds` adds each node and generic that the default branch holds in
  memory and the stored schema lacks; `stored_schema_with_memory_kinds()` tracks it in the
  component registry inside a block and tracks the production builder again after it.

### `BeforeMergeCheck` and `UnstoredBeforeMergeCheck`

In `core/merge/before_merge_check.py` (T071; the details below were decided without the owner on
2026-12-07).

```python
class BeforeMergeCheck(Protocol):
    async def outcomes(
        self, *, branch: Branch, default_branch: Branch, plan: MergeSchemaPlan, user_id: str
    ) -> dict[str, list[ValidationOutcome]]: ...


class UnstoredBeforeMergeCheck(BeforeMergeCheck):
    def __init__(self, validation_runner: StepValidationRunner) -> None: ...
```

- `UnstoredBeforeMergeCheck.outcomes` runs `StepValidationRunner.run` for each step of
  `plan.plan.branch_on_default`, with `branch`, the step candidate's `schema` and `validation`,
  `skip=step.replaced_constraints` and `is_isolated=False`. It reads neither `default_branch` nor
  `user_id`, and stores nothing.
- At most `SCHEMA_CHANGE_STEP_VALIDATION_CONCURRENCY` steps are validated at the same time.
- The result has one entry for each step, in the order of the steps, keyed by the ID of the
  schema change. A step with no constraint to validate has an empty list.
- It raises `ValueError`, before any validation, when a step holds no candidate: the gate refuses
  a plan with a refused step before it calls the check.
- `core/merge/builder.py::build_unstored_before_merge_check()` builds it with
  `WorkflowMigrationValidator`.

### `SchemaVertexMetadataCopyQuery` and `SchemaVertexMetadataRepository`

In `core/merge/schema_vertex_metadata.py` (T072a; the details below were decided without the
owner on 2026-12-07).

- `SchemaVertexMetadataCopyQuery(batch_size: int, in_transaction: bool)`. It matches the vertices
  by the labels of `core/schema/constants.py::INTERNAL_SCHEMA_NODE_KINDS`, on every branch, and
  writes each one with its attribute and relationship vertices. With `in_transaction` false, one
  transaction writes `batch_size` schema vertices with their attribute and relationship vertices;
  with `in_transaction` true the query is one statement and does not read `batch_size`. It returns
  nothing.
- `SchemaVertexMetadataRepository(db).copy_previous_metadata() -> None` runs it with
  `SCHEMA_VERTEX_METADATA_COPY_BATCH_SIZE` and `db.is_transaction`. It satisfies the protocol
  `SchemaVertexMetadataStore`, which T072 defines.
- A vertex with no `updated_at` loses its `previous_updated_at`, so the rollback restores no
  value on it, as before the copy.

### `DataConflictGate`

A protocol with one method, `check(*, source_branch: Branch) -> None`, in
`core/merge/conflict_gate.py`, with two implementations that read the conflicts of the branch's
diff through `BranchDiffReader`:

- `RefuseEveryConflictGate`: the direct merge. It refuses every conflict, resolved or not, with
  the text of today's check of `merge_branch_mutation`.
- `RefuseUnresolvedConflictGate`: the merge of a proposed change. It refuses a conflict with no
  selected branch or that cannot be resolved, as `GraphMerger._validate_no_unresolved_conflicts`
  does today.

No component crosses a flow boundary (`dev/guidelines/backend/prefect-payloads.md`), so the flow
`core/branch/tasks.py::merge_branch` builds the gate at its top from a plain value, its
`proposed_change_id`: `RefuseEveryConflictGate` when it is not set, as for the `BRANCH_MERGE`
workflow that `merge_branch_mutation` submits, and `RefuseUnresolvedConflictGate` when
`merge_proposed_change` sets it. `merge_branch` passes the gate through `_do_merge_branch` to
`build_branch_merge_orchestrator`, which takes it as a parameter and injects it into
`MergeSchemaGate`. The behaviour does not change (research, R11).

As built (T073, 2026-12-07):

```python
class RefuseEveryConflictGate(DataConflictGate):
    def __init__(self, diff_reader: BranchDiffReader) -> None: ...      # DiffRepository
    async def check(self, *, source_branch: Branch) -> None: ...        # raises MergeRefusedError

class RefuseUnresolvedConflictGate(DataConflictGate):
    def __init__(self, diff_reader: BranchDiffReader) -> None: ...
    async def check(self, *, source_branch: Branch) -> None: ...        # raises MergeConflictsUnresolvedError
```

- Both read the conflicts with `get_all_conflicts_for_diff(diff_branch_name=<branch>,
  tracking_id=BranchTrackingId(<branch>))`. `GraphMerger.merge` updates the diff of the branch
  before the gate runs.
- The text of `RefuseEveryConflictGate` is today's text of `merge_branch_mutation`: "Branch <name>
  contains conflicts with the default branch. Please create a Proposed Change to resolve the
  conflicts or manually update them before merging."
- `merge_branch_mutation` no longer updates the diff and no longer reads the conflicts: it reads
  the branch and executes the `BRANCH_MERGE` workflow.
- Decided without the owner on 2026-12-07: `merge_branch` builds the gate under the global merge
  lock, after it has read the source branch and before `_do_merge_branch`, and not as the first
  statement of the flow. The gate needs a `DiffRepository`, which the component registry builds
  from the database session and a branch. The selection still reads one plain value,
  `proposed_change_id`.

### Changes to existing components

As built on 2026-12-07 (T073, T074, T075, T078):

```python
class GraphMerger:
    def __init__(
        self,
        source_branch: Branch,
        destination_branch: Branch,
        diff_coordinator: DiffCoordinator,
        diff_merger: DiffMerger,
        diff_locker: DiffLocker,
        schema_gate: MergeSchemaGate,
        constraint_validator: MergeConstraintValidator,
        logger: InfrahubLogger | None = None,
    ) -> None: ...

    async def merge(self, at: Timestamp, user_id: str = SYSTEM_USER_ID) -> MergeSchemaGateResult: ...


class MergeConstraintValidator:
    def __init__(
        self,
        branch: Branch,
        diff_repository: BranchDiffReader,           # DiffRepository
        determiner: ConstraintValidatorDeterminer,
        constraint_info_merger: ConstraintInfoMerger,
        migration_validator: MigrationValidator,
    ) -> None: ...

    async def validate(self, candidate_schema: SchemaBranch) -> MergeConstraintValidationResult: ...


@dataclass(frozen=True)
class PreMergeState:
    captured_at: Timestamp                       # the merge timestamp
    destination_schema: SchemaBranch
    destination_schema_changed_at: str | None
    source_branched_from: str | None


class MergeRollbackHandler:
    def __init__(
        self,
        db: InfrahubDatabase,
        source_branch: Branch,
        destination_branch: Branch,
        diff_merger: DiffMerger,
        merge_write_blocker: MergeWriteBlocker,
        schema_manager: SchemaManager,
        schema_realigner: DestinationSchemaRealigner,
        logger: InfrahubLogger | None = None,
    ) -> None: ...

    async def rollback(
        self, *, step_timestamps: Sequence[Timestamp], pre_merge_state: PreMergeState, user_id: str,
    ) -> bool: ...


class DiffMerger:
    async def rollback(self, merge_started_at: Timestamp, step_timestamps: Sequence[Timestamp] = ()) -> None: ...


class BranchMergeOrchestrator:
    def __init__(
        self,
        db: InfrahubDatabase,
        source_branch: Branch,
        destination_branch: Branch,
        graph_merger: GraphMerger,
        schema_step_applier: MergeSchemaStepApplier,
        merge_applications: MergeApplicationStore,   # MergeApplicationRepository
        schema_manager: SchemaManager,
        rollback_handler: MergeRollbackHandler,
        post_merge_dispatcher: PostMergeDispatcher,
        merge_write_blocker: MergeWriteBlocker,
        merge_start_gate: MergeStartGate,
        ipam_diff_parser: IpamDiffParser,
        diff_repository: DiffRepository,
        diff_serializer: DiffSummarySerializer,
        diff_summary_cache: DiffSummaryCache,
        changelog_collector_factory: ChangelogCollectorFactory,
        logger: InfrahubLogger | None = None,
    ) -> None: ...


async def build_branch_merge_orchestrator(
    *, db: InfrahubDatabase, source_branch: Branch, destination_branch: Branch,
    conflict_gate: DataConflictGate, logger: Logger | LoggerAdapter[Logger] | None = None,
) -> BranchMergeOrchestrator: ...

async def _do_merge_branch(
    *, db, source_branch, destination_branch, context, proposed_change_id: str | None,
    conflict_gate: DataConflictGate, log,
) -> None: ...
```

- The four schema kinds have one owner: `core/schema/constants.py::INTERNAL_SCHEMA_NODE_KINDS`,
  which already existed and which `SchemaVertexMetadataCopyQuery` already read. `GraphMerger.merge`
  passes it to `merge_graph`, `MergeConstraintValidator.validate` leaves the field summaries of
  those kinds out, and `build_branch_merge_orchestrator` gives it to the changelog collector.
  `core/migrations/query/path_details.py::SCHEMA_KINDS_TO_SKIP` is a second copy that graph
  migrations 044, 047 and 071 read; it is not changed.
- `GraphMerger` no longer takes `db`, `diff_repository` or `schema_analyzer`.
  `GraphMerger.merge` raises `ValueError` when the plan that the gate accepted holds no
  `final_schema`; the gate refuses such a plan first, so the check only narrows the type.
- `MergeConstraintValidator.validate` validates the constraints of the data diff only, with
  `is_isolated=True`. `gather_conflicted_fields` takes a `BranchDiffReader`; its behaviour for
  the Schema Integrity check does not change.
- `DiffMerger.rollback` keeps an empty default for `step_timestamps`, as `merge_graph` does for
  `excluded_kinds`: the component tests that call it alone do not change.
- `MergeApplicationStore` gains `get_merge_application(*, source_branch, merge_at)` and
  `undo_merge_completion(*, application_id)`, which the orchestrator calls.
- Node events of the merge: `core/changelog/diff.py::DiffChangelogCollector` and
  `core/changelog/builder.py::build_diff_changelog_collector` take `excluded_kinds: Sequence[str]
  = ()`, and `build_branch_merge_orchestrator` passes
  `partial(build_diff_changelog_collector, excluded_kinds=INTERNAL_SCHEMA_NODE_KINDS)` as the
  collector factory. The rebase calls the builder without it and is not changed.
- The merge event: the orchestrator passes the schema difference of
  `MergeSchemaStepApplier.apply` and the schema hash of the default branch in the registry to
  `dispatch_events`.

Decided without the owner on 2026-12-07 (T074), for the owner to verify:

- A merge whose steps left the schema of the default branch as it was (a merge with only steps
  "default branch on branch", or with every operation left out) sends no `SchemaUpdatedEvent`:
  the orchestrator passes no schema difference when the difference is empty. Today's merge sends
  that event only when the branch's diff holds a schema vertex.
- On every failure, the orchestrator reads the application of the merge once, with
  `get_merge_application(source_branch=..., merge_at=...)`, before the rollback. It uses the
  record for the step timestamps when the error holds none (decision 30), for the status, and
  for the application ID, which equals the ID of the gate result when there is one.
- When that read raises and a step may have started (`_roll_back(steps_may_have_started=True)`:
  the gate stored an application), the step timestamps are not known. The orchestrator logs the
  error, does not roll back, and raises the error of the merge: the branch stays `MERGING` and the
  write protection stays, as after an in-process rollback that did not complete. A rollback with a
  missing step timestamp would leave that step's writes on the global branch. When no step can
  have started, the orchestrator rolls back with no step timestamp and the branch returns to
  `OPEN` (review fix `2f42e34877`).
- What the orchestrator writes to the application after the rollback:

  | Stored status | Failure | Written |
  | --- | --- | --- |
  | `refused` | any | nothing: the gate closed the application |
  | `running` | a refusal that `GraphMerger.merge` raised (`MergeRefusedError`, `MergeConflictsUnresolvedError` or `MergeConstraintsViolatedError`), which is the refusal of the data diff constraints (research, R11, item 4) | `refused`, with the text "The merge was refused before its first write, after the checks of its schema changes passed." The text of `MergeConstraintsViolatedError` is not stored, because it holds values of nodes |
  | `running` | the graph merge, any other error that `GraphMerger.merge` raised (such as a database error in the constraint validation), a step, the final check, the completion, a later error, or a cancellation | `rolled_back`, with the text of `MergeFailedError` (with its reason for a step or the final check) |
  | `applied` | an error or a cancellation after the completion and before `MERGED` | `undo_merge_completion`, then `rolled_back` |
  | `running` or `applied` | any, when the rollback did not complete | as above, with `failed` in place of `rolled_back` or `refused` |

- A failure to write to the application is logged and does not replace the error of the merge.
- T078's test: the merge holds no schema analyzer after T073 and T074, so no double of it can be
  given to a merge. FR-023 is shown by the tests of the merge at each level, for example a
  component test that merges a branch with a schema change through
  `build_branch_merge_orchestrator`
  (`backend/tests/component/core/merge/test_orchestrator.py::TestMergeOfABranchWithASchemaChange`).
  No test checks that the combined calculation is not named (owner, 2026-12-08).

The points below are the contract as written before the build.

- `GraphMerger.merge` calls `MergeSchemaGate.check` inside the gate, in place of
  `_validate_no_unresolved_conflicts` and before the data diff constraints, and returns its
  `MergeSchemaGateResult`. `BranchMergeOrchestrator.merge` calls
  `MergeSchemaStepApplier.apply` with that result in place of the block that loads the schema and
  runs the combined migrations.
- `core/merge/orchestrator.py::build_merge_failed_error(*, branch_name, error, rolled_back)`
  builds the `MergeFailedError`, with the reason of a `MergeSchemaStepFailedError`, a
  `MergeFinalCheckFailedError`, or a `MergeFailedError` that carries one (the failed graph merge,
  decision 94); any other error gives no reason. `BranchMergeOrchestrator.merge` raises it,
  chained to the cause, for an `Exception` raised after `GraphMerger.merge` returned and for the
  `MergeFailedError` of a failed graph merge (decision 74), once the rollback has run. A refusal
  that `GraphMerger.merge` raises before the graph merge is raised as it is. A cancellation is raised as it is (decided without the owner on 2026-12-07).
- On a failure, the orchestrator passes the `step_timestamps` of `MergeSchemaStepFailedError` or
  `MergeFinalCheckFailedError` to the rollback handler, then calls
  `MergeApplicationStore.close_merge_application` with the application ID of the gate result.
  When the graph merge fails, `GraphMerger.merge` raises before it returns the gate result, so the
  orchestrator reads the application with `get_merge_application(source_branch=...,
  merge_at=...)`, as the recovery does.
- `GraphMerger._validate_constraints` validates the data diff constraints against
  `plan.final_schema`, or the default branch's schema when the plan has no step.
- `MergeRollbackHandler.rollback` gains `step_timestamps: Sequence[Timestamp]`. It takes no
  `merge_started_at`: the merge timestamp is `PreMergeState.captured_at`, which the orchestrator
  sets in `_capture_pre_merge_state` once it holds the graph lock (merge of `develop`,
  2026-12-07). `PreMergeState` holds no `destination_schema_hash`: after the graph rollback, when
  the graph merge began writing, the handler calls `DestinationSchemaRealigner.realign`
  (`core/merge/schema_realigner.py`, `DestinationSchemaRealigner(db, schema_reader:
  StoredSchemaReader)`) under the global schema lock, which recomputes the hash from
  the stored schema, and sets the registry schema of the default branch from the schema that it
  read.
- `DiffMerger.merge_graph` leaves out the schema vertices (research, R4). `DiffMerger.rollback`
  takes all the timestamps.
- `MergeFailureRecoverer` takes a `MergeApplicationStore` and follows research, R10. As built
  (T076, 2026-12-07): `MergeFailureRecoverer(db, merge_write_blocker, identifier, default_branch,
  cache, rollbacker, schema_realigner, lock_cleaner, diff_locker, merge_applications)`. `recover`
  reads the application with `get_merge_application(source_branch=<branch>,
  merge_at=<merge_started_at>)` before the rollback, rolls back at `merge_started_at` and at each
  step timestamp, then calls `undo_merge_completion` and `close_merge_application(status=
  rolled_back, user_id=SYSTEM_USER_ID)` for an application whose status is `running`, `applied` or
  `failed`. It leaves a `refused` or `rolled_back` application as it is. The error that it stores
  is the error that the application already holds, or "The merge did not end, and the merge
  recovery rolled it back." (`MERGE_RECOVERED_ERROR`).
- `MergeFailureIdentifier._detect_and_mark` (`core/merge/failure_identifier.py`) also sets to
  `failed` the application whose `source_branch` is the branch and whose `at` is the branch's
  `merge_started_at`, through a `MergeApplicationStore`, when it flips the branch to
  `MERGE_FAILED`. As built (T076a, 2026-12-07): `MergeFailureIdentifier(db, cache, component,
  merge_write_blocker, default_branch, grace_period_seconds, merge_applications)`. It closes the
  application only when its status is `running` or `applied`, with the error "The worker that ran
  the merge stopped before the merge ended." (`MERGE_WORKER_STOPPED_ERROR`) and the user
  `SYSTEM_USER_ID`, after it set the write protection and logged the detection.
- `MergeSchemaAnalyzer` loses `has_schema_changes`. `MergeConstraintValidator.validate` loses its
  two schema arguments.
- `MergeStartGate.block_writes` stores in the write protection whether the merge applies schema
  changes, and `MergeProtection` gains `applies_schema_changes: bool | None`, `None` for a value
  written without the flag. It writes the protection
  while it holds the shared lock `MERGE_BRANCH_CREATE_LOCK_NAME` in exclusive mode (research, R27).
- `BranchCreator.create` (`core/branch/creator.py`) takes the same lock in shared mode before its
  lock on the branch name, so creations do not wait for each other (T077a), reads the protection, raises the error of a merge in progress when
  `applies_schema_changes` is set, or when a merge is in progress and the value has no flag or
  cannot be read (research, R27, "When the value has no flag"), and releases the lock after it writes the branch. The
  `BranchCreate` mutation keeps a check of the protection before it submits the workflow
  (research, R27).

As built (T077, 2026-12-07):

```python
# core/merge/write_blocker.py
MERGE_BRANCH_CREATE_LOCK_NAME = "merge_branch_create"   # lock_registry.get_shared(name=...): .shared() by a creation, .exclusive() by a merge start (T077a)

@dataclass(frozen=True)
class MergeProtection:
    branch: str
    state: MergeProtectionState
    applies_schema_changes: bool | None = None

class MergeWriteBlocker:
    async def set(self, *, branch: str, state: MergeProtectionState,
                  applies_schema_changes: bool | None = None) -> None: ...

# core/merge/start_gate.py
class MergeSchemaChangeReader(Protocol):          # implemented by MergeSchemaPlanBuilder
    async def applies_schema_changes(self, *, source_branch: Branch, destination_branch: Branch) -> bool: ...

class MergeStartGate:
    def __init__(self, merge_write_blocker: MergeWriteBlocker, repository_import_guard: RepositoryImportGuard,
                 schema_changes: MergeSchemaChangeReader, lock_registry: InfrahubLockRegistry,
                 destination_branch: Branch) -> None: ...
    async def block_writes(self, branch: Branch) -> None: ...

# core/merge/schema_plan_builder.py
class MergeSchemaPlanBuilder:
    async def applies_schema_changes(self, *, source_branch: Branch, destination_branch: Branch) -> bool: ...

# core/branch/creator.py
class BranchCreator:
    def __init__(self, db, lock_registry, component, event_service, workflow,
                 branch_status_checker: BranchStatusChecker) -> None: ...

# branch/status_checker.py
class BranchStatusChecker:
    async def check_branch_creation(self, branch_name: str) -> None: ...
```

- The stored value is `<branch>::<state>` for a value without the flag, and
  `<branch>::<state>::schema_changes` or `<branch>::<state>::no_schema_change` with it. Any other
  value raises `MalformedMergeProtectionError`.
- `MergeStartGate.block_writes` checks the imports, takes the lock, reads the flag from
  `MergeSchemaPlanBuilder.applies_schema_changes` (the same read of the stored schema changes as
  the plan: the branch's applied schema changes, and those that the default branch applied after
  `branched_from`), sets the protection, releases the lock, and checks the imports again.
- `BranchStatusChecker.check_branch_creation` holds the rule, and both `BranchCreator.create` and
  `BranchCreate.mutate` call it. It allows the creation when no protection is stored or when the
  flag is false. Otherwise it raises `MergeInProgressError` with the text of
  `MERGE_IN_PROGRESS_MESSAGE` for the state `MERGING`, and `MergeRecoveryRequiredError` with the
  text of `MERGE_RECOVERY_REQUIRED_MESSAGE` for the state `MERGE_FAILED`. When the cache lookup
  raises, it reads the branches with the status `MERGING` or `MERGE_FAILED` from the database and
  refuses the creation when one exists.
- `core/branch/tasks.py::create_branch` builds the checker at the top of the flow, with the cache
  of `get_cache()`.

## Changed in the rebase (`core/branch/tasks.py::rebase_branch`)

A new component, `RebaseSchemaChangeUpdater`, holds the two additions. The rebase calls it inside
the transaction that moves `branched_from`, with that transaction's session.

```python
class RebaseSchemaChangeUpdater:
    def __init__(
        self,
        records_for_session: Callable[[InfrahubDatabase], RebaseSchemaChangeStore],   # SchemaChangeRepository on the session
        version_resolver_for_session: Callable[[InfrahubDatabase], SchemaChangeVersionResolver],
        name_mover: SchemaOperationNameMover,
        lineage_builder: SchemaNameLineageBuilder,
        difference_builder: SchemaDifferenceOperationBuilder,
        default_branch_name: str,
        records_graph_version: int,
    ) -> None: ...

    async def update(
        self,
        *,
        db: InfrahubDatabase,                                   # the rebase transaction
        branch: Branch,
        previous_branched_from: Timestamp,
        rebase_at: Timestamp,
        default_branch_schema: SchemaBranch,
        load_ancestor_schema: Callable[[], Awaitable[SchemaBranch]],
        load_rebased_schema: Callable[[], Awaitable[SchemaBranch]],
    ) -> None: ...
```

Decided without the owner on 2026-12-07, for the owner to verify:

- `version_resolver_for_session` replaces `version_resolver`. The version of the `upgrade` schema
  changes is read inside the rebase transaction, and a Neo4j session runs no other query while its
  transaction is open, so the resolver is built on the session that `update` receives, as the
  store is.
- The version comes from the new method `SchemaChangeVersionResolver.resolve_first(*, branch)`: the
  version after the last schema change that the default branch applied at or before the branch's
  new `branched_from`, with that schema change as the parent, or version 1 with no parent.
  `resolve_next` cannot be used, because it reads the branch's own schema changes, which the
  replacement deletes.
- `default_branch_name` is added, because the updater reads the default branch's schema changes by
  the name of that branch.
- `load_ancestor_schema` replaces `ancestor_schema`. The name update needs the schema at the old
  `branched_from` only when the default branch renamed a kind or an element and the branch holds
  an applied schema change. A loader keeps the rebase of every other branch without one more
  schema read. The rebase passes `registry.schema.load_schema_from_db(db=dbt, branch=<default
  branch>, at=<old branched_from>)`.
- `default_branch_schema` is the default branch's schema that the registry holds when the rebase
  transaction runs. It is not read at `rebase_at`.
- The updater reads the graph version from `branch.graph_version`. `Branch.rebase` does not change
  it; `migrate_branch` raises it after the rebase transaction. A branch with no graph version is
  treated as lower than `records_graph_version`.
- A branch whose graph version is lower always has its stored schema changes replaced, also when
  the difference is empty: the replacement then deletes them and creates none.

- `records_for_session` builds the store on the session that `update` receives, as
  `RepositoryMergeDispatcher(state_for_session=...)` does in `core/merge/builder.py`, so every
  write runs in the rebase transaction.
- A branch whose `graph_version` is lower than `records_graph_version`: calls
  `load_rebased_schema` and replaces its schema changes with the one or two schema changes of
  research, R18, built from `default_branch_schema` and that schema. The rebase passes a loader that reads
  the branch's schema with the transaction, after `Branch.rebase`:
  `registry.schema.load_schema_from_db(db=dbt, branch=...)`. No other branch calls it, because the
  name update does not read it.
- Any other branch: reads the default branch's schema changes applied after
  `previous_branched_from` and at or before `rebase_at`, builds their lineage with
  `lineage_builder`, and moves the names of the branch's stored operations (research, R26). It
  writes nothing when the default branch renamed nothing.
- Raises `RebaseSchemaChangeRecordsError`, a subclass of `ValidationError` in
  `backend/infrahub/exceptions.py`, `from` the error of the difference builder or of a record
  write. The rebase fails, and the loop of the upgrade (`cli/db.py::trigger_rebase_branches`),
  which catches `ValidationError`, rebases the next branch (research, R18). A swap or a chain of
  renames across the branch's loads also raises it, before any write, with an error that names the
  kind and the attributes (or the reused name) and ends with `REUSED_NAME_REBASE_ADVICE`, "Make
  the branch's changes again on a new branch, and make each rename that reuses a name in a
  separate schema load." (decision 91).
  The other errors of `SCHEMA_DIFFERENCE_ERRORS` keep the text of the error with no advice.

## New package `core/schema_change/before_merge/`

The stored before-merge result moved to a following pull request (owner, 2026-12-07): this pull
request holds no `core/schema_change/before_merge/` package, no
`SCHEMA_CHANGE_BEFORE_MERGE_CALCULATE` workflow, no `SchemaChangeBeforeMergeResultCalculate`
mutation and no `InfrahubSchemaChangeBeforeMergeResult` query. The merge uses
`UnstoredBeforeMergeCheck`. The sections below describe that following pull request, except the
items of "Workflow and GraphQL" that name the merge application.

### `SchemaChangeImpactBuilder`

Builds an impact from planned steps, and stores nothing. In `before_merge/impact_builder.py`.

```python
class SchemaChangeImpactBuilder:
    def __init__(self, validation_runner: StepValidationRunner) -> None: ...

    async def build(
        self,
        *,
        steps: Sequence[PlannedStep],
        branch: Branch,                     # the branch whose data the validations read
        is_isolated: bool,
        impact_type: SchemaChangeImpactType,
        facts: SchemaChangeImpactFacts,
        merge_refusals: Sequence[str] = (),  # refusals of the merge as a whole, from `renamed_field_detector`
    ) -> SchemaChangeImpact: ...
```

- Returns the impact with its steps, planned migration records and validation records. It runs
  the constraints of each step without the ones that a later step replaces.
- Stores `merge_refusals` as the refusals of the impact, which belong to no step. The impact's
  status is refused when they are not empty.
- Reads no diff and names no default branch (research, R28).

### `BeforeMergeResultFreshness`

The three tests of research, R14, in `before_merge/freshness.py`.

```python
class BeforeMergeResultFreshness:
    def __init__(self, change_counter: ChangeCounter) -> None: ...   # BranchChangeCounter

    async def is_current(
        self,
        *,
        impact: SchemaChangeImpactRecord,
        branch: Branch,
        default_branch: Branch,
        current_facts: SchemaChangeImpactFacts,
        resolutions_hash: str,
    ) -> bool: ...
```

- True when `change_counter` counts no change on the branch, the default branch and the global
  branch since the impact's `calculated_at`, the impact's stored facts equal `current_facts`, and
  its `resolutions_hash` equals `resolutions_hash`. A fact that the impact does not store is not
  compared.
- `BranchChangeCounter`, in the same module, implements `ChangeCounter` and wraps
  `core/query/diff.py::get_num_changes_in_time_range_by_branch`.

### `BeforeMergeResultCalculator`

```python
class BeforeMergeResultCalculator:
    def __init__(
        self,
        plan_builder: MergeSchemaPlanSource,          # MergeSchemaPlanBuilder
        diff_updater: BranchDiffUpdater,              # DiffCoordinator
        renamed_field_detector: RenamedFieldChangeDetector,
        renamed_kind_detector: RenamedKindNodeChangeDetector,   # T073h; so the result lists the same refusals
        impact_builder: SchemaChangeImpactBuilder,
        freshness: BeforeMergeResultFreshness,
        records: SchemaChangeImpactStore,             # SchemaChangeImpactRepository
        lock_registry: InfrahubLockRegistry,
    ) -> None: ...

    async def calculate(self, *, branch: Branch, default_branch: Branch, user_id: str) -> SchemaChangeImpactRecord: ...
    async def outcomes(
        self, *, branch: Branch, default_branch: Branch, plan: MergeSchemaPlan, user_id: str
    ) -> dict[str, list[ValidationOutcome]]: ...
```

- `calculate` follows research, R13. It updates the diff first, then takes the lock of research,
  R15 for the plan, the validations and the write. It writes nothing to either branch. It stores
  an impact of the type `before_merge`.
- `calculate` reads what a merge needs: the diff, the plan, the three facts of research, R13 and
  the lock. It runs `renamed_field_detector` on the plan, and passes each refusal of FR-034,
  with its text, to `impact_builder.build` as `merge_refusals`, not as a step's refusal (FR-014).
  It then calls `impact_builder.build` and stores the impact with
  `records.replace_impact`.
- `calculate` is the only code that stores a `before_merge` impact: the mutation and the merge
  reach it (research, R28).
- `outcomes` does not update the diff: the merge has done it and holds the diff lock.
- `outcomes` is the `BeforeMergeCheck` of the merge: it reads the outcomes from the stored result
  when `freshness.is_current` returns true for the stored impact, with the facts of `plan`.
  Otherwise it runs the calculation with the diff that the merge already holds, and does not
  update the diff a second time, so the merge never asks for the diff lock that it holds
  (research, R15). `calculate` and `outcomes` share one private method that takes the lock and
  holds every part of `calculate` after the update of the diff; only `calculate` updates the diff
  before it. The impact that either stores is the same.

### Workflow and GraphQL

- `workflows/catalogue.py::SCHEMA_CHANGE_BEFORE_MERGE_CALCULATE`: a flow in
  `core/schema_change/before_merge/tasks.py` that takes a branch name and the account ID. It
  resolves the database, the lock registry, the diff coordinator and the plan builder at its top,
  builds the calculator with `build_before_merge_result_calculator`, calls `calculate`, and
  returns nothing.
- `BeforeMergeRunFinder(prefect_client)`, built by the mutation.
  `BeforeMergeRunFinder.find(*, branch: Branch) -> str | None` returns the ID of a run that is
  scheduled, pending or running for the branch: the calculation, `BRANCH_MERGE`,
  `BRANCH_MERGE_MUTATION` or `PROPOSED_CHANGE_MERGE`. A run of the Schema Integrity check of a
  proposed change is not one of them, because it stores no result (research, R17). It ignores a
  `Pending` run older than the time to live of the calculation lock, and a run created before the
  branch's `created_at` (research, R15).
- `graphql/mutations/schema_change.py::SchemaChangeBeforeMergeResultCalculate` follows research,
  R15 and R16.
- `graphql/queries/schema_change.py::InfrahubSchemaChangeBeforeMergeResult` reads the result of
  the branch of the request in a read-only session.
- `graphql/queries/schema_change.py::InfrahubSchemaChangeMergeApplication` takes `source_branch`.
  When a branch with that name exists, it passes the branch's `created_at` as `not_before` to
  `get_latest_merge_application`; otherwise it passes nothing. It reads in a read-only session
  and needs an authenticated account (FR-029).
- `graphql/resolvers/schema_change.py` gains the resolvers of `steps`, `validations`,
  `failing_nodes` and the `causes` of a validation and of a migration (the `causes` moved to the
  following pull request; T088), and the `migrations`
  resolver of an operation returns an empty page for a left-out operation, which has no schema
  change ID, and `graphql/loaders/schema_change.py` one
  loader for each.
- `FailingNodeViewFilter(db, node_manager, permission_manager)`, built by the resolver of
  `failing_nodes` for the request. `FailingNodeViewFilter.filter(*, node_ids, branch: str,
  permission_branches: Sequence[str]) -> ViewableFailingNodes` holds the first two steps of
  research, R16. `branch` is the name of the branch whose data the validation read, where the
  labels are read first; `permission_branches` are the names of the branches on which the view
  permission must pass: the default branch for a merge application, the default branch and the
  result's branch for a before-merge result. The resolver chooses them from the record it reads,
  never from the branch of the request (owner, 2026-12-06).

  Decided without the owner on 2026-12-07 (T080), for the owner to verify:
  - `filter` takes branch names, not `Branch` objects. `NodeManager.get_stored_labels`,
    `db.schema.get` and `define_object_permission_from_branch` take a name, and a scope made of
    names can be the key of a loader.
  - The nodes not found on `branch` are read on each branch of `permission_branches`, in their
    order, until a branch holds them. For a merge application this is one read on the default
    branch. For a before-merge result it is the result's branch, then the default branch, as R16
    states. The filter therefore needs no default branch of its own, and it never reads a node on
    a branch where the permission is not checked.
  - The kind of a node is checked with the schema of the branch that holds the node. A kind that
    this schema does not hold is hidden.
  - `ViewableFailingNodes(nodes, hidden_ids)`: `nodes` maps the ID of each node on a kind that
    the viewer can view to `ViewableFailingNode(kind, display_label)`; `hidden_ids` holds the
    nodes on a kind that the viewer cannot view; an ID in neither no longer exists.
  - The third step of R16, the page, is in the resolver (`_failing_nodes_to_graphql`). One call of
    `filter` serves the failing nodes of every validation of a GraphQL page, through the loader
    `SchemaChangeFailingNodesDataLoader`, so the filter cannot take the limit and the offset of
    one validation. The loader is keyed by `FailingNodeScope(branch, permission_branches)` and
    keeps the filter of its first call.
  - The filter opens a read-only session from its `db` for its reads, because graphql-core
    resolves the fields of one request concurrently. The resolver passes the database of the
    request.
  - For an application, the scope is the branch of the application, and the permission is
    checked on the default branch and on the branch of the application. For a merge both are the
    default branch.
  - A request with no loaded permission raises `PermissionDeniedError`
    (`dev/knowledge/backend/permissions.md`).
- `graphql/resolvers/schema_change.py::build_schema_change_application_node(application, loaders)`
  is public (it was `_application_to_graphql`), because the query
  `InfrahubSchemaChangeMergeApplication` builds its value with it.
- `InfrahubSchemaChangeMergeApplication` treats a branch whose status is `DELETING` as a branch
  that no longer exists (`Branch.get_by_name` with `ignore_deleting=True`), so it passes no
  `not_before` for it (decided without the owner on 2026-12-07, T080).

## New in `core/schema_change/`

### `SchemaDifferenceOperationBuilder`

```python
class SchemaDifferenceOperationBuilder:
    def __init__(self, operation_builder: SchemaOperationBuilder) -> None: ...
    def build(self, *, start_schema: SchemaBranch, end_schema: SchemaBranch) -> list[list[SchemaOperation]]: ...
```

- Returns the operations that turn `start_schema` into `end_schema`, from two processed schemas
  (research, R18), in groups that are not empty: every rename first, then every other operation.
  Returns an empty list when the two are equal. Raises an error that names the kind and the
  attributes for a swap or a chain of renames (research, R18).
- Used by `RebaseSchemaChangeUpdater`.

Decided without the owner on 2026-12-07, for the owner to verify:

- It calls `SchemaOperationBuilder.build` twice. The first call lays the start schema's kinds, with
  the names of the end schema, over the start schema, and gives the first group. The second call
  lays the end schema's kinds that differ over the result of the first call, and gives the second
  group, whose operations name each kind and element as it is after the first group. Both calls
  pass `start_schema` as the default branch's schema.
- A kind, an attribute or a relationship is renamed when it has the same ID and another name in
  the two schemas. An element without an ID is read as removed and added.
- The first group also holds what a rename needs to apply on its own:
  - each `peer`, `inherit_from`, `hierarchy`, `parent` and `children` value that names a renamed
    kind, as an operation that sets the new kind;
  - the removal of an attribute or a relationship that the end schema lacks and whose name a
    renamed element of the same kind takes.
- A schema file states a kind with its ID, every value that is not null, and the attributes and
  relationships that the kind defines itself. Inherited elements and `used_by` are left out. A
  kind, an attribute, a relationship or a dropdown choice that only the first schema holds is
  stated as absent.
- The refusal of a swap or a chain of attribute renames is the new
  `SchemaAttributeRenameChainError(kind, attributes)` of `backend/infrahub/exceptions.py`
  (HTTP 422, not a `ValidationError`). It is raised when the new name of a renamed attribute of a
  kind is the old name of another renamed attribute of that kind, inherited attributes included.
  Relationship renames are not refused. A kind that takes the old name of another renamed kind
  raises `SchemaNameReusedError`, which holds the reused name (since `754cbd5578`; before, the
  old name of the renamed kind).
- `SCHEMA_DIFFERENCE_ERRORS`, in the same module, lists what `build` raises, and the updater
  catches it.
- The builder does not check at run time that its operations rebuild the end schema: its
  constructor takes only the operation builder. The unit tests of T045 make that check.

## Changed in `core/validators/`

- `SchemaViolation` (`core/validators/model.py`) gains `detail: str = ""`. It holds the text that
  follows `The error relates to field` in the message, without the final period: for example
  `name='John'`, `name.value='John'`, `owner.id=<peer ID>` or `drivers=3`, and both joined by a
  comma when the path holds a value and a peer. It is empty when the path holds no field, or
  neither a value nor a peer.
- `AggregatedConstraintChecker.render_detail(data_path: DataPath) -> str` returns that text.
  `run_constraints` builds each violation with it, and `render_error_request` builds the end of
  the message from it, so the message is the same as before.
- `SchemaValidatorPathResponseData` (`core/validators/models/validate_migration.py`) gains
  `error: str | None = None`, the property `has_failed` (true with an error or a violation), and a
  model validator that refuses a response with both an error and violations. `get_messages()`
  returns `[error]` when the error is set, and the message of each violation otherwise.
- `VALIDATION_ERROR_NODE_ID = "unknown"`, in the same module, is the node ID under which
  `build_merge_constraint_result` and `_validate_rebase_constraints` report a validation that
  raised.
- `schema_path_validate` sets `error` to the text of the exception and returns no violation when a
  checker raises.
- `core/schema_change/validation_refusal.py::ValidationRefusalRenderer.render` selects the failed
  responses with `has_failed`, so a validation that raised refuses a schema load and a schema
  check (research, R12).
- `core/merge/constraints.py::build_merge_constraint_result` gives a response with an `error` one
  conflict with the ID `unknown`, the kind of the schema path and the error text, and one
  violation with the same node ID, kind and text, so that the merge is refused with the error text
  as before. The Schema Integrity check of a proposed change records that conflict today for a
  validator that raised, and this feature does not change the check (research, R17).
- `core/branch/tasks.py::_validate_rebase_constraints` gives a response with an `error` the line
  `<error> for constraint <name> <field> <property> and node unknown <kind of the schema path>`,
  as before.
- `cli/db.py::update_core_schema` logs `get_messages()` of each response.

## Protocols

Each database or worker collaborator is typed as a protocol, except `SchemaUpdateMigrationRunner`,
which `SchemaReplayStepRunner` takes as the concrete class: the runner's own collaborator, the
workflow, is where a test puts its recording double (T055). A protocol is defined beside its one
consumer, or in `core/schema_change/protocols.py` when two components consume it. Each protocol
maps to one or more implementations.

| Protocol | Methods | Module | Consumers | Implemented by |
| --- | --- | --- | --- | --- |
| `NodeScopeResolver` | `resolve(*, scope: MigrationNodeScope) -> list[str]` | `core/migrations/schema/runner.py` | `SchemaMigrationRunner` | `MigrationNodeScopeResolver` |
| `BranchDiffReader` | `get_all_conflicts_for_diff(*, diff_branch_name, tracking_id)`, `get_node_field_summaries(*, diff_branch_name, tracking_id)`, `get_created_node_uuids(*, diff_branch_name, tracking_id) -> list[str]` | `core/schema_change/protocols.py` | `SchemaConflictResolutionReader`, `RenamedFieldChangeDetector`, both `DataConflictGate` implementations | `DiffRepository` |
| `RenamedKindNodeChangeReader` | `get_nodes_changed_on_default_branch(*, kinds, branched_from, max_listed)`, `get_nodes_given_an_attribute_on_branch(*, kinds, branch, branched_from, max_listed)`, each `-> list[KindNodeChanges]` | `core/schema_change/protocols.py` | `RenamedKindNodeChangeDetector` | `KindNodeChangeRepository` |
| `StepSchemaUpdateExecutor` | `execute(...)` | `core/schema_change/replay/step_runner.py` | `SchemaReplayStepRunner` | `SchemaUpdateCoordinator` |
| `StepRecordStore` | `mark_step_running`, `mark_step_applied` | `core/schema_change/replay/step_runner.py` | `SchemaReplayStepRunner` | `MergeApplicationRepository` |
| `MigrationValidator` | `validate(*, message: SchemaValidateMigrationData) -> list[SchemaValidatorPathResponseData]` | `core/schema_change/replay/validation_runner.py` | `StepValidationRunner` | `WorkflowMigrationValidator`, in the same module, which calls the flow `schema_validate_migrations` |
| `MergeApplicationStore` | the methods of `MergeApplicationRepository` that its consumers call. T072 defined those of `MergeSchemaGate` and `MergeSchemaStepApplier`: `delete_unapplied_merge_applications`, `create_merge_application`, `close_merge_application`, `create_final_validation_records`, `complete_merge_application`, `get_failed_migration`; the tasks of the other consumers add theirs | `core/schema_change/protocols.py` | `MergeSchemaGate`, `MergeSchemaStepApplier`, `BranchMergeOrchestrator`, `MergeFailureRecoverer`, `MergeFailureIdentifier` | `MergeApplicationRepository` |
| `StoredSchemaChangeReader` | `list_applied_schema_changes` | `core/merge/schema_plan_builder.py` | `MergeSchemaPlanBuilder` | `SchemaChangeRepository` |
| `MergeSchemaSource` | `get_schema_branch(*, name)` | `core/merge/schema_plan_builder.py` | `MergeSchemaPlanBuilder` | `SchemaManager` |
| `StoredSchemaReader` | `load_schema(*, branch, at=None) -> SchemaBranch` | `core/schema_change/protocols.py` | `MergeSchemaPlanBuilder`, `DestinationSchemaRealigner` | `DatabaseStoredSchemaReader` |
| `MergeSchemaPlanSource` | `build(*, source_branch, destination_branch) -> MergeSchemaPlan` | `core/schema_change/protocols.py` | `MergeSchemaGate`; `BeforeMergeResultCalculator` in a following pull request | `MergeSchemaPlanBuilder` |
| `RebaseSchemaChangeStore` | `list_applied_schema_changes`, `move_operation_names`, `replace_with_upgrade_schema_change` | `core/schema_change/rebase_updater.py` | `RebaseSchemaChangeUpdater` | `SchemaChangeRepository` |
| `SchemaChangeImpactStore` (following pull request) | `replace_impact`, `get_impact` | `core/schema_change/before_merge/calculator.py` | `BeforeMergeResultCalculator` | `SchemaChangeImpactRepository` |
| `ChangeCounter` (following pull request) | `count_changes(*, branch_names, since) -> dict[str, int]` | `core/schema_change/before_merge/freshness.py` | `BeforeMergeResultFreshness` | `BranchChangeCounter` |
| `BranchDiffUpdater` (following pull request) | `update_branch_diff(*, base_branch, diff_branch)` | `core/schema_change/before_merge/calculator.py` | `BeforeMergeResultCalculator` | `DiffCoordinator` |
| `SchemaVertexMetadataStore` | `copy_previous_metadata() -> None` | `core/merge/schema_step_applier.py` | `MergeSchemaStepApplier` | `SchemaVertexMetadataRepository` |
| `BeforeMergeCheck` | `outcomes(*, branch, default_branch, plan, user_id)` | `core/merge/before_merge_check.py` | `MergeSchemaGate` | `UnstoredBeforeMergeCheck`; `BeforeMergeResultCalculator` in a following pull request |
| `DataConflictGate` | `async check(*, source_branch: Branch) -> None`, which raises the refusal | `core/merge/conflict_gate.py` | `MergeSchemaGate` | `RefuseEveryConflictGate`, `RefuseUnresolvedConflictGate` (T073) |
| `MergeSchemaChangeReader` | `applies_schema_changes(*, source_branch, destination_branch) -> bool` | `core/merge/start_gate.py` | `MergeStartGate` | `MergeSchemaPlanBuilder` (T077) |

## Where the components are built

| Factory | Builds |
| --- | --- |
| `api/schema.py`, `cli/db.py`, `core/branch/tasks.py`, `core/merge/builder.py::build_branch_merge_orchestrator` | `SchemaUpdateMigrationRunner` with the executor that the entry point uses today (workflow for the API, the merge and the rebase with events; direct for the CLI and the rebase without events), passed to `SchemaUpdateCoordinator`. The builder also passes it to the step runner |
| `core/schema_change/factory.py::build_schema_replay_planner` | the planner, with the side reader (lineage builder, shared schema reader), the eight deciders in their order, and the step builder (candidate builder, target namer with the name mover, refusal writer) |
| `core/schema_change/factory.py::build_schema_replay_step_runner(db, executor, migration_runner, schema_manager)` | the step runner, with the candidate builder and `MergeApplicationRepository` as its record store. `build_branch_merge_orchestrator` calls it with its `SchemaUpdateCoordinator` and its `SchemaUpdateMigrationRunner` (T078) |
| `core/merge/builder.py::build_merge_schema_plan_builder(*, db, diff_repository, schema_reader)` | the plan builder, with `registry.schema`, the `StoredSchemaReader` it is given, `SchemaChangeRepository`, `SchemaConflictResolutionReader` and the planner. `build_branch_merge_orchestrator` calls it; the flow of the before-merge calculation will call it in a following pull request |
| `core/schema_change/factory.py::build_renamed_field_change_detector(diff_reader)` | `RenamedFieldChangeDetector`, with `SchemaNameLineageBuilder` |
| `core/schema_change/factory.py::build_renamed_kind_node_change_detector(db, default_branch_name)` | `RenamedKindNodeChangeDetector`, with `KindNodeChangeRepository` and `SchemaNameLineageBuilder`; `build_merge_schema_gate` calls it with the destination branch's name |
| `core/merge/builder.py::build_merge_schema_gate(*, db, plan_builder, renamed_field_detector, conflict_gate, before_merge_check, source_branch, destination_branch)` | `MergeSchemaGate`, with `MergeApplicationRepository`. `build_branch_merge_orchestrator` calls it (T078) |
| `core/merge/builder.py::build_merge_schema_step_applier(*, db, step_runner, lock_registry, schema_manager, source_branch, destination_branch)` | `MergeSchemaStepApplier`, with `MergeApplicationRepository`, `SchemaVertexMetadataRepository`, the validation runner and the version resolver. `build_branch_merge_orchestrator` calls it (T078) |
| `core/merge/builder.py::build_unstored_before_merge_check()` | `UnstoredBeforeMergeCheck`, with a `StepValidationRunner` on `WorkflowMigrationValidator` |
| `core/schema_change/factory.py::build_before_merge_result_calculator(*, db, lock_registry, diff_coordinator, plan_builder)` (following pull request) | the calculator, the impact builder, the freshness check with `BranchChangeCounter`, the renamed field detector and the impact repository. The flow of the calculation resolves the getters at its top and passes them; `build_branch_merge_orchestrator` passes the instances that it already built |
| `core/merge/builder.py::build_branch_merge_orchestrator` | `MergeSchemaGate`, `MergeSchemaStepApplier`, the step runner, the validation runner, the plan builder, the renamed field detector, `SchemaVertexMetadataRepository`, `MergeApplicationRepository`, `DestinationSchemaRealigner`, and the orchestrator that takes them. It gets `DatabaseStoredSchemaReader` from the component registry and gives it to the plan builder and the realigner. It takes as a parameter the `DataConflictGate` that `core/branch/tasks.py::merge_branch` built |
| `core/migrations/schema/tasks.py::schema_apply_migrations` | `MigrationNodeScopeResolver` with `DiffRepository`, and `MigrationScopeSelector`, at the top of the flow |
| `cli/recover.py` | `MergeFailureRecoverer` and `MergeFailureIdentifier` with `MergeApplicationRepository`, and the realigner with a `DatabaseStoredSchemaReader` on the command's own schema manager |
| `core/merge/failure_identifier.py::scan_for_failed_merges` | `MergeFailureIdentifier` with `MergeApplicationRepository` |
| `core/branch/tasks.py::rebase_branch` | `RebaseSchemaChangeUpdater`, at the top of the flow, with `core/schema_change/factory.py::build_rebase_schema_change_updater(default_branch_name)`, which passes a session factory of `SchemaChangeRepository` |

No component reads a setting. The limit of stored failing nodes and the page sizes are constants
of `core/schema_change/constants.py`.
