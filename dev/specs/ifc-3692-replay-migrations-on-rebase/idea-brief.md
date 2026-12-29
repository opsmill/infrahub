# Idea Brief: Apply stored schema changes in order at rebase (IFC-3692, project F3)

**Status**: Ready for next step

**Date**: 2026-12-21

**Base branch**: `ifc-3714-3-api-and-proposed-changes`

## TL;DR

- **Problem:** when a user rebases a branch, Infrahub combines the branch's schema loads into one
  calculation. The calculation loses the states between the loads
  ([IFC-3081](https://opsmill.atlassian.net/browse/IFC-3081)), mishandles the schema changes that
  main made after the branch was created
  ([IFC-3121](https://opsmill.atlassian.net/browse/IFC-3121)), fails after a rename on main
  ([IFC-3697](https://opsmill.atlassian.net/browse/IFC-3697)), and records nothing in the schema
  change history. A rebase that fails partway leaves the branch with a moved `branched_from` and
  some migrations applied.
- **What is needed:** the rebase applies main's schema changes to the branch's nodes and the
  branch's own schema changes to main's new nodes, each schema change as one step with its own
  checks and migrations. The history of the branch shows the rebase and each step. A failed rebase
  leaves the branch as it was before the rebase.
- **Not decided:** nothing that blocks the specification. Four runs must be made during the
  specification (see "Runs the specification must make").

## Sources

- Jira: [IFC-3692](https://opsmill.atlassian.net/browse/IFC-3692), the task.
- Notion: [INFP-719 Make schema migrations visible](https://app.notion.com/p/opsmill/INFP-719-Make-schema-migrations-visible-402228b830258193b43ed097d965f633),
  project F3.
- Local specification of IFC-3623: `dev/specs/ifc-3623-replay-migrations-on-merge/` (`spec.md`,
  "Out of scope"; `research.md`, R5 and R28; `contracts/internal-interfaces.md`).
- Knowledge documents: `dev/knowledge/backend/schema-change-merge.md`,
  `dev/knowledge/backend/merge-schema-checks.md`, `dev/knowledge/backend/schema-changes.md`,
  `dev/knowledge/backend/branch-status.md`.
- Code read on the base branch: `backend/infrahub/core/branch/tasks.py` (`rebase_branch`),
  `backend/infrahub/core/query/branch.py` (`RebaseBranchQuery`),
  `backend/infrahub/core/rollback.py` (`GraphRollbacker`),
  `backend/infrahub/core/schema_change/replay/`,
  `backend/infrahub/core/schema_change/difference_builder.py`,
  `backend/infrahub/core/schema_change/rebase_updater.py`,
  `backend/infrahub/core/migrations/schema/node_scope.py`,
  `backend/infrahub/core/merge/schema_plan_builder.py`.
- Related issues: [IFC-3603](https://opsmill.atlassian.net/browse/IFC-3603),
  [IFC-3711](https://opsmill.atlassian.net/browse/IFC-3711),
  [IFC-3712](https://opsmill.atlassian.net/browse/IFC-3712),
  [IFC-3632](https://opsmill.atlassian.net/browse/IFC-3632),
  [IFC-3055](https://opsmill.atlassian.net/browse/IFC-3055),
  [IFC-3491](https://opsmill.atlassian.net/browse/IFC-3491).

The decisions below were made by the owner in the session of 2026-12-21. Nothing in this brief was
run, except where an existing test is named.

## Users and value

- **Users:** the schema owner who rebases a branch, and the reviewer who reads the schema change
  history of the branch.
- **Better for them:** the rebase gives the expected schema and data, the history shows what the
  rebase applied, and a failed rebase leaves the branch as it was.

## User journeys

### P1: Rebase a branch when both sides have schema changes

- Journey: the user rebases a branch, and the branch receives main's schema changes and keeps its
  own, with a record of each step.
- Given a branch with two schema loads, and two schema loads on main after the branch's
  `branched_from`, when the user rebases the branch, then the schema change history of the branch
  shows one rebase application with four applied steps and their migrations, and each node holds
  the values that the node table of FR-006 gives.

### P2: A rebase fails and the branch is restored

- Given the branch of P1, when a step fails in a migration, then the branch has the data, schema,
  `branched_from` and status that it had before the rebase, the application has the status
  `rolled_back`, and the user can write to the branch.
- Given a rebase that stopped without rolling back (for example because the worker was killed),
  when the user rebases the branch again, then the stopped rebase is rolled back first and the new
  rebase starts from the restored state.

### P3: Rebase after an upgrade

- Given a branch created before the upgrade, with schema loads on both sides before the upgrade,
  when the user rebases, then the rebase applies built schema changes for both sides, the core
  schema update's schema change and main's stored schema changes, then runs `migrate_branch`. A
  later merge applies only the branch's own schema changes to main.

## Functional requirements (draft)

- **FR-001, two directions.** A rebase MUST plan two directions, as the merge does
  (`SchemaReplayPlanner.plan`): main's schema changes applied to the branch's schema with the
  branch's names, and the branch's schema changes applied to main's schema with main's names. Each
  direction is in version order, and each schema change is one step at its own timestamp.
  - Why not one chain: a node created on the branch already holds the branch's final names, so a
    step of main planned against a schema from before the branch's renames would not find its
    fields.
  - This differs from `contracts/internal-interfaces.md` of IFC-3623, which says the rebase calls
    the planner for one direction.
  - Verify: P1.
- **FR-002, plan before any write.** The plan MUST be built in memory before any write, and the
  rebase refused on any refusal of the merge's rules (the deciders in
  `core/schema_change/replay/deciders/`). Verify: one test per refusal, each leaving the branch
  unchanged.
- **FR-003, conflicts.** A rebase MUST accept a schema conflict resolved in favour of either side,
  read from the proposed change of the branch as the merge reads it. A schema conflict with no
  selection refuses the rebase. Operations resolved in favour of main are removed from the
  branch's schema changes and listed in the rebase's application. Data conflicts keep today's
  rule: a rebase refuses any conflict not resolved in favour of the branch. Verify: rebase with a
  schema conflict resolved in favour of main, then merge; main keeps main's value.
- **FR-004, refusals before any write.** A rebase MUST be refused before any write in these cases,
  with an error that names the element, both names and the nodes where the merge's error does:
  - both sides renamed the same element, as the merge refuses it;
  - one side renamed an attribute or a relationship and the other side changed its value or peers
    (`RenamedFieldChangeDetector`);
  - one side renamed a kind and the other side changed that kind's nodes in a way that the merge
    refuses (`RenamedKindNodeChangeDetector`);
  - the branch renamed a kind and main added a reference to it (`KindReferenceDecider`).

  Verify: one test per case and direction.
- **FR-005, the branch's schema edges are kept.** The graph rebase MUST move the branch's schema
  edges with its data edges, as today. Each step of the branch's own schema changes writes the
  schema differences that its operations cause, at the step's timestamp, then runs its migrations
  at that timestamp. No schema change of the branch is removed and created again.
  - Differences exist only where the plan changed something: an operation resolved in favour of
    main, an operation that a rule left out, or a path such as `human_friendly_id` that names a
    field main renamed.
  - Verify: when main made no schema change since `branched_from`, the branch's stored schema is
    identical after the rebase, element IDs included.
- **FR-006, node sets.** Both node sets MUST be resolved before `branched_from` moves, because
  after the move every edge of the branch has `from` equal to the rebase time.

  | Node | Form before the rebase | Receives |
  | --- | --- | --- |
  | created on the branch | the branch's schema | main's steps |
  | on main at `branched_from`, changed on the branch | main's, with the branch's edges for the changed fields | main's steps, on the branch's edges |
  | created on main or the global branch after `branched_from` | main's schema | the branch's steps |
  | on main at `branched_from`, changed only on main | main's, plus what the branch's loads already migrated | nothing |
  | changed on neither side | the same | nothing |

  A relationship removal and a migration of branch-local or branch-agnostic data run on every
  node, as in the merge (`MigrationScopeSelector`). Verify: SC-004.
- **FR-007, records.** A rebase that has at least one step MUST record one application of type
  `REBASE` with its steps, migrations and validations. A branch keeps the application of every
  successful rebase. It keeps at most one unsuccessful rebase application, the latest, and the
  next rebase removes it when it starts, as `MergeSchemaGate.check` does for a merge. Verify: the
  history after two failed rebases and one successful rebase shows one application.
- **FR-008, rollback.** A failed rebase MUST roll back the writes of its steps on the branch and
  on the global branch, the `from` times that the graph rebase moved, `branched_from` and the
  status of the branch.
  - The rollback does not restore the edges that the branch closed before the rebase. A successful
    rebase removes that history as well.
  - Changes to the stored schema change records (moved names, removed operations, new versions)
    are written only after the last step succeeds.
  - `migrate_branch` runs after the application closes and keeps today's failure behaviour.
  - Verify: SC-003.
- **FR-009, write block.** The branch MUST have the status `NEED_REBASE` from the start of a
  rebase, before the plan is read, until the rebase succeeds, is refused or is rolled back.
  - A successful rebase sets `OPEN`. A refused or rolled-back rebase returns the branch to the
    status it had before, which can be `OPEN`, `NEED_REBASE` or `NEED_UPGRADE_REBASE`.
  - A second rebase and a deletion of the branch are refused while a rebase of the branch runs.
  - A rebase that stopped without rolling back leaves the branch `NEED_REBASE` with a `running`
    application. The next rebase rolls it back first.
  - Verify: a data write, a schema load, a rebase and a deletion during a paused rebase are each
    refused; a rebase after a killed rebase succeeds.
- **FR-010, upgrade.** For a branch whose `branched_from` is before the upgrade, the rebase MUST
  build the schema changes that are not stored, with `SchemaDifferenceOperationBuilder`: one or
  two for main's changes between `branched_from` and the upgrade, and one or two for the branch's
  own changes.
  - Step order: main's built schema changes, the core schema update's schema change (validated as
    the core schema update validates it), main's stored schema changes, the branch's built schema
    changes.
  - Main's built schema changes belong to the rebase application only. No read of the applied
    schema changes of a branch returns them, so the merge, a later rebase and the branch's list of
    schema changes never read them. They are deleted with the application.
  - The branch's built schema changes are applied schema changes of the branch with the source
    `upgrade`, built before the rebase so that they hold only what the branch changed.
  - When main's changes cannot be stated as one or two schema changes (an attribute takes the name
    another attribute had, two attributes exchange names, a kind takes the name another kind had),
    the rebase is refused before any write, and the error tells the user to make the branch's
    changes again on a new branch.
  - Verify: P3; after it, the merge plans steps only for the branch's own built schema changes.
- **FR-011.** Today's three-way calculation MUST be removed from the rebase. Verify: the tests of
  P1 to P3 pass with the calculation deleted from the rebase.
- **FR-012, branch deletion.** Deleting a branch MUST delete every record of its rebases: each
  rebase application, its steps, their migration and validation records, and the validation
  records attached to the application. Verify: SC-007.
- **FR-013, validated data.** Before any write, each of the branch's own steps MUST be validated
  against main's current data and the branch's data, on every node of the kind. The constraints
  that main's steps add MUST be validated on the nodes that the branch created or changed, against
  the final schema. Verify: SC-001.
- **FR-014, rename on main.** A rebase after main renamed a kind, an attribute or a relationship
  MUST succeed for a branch with no conflicting change. This replaces IFC-3697. Verify: the
  follow-up tests listed for IFC-3697 in `dev/specs/ifc-3623-replay-migrations-on-merge/tasks.md`
  ("Follow-up: the rebase after a rename").

## Key entities

- Schema change, schema change application, step, migration record, validation record: existing.
  The application type `REBASE` exists and no code writes it yet.
- Built schema change owned by a rebase application (FR-010): a new variant of an existing record.
- A property on the branch's edges that holds the `from` time from before the rebase, present only
  during a rebase that has steps: new.
- Branch status `NEED_REBASE`: existing, with a new use.

## Edge cases

- A rebase with no schema change on either side has no step. It creates no application and writes
  no temporary property, because its only write is the one transaction that moves the edges.
- A schema change of the branch left with no operations is removed from the branch's history.
- An attribute kind change on the branch and a value change on main for the same node: expected to
  be an ordinary data conflict, which today's rule refuses until it is resolved in favour of the
  branch. Not run yet.

## Success criteria

- SC-001: The steps to reproduce IFC-3121 give the result that ticket expects. In addition, one
  test for each of the three rebase limits in `dev/knowledge/backend/merge-schema-checks.md`
  ("Limits") passes, and each of them fails on today's rebase.
  - The ticket's own example already passes on today's rebase
    (`backend/tests/integration/schema_lifecycle/test_schema_validator_rebase.py`,
    `test_step_01_attr_regex_add_rebase_failure`), so it is not enough alone.
- SC-002: Every successful rebase that applied at least one schema change is listed in the
  branch's schema change history, with one step per schema change applied and the migrations of
  each step.
- SC-003: For a failure injected at each step position of a four-step rebase, the branch's data,
  schema, `branched_from` and status after the rollback equal those before the rebase. The edges
  that the branch closed before the rebase are excepted.
- SC-004: For each migration type and each node row of FR-006, a rebase test asserts whether the
  migration ran on the node and what the node holds afterwards.
- SC-005: For each scenario of the test set that rebases and then merges, the merge is accepted
  and main holds the expected values. This includes the schema conflict resolved in favour of
  main, where main keeps main's value.
- SC-006: Every refusal of a rebase leaves the branch unchanged and names what the user does next.
- SC-007: After the deletion of a branch that was rebased, no record of its rebases is left. This
  includes a branch with no schema change of its own.
- SC-008: A rebase with no schema change on either side takes no longer than today. Verify: such a
  rebase writes no temporary property and creates no application.

## Constitution alignment

- I, Schema-Driven Integrity: every refusal happens before any write, and each step is validated.
- II, Branch-Safe by Default: the rollback covers the branch and the global branch. Rebase then
  merge is tested (SC-005).
- IV, Test Discipline: schema migrations require integration tests with the full stack, in
  addition to component and functional tests.
- V, Query Performance: the selection of applications by `branch` needs its index. The pass that
  removes the temporary property is measured.
- VII, Simplicity: the rebase reuses `core/schema_change/replay/`, `GraphRollbacker` and the
  merge's two node scopes. Resuming a failed rebase was dropped in favour of the rollback.

## Governance gates crossed

- [x] Database change: an index on `SchemaChangeApplication.branch`, a temporary edge property,
  and a mark on the schema changes that an application owns. A new index is an "ask first" item in
  `backend/AGENTS.md`; the ticket names this one.
- [x] GraphQL schema: the description of the `REBASE` application type changes ("No application
  has this type yet"). Whether a new field is needed is not known.
- [ ] New dependency: none.
- [ ] CI/CD workflow change: none.
- [ ] Authentication or authorization change: none.

## Assumptions

- IFC-3692 ships in the same release as IFC-3623 (owner, 2026-12-21). IFC-3697 and IFC-3121 are
  closed when IFC-3692 merges.
- `NEED_REBASE` already refuses data writes and schema loads on a branch
  (`dev/knowledge/backend/branch-status.md`). `NEED_UPGRADE_REBASE` does not, so an upgrade rebase
  also sets `NEED_REBASE` while it runs.

## Out of scope

- Carrying a value to a renamed field (IFC-3603, IFC-3711).
- Keeping the other side's changes to nodes of a renamed kind (IFC-3712).
- Moving main's reference to a kind that the branch renamed.
- IFC-3055 as a separate task. It is no longer a dependency: FR-008 covers the rollback.
- Resuming a failed rebase from its applied steps.
- A new branch status, a recovery command, and the detection of a stopped rebase without a user's
  action.
- More than two built schema changes for one side of an upgrade rebase.
- A time limit for a rebase that has steps.
- Front end, SDK and CLI.

## Runs the specification must make

- The scenario "the branch renamed an attribute, main changed its value on a node that existed at
  `branched_from`", and the same with an attribute kind change, against today's rebase: does the
  diff report a data conflict?
- Main's migrations on a node that the branch changed and did not create, for each migration type:
  do they change only the branch's edges?
- Reading the branch's stored schema after `branched_from` moves, when one of its paths names a
  field that main renamed. Whether today's "Unable to find the field" error (IFC-3697) comes from
  this read is not known.
- The time of the pass that removes the temporary property, on a branch of known size.

## Hazards for the plan

- After the graph rebase, every edge of the branch has `from` equal to the rebase time. The
  rollback must restore the `from` times before it deletes any edge by timestamp.
- How a running rebase is told apart from a stopped one is not decided. The `branch-rebase`
  workflow has no concurrency limit today.
- How a step limits the schema differences it writes to the ones its own operations cause is not
  decided.

## Documents that disagree with this brief

Not updated yet:

- The description of IFC-3692: it states the resume of a failed rebase, "the graph rebase leaves
  out the schema vertices", and one chain of steps.
- The F3 section of the design document: the same three points, and it lists a complete rollback
  of a rebase as out of scope.
- IFC-3697 and IFC-3121: neither says that IFC-3692 delivers it.

## Open questions

None that block the specification.
