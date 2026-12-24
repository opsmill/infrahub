# Feature Specification: Owner and source metadata, and extension points for ownership-based permissions (Community side), storage option E

**Feature Branch**: `rbac-owners-option-e-infp-753`

**Created**: 2026-11-10

**Status**: Draft

**Input**: User description: "INFP-753 Advanced RBAC, Community side, storage option E. Infrahub Community stores and applies owners and node sources, and provides the extension points that Infrahub Enterprise uses to restrict changes by owner. In Community, owners and sources restrict nothing. View is not restricted by owner. Storage option E of the INFP-753 design: `HAS_OWNER` edges from the node vertex and from the attribute vertex, `OwnerSet` vertices beside the links for relationship field owners and for the owners that a profile or an object template gives, and a `HAS_NO_OWNER` edge to a shared `NoOwner` vertex for no owner."

**Source ticket**: [INFP-753, ownership-based permissions and source metadata][INFP-753]. Initiative: [INFP-489, Advanced RBAC][INFP-489].

**Related tickets**: [INFP-477][INFP-477] asks to enforce `is_protected`, which the design replaces. [INFP-478][INFP-478] asks for node-level metadata, and the design uses its owner and source parts.

**Sibling spec**: `infp-753-rbac-owners-option-b` (not in this repository) describes the same behaviour with storage option B. Decided on 2026-11-16: the team builds option E ([provisional-decisions.md](provisional-decisions.md), "Storage decision of 2026-11-16"). The two specs differ only in the section "Storage constraint" and in the requirements, risks and open points that refer to it.

## Summary

- Problem: teams that share one Infrahub instance cannot record which teams own a node. Today a node has no owner, an attribute or a relationship link has one owner at most, and an owner restricts nothing ([design, section 4][design]). Infrahub Enterprise must limit changes to the nodes that a team owns, so it needs the owners first, and it needs a place in each change where it can refuse.
- What the Community side needs:
  - Several owners per node, per attribute and per relationship field, stored separately on each branch, in three states: inherit, own owners, no owner.
  - Owners that apply without a copy: components and children take the owners of their parent, and profiles and object templates give owners to nodes and to fields.
  - An API read of each owner and where it comes from, and a filter by owner and by "no owner".
  - Several sources per node, with a filter by source.
  - The extension points that Infrahub Enterprise uses to restrict changes by owner. In Community, they allow everything that is allowed today.
  - No change in behaviour, permissions or speed for a customer who does not use owners.
- Not part of this spec: all frontend changes. This spec covers the backend: the storage, the GraphQL API, object files, the upgrade and the extension points (section "Out of scope").
- Storage: this spec uses option E of the [engineering design, section 6][eng]. The team did not choose between options B and E on 2026-11-09.
- Not decided yet:
  - The depth limit of the walk to the parents (E-16). The engineering review decides it.
- Decided on 2026-11-16 ([provisional-decisions.md](provisional-decisions.md), "Decisions of 2026-11-16"):
  - The owner and source filters are in Community ([design, Q-23][design]).
  - One change in the history of a profile is enough for audits: D-6 stays.
  - The owner filter stays as built. It meets SC-003 up to about 60,000 matches, and this limit is accepted for this phase.

## Sources

Where two sources disagree, the later one wins. This spec says so at each point.

1. The product design: [Advanced RBAC: ownership-based permissions and source metadata][design], last edited 2026-10-27. It still describes the view restriction, which is no longer in scope.
2. The engineering design: [INFP-753 Advanced RBAC ownership-based permissions and source metadata][eng], read on 2026-11-09. It holds the behaviour table, the GraphQL shape and the storage options.
3. The grilling sessions of 2026-10-22, 2026-10-27, 2026-11-02, 2026-11-03 and 2026-11-04, the scope change of 2026-11-02, the product meeting of 2026-11-09, and the benchmarks of 2026-11-03 and 2026-11-09. Their notes are on the dev VM (section "Earlier work on the dev VM").
4. The earlier spec sets `infp-489-ownership-phase-1` to `infp-489-ownership-phase-3`, of 2026-10-22 to 2026-10-27. They used storage option A, which is ruled out. This spec replaces them for the Community side.

## Scope: the Community side

- The owner and source metadata is part of Infrahub Community, where it restricts nothing. The permissions are part of Infrahub Enterprise: the "applies to" setting on object permissions, and the action and the global permission for changing owners ([design, section 1][design], decision on editions of 2026-10-22).
- Since 2026-11-02, Infrahub does not restrict view by owner or by field. A user with a view permission on a kind views all nodes of that kind, with all their fields, as today. Lists, counts, search, diffs and the activity log do not change. Ownership restricts only changes. The earlier phase 3 (hide nodes and fields) is dropped.
- This spec covers what Infrahub Community must hold so that Infrahub Enterprise can restrict changes:
  - the owner and source metadata (the earlier phase 1)
  - the extension points for the checks of Infrahub Enterprise (the Community part of the earlier phase 2)
  - the account group tree, because roles are part of Community
- This spec does not cover frontend changes (decision of 2026-11-10). Users view and set owners and sources through GraphQL, the Python SDK and object files. The section "Out of scope" lists the frontend changes that the earlier sources name.
- This spec does not cover the checks themselves. Infrahub Enterprise holds the rule that decides, the ranking of "owned" permissions, the role preset, and the queries that explain a decision.

### Delivery steps

Each step builds on the step before it ([eng, section 1][eng]).

- Step 1 (P1.1): node owners, inheritance and the owner filter. User stories 1 and 5.
- Step 2 (P1.2): owners given by profiles and object templates. User story 2.
- Step 3 (P1.3): owners of single attributes and relationship fields. User story 3.
- Step 4 (P1.4): node sources, and, since 2026-11-30, field sources. Since 2026-12-10, also the sources that profiles and object templates give. Since 2026-12-11, also the three source states of attributes and relationship fields. User story 4.
- Step 5: the extension points for Infrahub Enterprise. User story 6.
- Step 6: the account group tree behind a setting. User story 7.

The engineering spike measures the checks of Infrahub Enterprise on the storage of step 1 before step 1 is merged.

The step numbers are the numbers of the engineering design. The plan and the tasks follow the priorities of the user stories, so the work on step 5 comes before the work on steps 3 and 4. This order is a proposal of this spec. The tasks file lists what each step needs, so the team can change the order.

## Clarifications

### Sessions of 2026-10-22 and 2026-10-27

- Q: Is the work split between the storage of owners and the enforcement? → A: Yes. Phase 1 stores and applies owners. Phase 2 enforces changes.
- Q: Are inherited owners copied to each node? → A: No. Infrahub reads them (D-1).
- Q: Do the proposed change diff and the activity log show owner names? → A: Yes. A readable field name, and the owners added and removed by display label. Event payloads keep the UUIDs.
- Q: Does the upgrade close repository owners on relationship links? → A: No. It closes them on attributes only. Infrahub refuses repositories as owners everywhere from the upgrade. Replaced on 2026-12-01: the upgrade also closes all owners of links (D-9).
- Q: Does the owner metadata go to Community or to Enterprise? → A: Community. The design decided the editions on 2026-10-22.
- Q: Where does the check of Infrahub Enterprise run? → A: Inside the mutation, through a Community "change guard", which this spec names the change check, with an implementation that allows everything. Infrahub Enterprise supplies the implementation that checks.
- Q: Where does "applies to" live? → A: Community defines it. Community refuses to save an Enterprise value, and gives no right to a permission that has one.
- Q: Does the account group tree count for roles? → A: Behind a setting, off by default, in Community.

### Scope change of 2026-11-02

- Q: Does Infrahub restrict view by owner? → A: No. Everyone with a view permission on the kind views the whole node. Ownership restricts only who can change what.

### Sessions of 2026-11-02 to 2026-11-04

- Q: Do owners stay as a list of UUIDs in one metadata attribute (option A)? → A: No. Option A is ruled out. To find the nodes of one owner, Infrahub must read every owner list.
- Q: What matters most for the storage choice? → A: The database structure. A later migration of the structure and the data is heavy. The amount of diff and merge code matters less.
- Q: Can one relationship field have different owners for different links? → A: No. The owners of a relationship field apply to all its links.

### Product meeting of 2026-11-09

- Q: What does the API return for owners? → A: An `ownership` block with the state, the origin, the origin node and the list of owners. Each owner and the origin node give their ID, kind, display label and HFID. The `from_template` field and the `field_owners` output of `node_metadata` are removed.
- Q: How does a mutation name an owner? → A: By ID, or by HFID with the kind.
- Q: Which storage option does the team build? → A: Not decided. The team asked for a benchmark of options B and E. The benchmark of 2026-11-09 did not decide: most reads cost the same.

### Scope decision of 2026-11-10

- Q: Does this spec include frontend changes? → A: No. This spec covers the backend only.

### Session 2026-11-30

Product reviewed the GraphQL shape at the product sync of the week before. The maintainer decided the answers below on 2026-11-30.

- Q: Where does a mutation set the owners of an attribute or a relationship field? → A: Directly on the input of the attribute or of the relationship. `node_metadata { field_owners }` is removed. An attribute takes `owners` next to `value`.
- Q: How does a relationship input hold its owners? → A: The relationship input becomes an object with the peers and the owners, for example `site: { peer: { id }, owners }` and `interfaces: { peers: [{ id }], owners }`. This is a breaking change of the GraphQL API. A key left out changes nothing, so a mutation that changes only the owners leaves out the peers. The peer keys are named `peer` (cardinality one) and `peers` (cardinality many), confirmed on 2026-12-01 (see "Decisions that product owes").
- Q: Do attributes and relationship fields have sources? → A: Yes. Each attribute and each relationship field holds a list of sources, set or cleared directly, as for nodes. Field sources have no states and no inheritance, and profiles and object templates do not give them. A profile that sets a value still writes itself as the source of that value, as today (session of 2026-12-01). Replaced on 2026-12-10: profiles and object templates give sources (session of 2026-12-10). Replaced on 2026-12-11: attributes and relationship fields inherit the sources of their node, in three states (session of 2026-12-11).
- Q: What happens to the single `source` of an attribute, which a profile writes when it sets a value? → A: It stays separate from the new list. Infrahub keeps writing and reading it to mark a value that a profile sets. The API marks it as deprecated for clients. The upgrade copies nothing into the new list. Replaced by the session of 2026-12-01.
- Q: Who changes the Python SDK and the frontend for the new relationship input? → A: Separate tickets, outside these specs. These specs state the dependency and the release order.
- Q: Does the new relationship input replace the current input in one release, or do both inputs exist for some releases? → A: One release. Product decided this on 2026-11-30, because two input formats at the same time confuse users. The current relationship inputs are not kept as deprecated inputs.
- Q: Do the inputs of profiles and object templates change (`target_owners`, `target_field_owners`, `target_field_ownership`)? → A: Not now. They stay until a separate review of these inputs. The review is pending.

### Session 2026-12-01

The maintainer decided the answers below on 2026-12-01.

- Q: Is the list of sources of an attribute a new thing next to its single `source`, or the plural of it? → A: The plural. `sources` has the same meaning as `source`, and an attribute can now hold several sources. The single `source` is one entry of the list, so the upgrade changes nothing. This replaces the answer of 2026-11-30 that kept them separate.
- Q: What does a profile do to the sources of a value that it sets? → A: The same as today with one source: the profile sets the list to the profile alone. When a user changes that value, or the profile stops giving it, the list is cleared. Replaced on 2026-12-10: the list holds the sources that the profile gives, then the profile (session of 2026-12-10).
- Q: Which pull requests hold the changes of 2026-11-30? → A: Split by layer. The storage, diff, merge and migrations of field sources go into pull request 1. The API changes go into pull request 2: no `field_owners`, the relationship input as an object, the `sources` inputs and outputs of fields, and the deprecation of `source`.
- Q: Are the sources of a relationship set for the whole relationship field, or for each peer? → A: For the whole relationship field, like its owners: one list for "the interfaces of device X". The `source` of each link (`properties { source }`) stays as it is today. Product answered this on 2026-12-01, in the comments of the [engineering design][eng].
- Q: Can a relationship field with no peers have sources? → A: Yes, like owners. A mutation can set `sources` on a relationship input without peers. Product answered this on 2026-12-01, in the comments of the [engineering design][eng].
- Q: What happens to the sources of a relationship field when its last peer is removed? → A: They stay, like owners. Only `sources: null` or `sources: []` clears them. Since 2026-12-11, `null` gives inherit and `[]` gives no source (session of 2026-12-11).
- Q: How does the deprecated single `source` of an attribute behave with the list? → A: Like the deprecated `owner`: it gives the source when the list holds exactly one, else `null`. A write of `source` replaces the list with that one source. When one input gives `source` and `sources`, `sources` is written and `source` is ignored. Completed on 2026-12-15: when a number pool tracks the value, `source` gives that pool, and `sources` lists it first (session of 2026-12-15).
- Q: Which vertex holds the owners and the sources of a relationship of a node? → A: The vertex that already holds its owners. The sources are `HAS_SOURCE` edges from it. The backend team chose this option in its meeting of 2026-12-01. The other option was a new vertex for each relationship of each node, between the node and its links.
- Q: Does this vertex keep the name `OwnerSet`? → A: No. It holds owners and sources, so it becomes `LineageSet`, and its edges become `HAS_LINEAGE_SET` and `HAS_TARGET_LINEAGE_SET`. The backend team decided the rename, and the maintainer chose the name. The rename goes into pull request 1, which adds the vertex. Pull request 1 is not released, so the rename needs no migration.
- Q: Do the links keep their owners? → A: No. The upgrade removes the owner of each link. The `source` of each link stays. This replaces D-9 of 2026-10-22.
- Q: What does `properties { owner }` on a link give after the upgrade? → A: It is deprecated and gives `null`. A write of a link owner is refused with an error that points to `owners` on the relationship input.
- Q: How does the upgrade remove the owners of links? → A: As `m087` removes the attributes that a repository owns. `infrahub db ownership-report` lists them before the upgrade. A graph migration closes the `HAS_OWNER` edges from `Relationship` vertices on every branch, deletes nothing and prints the counts.

### Session 2026-12-02

The maintainer decided the answers below on 2026-12-02.

- Q: Can a mutation give an owner or a source as `{kind, name}`? → A: No. An owner or a source is `{id}` or `{kind, hfid}`, the same forms as the other inputs that reference a node. `MetadataNodeInput` has no field `name`. This replaces the field `name` of PD-6.
- Q: Does an object file give an account owner as `{kind, name}`? → A: No. The typed form is `{kind, hfid}`, like a reference to a node in another relationship of an object file. A plain name stays an account group.

### Session 2026-12-10

Product decided the first two answers on 2026-12-09, in a thread with the frontend team. The maintainer decided the other answers on 2026-12-10. The rules for each holder are provisional values PD-11 to PD-17 in [provisional-decisions.md](provisional-decisions.md) ("Decisions of 2026-12-10: sources from profiles and object templates").

- Q: Can a profile or an object template give sources to its nodes, as it gives owners? → A: Yes: to the node, to its attributes and to its relationships. This replaces the answer of 2026-11-30.
- Q: What does a holder hold when a profile or an object template gives it the sources `A` and `B`? → A: `[A, B, profile]` or `[A, B, template]`. A profile that gives no source gives `[profile]`, as today. This replaces the answer of 2026-12-01 ("the profile alone").
- Q: Does this rule also add the profile or the template to the owners? → A: No. Only accounts and account groups can own (D-4), and the owners that profiles and object templates give do not change (D-6, D-7).
- Q: Can users still set sources by hand? → A: Yes, several on each node, attribute and relationship (FR-033, FR-035). A source set by hand shows that another system is authoritative for the data, for example when the data is not synchronized. Product confirmed this on 2026-12-09.
- Q: When does this ship? → A: In release 1.13, in pull request 4, after pull request 3.

### Session 2026-12-11

The maintainer decided the answers below on 2026-12-11. The rules for the storage and the input are provisional values PD-18 to PD-20 in [provisional-decisions.md](provisional-decisions.md) ("Decisions of 2026-12-11: attributes and relationships inherit the sources of their node").

- Q: Do sources inherit, like owners? → A: Only from the node to its attributes and relationship fields. Each attribute and each relationship field has three source states: inherit the sources of its node, own sources, or no source. A node does not inherit sources from its parent. This replaces the answer of 2026-11-30 ("no states and no inheritance").
- Q: What does the deprecated `source` of an attribute give when the attribute inherits? → A: `null`, as today for an attribute without a source. It gives a source only from the own list of the attribute.
- Q: Which state do attributes and relationship fields without a source get at the upgrade? → A: Inherit. An attribute without a source then shows the sources of its node as soon as the node gets one.
- Q: How do users set and read the sources that a profile or an object template gives? → A: As the owners that it gives: the inputs `target_sources` and `target_field_sources` in `node_metadata`, and the outputs `target_sources` and `target_field_sources(fields:)` in `node_metadata`. Only profiles and object templates accept them. The review of the inputs of profiles and object templates stays pending, and it can still move these inputs with the owner inputs. The rules are provisional values PD-21 and PD-22 in [provisional-decisions.md](provisional-decisions.md) ("Decision of 2026-12-11: the inputs for the sources that profiles and object templates give").

### Session 2026-12-14

The maintainer decided the answers below on 2026-12-14.

- Q: Which pull request holds the relationship input as an object? → A: A separate pull request after the pull request on the SDK repository, with the removal of `field_owners` and the refusal of link owners (T161 to T164). The Python SDK sends each peer as `{ id, _relation__... }`, and Infrahub writes nodes through the SDK, for example in the import of a repository and in generators. So the server cannot refuse that shape before the SDK sends the new one. Pull request 2 keeps the `sources` of attributes and the deprecated `source` (T165, T166).
- Q: What does `sources: null` on an attribute or a relationship do before FR-055 is done? → A: The mutation is refused. `[]` gives no source. So the meaning of `null` does not change when FR-055 is done.
- Q: Which kinds do `sources` and the deprecated `source` of an attribute accept? → A: `sources` accepts the kinds of FR-033 only. The deprecated `source` accepts any node, as before, so existing clients do not break.
- Q: In the relationship input, what do the `null` values mean, and do the `ranges` of `CoreNumberPool` get the same object? → A: `peer: null` removes the peer of a relationship of cardinality one. `peers: []` removes all peers of a relationship of cardinality many. A null relationship input, for example `site: null`, and `peers: null` are refused. The `ranges` also become `{ peers, owners, sources }`, so one rule applies to every relationship.
- Q: How close to the final API is pull request 2? → A: As close as the SDK allows. Pull request 2 marks as deprecated the inputs and outputs that the relationship input pull request removes or refuses: `node_metadata.field_owners`, `properties { owner }` of links and `_relation__owner`. Their behaviour does not change until that pull request.
- Q: Which inputs and outputs of `is_protected` does pull request 2 mark as deprecated? → A: All of them: the read and the filter of attributes, the input of attributes, and `is_protected` of links with its input `_relation__is_protected`. Owners replace `is_protected`, and a deprecation breaks no client. Their behaviour does not change.

### Session 2026-12-15

The maintainer decided the answers below on 2026-12-15, after a review of pull request 2.

- Q: Do the `sources` of an attribute list the number pool that tracks its value? → A: Yes. The deprecated `source` already gives that pool ahead of a source that a user set, so a client that moves from `source` to `sources` keeps it. `sources` gives the pool first, then the own sources, and a stored source that is the same pool is listed once. The pool is not a stored source, so the `<attribute>__source__id` filter, the diff and the activity log do not show it. A client that writes back the list that it read stores the pool as a source, and that source stays after the pool releases the number. The maintainer accepted this risk.
- Q: Does pull request 2 regenerate artifacts, generators and Python computed attributes when the owners or the sources that their query reads change? → A: No. A follow-up does it ([IFC-3764](https://opsmill.atlassian.net/browse/IFC-3764)). Pull request 2 does not add the owners, the sources and the origin node to the members of the query group, because that alone regenerates nothing: the regeneration keeps only the changes to a kind that the query analyzer records, and the analyzer records no read of owners or sources.

### Session 2026-12-17

The maintainer decided the answers below on 2026-12-17, during pull request 4.

- Q: What happens to a source that a user gives next to a profile in the `sources` of an attribute? → A: Infrahub refuses the mutation, unless that profile sets the value of the attribute in the same write and the list is the list that the profile gives: its given sources, then the profile. The rule applies to the create and the update, also when the node does not have that profile. A list without a profile takes the value over from the profile. The deprecated `source` does not change. To find a profile in a list, the check reads the labels of the IDs with one query on a write that sends the sources of an attribute.
- Q: Does a relationship whose peers a profile or an object template sets get a list of sources when the profile or the template gives no source to it? → A: No. It gets the given sources, then the profile or the template, only when the profile or the template gives sources to it. Without given sources, its list stays empty, as before, and each link that a profile adds keeps the profile as `source`. An attribute keeps the profile or the template alone, as before.

## User Scenarios & Testing *(mandatory)*

All scenarios run through the API: GraphQL, the Python SDK and object files. In a scenario, "shows" means that the API returns the value. No scenario needs a frontend change.

### User Story 1 - A platform team gives owners to many devices, and anyone filters by owner (Priority: P1)

A platform team gives an owner to 1,000 devices. The interfaces of those devices take the owners of their device, so the team does not set owners on 48,000 interfaces. Engineers and auditors then filter devices and interfaces by owner, and find the nodes that nobody owns. The team checks the owners before Infrahub Enterprise starts to enforce them.

**Why this priority**: a customer must give owners and check them before enforcement exists. All other stories need stored owners, inheritance through parents and the owner filter.

**Independent Test**: on a data set of 3,000 devices with 48 interfaces each, set owners on 1,000 devices, then filter by owner and by "no owner". Compare the counts and the owners that the API returns with the expected values.

**Acceptance Scenarios**:

1. **Given** 3,000 devices without owners, each with 48 interfaces, **When** the platform team gives `dc-emea` as the owner of 1,000 devices, **Then** a filter on owner `dc-emea` returns those 1,000 devices and their 48,000 interfaces, and each interface shows the owner `dc-emea` with the origin "parent" and the device as origin node.
2. **Given** the same data, **When** an engineer filters devices with the "no owner" filter, **Then** the list returns the other 2,000 devices with the correct count.
3. **Given** a device owned by `dc-emea` and `dc-security`, **When** an auditor filters devices by the owners `dc-emea` or `dc-security`, **Then** the query returns the device one time, with both owners.
4. **Given** a country owned by `network-emea` in a location hierarchy, and a site under that country without own owners, **When** an engineer views the site, **Then** the site shows `network-emea` with the origin "parent" and the country as origin node.
5. **Given** a node whose Parent relationship peer and hierarchy parent have different owners, **When** an engineer views the node, **Then** the node shows the owners of its Parent relationship peer.
6. **Given** an interface whose device has owners, **When** an engineer sets the interface to "no owner", **Then** the interface shows no owner and matches the "no owner" filter.
7. **Given** an interface set to "no owner", **When** an engineer sets the interface back to inherit, **Then** the interface shows the owners of its device again.
8. **Given** a device owned only by the account group `dc-emea`, **When** an administrator deletes `dc-emea`, **Then** the device shows "deleted owner", and the device and its interfaces match the "no owner" filter.
9. **Given** the same deleted group, **When** an administrator creates a new account group with the name `dc-emea`, **Then** the device still shows "deleted owner", and the new group does not own the device.
10. **Given** a branch, **When** an engineer sets two owners on a device on that branch, **Then** the default branch shows no owners for the device. After the merge, the default branch shows both owners, and the interfaces of the device show them as inherited.
11. **Given** a branch that deletes the account group `dc-emea`, **When** the branch is merged, **Then** a device that `dc-emea` owned shows "deleted owner" on the default branch.
12. **Given** a repository, **When** an engineer gives the repository as the owner of a device, **Then** Infrahub refuses the whole change with an error that says that only an account or an account group can be an owner.
13. **Given** a user without view permission on accounts and account groups, **When** the user views a node, **Then** the user views its owners.
14. **Given** a user with update permission on the device kind, **When** the user changes the owners of a device that another team owns, **Then** Infrahub Community stores the change, because owners restrict nothing in Community.

---

### User Story 2 - Profiles and object templates give owners to many nodes (Priority: P2)

A platform team gives owners through a profile that thousands of devices use, or through an object template. A change to the owners that the profile gives reaches every device at the next read, and only the profile records the change.

**Why this priority**: profiles keep the owners of thousands of nodes current without a change on each node ([design, section 6.4][design]). This story needs the storage and the API read of story 1.

**Independent Test**: attach a profile that gives an owner to 3,000 devices. Change the owners that the profile gives, then read the devices, the diff and the activity log. Create a device from an object template, attach a profile, and read the owners of the device.

**Acceptance Scenarios**:

1. **Given** the profile "EMEA fabric devices" gives the owner `dc-emea` and 3,000 devices use it, **When** the platform team adds `dc-security` to the owners that the profile gives, **Then** the next read of any of those devices shows both owners with the origin "profile" and the profile as origin node, and the history of the profile records one change.
2. **Given** the same profile change on a branch, **When** an engineer opens the diff of the branch, **Then** the diff lists one node: the profile.
3. **Given** the template "EMEA leaf" gives the owner `dc-emea`, **When** an engineer creates a device from it, **Then** the device shows `dc-emea` with the origin "template" and the template as origin node.
4. **Given** that device, **When** an engineer later attaches the profile "Security devices" that gives `dc-security`, **Then** the device shows `dc-security` from the profile, because a profile replaces owners that came from a template.
5. **Given** a device created from the template "EMEA leaf", **When** the platform team changes the owners that the template gives, **Then** the device keeps the owners it got at creation.
6. **Given** a device template with interface subtemplates that give owners, **When** an engineer creates a device from the template, **Then** each interface shows the owners that its subtemplate gives.
7. **Given** a device with owners from a profile and from a template, **When** an engineer sets owners directly on the device, **Then** the device shows only the owners set directly.
8. **Given** a device that uses two profiles that give different owners, **When** an engineer views the device, **Then** the device shows the owners of the profile with the higher priority.
9. **Given** a device set directly to "no owner", **When** the platform team attaches a profile that gives owners, **Then** the device still shows no owner.
10. **Given** a profile that gives owners and has its own owners, **When** an engineer changes the own owners of the profile, **Then** the nodes that use the profile do not change.
11. **Given** a profile is removed from a node, **When** an engineer views the node, **Then** the node shows the owners of the next level: its object template, or else its parent.

---

### User Story 3 - A field has its own owners, or no owner (Priority: P3)

A team is responsible for one field of nodes that another team manages. For example, the network team is responsible for the IP addresses of servers, and the server team for the rest of each server. An engineer gives that field its own owners, or sets it to no owner. A profile or an object template can also give owners to that field on many nodes. The other fields keep the owners of the node. Clients that read the `owner` field of today keep working.

**Why this priority**: the design describes this use case as a product use case, not a customer statement ([design, section 2][design]). Stories 1 and 2 cover the needs that customers named.

**Independent Test**: on one server, give own owners to a relationship field without peers, set an attribute to no owner, and reset a field to inherit. Attach a profile that gives owners to one field, and create a server from an object template that gives owners to one field. Read each field in GraphQL and through the `owner` field of today.

**Acceptance Scenarios**:

1. **Given** server `srv01` is owned by `server-team`, and its `ip_addresses` relationship has no peers, **When** an engineer sets the own owners of `ip_addresses` to `network-team`, **Then** `ip_addresses` shows `network-team` with the origin "self", and every other field shows `server-team` with the origin "node".
2. **Given** the same server, **When** an engineer sets the `description` attribute to no owner, **Then** `description` shows no owner, and the other fields keep their owners.
3. **Given** `ip_addresses` has its own owners, **When** an engineer sets the field back to inherit, **Then** `ip_addresses` shows `server-team` with the origin "node" again.
4. **Given** a relationship with 48 peers and its own owners, **When** a client reads the owners of the relationship, **Then** the client gets one `ownership` block for the field, and the same owners apply to all 48 links.
5. **Given** an attribute with exactly one own owner, **When** a client reads the `owner` field of today, **Then** the client gets that owner.
6. **Given** an attribute with two own owners, **When** a client reads the `owner` field of today, **Then** the client gets null.
7. **Given** an attribute with two own owners, **When** a client writes one account group to the `owner` field of today, **Then** the own owners of the attribute become that account group.
8. **Given** a relationship whose links had owners before the upgrade, **When** a client reads `properties { owner }` on the links, **Then** the client gets `null`, and the owners of the relationship do not change (D-9).
9. **Given** the profile "Server ownership" gives the owner `network-team` to the `ip_addresses` field, **When** the platform team attaches the profile to `srv01`, **Then** `ip_addresses` shows `network-team` with the origin "profile", and the other fields keep the owners of the node.
10. **Given** an object template that gives the owner `network-team` to the `ip_addresses` field, **When** an engineer creates a server from the template, **Then** `ip_addresses` shows `network-team` with the origin "template".
11. **Given** `ip_addresses` of `srv01` has owners set directly on the field, **When** the platform team attaches a profile that gives other owners to `ip_addresses`, **Then** the field keeps the owners set directly.

---

### User Story 4 - Nodes record their sources (Priority: P4)

Teams that load data from other systems record the system that each node comes from, and list the nodes from that system. A source records where the data of a node comes from. It is separate from the owners, and no permission reads it.

**Why this priority**: [INFP-478][INFP-478] asks for object-level source metadata. This story does not depend on stories 2 and 3.

**Independent Test**: create devices with a source, filter devices by that source, and compare the count and the sources that the API returns with the expected values.

**Acceptance Scenarios**:

1. **Given** Infrahub Sync creates 2,000 devices with the source `cmdb-sync`, **When** an engineer filters devices by the source `cmdb-sync`, **Then** the list returns those 2,000 devices with the correct count.
2. **Given** a device with the sources `cmdb-sync` and the repository `infra-data`, **When** an engineer filters devices by `infra-data`, **Then** the list includes the device.
3. **Given** a user with update permission on the device kind, **When** the user changes the sources of a device, **Then** Infrahub stores the new sources, and the activity log records the old and new values.
4. **Given** a device with two sources, **When** a client reads the sources of the device in a list query, **Then** the client gets both sources.
5. **Given** an attribute whose value a profile sets, and the profile gives no source, **When** a client reads the source of the attribute, **Then** the client gets the profile, as before this feature.
6. **Given** a device without sources, **When** an engineer sets the sources `cmdb-sync` and `infra-data` on its `description` attribute and on its `interfaces` field, **Then** both fields show both sources, and the other fields show none.
7. **Given** a profile that sets the `description` of devices and gives it the sources `cmdb-sync` and `infra-data`, **When** a device uses the profile, **Then** the `description` of the device holds `cmdb-sync`, `infra-data` and the profile.
8. **Given** an object template that gives the source `cmdb-sync` to its devices, **When** an engineer creates a device from the template and gives no source, **Then** the device holds `cmdb-sync` and the template.
9. **Given** a device with the source `cmdb-sync`, and its `description` attribute without its own sources, **When** a client reads the sources of `description`, **Then** the client gets `cmdb-sync` with the state inherit, and the deprecated `source` gives `null`.
10. **Given** the same device, **When** an engineer sets `description` to no source, **Then** `description` shows no source, and the device still shows `cmdb-sync`.

---

### User Story 5 - Existing data, clients and speed stay the same after the upgrade (Priority: P1)

Before the upgrade, an administrator runs a report that lists the data whose meaning changes. After the upgrade, existing queries return the same results for existing data, except `properties { owner }` on links, which gives `null` (D-9). A customer who does not use owners views no change in behaviour or speed.

**Why this priority**: every customer upgrades, including the customers who do not use owners. Story 1 cannot be released without this story.

**Independent Test**: run the report on a fixture that contains each listed case. Upgrade the fixture, then run the existing tests and the query benchmarks.

**Acceptance Scenarios**:

1. **Given** a database with a repository that owns an attribute, a relationship whose links have owners, and a value with `is_protected` set, **When** the administrator runs the report before the upgrade, **Then** the report lists all three.
2. **Given** an attribute owned by a repository, **When** the upgrade runs, **Then** the attribute no longer has the repository as owner, and a query at a time before the upgrade still shows the repository as its owner.
3. **Given** an attribute owned by an account group before the upgrade, **When** a client reads `owner` after the upgrade, **Then** the client gets the same account group, and the `ownership` block of the attribute shows the state "owners" with that group.
4. **Given** an attribute without an owner before the upgrade, **When** a client reads its `ownership` block after the upgrade, **Then** the state is inherit.
5. **Given** an attribute owner written on a branch before the upgrade, **When** a client reads the attribute on that branch after the upgrade, **Then** the client gets the owner of the branch, not the owner of the default branch.
6. **Given** a client that reads `is_protected` or filters by it, **When** the client runs its query after the upgrade, **Then** the client gets the same results, and the schema marks the field and the filter as deprecated.
7. **Given** a customer that has no owners, **When** users run list queries, create, update and delete nodes, load object files and run generators, **Then** the time of each stays within the limits of SC-001 and SC-002.
8. **Given** existing roles and permissions, **When** the upgrade runs, **Then** every user can do exactly what the user could do before.
9. **Given** an attribute without a source before the upgrade, **When** a client reads its sources after the upgrade, **Then** the state is inherit, and `source` gives `null`, as before the upgrade.

---

### User Story 6 - Infrahub Enterprise restricts changes by owner, and Infrahub Community restricts nothing (Priority: P2)

A customer on Infrahub Enterprise limits changes to the teams that own a node. Infrahub Enterprise needs one place in every change where it gets the nodes, the action and the fields that change, and where it can refuse the whole change with a clear reason. A customer on Infrahub Community views owners, and no change is refused because of them.

**Why this priority**: the customer need that started this work is to limit changes to owners. Infrahub Enterprise cannot build that check without these extension points. This story needs the owners of story 1.

**Independent Test**: on Infrahub Community, run each kind of change on a node that another team owns, and confirm that Infrahub stores it. Then run the same changes with a test implementation of the change check that refuses one field, and confirm that nothing is written and that the response lists each refused item.

**Acceptance Scenarios**:

1. **Given** Infrahub Community and a device owned by `network-na`, **When** a member of `network-emea` with update permission on devices updates, deletes or changes a relationship of the device, **Then** Infrahub stores the change.
2. **Given** a change check that refuses the `ip_addresses` field, **When** a user changes the name and `ip_addresses` of a server in one mutation, **Then** nothing is written, and the response lists `ip_addresses` as refused with the reason that the check gave.
3. **Given** a change check that refuses two fields, **When** a user changes both in one mutation, **Then** the response lists both refused fields at once.
4. **Given** a request with two mutations and a change check that refuses the first, **When** the request runs, **Then** the second mutation still runs.
5. **Given** a change made from the peer side of a relationship, **When** the mutation runs, **Then** the change check receives both ends of the link and the field on each end.
6. **Given** a delete that cascades to other nodes, **When** the mutation runs, **Then** the change check receives every node that the cascade removes, before anything is deleted.
7. **Given** a create with a profile and an object template, **When** the mutation runs, **Then** the change check receives the node with the owners that apply after the creation, before the create is committed.
8. **Given** a site rename that recomputes the names of devices, **When** the rename runs, **Then** the change check receives the site only, not the devices.
9. **Given** Infrahub Community, **When** an administrator saves an object permission that applies to "owned nodes", or that has the action for changing owners, **Then** Infrahub refuses it with a message that says that the value needs Infrahub Enterprise.
10. **Given** Infrahub Community and an object permission in the database that applies to "owned nodes", **When** a user who has only that permission changes a node, **Then** Infrahub refuses the change, because the permission gives no right.
11. **Given** a list query that asks for the permissions of the user on each node, **When** the query runs on Infrahub Community, **Then** each node reports the same decision as the kind, as today.

---

### User Story 7 - A member of a subgroup gets the roles of its parent groups (Priority: P3)

A customer keeps its teams as a tree of account groups, for example `dc-emea` with the subgroup `dc-emea-fra`. An administrator turns on a setting so that a member of a subgroup counts as a member of every group above it. Before that, a report lists the users who gain roles.

**Why this priority**: the design asks that group membership includes subgroups, for roles and for owners ([design, section 6.1][design]). Customers can use owners without it. It is off by default so that existing permissions do not change at the upgrade.

**Independent Test**: build a group tree with a role on the parent group. Run the report, turn the setting on, and compare what a member of the subgroup can do before and after.

**Acceptance Scenarios**:

1. **Given** the setting is off and `dc-emea-fra` is a subgroup of `dc-emea`, **When** a member of `dc-emea-fra` only uses a permission that a role of `dc-emea` gives, **Then** Infrahub refuses, as today.
2. **Given** the setting is on, **When** the same user uses that permission, **Then** Infrahub allows it.
3. **Given** the setting is on, **When** a member of `dc-emea` only uses a permission that a role of `dc-emea-fra` gives, **Then** Infrahub refuses, because membership counts downward only.
4. **Given** a parent group with a role and a subgroup with members, **When** an administrator runs the report before turning the setting on, **Then** the report lists the users who gain roles, and the roles.
5. **Given** the setting is on, **When** an administrator moves a subgroup to another parent, **Then** the change takes effect at the next request of each user.

---

### Edge Cases

- E-17: a relationship input that leaves out the peers changes the owners or the sources of the field only. The links do not change. Added on 2026-11-30.
- E-1: a deleted owner stays in the list as "deleted owner". It does not count as an owner. A new group with the same name does not get the data back.
- E-2: a node with both a Parent relationship and a hierarchy parent inherits through the Parent relationship.
- E-3: a component moved to another parent on a branch gets the owners of the new parent. Only the relationship change appears in the diff. Infrahub Enterprise treats the move as an owner change when the owners that apply change.
- E-4: a change to the owners of a device sends an event for the device only. Webhook consumers get no event for its interfaces.
- E-5: an old client reads `owner = null` on a field that has two owners. The deprecation note and the release notes say this.
- E-6: a "no owner" state set directly on a node takes priority over profile owners and parent owners.
- E-7: a profile or an object template has its own owners, separate from the owners it gives to nodes. A change to its own owners does not change the nodes that use it.
- E-8: when a profile is removed from a node, the node shows the owners of the next level in the order of D-6. A field that got owners from the profile goes to the next level of its own order in the same way.
- E-9: a branch-agnostic node keeps its owners on all branches, like its other data.
- E-10: only the Parent relationship and the hierarchy parent pass owners down. A site and the devices in it each keep their own owners, because other relationship kinds pass no owners.
- E-11: a node deleted on a branch loses its owners on the default branch at the merge. No owner data of the deleted node stays active.
- E-12: two branches set the first owners of the same relationship field of the same node. After both merges, the field has one owner state.
- E-13: a node changes kind, through a schema change or an object conversion. The node, its attributes and its relationship fields keep their owners.
- E-14: a schema change renames a field that has owners. The owners follow the field. A schema change removes a field. Its owners are removed.
- E-15: a field takes the owners of its node, and the node takes its owners from a profile. The field shows the origin "node" and its own node as origin node, not the profile ([eng, open points for the GraphQL shape][eng]).
- E-16: a node has more parents above it than the depth limit of the walk to the parents. The option E prototype stops the walk at 16 parents, and then returns no inherited owner. No source sets the limit or the result (section "Open questions"). Not decided on 2026-11-16: the engineering review decides, and the value of 16 parents stays provisional (PD-3).

## Requirements *(mandatory)*

### Decisions that the requirements refer to

The numbers D-1 to D-11 are the numbers of the earlier phase 1 spec. The engineering design uses other numbers in some places. Each decision names its source.

- D-1: Infrahub reads inherited owners. It does not copy them. Only the node whose owners change records a change. Source: session of 2026-10-22.
- D-2: several owners per item. The `owner` field of today is deprecated. On read, it returns the own owner of the field if the field has exactly one, otherwise null. On write, it replaces the own owners of the field. Source: session of 2026-10-22, [eng, section 2][eng].
- D-3: owners pass down through two links only: the Parent relationship and the hierarchy parent. Own owners stop the read. If a node has both links, the Parent relationship wins. Source: session of 2026-10-22.
- D-4: only accounts and account groups can own. From the upgrade, Infrahub refuses any other kind as owner. The upgrade closes the owner edges from attributes to repositories and deletes nothing. The upgrade also closes the owner edges of links (D-9). A report before the upgrade lists those owners. Source: sessions of 2026-10-22 and 2026-10-27.
- D-5: nodes and fields have three owner states: inherit, own owners and no owner. In a mutation and in an object file: a key left out changes nothing, a list gives own owners, `[]` gives no owner, and `null` gives inherit. Source: session of 2026-10-22, [eng, section 2][eng].
- D-6: Infrahub reads the owners that a profile gives through the profile. The order of owners for a node: its own state, then its profiles by priority, then its object template, then its parent. The history of the profile records a change, not the history of each node. Decision of 2026-11-16: this is enough for audits, and D-6 stays. Source: session of 2026-10-22, [eng, section 1][eng].
- D-7: object templates copy owners at creation. The copy keeps the origin "template" and the template as origin node. A profile replaces these owners. A direct change replaces both. Later changes to the template do not reach existing nodes. Source: session of 2026-10-22.
- D-8: the owners of a relationship field belong to the node, with one owner state per field. They exist when the field has no peers, and they apply to all links of the field. Source: session of 2026-10-22, [eng, section 6][eng].
- D-9: links have no owners. The upgrade closes the `HAS_OWNER` edges from relationship vertices on every branch and deletes nothing. `properties { owner }` on links is deprecated and gives `null`, and a write of a link owner is refused. The `source` of each link does not change. Source: session of 2026-12-01, which replaces the decision of 2026-10-22 that kept the owners of links as data.
- D-10: sources are on nodes, and, since 2026-11-30, on each attribute and relationship field as a list that users set. The single `source` of an attribute is deprecated for clients: since 2026-12-01, the list is its plural. Since 2026-12-10, profiles and object templates give sources, and a profile that sets a value sets the list to the sources that it gives, then itself (FR-054). Since 2026-12-11, each attribute and relationship field has three source states: inherit the sources of its node, own sources, or no source (FR-055). A node does not inherit sources. `properties { source }` of links does not change. Anyone with update permission on the kind can change sources. Source: session of 2026-10-22, sessions of 2026-11-30, 2026-12-01, 2026-12-10 and 2026-12-11.
- D-11: a read of owners and sources needs no view permission on accounts or account groups, as for `owner` today. Source: session of 2026-10-22, [eng, section 2][eng].
- D-12: Infrahub does not restrict view by owner or by field. Source: scope change of 2026-11-02.
- D-13: the check of Infrahub Enterprise runs inside the mutation, through a Community change check. Changes that follow from the change of a user do not call it. Source: session of 2026-10-27 (H-2).
- D-14: Community defines the "applies to" setting, the action for changing owners and the global permission to manage ownership. Community refuses to save them, and gives no right to a permission that has them. Source: session of 2026-10-27 (H-10).
- D-15: the account group tree counts behind a setting, off by default, in Community. Source: session of 2026-10-27 (H-17).

### Functional Requirements

The names of fields, filters and object file keys in this section follow the [engineering design, section 2][eng]. Product did not sign off on the GraphQL shape. An API review with the frontend and SDK maintainers fixes the names before the SDK change.

#### Store and apply owners

- **FR-001**: Infrahub MUST store several own owners per node, per attribute and per relationship field, separately on each branch.
  - Check: set two owners on a branch. The default branch shows none. After the merge, it shows both.
- **FR-002**: Each node, attribute and relationship field MUST have one of three owner states: inherit, own owners or no owner (D-5).
  - Check: set each state on a node and on a field, and read it back.
- **FR-003**: Infrahub MUST accept only an account or an account group as owner. It MUST refuse the whole mutation, and change nothing, when an owner is not found, is of another kind, is of an unknown kind, has neither an ID nor a kind with an HFID, or has an HFID of the wrong length ([eng, "Errors when an owner is not valid"][eng]).
  - Check: one test for each of the five cases. A repository given as owner is refused.
- **FR-004**: Infrahub MUST resolve the owners of a node in the order of D-6, through the links of D-3.
  - Check: one test for each level of the order, and one for a node with both a Parent relationship and a hierarchy parent.
- **FR-005**: Infrahub MUST resolve the owners of a field in this order: the own state of the field, the owners that its profiles give to the field by profile priority, the owners that its object template gave to the field, then the owners of its node.
  - Check: one test for each level of the order.
- **FR-006**: When the owners of a node or the owners that a profile gives change, only that node or profile MUST record the change. The nodes that inherit MUST show the new owners at the next read (D-1).
  - Check: change the owners of a device. The diff lists one node, and the interfaces show the new owners.
- **FR-007**: The owners of a relationship field MUST belong to the node, MUST exist when the field has no peers, and MUST apply to all links of the field (D-8). Links MUST have no owners (D-9).
  - Check: set owners on a relationship without peers, add peers, and read the `ownership` of the relationship and `properties { owner }` on the links, which is `null`.
- **FR-008**: A deleted owner MUST show as deleted and MUST NOT count as an owner. This MUST hold when the owner is deleted on the default branch, and when it is deleted on a branch that is then merged ([eng, section 2][eng]).
  - Check: delete an account group on a branch, merge, and read a node that it owned. The node shows "deleted owner" and matches the "no owner" filter.
- **FR-009**: A query that does not request owners and does not filter by owner MUST NOT read owners.
  - Check: a query benchmark shows the same plan and time as before.

#### Read and set owners through the API

- **FR-010**: Users MUST be able to read an `ownership` block on a node, on each attribute and on each relationship field. The block MUST give the state (`OWNERS`, `NO_OWNER`, `INHERIT`), the origin (`SELF`, `PROFILE`, `TEMPLATE`, `PARENT`, `OBJECT`), the origin node, and the owners that apply. The origin node and each owner MUST give their ID, kind, display label and HFID. Each owner MUST say whether it is deleted.
  - Check: the examples of [eng, section 2][eng] return the documented responses.
- **FR-011**: Infrahub MUST return the `ownership` block of a relationship also when the relationship has no peer. For a relationship with several peers, it MUST read the owners of the field once, not once for each peer. When a query asks only for the `ownership` of a relationship, Infrahub MUST NOT read the peers.
  - Check: count the database queries of a page of 50 devices with the `ownership` of `interfaces`.
- **FR-012**: On a profile or an object template, users MUST be able to read the owners that it gives to its nodes and to each field of its nodes, separately from its own owners (E-7).
  - Check: read `target_ownership` and `target_field_ownership` on a profile that gives owners to its nodes and to one field.
  - Decision of 2026-11-26: `target_field_ownership(fields:)` refuses a name that is not an attribute or a relationship of the nodes, with an error that names the field.
- **FR-013**: Users MUST be able to set owners in the create, update and upsert mutations, with the values of D-5: on the node in `node_metadata`, on an attribute next to its value, on a relationship field in its input next to the peers, and, on a profile or an object template, the owners that it gives. A mutation MUST accept each owner by ID, or by HFID with the kind. Since 2026-11-30, `node_metadata` has no `field_owners` input, and the relationship input is an object with the peers and the owners (breaking change in one release; the peer keys are `peer` and `peers`).
  - Check: the mutation examples of [eng, section 2][eng].
- **FR-014**: The `owner` field of today on attributes MUST return the own owner of the field when the field has exactly one own owner, and null in all other cases. A write to it MUST replace the own owners of the field. The field MUST be marked as deprecated (D-2).
  - Check: read and write the field on attributes with zero, one and two own owners.
- **FR-015**: Existing queries that read `owner` on attributes MUST return the same results as before for existing data. `properties { owner }` on links MUST be deprecated and MUST return `null`. A write of a link owner MUST be refused with an error that points to `owners` on the relationship input (D-9).
  - Check: the existing tests of attribute owners pass without changes. A test reads `properties { owner }` on links and writes a link owner.
- **FR-016**: Users MUST be able to read the owners and sources of a node without view permission on accounts or account groups (D-11).
  - Check: a user without that permission reads the owners and sources of a node.
- **FR-017**: Infrahub MUST give one read of the owners that apply to many nodes and fields at one time, so that a page of a list, and a check of Infrahub Enterprise, each run a fixed number of owner queries.
  - Check: the number of owner queries for a page of 50 and for a page of 500 is the same.

#### Find nodes by owner

- **FR-018**: Users MUST be able to filter list queries by one or more owners, in GraphQL. A node matches if any of the owners that apply to it matches, own or inherited. The filter takes IDs.
  - Check: filter interfaces by the owner of their device.
- **FR-019**: Users MUST be able to filter for nodes with no active owner. The filter MUST return the nodes without owners and the nodes whose owners are all deleted.
  - Check: delete an account group. Its nodes match the filter.
- **FR-020**: Infrahub MUST apply the owner and source filters before pagination.
  - Check: the count and the pages are correct on the reference data set.

#### Requirement numbers that this spec does not use

- FR-021 to FR-024 and FR-050 are not used. They held frontend changes, which are not part of this spec (section "Out of scope"). The other numbers do not change, so earlier references stay valid.

#### Owners from profiles, object templates and object files

- **FR-025**: A profile MUST be able to give owners to its nodes and to single fields of its nodes. Infrahub MUST read these owners through the profile, by profile priority (D-6).
  - Check: user story 2, scenarios 1, 8 and 9. User story 3, scenario 9.
- **FR-026**: When a node is created from an object template, Infrahub MUST copy the owners that the template gives to the node and to its fields, and the owners that each subtemplate gives to its component. The copy MUST keep the origin "template". Later changes to the template MUST NOT change existing nodes (D-7).
  - Check: create a device from a template with interface subtemplates, change the owners of the template, and read the device, its fields and its interfaces.
- **FR-027**: The creation of a node from an object template MUST read the owners of the template and of its subtemplates a fixed number of times, not once for each component.
  - Check: the number of owner reads is the same for a template with 2 components and with 6 components.
- **FR-028**: Object files MUST set the owners and sources of a node under `node_metadata`, and the owners of a field on the field, with the values of D-5.
  - A plain name is an account group. An account uses the typed form `{kind, hfid}`. The SDK sends a plain name as the HFID of an account group, with its kind: `{kind, hfid}` (decision of 2026-12-02).
  - In a profile or an object template, `node_metadata` also sets the owners that it gives to its nodes. A field can carry owners without a value.
  - Check: load files with each form and compare the stored states.

#### Owners on branches

- **FR-029**: The diff of a branch and of a proposed change MUST include changes to owners and owner states on nodes and fields, and changes to the sources of nodes and, since 2026-11-30, of fields. Each change MUST give a readable field name and the owners added and removed, by display label. A deleted owner MUST be marked as deleted.
  - Check: add an owner on a branch. The diff query returns the display label of the added owner, not its UUID.
- **FR-030**: A merge and a rebase MUST carry the owners of nodes, of fields and of the sets that profiles and object templates give. Conflict detection MUST report a conflict when the default branch and another branch change the owner state of the same item, and the two changes cannot both apply. Decision of 2026-11-16 (PD-1): two changes cannot both apply when both sides change the owner state of the same item to different values. The diff compares the whole list of owners of the item.
  - Check: one scenario test for each of these cases, with a read on the branch, in the diff and on the default branch after the merge: owners set, an owner added, an owner removed, "no owner" set, a node deleted on the branch, a rebase after both sides changed the same owners, two branches merged one after the other, a profile changed on a branch, a parent changed on a branch.
- **FR-031**: The activity log MUST record changes to owners and sources, with the old and new values. The activity log query MUST return the owners by display label, resolved when the log is read.
  - Check: an event test, and a read of the activity log after a rename of the owner group.
- **FR-032**: When two writes of owners or sources on the same item run at the same time, Infrahub MUST keep one owner state for the item. The state MUST be the complete state of one of the writes, and never a mix of both.
  - On one branch, the writes MUST apply one after the other, so the state of the last write stays.
  - On two branches, the item MUST have one owner state after both merges. FR-030 says whether the second merge reports a conflict.
  - A mutation replaces the whole list of owners of an item (D-5), so two writes at the same time cannot both stay. "The state of the last write stays" was a proposal of this spec. Decision of 2026-11-16 (PD-2): a mutation that writes owners or sources takes a lock for the node, and the state of the last write stays. Decision of 2026-11-20, which replaces PD-2: the lock is a write lock in the database on the node vertex, which each write of the node takes; the mutation takes no lock of its own. Decision of 2026-12-08: only the writes of owners or sources take this lock, and an update that waits for it can fail ([provisional-decisions.md](provisional-decisions.md), "Decision of 2026-12-08").
  - Check: run two first writes of owners on one node at the same time, and merge two branches that each set the first owners of the same field.
- **FR-053**: A change of the owners or of the sources of a node MUST update the "updated at" and "updated by" metadata of that node, like a change of a value. The nodes that inherit MUST NOT get new metadata (D-1). This requirement was a proposal of this spec. Decision of 2026-11-16 (PD-4): the change updates the metadata of the changed node only.
  - Known limits of this phase, accepted with the decision: the metadata does not change for an owner change on a branch other than the default branch, and after a merge of an owner change alone.
  - Check: change only the owners of a device. Read `node_metadata { updated_at updated_by }` on the device and on one of its interfaces.

#### Node sources

- **FR-033**: Infrahub MUST store several sources per node, separately on each branch. A source can be an account, an account group, a repository, a resource pool, a profile or an object template. Users with update permission on the kind MUST be able to change them (D-10). A `sources` list that a user gives to a node MUST NOT hold a profile, unless the list is the list that a profile of the node gives to the node (session of 2026-12-17).
  - Check: set two sources on a branch. The default branch shows none. After the merge, it shows both.
- **FR-034**: Users MUST be able to filter list queries by one or more sources, in GraphQL. A node matches if any of its sources matches.
  - Check: the filter on the source `cmdb-sync` returns 2,000 devices with the correct count.
- **FR-035**: Users MUST be able to set and read a list of sources on each attribute and each relationship field, in the input of the field and in a `sources` field of the field, with the same kinds of sources as FR-033. A key left out changes nothing, a list gives own sources, `[]` gives no source, and `null` gives inherit (FR-055). Until FR-055 is done, a mutation that gives `null` MUST be refused (session of 2026-12-14). The single `source` of an attribute MUST be marked as deprecated, and MUST accept any node, as before (session of 2026-12-14). It MUST give the number pool that tracks the value of the attribute when there is one. Otherwise it MUST give the source when the own list of the attribute holds exactly one, else `null`, also when the attribute inherits (FR-055). A write of `source` MUST replace the list with that one source. The `sources` of an attribute that a number pool tracks MUST start with that pool, then the own sources, and a stored source that is the same pool MUST be listed once. The pool is not stored, so a write of `sources` does not remove it, and the `<attribute>__source__id` filter, the diff and the activity log do not show it (session of 2026-12-15). A profile that sets a value MUST set the list to the sources that it gives there, then the profile (FR-054). A `sources` list that a user gives to an attribute MUST NOT hold a profile, unless that profile sets the value in the same write and the list is the list that the profile gives (session of 2026-12-17). The sources of a relationship MUST belong to the whole relationship field, not to each peer, and a relationship field with no peers MUST accept sources, as it accepts owners (session of 2026-12-01). `properties { source }` of links MUST stay as it is today (D-10).
  - Check: set two sources on an attribute and on a relationship field without peers, read them, then clear them. When a profile gives no source, the `source` of an attribute whose value it sets still gives the profile.
- **FR-054**: A profile and an object template MUST be able to give sources to the node, to its attributes and to its relationships. The holder MUST hold the given sources, then the profile or the template. A profile or an object template MUST NOT become an owner (D-4). Infrahub MUST store these sources on each holder and apply them as PD-11 to PD-17 in [provisional-decisions.md](provisional-decisions.md) say (session of 2026-12-10). Users MUST be able to set these sources with `target_sources` and `target_field_sources` in `node_metadata`, and read them with `target_sources` and `target_field_sources(fields:)` (session of 2026-12-11). A given source MUST NOT be a profile, because a node reads an attribute whose sources hold a profile as set by that profile (session of 2026-12-17). A change of the given sources is an update of the profile or the object template, as a change of the sources of a node (D-10, session of 2026-12-18).
  - Check: user story 4, scenarios 7 and 8. Then remove the profile from the device: the `description` of the device holds no source.
- **FR-055**: Each attribute and each relationship field MUST have one of three source states: inherit the sources of its node (the default), its own sources, or no source. Own sources replace the sources of the node. A field in the inherit state MUST show the sources of its node. A node MUST NOT inherit sources from its parent. In a mutation and in an object file, a key left out changes nothing, a list gives own sources, `[]` gives no source, and `null` gives inherit, as for owners (D-5, PD-20). The node source filter (FR-034) and the `<attribute>__source__id` filter MUST keep matching only the sources stored on the node or on the attribute ([design, section 7.2][design]). At the upgrade, attributes and relationship fields without a source MUST start in the inherit state (session of 2026-12-11).
  - Check: user story 4, scenarios 9 and 10, and user story 5, scenario 9.

#### Upgrade and schema changes

- **FR-036**: From the time of the upgrade, Infrahub MUST refuse repositories as owners. The upgrade MUST close the owner edges from attributes to repositories and delete no data, so queries at a time before the upgrade still show the repositories as owners. The upgrade MUST close the owner edges of links in the same way, on every branch (D-9).
  - Check: a migration test on a fixture with repository owners, account group owners, attributes without owners, and links with owners.
- **FR-037**: After the upgrade, each existing attribute owner MUST read as the own state with that one owner, on the branch where it was written. An attribute without an owner MUST read as inherit.
  - Check: user story 5, scenarios 3 to 5.
- **FR-038**: A report available before the upgrade MUST list the repository owners, the relationships whose links have owners, and the values with `is_protected` set.
  - Check: run the report on a fixture that contains each case.
- **FR-039**: `is_protected` of attributes, its filter and its input, and `is_protected` of links and its input `_relation__is_protected`, MUST be marked as deprecated. Their behaviour MUST NOT change.
  - Check: a test of the schema and of the existing behaviour.
- **FR-040**: The owners of a node, of its attributes and of its relationship fields MUST follow the node when its kind changes, through a schema change or an object conversion. The owners that a profile or an object template gives MUST follow it in the same way.
  - Check: change the kind of a node whose node owners and `interfaces` field owners include the same account group. Both owner states are complete after the change.
- **FR-041**: The owners of a field MUST follow the field when a schema change renames it, and MUST be removed when a schema change removes it. This covers the own owners of the field on each node, and the owners that profiles and object templates give to the field.
  - Check: rename and remove an attribute and a relationship that have owners, on the default branch and on a branch that is then merged.

#### Extension points for Infrahub Enterprise

- **FR-042**: Infrahub Community MUST define one change check that the create, update, upsert and delete mutations, and the mutations that add and remove relationship peers, call inside their transaction. The call MUST come when the mutation knows the nodes, the action and the fields that change, both ends of each link included, and before the transaction commits (D-13).
  - Check: a test implementation records the calls of each mutation kind, with a change made from the peer side.
- **FR-043**: The Community implementation of the change check MUST allow everything that the permissions of today allow, and MUST NOT read owners.
  - Check: count the database queries of a mutation before and after this work. User story 6, scenario 1.
- **FR-044**: The change check MUST receive, for a create, the node with the owners that apply after the creation. For a delete, it MUST receive every node that the cascade removes. For a change of parent, it MUST receive the old and the new parent.
  - Check: user story 6, scenarios 6 and 7.
- **FR-045**: When the change check refuses, the mutation MUST write nothing. The response MUST list every refused node, field or side of a link of one call of the change check at once, with the reason that the check gave for each. A mutation that calls the change check more than once stops at the first call that refuses, so the response does not list the refusals of the later calls. Other mutations of the same request MUST still run. An object file load MUST stop at the refused node.
  - Check: user story 6, scenarios 2 to 4.
- **FR-046**: Changes that follow from the change of a user MUST NOT call the change check: profile values applied to nodes, computed attributes, the components that an object template creates, resource pool allocations, and merges (D-13).
  - Check: user story 6, scenario 8. A device template with 48 interfaces creates all of them with one call.
- **FR-047**: Object permissions MUST have an "applies to" setting with three values: all nodes, owned nodes, nodes without owners. "All nodes" MUST be the default, and existing permissions MUST get it. Infrahub MUST also define an action for changing owners, which the `any` action does not include, and a global permission to manage ownership (D-14).
  - Check: an upgrade test, and the existing permission tests pass without changes.
- **FR-048**: Infrahub Community MUST refuse to save an object permission whose "applies to" is not "all nodes", or whose action is the action for changing owners, and MUST refuse to save the global permission to manage ownership. This refusal applies to a permission that allows and to a permission that denies. The message MUST say that the value needs Infrahub Enterprise. If such a permission exists in the database, Infrahub Community MUST give it no right (D-14).
  - Check: user story 6, scenarios 9 and 10.
- **FR-049**: Users MUST be able to ask, in a list or a detail query, what they can do to each node (update, delete, change owners) and to each field (update). The answer MUST come from the same decision as the change check. In Infrahub Community, the answer MUST be the decision for the kind, as today.
  - Check: user story 6, scenario 11. For each case, the reported value matches the result of the mutation.

#### Account group tree

- **FR-051**: With the group tree setting on, a member of a subgroup MUST count as a member of every group above it, for roles and for owners. Membership MUST count downward only. With the setting off, which is the default, Infrahub MUST follow direct membership only, as today (D-15).
  - Check: user story 7, scenarios 1 to 3. The existing permission tests pass with groups that have parents.
- **FR-052**: A report MUST list the users who would gain roles through parent groups, before an administrator turns the setting on.
  - Check: a fixture with a parent group that has a role.

### Storage constraint: option E

This section is a constraint for the plan. It comes from the request to write one spec for each storage option of the [engineering design, section 6][eng]. The grilling session of 2026-11-04 worked out how option E stores each case. The team chose option E on 2026-11-16. The backend team named the vertex of sets `LineageSet` on 2026-12-01.

#### How option E stores owners

- Each owner of a node is one `HAS_OWNER` edge from the node vertex to the owner. Today, only attribute vertices and relationship vertices have this edge.
- Each owner of an attribute is one `HAS_OWNER` edge from the attribute vertex. The owner edge that an attribute has today is one of them.
- Each other set of owners is a `LineageSet` vertex (named `OwnerSet` before 2026-12-01), with one `HAS_OWNER` edge to each owner:
  - the owners and the sources of a relationship of a node: a `HAS_LINEAGE_SET` edge from the node. The sources are `HAS_SOURCE` edges from the `LineageSet` (decision of 2026-12-01)
  - the owners that a profile or an object template gives to its nodes, or to one field of its nodes: a `HAS_TARGET_LINEAGE_SET` edge from the profile or template
- The own owners of a profile or an object template stay separate, as `HAS_OWNER` edges from its vertex. Two edge types keep the sets of its own fields apart from the sets that it gives, also when both have the same key.
- A `LineageSet` vertex has a key:
  - for a relationship field: the identifier and the direction of the relationship
  - for an attribute that a profile or template gives owners to: the name of the attribute
  - for the set that a profile or template gives to its nodes: no key
- Infrahub creates a `LineageSet` vertex at the first owner or the first "no owner" of the set, or at the first source of a relationship. Since 2026-12-11, also at the first "no source" of a relationship (PD-19). A write first reuses a vertex with the same key under the same node, created by any branch. When the set goes back to inherit, its edges close and the vertex stays.
- The active edges of the node, attribute or `LineageSet` vertex give the state:
  - no edge: inherit
  - only a `HAS_OWNER` edge to the shared `NoOwner` vertex: no owner. Decision of 2026-11-27: this was a separate `HAS_NO_OWNER` edge type before.
  - at least one `HAS_OWNER` edge to an owner: those owners. They win over an edge to `NoOwner` that a merge leaves active.
- A `HAS_OWNER_SOURCE` edge, from the vertex that holds the owners to the template, marks the owners copied from an object template. A write closes the mark when a user changes those owners. The delete of the template, and the merge of a branch that deletes it, close the mark. The copied owners stay.
- Links have no owners. The upgrade closes the `HAS_OWNER` edge of each relationship vertex. The `HAS_SOURCE` edge of each link does not change (D-9).
- No edge needs a property, and no two owner edges from a node vertex end at the same vertex.
- Node sources break this rule for edges of different types (FR-033). Two cases are known:
  - an account group that is an owner and a source of the same node: a `HAS_OWNER` edge and a `HAS_SOURCE` edge end at the group
  - a template that is the origin of the owners and a source of the same node: a `HAS_OWNER_SOURCE` edge and a `HAS_SOURCE` edge end at the template
- On the data of the benchmark of 2026-11-09, option E added 283,756 edges and 7,248 vertices.

#### What option E needs to meet the requirements

- FR-037: an attribute that has an owner today is already in the own state, so the state needs no migration. One step is needed: today a branch can write an owner on an attribute that has another owner on the default branch, and a read of several owner edges returns both. The prototype has an upgrade step that hides the owner that the branch replaced.
- FR-008: when a branch deletes an owner group, the merge closes the owner edges to it today. The merge must keep these owner edges, as a delete on the default branch does. It still closes the source edges.
- FR-040: the kind migration must copy the new edge types (`HAS_LINEAGE_SET`, `HAS_TARGET_LINEAGE_SET`, `HAS_OWNER_SOURCE`) and the outgoing `HAS_OWNER` and `HAS_SOURCE` edges of a node. Today, the migration:
  - copies only the latest edge between the node and each other vertex, of any type. With node sources, two edges of different types can end at the same vertex, so the migration must keep one edge for each edge type.
  - copies `HAS_OWNER` and `HAS_SOURCE` edges only when they end at the node, so it must also copy the edges that start at the node.
  - needs no copy of edge properties, because no edge of option E has one.
- FR-041: the key of a relationship field is the identifier and the direction, and the schema does not allow an update of the identifier. So a rename of a relationship field needs no migration. The attribute rename and removal migrations must close the sets that profiles and templates give to that attribute. For a rename, a set with the new name gets the owners on the branch of the migration, because the key of a set is a vertex property that all branches share. The relationship removal migration must close the sets of the removed relationship.
- FR-029 and FR-030: the diff and the merge do not read edges from the node vertex today. They must read the `LineageSet` vertices, the new edge types and the owner edges of the node vertex. When a branch deletes a node, the merge must also close the outgoing owner edges of the node and the edges of its `LineageSet` vertices.
- FR-014 and FR-029: three readers take the latest `HAS_OWNER` edge of an attribute: the `owner` field of today, the diff labels and the changelog. Each one must handle several owners.
- FR-030: the diff query must use one pattern for each edge type. In the form of the prototype, it reads every node and attribute vertex (1,737 ms against 33 ms in the benchmark of 2026-11-09). `HAS_NO_OWNER` has no index on the branch, so the tuned query still reads more than the query of option B (27.9 ms against 14.3 ms). An index on the branch of `HAS_NO_OWNER` was not measured. Decision of 2026-11-27: "no owner" is a `HAS_OWNER` edge to `NoOwner`, so the diff query reads it through `owner_branch`, and the index on `HAS_NO_OWNER(branch)` is removed. Nobody measured the diff query after this change.
- FR-032: two branches can create two `LineageSet` vertices for the same key at the same moment. Decision of 2026-11-16 (PD-5): two branches reuse the same `LineageSet` vertex, through the lock for the node of FR-032. Decision of 2026-12-09: the owner queries take no lock, so two writes at the same time can create two sets for one key, and FR-032 does not hold for them ([provisional-decisions.md](provisional-decisions.md), "Decision of 2026-12-09").

#### What the benchmarks measured for option E

- Benchmark of 2026-11-09, plain Cypher on a copy of a stack with 10,004 devices and 480,009 interfaces, 5 rounds:
  - Most reads cost the same as with option B, within 8%.
  - Stored owners of 50 devices: 3.9 ms. Owners that apply to 50 interfaces: 22.1 ms. Owners that apply to one interface: 3.3 ms.
  - Owner filter on all devices: 1.4 s. Owner filter on all interfaces: 19.2 s.
  - Find the nodes with the own owner of one group: 15.3 ms, against 21.1 ms for option B.
  - Diff of the owner changes on a branch, with one pattern for each edge type and an index hint: 27.9 ms, against 14.3 ms for option B.
  - Writes: 1.2 to 2.4 ms for each call. A change of owners on a branch and the close of the owner edges of a deleted node are 0.2 to 0.3 ms faster than with option B.
  - Reads that do not ask for owners cost the same as before.
- Run of the prototype through GraphQL on a live stack with 200,000 interfaces (2026-11-05):
  - A page of 50 interfaces: 203 ms without owners, 238 ms with node owners, 254 ms with node and field owners.
  - A count with the owner filter: 6.7 s, against 0.7 s without the filter.
  - 10,000 owner changes on a branch: 20.5 s to write, 23.4 s for the diff, 30.1 s for the merge.
- Not measured: the kind migration, concurrent writes, and a build without the ownership code for comparison.

#### What the prototype of option E holds

A local prototype exists on the dev VM (section "Earlier work on the dev VM"). It is not committed.

- Built: the storage, the read and the write of owners through GraphQL with the shape of 2026-11-09, inherited owners, owners from profiles and object templates, the owner filter in the database, the diff and the merge of owner changes, the upgrade step, and the migrations for an attribute rename and removal.
- Not built: the UI, node sources, object files, the extension points for Infrahub Enterprise, the "applies to" setting and the group tree setting.
- Verified by tests: the merge of owners set, added and removed, of "no owner", of a node deleted on a branch and of an owner group deleted on a branch. The diff for each holder. A conflict between the default branch and a branch. Owners from a template at creation, components included. A profile added to a node. A parent changed on a branch.
- Not verified: a rebase after both sides changed the same owners, a proposed change, two branches merged one after the other, a profile changed or removed after nodes use it, a profile or a template changed on a branch and then merged, a node kind change, and upsert mutations with owners.

#### Open points of option E

The engineering design lists these points for option E:

- How many code paths read the latest `HAS_OWNER` edge of an attribute. Three are known.
- Whether the stored schema keeps a generated identifier when a kind is renamed, and what happens when the direction of a relationship changes.
- How a write stops two branches from creating two `LineageSet` vertices for the same key at the same moment.
- What the merge does when two branches leave two active edges between the same two vertices.
- What the `owner` field of today returns when its owner node is deleted.
- The form of the diff query, and whether an index on the branch of `HAS_NO_OWNER` brings the diff query to the cost of option B. Decision of 2026-11-27: "no owner" is a `HAS_OWNER` edge to `NoOwner`, so the diff query reads it through `owner_branch`, and the index on `HAS_NO_OWNER(branch)` is removed. Nobody measured the diff query after this change.
- The names of the labels and of the edge types.
  - Answer of 2026-12-01 for the vertex of sets: `LineageSet`, with `HAS_LINEAGE_SET` and `HAS_TARGET_LINEAGE_SET`. No decision names the other labels and edge types. Pull request 1 uses `NoOwner` and `HAS_OWNER_SOURCE`.

### Key Entities *(include if feature involves data)*

- Owner: an existing account or account group. Repositories can no longer own. Today repositories can also own ([design, section 4][design]).
- Owners that apply: the owners that Infrahub resolves for a node or a field, in the order of D-6. They are own owners or inherited owners. Deleted owners do not count.
- Owner state of a node (new): inherit, own owners or no owner.
- Owner state of a field (existing for attributes, new for relationship fields): the same three states. The owners of a relationship field belong to the node, with one state per field (D-8).
- Origin: where the owners that apply come from: the item itself, a profile, an object template, a parent, or the node of the field. The origin node is the node that holds them.
- Node source (new): a list. A source can be an account, an account group, a repository, a resource pool, a profile or an object template.
- Field source (new on 2026-11-30): a list on each attribute and each relationship field, with the same kinds as a node source, and no state. Since 2026-12-11, three states: inherit the sources of the node, own sources, or no source (FR-055). The list is the plural of the single `source` of an attribute (session of 2026-12-01).
- Profile and object template (existing): each gives owners to nodes and to the fields of nodes, and keeps its own owners.
- Link owner (existing before the upgrade): the owner of one relationship link. The upgrade closes it, and links have no owners after the upgrade (D-9).
- Change check (new): the place in a mutation where Infrahub Enterprise decides if the change is allowed. In Community, it allows what is allowed today.
- "Applies to" setting (new): a setting on an object permission. In Community, only "all nodes" is valid.

## Success Criteria *(mandatory)*

### Reference data set

- 10,000 devices with 48 interfaces each
- A location hierarchy 5 levels deep
- 50 account groups that own nodes

Product confirms the reference data set and the numbers below before step 1 is merged ([eng, section 5][eng], which is empty). Until then, the plan and the spike use them.

### Measurable Outcomes

"Today" means the same operation on the same data set before this work.

- **SC-001**: A list query without owners in its fields or filters takes at most 5% longer than today.
- **SC-002**: Create, update and delete, object file loads and generator runs take at most 5% longer than today, for a customer who does not use owners.
- **SC-003**: The owner filter on interfaces returns the first page of 50, with the correct count, in under 2 seconds.
  - Not met today with either storage option: about 19 seconds for 480,000 interfaces in plain Cypher (benchmark of 2026-11-09), and about 6.7 seconds for 200,000 interfaces through GraphQL on the option E prototype. Most of the cost is the walk up to the parents and to the profiles, not the owner storage. See "Open questions".
  - Full-size run of 2026-11-14 on this storage ([measurements.md](measurements.md), "Success criteria"): met for a filter that matches up to 59,900 interfaces, not met for 101,462 or more.
  - Decision of 2026-11-16 (PD-8): the filter stays as built, with no index of the owners that apply. This limit is accepted for this phase.
- **SC-004**: The "no owner" filter on devices returns the first page, with the correct count, in under 2 seconds.
- **SC-005**: After a change of owners on a device or a profile, the next read of every node that inherits from it shows the new owners.
- **SC-006**: A page of 50 nodes with their owners takes at most 100 ms longer than the same page without owners.
  - This limit is a proposal of this spec. No source sets it. The option E prototype measured 35 to 50 ms through GraphQL.
- **SC-007**: After the upgrade, 100% of the existing permission tests pass without changes, and every existing role gives the same results.
- **SC-008**: On Infrahub Community, a mutation takes at most 5% longer than today because of the change check. Source: the limit that the session of 2026-10-27 set for users whose permissions apply to all nodes.

The spike measures two limits for Infrahub Enterprise on this storage:

- **SC-009**: The owner check adds at most 10% to a mutation on one interface at depth 6.
- **SC-010**: A generator run over 10,000 owned nodes takes at most 10% longer than today.

## Assumptions

- Account groups exist in Infrahub before files refer to them by name.
- Hierarchies are at most 6 levels deep. The spike checks this on real schemas.
- Most nodes use 0 to 2 profiles.
- New nodes get no default owner. Templates and profiles give owners.
- A branch-agnostic node keeps its owners on all branches, like its other data.
- No node has owners or sources before the upgrade.
- The owner and source filters are part of Infrahub Community (Q-23, decision of 2026-11-16).
- Infrahub does not limit the number of owners of one item. A reviewer asked about a limit and pagination ([eng, comment of 2026-11-09][eng]).
- Generators and repository imports run with the account of the task worker, as today.

## Out of scope

- The checks of Infrahub Enterprise: which permissions count for an owned node, their ranking, who can change owners, the check of a cascading delete, the role preset, and the queries that explain a decision.
- Any restriction of view by owner or by field (D-12).
- All frontend changes (decision of 2026-11-10). It is not decided where they are specified. The earlier sources name these changes:
  - the owners of a node and of each field on the detail view, with the origin of each owner
  - owners and sources columns in list views, and the owner and source filters in list views
  - the owner state of a node and of single fields in the create and edit forms
  - bulk actions on the owners of selected nodes in list views, with a warning before a node stops inheriting (session of 2026-10-27)
  - the display of owner and source changes in the proposed change diff and in the activity log
  - disabled items for what the user cannot change, with the reason on hover, in place of `is_protected` in the edit form
- Source states on nodes, and sources that a node inherits from its parent. Several sources on each attribute and relationship are in scope since 2026-11-30 (FR-035). Sources from profiles and object templates are in scope since 2026-12-10 (FR-054). The three source states of attributes and relationship fields, with the sources of their node, are in scope since 2026-12-11 (FR-055).
- The changes to the Python SDK and to the frontend that the new relationship input needs. They are separate tickets. The server change ships in the same release as these changes, or after them.
- Filters on the owners of single fields, apart from the existing `<attribute>__owner__id`. Sorts by owner or by source.
- A group tree built from the identity provider. Sign-in creates groups with no parent.
- Removal of group memberships at sign-in when a user leaves a group in the directory.
- Approvers derived from owners, data constraints, and profiles attached automatically ([INFP-342][INFP-342]).
- Two gaps in the view checks of today, found during the sessions. They do not depend on owners and need separate issues: some REST endpoints check authentication only, and a query on a generic checks view on the generic only.

## Open questions

### Decisions that product owes

- Which edition gets the owner and source filters (FR-018, FR-019, FR-034), and the refusals that name the field, the missing permission and the owners ([design, Q-23][design]). If the filters go to Enterprise, they need an extension point, and user story 1 changes for Community.
  - Answer of 2026-11-16: the owner and source filters are in Community.
- Whether one change in the history of the profile is enough for audits (D-6). The recommendation of 2026-10-27: keep D-6, and link the origin "profile" to the activity log of the profile.
  - Answer of 2026-11-16: D-6 stays.
- The reference data set and the numbers of the success criteria.
  - Answer of 2026-11-16: the reference data set is the one of this spec (section "Reference data set"). For SC-003, the limit of the owner filter is accepted for this phase (PD-8).
- Whether the `ownership` block must give the profile as origin node for a field whose node takes its owners from a profile (E-15).
  - Answer of 2026-11-16: E-15 stays as written. The field shows its own node as origin node. The API gives the origin value `OBJECT`.
  - Answer of 2026-11-26: the origin value is `NODE`, as in the engineering design that product approved on 2026-11-19. The origin node stays the node of the field.
  - Answer of 2026-11-30, from product: the origin value is `OBJECT`. The API does not use "NODE" for this origin. The origin node stays the node of the field.

- The names of the peer keys of the new relationship input (session of 2026-11-30).
  - Answer of 2026-11-30, from product: `peer` and `peers` are the preferred names. Other team members give their input first.
  - Answer of 2026-12-01: the team confirmed `peer` and `peers`, as proposed.
  - Answer of 2026-11-30, from product: the new input replaces the current input in one release.
- The inputs of profiles and object templates (`target_owners`, `target_field_owners`, `target_field_ownership`): a separate review of these inputs (session of 2026-11-30). Pending. Since 2026-12-10, the review also covers the inputs for the sources that profiles and object templates give (FR-054). Since 2026-12-11, the inputs for these sources are `target_sources` and `target_field_sources`, next to the owner inputs. The review can still move all of them.
- The rules for the sources that profiles and object templates give: the provisional values PD-11 to PD-17 (session of 2026-12-10). Pending.
- The rules for the source states of attributes and relationship fields: the provisional values PD-18 to PD-20 (session of 2026-12-11). Pending. Also not decided: how the API gives the state and the origin of the sources of a field, which changes the GraphQL schema, and the pull request and the release of this work.

The maintainer gave these four answers on 2026-11-16. They confirm the values of PD-7 in [provisional-decisions.md](provisional-decisions.md) ("Decisions of 2026-11-16").

### Questions for engineering

- Which storage option the team builds: B or E. See "Storage constraint" in both specs.
  - Decided on 2026-11-16: option E ([provisional-decisions.md](provisional-decisions.md), "Storage decision of 2026-11-16").
- How the owner filter meets SC-003 on the largest kinds. The session of 2026-10-22 named a fallback: an internal index of the owners that apply, which is not branch data.
  - Decision of 2026-11-16 (PD-8): no index is built. The filter does not meet SC-003 above about 60,000 matches, and this limit is accepted for this phase.
- Which pairs of owner changes on the default branch and on another branch conflict (FR-030). Two rules exist. They give different results when two branches change different owners of the same node:
  - The engineering design expects no conflict, because each owner is a separate edge. This was not tested.
  - The option E prototype compares the whole list of owners of an item, so it reports a conflict.
  - Decision of 2026-11-16 (PD-1): the second rule applies. The diff compares the whole list of owners of each item.
- The result of two writes of owners on the same item at the same time (FR-032). This spec proposes that the state of the last write stays.
  - Decision of 2026-11-16 (PD-2): a lock for the node, and the state of the last write stays.
- The depth limit of the walk to the parents, and the result for a node beyond the limit (E-16).
  - Not decided. The engineering review decides. The value of 16 parents stays provisional (PD-3).
- Whether a change of owners or sources updates the "updated at" and "updated by" metadata of the node (FR-053).
  - Decision of 2026-11-16 (PD-4): yes, for the changed node only.
- The names of the fields, filters and object file keys. Open points of the GraphQL shape ([eng, section 2][eng]): the field name in the error messages is not the same for all errors, and the mutation output has no `node_metadata`.
  - Decision of 2026-11-16 (PD-6): the names are those of the two contract files, plus the field `name` on `MetadataNodeInput`.
  - Decision of 2026-12-02: `MetadataNodeInput` has no field `name`.
- A reviewer proposed generated fields on profiles and templates for the owners that they give, like the fields for resource pools ([eng, comment of 2026-11-03][eng]).
- A reviewer noted that a profile replaces the source of a template on an attribute today, so the read of both origins can need several sources ([eng, comment of 2026-11-09][eng]).
- How the list of sources of an attribute is stored apart from its single `source`, which already uses a `HAS_SOURCE` edge from the attribute vertex, and where the sources of a relationship field are stored (session of 2026-11-30). The plan decides.
  - Answer of 2026-12-01: the list is not apart from the single `source`. An attribute holds several `HAS_SOURCE` edges ([plan.md](plan.md), "Changes of 2026-11-30 and 2026-12-01").
  - Answer of 2026-12-01: the backend team chose the vertex that already holds the owners of the relationship, and renamed it from `OwnerSet` to `LineageSet`. The other option was a new vertex for each relationship of each node, between the node and its links.

The maintainer decided FR-030, FR-032 and FR-053 on 2026-11-16 ([provisional-decisions.md](provisional-decisions.md), "Decisions of 2026-11-16"). E-16 is not decided: the build uses the provisional value PD-3.

## Earlier work on the dev VM

Nothing below is committed or pushed. The paths are on the dev VM.

- The first spec, with the design copy of 2026-10-21: `/home/ubuntu/specs-handoff/infp-489-ownership-phase-1/`.
- The spec sets of phases 1 to 3, with plans, tasks, research and measurements, and a draft implementation with storage option A (ruled out): `dev/specs/infp-489-ownership-phase-{1,2,3}/` in the worktree `/home/ubuntu/emdash/worktrees/infrahub-9a2bed99/rbac-ownership-draft-sa8iy`. `grilling-handoff.md` in phase 1 lists what the draft found.
- The prototype of storage option E, with the GraphQL shape of 2026-11-09 and tests for diff, merge, templates and the upgrade: the worktree `/home/ubuntu/emdash/worktrees/infrahub-9a2bed99/cozy-hotels-rule-9wekc`.
- The benchmark of options B and E: `be-bench/results.md` in the scratchpad of the grilling session, under `/tmp/claude-1000/-home-ubuntu-emdash-worktrees-infrahub-9a2bed99-grill-rbac-feature-5f4ex/`. This folder is temporary.
- The briefs of phases 2 and 3 (decisions H-1 to H-22 and I-1 to I-15) were temporary files and are gone. Their text is in the transcript of the grilling session: `/home/ubuntu/.claude/projects/-home-ubuntu-emdash-worktrees-infrahub-9a2bed99-grill-rbac-feature-5f4ex/20c9e721-6094-4523-9f33-271dab7da8f6.jsonl`.

## Notes for planning

These points are constraints for `/speckit-plan`, not requirements for users.

### Constitution alignment

- I. Schema-driven: the owner states, node sources, the "applies to" setting and the new permission values are defined in the schema layer.
- II. Branch-safe: all owner data is stored separately on each branch. The upgrade closes edges and deletes nothing. The merge, rebase and conflict behaviour of the new data must be specified and tested (FR-030).
- III. Contracts: the GraphQL fields, filters and deprecations are defined before implementation. The change check is an interface with two implementations: the Community one that allows everything, and the Enterprise one.
- IV. Tests: resolution, filters, the upgrade and each case of FR-030 need tests. E2E tests in `tests/e2e/` run the user stories through the API on the full stack. This spec adds no E2E test of a page, because it holds no frontend change. The kind change and the field rename need an integration Docker test, because they are schema migrations.
- V. Query performance: the walk up to the parents is the main read cost. Each new query needs `EXPLAIN` and `PROFILE` checks on a large data set, with SC-001 to SC-006 as the limits.
- VII. Simplicity: nodes have no source states, and sources do not pass from a parent to its children. Since 2026-12-11, attributes and relationship fields inherit the sources of their node (FR-055). An index of the owners that apply is built only if the spike shows that SC-003 needs it.

### Governance gates that this work crosses

- Database structure change and graph migration.
- Core schema change: the "applies to" setting, the action for changing owners and the global permission to manage ownership.
- GraphQL schema change, with no new mutation.
- New database indexes, for the diff of owner changes.
- Authentication and authorization change: the change check, and the group tree setting.
- A new configuration setting: the group tree.
- Python SDK submodule change. The change on the SDK repository comes first.

[design]: https://app.notion.com/p/3f2228b8302581699421d37be2c6f094
[eng]: https://app.notion.com/p/401228b830258034af14d485d00b0314
[INFP-753]: https://opsmill.atlassian.net/browse/INFP-753
[INFP-489]: https://opsmill.atlassian.net/browse/INFP-489
[INFP-477]: https://opsmill.atlassian.net/browse/INFP-477
[INFP-478]: https://opsmill.atlassian.net/browse/INFP-478
[INFP-342]: https://opsmill.atlassian.net/browse/INFP-342
