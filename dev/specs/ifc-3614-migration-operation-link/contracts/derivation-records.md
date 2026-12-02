# Contract: what a step of schema processing returns

**Spec**: FR-003, FR-007, SC-003 | **Research**: R2, R3, R4, R5

This contract is for a developer who adds or changes a step of
`core/schema/schema_branch.py::SchemaBranch.process`. A user never reads it. It states when a step
returns a derivation record, so that a migration or a validation caused by the step is linked to
the operation of the load that caused it.

## When a step returns a record

A step returns a `SchemaDerivation` each time it writes a value that it calculated from another
value of the schema, when one of these is true:

- a change of the written value needs a migration or a validation: the property has the update
  support `MIGRATION_REQUIRED` or `VALIDATE_CONSTRAINT`, or the step adds or removes an attribute
  or a relationship;
- another step reads the written value to calculate a value of the first kind. The human-friendly
  ID of a kind is an example: no migration acts on it, and
  `_propagate_human_friendly_id_to_constraints` calculates a uniqueness constraint from it.

A step returns no record:

- for a value that is the same after the step as before it. A step that assigns a value without
  reading the value before compares the two first;
- for a value that it writes from a constant, with no other value of the schema as its reason.

A value that a step calculates from that same value takes itself as its source, such as the
choices of a dropdown that `process_dropdowns` sorts and completes with a colour, a label and a
description. The record links no other operation, because the operation that set the value is
already its stated cause, but without it the guard on derived values below fails in every matrix
scenario where processing changes such a value and the value has a migration or a validation.

## What a record holds

- `derived`: the value that the step wrote.
- `sources`: every value that the step read to decide what to write in the derived value. A source
  that the load did not change is harmless: the linker keeps a source only when an operation set it
  or another record derived it. A value that the step read for another value it wrote is not a
  source: the record of one uniqueness constraint takes the elements that this constraint named.

A reference names one entry of a list when the step knows the entry, for `uniqueness_constraints`
and `inherit_from`. Otherwise it names the property.

A reference that names an entry of another property, or that takes another form outside the table
of [data-model.md](../data-model.md), raises `SchemaDerivationError`, and so does a record with no
source. The error says that it is an error in Infrahub, not in the schema, so a schema load does
not report it as an invalid schema.

## What a step method returns

- A step that can return a record has the return type `list[SchemaDerivation]`, and returns an
  empty list when it wrote nothing.
- `process_pre_validation`, `process_validate` and `process_post_validation` return the records of
  their steps. `process` returns the records of the three.
- A step that never derives a value keeps the return type `None`.

Example of the shape, for the step that makes an attribute unique because a uniqueness constraint
names it:

```python
derivations.append(
    SchemaDerivation(
        derived=attribute_unique_value(kind=name, attribute_name=attr_name),
        sources=(uniqueness_constraint_value(kind=name, paths=[f"{attr_name}__value"]),),
    )
)
```

The references are built with the functions of `core/schema/derivation.py`, and the property names
are the constants of `core/constants/schema.py`, which `core/schema` and `core/schema_change` both
import.

## What fails when a record is missing

- The test matrix of FR-007 fails and names the migration or the validation that has no cause,
  when one of its scenarios reaches the step.
- A schema load stores the migration with no link and logs a warning that names it (FR-004).
- The refusal of a load says that no cause is recorded for the validation.

Two guards add to the matrix (research, R13):

- in every scenario, each value with a migration or a validation that processing changed must be
  the derived value of a record;
- a step that schema processing calls must return records or be named in the list of steps that
  derive nothing, which is a constant of the guard's test. A developer who adds a step changes that
  test in the same pull request. Each call to a step that returns records must add them to the
  records of its phase.

A new derivation inside an existing step, on a value that no scenario makes the step write, is not
detected. The developer who adds it adds a scenario for the property that the step reads. The
knowledge document `dev/knowledge/backend/schema-change-causes.md`, which
`dev/knowledge/backend/schema-changes.md` links to, states this rule.
