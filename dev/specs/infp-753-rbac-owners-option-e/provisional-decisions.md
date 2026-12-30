# Provisional decisions for the comparison build

Date: 2026-11-12.

The branches of options B and E exist to compare the two storage options. They stay local.
No review made these decisions. Each value below is the proposal that the spec or the research already holds.
Both branches use the same values, so that only the storage differs.
The decision tasks T001 to T005 stayed open in tasks.md until the decisions of 2026-11-16.
The section "Decisions of 2026-11-16" says which values are now decisions.

| ID | Open point | Provisional value | Source |
|---|---|---|---|
| PD-1 | Conflicts between owner changes (FR-030) | A conflict exists when the default branch and another branch both change the owner state of the same holder to different values. The diff compares the whole list of owners of the holder. | research R-9 |
| PD-2 | Two writes at the same time (FR-032) | A mutation that writes owners or sources takes a lock for the node with `InfrahubMultiLock`. The lock name holds the node ID and no branch name. The state of the last write stays. | research R-21 |
| PD-3 | Depth limit of the walk to the parents (E-16) | 16 parents. Beyond the limit, the node gets no inherited owner. | research R-3 |
| PD-4 | Audit metadata of an owner change (FR-053) | A change of owners or sources updates `updated_at` and `updated_by` of the changed node only. | spec FR-053 |
| PD-5 | Storage details (task T004) | Option B: `field` holds the field name, so the migration for a relationship rename applies. The "from template" mark is a separate edge from the holder vertex to the template, with `field` for a field. Option E: two branches reuse the same `LineageSet` vertex, through the node lock of PD-2. | research R-1, R-21 |
| PD-6 | Names of fields, filters and object file keys (task T005) | The names of `contracts/graphql-schema.graphql` and `contracts/object-file.md`, plus the field `name` on `MetadataNodeInput` that the implementation added (task T140). Replaced on 2026-12-02: no field `name`. | contracts |
| PD-7 | Product decisions (task T002) | The owner and source filters are in Community. D-6 stays. The reference data set is the one of the spec. E-15 stays as written: the field shows the origin "node" and its own node. | spec, research R-22 |
| PD-8 | Owner filter and SC-003 (spike) | The filter starts from the owner and goes down to the nodes that inherit. No index of the owners that apply is built, because it needs approval. If SC-003 is not met, `measurements.md` records the numbers. | research R-6 |
| PD-9 | Governance approvals (task T001) | Not available. The branches are not pushed and open no pull request. | plan.md |
| PD-10 | Python SDK change | A local commit in the `python_sdk` submodule. No push and no pull request on the SDK repository. | user request |

## Decisions of 2026-11-16

The maintainer, who owns the two branches, made these decisions on 2026-11-16.

- The provisional values PD-1, PD-2, PD-4, PD-5, PD-6, PD-7 and PD-8 are now decisions.
- PD-3 stays provisional. The engineering review decides the depth limit, so task T003 stays open.
- The approval of T001 replaces the "not available" of PD-9. The branches are still not pushed and open no pull request.
- No decision of 2026-11-16 changes PD-10.

| ID | Point | Decision |
|---|---|---|
| D-A | Storage option | No choice in these answers. Decided later on 2026-11-16: option E. Option B is not chosen. See "Storage decision of 2026-11-16". |
| D-B | Deprecated attribute input `owner: null` | It changes nothing. A client uses `owners: null` to set the attribute to inherit. |
| D-C | Stored permission with a value that only Infrahub Enterprise knows | A permission that allows is dropped. A permission that denies stays, and denies for every node of its kind and action. |
| PD-1 | Conflict rule (FR-030) | Confirmed: the diff compares the whole list of owners of each holder. |
| PD-2 | Two writes at the same time (FR-032) | Confirmed: a lock for the node, and the state of the last write stays. |
| PD-3 | Depth limit (E-16) | Not decided. The engineering review decides. The value of 16 parents stays provisional. |
| PD-4 | Audit metadata (FR-053) | Confirmed: the change updates `updated_at` and `updated_by` of the changed node only. Two gaps stay as known limits of this phase: on a branch other than the default branch, and after a merge of an owner change alone. |
| PD-5 | Storage details (T004) | Confirmed as built: two branches reuse the same `LineageSet` vertex, through the node lock of PD-2. |
| PD-6 | API names (T005) | Confirmed: the names of the two contract files, plus the field `name` on `MetadataNodeInput` that the code added. Replaced on 2026-12-02: no field `name` ("Decisions of 2026-12-02: no `name` for owners and sources"). |
| PD-7 | Product decisions (T002) | Confirmed, all four: the owner and source filters are in Community (Q-23); D-6 stays; the reference data set is the one of the spec; E-15 stays as written. |
| PD-8 | Owner filter (SC-003) | Confirmed: the filter stays as built, with no index of the owners that apply. SC-003 is met up to about 60,000 matches and not met above. This limit is accepted for this phase. |
| T001 | Governance gates | Approved: each governance gate of plan.md ("Post-Phase 1 re-check"). E2E tests through the API meet principle IV of `dev/constitution.md`. User story 7 needs no E2E test. |
| Docs | Wording of the user documentation | The user pages about owners and sources say "object", as `docs/AGENTS.md` asks. Developer docs (`dev/`), specs and code keep "node". |

What the branch holds for the decisions that changed a file outside this directory:

- D-B: commit `257ec7fe98` restores the behavior. The owner input parser returns no state for `owner: null`.
- D-C: the code already had this behavior (commit `478beeb65c`). `counted_permissions` of `backend/infrahub/permissions/change_check/community.py` applies it. The tests are in `backend/tests/unit/permissions/change_check/test_community.py`.
- PD-4: the code records `updated_at` and `updated_by` only for a write on the default branch or the global branch. No test of this branch reads them after a merge of an owner change alone.
- PD-8: the measured numbers are in [measurements.md](measurements.md), "Success criteria": met for 59,900 interfaces that match, not met for 101,462 or more.
- Docs: commit `471b3e9aa1` changes the user pages.

## Storage decision of 2026-11-16

Decided on 2026-11-16, after the decisions of the table above: the team builds storage option E. The maintainer recorded the decision. This branch builds option E.

The engineering design has the same decision as D17: <https://app.notion.com/p/401228b830258034af14d485d00b0314>. Jira tracks the work in IFC-3625, and IFC-3626 lists the work to do before the first pull request merges.

Reasons. They come from a comparison of the two local builds on 2026-11-16: three experiments and one review of the code.

- The two options have the same speed.
  - The slow "no owner" filter on devices of option B comes from its query, not from its storage. One more predicate on the kind of the parent cuts the database hits of the page query from 1,147,611 to 84,055 at 1,000 devices, with the same result. At 3,000 devices, the page with the count goes from 1,444 ms to 152 ms.
  - With 50,005 `LineageSet` vertices at 1,000 devices, the owner diff of option E takes 1.6 ms. Its owner merge takes 34.4 ms, and 88.6 ms when each set is a template copy.
- Option B puts several `HAS_OWNER` edges between the same two vertices. Existing code expects one edge of a type between two vertices.
  - The build of option B changed the graph validation, the kind migration and the node removal for this.
  - The patch `delete-duplicated-edges` of `infrahub db patch` (`backend/infrahub/patch/queries/delete_duplicated_edges.py`) is not changed. On the data of option B, it deletes field owner edges.
- In option B, a query that does not filter on `field` and `given` returns node owners, field owners, given owners and the marker together. In option E, the plain `HAS_OWNER` pattern returns the own owners.
- Option B stores field owners by field name, so the rename of a relationship needs a migration. Option E stores them by identifier and direction, and the schema refuses an update of both (`UpdateSupport.NOT_SUPPORTED` in `backend/infrahub/core/schema/definitions/internal.py`).
- The engineering design sets the criterion (2026-11-03): the database structure matters more than the amount of diff and merge code.

Costs of option E:

- Two new vertex labels and four new edge types. The owner merge of option E has about 15 patterns. The owner merge of option B has 5.
- Infrahub keeps one `LineageSet` for each key with a lock, not with the database. Two sets with the same key read as the owners of both, with no error. Nobody reproduced this state in real use.

Work to do before the first pull request merges, with its state on 2026-11-16:

- Close the two gaps of the lock. Done.
  - The write query now takes a write lock on the node vertex in the database before it looks for the set (`SET n.uuid = n.uuid` in `backend/infrahub/core/ownership/queries.py`). The lock lasts until the commit, so it also covers a mutation inside an outer transaction and the merge write of resolved owner conflicts.
  - The attribute rename migration, the only other code that creates a set, takes the same lock.
  - Proof: `test_two_first_writes_in_open_transactions_create_one_set` in `backend/tests/component/core/ownership/test_lineage_sets.py`. Before the change, it gave two sets.
- Add a check for duplicate `LineageSet` vertices to the graph validation. Done: `GraphCheck.DUPLICATE_LINEAGE_SETS` in `backend/infrahub/database/validation.py`.
- Correct three points of the build of option E:
  - The attribute delete query reads only one owner edge. No change is needed: the node delete closes the other owner edges of its attributes and sets with a second query. `test_node_delete_closes_each_owner_edge_of_its_attributes_and_sets` proves it.
  - The lookup of a set by `properties(s) = $set_key`. Done: the lookup compares only the key properties (`lineage_set_key_filter`).
  - The object conversion can lose field owners. Verified and done: a relationship of the new kind now takes the owners of the relationship that the mapping fills it from, and the owners of a relationship that fills no field are not copied.
- A person reviews the owner merge queries. Not done.

Not checked: no experiment ran at the full size of 10,000 devices. The files of the experiments are not in this repository.

## Decision of 2026-11-20: the lock of two writes at the same time

The maintainer made this decision on 2026-11-20. It replaces PD-2 for this build. The rows above keep the values of 2026-11-12 and 2026-11-16. Partly reversed on 2026-12-08: `NodeLockQuery` and the order of the node IDs are removed ("Decision of 2026-12-08: no node lock in updates and deletes"). Reversed on 2026-12-09: the owner queries and the attribute rename migration take no lock ("Decision of 2026-12-09: no lock in the owner queries").

- Two writes of the same node at the same time run one after the other because of a write lock in the database on the node vertex (`SET n.uuid = n.uuid`). The lock lasts until the commit.
  - `Node._update` and `Node.delete` take it at their start (`NodeLockQuery`).
  - The owner queries take it inside the query, before they write: `OwnerStateWriteQuery` and its subclasses `NodeSourcesWriteQuery` and `NodeOwnerEdgesCloseQuery`, and the attribute rename migration (`LineageSetKeyMigrationQuery`).
  - The cascade of `NodeManager.delete`, the profile refresh and the IPAM reconciler lock their nodes in the order of the node IDs.
- No mutation takes `InfrahubMultiLock` for owners. Task T021 is closed.
- The state of the last write stays, as in PD-2.
- PD-5 ("through the node lock of PD-2") now means this database lock: the owner write query locks the node vertex before it looks for the set, so two branches reuse the same `LineageSet` vertex.

Reasons. The evidence is in the scratch files of the review of 2026-11-20 (`review8/lock-alternatives.md`, `probe3.jsonl`). Line numbers are at commit `7d2ce2969a`, unless the line says `origin/develop`.

- Without the node lock, an owner write and a node delete deadlock, and a delete can leave an open owner edge on a deleted node.
  - Probe of 2026-11-20: real GraphQL mutations, `TestPersonUpdate` that sets an owner on `height` (with or without a new value) and `TestPersonDelete` of the same node at the same time, 160 pairs on the default branch and on a branch. With the lock: 0 deadlocks and 0 open owner edges. Without `NodeLockQuery`: 9 `DeadlockDetected` retries and 1 open `HAS_OWNER` edge on a deleted node, which `verify_graph` reports.
  - Runs that pause one transaction at a fixed step (36 cases): with the lock, 0 cases with bad owner data and 0 deadlocks. Without `NodeLockQuery`: 7 cases with bad owner data and 3 deadlocks.
  - Cause: the owner write locks the node first (`backend/infrahub/core/ownership/queries.py:545`) and then the attribute (`:457-463`, on the default branch). Without `NodeLockQuery`, the delete locks the attribute first (`backend/infrahub/core/query/attribute.py:320`, on the default branch) and the node later (`NodeOwnerEdgesCloseQuery`, `queries.py:545`).
  - On Neo4j 2026.10.1, the create of an edge does not wait for a `SET` on either end vertex. So only the `SET` on the node vertex orders two writes of one node. `Node.delete` reads its time after this lock (`backend/infrahub/core/node/__init__.py:1473-1475`), so it also closes the owner edges of a write that commits while the delete waits.
- The writers that do not run through a mutation cannot take an application lock before they write. So the database lock in the owner queries must stay in all cases.
  - The IPAM reconciler runs inside the transaction of the create mutation, after `create_node` wrote, and gets its nodes from a read (`backend/infrahub/graphql/mutations/ipam.py:157-173`, `backend/infrahub/core/ipam/reconciler.py:89-148`).
  - The migrations write with Cypher over all the nodes of a kind (`backend/infrahub/core/migrations/query/owner_set_attribute.py:119` takes the node lock inside the Cypher).
  - The merge deletes nodes with Cypher.
- A Redis lock waits with no limit. `RedisLock.acquire` loops until it gets the key (`backend/infrahub/lock.py:188-209` on `origin/develop`), and a lock that is not an init lock gets no time to live (`lock.py:612-627` on `origin/develop`). The lock modes of pull request 11410 do not change this. Two writers that take two node locks in the reverse order wait without end. Neo4j finds a deadlock of database locks, and the mutation retries it (`retry_db_transaction`).

Update time, changed after the review of 2026-11-23, and reversed on 2026-12-08 with `NodeLockQuery`: `Node._update` reads the update time after the lock when the caller gives no time. With the time read before the lock, an owner update that waited behind another owner update wrote at an earlier time, did not see the owners of the other update, and left both lists active. A value update that waits behind a delete wrote an active `HAS_VALUE` edge on a deleted attribute: the same probe saw it in 7 of 160 pairs with the lock and in 28 of 80 pairs on `develop`. With the update time read after the lock, it saw 0 of 80, and the update fails. `NodeLockQuery` now also reads, after the lock, whether the node is active, so such an update raises `NodeNotFoundError`. A write of owners with a time from before the lock fails when the holder has an owner edge with a later time. `develop` has the `HAS_VALUE` bug without this change.

## Decisions of 2026-11-26

The maintainer made these decisions on 2026-11-26, before pull request 2 (GraphQL API).

- The origin value of a field that takes the owners of its node is `NODE`, not `OBJECT`. This replaces the answer of 2026-11-16 to E-15 (spec.md) and the value of PD-6 for this one name. Replaced on 2026-11-30: the value is `OBJECT` ("Decision of 2026-11-30: the origin value is OBJECT").
  - Reason: the engineering design names it `NODE` (sections 2 and 3, and the GraphQL examples of 2026-11-09). Product approved this shape at the status meeting of 2026-11-19, after PD-6.
  - The origin node does not change: it is the node of the field.
- Task T031 is dropped. Two tests of `backend/tests/component/core/ownership/test_lineage_sets.py` already run two first writes of owners in two open transactions on one node. Task T021 was closed on 2026-11-20 for the same reason.
- No test asserts a count of database queries (decision of 2026-11-18, commit `259305a5c8`). Tasks T044 and T106 follow this rule: the benchmarks of T061 measure FR-009.
- An owner or a source given by `name` must also give `kind`. Infrahub refuses `{name}` without `kind`, and the error says to give the kind. `{kind, name}`, `{id}` and `{kind, hfid}` do not change. Replaced on 2026-12-02: `MetadataNodeInput` has no field `name` ("Decisions of 2026-12-02: no `name` for owners and sources").
  - Reason, from the option the maintainer chose: it is the simplest rule, and a name without a kind cannot point to the wrong kind. Before, a name without a kind was read as an account group, and refused only when an account had the same name. The object file loader of the SDK must send a plain name with the kind of an account group.
- A `field_owners` or `target_field_owners` entry that leaves out `owners` changes nothing. `owners: null` still gives inherit, and `[]` gives no owner.
  - Reason, from the option the maintainer chose: the rule of D-5 applies the same way everywhere. Before, an entry without `owners` was read like `owners: null` and set the field to inherit. A key left out at the node level already changes nothing (D-5).
- `target_field_ownership(fields: [...])` refuses a name that is not an attribute or a relationship of the nodes, with an error that names the field.
  - Reason, from the option the maintainer chose: the read follows the rule of the inputs, so a typo in a field name does not pass without an error. Before, the query skipped the name and gave no error. The `field_owners` input already refused an unknown field name.
- When one attribute input gives both `owner` and `owners`, `owners` is written and `owner` is ignored. The owners are written once.
  - Reason: the save wrote `owner` and then `owners`, so the owners changed twice and the changelog showed the ignored owner (commit `b0ee2e28e4`).
- `ownership` is null on `ancestors` and `descendants`.
  - Reason: these fields share their types with `children`, but they are not relationships and have no owners. Separate types would add GraphQL types for each hierarchy (commit `cb2ee07f8b`).
- Decisions of pull request 1 on the same day:
  - The deprecated `owner` gives null for an owner that an object template copied. Reason: the owner code reads a copy as inherit, not as an own owner (commit `fb920e333d`).
  - The label of a deleted owner stays "deleted owner". Reason: an owner can be an account or an account group, so "deleted group" was not correct (commit `21927113bc`).
  - The test of a create from a template no longer asserts a count of owner reads. Reason: a count of queries fails when the query plan changes for a good reason (commit `1afb9166a7`).

## Decision of 2026-11-27: one edge type for owners

The maintainer made this decision on 2026-11-27. Pull request 1 applies it in commit `d7ab34f699`.

- "No owner" is a `HAS_OWNER` edge to the shared `NoOwner` vertex. The `HAS_NO_OWNER` edge type and its three indexes are removed.
- Reason, from the commit: the graph has one edge type less, and the diff and the merge read half as many owner patterns. The `owner_branch`, `owner_from` and `owner_to` indexes serve the edges to `NoOwner`.
- Rule for every read of owners: a Cypher read of the owners from a `HAS_OWNER` edge of a `Node`, `Attribute` or `LineageSet` vertex ends the edge at `(:Node)`. `NoOwner` has no `Node` label. A check of whether a holder has its own state reads `HAS_OWNER` to any end vertex, so it also sees "no owner".

## Decision of 2026-11-27: E2E tests come with the frontend

The maintainer made this decision on 2026-11-27.

- `tests/e2e/` is the browser suite (pytest-playwright, `tests/e2e/README.md`). Pull request 2 had four API tests in `tests/e2e/ownership/` that opened no page. They are removed.
- The constitution asks for pytest-playwright E2E tests for each user-facing feature (principle IV). These specs have no frontend change, so they have no E2E test. This exception is accepted: the E2E tests come with the frontend work ([IFC-3638](https://opsmill.atlassian.net/browse/IFC-3638)), which is not part of these specs.
- Reason: the component tests in `backend/tests/component/graphql/metadata/` and `backend/tests/component/core/ownership/` already test the same behavior through GraphQL with a real database. No owner behavior needs the deployed services or the task workers: an object template copies its owners inside the create, and the owners that a profile gives are read through the profile.
- The runs on the full stack stay: the integration Docker test of T110 (schema migrations run through the workers) and the scenarios of quickstart.md.
- Task T087 of pull request 3 asks for an API test in `tests/e2e/ownership/`. Pull request 3 chooses its level.

## Decision of 2026-11-30: the origin value is OBJECT

The maintainer reported this product decision on 2026-11-30, after a talk with the product team.

- The origin value of a field that takes the owners of its node is `OBJECT`. It replaces `NODE`, the decision of 2026-11-26.
- Reason: product said that the API must not use "NODE" for this origin.
- The origin node does not change: it is the node of the field.
- `HolderKind.NODE` stays. It is an internal name of the `Node` vertex as a holder of owners, and the API does not show it. Since 2026-12-09, `HolderKind` is split into `HolderVertex` and `HolderList`, and the name is `HolderVertex.NODE`.

## Decisions of 2026-11-30: owners and sources on the field inputs

Product reviewed the GraphQL shape at the product sync of the week before. The maintainer made these decisions on 2026-11-30. spec.md ("Session 2026-11-30") records them as clarifications.

- `node_metadata` has no `field_owners` input. The owners of an attribute or a relationship field are set on the input of that field. An attribute already takes `owners` next to `value`.
  - Reason: product asked to set the owners directly on the attribute or the relationship, not in a second list that repeats the field name.
- Each relationship input becomes an object with the peers, the owners and the sources. This is a breaking change of the GraphQL API. A key left out changes nothing.
  - Reason: a list input of a relationship of cardinality many has no place for owners. D-8 does not change: the owners of a relationship field stay one state per field, on the node.
  - Rollout: one release. The current relationship inputs are not kept as deprecated inputs. Product decided this on 2026-11-30, because two input formats at the same time confuse users.
  - Names of the peer keys: `peer` for a relationship of cardinality one, `peers` for cardinality many. Product proposed them on 2026-11-30, and the team confirmed them on 2026-12-01.
- Each attribute and each relationship field holds a list of sources, set or cleared directly. No states, no inheritance, no sources from profiles or object templates. This changes D-10.
  - Replaced on 2026-12-10 for profiles and object templates: see "Decisions of 2026-12-10: sources from profiles and object templates".
  - Replaced on 2026-12-11 for states and inheritance: see "Decisions of 2026-12-11: attributes and relationships inherit the sources of their node".
- The single `source` of an attribute stays separate from the new list. Infrahub keeps writing and reading it to mark a value that a profile sets. The API marks it as deprecated for clients. The upgrade copies nothing into the new list.
  - Reason: profiles use the single `source` to know which values they set, so a list that users edit must not hold it.
  - Replaced on 2026-12-01: see "Decisions of 2026-12-01: field sources and pull requests".
- The changes to the Python SDK and to the frontend for the new relationship input are separate tickets. The server change ships in the same release as these changes, or after them.
- The inputs of profiles and object templates (`target_owners`, `target_field_owners`, `target_field_ownership`) stay as they are until a separate review of these inputs.
  - Since 2026-12-10, the review also covers the inputs for the sources that profiles and object templates give.
  - Since 2026-12-11, these inputs are `target_sources` and `target_field_sources`, next to the owner inputs. See "Decision of 2026-12-11: the inputs for the sources that profiles and object templates give".

## Decisions of 2026-12-01: field sources and pull requests

The maintainer made these decisions on 2026-12-01. spec.md ("Session 2026-12-01") records them as clarifications.

- The list of sources of an attribute is the plural of its single `source`, with the same meaning. An attribute holds several `HAS_SOURCE` edges from its vertex. The single source of today is one entry of the list, so the upgrade changes nothing.
  - Reason: `sources` does not change the meaning of `source`. It only allows more than one.
  - The deprecated `source` gives the source when the list holds exactly one, else `null`. A write of `source` replaces the list with that one source. When one attribute input gives `source` and `sources`, `sources` is written and `source` is ignored, as for `owner` and `owners`.
    - Completed on 2026-12-15: when a number pool tracks the value, `source` gives that pool, and `sources` lists it first. See spec.md, "Session 2026-12-15".
  - A profile that sets a value sets the list to the profile alone. When a user changes that value, or the profile stops giving it, the list is cleared. This is the behaviour of today with one source.
    - Replaced on 2026-12-10: the list holds the sources that the profile gives, then the profile. See "Decisions of 2026-12-10: sources from profiles and object templates".
- Decision of 2026-12-01, backend team meeting: the sources of a relationship of a node are `HAS_SOURCE` edges from the vertex that holds its owners (D-8). The vertex is renamed from `OwnerSet` to `LineageSet`, and its edges to `HAS_LINEAGE_SET` and `HAS_TARGET_LINEAGE_SET`. The rename goes into pull request 1, which is not released, so it needs no migration.
  - Product confirmed on 2026-12-01, in the comments of the engineering design: the sources belong to the whole relationship field, not to each peer, and a relationship field with no peers can have sources, like owners.
- The changes of 2026-11-30 are split by layer. Pull request 1 holds the storage, diff, merge, changelog and migrations of field sources. Pull request 2 holds the API changes.
- When the last peer of a relationship field is removed, its sources stay, like its owners. Only `sources: null` or `sources: []` clears them. The maintainer confirmed this on 2026-12-01, with the behaviour of the deprecated `source` and of profiles above.
  - Since 2026-12-11, `null` gives inherit and `[]` gives no source (PD-20).
  - Until FR-055 is done, the API refuses `sources: null` (decision of 2026-12-14).

## Decisions of 2026-12-01: link owners

The maintainer made these decisions on 2026-12-01, after the backend team meeting. spec.md ("Session 2026-12-01") records them as clarifications.

- Links have no owners. The upgrade removes the owner of each link, and the `source` of each link stays. This replaces D-9 of 2026-10-22, which kept them as data.
- `properties { owner }` on links is deprecated and gives `null`. A write of a link owner is refused with an error that points to `owners` on the relationship input.
  - Reason: links have no owner, so the API gives none, and no write is lost without an error.
- The upgrade removes the link owners as `m087` removes the attributes that a repository owns. `infrahub db ownership-report` lists them before the upgrade. A graph migration closes the `HAS_OWNER` edges from `Relationship` vertices on every branch, deletes nothing and prints the counts. A read at an earlier time still shows them.

## Decisions of 2026-12-02: no `name` for owners and sources

The maintainer made these decisions on 2026-12-02. spec.md ("Session 2026-12-02") records them as clarifications.

- `MetadataNodeInput` has no field `name`. An owner or a source is `{id}` or `{kind, hfid}`, the same forms as the other inputs that reference a node. This replaces the field `name` of PD-6 and the rule of 2026-11-26 for `{kind, name}`.
  - Reason: the maintainer chose the same forms as the other inputs. `{kind, name}` gave the same node as `{kind, hfid: [name]}`.
- The object file loader of the SDK sends a name as `{kind, hfid: [name]}` ([contracts/object-file.md](contracts/object-file.md), "What the Python SDK sends").
- In an object file, the typed form of an owner or a source is `{kind, hfid}`, like a reference to a node in another relationship of an object file. This replaces the typed form `{kind, name}` of contracts/object-file.md. A plain name stays an account group.
  - Reason: the same as for `MetadataNodeInput`. The maintainer chose the same forms as the other references to a node.

## Decisions of 2026-12-07: scope of pull request 3

The maintainer made these decisions on 2026-12-07, before the work on pull request 3 ([IFC-3629](https://opsmill.atlassian.net/browse/IFC-3629)) started.

- Pull request 3 holds the permission layer and the account group tree. The object files (T139 to T143) move to a separate pull request after it.
  - Reason: the object files need the pull request on the SDK repository ([IFC-3628](https://opsmill.atlassian.net/browse/IFC-3628)), which does not exist yet. They also need the open tasks T163 and T164, in the pull request of the relationship input since 2026-12-14, because the SDK sends the owners of a field through the inputs that these tasks change. Infrahub Enterprise needs only the change check to start its work.
- The change check follows [contracts/change-check.md](contracts/change-check.md) as written. Pull request 3 adds none of the points that the Enterprise draft spec asks for and that are not decided:
  - C-2: the owners that applied before the write.
  - C-4: a declared way to rank a list of permissions.
  - C-5: the rule for the check before the query.
    - The code review of 2026-12-07 found a case of C-5 for reads: the permission resolver does not read `applies_to`, and the change check has no operation that filters reads. So a permission that allows `view` with `owned_objects`, if an edition keeps it in `counted_permissions`, gives view on every node of the kind. Infrahub Community drops such a permission, so it gives no right there.
  - C-7: the kind and the display label of each node of a cascade.
  - The field `given` on an owner change, which the local build of option B has.
  - Reason: these points are not decided. The Enterprise work asks for them when it needs them.
- Task T087 has no E2E test. The component tests of T083 and T084 test the same behavior through GraphQL with a real database, as the decision of 2026-11-27 sets for pull request 2.

## Decision of 2026-12-08: no node lock in updates and deletes

The maintainer made this decision on 2026-12-08, in the review meeting of pull request 11620. It reverses a part of "Decision of 2026-11-20: the lock of two writes at the same time". Line numbers are at commit `d6afc9b17f`. The part "Kept" about the lock of the owner queries and of the attribute rename migration is reversed on 2026-12-09 ("Decision of 2026-12-09: no lock in the owner queries").

- Reversed:
  - `Node._update` and `Node.delete` take no node lock. `NodeLockQuery` is removed.
  - The object conversion takes no node lock before it reads the owners. It still reads them before the delete.
  - The cascade of `NodeManager.delete`, the profile refresh, the IPAM reconciler and the bulk recompute writer no longer lock or save their nodes in the order of the node IDs. The IPAM reconciler no longer opens a transaction of its own.
  - `Node.save` reads the update time before the update, as on `develop`. The paragraph "Update time, changed after the review of 2026-11-23" no longer applies.
- Kept:
  - The owner queries lock the node vertex (`SET n.uuid = n.uuid`) before they check the node and write: `OwnerStateWriteQuery` and its subclasses `NodeSourcesWriteQuery` and `NodeOwnerEdgesCloseQuery`.
  - The attribute rename migration (`LineageSetKeyMigrationQuery`) takes the same lock.
  - The check of a later edge in the owner queries.
  - These locks run only when owners or sources are written. They keep one `LineageSet` for each key (PD-5): `test_two_first_writes_in_open_transactions_create_one_set` still passes.
- No mutation takes `InfrahubMultiLock` for owners. This part of the decision of 2026-11-20 stays.

Reasons:

- The node lock changes every update and every delete, not only the owner paths. So it needs a review of its own.
- No separate pull request for the lock merges first.
- The maintainer accepts the risk below and will look at the lock again later.

Risk. The probe of 2026-11-20, at commit `7d2ce2969a`, measured this state: the lock in the owner queries and no `NodeLockQuery` (see "Decision of 2026-11-20").

- 160 pairs of an owner update and a delete of one node: 9 `DeadlockDetected` retries, and 1 open `HAS_OWNER` edge on a deleted node, which `verify_graph` reports.
- 36 runs that pause one transaction: 7 runs with bad owner data and 3 deadlocks.
- When two owner updates of one node run at the same time, the update that waits can fail. It takes its time before the wait, and the check of a later edge then refuses the write. `OwnershipRepository.write` sets `raise_error_if_empty` (`backend/infrahub/core/ownership/repository.py:142`), so the query raises `QueryError` (`backend/infrahub/core/query/__init__.py:741-742`).
  - So the state of the first write stays, not the state of the last write that PD-2 names. FR-032 still holds: the state is the complete state of one write.
  - Run of 2026-12-08, on the code of this decision: `test_owner_update_that_waits_for_the_node_lock_replaces_the_owner_written_meanwhile`, with an owner write of `height` in the other transaction to hold the lock, in place of `NodeLockQuery`. The update failed with `QueryError`, raised from `OwnershipRepository.write` that `Attribute._replace_list` calls. The test is removed.
- An update that waits behind a delete can write an active `HAS_VALUE` edge on a deleted attribute. `develop` has this bug too: the probe of the paragraph "Update time" saw it in 28 of 80 pairs on `develop`.
- An update or a delete of a node that is already deleted no longer raises `NodeNotFoundError`. `develop` behaves the same way.
- Found on 2026-12-08: an object conversion can lose an owner write of the node. The conversion reads the owners without a lock. When an owner write commits after this read, the delete of the old node closes those owners, and the new node gets the owners from before the write. No error is raised. `test_convert_object_type_gives_the_owners_of_a_write_that_commits_while_the_conversion_waits` showed it, and is removed. The maintainer chose to keep this risk.

Tests removed with the lock, because each one tests the node lock or the order of the node IDs:

- `backend/tests/component/core/ownership/test_lineage_sets.py`: the two deadlock tests of an owner write or an update with a node delete, the test of two updates of two nodes in the reverse order, the test of an owner update that waits for the node lock, and the test of a write that waits behind a node delete.
- `backend/tests/component/core/ipam/test_ipam_reconciler.py`: the three tests of the lock and of the save order of the reconcile.
- `backend/tests/component/profiles/test_refresh.py`: the two tests of refreshes and deletes in the reverse order.
- `backend/tests/component/merge_recompute_coalescing/test_bulk_recompute_writer.py`: the test of two bulk writes in the reverse order.
- `backend/tests/component/graphql/mutations/test_object_conversion.py`: the test of an owner write that commits while the conversion waits.

## Decision of 2026-12-09: no lock in the owner queries

The maintainer made this decision on 2026-12-09, after a review question on pull request 11620 about the lock in the owner queries. It reverses the part "Kept" of "Decision of 2026-12-08: no node lock in updates and deletes" about this lock.

- Reversed:
  - The owner queries take no lock on the node vertex: `OwnerStateWriteQuery` and its subclasses `NodeSourcesWriteQuery` and `NodeOwnerEdgesCloseQuery`.
  - The attribute rename migration (`LineageSetKeyMigrationQuery`) takes no lock.
  - PD-5 no longer holds for two writes at the same time: two first writes can create two `LineageSet` vertices for one key.
  - FR-032 no longer holds for two writes at the same time. Each write closes only the edges that it read, so the state can mix both writes.
- Kept:
  - The check that the node is active and the check of a later edge, in the owner queries and in the attribute rename migration. They see only the writes and the deletes that commit before the query reads.
  - No mutation takes `InfrahubMultiLock` for owners.

Risk. Run of 2026-12-09 at commit `1241445d60`, with the lock removed: 10 of the 58 tests of `test_lineage_sets.py` and `test_storage.py` failed.

- Two first writes in open transactions created two sets for one key. A read gives the owners of both sets. `verify_graph` reports the two sets.
- Two writes of the same owner in open transactions created two active edges to the owner. A later write closes only one of them, so the owner stays in the list.
- An owner write and a delete of the node in open transactions: 7 of 8 cases failed (the node, the attribute `name` and the relationship `cars`, on the default branch and on a branch). The write left an open owner edge on the deleted node, or did not fail after the delete. `verify_graph` reports the open edge.
- The attribute rename migration gave a set to a node whose delete committed while the rename ran.
- No test checks two writes with different owners at the same time.

Tests removed with the lock, because each one tests the lock:

- `backend/tests/component/core/ownership/test_lineage_sets.py`: the test of two first writes, the test of two writes of one owner, the test of an owner write and a node delete, and the test of an attribute rename and a node delete, each in open transactions.
- The test helper `wait_for_the_other_write` (`backend/tests/helpers/ownership.py`), which only these tests used.

## Decisions of 2026-12-10: sources from profiles and object templates

Product decided the first two points on 2026-12-09, in a thread with the frontend team. The maintainer decided the other points on 2026-12-10. spec.md ("Session 2026-12-10") records them as clarifications. They replace "no sources from profiles or object templates" of 2026-11-30 and "the profile alone" of 2026-12-01.

- A profile or an object template can give sources to its nodes: to the node, to its attributes and to its relationships.
- The holder then holds the given sources, then the profile or the template. For example, a profile that gives `A` and `B` to an attribute gives `[A, B, profile]`, not `[A, B]`. A profile that gives no source gives `[profile]`, as today.
- This rule is for sources only. A profile or an object template never becomes an owner, because only accounts and account groups can own (D-4). The owners that profiles and object templates give do not change (D-6, D-7).
- Users keep setting sources by hand, several on each node, attribute and relationship (FR-033, FR-035). Product gave the reason on 2026-12-09: a source set by hand shows that another system is authoritative for the data, for example when the data is not synchronized.
- The work ships in release 1.13, in pull request 4, after pull request 3.

The rules for each holder are provisional values. The maintainer proposed them from the code at the head of pull request 3. Product has not confirmed them.

| ID | Open point | Provisional value | Source in the code |
|---|---|---|---|
| PD-11 | Stored, or read through the profile | Infrahub stores the given sources on each holder as `HAS_SOURCE` edges, as it stores the single source of a profile today. It does not read them through the profile, as it reads owners (D-6), because the source filter reads only stored edges and a node does not inherit sources. | `profiles/node_applier.py:105`, `core/ownership/sources.py:65` |
| PD-12 | Attributes and relationships of a profile | A profile gives its list to each attribute whose value it sets and to each relationship whose peers it sets. Each link that it adds keeps the profile as `source`, as today. When a user changes the value or the peers, or the profile stops giving them, Infrahub clears the list, as it clears the source today. | `profiles/node_applier.py:94`, `core/attribute.py:812`, `core/relationship/model.py:1412` |
| PD-13 | The node and its profile | A list of the node that holds the profile belongs to the profile. The profile gives its list to a node that has no source, or whose list holds the profile. When the node loses the profile, or the profile stops giving sources to the node, Infrahub clears that list. A user write that removes the profile from the list takes the list over. Infrahub refuses a user list of the node that holds a profile, unless it is the list that a profile of the node gives to the node (decision of 2026-12-17). Before that decision, this row said that a user who adds the profile to the list by hand gives the list to the profile. | None. The node has no mark for a value that a profile sets. |
| PD-14 | Holders of an object template | At the creation, a template gives its list to the node, to each attribute whose value it copies and to each relationship whose peers it copies. It gives nothing to a holder that the create gives sources to. Later changes to the template do not reach existing nodes, as for owners (D-7). An attribute of the template whose value comes from a profile gives the list of that profile, as it gives the profile as `source` today. No mark like `HAS_OWNER_SOURCE`: the template in the list shows the origin. | `templates/node_applier.py:112`, `core/node/create.py:623` |
| PD-15 | Two profiles, and a profile with a template | The sources follow the value. The profile that wins the value, by priority, gives the sources. A profile of the node does not replace a value that the template copied at the creation, so it does not replace the sources of that value. Owners follow another rule: a profile replaces the owners that the template copied (D-7). | `profiles/node_applier.py:295`, `test_create_device_with_template_and_profile` in `backend/tests/functional/profiles/test_profiles.py` |
| PD-16 | Refresh when the given sources change | A change of the sources that a profile gives starts the refresh of its nodes, as a change of its values does. Today the refresh trigger matches only the attributes and relationships of the profile schema. Infrahub records a change of the owners that a profile gives under a reserved name, such as `node_metadata__target_owners`, so the trigger does not match it. Owners need no refresh, because Infrahub reads them through the profile. | `profiles/gather.py:19`, `profiles/models.py:39`, `core/ownership/writer.py:139` |
| PD-17 | Sources given without a value | The sources that a profile or a template gives to an attribute or a relationship apply only with the value or the peers that it sets there. Without a value, they apply to nothing. It is not decided whether the API refuses them. | None |

Changes that pull request 4 needs, from the same code:

- The check that refuses sources on the vertex of a profile or a template goes away (`core/ownership/models.py:56`).
- The profile applier compares the single `source` with the profile (`profiles/node_applier.py:105`). With more than one source, the single `source` gives `null`, so the applier must compare the whole list.
- New GraphQL inputs on profiles and object templates, next to `target_owners` and `target_field_owners`. The review of these inputs covers them before the API changes. The names are not decided.
  - Decided on 2026-12-11: `target_sources` and `target_field_sources`, with outputs of the same names. See "Decision of 2026-12-11: the inputs for the sources that profiles and object templates give".
- A key in object files for these sources, next to `target_owners`.
  - Decided on 2026-12-11: `target_sources` under `node_metadata`. See "Decision of 2026-12-11: the inputs for the sources that profiles and object templates give".
- The diff and the merge of `HAS_SOURCE` edges from the vertex of a profile or a template. `HOLDER_LIST_EDGES` already holds `HAS_SOURCE`. Nobody checked the diff and the merge for this case yet.

## Decisions of 2026-12-11: attributes and relationships inherit the sources of their node

The maintainer decided these points on 2026-12-11. spec.md ("Session 2026-12-11") records them as clarifications. They replace "no states, no inheritance" of 2026-11-30.

- Each attribute and each relationship field has three source states: inherit the sources of its node (the default), own sources, or no source. Own sources replace the sources of the node.
- Only the node gives its sources to its attributes and relationship fields. A node does not inherit sources from its parent, and a node has no source states. Owners follow another rule: they also pass from a parent to its children (D-3).
- The deprecated `source` of an attribute gives `null` when the attribute inherits. It gives a source only from the own list of the attribute, so existing queries read the same value as before the upgrade.
- At the upgrade, attributes and relationship fields without a source start in the inherit state. An attribute without a source then shows the sources of its node as soon as the node gets one.
- The product design describes the same three states ([design, sections 1, 7.1 and 10](https://app.notion.com/p/3f2228b8302581699421d37be2c6f094)).
- The pull request and the release of this work are not decided.

The rules below are provisional values. The maintainer proposed them from the code at the head of pull request 3. Nobody has confirmed them.

| ID | Open point | Provisional value | Source in the code |
|---|---|---|---|
| PD-18 | The sources after a user changes a value that a profile set | Infrahub clears the list, as it clears the source today (PD-12). The attribute or the relationship then inherits the sources of its node. To keep no source, the user gives `[]`. | `core/attribute.py:812`, `core/relationship/model.py:1412` |
| PD-19 | How Infrahub stores "no source" | A `HAS_SOURCE` edge to a shared vertex, as a `HAS_OWNER` edge to `NoOwner` stores "no owner". It is not decided whether this is `NoOwner` or a new vertex. Today a write of `[]` stores no source edge, which reads as inherit, so this write changes. The first "no source" of a relationship also creates its `LineageSet`. | `core/ownership/sources.py:40`, `core/ownership/constants.py:3` |
| PD-20 | The input | As for owners (D-5): a key left out changes nothing, a list gives own sources, `[]` gives no source, and `null` gives inherit. On a node, `null` and `[]` both give no source, as today, because a node has no source states. | `graphql/types/ownership.py:99` |

Changes that the code needs, from the same code:

- No migration for the upgrade. A holder without source edges already reads as inherit (`core/ownership/models.py:177`, `core/ownership/sources.py:18`).
- The read of the sources of an attribute or a relationship falls back to the sources of its node when the field inherits. The stored state of a node already holds the sources of the node and of each field (`core/ownership/repository.py:89`), so this needs no new query.
- The read of the stored sources (`core/ownership/sources.py:18`) and the diff (`core/diff/query/ownership.py:45`) must tell the "no source" mark apart from a source. The diff must show the source state, as it shows the owner state.
- GraphQL must give the state and the origin of the sources of a field. This changes the GraphQL schema, and the shape is not decided.

## Decision of 2026-12-11: a rebase keeps the owner lists of the branch

The maintainer decided this on 2026-12-11, after a review of pull request 1. It replaces the rule of pull request 1 that a rebase stops on a conflict of an owner list or a source list until both branches hold the same list.

- A conflict on an owner list or a source list follows the rule of a conflict on the value of an attribute: the rebase needs a resolution in favor of the branch.
- In the transaction that moves the branch, the rebase reads the list that the branch stores, with the mark of a copy from an object template. After the move, it writes the list again on the branch. This hides the owners and the sources that the default branch added, so the branch keeps its own list.
- The reason: the upgrade makes each open branch rebase before a merge. With the old rule, a branch where both sides changed the same owners or sources could not be merged until one side changed its data.

## Decision of 2026-12-11: the inputs for the sources that profiles and object templates give

The maintainer decided this on 2026-12-11. spec.md ("Session 2026-12-11") records it as a clarification. It names the inputs that "Changes that pull request 4 needs" of 2026-12-10 left open.

- A profile and an object template set and show the sources that they give in the same way as the owners that they give:
  - The input `target_sources` in `node_metadata`: the sources given to the nodes.
  - The input `target_field_sources` in `node_metadata`: the sources given to one attribute or relationship of the nodes, as a list of `{field, sources}`.
  - The outputs `target_sources` and `target_field_sources(fields:)` in `node_metadata`.
- Infrahub refuses these inputs on a kind that is not a profile or an object template, as it refuses `target_owners`.
- An entry of `target_field_sources` that leaves out `sources` changes nothing, as an entry of `target_field_owners` (decision of 2026-11-26). `target_field_sources(fields:)` refuses a name that is not valid, with an error that names it, as `target_field_ownership(fields:)` does.
- The review of the inputs of profiles and object templates stays pending. It can still move these inputs and the owner inputs into the input of each attribute and relationship. On 2026-12-11, the maintainer chose to wait for that review.
- The work ships in the pull request of FR-054, with its storage. The decisions of 2026-12-10 call it "pull request 4", but "Pull Request Split" in tasks.md now gives that number to the pull request for object files (decisions of 2026-12-07). The number and the order of these two pull requests are not decided. Today the code refuses sources on the vertex of a profile or an object template (`core/ownership/models.py:58`).
  - Replaced on 2026-12-11: pull request 4 holds this work, and the object files become pull request 5 ("Decision of 2026-12-11: pull request 4 holds the sources from profiles and object templates").

The rules below are provisional values. Nobody has confirmed them.

| ID | Open point | Provisional value | Source in the code |
|---|---|---|---|
| PD-21 | `null` and `[]` in `target_sources` and `target_field_sources` | Both mean "gives no source". A value that the profile or the template sets then holds the profile or the template alone, as today (FR-054). A key left out changes nothing. Owners follow another rule: `[]` in `target_owners` gives "no owner". | `core/ownership/input.py:187` (head of pull request 2) |
| PD-22 | The names that `target_field_sources` accepts | An attribute or a relationship that the profile or the template can set, because the given sources apply only with the value or the peers that it sets there (PD-17). `target_field_owners` accepts every attribute and relationship of the kind of the nodes. The schema of a profile leaves out the attributes and the relationships in a uniqueness constraint, and those that do not support profiles. It is not decided whether Infrahub refuses a name that has no value on the profile or the template, or ignores it (PD-17). | `core/ownership/input.py:210` (head of pull request 2), `core/schema/basenode_schema.py:936`, `core/schema/schema_branch.py:3015` |

## Decision of 2026-12-11: pull request 4 holds the sources from profiles and object templates

The maintainer decided this on 2026-12-11. It replaces the point of the decision of 2026-12-11 on the inputs that says the number and the order of the pull request of FR-054 and of the pull request for object files are not decided.

- Pull request 4 holds the sources that profiles and object templates give (FR-054, tasks T169 to T177), as the decisions of 2026-12-10 say. It ships in release 1.13, after pull request 3.
- The object files (T139 to T143) become pull request 5. The decisions of 2026-12-07 moved them out of pull request 3 and gave them the number 4.
- Reason: the work of FR-054 has a release target, and its backend part needs nothing outside this repository. The object files wait for the pull request on the SDK repository and for the open tasks T163 and T164, in the pull request of the relationship input since 2026-12-14.
- The pull request and the release of FR-055 stay not decided.

## Decisions of 2026-12-17: pull request 4

The maintainer decided these points on 2026-12-17, during pull request 4. spec.md ("Session 2026-12-17") records the first two as clarifications.

- A `sources` list that a user gives to an attribute and that holds a profile is accepted only when that profile sets the value of the attribute in the same write, and the list is the list that the profile gives: its given sources, then the profile. Otherwise Infrahub refuses the mutation. This answers the question of T187 for PD-12 and PD-18:
  - The rule applies to the create, to an update that sends a value, and to a profile that the node does not have.
  - A list without a profile takes the value over from the profile.
  - The deprecated `source` does not change.
  - The check reads the labels of the IDs with one query on a write that sends the sources of an attribute.
- A relationship whose peers a profile or an object template sets gets the list (the given sources, then the profile or the template) only when the profile or the template gives sources to it. Without given sources, its list stays empty, as before, and each link that a profile adds keeps the profile as `source`. This makes PD-12 and PD-14 exact for relationships. An attribute keeps the profile or the template alone, as before.
- Review of pull request 4: a given source cannot be a profile. Infrahub refuses a profile in `target_sources` and in `target_field_sources`, because a node reads an attribute whose sources hold a profile as set by that profile, so the profile would reset the value.
- Review of pull request 4: the rule of the first point also applies to the `sources` of the node. Infrahub refuses a user list of the node that holds a profile, unless it is the list that a profile of the node gives to the node. This replaces the limit of PD-13.
- The SDK part of T171 goes into a new pull request on the SDK repository, on top of [opsmill/infrahub-sdk-python#1621](https://github.com/opsmill/infrahub-sdk-python/pull/1621), because it extends the object file code for `node_metadata` of that pull request. [opsmill/infrahub-sdk-python#1626](https://github.com/opsmill/infrahub-sdk-python/pull/1626) holds only `applies_to`, so that pull request 3 does not wait for the SDK work of pull request 4 or of the object files.

## Decision of 2026-12-18: pull request 4

The maintainer decided these points on 2026-12-18, during the second and third reviews of pull request 4.

- A change of the sources that a profile or an object template gives is an update of the profile or the template, for the node and for each field. The change check gives one `ItemChange` for the profile or the template, with no field. This follows D-10: anyone with update permission on the kind can change sources. [contracts/change-check.md](contracts/change-check.md) records the rule.
- A node without source stores no edge, and the graph gets no "no source" mark. A source list has no inheritance, so no edge or only deleted edges means no source. A plain update does not give the list of a profile to a node without source, so a node that a user cleared with `[]` stays without source. Its create, the profile refresh and a write that changes its profiles give the list.
