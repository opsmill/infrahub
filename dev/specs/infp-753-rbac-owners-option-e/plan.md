# Implementation Plan: Owner and source metadata, and extension points for ownership-based permissions (Community side), storage option E

**Branch**: `rbac-owners-option-e-infp-753` | **Date**: 2026-11-10 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `dev/specs/infp-753-rbac-owners-option-e/spec.md`

**Sibling plan**: `infp-753-rbac-owners-option-b` (not in this repository) plans the same behaviour with storage option B. Decided on 2026-11-16: the team builds option E ([provisional-decisions.md](provisional-decisions.md), "Storage decision of 2026-11-16").

## Summary

Infrahub Community stores several owners per node, per attribute and per relationship field, and several sources per node, per attribute and per relationship field, separately on each branch. Infrahub reads inherited owners at query time: from profiles, from the object template copy and from the parent. Users read and set owners and sources through GraphQL, the Python SDK and object files. Community also defines the change check that Infrahub Enterprise replaces, the "applies to" setting, and the account group tree setting. In Community, owners restrict nothing. This plan holds no frontend change.

Technical approach (see [research.md](research.md)):

- Storage option E: `HAS_OWNER` edges from node and attribute vertices, `LineageSet` vertices for relationship fields and for the owners that profiles and object templates give, a `HAS_OWNER` edge to one shared `NoOwner` vertex for "no owner", and a `HAS_OWNER_SOURCE` edge for the template copy (R-1). No edge has a property.
- One package, `backend/infrahub/core/ownership/`, holds the models, the queries, the repository, the resolution, the writer and the filter (R-2). A local prototype of this package exists (spec, "What the prototype of option E holds").
- One batch read gives the owners that apply to all nodes and fields of a GraphQL request (R-3). A query that does not ask for owners reads none (FR-009).
- The diff, the merge and the conflict code get a separate path for owner edges, because they do not read edges from the node vertex today (R-9).
- The change check is an interface of Community with an implementation that allows everything. Six places in the mutations call it inside their transaction (R-14).
- Node sources use `HAS_SOURCE` edges from the node vertex (R-8). The prototype does not have them.
- Since 2026-12-01, an attribute holds several `HAS_SOURCE` edges, and a relationship field holds `HAS_SOURCE` edges from its `LineageSet` vertex (R-23). The list is the plural of the single `source` of today. The backend team chose this vertex on 2026-12-01 and renamed it from `OwnerSet` to `LineageSet`.
- Since 2026-12-01, links have no owners. The upgrade closes the owner edge of each link, and `properties { owner }` on links is deprecated and gives `null` (D-9).
- The kind migration must change: it keeps one edge only between two vertices, and a node can have the same account group as owner and as source (R-11).

## Technical Context

**Language/Version**: Python 3.14 (backend and Python SDK)

**Primary Dependencies**: FastAPI, graphene, Neo4j driver 6, Pydantic 2. No new dependency.

**Storage**: Neo4j. New vertex labels `LineageSet` (`OwnerSet` before 2026-12-01) and `NoOwner`. New edge types `HAS_LINEAGE_SET`, `HAS_TARGET_LINEAGE_SET` and `HAS_OWNER_SOURCE`. "No owner" is a `HAS_OWNER` edge to `NoOwner` (decision of 2026-11-27; a `HAS_NO_OWNER` edge type before). `HAS_OWNER` and `HAS_SOURCE` edges from the node vertex. Several `HAS_SOURCE` edges from an attribute vertex, and `HAS_SOURCE` edges from `LineageSet` vertices (R-23). One new attribute on `CoreObjectPermission`. Graph migrations and new indexes (see [data-model.md](data-model.md)).

**Testing**: pytest. Unit tests for pure logic, component tests with Neo4j through testcontainers, functional tests through GraphQL, query benchmarks in `backend/tests/query_benchmark/`.

**Target Platform**: Linux server

**Project Type**: Web service (backend) with the Python SDK submodule. No frontend change (spec, "Out of scope").

**Performance Goals**: SC-001 to SC-008 of the spec. The spike measures SC-009 and SC-010. SC-003 is not met today (spec, "Open questions").

**Constraints**:

- No change in behaviour, permissions or speed for a customer who does not use owners (FR-009, SC-001, SC-002, SC-007).
- All owner data is stored separately on each branch. The upgrade closes edges and deletes nothing.
- The change check runs inside the transaction of the mutation (D-13).
- Community gives no right to an Enterprise permission value (D-14).

**Scale/Scope**: the reference data set of the spec: 10,000 devices with 48 interfaces each, a location hierarchy 5 levels deep, 50 account groups that own nodes.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
|---|---|---|
| I. Schema-Driven Integrity | PASS with note | "Applies to", the action for changing owners and the global permission are in the core schema and the enums. Owner edges are graph metadata, like `HAS_OWNER` and `IS_PROTECTED` today. They are declared in `core/graph/schema.py`. See Complexity Tracking. |
| II. Branch-Safe by Default | PASS | All owner edges carry branch and time data. Each merge and rebase case of FR-030 gets a test. `LineageSet` and `NoOwner` vertices have no branch data. The two points that were open are decided: the rule for conflicts between owner changes (PD-1, R-9) and the design for two branches that create the same `LineageSet` (PD-5, R-21). |
| III. Type Safety & Explicit Contracts | PASS | Contracts in [contracts/](contracts/). Query results through frozen dataclasses. The change check is a typed interface. |
| IV. Test Discipline | FAIL, accepted | Unit, component and functional tests for each requirement. An integration Docker test for the schema migrations. No E2E test: the constitution asks for pytest-playwright tests in `tests/e2e/`, and this plan has no frontend change. The maintainer accepted this on 2026-11-27: the E2E tests come with the frontend work ([IFC-3638](https://opsmill.atlassian.net/browse/IFC-3638)), which is not part of these specs ([provisional-decisions.md](provisional-decisions.md), "Decision of 2026-11-27: E2E tests come with the frontend"). |
| V. Query Performance & Efficiency | PASS with measurement | One batch read for each request. No owner read without a request. Each new query gets `EXPLAIN` and `PROFILE` checks and a query benchmark. SC-003 is not met with the database filter (R-6). |
| VI. Security & Input Boundaries | PASS | Owner inputs are validated (FR-003). Cypher uses parameters. Community refuses Enterprise permission values at save time. At load time, it drops those that allow and keeps those that deny (R-15). |
| VII. Simplicity & Maintainability | PASS | No new mutation, no new dependency. Field sources use the existing `HAS_SOURCE` edge type and index (R-23). An index of the owners that apply is built only if the spike shows that SC-003 needs it. |

**Post-Phase 1 re-check**: principle II stays open until the decision tasks of Phase 1 are done. The design keeps the other gates. The work crosses these governance gates, and each one needs approval before a pull request (`AGENTS.md`, "Ask First"):

- Database structure change and graph migrations
- A change to the kind migration
- New database indexes
- Core schema change: `applies_to`, the action for changing owners, the global permission to manage ownership
- GraphQL schema change, with no new mutation
- Authentication and authorization change: the change check and the group tree setting
- A new configuration setting
- Python SDK submodule change. The pull request on the SDK repository comes first.

Approval of 2026-11-16: the maintainer approved each governance gate of this list. The maintainer also confirmed that E2E tests through the API meet principle IV of `dev/constitution.md`, and that user story 7 needs no E2E test ([provisional-decisions.md](provisional-decisions.md), "Decisions of 2026-11-16").

- The two open points of principle II have a decision: the conflict rule (PD-1) and the design for two branches that create the same `LineageSet` (PD-5).
- The depth limit of the walk to the parents is not decided (PD-3). Task T003 stays open for it.
- On 2026-11-16, the branches were not pushed and opened no pull request. Since then, pull request 1 (#11620) and pull request 2 (#11754) are open.

## Project Structure

### Documentation (this feature)

```text
dev/specs/infp-753-rbac-owners-option-e/
├── spec.md
├── plan.md              # This file
├── research.md          # Decisions R-1 to R-23
├── data-model.md        # Graph structure, core schema changes, domain model
├── quickstart.md        # Validation guide
├── measurements.md      # Created by the spike
├── contracts/
│   ├── graphql-schema.graphql
│   ├── object-file.md
│   └── change-check.md
├── checklists/requirements.md
└── tasks.md             # Created by /speckit-tasks
```

### Source Code (repository root)

"P" marks a file that the option E prototype already changes or adds. The prototype is not committed.

```text
backend/infrahub/
├── core/ownership/                          # P: new package
│   ├── constants.py                         # P: NoOwner UUID, depth limit, filter names
│   ├── models.py                            # P: OwnerState, OwnerOrigin, HolderKey, dataclasses
│   ├── queries.py                           # P: read and write queries
│   ├── repository.py                        # P: database access for owner states
│   ├── resolution.py                        # P: order of sources for a node and for a field
│   ├── resolver.py                          # P: batch read of the owners that apply
│   ├── writer.py                            # P: states, template copy, legacy `owner` write
│   ├── fields.py                            # Reserved field names of the changelog and the diff, in both directions
│   ├── input.py                             # P: owner kind check; the input parser is in pull request 2
│   ├── filter.py                            # P: owner filter in list and count queries (pull request 2)
│   ├── sources.py                           # Node and field sources: write. The filter is in pull request 2. The read is in queries.py
│   └── report.py                            # Upgrade report queries
├── core/constants/database.py               # P: new edge types
├── core/graph/schema.py                     # P: new vertices and edges
├── core/graph/index.py                      # Index for the diff of owner edges
├── core/graph/__init__.py                   # P: GRAPH_VERSION
├── core/attribute.py                        # P: several owners and several sources, deprecated `owner` and `source`
├── core/relationship/model.py               # No owner on links (D-9)
├── core/query/attribute.py                  # P: owner and source edges of attributes
├── profiles/node_applier.py                  # The profile as the only source of a value that it sets
├── core/query/node.py                       # P: owner filter in NodeGetListQuery
├── core/node/__init__.py                    # P: owner input, delete closes owner edges
├── core/node/create.py                      # P: template copy; change check for a create
├── core/diff/ownership_differ.py            # P: owner changes in the diff
├── core/diff/query/ownership.py             # P: diff query for owner edges
├── core/diff/calculator.py                  # P
├── core/diff/query_parser.py                # P
├── core/diff/query/bulk_merge.py            # P: merge of owner edges
├── core/diff/merger/merger.py               # P
├── core/diff/merger/exclusion_plan.py       # P
├── core/diff/conflicts_extractor.py         # Conflicts between owner changes
├── core/diff/enricher/labels.py             # Owner display labels in the diff
├── core/changelog/diff.py                   # Several owners in the changelog
├── core/migrations/graph/                   # Upgrade migrations (next free numbers)
├── core/migrations/query/lineage_set_attribute.py      # P
├── core/migrations/query/node_duplicate.py           # One edge for each edge type; outgoing owner and source edges
├── core/migrations/schema/attribute_name_update.py   # P
├── core/migrations/schema/node_attribute_remove.py   # P
├── core/migrations/schema/node_remove.py             # P
├── core/migrations/schema/node_kind_update.py        # Copy the new edge types
├── core/schema/definitions/core/permission.py        # applies_to, HFID, uniqueness
├── core/node/permissions.py                 # Save-time validation of Enterprise values
├── core/account.py                          # Load applies_to; group tree ancestors
├── core/constants/__init__.py               # PermissionAppliesTo, new action, new global permission
├── config.py                                # SecuritySettings: group tree setting
├── permissions/change_check/                # New: interface, Community class, models, collector
├── permissions/manager.py                   # Drop Enterprise permission values at load time
├── graphql/types/ownership.py               # P: output and input types
├── graphql/resolvers/ownership.py           # P: field resolvers
├── graphql/manager.py                       # P: fields, inputs, filters, deprecations
├── graphql/initialization.py                # P: resolver on the GraphQL context
├── graphql/mutations/main.py                # Change check for update and delete
├── graphql/mutations/attribute.py           # P: `owners` on attribute inputs
├── graphql/mutations/relationship.py        # Change check for add and remove
├── graphql/mutations/ipam.py                # Change check for the IP prefix delete
├── graphql/mutations/convert_object_type.py # Owners follow the conversion; change check
├── graphql/error_formatter.py               # One error for each refused item
├── graphql/queries/event.py                 # Owner labels in the activity log
├── workers/dependencies.py                  # Build the change check
├── cli/db_commands/ownership_report.py      # Lines of the upgrade report
└── cli/db.py                                # Upgrade report and group tree report

backend/tests/
├── unit/core/ownership/                     # Resolution order, input parsing
├── unit/permissions/change_check/           # Collector, Community class
├── component/core/ownership/                # Storage, resolver, filter, writer, sources
├── component/core/diff/merge/               # P: owner diff and merge scenarios
├── component/core/migrations/               # P: upgrade and schema migrations
├── component/graphql/metadata/              # P: GraphQL read and write of owners
├── component/permissions/                   # applies_to, group tree, change check calls
├── integration_docker/                      # Schema migrations on nodes with owners
└── query_benchmark/                         # SC-001 to SC-006, SC-008


python_sdk/infrahub_sdk/                     # Submodule
└── spec/object.py                           # node_metadata and field owners in object files

schema/schema.graphql                        # Regenerated
frontend/app/src/shared/api/graphql/generated/  # Regenerated by `pnpm codegen`, not edited
docs/docs/                                   # User documentation and generated reference
dev/knowledge/backend/                       # database-schema.md, permissions.md, mutations.md
changelog/                                   # Towncrier fragments
```

**Structure Decision**: the owner code goes into `backend/infrahub/core/ownership/`, where the prototype has it. The change check goes into `backend/infrahub/permissions/change_check/`, because it is a permission concern and Infrahub Enterprise replaces it. The GraphQL layer, the node layer and the mutation layer call both at their entry points.

## Delivery order

The order follows the priorities of the user stories, as tasks.md does. The step numbers are the delivery steps of the spec, so they are not in sequence. The pull requests do not follow these steps: each pull request holds one layer for all the steps (see "Pull requests").

1. Decisions: the approvals of the governance gates, the product decisions, and the open design points that block a phase (R-22).
2. API review of the names with the SDK maintainers and the consumers of the API (R-4, R-5).
3. Spike: build the storage of step 1 on a branch. Measure SC-003 to SC-006, SC-009 and SC-010 with plain Cypher queries, as the benchmark of 2026-11-09 did. Decide how the owner filter meets SC-003 (R-6). The spike ends before the first pull request.
4. Step 1 (P1.1): storage, resolution, GraphQL read and write of node owners, the owner filter, diff and merge, the upgrade (R-1 to R-6, R-9 to R-13).
5. Step 2 (P1.2): owners that profiles and object templates give (R-7).
6. Step 5: the change check, "applies to", and the permission report of each node (R-14 to R-16).
7. Step 3 (P1.3): owners of single fields, and the deprecated `owner` field (R-13).
8. Step 6: the account group tree setting and its report (R-17).
9. Step 4 (P1.4): node sources (R-8), and field sources (R-23).
10. Object files in the Python SDK, after the API review (R-18).
11. Docs, generated files and changelog fragments (R-20), and a second measure of SC-009 and SC-010 through the change check.

SC-001 and SC-002 are measured before any change (the "today" numbers) and again by the benchmarks of step 1.

## Pull requests

The work is cut by layer, not by user story. Five pull requests hold the layers, and a reviewer reads one group of layers at a time. tasks.md ("Pull Request Split") lists the tasks of each pull request.

The decisions, the API review and the spike produce no pull request. The spike branch is not merged.

| Order | Pull request | Content | Layers | Needs |
|---|---|---|---|---|
| 1 | Storage, branch and upgrade | Graph structure, `core/ownership/` (storage, resolution of node owners, node sources; the owner filter moved to pull request 2 on 2026-11-19), the copy of template owners at the create, query benchmarks, `dev/knowledge/backend/database-schema.md`. Diff, merge, conflicts, rebase and changelog of owners and sources. Graph migrations, schema migrations, the kind change, the object conversion, the upgrade report, the refusal of repositories as owners. Since 2026-12-01: the storage, diff, merge, changelog and migrations of field sources | Database layer, branch layer, upgrade | The spike. The storage option is decided: option E |
| 2 | GraphQL API | Types, resolvers, fields, inputs and filters, the deprecated `owner` and `is_protected`, owner labels in the activity log. No E2E tests (Constitution Check, principle IV). Since 2026-12-01: the `sources` input of attributes, the `sources` output of attributes and relationships, the deprecated `source`. Since 2026-12-14, no `field_owners` and the relationship input as an object are in a separate pull request, after the pull request on the SDK repository. Pull request 2 marks `field_owners`, `properties { owner }` of links and `_relation__owner` as deprecated | GraphQL layer | Pull request 1 |
| 3 | Permissions | The change check and its calls in the mutations, "applies to" and its graph migration, the permission report of each node, `dev/knowledge/backend/permissions.md` and `dev/knowledge/backend/mutations.md`. The account group tree: the setting, the permission queries, the report | Permission layer, account group tree | Pull request 2 |
| 4 | Sources from profiles and object templates | The sources that profiles and object templates give (FR-054, release 1.13): the storage on the target set, the profile and template appliers, the refresh of the nodes of a profile, the diff and the merge, and the inputs and outputs `target_sources` and `target_field_sources`. Decided on 2026-12-11 ([provisional-decisions.md](provisional-decisions.md), "Decision of 2026-12-11: pull request 4 holds the sources from profiles and object templates") | Database layer, branch layer, GraphQL layer | Pull request 3 |
| 5 | Object files | The backend part of the object files and the submodule pointer. Moved out of pull request 3 on 2026-12-07 ([provisional-decisions.md](provisional-decisions.md), "Decisions of 2026-12-07: scope of pull request 3") | Object files | Pull request 3, the pull request of the relationship input, and the pull request on the SDK repository |

Outside these 5 pull requests:

- The user documentation: the pages in `docs/docs/`. It is one pull request after the 5 others.
- The pull request on the SDK repository for the object files. It merges before pull request 5.
- The relationship input as an object, the removal of `field_owners` and the refusal of link owners (T161 to T164). It is one pull request after pull request 2, and it merges after the pull request on the SDK repository that sends the new relationship input (decision of 2026-12-14).
- The work of FR-055: the sources that attributes and relationships inherit from their node (tasks.md, Phase 15). Its pull request and its release are not decided.

Order of the pull requests:

- Each pull request needs the one before it.
- The branch layer and the upgrade are in pull request 1, so they merge before the GraphQL API. So no user can write owners that Infrahub cannot merge or migrate.
- Nothing reaches the API before pull request 2. Pull request 1 still changes some results for users: the list is in "What this split costs" below.
- The storage option changes pull request 1 only. Pull requests 2 and 3 are the same for option B and option E.
- Infrahub Enterprise can start its own work after pull request 3.
- If the target becomes 2 pull requests, pull requests 2 and 3 become one pull request.

Rules for every pull request:

- The tests of a layer are in the same pull request. Pull request 1 has one GraphQL test: `backend/tests/component/graphql/mutations/test_object_conversion.py` checks that the object conversion mutation keeps the owners and sources of a node. The mutation exists before the API of owners, so the test writes the owners through the storage layer.
- The Towncrier fragments are one consolidated set. They come in one step when all pull requests are in the feature branch, not in each pull request (decided on 2026-11-17, T149 in [tasks.md](tasks.md)).
- Each pull request regenerates the files that it changes.
- Each pull request leaves `stable` and `develop` releasable.

What this split costs:

- A user can set and read owners only after pull request 2.
- All owner types arrive together. Node owners cannot be released before field owners or node sources.
- Pull request 1 is the largest pull request, because it holds three layers.
- Pull request 1 has changes that users notice before the API exists:
  - The save of an attribute refuses an owner that is not an account or an account group, and the save of a link writes no owner. The graph migration `m087` ends the ownership of attributes by repositories on every branch, and deletes nothing. Since 2026-12-01, it also ends the owners of links in the same way (D-9).
  - Since 2026-12-01: in pull request 1 the save of a link writes no owner, and the refusal of a link owner in the API comes with the pull request of the relationship input (T161, moved out of pull request 2 on 2026-12-14). Between the two, the API accepts a link owner and stores nothing. Only the feature branch has this state.
  - The diff gives the owner of an attribute as a JSON list of the sorted owner IDs, for example `["<id>"]`. Before, the diff gave the owner ID alone.
  - A rebase needs a resolution in favor of the branch for a conflict of an owner list or a source list, as for the value of an attribute. The rebase then writes the list of the branch again, so the branch keeps its own list (decision of 2026-12-11).
  - The new command `infrahub db ownership-report`.
  - The diff gives the source of an attribute as a JSON list of the sorted source IDs, as it gives the owner (R-23).

Not decided: the base branch of the pull requests (`develop` or a feature branch).

## Changes of 2026-11-30 and 2026-12-01

Product reviewed the GraphQL shape on 2026-11-30, and the maintainer decided the storage and the split on 2026-12-01 (spec, "Session 2026-11-30" and "Session 2026-12-01"). The backend team chose the vertex for the sources of a relationship on 2026-12-01, and the maintainer decided the removal of link owners the same day. Pull request 1 (#11620) and pull request 2 (#11754) are open, so each change adds commits to an open pull request.

| Change | Layer | Pull request |
|---|---|---|
| Remove `field_owners` from `NodeMetadataInput`. `FieldOwnersInput` stays for `target_field_owners` | GraphQL | 2 |
| Each relationship input becomes an object: `peer` or `peers`, `owners` and `sources`. Breaking change, in one release, with no deprecated copy of the current inputs | GraphQL, mutations | 2 |
| A `sources` input next to `value` on each attribute, and a `sources` output on each attribute and relationship field type | GraphQL | 2 |
| The attribute `source` output and input are deprecated. The output gives the number pool that tracks the value, else the source when the list holds exactly one, else `null`. `sources` lists that pool first (2026-12-15) | GraphQL | 2 |
| Several `HAS_SOURCE` edges from an attribute vertex, with the write and the read (R-23) | Database | 1 |
| The sources of a relationship: `HAS_SOURCE` edges from its `LineageSet` vertex (decision of 2026-12-01, R-23) | Database | 1 |
| Rename `OwnerSet` to `LineageSet`, `HAS_OWNER_SET` to `HAS_LINEAGE_SET` and `HAS_TARGET_OWNER_SET` to `HAS_TARGET_LINEAGE_SET`, with the indexes, classes, files and tests that carry the name. No migration: pull request 1 is not released | Database | 1 |
| A graph migration closes the `HAS_OWNER` edges from `Relationship` vertices on every branch and prints the counts. The write of a link writes no owner. The upgrade report and the upgrade note say that the upgrade removes these owners (D-9) | Upgrade | 1 |
| `properties { owner }` on links is deprecated and gives `null`. A write of a link owner is refused with an error that points to `owners` on the relationship input (D-9) | GraphQL | 2 |
| The profile sets the list of a value that it sets to the profile alone, and clears it as today. Since 2026-12-10, pull request 4 puts the sources that the profile gives before the profile (FR-054) | Database | 1 |
| Diff, merge, conflicts, rebase and changelog of field sources, with the owner path of R-9 | Branch | 1 |
| The kind migration and the schema migrations keep the field sources (R-11) | Upgrade | 1 |

Order and dependencies:

- The pull request 2 changes for field sources need the pull request 1 changes. Pull request 2 rebases on pull request 1 after them.
- The removal of `field_owners` and the deprecation of `source` need nothing from pull request 1.
- The relationship input breaks the current clients. The Python SDK and the frontend change in separate tickets, and the server change ships in the same release as these changes, or after them.
- Infrahub writes nodes through the Python SDK of the `python_sdk` submodule, for example in the import of a repository. So the relationship input is a separate pull request that merges after the SDK sends the new input (decision of 2026-12-14).
- The inputs of profiles and object templates do not change until their separate review.

## Write paths and the change check

| Path | Change check |
|---|---|
| Create, update, upsert and delete of the generic mutations, and the mutation subclasses that call the generic code | Called (R-14) |
| `RelationshipAdd`, `RelationshipRemove` | Called (R-14) |
| IP prefix delete | Called by its own call, because it does not use the generic delete (R-14) |
| Object conversion (`ConvertObjectType`) | Called as a delete and a create (R-14) |
| Profile values applied to nodes, computed attributes, template components, pool allocations, merges | Not called (FR-046) |
| Generators and repository imports | Called with the account of the task worker (spec, "Assumptions") |

## Known gaps of this plan

- SC-003 is not met with the database filter. The spike decides between a faster query and an index of the owners that apply (R-6). If it chooses the index, its tasks are added to tasks.md before Phase 3.
  - Result of the spike (2026-11-12): the filter starts from the owner, and no index is built (PD-8). On the first data set of option E, SC-003 was not met for a filter that matches 59,900 interfaces or more ([measurements.md](measurements.md)).
  - Decision of 2026-11-16 (PD-8): the filter stays as built, with no index. The limit of the full-size run below is accepted for this phase.
  - Result of the full-size run of the common benchmark (2026-11-14), on the common data set: SC-003 is met for a filter that matches up to 59,900 interfaces, and not met for 101,462 interfaces or more ([measurements.md](measurements.md#full-size-run-of-the-common-benchmark-tasks-t144-and-t145)).
- Three rules have a decision since 2026-11-16 ([provisional-decisions.md](provisional-decisions.md)): the conflicts between owner changes (FR-030, PD-1), the result of two writes at the same time (FR-032, PD-2), and the audit metadata of an owner change (FR-053, PD-4).
- The depth limit of the walk to the parents (E-16) is not decided. The engineering review decides it, and the value of 16 parents stays provisional (PD-3).
- The finding on the kind migration (R-11) comes from a read of the query. No test proves it.
- The design for two branches that create the same `LineageSet` at the same moment was a proposal (R-21). The decision of 2026-11-16 confirms it as built (PD-5).
- The prototype does not hold node sources, object files, the change check, "applies to" or the group tree. It was not checked for a rebase with conflicts, for two branches merged one after the other, or for a node kind change.
- The GraphQL shape of node sources and of the permission report is a proposal of this plan (R-8, R-16). The engineering design gives the shape of owners only.
- The Infrahub Enterprise repository is not on the dev VM. How Enterprise replaces the Community class was not checked there (R-14).
- The backend team chose the vertex for the sources of a relationship on 2026-12-01 (R-23), so the tasks for these sources can start.
- Field sources (R-23): it is not verified how the kind migration and the schema migrations keep several `HAS_SOURCE` edges of one attribute and the `HAS_SOURCE` edges of a `LineageSet`. Each gets a test.
- The inputs of profiles and object templates (`target_owners`, `target_field_owners`, `target_field_ownership`) wait for their separate review. A change there adds tasks.
  - Since 2026-12-11, the inputs for the sources that profiles and object templates give are `target_sources` and `target_field_sources`, in pull request 4 (tasks T169 to T171).
- The `python_sdk` submodule is not checked out in this worktree. The file names of the SDK come from the earlier draft (R-18).

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| Owner data as graph edges, not as schema attributes or relationships (principle I) | Each owner must diff and merge as one item on each branch, and "find the nodes of one owner" must not read every owner list | A JSON list in a metadata attribute (option A) is ruled out: Infrahub must read every owner list to find the nodes of one owner. A schema relationship on every kind changes every GraphQL type and loses deleted owners |
| `LineageSet` vertices without branch data (principle II) | One set for each key must stay after the merges of several branches | Edge properties on `HAS_OWNER` (option B): see the sibling plan. The kind migration keeps one edge for each pair of vertices and loses the properties. With node sources, option E also needs a change to the kind migration (R-11) |
| A separate diff and merge path for owner edges | The diff and the merge do not read edges from the node vertex today | Reuse of the attribute pipeline needs owner lists in attribute vertices, which is option A |
