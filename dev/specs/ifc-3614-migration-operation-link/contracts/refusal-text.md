# Contract: the refusal text of a schema load and of a schema check

**Spec**: FR-005, User Story 2 | **Research**: R11

A user who loads or checks a schema file reads, before the messages of each failed validation,
which change of the file caused it. The form was chosen by the owner on 2026-12-01, and the names
in a cause on 2026-12-02 (research, R11).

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

`<cause>` is the phrase of the operation, followed by a space and `(derived by schema processing)`
when the cause is derived, and by nothing when it is stated.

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
| `element_property` on `name` | `the rename of the attribute 'serial' of InfraDevice to 'sn'` |

- `attribute` is `relationship` for an operation on a relationship.
- A phrase names the kind and the element by their names after the load, as `<target>` does, so
  one line names each kind and element one way. After the rename of the attribute `serial` to `sn`,
  a change of its `optional` reads `the change of 'optional' on the attribute 'sn' of InfraDevice`.
- A rename names the name before and the name after: `the rename of InfraDevice to InfraSwitch` for
  a kind, and `the rename of the attribute 'serial' of InfraDevice to 'sn'` for an attribute or a
  relationship, on the kind after the load.
- A removed kind, attribute or relationship keeps its name, because it has no name after the load.
  A removed attribute or relationship is named on the kind after the load.
- `operation_names_after_load` of `core/schema_change/operation_names.py` gives the names after the
  load. The linker uses the same function, so a cause is linked and named by the same names.
- A phrase holds no value of the operation other than the new name of a rename. The names come from
  the user's own file.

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

A file renames the attribute `serial` to `sn` and sets `optional: false` on the same attribute, and
a node has no serial. The target and the phrase both hold the name after the load:

```text
attribute.optional.update on InfraDevice.sn failed. Cause: the change of 'optional' on the attribute 'sn' of InfraDevice.
```

A validation with no recorded cause:

```text
node.uniqueness_constraints.update on InfraDevice failed. No cause is recorded for this validation.
```

A failed validation whose response matches no validation of the candidate gets the same line, and
the renderer logs the warning `A failed validation matches no validation of the schema candidate`
with the validation name and the schema path.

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
