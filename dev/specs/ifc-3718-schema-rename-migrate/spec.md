# Feature Specification: Rename schema elements by previous name with a `migrate` block

**Feature Branch**: `feat-schema-rename-by-name-ifc-3718`

**Created**: 2026-12-09

**Status**: Draft

**Input**: Epic [IFC-3718](https://opsmill.atlassian.net/browse/IFC-3718) implements the product
card [INFP-725](https://opsmill.atlassian.net/browse/INFP-725). The sources are:

- the product card [INFP-725](https://opsmill.atlassian.net/browse/INFP-725);
- the [engineering design doc](https://app.notion.com/p/opsmill/INFP-725-Rename-schema-elements-by-previous-name-400228b830258115971ad663ba0b6801);
- the [solution overview](https://app.notion.com/p/opsmill/aff228b83025839b8a0b015a30a4dbb2).

## Context

A schema owner renames a node, generic, attribute or relationship by listing its previous names in
a `migrate` block in the schema file, instead of copying the element's UUID into `id`.

### The people who use this feature

Schema owners who load schemas with `infrahubctl` or the Git integration. Many run one instance per
environment, for example dev, int, pre-prod and prod.

### The problem today

- Each rename means finding the element's UUID in Infrahub and pasting it into `id`.
- A UUID is valid on one instance only, so the team keeps one schema file per instance. This does
  not fit loading through the Git integration.
- A UUID copied from another instance does not exist on the target instance. Infrahub removes it
  from the file and returns a warning, and the load creates a new, empty element instead of
  renaming the existing one.

With this feature, one schema file renames the element on every instance, and the load reports
which renames were applied and which matched nothing.

### Guiding principle

`migrate` is a shortcut for the existing rename by `id`, not a new way to rename. Infrahub resolves
each entry to the `id` of the existing element on the target branch. From then on, the load is
identical to a rename written with that `id`: the same diff, constraint checks, migrations,
recorded schema change operations and data result. Known limitations of renaming by `id` apply to
`migrate` unchanged (see Out of Scope).

New behaviour is limited to:

- resolving entries to an `id`;
- checks on the file alone;
- outcome messages;
- storing the entries and clearing them;
- including them in schema export.

**The one exception**: `migrate` on an inherited attribute or relationship at node level fails the
load (FR-008). Renaming by `id` accepts the same edit today, and the result is not defined.

### Delivery

The three user stories belong to this one specification and are implemented in a single
implementation run.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Rename by previous name with `infrahubctl` (Priority: P1)

The schema owner adds `migrate` entries to the renamed elements, runs `infrahubctl schema check` to
view the renames, then runs `infrahubctl schema load` with the same file on each instance.

**Why this priority**: This is the rename itself. It removes the UUID lookup and the per-instance
schema files. The Git integration and export stories build on the same resolution.

**Independent Test**: Load one schema file that renames `InfraDevice` to `DcimDevice` and `name`
to `hostname` on three instances: one with the previous names and data, one that already has the
new names, and one that is empty. Compare the stored schema, the data and the returned messages.

**Acceptance Scenarios**:

1. **Given** an instance where node `InfraDevice` has data and an attribute `name`, **When** the
   owner loads a file that defines `DcimDevice` with `migrate: [{namespace: Infra}]`, and
   attribute `hostname` with `migrate: [{name: name}]`, **Then** the node and the attribute are
   renamed, all data is kept, and the response has one information message per renamed element.
2. **Given** the same file and an instance that already has `DcimDevice` with `hostname`, **When**
   the owner loads the file, **Then** nothing is renamed and nothing is reported about the rename.
   The first such load stores the `migrate` entries, which is a schema change of the `migrate`
   property only. Later loads of the same file change nothing.
3. **Given** the same file and an empty instance, **When** the owner loads the file, **Then**
   `DcimDevice` is created, and the response has one warning that names each element whose entries
   match nothing. The warning says that it is expected on a new environment.
4. **Given** the file of scenario 1, **When** the owner runs `infrahubctl schema check` against the
   instance of scenario 1, **Then** the response has the same information messages as the load,
   and the diff shows `migrate` as an added property of each renamed element.

---

### User Story 2 - View rename outcomes in the Git integration (Priority: P2)

The schema owner commits the file to a repository connected to Infrahub, and views the outcomes in
the details of the schema load task.

**Why this priority**: Teams that load schemas through the Git integration do not read the server
response. The schema load task already logs every warning that the server returns, so this story
needs the rename outcomes to reach that log with the element they name.

**Independent Test**: Commit a schema with a `migrate` entry that matches nothing to a repository
connected to an instance with data, and read the log of the schema load task.

**Acceptance Scenarios**:

1. **Given** a repository whose committed schema has a `migrate` entry that matches nothing on an
   instance with data, **When** the Git integration loads the schema, **Then** the schema load task
   log shows the warning and names the element.
2. **Given** a repository whose committed schema renames an element through `migrate` on an
   instance that has the previous name, **When** the Git integration loads the schema, **Then** the
   schema load task log shows the information message for the rename.

---

### User Story 3 - Carry renames through schema export (Priority: P3)

The schema owner exports the schema from an instance where the rename is applied, and loads the
export into another instance that still has the previous name.

**Why this priority**: Export is how a schema moves between instances when the source file is not
at hand. Without the stored entries, the export would create a new, empty node on an instance that
still has the previous name.

**Independent Test**: Export from an instance with stored entries on `DcimDevice`, then load the
export into an instance that has `InfraDevice`, and check that no new node is created.

**Acceptance Scenarios**:

1. **Given** an instance with stored `migrate` entries on `DcimDevice`, **When** the owner exports
   in `BRIEF` or `FULL` mode and loads the file into an instance that has `InfraDevice`, **Then**
   the node is renamed and no new node is created.
2. **Given** an instance where an element has no stored `migrate` entries, **When** the owner
   exports in either mode, **Then** the export has no `migrate` block for that element.

---

### Edge Cases

- **Several renames in one load**, for example a node and one of its attributes: the attribute is
  looked up under the node's previous kind.
- **A relationship elsewhere still uses the previous kind as its peer**: the existing validator
  rejects the file. No change.
- **Stored entries refer to names that no longer exist**: no message and no error.
- **A typo in an entry is reported on the first load only**: on an instance with data, the first
  load matches nothing, creates the element and warns (scenario 3). Every later load finds the new
  name and reports nothing (scenario 2), so the typo is not reported again, and the previous
  element keeps its data under its previous name. This follows from FR-005 and FR-014 and is
  accepted: the design doc lists it as a cost of D2.
- **A previous name is reused for a new element**: allowed only after the entry is removed from
  every element's `migrate` list in the file (FR-008).
- **A previous name is reused while the entry is still stored**: the check of FR-008 reads only the
  loaded files. When the owner deletes the `migrate` key instead of loading `migrate: []`, the
  entry stays stored (FR-013), and a later load can reuse the previous name. The instance then
  works, but its schema export holds both the entry and the reused name, and loading that export
  fails under FR-008. This is accepted and documented (FR-020): once all instances have the
  rename, the owner clears the entries with `migrate: []`.
- **Only the name is changed, with neither `migrate` nor `id`**: a new, empty element is still
  created, as today.
- **An older `infrahubctl`**: rejects a file with `migrate` before sending it.
- **An older SDK that sends a file with `migrate` through its schema load call**: the call does not
  validate the file, so Infrahub applies the load. The SDK then cannot read the new message types
  in the response and reports an error, although the load is applied. The changelog asks users to
  upgrade the SDK with Infrahub (FR-021).
- **A previous name and the new name both exist** (scenario 4): the load fails with an error that
  names the elements (FR-007).
- **More than one previous name of one element exists** (edge case 7): the load fails with an error
  that names the elements (FR-007).
- **Two elements list the same previous name** (edge case 8): the load fails before any lookup on
  the instance (FR-008).
- **An entry refers to the element's own new name**, including a node or generic entry that sets
  neither field (edge case 9): the load fails before any lookup on the instance (FR-008).
- **Copies of the entries in `GET /api/schema`**: processing copies a generic's attributes and
  relationships to the nodes that inherit them, and builds profile and template kinds from the
  node, so `migrate` can show on those copies. They are not exported and not used for renames.
- **The same kind is defined in several files**: the rename is resolved once per element and
  applied to every definition, whatever the file order (FR-009).
- **Two branches change the `migrate` list of the same element differently**: the branch merge
  reports a conflict through the existing conflict handling (FR-015).

## Requirements *(mandatory)*

### Functional Requirements

#### The `migrate` block in the schema file

- **FR-001**: System MUST accept a `migrate` list on nodes, generics, attributes and relationships:
  - in `infrahubctl`;
  - in the Git integration's offline validation;
  - on the server;
  - in the published JSON schema that editors use to validate schema files.

  The entries:
  - On nodes and generics, an entry has an optional `name` and an optional `namespace`.
  - On attributes and relationships, an entry has `name`.
  - `migrate` is not accepted on `extensions.nodes`, nor on their attributes and relationships. A
    file that sets it there fails the load (FR-008).
- **FR-002**: For a node or generic entry, System MUST take any field the entry leaves out from the
  element definition, to get the previous kind.

#### Resolving the rename and the load outcomes

- **FR-003**: System MUST resolve entries against the schema of the target branch only, and set the
  matched element's `id` before the existing load runs. Verify: a rename with `migrate` and the
  same rename with `id` give the same stored schema, data and recorded operations, except the
  stored `migrate` entries and the operation that sets them. The two schemas behave the same.
- **FR-004**: When a previous name exists and the new name does not (scenario 1), System MUST
  rename the element and report one information message per renamed element. This applies to both
  `schema check` and `schema load`.
- **FR-005**: When no previous name exists and the new name does (scenario 2), System MUST rename
  nothing and report nothing. It stores the `migrate` entries as FR-013 describes, so the first
  such load is a schema change of the `migrate` property only.
- **FR-006**: When neither a previous name nor the new name exists (scenario 3), System MUST create
  the element. Each load reports one such warning, which names every element of the load in this
  case and says that it is expected on a new environment. The load succeeds. The warning has no file path, because the server does not
  receive file names.
- **FR-007**: System MUST fail the load with an error that names the elements involved when:
  - a previous name and the new name both exist (scenario 4);
  - more than one previous name of one element exists (edge case 7);
  - an entry of a node attribute or relationship names a field that the node inherits from a
    generic, because `migrate` does not move a field from a generic to a node. Decided on
    2026-12-16 from the review of pull request #12032; before, the load created the field and
    returned the `migrate_not_found` warning.
- **FR-008**: System MUST fail the load before any lookup on the instance, in both `check` and
  `load`, when:
  - a kind or name is reused while another element still lists it in `migrate`. For attributes and
    relationships, this applies within the same node or generic only: an attribute `name` listed
    in `migrate` on one node does not block an attribute `name` on another node;
  - an element sets both `id` and a `migrate` list with entries. The error tells the user to
    remove `id`. A `null` or `[]` with `id` is accepted, because a schema read back from the API
    carries both on every element. Decided on 2026-12-15 after CI found the refusal broke loads of
    such schemas;
  - two elements list the same previous name (edge case 8);
  - an entry refers to the element's own new name, including a node or generic entry that sets
    neither field (edge case 9);
  - `migrate` with entries is set at node level on an inherited attribute or relationship. The
    error names the generic, where the entries are set. A `null` or `[]` there is accepted and
    changes nothing, because a schema read back from the API carries it on every inherited field.
    Decided on 2026-12-15, replacing the refusal of any value. The field counts as inherited
    only when the stored node inherits it under the new name or a previous name, because a schema
    file defines every field it lists on a node. A list on a field that the node overrides, or on
    any field of a node that the branch does not have, is accepted, so an export that holds a
    renamed override loads on a new instance. The generics and nodes of the files are looked up
    under their previous kinds too. Decided on 2026-12-16 from the review of pull request #12032;
  - a `migrate` list with entries is set on an element with `state: absent`. A `null` or `[]` is
    accepted. Decided on 2026-12-16 from the review of pull request #12032, replacing the refusal
    of `[]`;
  - an entry lists a previous name that the load marks `state: absent`, so the load would rename
    and remove the same element. For attributes and relationships, this applies within the same
    node or generic only. Decided on 2026-12-15 after a review;
  - two files give different `migrate` lists for the same element. `null` and `[]` count as the
    same empty list, so an empty list in one file and a list with entries in another also fail the
    load. A file that leaves out the key does not count;
  - an entry names a restricted namespace, such as `Core`. The error names the namespace;
  - `migrate` is set on an extension in `extensions.nodes`, or on one of its attributes or
    relationships.
- **FR-009**: When the same kind is defined in several files, System MUST resolve the rename once
  per element and apply the same `id` to every definition of it, so the result does not depend on
  file order.
- **FR-010**: When a load renames an element through `migrate`, System MUST find the element's
  stored values under its previous name wherever the load compares stored values with the file.
  This includes the handling of kept values from PR #11879.
- **FR-011**: `migrate` set on a generic's attribute or relationship MUST behave like the same
  rename by `id` on the generic.

#### Storing and clearing entries

- **FR-012**: System MUST store the `migrate` entries with the schema element and return them in
  `GET /api/schema`.
- **FR-013**: How a load changes the stored entries:
  - When a loaded element has a `migrate` key, its list MUST replace the stored list. `[]` and
    `null` remove all stored entries, and an entry left out of the list is removed.
  - When the key is absent, the stored entries MUST be kept, and no `kept_value` warning is
    returned.
  - A key with no value, such as `migrate:`, counts as an absent key in a file that `infrahubctl`
    or the Git integration reads, as it does for every other schema field. Only `migrate: null`,
    `migrate: ~` or `migrate: []` removes the stored entries.

  Verify: each case (a list, `[]`, `null`, a key with no value, an entry left out, an absent key)
  gives the stored list
  above, and the load passes the comparison between the merged build and the replayed build of
  PR 11640 (see Assumptions).
- **FR-014**: System MUST rename using only the `migrate` entries in the loaded files, never the
  stored entries.
- **FR-015**: When two branches change the `migrate` list of the same element differently, the
  branch merge MUST report a conflict through the existing conflict handling. The lists are not
  combined. Verify: a test that changes the list differently on two branches and merges.
- **FR-022**: The diff from `infrahubctl schema check` MUST show `migrate` as an added or changed
  property of the element.
- **FR-023**: A change to `migrate` alone MUST NOT trigger a data migration or a constraint check.

#### Export, upgrade and reporting

- **FR-016**: Schema export MUST include the stored `migrate` entries in both `BRIEF` and `FULL`
  modes, and leave out the block for an element that has no entries.
- **FR-017**: The upgrade MUST add `migrate` to every stored schema node, generic, attribute and
  relationship through a graph migration, without changing user data. Files without `migrate` MUST
  load as before.
- **FR-018**: The Git integration's schema load task MUST log the information messages of FR-004
  and the warnings of FR-006, each with the element it names. The task already logs every warning
  that the server returns for a schema load, so this holds when the SDK that the Git integration
  uses can read the new message types (FR-019).
- **FR-019**: The SDK MUST accept warning types it does not know and print them, instead of failing
  to parse the response.

#### Documentation and changelog

- **FR-020**: The documentation MUST:
  - replace the UUID procedure in "Rename existing elements" (`docs/docs/schema/migration.mdx`)
    with `migrate`;
  - update the rename step in `build-your-first-schema.mdx`;
  - describe the `migrate` block, how long to keep entries, and how to remove them with
    `migrate: []`;
  - recommend clearing the entries with `migrate: []` in the release after the last instance has
    the rename, and explain that deleting the key keeps the stored entries, so a previous name
    reused later makes the schema export fail to load (see Edge Cases);
  - recommend running `infrahubctl schema check` against each instance before merging a schema
    change that adds `migrate`, because a typo in an entry is reported on the first load only.
- **FR-021**: Changelog fragments MUST cover:
  - renaming by `migrate`, including how to remove stored entries;
  - upgrading `infrahubctl` and the Python SDK together with Infrahub, because an earlier SDK
    reports an error on the new message types after Infrahub has already applied the load.

### Key Entities

- **Schema element** (node, generic, attribute, relationship): existing. Gains the stored `migrate`
  property.
- **`migrate` entry**: new. One previous name of an element: `name`, plus `namespace` on nodes and
  generics.
  - A schema load that has the key creates and replaces the entries.
  - A load without the key keeps them.
  - `[]` or `null` removes them.
- **Schema warning**: existing. Gains new types for the "renamed" information message and the "not
  found" warning.
- **Schema change operation** (PR 11640): existing. A rename through `migrate` is recorded as the
  same rename operation as a rename by `id`, plus an operation that sets `migrate`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A schema owner renames a node and one of its attributes, and loads the change on
  three instances, without opening Infrahub and with no instance-specific value in the file. The
  three instances are:
  - one with the previous kind and data;
  - one that already has the new kind;
  - one that is empty.
- **SC-002**: On an instance with data, a rename through `migrate` keeps all of the element's data,
  as a rename by `id` does.
- **SC-003**: On every load where neither a previous name nor the new name exists and the instance
  has data (scenario 3), the schema owner views a warning that names the element. Later loads of
  the same file find the new name and report nothing (see Edge Cases). This holds in both `infrahubctl` and the
  Git integration's schema load task.
- **SC-004**: A schema exported from an instance with stored entries, then loaded into an instance
  that still has a previous name, renames the element and creates no new element.
- **SC-005**: Schema files without `migrate` give the same load result, diff and messages as
  before.

## Constitution Alignment

- **I. Schema-Driven Integrity**: renames reuse the `id` rename path and its migrations.
- **II. Branch-Safe by Default**: entries are resolved against the target branch only. Merge
  behaviour is the existing conflict handling, and a test verifies it (FR-015).
- **IV. Test Discipline**: deviates on purpose.
  - Tests are unit tests (matching and the checks on the file, against an in-memory schema branch)
    plus extensions of `backend/tests/integration/schema_lifecycle/`.
  - The integration tests cover the scenarios, the export round trip, the branch merge, the graph
    migration and the clearing rules.
  - There are no E2E or UI tests, because the feature has no web UI and is reached only through
    `infrahubctl` and the Git integration.
  - The graph migration is tested in `schema_lifecycle`, not with the component test that
    `dev/guides/backend/creating-migrations.md` asks for.
  - Patrick Ogenstad approved this deviation on 2026-12-11.
- **VII. Simplicity & Maintainability**: no new way to rename. Entries resolve to the existing `id`
  path.

## Governance Gates Crossed

- [x] Database schema or migration change: a graph migration adds `migrate` to stored schema
  elements.
- [ ] GraphQL schema change: ruled out. Stored schema kinds are not in `schema/schema.graphql`.
- [x] API change (REST):
  - `migrate` in `GET /api/schema` and `/api/schema/export`;
  - new `SchemaWarningType` values;
  - regenerated `schema/openapi.json` and frontend REST types.
- [ ] New dependency: ruled out.
- [ ] CI/CD change: ruled out.
- [ ] Authentication or authorization change: ruled out.
- [x] Submodule: an SDK PR to `infrahub-develop` merges before the `python_sdk` pointer bump. It
  carries the regenerated models and the enum that accepts unknown values.

## Assumptions

- **Builds on PR #11795 and PR #11879**, which are on `develop`. The implementation reuses their
  conventions:
  - the raw payload, to tell an absent key from a stated one;
  - the pass that adjusts the candidate schema after it is loaded;
  - the clearer that the candidate builder runs before processing (moved there by PR #11982), and
    the cleared paths that the operation builder counts as stated, extended to node and generic
    properties;
  - the warning types.
- **PR 11640 is the load path.** The schema change history merged on 2026-11-24. Each load builds
  the candidate schema twice, by merging the files into the branch schema and by replaying the
  recorded operations, and fails with an internal error when the two differ. Both of these MUST
  pass that comparison:
  - a rename through `migrate`;
  - each clearing case of FR-013. The clearing rule therefore belongs where both builds apply it,
    not in the step that resolves the entries, because a change made in that step alone gives two
    different lists of entries.
- **A merge replays the schema changes of both branches.**
  [IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623) (#11943, on `develop` since
  2026-12-11) applies the stored schema changes of each branch one at a time and leaves the stored
  schema vertices out of the graph merge (`dev/knowledge/backend/schema-change-merge.md`). A
  `migrate` change reaches the default branch as the property operation of the load that made it.
  The design doc notes that replaying a property replaces its whole value, so FR-015 holds only
  because the diff still reports the conflict on the schema vertex: `ConflictDecider` refuses a
  merge until a proposed change selects a branch for the conflict, so a merge without a proposed
  change is refused. The FR-015 test confirms this.
- **The recorded schema change history does not replace `migrate`**, because the history is not in
  the schema file. Export reads the stored entries, not the history.
- **Information messages go into a list named `warnings`.** The design doc (D6) accepted this.
  Renaming the list would break the REST contract.
- **Regenerated files**:
  - `backend.generate`, then the SDK models;
  - `schema.generate-jsonschema`, which covers `openapi.json` and the published JSON schema for
    schema files, then the frontend REST types;
  - `docs.generate`, after which the schema reference pages list `migrate`.
- **The Schema Manager skill** lives outside this repository, and its owner updates it.

## Out of Scope (v1)

These limitations of renaming by `id` apply to `migrate` unchanged:

- A rename and a constraint change in one load are not validated against the data
  (`backend/infrahub/core/validators/attribute/optional.py::AttributeOptionalUpdateValidatorQuery`
  matches the attribute by its new name).
- A rename on a generic does not migrate the profiles of the nodes that inherit it
  (`backend/tests/unit/core/schema_change/test_applier_known_bugs.py::test_a_rename_on_a_generic_migrates_the_profiles_of_the_inheriting_kinds`).
- A relationship rename on a generic does not reach the nodes that inherit it
  (`test_applier_known_bugs.py::test_a_relationship_rename_on_a_generic_alone_reaches_the_inheriting_kinds`).
- A rename combined with moving an attribute between a generic and its nodes.
- A node-level rename by `id` of an inherited attribute or relationship. It stays accepted, with an
  undefined result.

Also out of scope:

- **Deprecating `id` for renames**, including a warning when `id` renames an element. The solution
  overview records that Baptiste favours a warning. It needs a check of the other uses of `id`
  first, and it is tracked as a follow-up.
- Aliases that keep previous names usable in GraphQL queries, transforms or artifacts.
- A history of names that Infrahub records on each rename.
- Showing `migrate` entries in the web UI.
- An export option that leaves out `migrate`.

## Follow-ups

- **ADRs**:
  - D1, D2 and D12: renames are resolved to `id` before the loader, the entries are stored, and
    only the entries in the loaded files are read.
  - D13: option B, the loaded list replaces the stored list.
- **Bug tickets**:
  - Constraint checks run against the new name before the rename migration.
- **Deprecating `id` for renames**: a ticket that records Baptiste's position from the solution
  overview and the check of other uses of `id` that it needs.
- **INFP-725 and the solution overview**: update them with the decisions in this spec.
- **Knowledge doc**: a `dev/knowledge/backend/` file for schema loading and renames.
- **Schema Manager skill**: its owner updates it.

## Open Questions

None. Decided on 2026-12-15:

- A conflicting `migrate` change on two branches is a schema conflict that the user resolves
  before the merge (FR-015). A test confirms it on the merge replay of IFC-3623 (see Assumptions).
- `migrate` with no entries gets no handling of its own: the read endpoints and the export treat
  it as any other property with no value.
