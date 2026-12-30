# QA Checklist: Owners and sources (INFP-753, Advanced RBAC phase 1)

**Generated**: 2026-12-18
**Feature**: dev/specs/infp-753-rbac-owners-option-e
**Source**: speckit.opsmill.qa (adapted: feature directory given, not resolved from the branch)

## Scope

The tester sets, updates, removes and reads owners and sources on nodes, attributes and relationships. The surfaces are GraphQL and object files loaded with the Python SDK. The tester also checks how owners pass from a parent to its children, and where sources come from when profiles, object templates, number pools and Git repositories take part. In Community, owners and sources restrict nothing.
Out of scope: all frontend and UI steps. The checks of Infrahub Enterprise. The three source states of attributes and relationships (FR-055, tasks T178 to T184: not built). The depth limit of the walk to the parents (T003, E-16: not decided). Regeneration of artifacts and generators when owners change (T186, IFC-3764). The account group tree.

## Prerequisites

- [ ] `uv sync --all-groups` ran. Branch `gma-infp753-advanced-rbac` has these pull requests merged: opsmill/infrahub #12094, #12121, #12120. `python_sdk` points to opsmill/infrahub-sdk-python #1621 and #1629.
- [ ] A schema with a device kind and an interface kind. Each interface is a component of its device (Parent relationship). The examples use `InfraDevice` and `InfraInterface`. Use your own kind names.

## Setup

```bash
uv run invoke dev.build
uv run invoke dev.start
```

Run GraphQL as an administrator in the GraphQL sandbox. Create these nodes, and note their IDs:
- Account groups `dc-emea`, `dc-security`, `network-team`. Account `jdoe`. A `CoreRepository` named `cmdb-sync`. A number pool.
- A device `srv01` with two interfaces.

Read query **R**. Add the lines that a step needs:
```graphql
{ InfraDevice { edges { node_metadata { ownership { state origin origin_node { display_label } owners { display_label is_deleted } } sources { display_label } }
  node { display_label description { value owner { display_label } ownership { state origin owners { display_label } } sources { display_label } source { display_label } }
         interfaces { ownership { state origin owners { display_label } } sources { display_label } } } } } }
```
An owner or a source is `{id: "<id>"}` or `{kind: "CoreAccountGroup", hfid: ["dc-emea"]}`. For an account, use `kind: "CoreAccount"`.

## Test Scenarios

### 1. Owners on nodes, and how owners pass to children

**What this verifies**: A user sets, changes, removes and reads the owners of a node, and its components show the owners of their parent.

**Steps**:
- [ ] Run: `InfraDeviceUpdate(data: {id: "<srv01>", node_metadata: {owners: [{kind: "CoreAccountGroup", hfid: ["dc-emea"]}]}})`.
- [ ] Run R on an interface of `srv01`. Confirm: `state: INHERIT`, `origin: PARENT`, origin node `srv01`, owner `dc-emea`. No write went to the interface.
- [ ] Run: list interfaces with `node_metadata__owners__ids: ["<dc-emea id>"]`. Confirm: both interfaces, and a correct `count`.
- [ ] Run: update `srv01` with `owners: [dc-emea, dc-security]`. Read an interface. Confirm: both owners, still from the parent.
- [ ] Read `node_metadata { updated_at updated_by }` on `srv01` and on an interface. Confirm: only `srv01` changed (FR-053).
- [ ] Run: update one interface with `owners: []`. Confirm: `NO_OWNER`. The filter `node_metadata__owners__isnull: true` returns it.
- [ ] Run: update the same interface with `owners: null`. Confirm: `INHERIT`, the owners of `srv01` again.
- [ ] Run: update `srv01` with `owners: []`, then `owners: null`. Confirm: `NO_OWNER`, then `INHERIT` with no owner.
- [ ] Run: give the repository `cmdb-sync` as owner. Confirm: the mutation fails, and the message says that only an account or an account group can be an owner.
- [ ] Run: delete the group `dc-emea`. Run R. Confirm: the owner shows `is_deleted: true`, and `srv01` and its interfaces match `node_metadata__owners__isnull: true`.
- [ ] Run: create a new group `dc-emea`. Confirm: it does not own `srv01`.

**Expected result**: The owners of a parent show on its components with origin `PARENT`. Own owners, `[]` and `null` give `OWNERS`, `NO_OWNER` and `INHERIT`.

### 2. Owners on attributes and relationships

**What this verifies**: A user sets the owners of one field, and the other fields keep the owners of the node.

**Steps**:
- [ ] Give `srv01` the owner `dc-security`. Run: update `srv01` with `description: {owners: [{kind: "CoreAccountGroup", hfid: ["network-team"]}]}`. The key `value` is left out.
- [ ] Run R. Confirm: `description` shows `network-team`, `origin: SELF`, `state: OWNERS`. The value does not change.
- [ ] Run: update `srv01` with `interfaces: {owners: [{kind: "CoreAccountGroup", hfid: ["network-team"]}]}` on a device without interfaces, then with interfaces. Confirm: one `ownership` block for the field. The links have no owner of their own.
- [ ] Run: set `description` to `owners: []`, then to `owners: null`. Confirm: `NO_OWNER`, then `INHERIT` with `origin: OBJECT` and owner `dc-security`.
- [ ] Run: `interfaces: {peers: [{id: "<interface id>"}]}`: the owners do not change. `interfaces: {owners: [...]}` with no `peers`: the peers do not change. `interfaces: {peers: []}`: no peers, the owners stay.
- [ ] Read `description { owner { display_label } }` with one own owner. Confirm: that owner. Set two owners. Confirm: `owner` is `null`. Write `owner` with one group. Confirm: the own owners become that group.

**Expected result**: Each field has its own state. The deprecated `owner` follows the rule of one owner.

### 3. Owners from profiles and object templates

**What this verifies**: A profile and an object template give owners, in the order own state, profile, template, parent.

**Steps**:
- [ ] Run: create a profile with `node_metadata: {target_owners: [dc-emea]}`. Attach it to `srv01` (which has no own owners). Run R. Confirm: `origin: PROFILE`, the profile as origin node.
- [ ] Run: update the profile with `target_owners: [dc-emea, dc-security]`. Confirm: `srv01` shows both owners at the next read. On a branch, the diff lists only the profile.
- [ ] Run: update the profile with `target_field_owners: [{field: "description", owners: [network-team]}]`. Confirm: `description` shows `network-team`, `origin: PROFILE`. The other fields keep the owners of the node.
- [ ] Run: set own owners on `srv01`: only the own owners show. Set `owners: []` and attach another profile that gives owners: `NO_OWNER` stays. Change the own `owners` of a profile (not `target_owners`): its nodes do not change.
- [ ] Run: remove the profile from `srv01`. Confirm: the owners of the next level show (template, then parent).
- [ ] Run: create an object template that gives `dc-emea` to its nodes. Create a device from it. Confirm: `origin: TEMPLATE`, the template as origin node. Change the owners of the template. Confirm: the device does not change.
- [ ] Run: attach a profile that gives `dc-security` to the device from the template. Confirm: the owner is `dc-security` from the profile.

**Expected result**: The profile wins over the template. A direct write wins over both. A change of a profile is one change in its history.

### 4. Sources on nodes, attributes and relationships

**What this verifies**: A user sets, reads, filters and clears sources. A source is an account, an account group, a repository, a resource pool, a profile or an object template.

**Steps**:
- [ ] Run: update `srv01` with `node_metadata: {sources: [{kind: "CoreRepository", hfid: ["cmdb-sync"]}, {kind: "CoreAccountGroup", hfid: ["dc-emea"]}]}`. Run R. Confirm: both sources.
- [ ] Run: list devices with `node_metadata__sources__ids: ["<cmdb-sync id>"]`. Confirm: `srv01`, and a correct `count`.
- [ ] Run: update `description: {sources: [<cmdb-sync>, <dc-emea>]}` and `interfaces: {sources: [<cmdb-sync>, <dc-emea>]}`. Confirm: both fields show both sources. `source` of `description` is `null` with two sources, and shows the source with one.
- [ ] Run: list devices with `description__source__id: ["<cmdb-sync id>"]`. Confirm: `srv01`.
- [ ] Run: `description: {sources: []}`, then `node_metadata: {sources: []}`. Confirm: no source. Run `node_metadata: {sources: null}`. Confirm: no source.
- [ ] Run: `description: {sources: null}`. Confirm: the mutation fails (the three states are not built).
- [ ] Number pool: give an attribute a number from a number pool. Not known: the sources give no steps for the allocation. Then read `source` and `sources` of that attribute. Confirm: the pool is first. The filter `<attribute>__source__id` with the pool ID returns nothing.
- [ ] Run: set `sources: [{id: "<pool id>"}]` on a node. Confirm: stored and returned.
- [ ] Repository: confirm that `cmdb-sync` works as a source (steps above). Not known: the sources do not say if a Git repository sync writes itself as a source. Do not test it.

**Expected result**: Sources do not pass from a parent to its components. Filters match stored sources only.

### 5. Sources from profiles and object templates

**What this verifies**: A profile or an object template gives sources, then adds itself.

**Steps**:
- [ ] Run: create a profile with `description: {value: "managed"}` and `node_metadata: {target_field_sources: [{field: "description", sources: [<cmdb-sync>, <dc-emea>]}]}`. Attach it to a device.
- [ ] Run R. Confirm: `description` holds `cmdb-sync`, `dc-emea`, then the profile. The deprecated `source` is `null`.
- [ ] Run: a profile with a value and no given source. Confirm: `description` holds the profile alone. Remove the profile from the device. Confirm: `description` holds no source.
- [ ] Run: add `target_sources: [<cmdb-sync>]` to the profile. Confirm: a device without a source gets `cmdb-sync`, then the profile, at the next refresh or when its profiles change.
- [ ] Run: create a template with `target_sources: [<cmdb-sync>]`. Create a device from it. Confirm: `cmdb-sync`, then the template. A later change of the template does not change the device.
- [ ] Run: update `description` with `sources: [<profile>, <cmdb-sync>]` on a node that the profile does not set. Confirm: the mutation fails.
- [ ] Run: give a profile in `target_sources`. Confirm: the mutation fails. Run `target_sources` on a node that is not a profile or a template. Confirm: it fails.

**Expected result**: The list is the given sources, then the profile or the template. A user list with a profile is refused, unless it is the exact list that the profile gives.

### 6. Object files and the Python SDK

**What this verifies**: `infrahubctl object load` sets owners and sources with the same rules as GraphQL.

**Steps**:
- [ ] Write a file with `node_metadata: {owners: [dc-emea, {kind: CoreAccount, hfid: [jdoe]}], sources: [{kind: CoreRepository, hfid: [cmdb-sync]}]}`, `description: {value: "x", owners: []}` and `interfaces: {owners: [network-team]}`. A plain name is an account group.
- [ ] Run: `uv run infrahubctl object validate <file>`, then `uv run infrahubctl object load <file>`. Read the node with R. Confirm: each owner, source and state as the file says.
- [ ] Change the file: `owners: null` on the node, `owners: []` on a field. Load it again. Confirm: `INHERIT` and `NO_OWNER`. A key left out changes nothing.
- [ ] Write a profile with `node_metadata: {owners: [...], target_owners: [...], target_sources: [...]}` and a field with `owners` and `sources`. Load it. Read `node_metadata { target_ownership { owners { display_label } } target_sources { display_label } target_field_ownership { field ownership { owners { display_label } } } target_field_sources { field sources { display_label } } }` on the profile.
- [ ] Confirm that `validate` refuses: `target_owners` or `target_sources` on a normal kind, an unknown key in `node_metadata`, an owner that is not a name or `{kind, hfid}`, and `owners` next to the peers of a relationship.
- [ ] Not known: the sources do not give a documented Python call to set owners or sources with `InfrahubClient` outside object files, or to read them. #1621 says a separate pull request adds the reads. Read through GraphQL.

**Expected result**: The stored owners and sources match the file.

## Edge Cases

- [ ] Branch: set two owners and two sources on `srv01` on a branch. The default branch shows none. After the merge, it shows both, and the interfaces show the owners as inherited.
- [ ] Both Parent relationship and hierarchy parent: the node shows the owners of the Parent relationship peer (E-2). A site and its devices (other relationship kinds) keep their own owners (E-10).
- [ ] Old list form `interfaces: [{id: "..."}]` or `site: {id: "..."}`: the mutation fails (breaking change of #12121). The form `site: {peer: {id}}` works. `site: null` and `peers: null` fail.
- [ ] `_relation__owner` in a peer, or `field_owners` in `node_metadata`: the mutation fails. `properties { owner }` on links is `null`.
- [ ] Owner not found, unknown kind, no `id` and no `kind` with `hfid`, `hfid` of the wrong length: each fails, and nothing is written.
- [ ] As a user with update permission on devices (not in the owner group), update `srv01` and its owners. Infrahub stores the change.
- [ ] Save an object permission with `applies_to: owned_objects`: it fails, and the message says that the value needs Infrahub Enterprise. `node_metadata { permissions { update delete hand_over } }` gives the decision for the kind.

## Teardown

Delete the test nodes, profiles, templates, groups and the branch. To remove the local stack and its data, run `uv run invoke dev.destroy`.

## Sign-off

- [ ] All scenarios above pass.
- [ ] No unexpected output, warnings, or errors observed.
- [ ] Tester: ______________________  Date: __________
