# Data model: selective user checks

**Spec**: [spec.md](./spec.md) | **Research**: [research.md](./research.md)

All schema changes are in `backend/infrahub/core/schema/definitions/core/`. None needs a graph
migration (research R17). The upgrade writes them on the default branch; a branch gets them when it
is rebased (R19). Generated files (`core/schema/generated/`, `core/protocols.py`,
`schema/schema.graphql`, frontend GraphQL types) are regenerated, never edited.

## Schema nodes

### `CoreCheckInstance` (new, `check.py`)

The stored last result of one check definition for one member, or for a global check, on one branch.

| Property | Value |
|---|---|
| Kind constant | `InfrahubKind.CHECKINSTANCE = "CoreCheckInstance"` |
| Branch support | `LOCAL` (research R1) |
| Inherits from | `CoreTaskTarget`, like `CoreGeneratorInstance`, so its runs show in a Tasks tab |
| `include_in_menu` | `False` |
| Display label | `name__value` |
| `generate_profile` | `False` |

Attributes:

| Name | Kind | Optional | Content |
|---|---|---|---|
| `name` | Text | no | `"<definition name>: <member display label>"`, or the definition name for a global check |
| `conclusion` | Text, enum `ValidatorConclusion` | no, default `unknown` | conclusion of the last run |
| `severity` | Text, enum `Severity` | no, default `info` | severity of the last run |
| `message` | TextArea | yes | message of the last run |
| `last_run_at` | DateTime | yes | time the last run finished |

Relationships:

| Name | Peer | Cardinality | Optional | Identifier |
|---|---|---|---|---|
| `definition` | `CoreCheckDefinition` | one | no | `check_instance__check_definition` |
| `object` | `CoreNode` | one | yes, empty for a global check | `check_instance__node` |

The relationship is named `object`, as on `CoreArtifact` and `CoreGeneratorInstance`, so
`core/regeneration/members.py::map_subscriber_ids_by_member` reads it without change.
`FieldLevelImpactResolver` finds check instances by `subscriber_kind`.

Rules:

- At most one check instance per definition, member and branch. A run loads the existing instances
  and creates the missing ones in one batch under the lock
  `check-instance.<branch>:<definition id>` (research R8). A rebase can still leave two instances for
  one member, when the branch and the default branch each created one; the check instance store then
  always keeps the same one (the most recently updated, with the lowest ID breaking a tie) and deletes
  the others in a run over every member.
- Created or updated by every check run: proposed change runs on the source branch, UI and API runs on
  the branch the user views, default-branch runs after a merge or an import.
- Deleted only by a run over every member through `request-check-definition-run`, for members no
  longer in the target group (FR-014), and by the cascade when its definition is deleted. A run over
  every member also deletes instances that no longer match the definition: instances with an
  `object` peer when the definition has no target group, and the instance without one when it has a
  target group (research R9).
- Subscriber of the `CoreGraphQLQueryGroup` of its query on the same branch (FR-012). A check instance
  with no subscription counts as missing in the member selection (research R10).

### `CoreCheckDefinition` (changed, `check.py`)

New attributes, all optional, with the same definitions as on `CoreGeneratorDefinition`:

| Name | Kind | Content |
|---|---|---|
| `fingerprint` | Text | content hash of the definition's inputs, recomputed on each import (research R7) |
| `dependencies` | List | canonical repository paths that the check depends on: the Python file and the files under `watch` |
| `dependencies_complete` | Boolean | `True` when the dependency list can be trusted |

New relationship:

| Name | Peer | Cardinality | Optional | Identifier | Delete behavior |
|---|---|---|---|---|---|
| `instances` | `CoreCheckInstance` | many | yes | `check_instance__check_definition` | `CASCADE` |

`fingerprint` joins `core/diff/conflicts_enricher.py::_IMPORT_COMPUTED_ATTRIBUTES`, the list of
import-computed attributes that never produce a merge conflict, as it is for the other definition
kinds (research R1).

### `CoreStandardCheck` (changed, `propose_change_validator.py`)

| Name | Kind | Optional | Content |
|---|---|---|---|
| `check_instance_id` | Text | yes | ID of the check instance this result belongs to (research R11) |

Empty on results written before the upgrade, and on results of a branch that is not rebased (R19).
The next run that finds such a result by display label sets it (D7).

### `CoreUserValidator` (unchanged)

One per check definition in a proposed change. Created only when at least one member of the
definition runs in a full run, deleted when no result remains (FR-006, D6).

## Internal models

### Pipeline and run requests (Pydantic, Prefect flow parameters)

| Model | Module | Fields |
|---|---|---|
| `RequestProposedChangeRepositoryChecks` (changed) | `proposed_change/models.py` | adds `run_internal_checks: bool`, `run_user_checks: bool` (research R13) |
| `RequestProposedChangeUserChecks` (new) | `proposed_change/models.py` | the fields of `BaseProposedChangeWithDiffMessage` |
| `RequestUserCheckDefinitionCheck` (new) | `proposed_change/models.py` | `check_definition: CheckDefinitionModel \| QuerylessCheckDefinition`, `selection_reasons: list[RegenerationTrigger]`, plus the proposed change fields |
| `RequestUserCheckValidatorDeletion` (new) | `proposed_change/models.py` | `check_definition_id: str`, `validator_id: str`, `proposed_change: str`; sent to the same flow for a definition that is not selected or was deleted on the branch (research R14) |
| `RequestCheckDefinitionRun` (new) | `checks/models.py` | `branch: str`, `check_definition_id: str`, `repository_id: str`, `target_members: list[str]`, `source: CheckDefinitionRunSource`; property `evaluates_every_member` (true when `target_members` is empty) |
| `UserCheckData` (changed) | `git/models.py` | drops `validator_id`, `validator_execution_id`, `check_execution_id`, `proposed_change` and `branch_diff`; adds `validation: UserCheckValidation \| None` (set only in a proposed change), `check_instance_id: str \| None` and `run_reason: MemberRunReason` (research R8) |
| `UserCheckValidation` (new) | `git/models.py` | `proposed_change_id: str`, `validator_id: str` |

`CheckDefinitionRunSource` (`checks/models.py`, because the module layout rule keeps classes out of
`constants.py`): `IMPORT`, `MERGE`, `USER`. It appears in the task log only.

`RequestUserCheckDefinitionCheck` and `RequestUserCheckValidatorDeletion`, and `CheckDefinitionModel`
and `QuerylessCheckDefinition`, each carry a `Literal` discriminator field, because Prefect decodes
their unions from JSON and the fields of one are a subset of the other's.

### `CheckDefinitionModel` (new, `checks/models.py`)

Implements the `RegenerationDefinition` protocol (`core/regeneration/models.py`), like
`ProposedChangeArtifactDefinition` and `ProposedChangeGeneratorDefinition`:

`definition_id`, `definition_name`, `query_id`, `query_name`, `query_payload` (all three required),
`repository_id`, `group_id` (optional, empty for a global check), `file_path`, `class_name`,
`parameters`, `timeout`, `fingerprint`, `dependencies`, `dependencies_complete`,
`source_noun = "check"`, `instance_noun = "check instances"`.

### `QuerylessCheckDefinition` (new, `checks/models.py`)

A check definition created through the API or the UI without a query (research R9). Fields:
`definition_id`, `definition_name`, `repository_id`, `group_id` (optional). It does not implement
`RegenerationDefinition`. Only the proposed change flows use it: there it skips the shared selection
and is always selected with the definition reason `RegenerationReason.NO_QUERY`. It runs every member
with the member reason `EVERY_MEMBER` and the detail "the check definition has no query"; a member
without a check instance or without a subscription gets `NO_CHECK_INSTANCE` or `NO_SUBSCRIPTION`.
After a merge and after an import, such a definition runs nothing and the task log records one line
for it.

### Selection results (frozen dataclasses, `core/regeneration/`)

| Type | Fields |
|---|---|
| `DefinitionSelection` | `flags: DefinitionSelect`, `reasons: list[RegenerationTrigger]`; properties `selected` and `every_member` (true when the query, the definition or a file it depends on changed) |
| `MemberDecision` | `member_id: str`, `runs: bool`, `reason: MemberRunReason`, `detail: str` |
| `MemberSelection` | `decisions: list[MemberDecision]`, `widening: Widening \| None`, `impacted_subscriber_ids: frozenset[str]` (every subscriber the change reached, including subscribers of other definitions); methods `selected_ids()`, `counts_by_reason()` |
| `MemberRunReason` (enum) | `NO_CHECK_INSTANCE`, `NO_SUBSCRIPTION`, `IMPACTED`, `EVERY_MEMBER`, `NOT_IMPACTED`, `BRANCH_NOT_REBASED`, `REQUESTED` |

`REQUESTED` marks a member that runs because a caller named it in `target_members`. A member that the
branch added to the target group gets `IMPACTED` in every run of the proposed change.

`RegenerationReason` (`core/regeneration/models.py`) gains `DEFINITION_MISSING_FINGERPRINT`,
`MEMBERS_WITHOUT_CHECK_INSTANCE`, `MEMBERS_WITHOUT_SUBSCRIPTION`, `MEMBERS_ADDED_TO_TARGET_GROUP`,
`NO_QUERY` and `BRANCH_NOT_REBASED`, because `RegenerationTrigger.code` must carry the
definition-level reasons.

### Post-merge models (`core/merge/selective_regen/models.py`)

| Model | Change |
|---|---|
| `LoadedDefinition` | `group_id: str \| None` |
| `DefinitionModel`, `RegenerationRequest` | add `CheckDefinitionModel`, `RequestCheckDefinitionRun` |

### Held regeneration (`git/writeback/models.py`)

| Model | Change |
|---|---|
| `HeldRegeneration` | adds `check_definitions: tuple[HeldItem, ...] = ()`; `format: Literal[1, 2] = 2`; a before-validator reads format 1 as format 2 (research R6) |
| `ReleaseLease` | adds `check_definitions: tuple[HeldItem, ...] = ()` |

## State of a result in a proposed change

```text
member selected in a full run ──> result created or updated (check_instance_id set)
member not selected, or no longer a member, in a full run ──> result deleted
result from before the upgrade matching no member that runs ──> result deleted
member added to the target group by the branch ──> selected in every run
no result left for the definition ──> validator deleted
definition not selected in a full run ──> validator and results deleted
```

A UI or API run on the source branch updates only the check instances (FR-022).

## State of a check instance on a branch

```text
no instance ──(any run of that member)──> instance with the last result
instance ──(any run of that member)──> updated conclusion, severity, message, last_run_at
instance ──(run over every member, member left the target group)──> deleted
instance ──(run over every member, instance no longer matches a targeted or global definition)──> deleted
instance ──(run over every member, a second instance for the same member after a rebase)──> deleted, the kept one stays
instance ──(check definition deleted)──> deleted by cascade
```
