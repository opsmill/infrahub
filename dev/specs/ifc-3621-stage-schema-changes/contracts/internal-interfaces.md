# Internal interfaces

The back-end components that this feature adds or changes. Signatures are indicative; the
behaviour is the contract. Each component receives its collaborators as required constructor
arguments, and the factories in `core/schema_change/factory.py` build them
(`dev/guidelines/backend/component-design.md`). Paths are relative to `backend/infrahub/`.

## New package `core/schema_change/staging/`

### `StagedOperationChecker` (`operation_checker.py`)

No database access. Returns one entry for each operation that no longer fits the schema, and the
error of the schema the operations produce when each fits but that schema is not valid (research
R8). Never raises the applier's target errors. Applies each operation with the applier before it checks the next one, so an
operation that an earlier operation of the same change makes valid is not reported.

```python
@dataclass(frozen=True)
class StagedOperationProblem:
    position: int
    reason: SchemaChangeInvalidOperationReason
    current_value: JsonValue


@dataclass(frozen=True)
class StagedOperationCheck:
    problems: tuple[StagedOperationProblem, ...]
    schema_error: str | None
    schema: SchemaBranch | None


class StagedOperationChecker:
    def __init__(self, applier: SchemaChangeApplier) -> None: ...
    def check(
        self, *, branch_schema: SchemaBranch, default_branch_schema: SchemaBranch,
        operations: Sequence[SchemaOperation],
    ) -> StagedOperationCheck: ...
```

The checker applies the operations one at a time through three methods of `SchemaChangeApplier`
(`core/schema_change/applier.py`), which `apply` also calls: `start(target_schema)` returns a
`PartialSchemaApplication`, `apply_operation(application, position, operation)` applies one operation
without processing, `get_target(application, position, operation)` returns the kind or the element
that an operation names, and `finish(application, default_branch_schema)` rewrites the path
properties and processes the schema once.

- `schema_error` is the text of the `ValueError` of that processing, or the `message` of its
  `SchemaNotFoundError` or `ValidationError` (`infrahub.exceptions`), neither of which is a
  `ValueError`: a relationship to a kind that the schema no longer has raises `SchemaNotFoundError`,
  and an optional number pool attribute raises `ValidationError`.
- `schema` is the processed schema that the operations produce, set only when there is no problem and
  no schema error. The staged schema view stores it; the calculation of the impact does not read it.
  The checker processes with the processor of its applier: the calculation's checker uses
  `SchemaBranchProcessor`, the view's checker `SavedSchemaProcessor`.
- A `node_add` is never reported as `ELEMENT_REMOVED`: it has no kind that receives it.
- A `node_property` or `element_property` whose property path the target does not have is
  `ELEMENT_REMOVED`, with or without a `previous_value`, and is not applied.
- A `node_rename` is `VALUE_CHANGED` when its `previous_value` is not the name and the namespace of
  the kind that the operation names.
- A rename that leaves two attributes or relationships of a kind with the same name is reported as
  `ELEMENT_EXISTS` at the position of the rename, when `finish` raises it.
- An operation without a `previous_value` is not compared.
- An operation that is `VALUE_CHANGED` is still applied before the next one is checked.

### `MigrationImpactCounter` (`migration_counter.py`)

Counts the nodes and the deleted values of each migration of a candidate on a branch, without a
write (research R7). Runs the counts at the same time, each in its own read-only session, at most
`concurrency` at once.

```python
@dataclass(frozen=True)
class MigrationKindCount:
    kind: str
    node_count: int
    deleted_count: int


class MigrationImpactCounter:
    def __init__(self, database: InfrahubDatabase, concurrency: int) -> None: ...
    async def count(
        self, *, branch: Branch, previous_schema: SchemaBranch, new_schema: SchemaBranch,
        migrations: Sequence[SchemaUpdateMigrationInfo], at: Timestamp,
    ) -> list[tuple[MigrationKindCount, ...]]: ...   # one entry per migration, in the order given
```

`MigrationKindCount` is the class of `core/migrations/shared.py`. The constructor raises `ValueError`
for a `concurrency` lower than 1, and for a `database` that is a transaction, whose writes the
sessions of the counts would not read. The counts run in an `asyncio.TaskGroup`, so a count that raises
cancels the others and reaches the caller as an `ExceptionGroup`.

### `SchemaChangeImpactBuilder` (`impact_builder.py`)

Builds an impact from planned steps. Reads no diff and no default branch data (spec FR-005).

```python
@dataclass(frozen=True)
class PlannedMigration:
    migration: SchemaUpdateMigrationInfo              # holds the causes, which name stored positions
    kind_counts: tuple[MigrationKindCount, ...] | None  # None when the migration is not counted
    kind_counts_unknown_reason: SchemaChangeMigrationCountUnknownReason | None = None
    # __post_init__ raises ValueError for counts with a reason, and for neither


@dataclass(frozen=True)
class ImpactCalculationFacts:                         # what `complete_impact` stores of a calculation
    calculated_at: Timestamp
    branched_from: Timestamp
    schema_hash: str


@dataclass(frozen=True)
class BuiltImpactStep:
    step: PlannedStep
    status: SchemaChangeStepStatus                    # passes or would_fail
    migrations: tuple[PlannedMigration, ...]          # the candidate's migrations with their counts and causes
    validations: tuple[ValidationOutcome, ...]


@dataclass(frozen=True)
class BuiltImpact:
    steps: tuple[BuiltImpactStep, ...]


class SchemaChangeImpactBuilder:
    def __init__(
        self,
        validation_runner: StepValidator,
        migration_counter: MigrationCounter,
        dependency_detector: MigrationCountDependencyDetector,
    ) -> None: ...
    async def build(
        self, *, steps: Sequence[PlannedStep], branch: Branch, is_isolated: bool, at: Timestamp,
    ) -> BuiltImpact: ...
```

Raises `ValueError` for a step that has no candidate; the calculator has already handled a refused
step. The builder passes to `MigrationCounter.count` only the migrations for which
`MigrationCountDependencyDetector.detect` returns no reason; each other migration gets no count and
its reason.

### `MigrationCountDependencyDetector` (`migration_dependency.py`)

```python
class MigrationCountDependencyDetector:
    def detect(
        self, *, migrations: Sequence[SchemaUpdateMigrationInfo], previous_schema: SchemaBranch, new_schema: SchemaBranch,
    ) -> list[SchemaChangeMigrationCountUnknownReason | None]: ...
```

Pure. Returns, for each migration in order, why it is not counted, or `None`: the rules are in
research R7, "Migrations that are not counted". `StepValidator` and `MigrationCounter` are the protocols of `core/schema_change/protocols.py`
that `StepValidationRunner` and `MigrationImpactCounter` satisfy. So that the calculator can name
the stage that failed, `build` raises `ImpactValidationError` when the validations of a step raise;
it is defined in `impact_builder.py` and holds the error as its cause. An error of the count of the
migrations of a step is raised as the count raised it. For each step, the validations run before
the count.

### `StagedImpactCalculator` (`calculator.py`)

The one entry point of a calculation (research R5). The calculation flow and the apply call it.

```python
@dataclass(frozen=True)
class StagedImpactOutcome:
    is_stored: bool                                    # False when the impact or its staged change was gone
    invalid_operations: tuple[StagedOperationProblem, ...] = ()
    schema_error: str | None = None
    validations: tuple[ValidationOutcome, ...] = ()
    step: PlannedStep | None = None
    error: str | None = None                           # the text of a failed calculation, as the impact stores it


class StagedImpactCalculator:
    def __init__(
        self, *, impacts: StagedImpactStore, schema_changes: StagedSchemaChangeReader,
        schema_reader: BranchSchemaStateReader, operation_checker: StagedOperationFitChecker,
        planner: SchemaChangeStepPlanner, impact_builder: SchemaChangeImpactBuilder,
        lock_registry: InfrahubLockRegistry, lock_ttl_seconds: int, default_branch_name: str,
    ) -> None: ...
    async def calculate(self, *, branch_name: str, impact_id: str, task_id: str) -> StagedImpactOutcome: ...
```

`StagedImpactOutcome` holds whether the impact was stored, its invalid operations, its schema error,
its validation outcomes, the planned step and the error of a failed calculation, so the apply can
decide without reading the impact back. Its `__post_init__` raises `ValueError` for invalid
operations with a schema error, for either of them with validations, a step or an error, and for an
error with validations. `StagedOperationCheck` raises `ValueError` for problems with a schema
error.

- `task_id` is the ID of the task that runs the calculation: the flow passes the ID of its flow run,
  and an apply passes its own. `StagedImpactStore.set_impact_task_id(*, impact_id, task_id) -> bool`
  stores it on a `running` impact that is still linked to its staged schema change; when it returns
  false, the calculation stops and stores nothing.
- The three collaborators that the calculator reads through are protocols of
  `core/schema_change/protocols.py`, so that a test can replace each one:
  `BranchSchemaStateReader.read(*, branch_name)` (`BranchSchemaReader`),
  `StagedOperationFitChecker.check(...)` (`StagedOperationChecker`) and
  `SchemaChangeStepPlanner.plan_direction(...)` (`SchemaReplayPlanner`). The calculation takes
  `branched_from` and the schema hash from the one read of the branch that `read` returns.
- `default_branch_name` names the branch whose schema the operation check reads as the schema of
  the default branch.
- A stage that raises becomes an `ImpactStageError` (`calculator.py`) that holds the fixed text of the
  stage. The read of the staged change and the task ID write are part of the read stage. When
  `fail_impact` itself raises, `calculate` raises that error. A cancellation of the caller sets a
  `running` impact to `failed` with `SCHEMA_CHANGE_STAGED_IMPACT_CANCELLED_ERROR`, then the
  cancellation is raised. Taking the lock of the branch and reading the branch and its schema each
  have a text of their own,
  `SCHEMA_CHANGE_STAGED_IMPACT_LOCK_ERROR` and `SCHEMA_CHANGE_STAGED_IMPACT_READ_ERROR`.
- The staged schema change is planned with the version 0 (`STAGED_SCHEMA_CHANGE_PLANNING_VERSION`).

### `BranchSchemaReader` (`branch_schema_reader.py`)

Returns a branch's schema as stored in the database, refreshing the worker's registry for that
branch first when its hash differs from the stored one (research R5). The calculation, the apply
and the staged schema view read the schema through it.

```python
@dataclass(frozen=True)
class BranchSchemaState:
    branch: Branch                                     # the stored branch, read under the same lock
    schema: SchemaBranch
    schema_hash: str


class BranchRegistryReloader(Protocol):
    async def __call__(self, db: InfrahubDatabase, branch: Branch) -> None: ...


class BranchSchemaReader:
    def __init__(
        self, db: InfrahubDatabase, schema_manager: SchemaManager,
        lock_registry: InfrahubLockRegistry, registry_reloader: BranchRegistryReloader,
    ) -> None: ...
    async def read(self, *, branch_name: str) -> BranchSchemaState: ...
    async def refresh_registry(self, *, branch_name: str) -> SchemaBranch: ...
```

`refresh_registry` (protocol `BranchRegistrySchemaReader`) runs the check and the reload of `read`,
takes the local schema lock only when the hashes differ, and returns the schema of the registry
without a copy. The staging candidate reader, under the global schema lock, and
`StagedDataChangeChecker` read the schema through it, and `StagedApplyAdmission` refreshes the
registry through it under the locks of the apply.

For the staged schema view, pull request 4 changes `read` to take the branch (`read(*, branch)`) and
to copy the schema with `SchemaBranch.duplicate_with_own_cache`, so the copy has a node cache of its
own (research R14).

`read` holds `lock_registry.local_schema_lock()`, which the recurring refresh of the registry also
holds. It reads the stored branch by its name (`Branch.get_by_name`) and returns it, so that the
branch and its schema come from one read. It compares the stored `schema_hash.main` with the hash of
the schema in the registry and, when they differ, calls `registry_reloader`, which is
`tasks/registry.py::reload_branch_registry`: it loads the schema (`SchemaManager.load_schema`),
replaces the branch that the registry caches and builds the GraphQL schema, as
`update_branch_registry` does. The cached branch, its hash and the schema so change together.
`BranchSchemaState.schema_hash` is the hash of the schema returned (`schema.get_hash()`), not the
hash read before the load. The schema returned is a copy (`SchemaBranch.duplicate`), made under the
lock, because a later refresh of the registry changes the registry's schema in place while the
calculation awaits its validations.

### `StagedSchemaChangeApplier` (`applier.py`)

The one entry point of an apply (research R9). Has `StagedApplyAdmission` refuse a staged change
other than the one the mutation named and an apply that runs or stopped, takes the calculation lock,
the apply lock and the schema lock of the branch (research R5, R19), has the admission check the
branch and the staged change again under them, stores the branch's `schema_changed_at` on the
application, has the planner replace the impact and run the calculator, refuses or runs the update
at a second timestamp, records the result, and has the announcer refresh the worker and send the
events.

```python
class StagedApplyStatus(Enum):
    REFUSED = "refused"
    FAILED = "failed"


@dataclass(frozen=True)
class AppliedStagedChange:
    version: int
    schema_hash: str


@dataclass(frozen=True)
class UnappliedStagedChange:
    status: StagedApplyStatus
    error: str


type StagedApplyResult = AppliedStagedChange | UnappliedStagedChange


class StagedSchemaChangeApplier:
    def __init__(
        self, *, admission: StagedApplyAdmission, locks: StagedApplyLocks, planner: StagedApplyPlanner,
        store: StagedApplyStore, version_resolver: SchemaChangeVersionResolver,
        update_executor: SchemaUpdateExecutor, announcer: StagedApplyAnnouncer,
        branch_status: StagedApplyBranchStatusWriter, clock: Callable[[], Timestamp],
    ) -> None: ...
    async def apply(
        self, *, branch_name: str, schema_change_id: str, user_id: str,
        migrations_run: WorkflowMigrations, task_id: str,
    ) -> StagedApplyResult: ...
```

- `StagedApplyAdmission` (`apply_admission.py`) decides whether the apply may start.
  `check_before_locks(*, branch_name, schema_change_id) -> RefusedApply | None` runs
  `StagedApplyGate.check_reviewed` before the apply waits for the locks.
  `admit(*, branch_name, schema_change_id) -> AdmittedApply | RefusedApply` runs under the locks:
  it reads the stored branch, refuses a branch still `APPLYING` (an earlier apply whose worker
  stopped, because the caller holds the apply lock) and a branch in `APPLY_FAILED`, runs the
  `BranchWriteChecker` (`BranchStatusChecker.check`) and turns its `BranchStatusError` into a
  refusal, refreshes the registry of the worker through
  `BranchRegistrySchemaReader.refresh_registry`, and runs `check_reviewed` again. `AdmittedApply`
  holds the branch and the staged change as read under the locks; `RefusedApply` holds the text.
- `StagedApplyGate` (`apply_gate.py`, see its section below) reads the staged change and the state
  of its apply. Under the apply lock, a `running` application is one that an earlier apply left
  (`LEFT_RUNNING`).
- `StagedApplyLocks` (`apply_locks.py`) holds the calculation lock (with its time to live), the
  apply lock and `global_schema_lock()`, in that order.
- `StagedApplyPlanner` (`apply_planner.py`) replaces the impact with
  `replace_staged_impact_for_apply` and runs the calculator, and returns `PlannedStagedUpdate`,
  `RefusedStagedUpdate` (`build_apply_refusal_text`) or `UncalculatedStagedUpdate`. It records
  nothing.
- The applier writes its records through the protocol `StagedApplyStore`
  (`core/schema_change/protocols.py`), which `SchemaChangeRepository` implements:
  `start_staged_apply`, `set_staged_apply_update_at`, `mark_staged_applied`, `mark_staged_refused`
  and `mark_staged_failed`. `SchemaChangeVersionResolver.resolve_next` gives the version and the
  parent that `mark_staged_applied` writes.
- `StagedApplyAnnouncer.announce_applied(*, branch, schema_change_id, version, diff, context)` is a
  protocol of `core/schema_change/protocols.py`;
  `schema/load_applier.py::SchemaChangeAppliedNotifier` implements it, so the applier does not
  import `infrahub.events`.
- `task_id` is the ID of the task of the apply, which the impact stores.
- `apply` returns `REFUSED` with the text, and writes no record, for each refusal of the admission:
  a branch status that blocks, a branch with no staged change, a staged change other than
  `schema_change_id` (the message of `StagedSchemaChangeReplacedError`), and an apply that runs or
  that stopped. It also returns `REFUSED` with the message of `StagedSchemaChangeNotFoundError` when
  `start_staged_apply` creates nothing.
- After the admission it calls `branch_status.mark_applying`. When it ends, applied, refused, or
  failed with a rollback that completed, it calls `branch_status.reopen` with the status of the
  branch before the apply; an applied apply does so before `announce_applied`.
- It returns `REFUSED` after `mark_staged_refused` for an invalid change, a step that the planner
  refuses and a validation that did not pass, and `FAILED` after `mark_staged_failed` for a
  calculation that failed without raising.
- After the calculation it takes a second timestamp from the clock and writes it on the step with
  `set_staged_apply_update_at`. When that writes nothing, because the application is no longer
  `running`, it returns `FAILED` with `SCHEMA_CHANGE_STAGED_APPLY_ENDED_ERROR` and runs no update.
  It then resolves the version; the update, its migrations and `applied_at` use the second
  timestamp, and the final step of the update calls `mark_staged_applied`, which raises
  `SchemaChangeRecordNotFoundError` when it writes nothing.
- A calculation or an update that raises is recorded as failed, and the exception is raised again.
  When the update raises `SchemaUpdateRollbackError`, because the rollback of the coordinator did
  not complete, it records nothing, calls `branch_status.mark_apply_failed` before it releases its
  locks, and raises the error.
  A cancellation while the application is written, or during the calculation, is recorded as failed
  with `SCHEMA_CHANGE_STAGED_APPLY_CANCELLED_ERROR`.
- The flow raises `StagedSchemaChangeNotAppliedError` (`exceptions.py`) for an
  `UnappliedStagedChange`.

`SchemaUpdateNotifier` (`schema/load_applier.py`) is the refresh of the registry and the worker's
schema hash (`refresh(*, branch)`) and the send of `SchemaUpdatedEvent`
(`send_schema_updated(*, branch, diff, meta)`, with the meta from its caller, research R20);
`notify` calls both. `SchemaLoadApplier` takes it as `notifier` through the `SchemaUpdateAnnouncer`
protocol. `SchemaChangeAppliedNotifier(*, schema_update_notifier, event_service, staged_schemas)` calls
`refresh`, clears the branch's entry of `staged_schemas` (the `StagedSchemaCache` of the worker), sends
`SchemaChangeAppliedEvent`, then calls `send_schema_updated` with a meta built from that event.

`StagedSchemaChangeDiscarder(*, gate, store, staged_schemas)` (`discarder.py`) is the discard:
`discard(*, branch_name, schema_change_id) -> None`. It refuses an unfinished apply through
`StagedApplyGate.refuse_unfinished_apply`, runs `discard_staged_schema_change` with the reviewed ID,
and, when the statement deleted nothing, runs `check_reviewed` and raises its refusal:
`StagedSchemaChangeReplacedError` (409) when the branch stages another schema change,
`StagedSchemaChangeNotFoundError`, or `StagedSchemaChangeApplyUnfinishedError` for an apply that
started after the first read. When the same change is still staged and no apply runs, the statement
found an apply that ended before the second read, and the discard raises
`StagedSchemaChangeApplyUnfinishedError` with the text of
`SCHEMA_CHANGE_STAGED_APPLY_ENDED_DURING_REQUEST_ERROR`.
After a discard it clears the branch's entry of `staged_schemas`.

### `SchemaChangeStager` (`stager.py`) and `StoredBranchStagingCandidateReader` (`candidate_reader.py`)

The one entry point of a staging; `api/schema.py::stage_schema` resolves it with `Depends()` through
`build_schema_change_stager` (research R3).

```python
class SchemaChangeStager:
    def __init__(
        self, *, lock_registry: InfrahubLockRegistry, apply_gate: StagedApplyGate,
        candidate_reader: StagingCandidateReader, schema_changes: StagedSchemaChangeWriter,
        event_service: InfrahubEventService, submitter: StagedImpactCalculationSubmitter,
    ) -> None: ...
    async def stage(
        self, *, branch_name: str, schemas: Sequence[SchemaRoot], clears: SchemaFieldClears,
        account_id: str, context: InfrahubContext, request_id: str,
    ) -> SchemaStageResult: ...


class StoredBranchStagingCandidateReader:   # satisfies StagingCandidateReader
    def __init__(
        self, *, db: InfrahubDatabase, candidate_builder: SchemaCandidateBuilder,
        schema_reader: BranchRegistrySchemaReader, branch_status_checker: BranchStatusChecker,
        default_branch_name: str,
    ) -> None: ...
    async def read_branch(self, *, branch_name: str) -> Branch: ...
    async def build_candidate(
        self, *, branch: Branch, schemas: Sequence[SchemaRoot], clears: SchemaFieldClears
    ) -> StagingCandidate: ...
```

`stage` refuses an unfinished apply through the gate, then, under the global schema lock, reads the
branch as stored (a branch that does not accept writes raises `ValidationError`), refuses an
unfinished apply again, reloads the registry when it holds an older schema of the branch or of the
default branch, builds the candidate of the files and stores it with
`stage_schema_change`. Files that change nothing return a result with no schema change ID and no
task ID. A diff with no operation raises `SchemaChangeWithoutOperationError`. Once the change is
stored, it sends `SchemaChangeStagedEvent` (a send that raises is logged) and submits the
calculation through `StagedImpactCalculationSubmitter`. The whole staging, from the lock to the
submission, is shielded from a cancellation of the caller, so a stored change always has its event
and its submission.
`SchemaStageResult` holds `schema_change_id`, `task_id`, `diff` and `warnings`; `task_id` is `None`
when the submitter set the impact to `failed`, and `stage` raises `StagedImpactNotSubmittedError`
when the impact is left `running` (spec FR-010).

### `StagedApplyState` (`apply_state.py`) and `StagedApplyLockReader` (`apply_lock_reader.py`)

Tells an apply that runs from an apply that stopped (research R19).

```python
class StagedApplyState(Enum):
    NONE = "none"
    RUNNING = "running"
    STOPPED = "stopped"                            # apply failed, or the lock is held by a worker that is not active
    STOPPED_WITHOUT_LOCK = "stopped_without_lock"  # no worker holds the lock: absent, or its token cannot be read
    LOCK_LEFT = "lock_left"                        # no running application, and a stopped worker holds the lock
    LEFT_RUNNING = "left_running"                  # found running by the holder of the apply lock


def describe_unfinished_apply(*, branch_name: str, state: StagedApplyState) -> str | None: ...


class StagedApplyLockStatus(Enum):
    ABSENT = "absent"  # no worker holds the lock: absent, or its token names no worker
    HELD = "held"      # an active worker holds it, or its holder asked for it less than the grace period ago
    LEFT = "left"      # a worker that is not active holds it, and asked for it more than the grace period ago


@dataclass(frozen=True)
class StagedApplyLock:
    status: StagedApplyLockStatus
    worker_id: str | None


class StagedApplyLockReader:
    def __init__(
        self, *, cache: InfrahubCache, lock_registry: InfrahubLockRegistry, worker_liveness: WorkerLiveness,
        grace_period_seconds: int, clock: Callable[[], Timestamp],
    ) -> None: ...
    def is_held_by_current_task(self, *, branch: str) -> bool: ...
    def is_in_grace_period(self, *, since: Timestamp) -> bool: ...
    def cache_key(self, *, branch: str) -> str: ...
    async def read(self, *, branch: str) -> StagedApplyLock: ...
    async def read_each(self, *, branches: Sequence[str]) -> dict[str, StagedApplyLock]: ...
    async def list_locked_branches(self) -> list[str]: ...
```

The staging, the recalculation, the apply and the discard read the state of an apply through
`StagedApplyGate`, which reads the stored status of the branch and reads the apply lock through
`StagedApplyLockReader`. The detection (`StagedApplyFailureIdentifier`) and the recovery
(`StagedApplyRecoverer`) read the apply lock through the same reader, with `read_each`, which lists
the active workers at most once for every branch. The lock key format is in `cache_key` only. The
calculation does not read the state. The factory is `build_staged_apply_lock_reader(cache,
lock_registry, worker_liveness)`, which takes the grace period from
`merge_failure_grace_period_seconds`.

`describe_unfinished_apply` returns the text of the refusal of a state, or `None` for `NONE`. The
text of `STOPPED` names `infrahub recover apply <branch>`, the texts of `STOPPED_WITHOUT_LOCK` and
`LEFT_RUNNING` name `infrahub recover apply <branch> --force`, and the text of `LOCK_LEFT` names the
wait for the lock cleanup task and `infrahub recover apply <branch>`. The lock reader measures the
grace period from the time in the token of the lock, which is the time the worker asked for it.

### `StagedApplyWriteBlocker` (`apply_write_blocker.py`)

```python
STAGED_APPLY_PROTECTED_CACHE_KEY_PREFIX = "schema_change:apply_protected:"


class StagedApplyProtectionState(Enum):
    APPLYING = "APPLYING"
    APPLY_FAILED = "APPLY_FAILED"


class StagedApplyWriteBlocker:
    def __init__(self, cache: InfrahubCache) -> None: ...
    async def set(self, *, branch: str, state: StagedApplyProtectionState) -> None: ...
    async def get(self, *, branch: str) -> StagedApplyProtectionState | None: ...
    async def delete(self, *, branch: str) -> None: ...
    async def list_protected_branches(self) -> list[str]: ...
```

One key per branch. `get` raises `MalformedStagedApplyProtectionError` for a value it cannot parse.
`BranchStatusChecker.check_applying_status` reads it, and falls back to the branch status in the
database when the cache raises; `BranchStatusChecker.check` calls it.
`BranchStatusChecker.check_stored_applying_status(branch_name)` reads only the stored branch status,
because a cache flush removes the write block while the status stays; the merge
(`BranchMergeOrchestrator`) and the rebase (`core/branch/tasks.py::rebase_branch`) call it for both
branches under the global graph lock. An apply holds the schema lock until it ends, so that read
finds the status that an apply which ended while they waited left on the branch.

### `StoredStagedApplyBranchStatusWriter` (`apply_branch_status.py`)

Implements the protocol `StagedApplyBranchStatusWriter` (`protocols.py`):

```python
class StagedApplyBranchStatusWriter(Protocol):
    async def mark_applying(self, *, branch: Branch) -> None: ...
    async def mark_apply_failed(self, *, branch: Branch) -> None: ...
    async def reopen(self, *, branch: Branch, status: BranchStatus) -> None: ...
```

`mark_applying` and `mark_apply_failed` set the write block, then save the status of the branch;
`reopen` saves the status, then deletes the write block. The factory is
`build_staged_apply_branch_status_writer(db, cache)`. `StagedSchemaChangeApplier` takes it as
`branch_status`.

### `StagedApplyFailureIdentifier` (`apply_failure_identifier.py`)

```python
class StagedApplyFailureIdentifier:
    def __init__(
        self, *, db: InfrahubDatabase, lock_reader: StagedApplyLockReader,
        write_blocker: StagedApplyWriteBlocker, branch_status: StagedApplyBranchStatusWriter,
    ) -> None: ...
    async def scan(self) -> list[str]: ...


# factory.py
async def scan_for_stopped_staged_applies(db: InfrahubDatabase, service: InfrahubServices) -> list[str]: ...
```

`scan` sets each `APPLYING` branch whose apply lock holder has stopped to `APPLY_FAILED`, returns
their names, then reconciles the write blocks with the branch statuses, with the mapping
`STAGED_APPLY_PROTECTION_OF_STATUS` (`apply_write_blocker.py`), which `BranchStatusChecker` also
reads. The flow
`tasks/staged_apply_watcher.py::detect_stopped_staged_applies` (workflow `STAGED_APPLY_WATCHER`,
every minute) and the start of the API server call `scan_for_stopped_staged_applies`.

### `StagedApplyGate` (`apply_gate.py`)

```python
class StagedApplyGate:
    def __init__(
        self, *, schema_changes: StagedSchemaChangeReader, branch_reader: BranchStateReader,
        lock_reader: ApplyLockReader,
    ) -> None: ...
    async def read(self, *, branch_name: str) -> GatedStagedSchemaChange | None: ...
    async def refuse_unfinished_apply(self, *, branch_name: str) -> StagedSchemaChangeState | None: ...
    async def check_reviewed(
        self, *, branch_name: str, schema_change_id: str
    ) -> StagedSchemaChangeState | ReviewedChangeRefusal: ...
```

`read` returns the staged schema change of the branch with the refusal of its apply state, or `None`
when the branch holds none; it never waits for the apply lock. When the task that reads holds the
apply lock (`ApplyLockReader.is_held_by_current_task`), a `running` apply application is one that no
worker runs (`LEFT_RUNNING`). `refuse_unfinished_apply` raises `StagedSchemaChangeApplyUnfinishedError`
(`exceptions.py`, a `ValidationError`) with the text of `describe_unfinished_apply` while an apply
runs and after an apply stopped; `StagedSchemaChangeDiscarder`, `StagedImpactRecalculator` and
`SchemaChangeStager` call it. `check_reviewed` returns, in this order, the refusal of a branch with
no staged schema change, of an unfinished apply, and of a branch that stages another schema change
than `schema_change_id`; `SchemaChangeStagedApply`, `StagedApplyAdmission` and
`StagedSchemaChangeDiscarder` call it. The factory is `build_staged_apply_gate`.

### `StagedApplyRecoverer` (`apply_recoverer.py`)

The one entry point of `infrahub recover apply` (research R19).

```python
class StagedApplyRecoverer:
    def __init__(
        self, *, db: InfrahubDatabase, repository: SchemaChangeRepository,
        branch_reader: BranchStateReader, branch_status: StagedApplyBranchStatusWriter,
        lock_reader: StagedApplyLockReader, rollbacker: GraphRollbacker,
        schema_realigner: DestinationSchemaRealigner, lock_cleaner: StaleLockCleaner,
        worker_liveness: WorkerLiveness,
    ) -> None: ...
    async def preview(self, *, branch_name: str | None, force: bool) -> list[StagedApplyRecoveryReport]: ...
    async def recover(
        self, *, branch_name: str | None, branch_names: frozenset[str], force: bool
    ) -> list[StagedApplyRecoveryReport]: ...
```

Each `StagedApplyRecoveryReport` names the branch, the action (`StagedApplyRecoveryAction`:
`rollback`, `reopen`, `lock_clearing`), the schema change, the application and the step's `at` of a
`rollback`, the outcome (`StagedApplyRecoveryOutcome`: `recoverable` in a preview, `recovered`,
`refused`, `failed`) and the error of a recovery that was refused or failed; a report with another
combination of outcome and error, or of action and application, raises `ValueError`. An empty list
means nothing to recover. `recover` recovers only the branches of `branch_names`, which the preview
listed as recoverable.

The branches to recover are those in `APPLY_FAILED`; those still `APPLYING` whose apply lock
holder has stopped, or, with `force`, whose apply lock is absent; and the other branches whose apply
lock holder has stopped, whose locks only are cleared. Without `force`, a branch whose running
application has a migration record `running` is `refused` with
`SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_MIGRATION_RUNNING_ERROR`, and a branch still `APPLYING` whose
apply lock is absent with `SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_LOCK_ABSENT_ERROR`. A `waiting`
migration record refuses nothing, because the recovery sets the step to `failed` before it rolls
back, and a migration that starts later finds the step failed and writes nothing.
For each blocked branch, the recovery sets a branch still `APPLYING` to `APPLY_FAILED`; with a
running application, it calls `fail_stopped_apply_step(application_id=..., error=...,
fail_running_migrations=force)`, which refuses the recovery when it finds a `running` migration
record and `force` is false (`SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_MIGRATION_RUNNING_ERROR`), sets
that record to `failed` when `force` is true, and refuses the recovery for an apply that ended
(`SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ALREADY_ENDED_ERROR`, nothing rolled back); then it rolls back
at the step's `at` and restores the schema hash of the branch, each retried after a transient
database error (`retry_db_transaction`), and calls `mark_staged_failed`; it clears the impact
lock and the apply lock of the branch and the global schema lock with
`StaleLockCleaner.clear_if_holder_inactive`, against the active workers listed once for the run
(and, with `force`, the apply lock and the global schema lock with `clear_if_token_unreadable` when
their token names no worker); then it sets the branch to `OPEN` and deletes the write block. A
failed step gives `failed` with an error that names the step (`StagedApplyRecoveryStep`) and leaves
the branch `APPLY_FAILED`, and a `mark_staged_failed` that returns false gives `failed` with
`SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ENDED_DURING_ROLLBACK_ERROR`. The factory is
`build_staged_apply_recoverer(db, schema_manager, cache, lock_registry, worker_liveness)`;
`cli/recover.py::build_command_staged_apply_recoverer(db, cache, worker_liveness)` builds it with a
schema manager that holds only the internal schema.

### The records of an apply (`StagedApplyStore`, `SchemaChangeVersionResolver`)

The applier writes the records of an apply through the protocol `StagedApplyStore`
(`core/schema_change/protocols.py`), which `SchemaChangeRepository` implements (see "Changed
components"):

```python
class StagedApplyStore(Protocol):
    async def start_staged_apply(
        self, *, schema_change_id: str, branch: str, at: Timestamp,
        branch_schema_changed_at: Timestamp | None, user_id: str,
    ) -> StartedApply | None: ...
    async def set_staged_apply_update_at(self, *, application_id: str, at: Timestamp) -> bool: ...
    async def mark_staged_applied(
        self, *, application_id: str, version: int, parent_id: str | None, applied_at: Timestamp, user_id: str,
    ) -> bool: ...
    async def mark_staged_refused(self, *, application_id: str, text: str, user_id: str) -> bool: ...
    async def mark_staged_failed(self, *, application_id: str, error: str, user_id: str) -> bool: ...
```

`start_staged_apply` returns `None` when the schema change is not staged on the branch or an apply
of it is `running`. `set_staged_apply_update_at` writes the timestamp of the update on the step, and
returns false when the application is no longer `running`. The existing
`SchemaChangeVersionResolver.resolve_next(*, branch)` (`core/schema_change/version_resolver.py`)
returns the next version of the branch and its parent; the applier holds the schema lock until
`mark_staged_applied` writes them, and raises `SchemaChangeRecordNotFoundError` when
`mark_staged_applied` returns false. The factory is `build_schema_change_version_resolver(db,
default_branch_name)`.

The history lists the schema changes of a branch by `applied_at`, and one that is not applied by
`created_at` (`SchemaChangeListQuery`), because an applied staged change keeps the `created_at` of
its staging.

### `StagedDataChangeChecker` (`data_change_checker.py`)

```python
class StagedDataChangeChecker:
    def __init__(self, db: InfrahubDatabase, schema_reader: BranchRegistrySchemaReader, edge_limit: int) -> None: ...
    async def has_changed(self, *, branch: str, kinds: Sequence[str], since: Timestamp) -> bool | None: ...
```

Keeps the kinds that the stored schema of the branch holds, read through
`BranchSchemaReader.refresh_registry`, and runs `DataChangedQuery` once, on `branch`
and the global branch, with the kinds as label predicates. The query reads the edges that changed
after `since` from the indexes on `from` (and on `to` for `IS_RELATED`, `HAS_SOURCE` and
`HAS_OWNER`), at most `edge_limit` of them, of every branch, and returns `DataChangedQueryResult`;
`None` when no edge read changed a node of the kinds and more edges changed (research R10).
`StagedImpactDataChangeReader.read(*, impact_id, branch, since) -> bool | None` maps the kinds of
the records to their names on the branch and calls it.

### `StagedSchemaChangeGuard` (`guard.py`)

```python
class StagedSchemaChangeGuard:
    def __init__(self, *, schema_changes: StagedSchemaChangeReader) -> None: ...
    async def refuse_schema_change(self, *, branch: str) -> None: ...
    async def refuse_merge(self, *, branch: str, proposed_change_id: str | None) -> None: ...
    async def refuse_branch_merge(self, *, branch: str) -> None: ...
    async def refuse_proposed_change_merge(self, *, branch: str) -> None: ...
```

Each method raises `StagedSchemaChangeRefusedError` (`exceptions.py`, a `ValidationError`) when the
branch has a staged change, with the text of spec FR-015 for its action.
`refuse_schema_change` takes no `force`: the caller calls it only when `force` is false. It is the
check of the schema load, after the early return of an empty diff, and of the dropdown and enum
mutations. The merge methods take no `force`: a merge of a branch with a staged change is always
refused. `refuse_branch_merge` is the check of `BranchMerge`; `refuse_proposed_change_merge` is the
check of `ProposedChangeMerge` and of the update of a proposed change to `merged`, called before the
proposed change is set to `merging` (research R11). `refuse_merge` calls
`refuse_proposed_change_merge` when `proposed_change_id` is given and `refuse_branch_merge`
otherwise; the merge flow `merge_branch` calls it under the global merge lock, before it sets the
write block, and `BranchMergeOrchestrator` calls it again under the global graph lock, before the
merge writes anything.

### `StagedSchemaProvider` and its cache (`staged_schema.py`, `staged_schema_cache.py`, `staged_schema_cache_registry.py`)

```python
class StagedSchemaProvider:
    def __init__(
        self, *, versions: StagedSchemaVersionReader, schema_changes: StagedSchemaChangeReader,
        branch_reader: BranchStateReader, schema_reader: BranchSchemaStateReader,
        operation_checker: StagedOperationFitChecker,
        cache: StagedSchemaCache, default_branch_name: str,
    ) -> None: ...
    async def get(self, *, branch: Branch) -> SchemaBranch: ...


@dataclass(frozen=True)
class StagedSchemaEntry:
    schema_hash: str
    default_branch_schema_hash: str
    schema_change_id: str
    schema: SchemaBranch


class StagedSchemaCache:
    def get(self, *, branch: str) -> StagedSchemaEntry | None: ...
    def store(self, *, branch: str, entry: StagedSchemaEntry) -> None: ...
    def clear(self, *, branch: str) -> None: ...
```

`build_staged_schema_provider(*, db, schema_manager, lock_registry, registry_reloader,
default_branch_name, cache)` builds the provider. `versions` and `schema_changes` are
`SchemaChangeRepository`: `get_staged_schema_version(*, branch, default_branch) -> StagedSchemaVersion`
(`SchemaChangeStagedVersionQuery`) reads, in one statement that starts from the `Branch(name)` index,
the `schema_hash.main` that the branch stores, the one that the default branch stores, and the ID of
the branch's staged change (`None` when it holds none), and raises `BranchNotFoundError` for a branch
that is not stored or is being deleted. The cache entry is current when both hashes and the ID are
those it was built from. On a build, the provider reads the staged change, then the copies of the
schemas of the branch and of the default branch through `schema_reader.read`, which pull request 4
changes to copy with `SchemaBranch.duplicate_with_own_cache`, so neither the check nor the
processing works on the registry's objects. The operation checker of the view, built with
`SchemaChangeApplier(processor=SavedSchemaProcessor())`, checks and processes the schema once and
returns it; the provider stores it after `SchemaBranch.purge_unused_cache_entries`, which keeps in
the copy's node cache only the nodes of its kinds. Every error of that processing that the checker
catches becomes `StagedSchemaChangeInvalidError` with the schema error, and the earlier cache entry
stays.

Raises `StagedSchemaChangeNotFoundError` (HTTP 404) when the branch has no staged change, and
`StagedSchemaChangeInvalidError` (HTTP 422) with the invalid operations or the schema error. With
invalid operations, the error holds one entry of `errors` for each, and `error_extensions` holds its
`position`, `reason` and `current_value`; `Error.error_extensions` and the REST envelope take JSON
values for that. Each message ends with `STAGED_SCHEMA_CHANGE_INVALID_NEXT_STEP` ("Stage the file
again against the current schema of the branch, or discard the staged schema change."); with several
invalid operations, `message` says it once. `StagedSchemaCache` holds at most one entry per branch, keyed by the branch name,
with the two schema hashes and the staged change ID it was built from;
`staging/staged_schema_cache_registry.py::get_staged_schema_cache` builds it on first use. `StagedSchemaCache.clear(branch=...)` drops the entry of a branch; the handler of
`RefreshRegistryStagedSchema` and the process that sends the message call it (research R14).

### `RefreshRegistryStagedSchema` (`message_bus/messages/refresh_registry_staged_schema.py`)

```python
class RefreshRegistryStagedSchema(InfrahubMessage):
    branch: str
```

Routing key `refresh.registry.staged_schema`, registered in `message_bus/messages/__init__.py`.
Handler in `message_bus/operations/refresh/registry.py`: skips a message of its own process, then
clears the branch's entry. Returned by the `get_messages` of the staging, discard and apply events
and of `BranchDeletedEvent`, with `meta.initiator_id` set to the event's `initiator_id`, so the
process that sent the event skips it. Each sender clears its own entry before the send: the
`stage_schema` endpoint, `StagedSchemaChangeDiscarder`, `SchemaChangeAppliedNotifier`, and
`BranchDeleteOrchestrator`, which takes `staged_schemas: StagedSchemaCache` as a required
constructor argument.

### The workflows (`tasks.py`)

```python
@flow(name="schema-change-staged-impact-calculate", ...)
async def calculate_staged_impact(branch_name: str, impact_id: str, context: InfrahubContext) -> None: ...

@flow(name="schema-change-staged-apply", ...)
async def apply_staged_schema_change(branch_name: str, schema_change_id: str, context: InfrahubContext) -> None: ...
```

Each resolves `get_database()`, the lock registry and the workflow adapter at its top, builds its
component through the factory, and returns nothing. `calculate_staged_impact` also builds the two
collaborators that import a workflow module, `StepValidationRunner` and `MigrationImpactCounter`, and
passes them, with `tasks/registry.py::reload_branch_registry` as `registry_reloader`, to
`build_staged_impact_calculator(*, db, schema_manager, lock_registry, registry_reloader,
default_branch_name, validation_runner, migration_counter)`: `core/schema_change/factory.py` cannot
import `staging/migration_counter.py`, which imports `core/migrations/schema/tasks.py`, which imports
the factory. `apply_staged_schema_change` builds the same two collaborators, and the
`SchemaUpdateCoordinator`, the `BranchStatusChecker` and the `SchemaChangeAppliedNotifier`, and passes
them to `build_staged_schema_change_applier(*, db, schema_manager, lock_registry, registry_reloader,
default_branch_name, validation_runner, migration_counter, status_checker, update_executor,
announcer, cache, worker_liveness)`. `build_staged_schema_change_discarder(db, cache,
lock_registry, worker_liveness)` builds the discarder; pull request 4 adds `staged_schemas`.
`build_staged_apply_lock_reader(cache, lock_registry, worker_liveness)` reads the grace period from
the settings. Definitions `SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE`
and `SCHEMA_CHANGE_STAGED_APPLY` in `workflows/catalogue.py`, added to `WORKFLOWS`, with the tag
`WorkflowTag.DATABASE_CHANGE` on the apply.

## Changed components

### `SchemaChangeRepository` (`core/schema_change/repository.py`)

New methods, each one statement:

| Method | Writes or reads |
| --- | --- |
| `stage_schema_change(*, branch, operations, at, user_id) -> StagedSchemaChange \| None` | deletes the branch's staged change with its operations and its impact; creates the staged change, its operations, and a `running` impact linked to it; `None`, and nothing written, when an apply of the replaced change is `running` |
| `get_staged_schema_change(*, branch) -> StagedSchemaChangeState \| None` | the staged change, its operations, and the `at` of a `running` `apply` application of it |
| `get_staged_schema_version(*, branch, default_branch) -> StagedSchemaVersion` | the `schema_hash.main` that the branch stores, the one that the default branch stores, and the ID of its staged change, or `None` for the ID; a stored hash of `NULL_VALUE` gives `None`; raises `BranchNotFoundError` for a branch that is not stored or is being deleted |
| `list_running_staged_applies(*, branch: str \| None) -> list[RunningStagedApply]` | the `running` `apply` applications, of one branch or of every branch (`None`), with the application's `at` (`started_at`, the start of the apply), the step's `at`, the stored `branch_schema_changed_at`, and whether a migration record of the step is `running` (`has_running_migration`) |
| `fail_stopped_apply_step(*, application_id, error, fail_running_migrations) -> StoppedApplyStepFailure` | the step of the running application to `failed` with the error (`FAILED`); the application stays `running`. A migration record of the step that is `running` stops the write (`MIGRATION_RUNNING`, nothing written) unless `fail_running_migrations` is true, which sets that record to `failed` with the error added to its errors; the other migration records keep their status. `APPLY_ENDED`, nothing written, when the application is not the running application of an apply |
| `discard_staged_schema_change(*, branch, schema_change_id) -> bool` | deletes the schema change of the ID, its operations and its impact, when it is the staged one of the branch and no apply of it runs; returns whether it deleted it |
| `start_staged_apply(*, schema_change_id, branch, at, branch_schema_changed_at, user_id) -> StartedApply \| None` | the `apply` application and its `running` step, linked to the staged change; `None`, and nothing created, when the change is not staged on the branch or an apply of it is `running`. `StartedApply` (`schema_change_id`, `application_id`, `step_id`) is defined in `repository.py` |
| `set_staged_apply_update_at(*, application_id, at) -> bool` | the `at` of the step of the `running` application, set to the timestamp of the update before the update writes; the application keeps the start of the apply |
| `mark_staged_applied(*, application_id, version, parent_id, applied_at, user_id) -> bool`, `mark_staged_refused(*, application_id, text, user_id) -> bool`, `mark_staged_failed(*, application_id, error, user_id) -> bool` | the end of an apply (research R9), written only to the `running` application of an apply of a staged change; `mark_staged_applied` also deletes the impact |

### `SchemaChangeImpactRepository` (`core/schema_change/impact_repository.py`, new)

| Method | Writes or reads |
| --- | --- |
| `replace_staged_impact_for_recalculation(*, branch, schema_change_id, at, user_id) -> str \| None` | deletes the branch's `staged` impact with its step and records; creates a `running` one linked to the staged change; returns `None` and writes nothing when the branch does not hold that staged change, or when an apply of it is `running` |
| `replace_staged_impact_for_apply(*, branch, schema_change_id, at, user_id) -> str \| None` | as `replace_staged_impact_for_recalculation`, and also while an apply of the change is `running`, because the apply replaces the impact of the change it applies; returns `None` and writes nothing when the branch does not hold that staged change |
| `get_impact(*, impact_id) -> SchemaChangeImpact \| None` | |
| `get_schema_change_impacts(*, schema_change_ids) -> dict[str, SchemaChangeImpact]` | for the GraphQL loader |
| `complete_impact(*, impact_id, built: BuiltImpact \| None, facts: ImpactCalculationFacts, invalid_operations, schema_error) -> bool` | the step, the planned migration records with `kind_counts` and their cause edges, the validation records with their cause edges, and the impact's fields; `built` is `None` when `invalid_operations` is not empty or `schema_error` is set, and then no step is stored; matches the `running` impact and its staged change, and writes nothing when either is gone or the impact is no longer `running`; raises `ValueError` when `built` is given together with a problem, when neither is given, or when `built` does not hold exactly one step |
| `fail_impact(*, impact_id, error) -> bool` | sets a `running` impact to `failed` with the error; writes nothing when the impact or its staged change is gone, or the impact is no longer `running` |
| `set_impact_task_id(*, impact_id, task_id) -> bool` | stores the ID of the task that calculates a `running` impact; writes nothing when the impact or its staged change is gone, or the impact is no longer `running` |

The cause edges of migration and validation records reuse the mapping of
`SchemaChangeMigrationCreateQuery`: from the operation of the step's schema change at the cause's
stored position.

### `SchemaChangeHistoryReader` (`core/schema_change/history_reader.py`)

- `list_schema_changes(*, branch, limit, offset, statuses=None, ids=None)` and
  `count_schema_changes(*, branch, statuses=None, ids=None)`: `ids` keeps the schema changes with
  one of the IDs given, of the branch only; with `statuses`, both must match; an empty list keeps
  none. With `ids`, `SchemaChangeListQuery` and `SchemaChangeCountQuery` start from the
  `SchemaChange(uuid)` index, with a hint.
- `list_impact_steps(*, impact_ids, limit, offset)` with a new `SchemaChangeImpactStepPageQuery`.
- `list_validations(*, step_ids, limit, offset, constraint_name=None)`: the page and count queries
  filter by constraint name when it is given.
- `list_impact_record_kinds(*, impact_ids) -> dict[str, tuple[str, ...]]` with a new
  `SchemaChangeImpactRecordKindsQuery`: the `schema_kind` values of the migration and validation
  records of each impact, in alphabetical order. The `data_changed` field reads it.

### Migrations (`core/migrations/`)

- `query/selection.py::MigrationSelectionQuery`: class variable `deleted_item: ClassVar[str | None] = None`;
  `count_changes(db) -> tuple[MigrationKindCount, ...]` returns, per kind and ordered by kind, the
  distinct selected nodes and, when `deleted_item` is set, the distinct deleted items. The module
  defines `MigrationKindCount`; `shared.py` imports it, and other modules import it from `shared.py`.
- `shared.py::SchemaMigration.count_changes(migration_input, branch) -> tuple[MigrationKindCount, ...]`
  (per kind, the highest node count of the queries that select it and the sum of their deleted
  counts; research R7 states its open point),
  `SchemaMigration.get_queries_to_run(migration_input)`, which returns the query classes that
  `execute` runs, and `SchemaMigration.build_queries(migration_input, branch)`, which builds them.
  In the six migrations that override `execute`, one method holds the choice of the queries and is
  called by both `execute` and `count_changes`:
  - `get_queries_to_run` in `AttributeKindUpdateMigration`, `AttributeSupportsGeneratedSchemaMigration`
    and `NodeAttributeAddMigration`;
  - `_build_attribute_add_migrations` in `NodeKindUpdateMigration` and `_build_attribute_migrations`
    in `NodeUniquenessConstraintsUpdateMigration`, whose `build_queries` adds the queries of those
    migrations;
  - `_build_query_params` and `_build_query` in `NodeRelationshipRemoveMigration`.
- `schema/tasks.py`: the construction of a migration from its schema path moves into two functions.
  `get_migration_node_schemas(schema_path, previous_schema, new_schema) -> MigrationNodeSchemas`
  returns the new node schema, the previous node schema and the derived schema pairs;
  `TaskSchemaPathMigrator.migrate` and `MigrationImpactCounter` call it.
  `build_schema_migration(migration_name, schema_path, new_node_schema, previous_node_schema, derived_schemas) -> SchemaMigration`
  builds the migration from them; `schema_path_migrate` and `MigrationImpactCounter` call it.

### API and GraphQL

- `api/schema.py`: `stage_schema`, which delegates to `SchemaChangeStager`; `staged` on the three GET
  endpoints; `force` on `load_schema`.
- `graphql/mutations/schema_change.py` (new): `SchemaChangeStagedImpactCalculate`,
  `SchemaChangeStagedApply`, `SchemaChangeStagedDiscard`, registered in `graphql/schema.py`.
- The four mutations of `graphql/mutations/schema.py`: the argument `force`.
- `graphql/mutations/branch.py::BranchMerge`: `refuse_branch_merge`, with no new argument.
- `graphql/mutations/proposed_change.py::ProposedChangeMerge`, and
  `InfrahubProposedChangeMutation.mutate_update` when the state changes to `merged`:
  `refuse_proposed_change_merge`, with no new argument.
- `core/branch/tasks.py::merge_branch`: `refuse_branch_merge` under the global merge lock. The flows
  `graphql/mutations/tasks.py::merge_branch_mutation` and
  `proposed_change/tasks.py::merge_proposed_change` get no new parameter.
- `graphql/middleware.py`: `SchemaChangeStagedDiscard` in `ALLOWED_MUTATIONS_ON_NEED_REBASE_BRANCH`
  and `ALLOWED_MUTATIONS_DURING_MERGE`.
- `graphql/types/schema_change.py`, `resolvers/schema_change.py`, `loaders/schema_change.py`: the
  impact type and its fields, `impact` and `expected_version` on the schema change, `kind_counts` on
  a migration, `constraint_name` on a step's `validations`.
- `git/integrator.py::import_schema_files`: passes `force=True` to the SDK's `schema.load`.

### CLI

- `cli/recover.py`: a subcommand `apply` of the `recover` group, next to `merge`:
  `infrahub recover apply [BRANCH] [--yes] [--force]`. It builds `StagedApplyRecoverer`, prints the
  recoverable applies of the preview, asks for confirmation unless `--yes`, recovers only those,
  prints each final report once (the refusals of the preview and the reports of the recovery), and
  exits with a non-zero status when a recovery fails or is refused. It runs no recovery when the
  preview holds no recoverable apply. The steps after the setup are
  `run_staged_apply_recovery(*, console, recoverer, branch, yes, force)`, which the component test
  calls.

### Events (`events/schema_change_action.py`)

```python
class SchemaChangeStagedEvent(InfrahubEvent):      # infrahub.schema_change.staged
    branch_name: str
    schema_change_id: str

class SchemaChangeDiscardedEvent(InfrahubEvent):   # infrahub.schema_change.discarded
    branch_name: str
    schema_change_id: str

class SchemaChangeAppliedEvent(InfrahubEvent):     # infrahub.schema_change.applied
    branch_name: str
    schema_change_id: str
    version: int
    schema_hash: str
```

Each returns `RefreshRegistryStagedSchema` from `get_messages`. The apply sends `SchemaUpdatedEvent`
as the child of `SchemaChangeAppliedEvent` (research R20). `graphql/types/event.py` maps the three
names to one type `SchemaChangeEvent`.
