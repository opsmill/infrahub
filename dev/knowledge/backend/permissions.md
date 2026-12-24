# Permissions and Authorization

> Part of: `dev/knowledge/backend/` | Related: [Backend Architecture](architecture.md), [preferences.md](preferences.md), [Owners and Sources](ownership.md), [Mutations](mutations.md#change-check-call-sites)

How the Infrahub permission system works — data model, resolution logic, and enforcement.

## Overview

The permission system has three layers:

1. **Data layer** — Permission nodes stored in Neo4j, assigned through Account -> Group -> Role -> Permission chains
2. **Resolution layer** — `PermissionResolver` computes decisions from loaded permissions
3. **Enforcement layer** — GraphQL checker pipeline + ad-hoc `raise_for_permission()` calls in REST endpoints

## Permission Types

### Global Permissions

Gate workflow actions and operational scope. Defined in `GlobalPermissions` enum (`core/constants/__init__.py`):

| Permission | Purpose |
|---|---|
| `SUPER_ADMIN` | Bypasses all permission checks |
| `EDIT_DEFAULT_BRANCH` | Allows mutations on the default branch |
| `MERGE_BRANCH` | Allows merging branches directly (without proposed change) |
| `MERGE_PROPOSED_CHANGE` | Allows merging proposed changes |
| `REVIEW_PROPOSED_CHANGE` | Allows approving/rejecting proposed changes |
| `MANAGE_SCHEMA` | Allows schema modifications |
| `MANAGE_ACCOUNTS` | Allows mutations on Account, AccountGroup, AccountRole |
| `MANAGE_OWNERSHIP` | Reserved for Infrahub Enterprise. Infrahub Community refuses to save it, and a stored one gives no right (see [Change Check](#change-check)) |
| `MANAGE_PERMISSIONS` | Allows mutations on permission objects and reading role-permission relationships |
| `MANAGE_REPOSITORIES` | Allows mutations on Repository and ReadOnlyRepository |
| `MANAGE_GLOBAL_PREFERENCES` | Allows reading and writing the organisation-wide preference defaults; enforced imperatively via `raise_for_permission()` in the preference query/mutation resolvers, not through the kind-based checker pipeline |
| `OVERRIDE_CONTEXT` | Allows overriding the execution context |
| `READ_TELEMETRY` | Allows reading telemetry data |
| `UPDATE_OBJECT_HFID_DISPLAY_LABEL` | Allows ad-hoc updates to HFIDs and display labels |

Global permission resolution: deny preempts allow. If any loaded permission for an action has decision=DENY, the permission is denied regardless of other ALLOW entries.

Any re-implementation of this check outside the backend — a frontend gate hiding UI behind a permission, for example — must mirror these exact semantics (DENY preemption, super admin bypass), not a naive "some grant allows it" test. A user holding both an ALLOW and a DENY grant would otherwise see UI the backend rejects.

### Object Permissions

Gate CRUD operations on specific kinds. Defined by five fields:

- **namespace** — Schema namespace (e.g., `Infra`, `Core`, `*` for wildcard)
- **name** — Schema name (e.g., `Device`, `*` for wildcard)
- **action** — `view`, `create`, `update`, `delete`, `hand_over` (change the owners of a node), or `any` (wildcard). `any` does not match `hand_over` (`PermissionResolver.actions_outside_wildcard`)
- **decision** — Bitflag: `DENY` (1), `ALLOW_DEFAULT` (2), `ALLOW_OTHER` (4), `ALLOW_ALL` (6)
- **applies_to** — `all_objects` (default), `owned_objects`, or `objects_without_owners` (see [Applies To](#applies-to))

The decision values are branch-relative:
- `ALLOW_DEFAULT` — Permission applies on the default branch only
- `ALLOW_OTHER` — Permission applies on non-default branches only
- `ALLOW_ALL` — Permission applies on all branches (`ALLOW_DEFAULT | ALLOW_OTHER`)

Because the answer is branch-relative, one `has_permission` call keyed on a single branch cannot
stand in for a list of branches: a caller holding only `ALLOW_OTHER` passes a check keyed on a
non-default branch yet must not see the default branch. Code filtering branches by visibility checks
the default-branch scope and the non-default scope separately.

## Data Model

```
Account --[group_member]--> AccountGroup --[role__accountgroups]--> AccountRole --[role__permissions]--> Permission
```

With the setting `security.account_group_tree` on, the chain also goes from an account group to the account groups above it (see [Account Group Tree](#account-group-tree)).

- `CoreGlobalPermission` — Node with `action` (dropdown) and `decision` (number) attributes
- `CoreObjectPermission` — Node with `namespace`, `name`, `action`, `decision`, `applies_to` attributes
- `CoreAccountRole` — Has a `permissions` relationship to `CoreBasePermission` (parent of both permission types)
- `CoreAccountGroup` — Has a `roles` relationship to `CoreAccountRole`

## Key Classes

The permission stack has three components, each with one responsibility:

```
PermissionLoader  →  PermissionResolver  →  PermissionManager
   (I/O)              (decisions)            (enforcement)
```

A factory wires them together: `PermissionManager.load_for_account(db, branch, default_branch_name, account_session, change_check)`.

Global permissions, and the account-group members and roles that grant them, are read from the default branch, whatever branch the request targets. Reading them from the request branch, or with `branch_agnostic=True` (which returns the latest change on any branch), lets an account add itself to a super-admin group on a branch and then edit the default branch. The `members` and `roles` relationships are branch-aware, so pass the default branch instead of the agnostic flag.

### PermissionLoader (`permissions/loader.py`)

Loads permissions for an account session by orchestrating registered backends. Owns the `registry.permission_backends` dependency.

Key methods:
- `load(db, branch) -> AssignedPermissions` — Iterates registered backends and accumulates their permissions

### PermissionResolver (`permissions/resolver.py`)

Stateless decision engine. Takes loaded permissions and a default branch name as input, computes decisions. No I/O, no exceptions, no side effects. This is the **single source of truth** for all permission decisions.

Key methods:
- `resolve_global_permission(action: str) -> bool` — Checks if a global permission is granted
- `report_object_permission(namespace, name, action) -> PermissionDecisionFlag` — Returns the combined decision flag for a kind/action
- `has_permission(permission) -> bool` — Unified check with super admin bypass
- `get_branch_decision(branch, node_schema, action) -> BranchRelativePermissionDecision` — Computes the full branch-relative decision for a kind/action, used by both the checker pipeline and permission reports
- `build_global_report() -> dict[GlobalPermissions, bool]` — Precomputes (and caches) all global permission checks for batch operations

### PermissionManager (`permissions/manager.py`)

Per-request facade. Holds the resolver and provides enforcement methods that raise `PermissionDeniedError` on denial. All resolution methods delegate to the injected resolver.

It also holds who the user is, for a change check that compares the user with the owners of a node: `account_id`, and the groups that give their roles to the account. `get_group_ids(db)` reads these groups from the default branch at its first call (`fetch_group_ids` in `core/account.py`), so a request that does not ask for them runs no query for them. A session that is not authenticated has no group.

Key methods:
- `load_for_account(db, branch, default_branch_name, account_session, change_check)` (classmethod) — Factory that wires loader → resolver → manager. The manager keeps `branch`, the branch of the request, for the change check. The resolver gets only the permissions that `change_check.counted_permissions()` returns, and `loaded_permissions` gets all the permissions that the loader read, so a change check can read a permission that does not count. `counted_permissions()` gets its own lists, and a `GlobalPermission` or an `ObjectPermission` cannot change (`frozen=True`), so a change check cannot change `loaded_permissions`: a wider deny is a new permission. `change_check` is required: the application passes `get_change_check()` (see [Replace the change check](#replace-the-change-check))
- `get_group_ids(db)` — Returns the IDs of the groups of the account, with the groups above them when the group tree setting is on
- `raise_for_permission(permission, message, change_check_gets_every_write=False)` — Raises if permission is denied
- `raise_for_permissions(permissions, message, change_check_gets_every_write=False)` — Raises if any permission is denied
- With `change_check_gets_every_write=True`, the caller then gives the change check every change that its input asks for, and `change_check.decision_before_check()` gives the decision for each object permission with the action `create`, `update` or `delete`. The other actions (`view`, `any`, `hand_over`) and the global permissions get the decision of `has_permission`. These callers pass `True`:
  - `RelationshipAdd` and `RelationshipRemove`
  - `InfrahubUpdateComputedAttribute`
  - the range writes of a number pool
  - the `ObjectPermission` checker, when every mutation of a kind in the query gives the change check every change that its input asks for (see [Mutations](mutations.md#change-check-call-sites))

### PermissionBackend (`permissions/backend.py`)

Abstract base class for permission loading. The only implementation is `LocalPermissionBackend` which loads from Neo4j. Multiple backends can be chained — each contributes permissions additively. Configured via `config.SETTINGS.main.permission_backends`.

## Specificity Algorithm

When multiple object permissions match a request, the most specific one wins. Specificity is scored 0-4:

- +1 if namespace is not `*`
- +1 if name is not `*`
- +1 if action is not `any`
- +1 if decision is `DENY` (deny bonus — DENY always wins at equal granularity)

At equal specificity, non-DENY permissions are OR'd together.

## Decision Priority Chain

`PermissionResolver.get_branch_decision()` encodes the full priority chain:

1. **Merged/need-rebase branches** — Deny ALL mutations, even for super admins
2. **Super admin** — Allow everything else
3. **Kind-specific global permissions** — For mutations on protected kinds (accounts, permissions, repositories), require the corresponding `MANAGE_*` permission
4. **Object permissions** — Apply specificity algorithm, convert to branch-relative decision

This chain is used by both the GraphQL permission report (UI display) and the checker pipeline (enforcement), ensuring they always agree.

## GraphQL Checker Pipeline

Registered in `graphql/api/dependencies.py`. Checkers run in order:

```
Anonymous -> SuperAdmin -> DefaultBranch -> MergeBranch -> AccountManager -> RepositoryManager -> PermissionManager -> ObjectPermission
```

Each checker returns `TERMINATE` (stop chain, authorized) or `NEXT_CHECKER` (continue). If no checker terminates, the request is denied.

**Checker categories** (by convention):

| Category | Behavior | Examples |
|---|---|---|
| Gate | May short-circuit (TERMINATE) or pass (NEXT_CHECKER). Never raises. | SuperAdmin |
| Pre-filter | Rejects unauthenticated requests with `AuthorizationError`. Runs first in the pipeline. | Anonymous |
| Enforcement | Raises `PermissionDeniedError` if violated, returns NEXT_CHECKER. | DefaultBranch, MergeBranch, AccountManager, RepositoryManager, PermissionManager |
| Terminal | Always returns TERMINATE. Must be last. | ObjectPermission |

The `ObjectPermission` checker passes `change_check_gets_every_write=True` to `raise_for_permissions` only when every mutation of a kind in the query gives the change check every change that its input asks for, so the change check supplies the decision for the kind (see [Mutations](mutations.md#change-check-call-sites)). The other checkers keep the default `False`.

## Enforcing permission inside a hand-written root field

The checker pipeline above authorizes what it can see in the analyzed query: node kinds, mutations, and the operations the schema generated from them. A hand-written root field - a `graphene.Field` with its own resolver, not generated from a node schema - carries no kind the pipeline can map to an `ObjectPermission`. The pipeline therefore lets it through, and the field is unprotected unless its resolver checks for itself.

The check belongs in a small guard component the resolver holds, not inline in the resolver body, and it runs as a **pair** around the lookup:

1. **Pre-lookup**: before resolving the requested id, require the grant on *at least one* of the kinds the field can return. This runs first so a caller with no grant at all is denied identically whether the id exists or not - a denial that ran after the lookup would leak existence through the difference between "not found" and "not permitted".
2. **Post-lookup**: once the concrete kind is known, require the grant on *that* kind. The pre-lookup check is deliberately the weaker one; it exists to close the timing gap, not to be the real authorization.

Two further points:

- **Decide which branches the grant must cover, and say so.** A read that returns rows for the default branch *and* other branches needs a decision spanning both: one `ALLOW_ALL`, or `ALLOW_DEFAULT` and `ALLOW_OTHER` granted at the same specificity. `ALLOW_ALL` is the union of the two flags, so requiring `ALLOW_ALL` accepts either shape - but only while both separate grants carry the same specificity, since a more specific grant replaces a less specific one rather than combining with it.
- **Keep `change_check_gets_every_write=False` unless the field gives the change check every change that its input asks for.** A field that reads, or that writes without the change check, needs the decision of the permissions of the request: a wider decision would let a write through with no check for each node.
- **A context with no `PermissionManager` is a denial, not a bypass.** `GraphqlContext.active_permissions` raises `InitializationError` when no manager was loaded. Catch that one exception at that one site, log it, and re-raise as `PermissionDeniedError`. Letting the `InitializationError` escape turns a missing-permissions bug into a 500, and swallowing it turns it into an open door.

`graphql/queries/repository_branch_status/permissions.py` is the worked example.

## Change Check

The checker pipeline decides on the kind. The change check decides on the nodes, attributes and relationships that
one mutation changes, after the pipeline allowed the mutation. The code is in `permissions/change_check/`.

`ChangeCheck` (`interface.py`) has five methods:

| Method | Called by | Purpose |
|---|---|---|
| `check(db, branch, permissions, change_set)` | The mutations, in their transaction (see [Mutations](mutations.md#change-check-call-sites)) | Returns one `Refusal` for each item that the account cannot change, and an empty list for an allowed change |
| `report(db, branch, permissions, nodes, fields)` | `node_metadata { permissions }`, with one call for each page and each set of asked fields (`NodePermissionsLoader` in `graphql/resolvers/ownership.py`) | Returns one `ItemPermissions` for each node: `update`, `delete`, `hand_over`, and the `update` decision for each attribute and relationship |
| `validate_permission(permission)` | `CoreObjectPermission.save` and `CoreGlobalPermission.save` (`core/node/permissions.py`) | Raises `EnterpriseRequiredError` for a permission with a value that the edition does not support |
| `counted_permissions(permissions)` | `PermissionManager.load_for_account` | Returns the loaded permissions that count in the edition |
| `decision_before_check(branch, permissions, namespace, name, action)` | `PermissionManager.raise_for_permission` and `raise_for_permissions`, with `change_check_gets_every_write=True` | Returns the decision for a kind and the action `create`, `update` or `delete`, which a mutation needs before it writes and calls `check`. The caller gives `check` every change that its input asks for, so the decision can be wider than the decision of the resolver. `check` does not get the values and the nodes that the write derives (see `ChangeSet` below) |

- `permissions` is the `PermissionManager` of the request. It already holds the account session, the loaded
  permissions, `account_id` and `get_group_ids(db)`.
- A request without an account session has no `PermissionManager`. Its mutations call no change check, and its
  `node_metadata { permissions }` is null.
- An implementation must not change data. `check` runs in the transaction of the mutation, so it reads the state
  after a create, an update or a relationship change, and the state before a delete.
- `report` and `check` must apply the same decisions, so that the report matches the result of the mutation.
- `report` gets in `fields` only the attributes and relationships that the query asks for under `permissions`
  (`_asked_permission_fields` in `graphql/resolvers/ownership.py`):
  - an empty list when the query does not select `fields`
  - the names of `fields(fields: [...])`, with the names of all aliases together
  - None, for every field, when one selection of `fields` has no argument or has null
- Selections that ask for different fields in one request get one report each. The loader keeps from the report only
  the names that the kind of the node has, in the order of its schema, so an implementation can get an unknown name.
- `ChangeSet` (`models.py`) holds only what the user sent and what the write changed: `items`, `links`,
  `owner_changes`, `moves`, `created_node_ids` and `cascade_node_ids`. `ChangeSetCollector` (`collector.py`) builds
  it from the changelog of the node and the names of the input. So the values that a write derives (profile values,
  the computed attributes that a save of the node computes) and the nodes that it creates on its own (template
  components) are not in the set. The `InfrahubUpdateComputedAttribute` mutation is the exception: the caller sends
  the value of the computed attribute, so the set holds an update of that attribute.
- An `OwnerChange` comes for each holder that the user sends owners to and whose stored state the write changes,
  also when the owner IDs stay the same, for example when the user sets the owners that a copy from an object
  template gave. The collector reads these holders from the changelog of the node, which has an entry for each
  list that the write changes (see [Writes](ownership.md#writes)).
- `check` reads the owners after the write, so each `OwnerChange` holds in `previous_ownership` the owners that
  applied to the item before the write, as a `ResolvedOwnership`: the state that the item stored, and the owner IDs
  that applied with their origin.
  - The update mutation reads them before it writes, with one `OwnershipResolver.resolve_holders` call for the
    holders that the user sends owners to. The read runs only when the change check sets
    `needs_previous_ownership`, which the Community check does not. A request without permissions, or without owners
    in its input, reads nothing more either.
  - On a profile or an object template, a list that it gives holds what the profile or the template stored.
  - It is None for an item of a node that the mutation creates, and for a change check that does not set
    `needs_previous_ownership`.
  - No lock on the node covers this read: the locks of an update cover its unique values, its pools and its
    relationships with a count constraint. So two concurrent updates of the owners of one node can both give the
    owners from before the first one.
  - A mutation that also moves the node or changes its profiles is not covered: the value still comes from the
    parent and the profiles that the node had before the mutation.
- When `check` returns refusals, the mutation raises `ChangeRefusedError` (`exceptions.py`), and its transaction
  rolls back. `format_graphql_errors` (`graphql/error_formatter.py`) gives one `PERMISSION_DENIED` error for each
  refusal, with the refused item under `extensions.refusal`.

### Replace the change check

Get the change check only from `get_change_check()` in `workers/dependencies.py`, or from a value that came from it.
`get_change_check()` resolves `build_change_check` through `fast_depends` at each call, so an override of
`build_change_check` reaches every caller. A direct call of the builder or of the Community class skips the
override.

```python
# ✅ the override applies
refusals = await get_change_check().check(db=db, branch=branch, permissions=permissions, change_set=change_set)

# ❌ always the Community check
refusals = await ChangeCheckCommunity().check(db=db, branch=branch, permissions=permissions, change_set=change_set)
```

- `build_change_check` builds one `ChangeCheckCommunity` for the process, and keeps it in `_singletons`.
- An edition replaces it with `dependency_provider.override(build_change_check, <its builder>)`, as Infrahub
  Enterprise does for `build_ldap_auth_service` in its `set_enterprise_dependencies()`.
- The GraphQL context (`graphql/initialization.py`) and the REST dependency `get_permission_manager`
  (`api/dependencies.py`) pass `get_change_check()` to `PermissionManager.load_for_account`.
- A test replaces the check with `override_dependency(build_change_check, ...)`
  (`backend/tests/helpers/dependency_override.py`). `RecordingChangeCheck`
  (`backend/tests/component/permissions/change_check/conftest.py`) records the calls and refuses chosen items. It
  sets `needs_previous_ownership`, so its calls get `previous_ownership`.
- A test that asserts the rules of the Community check uses the `community_change_check` fixture
  (`backend/tests/conftest.py`), so that it also passes in a process that replaces the check.

### Community Implementation

`ChangeCheckCommunity` (`community.py`):

- `check` returns no refusal and reads nothing from the database. Owners restrict no change.
- `report` returns the decision for the kind of each node: `update` and `delete` from
  `PermissionResolver.get_branch_decision`, and the `update` decision for `hand_over` and for each attribute and
  relationship.
- `validate_permission` raises `EnterpriseRequiredError` with the feature `ownership_permissions` for `applies_to`
  other than `all_objects`, for the action `hand_over`, and for the global permission `manage_ownership`.
- `decision_before_check` returns `PermissionManager.report_object_permission`, so `raise_for_permission` and
  `raise_for_permissions` give the same result with `change_check_gets_every_write` set to `True` or `False`.
- `counted_permissions` drops each of these permissions that allows, so a permission that another edition saved
  gives no right. It keeps each one that denies. `PermissionResolver` does not read `applies_to`, so a kept deny
  denies for every node of its kind and action. A dropped deny would give the account more rights than the edition
  that saved it.

### Applies To

`applies_to` (`PermissionAppliesTo` in `core/constants/__init__.py`) limits an object permission to the nodes that
the user owns (`owned_objects`), or to the nodes without owners (`objects_without_owners`). The default is
`all_objects`.

- The human-friendly ID and the uniqueness constraint of `CoreObjectPermission` include `applies_to`. A lookup of an
  object permission by human-friendly ID gives five values, as `create_anonymous_role` (`core/initialization.py`)
  does.
- The display label adds `:<value>` only when the value is not `all_objects`, with the template filter
  `permission_applies_to_suffix` (`computed_attribute/jinja2.py`).
- `AccountObjectPermissionQuery` and `AccountRoleObjectPermissionQuery` read `applies_to`, and give `all_objects`
  for a permission without a value. `CoreObjectPermission.save` also uses `all_objects` on a branch whose schema
  has no `applies_to` yet.
- `PermissionResolver` does not read `applies_to`. Infrahub Community counts only the `all_objects` permissions and
  the denies with another value, so the decision for the kind never gives more than these permissions do. An
  edition that supports the other values applies them in its change check, and in `decision_before_check` for a
  caller that passes `change_check_gets_every_write=True`.
- The graph migration `m088` (`m088_object_permission_applies_to.py`) gives `all_objects` to each object permission
  without a value, and stores its human-friendly ID again. It runs on the default branch at the upgrade, and on
  each other branch in the branch migration (`migrate_branch`).

### Account Group Tree

The setting `security.account_group_tree` (`INFRAHUB_SECURITY_ACCOUNT_GROUP_TREE`, default `false`) makes a member
of an account group count as a member of every account group above it.

- `_account_groups_query` (`core/account.py`) builds the group part of `AccountGroupQuery`,
  `AccountGlobalPermissionQuery` and `AccountObjectPermissionQuery`. With `group_tree` set, it adds the walk from
  each group of the account up to the groups above it. So the roles of the parent groups and
  `PermissionManager.get_group_ids` follow the same rule.
- `fetch_permissions` and `PermissionManager.get_group_ids` read the setting and pass it as `group_tree`.
- The object permissions read the tree on the branch of the request. The global permissions and
  `PermissionManager.get_group_ids` read it on the default branch. So a change of the tree on another branch
  changes the object roles on that branch, and gives no owner rights there.
- The walk follows the `hierarchy` edges from a group to its parent only. A member of a parent group gets nothing
  from its subgroups.
- The walk stops after `database.max_depth_search_hierarchy` levels.
- A later `deleted` edge between the same two vertices closes a step of the walk, so a parent that a branch removes
  does not count on that branch.
- `infrahub db account-group-tree-report` (`cli/db_commands/account_group_tree_report.py`) lists each role that an
  account gets from a group above its own groups, and not from its own groups. It reads the default branch, and
  calls `fetch_group_ids` once with `group_tree` and once without it, so the result is the same with the setting on
  or off.

## REST API Enforcement

REST endpoints have no pipeline. Each must manually call `raise_for_permission()`. Some endpoints (schema load, file object download, telemetry) do this correctly. Others only check authentication without authorization.

## Permission Loading (Neo4j Queries)

Five query classes in `core/account.py`:
- `AccountGroupQuery` — Account -> Group, for the IDs of the groups of each account (`fetch_group_ids`)
- `AccountGlobalPermissionQuery` — Account -> Group -> Role -> GlobalPermission (4 hops)
- `AccountObjectPermissionQuery` — Account -> Group -> Role -> ObjectPermission (4 hops + 5 attribute subqueries)
- `AccountRoleGlobalPermissionQuery` — Role -> GlobalPermission (for anonymous access)
- `AccountRoleObjectPermissionQuery` — Role -> ObjectPermission (for anonymous access)

The two object permission queries also read `applies_to`. With `group_tree` set, the three account queries also
walk from each group to the groups above it.

Permissions are loaded per-request with no caching.

## Helper Functions

- `get_global_permission_for_kind(schema)` — Maps a schema kind to its required global permission (e.g., `AccountGroup` -> `MANAGE_ACCOUNTS`). Returns `None` for unprotected kinds. Located in `permissions/types.py`. When adding a new Core kind, remember the default General Access role carries a wildcard `*/*` ObjectPermission: the new kind is writable by every standard user unless it is mapped here or scoped in its mutation overrides.
- `define_object_permission_from_branch(schema, action, branch_name)` — Creates an `ObjectPermission` with the correct branch-relative decision for the given branch. Located in `permissions/types.py`.
- `define_global_permission_from_branch(permission, branch_name)` — Creates a `GlobalPermission` with the correct branch-relative decision. Located in `permissions/globals.py`.
