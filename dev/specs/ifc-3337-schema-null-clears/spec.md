# Feature Specification: Clear a schema value by loading an explicit null

**Feature Branch**: `schema-null-clears-ifc-3337`

**Created**: 2026-11-16

**Status**: Draft

**Input**: Idea brief "Clear a schema value by loading an explicit null". Seed: IFC-3337, with the proposal in Patrick's comment of 26 October 2026, which extends the scope from attribute parameters to other schema values such as `default_value`.

## Overview

A schema author who set a value on an attribute or a relationship in a schema file, such as `parameters.regex` on a Text attribute, cannot remove it by loading the schema again, on main or on a branch. When they remove the key or set it to `null`, `infrahubctl` reports "already up to date". The workarounds each leave the loaded schema different from the file, or discard all the other work on the branch.

After this change, a `null` on an attribute's `parameters` (or a field inside it), `default_value`, `computed_attribute` or `enum`, or on a relationship's `common_parent`, removes the stored value, and the schema loaded in Infrahub matches the file. A missing key keeps today's behavior, except for `optional` (FR-003), and the load response now warns when a missing key leaves a stored value in place (FR-012). In a schema file, a key with no value counts as a missing key, so only a written `null` clears a value (FR-013).

## Clarifications

### Session 2026-11-16

- Q: When a branch clears a value and main changed the same value after the branch was created, what do the merge and proposed-change checks use? → A: Nothing specific to this feature. The clear behaves like any other schema value that both branches changed: the diff reports a conflict, and the schema author resolves it before the merge.
- Q: What does `parameters: null` do on a NumberPool attribute, which FR-001 leaves off the allow-list? → A: The load ignores the `null`, keeps the stored NumberPool parameters and adds a warning in `warnings`, as FR-006 does for any field off the allow-list. IFC-3337 does not state why the NumberPool parameters are excluded; the reason recorded in FR-001 comes from the code.
- Q: Should a Git repository sync log the warnings that the schema load returns? → A: Yes. The sync logs every warning in the load response, and each warning must appear in the task log of the repository sync, where the schema author views the sync's other messages. Refined on 2026-11-18: the warnings that the sync's own validation already logs are not logged a second time (FR-010).

### Session 2026-11-30

- Q: The load still keeps a value when its key is removed from the file, and reports that the schema is already up to date. Is a message about the kept value a warning or an information message? → A: A warning, in the existing `warnings` field, with its own type `kept_value` (FR-012). The load is valid, but the file no longer describes the stored schema, which IFC-3337 asks to be told about. An information message would need the new response field that Out of Scope defers.

### Session 2026-12-03

- Q: In YAML, a key with no value, such as `parameters:`, is read as `null`, so during the quickstart walk an empty `parameters:` key cleared every parameter with no warning. Should an empty key clear a value? → A: No, not for now. In a schema file that `infrahubctl` or a Git repository sync reads, a key with no value counts as a missing key, so only a written `null` clears a value (FR-013). Whether an empty key should also clear can be decided later.
- Q: The schema export now runs on the server (`GET /api/schema/export`, #11745), and `infrahubctl schema export` calls it, so the SDK code that FR-011 changed no longer exists. What does FR-011 require of the export? → A: Nothing new. The `FULL` mode writes `optional: false` on a required attribute. The `BRIEF` mode, the default, leaves it out, and the export documentation already tells the schema author to use `FULL` for an instance that already holds the nodes, because a value that `BRIEF` leaves out does not replace a different value on the target. FR-011 keeps the requirement on `infrahubctl schema format --strip-defaults`, and SC-005 is checked with a `FULL` export.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Remove an attribute parameter on a branch and merge the branch (Priority: P1)

The schema author sets `parameters.regex: null` on a branch and loads the schema. They then add data that the old regex rejects, open a proposed change and merge it into main.

**Why this priority**: Removing a validation rule is the case reported in IFC-3337. It also crosses the branch merge and the proposed-change checks, so it covers the riskiest part of the change.

**Independent Test**: Run the scenario end to end on a branch and on main, and read the schema with `GET /api/schema/<kind>` after each step.

**Acceptance Scenarios**:

1. **Given** an attribute with `parameters.regex` set on main, and a branch created from main, **When** the schema author loads `parameters.regex: null` on the branch, **Then** the branch schema has no regex.
2. **Given** the branch from scenario 1 holds a value that the old regex rejects, **When** the schema author opens a proposed change, **Then** the proposed-change checks pass.
3. **Given** the proposed change from scenario 2, **When** the schema author merges it, **Then** main has no regex.
4. **Given** the merged schema, **When** the schema author loads the same file again, **Then** the load reports no changes.
5. **Given** an attribute with `parameters.regex` set on main, **When** the schema author loads `parameters.regex: null` on main, **Then** main has no regex.

---

### User Story 2 - Clear `default_value`, `computed_attribute`, `enum` or `common_parent` (Priority: P2)

The schema author sets one of these fields to `null` and loads the schema.

**Why this priority**: These fields have the same problem as attribute parameters and are named in the IFC-3337 proposal. They do not involve the merge checks, so they depend less on User Story 1.

**Independent Test**: For each field, load a value, then load `null`, then read the schema with `GET /api/schema/<kind>`.

**Acceptance Scenarios**:

1. **Given** an attribute with `default_value: "up"`, which is optional today, **When** the schema author loads `default_value: null` without an `optional` key, **Then** the default is removed and the attribute stays optional.
2. **Given** scenario 1, **When** the schema author views nodes that already received the default value, **Then** those nodes keep the value.
3. **Given** an attribute with `computed_attribute` set, **When** the schema author loads `computed_attribute: null`, **Then** the attribute has no computed attribute definition.
4. **Given** an attribute with `enum` set, **When** the schema author loads `enum: null`, **Then** the attribute has no enum.
5. **Given** a relationship with `common_parent` set, **When** the schema author loads `common_parent: null`, **Then** the relationship has no common parent.

---

### Edge Cases

- `parameters: null` and `parameters: {}` must have different results (FR-004), even though the two forms can become the same value inside the load. The load must record which fields the file set to `null` before that happens.
- When a file only clears `parameters.regex`, the deprecated top-level `regex` must also be cleared. Otherwise the reconciliation of the deprecated fields copies the old value back (FR-005).
- When `computed_attribute: null` is loaded and the file still has `read_only: true`, the attribute stays read-only with nothing that computes its value. The documentation must tell the schema author to remove `read_only` as well.
- When the `graphql_enums` experimental feature is on, `enum: null` changes the attribute's GraphQL type from a generated enum to a plain value. This is accepted under the GraphQL schema gate.
- A `null` on the deprecated top-level `regex`, `min_length` or `max_length` is ignored with a warning (FR-006), because these fields are not on the allow-list. To clear the value, the schema author sets the field of the same name inside `parameters` to `null` when the attribute kind's `parameters` has that field (`Text` and `TextArea`: all three; `List`: `regex`), and otherwise loads `parameters: null`, because the load refuses a field that `parameters` does not have.
- An attribute that a node inherits from a generic takes every field from the generic's attribute on each load. To clear a field of an inherited attribute, the schema author clears it on the generic, and the clear reaches every node that inherits the attribute. (Revised on 2026-12-07: the earlier `ignored_value` warning for a `null` on the node's copy of an inherited attribute was removed, because a node that lists an attribute defines its own copy of it and no longer inherits it.)
- When two files in one load set the same field to two different values, the load stores the value of the later file, as today. When one file sets a value and a later file sets `null`, the load clears the field. When one file sets `null` and a later file sets a value, the load stores the value. When one file sets `parameters: null` and a later file sets a field inside `parameters`, the load stores the later file's fields, and the other parameters keep their stored values, each with a `kept_value` warning (FR-012). With `infrahubctl`, the order is the order of the paths, sorted by full path. For a Git repository sync, the order is the order of the `schemas` list in `.infrahub.yml`, and the order of the files inside one directory is not defined.
- When a branch clears a field and main changes the same field after the branch was created, the diff reports a conflict, as for any other schema value that both branches changed (FR-007).
- A misspelled key, such as `defualt_value: null`, fails the load as today, with an error that names the key ("Unknown field, it is not part of the schema"). This change does not alter that.
- A `null` on a field that is not on the allow-list, such as `human_friendly_id` on a node or `branch` on an attribute, is ignored as today, and the load response includes a warning (FR-006). The text fields of a node or generic, such as `description`, can be cleared with an empty string, as today.
- A `null` deeper than the fields of an attribute or relationship and the fields directly inside `parameters`, such as `start: null` in a NumberPool range or a field inside `computed_attribute`, keeps today's meaning, and the load adds no warning for it.
- A `null` on a field that does not accept `null`, such as `name`, an attribute's `kind`, `optional` or `attributes`, fails validation as today. This change does not alter that.
- `parameters: null` on a NumberPool attribute is ignored with a warning, so the pool keeps its ranges and its link to the attribute (FR-004).
- A key with no value, such as `parameters:` or `regex:`, in a schema file that `infrahubctl` or a Git repository sync reads counts as a missing key (FR-013). It keeps the stored value, and the load adds the FR-012 warning when the stored value is set. A schema author who wants to clear the value writes `null` or `~`.
- A client that sends JSON to the schema load endpoint, or Python code that passes dictionaries to `client.schema.load`, has no empty key: a `None` or JSON `null` always clears an allow-listed field. FR-013 applies only where a schema file is read as YAML.
- The schema export writes no `null`, in either mode, so an export loaded on an instance that holds the nodes does not carry a value cleared on the source: the target keeps its value and the load adds the FR-012 warning.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: When a schema file sets an allow-listed field to `null`, the load MUST clear the stored value, on main and on a branch. The allow-list:
  - Attribute fields:
    - `parameters` and each field inside it, except the NumberPool parameters. These are excluded because clearing them changes the pool rather than relaxing a check: Infrahub sets `number_pool_id` when it creates the pool and does not support updating it, and `ranges: null` means one range from 1 to the largest supported number, which the pool synchronizer then applies to the pool.
    - `default_value`
    - `computed_attribute`
    - `enum`
  - Relationship field: `common_parent`

  A cleared field MUST store the same value as a field that the schema file never set: `None`, and for `parameters` a parameters object with no values.

  Test: for each field, load a value, then load `null`, then read the schema with `GET /api/schema/<kind>`. The field has the value of a never-set field. Load the same file again. The load reports no changes.

  Test: clear a field of an attribute on a generic. Every node that inherits the attribute has the field cleared.
- **FR-002**: A missing key MUST keep today's behavior, except for the `optional` key (FR-003).
  - Test: load the file without the `regex` key. The regex stays, and the response holds the FR-012 warning.
- **FR-003**: A missing `optional` key MUST keep the stored `optional` value, for every attribute, not only for attributes that had a default value. To make an attribute required, the schema author MUST set `optional: false`. Reason: today a missing `optional` key means `optional: false` (`backend/infrahub/core/schema/definitions/internal.py:729-735`), but the load sets `optional: true` on every attribute that has a default value (`backend/infrahub/core/schema/schema_branch.py:2171-2187`). Without this rule, clearing `default_value` would make the attribute required although the schema author did not ask for it.
  - Test: clear `default_value` and leave `optional` out of the file. Load the file twice. The attribute stays optional.
  - Test: an attribute without a default value, stored with `optional: true`. Remove the `optional` key from the file and load it. The attribute stays optional.
  - Test: load the same attribute with `optional: false`. The attribute is required.
- **FR-004**: `parameters: null` MUST clear every parameter of the attribute, and `parameters: {}` MUST change nothing. On a NumberPool attribute, `parameters: null` and a `null` on any NumberPool parameter MUST be ignored, keep the stored parameters and add a warning in `warnings` that names the attribute, as in FR-006.
  - Test: load each form and compare the stored parameters.
  - Test: load `parameters: null` on a NumberPool attribute. The stored parameters and the pool's ranges are unchanged, and the response contains one `ignored_value` warning.
- **FR-005**: When a cleared parameter has a deprecated top-level field, the load MUST also clear `regex`, `min_length` or `max_length`. `parameters: null` MUST clear all three deprecated top-level fields. Reason: when a parameter is empty and the deprecated top-level field holds a value, the load copies that value into the parameter (`backend/infrahub/core/schema/schema_branch.py:683-707`).
  - Test: load the file with `parameters.regex: null` while the deprecated top-level `regex` is set. The load clears both.
  - Test: load the file with `parameters: null` while the deprecated top-level `regex`, `min_length` and `max_length` are set. The load clears all of them.
- **FR-006**: For a `null` on a field that accepts `null` but is not on the allow-list, the load MUST ignore the value, as today, and include a warning in `warnings` that names the field. This applies to the fields of a node, generic, attribute or relationship and to the fields directly inside `parameters`; a deeper `null` keeps today's meaning without a warning (Edge Cases).
  - Test: load `branch: null` on an attribute. The response contains one `ignored_value` warning, and the schema is unchanged.
  - Test: load `human_friendly_id: null` on a node. The response contains one `ignored_value` warning, and the schema is unchanged.
- **FR-007**: The checks for a branch merge, a branch rebase and a proposed change MUST use the source branch's value for each allow-listed field where the destination branch still holds the common-ancestor value, and the destination branch's value where the source branch still holds it (revised on 2026-12-07). Today these checks keep the destination branch's value wherever the source branch's value is `None`, including a `None` inside `parameters`. When the destination branch also changed the field after the source branch was created, the clear MUST behave like any other schema value that both branches changed: the diff reports a conflict, and the merge is blocked until the schema author resolves it. Every other field MUST keep today's result.
  - For an attribute, `parameters` is compared as one field, because the graph stores it as one JSON attribute and the branch diff reports a change to any parameter as a change to `parameters`. So when the branch clears `parameters.regex` and main changes `parameters.max_length`, the proposed change reports a conflict on `parameters`.
  - The checks MUST load the common-ancestor schema only when the source and destination schemas differ. Deciding whether to load it MUST NOT add a database query.
  - When the proposed-change check cannot load the common-ancestor schema, it MUST use the destination branch's value, as it does today, and log a warning that names the branch. A clear on that branch then fails the check that it would fail today, instead of passing it without a check. When the merge and the rebase cannot load the common-ancestor schema, they stop with an error, as they do today.
  - Test: the User Story 1 scenario.
  - Test: clear `parameters.regex` on a branch, add data that the old regex rejects, and rebase the branch. The rebase succeeds.
  - Test: change an unrelated field on main after the branch was created. The check result does not change.
  - Test: clear `parameters.regex` on a branch and change it on main. The proposed change reports a conflict on that field. Once the conflict is resolved, the merge succeeds when the branch data also satisfies main's value.
  - Test: clear `parameters.regex` on a branch and change `parameters.max_length` on main. The proposed change reports a conflict on `parameters`.
  - Test: build the merge schema analyzer that the merge, the rebase and the proposed-change check share, and make the load of the common-ancestor schema fail. The analyzer uses the destination branch's value and logs the warning. The test runs on the analyzer, not through the proposed-change check, because the check reads the schemas from the global registry and a test cannot make that load fail there without a mock.
- **FR-008**: The schema diff in the load response MUST name each field that the load cleared.
  - Test: clear a regex. The diff lists the change to `parameters` for that attribute.
- **FR-009**: The release notes MUST state five changes:
  - A `null` on an allow-listed field now clears the stored value, and the next sync of a Git repository applies these clears.
  - A key with no value in a schema file, such as `parameters:`, counts as a missing key and does not clear the value (FR-013).
  - A load now warns when the file leaves out a key whose stored value is kept (FR-012).
  - Making an attribute required now needs an explicit `optional: false`. To keep a required attribute required on an instance that already holds it, export with the `FULL` mode, because `BRIEF` leaves out `optional: false` (FR-011).
  - `infrahubctl schema format` now keeps `optional: false` on attributes with `--strip-defaults`, and writes a `null` as `null` instead of an empty value (FR-011, FR-013).
- **FR-010**: A Git repository sync MUST log, at warning level, every warning in the schema load response that the sync does not already log today. Each warning MUST appear in the task log of the repository sync, in the same place as the warnings that the sync's own schema validation logs before the load today (`backend/infrahub/git/integrator.py:1200-1202`). The sync's own validation already logs the read-only field warnings, and the server adds the same warnings to the response, so the sync MUST NOT log them a second time.
  - Test: sync a repository whose schema file sets `branch: null` on an attribute. The task log of the sync contains the FR-006 warning that names the field.
  - Test: sync a repository whose schema file sets a read-only field. The task log contains that warning once.
- **FR-011**: `infrahubctl schema format --strip-defaults` MUST NOT remove `optional: false` from an attribute, because after FR-003 a missing key no longer means `optional: false`. Before this change `python_sdk/infrahub_sdk/ctl/schema_format.py::ATTRIBUTE_DEFAULTS` listed `optional: False`, so the formatter removed a line that, after FR-003, changes what the file does. Relationships are not affected, because FR-003 applies only to attributes.
  - The schema export (`GET /api/schema/export`, which `infrahubctl schema export` calls) needs no change. Its `FULL` mode writes `optional: false` on a required attribute. Its `BRIEF` mode leaves it out, as it leaves out every value that Infrahub derives again on an empty instance, and `docs/docs/schema/export.mdx` already tells the schema author to use `FULL` for an instance that already holds the nodes.
  - Test: format a file with `--strip-defaults` where an attribute has `optional: false`. The line stays, and the other attribute defaults are still removed.
  - Test: export a node with a required attribute in the `FULL` mode, and load the export on a branch where the attribute is optional. The attribute is required (SC-005).
- **FR-012**: When a schema file lists an attribute or a relationship but leaves out an allow-listed key whose stored value is set, the load MUST keep the stored value, as today (FR-002), and include a warning in `warnings` that names the field and says how to remove the value. Reason: IFC-3337 reports that the schema author "receives no signal that the file and the loaded schema now differ" when they remove a key.
  - Each field inside `parameters` is checked on its own, so a file that sets `parameters.max_length` and leaves out `regex` gets the warning for `parameters.regex`. A value on the deprecated top-level `regex`, `min_length` or `max_length` counts as stating the matching field inside `parameters`.
  - No warning for a node, generic, attribute or relationship that no file of the load lists, for a new attribute or relationship, for the `NumberPool` parameters, or for a key that the combined files of the load state, as a value or as `null`. The files are combined first, so a `parameters: null` that a later file's field inside `parameters` replaces (Edge Cases) does not state the other parameters.
  - The warnings are grouped by field, one warning per field with every `{kind, field}` in `kinds`, as in FR-006.
  - Test: load an attribute with `parameters.regex`, then load the file without the `regex` key. The regex stays, and the response holds one warning that names `parameters.regex`.
  - Test: load the same file twice without any removed key. The second response holds no such warning.
  - Test: two files in one load, where the first sets `default_value` and the second lists the same attribute without it. The response holds no such warning.
- **FR-013**: When the SDK reads a schema file as YAML, it MUST drop every mapping key whose value is empty, at every depth of the file, before it sends the file to the load endpoint. A dropped key then counts as a missing key on the server (FR-002, FR-003, FR-012). Reason: YAML reads a key with no value as `null`, so without this rule a schema author who leaves a key empty while editing a file, such as `parameters:` after removing the last parameter, clears every value under it with no warning.
  - A value is empty when the YAML text holds nothing after the colon. A written `null`, `Null`, `NULL` or `~` is a `null` and clears an allow-listed field as in FR-001. An empty string (`""`) is a string, not an empty value.
  - The rule applies wherever the SDK reads a schema file into `infrahub_sdk.yaml.SchemaFile`: `infrahubctl schema load`, `infrahubctl schema check`, `infrahubctl validate schema` and `infrahubctl protocols --schemas`, and a Git repository sync (`backend/infrahub/git/integrator.py::InfrahubRepositoryIntegrator.import_schema_files`). It does not apply to the other files the SDK reads as YAML, such as object and menu files, nor to a JSON schema file, which cannot hold an empty value.
  - The SDK prints nothing for a dropped key. When the dropped key held a stored allow-listed value, the load response holds the FR-012 `kept_value` warning, which tells the schema author to set the field to `null` to remove it.
  - `infrahubctl schema format` MUST write a `null` as `null` and an empty value as an empty value, so that formatting a file never turns a clear into a missing key or the other way round. Before this change the formatter wrote `parameters: null` as `parameters:`.
  - Test: read a schema file with `parameters:` on an attribute through `SchemaFile`. The payload has no `parameters` key for that attribute. The same with `regex:` inside `parameters`: the payload has `parameters` without `regex`.
  - Test: read a schema file with `parameters: null`, `regex: ~` and `description: ""` through `SchemaFile`. The payload holds `None`, `None` and `""`.
  - Test: read a schema file with several documents (`---`) through `SchemaFile`. Every document follows the rule.
  - Test: format a file that holds `parameters: null` and `regex:`. The output holds `parameters: null` and `regex:`.
  - Test: sync a repository whose schema file sets `parameters.regex`, then sync a commit where the attribute has an empty `parameters:` key. The regex stays, and the task log of the second sync holds the FR-012 `kept_value` warning.

### Key Entities *(all existing)*

- **Schema file**: YAML that the schema author loads with `infrahubctl` or through a Git repository sync. The SDK reads it into `infrahub_sdk.yaml.SchemaFile` and drops every key with no value (FR-013).
- **Schema load endpoint** (`InfrahubSchemaWrite`): accepts only fields with WRITE visibility. A read-only field is ignored with a warning, and any other unknown key fails the load with an error.
- **Attribute and relationship schema**: hold the values that a load clears.
- **Common-ancestor schema**: the schema of the destination branch at the point the source branch was created. The merge and rebase checks already load it when the source and destination schemas differ. FR-007 requires the proposed-change check to load it too, under the same condition.

### Out of Scope (v1)

- Removing a value when its key is missing from the file. The load keeps the value and warns instead (FR-012).
- Building the full three-way schema for the merge and proposed-change checks. This goes in a separate ticket.
- Using the conflict resolution in the pre-merge data check. The check validates the data against the destination's value when both branches changed the field, whichever branch the resolution selects, as it does today for every schema field.
- Removing the link between `default_value` and `optional` in the processing of default values. This goes in a separate ticket.
- Changing the `warnings` field into a field for information messages, and adding a field that lists the cleared values.
- A pre-upgrade check of the values that the next sync will clear.
- Clearing the fields of a node or generic, such as `human_friendly_id`, `display_labels` or `uniqueness_constraints`, with `null`. Infrahub copies several of these fields from a generic and derives others from other fields of the node, and the schema does not record where a value came from. These fields can be supported once the schema records whether a value was set on the node, copied from a generic (and which one), or derived. This goes in a separate ticket.
- Dropdown choice removal (#10938), which is already on develop in commit 3af37.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A schema author removes any allow-listed value with one schema load, on main or on a branch, and loading the same file again reports no changes.
- **SC-002**: A proposed change whose only schema change removes a validation rule passes its schema checks when the branch holds data that the removed rule would reject.
- **SC-003**: Every schema file that loads on the current release still loads with the matching `infrahubctl` and SDK release, with the same result except in four cases:
  - An allow-listed field set to `null` is cleared (FR-001).
  - A `null` on a field off the allow-list, at the levels FR-006 names, adds a warning (FR-006).
  - A listed attribute or relationship that leaves out an allow-listed key whose stored value is set adds a warning (FR-012).
  - An attribute stored as optional stays optional when the file has no `optional` key (FR-003).
- **SC-004**: An attribute that is optional before the upgrade is still optional after any number of loads of an unchanged file.
- **SC-005**: A schema exported with `infrahubctl schema export --mode FULL` and loaded on another instance gives each exported attribute the same `optional` value as on the source instance.
- **SC-006**: A schema file in which a key is left empty, at any depth, loads with the same result as the same file without the key.

## Constitution Alignment

- **II. Branch-Safe by Default**: the merge, rebase and proposed-change behavior is specified (FR-007) and must be tested.
- **IV. Test Discipline**: clearing `computed_attribute` needs an integration test that runs in Docker. No E2E test is added, because the change makes no frontend change: the web UI reads the schema through the existing `GET /api/schema` endpoint, the component tests check what that endpoint returns after a clear, and the existing frontend tests (`frontend/app/src/entities/schema/ui/schema-viewer.test.tsx`) cover how the schema viewer displays it.
- **VII. Simplicity & Maintainability**: the allow-list replaces a "clear any field" rule, and the full three-way merge fix is deferred.

## Governance Gates Crossed

- [ ] Database schema or migration: no new migration. The change stores `None` in fields that already accept `None`, and a parameters object with no values for `parameters`.
- [x] API change: the schema load endpoint now treats a `null` differently. The shape of the response does not change. The warning `type` gets two new values, `ignored_value` (FR-004, FR-006) and `kept_value` (FR-012), so `infrahubctl` and the SDK need the matching release to parse a response that contains them. `infrahubctl schema format` changes its output (FR-011, FR-013), and `infrahubctl` and a Git repository sync no longer send a key that the file leaves empty (FR-013).
- [x] GraphQL schema modification: only through `enum: null` with the `graphql_enums` experimental feature. Accepted.
- [ ] New dependency: none.
- [ ] CI/CD change: none.
- [ ] Authentication or authorization change: none.

## Assumptions

- Few existing schema files set an allow-listed field to `null`, because a `null` on those fields has never had an effect.
- `infrahubctl` and the SDK send a written `null` in the file unchanged, and drop a key with no value (FR-013). A Git repository sync loads the schema through the SDK and the same REST endpoint (`backend/infrahub/git/integrator.py:1210`).
- The schema diff records a change from a value to `None`. The FR-008 test checks this.
- Profile schemas are generated again from each node on every load, and copy the node's attributes except for fields such as `default_value`, `optional` and `read_only` (`backend/infrahub/core/schema/schema_branch.py:2856`). A clear on a node therefore reaches its profile. Template schemas are also generated from the node (`backend/infrahub/core/schema/schema_branch.py:3162`) and copy every attribute field except `id`, `unique`, `optional`, `read_only` and `order_weight`, so a clear on a node also reaches its template. Test: clear `parameters.regex` on a node with `generate_profile: true` and read the profile schema.
- The branch diff already reports a conflict when both branches change the same field of a schema node, because the diff does not exclude schema node kinds. A change to `None` is reported in the same way. The fourth FR-007 test checks this.
