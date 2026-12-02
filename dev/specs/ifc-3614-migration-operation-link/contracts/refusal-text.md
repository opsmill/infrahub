# Contract: the refusal text of a schema load and of a schema check

**Spec**: FR-005, User Story 2 | **Research**: R11

A user who loads or checks a schema file reads, before the messages of each failed validation,
which change of the file caused it. The form was chosen by the owner on 2026-12-01.

## Endpoints

- `POST /api/schema/load`
- `POST /api/schema/check`

Not changed: the status code, the fields of the response, and every refusal that is not a failed
constraint validation.

## Structure of the text

The refusal holds one block for each validation that has at least one failing node. A block is one
line, then the messages of the failing nodes of that validation.

```text
<line of validation 1>
<message>,
<message>
<line of validation 2>
<message>
```

- The messages of one validation are joined by a comma and a line break, as the whole text is
  today.
- A block starts on a new line. The last message of a block has no comma after it.
- The blocks are ordered by the schema kind, the field name, the property name, then the name of
  their validation.
- The text of a message does not change.

What changes for a reader of the text, beside the added lines:

- The messages are grouped by validation, so their order can differ from today's.
- A reader that splits the text on a comma and a line break gets the line of a validation joined
  to the first message of its block. Nothing in `python_sdk/`, `infrahubctl` or the front end
  splits or matches the text. Thirteen tests in five files do, and they are listed at the end of
  this contract.

## The line of a validation

```text
<validation name> on <target> failed. <causes>
```

`<target>`:

| Schema path of the validation | Text |
| --- | --- |
| a kind, or a property of a kind | the kind: `InfraDevice` |
| an attribute or a relationship, or a property of one | the kind, a dot, the field name: `InfraDevice.serial` |

`<causes>`:

| Number of causes | Text |
| --- | --- |
| none | `No cause is recorded for this validation.` |
| one | `Cause: <cause>.` |
| several | `Causes: <cause>; <cause>.` in the order of the operations |

`<cause>` is the phrase of the operation, followed by ` (derived by schema processing)` when the
cause is derived, and by nothing when it is stated.

The phrase of an operation:

| Operation type | Phrase |
| --- | --- |
| `node_add` | `the added node InfraDevice` or `the added generic InfraGeneric` |
| `node_remove` | `the removal of InfraDevice` |
| `node_rename` | `the rename of InfraDevice to InfraSwitch` |
| `node_property` | `the change of 'human_friendly_id' on InfraDevice` |
| `element_add` | `the added attribute 'serial' of InfraDevice` |
| `element_remove` | `the removed attribute 'serial' of InfraDevice` |
| `element_property` | `the change of 'unique' on the attribute 'serial' of InfraDevice` |

- `attribute` is `relationship` for an operation on a relationship.
- The kind and the element name of a phrase are those of the operation. For a change, a removal
  and a rename they are the names before the load, which the branch still has when the user reads
  the refusal, because a refused load changes nothing. For an add they are the names of the file.
- `<target>` is the schema path of the validation, which holds the names after the load. In a load
  that renames an attribute and changes another property of it, one line therefore holds both
  names of the attribute: the new name in the target and the name before the load in the phrase.
- A phrase holds no value of the operation. The names come from the user's own file.

## Examples

Two devices share the serial `ABC`. A file sets `unique: true` on `serial`. Two validations fail.

```text
attribute.unique.update on InfraDevice.serial failed. Cause: the change of 'unique' on the attribute 'serial' of InfraDevice.
<messages of the two failing nodes, as today>
node.uniqueness_constraints.update on InfraDevice failed. Cause: the change of 'unique' on the attribute 'serial' of InfraDevice (derived by schema processing).
Node-level 'uniqueness_constraints' constraint violation on schema 'InfraDevice'. Node sw1 (InfraDevice: 17d2...) is not compliant. The error relates to field serial.value='ABC'.,
Node-level 'uniqueness_constraints' constraint violation on schema 'InfraDevice'. Node sw2 (InfraDevice: 17d3...) is not compliant. The error relates to field serial.value='ABC'.
```

A file sets `uniqueness_constraints` to `[[name]]` and `unique: true` on `role`, and two nodes
share a role:

```text
node.uniqueness_constraints.update on InfraDevice failed. Causes: the change of 'uniqueness_constraints' on InfraDevice; the change of 'unique' on the attribute 'role' of InfraDevice (derived by schema processing).
```

A file renames the attribute `serial` to `sn` and changes `regex` of the same attribute, and a node
fails the new expression. The target holds the new name and the phrase the name before the load:

```text
attribute.regex.update on InfraDevice.sn failed. Cause: the change of 'regex' on the attribute 'serial' of InfraDevice.
```

A validation with no recorded cause:

```text
node.uniqueness_constraints.update on InfraDevice failed. No cause is recorded for this validation.
```

## Tests that assert the text of today

Thirteen tests of the load and the check endpoints assert the full text, or split it, and change
with it:

- `backend/tests/component/api/test_40_schema.py`:
  - `test_schema_load_endpoint_constraints_not_valid`;
  - `test_schema_load_absent_choice_rejected_while_in_use`.
- `backend/tests/functional/schema_change/test_schema_change_history.py`:
  - `test_step05_load_refused_for_a_constraint_the_nodes_fail_stores_nothing`.
- `backend/tests/integration/schema_lifecycle/test_schema_validator_stored_data.py`:
  - `test_schema_load_on_main_is_refused_for_each_constraint`, which splits the text on a comma
    and a line break.
- `backend/tests/integration/schema_lifecycle/test_migration_attribute_kind.py`:
  - `test_step_02_illegal_kind_updates`, which splits the text on a line break and counts the
    lines;
  - `test_step_04_text_area_to_text_update`, which does the same.
- `backend/tests/integration/schema_lifecycle/test_number_pool_scope_schema.py`, which compares the
  list of messages of the response with one exact text:
  - `TestNumberPoolScopeCheckerSchemaLifecycle`: `test_step01_load_on_default_branch_is_refused`,
    `test_step02_load_on_a_branch_is_refused` and
    `test_step03_check_reports_the_refusal_without_loading`;
  - `TestNumberPoolScopeDeclarationSchemaLifecycle`:
    `test_step01_declaring_another_element_is_refused`,
    `test_step02_clearing_the_declaration_is_refused`,
    `test_step04_declaring_another_element_is_refused_on_a_branch` and
    `test_step06_renaming_the_element_without_updating_the_declaration_is_refused`.

Eleven tests of a load or a check in `backend/tests/integration/schema_lifecycle/` assert that the
text holds a message or a node ID, and pass with the new text unchanged: in
`test_schema_validator_add_mandatory_attr_rel.py`, `test_schema_validator_main.py`,
`test_schema_validator_inherit_from.py`, `test_schema_validator_common_parent_rel.py` and
`test_schema_validator_generic_uniqueness.py`.

The tests of a merge and of a rebase in `test_schema_validator_stored_data.py` assert the text of
those two operations, which does not change.
