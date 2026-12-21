# Data Model: Schema-defined field sections

The backend section model, the three schema properties, their inheritance, validation, copy and
reload rules, and the frontend section model. The properties are added to the internal schema
definitions and stored with the schema of each branch. `Migration087` adds their attribute rows to
the schema vertices stored before this change.

## SectionSchema

`backend/infrahub/core/schema/section.py::SectionSchema`, a `HashableModel` like
`backend/infrahub/core/schema/dropdown.py::DropdownChoice`.

| Field | Type | Default | Rule |
|---|---|---|---|
| `name` | `str` | required | `NAME_REGEX`, `DEFAULT_KIND_MIN_LENGTH` to `DEFAULT_KIND_MAX_LENGTH` characters (the attribute name rule); unique among the sections a kind declares; a declared section is never `details` and never starts with `builtin_` |
| `label` | `str` | required | Section title |
| `description` | `str \| None` | `None` | Muted text under the title |
| `order_weight` | `int \| None` | `None` | Lowest first; Details has the weight 1, so a lower weight places the section above Details and 1 or more below it; sections without a weight follow the weighted ones, in declaration order; no lower bound; the backend does not fill it |
| `collapsible` | `bool` | `True` | The detail card has a collapse control; `False` keeps it always expanded |
| `collapsed` | `bool` | `False` | The detail card starts collapsed; applies only when `collapsible` is `True`, and `True` with `collapsible: False` is refused; the form ignores it |
| `state` | `HashableModelState` | `present` | Inherited from `HashableModel`; `absent` removes the item on reload |
| `inherited` | `bool` | `False` | `True` on a copy taken from a generic; read-only in the write contract |
| `builtin` | `bool` | `False` | `True` on the sections that Infrahub provides: `details`, `builtin_profile` and `builtin_template`; read-only in the write contract |

- `_sort_by = ["name"]`, so the name identifies the item in a diff.
- Name format and required fields are Pydantic constraints; uniqueness and the reserved names are
  validator rules (below).
- A section name and an attribute name are separate namespaces.

## Schema properties

All three are `SchemaAttribute` entries in `backend/infrahub/core/schema/definitions/internal.py`
with `UpdateSupport.ALLOWED` and `Visibility.WRITE`, so a change needs no migration and no
constraint check (FR-005).

- `sections` on `base_node_schema` (nodes, generics, profiles, templates): kind `List`,
  `internal_kind=SectionSchema`, `ordered=True`, empty list by default. `ordered=True` makes the
  branch diff compare the list in order, so two branches that reorder the same sections
  differently conflict on merge. `BaseNodeSchema` turns a missing stored value into an empty list,
  so a schema stored before `Migration087` runs loads with an empty list. `SectionSchema` is
  added to the `fixed_types` map of `SchemaAttribute` and to
  `backend/templates/basenodeschema_imports.j2` for the generated `base_node_schema.py`.
- `section` on `attribute_schema` and on `relationship_schema`: kind `Text`, optional,
  `details` (`DETAILS_SECTION_NAME` in `backend/infrahub/core/constants/__init__.py`) by
  default.

Valid `section` values: a section of the kind after inheritance, Details included. `advanced` is
valid only when the kind declares or inherits a section of that name.
`builtin_profile` (`PROFILE_SECTION_NAME`) is valid only on a generated profile, and
`builtin_template` (`TEMPLATE_SECTION_NAME`) only on a generated template: they are the only
kinds that have these sections.

The SDK generator in `tasks/backend.py` lists `section_schema_fields`: `name`, `label`,
`description`, `order_weight`, `collapsible`, `collapsed`, `state` (`Visibility.WRITE`, enum
class `SchemaState`, so `state: absent` works on a load), `inherited` and `builtin` (both
`Visibility.READ`). It produces `SectionSchemaRead`, which carries `inherited` and `builtin`, and
`SectionSchemaWrite`, which does not; a load that sends `inherited` gets the warning
`'sections.inherited' is a read-only field, the submitted value is ignored`, and the same for
`builtin`.

## The Details section

`backend/infrahub/core/schema/section.py::build_details_section` returns the Details section:
`name=DETAILS_SECTION_NAME` (`details`), `label=DETAILS_SECTION_LABEL` (`Details`),
`order_weight=DETAILS_SECTION_ORDER_WEIGHT` (1), `collapsible=False`, `collapsed=False` and
`builtin=True`. `SchemaBranch.add_details_sections` runs at the end of `process_pre_validation`,
after the profiles and templates are generated, and puts that section first in the `sections` of
every node, generic, profile and template, in place of any earlier built-in `details`. A
`details` section with `builtin=False` comes from a schema file, stays in the list and is refused
by the validator.

The built-in sections (Details, `builtin_profile`, `builtin_template`) are left out of:

- storage: `BaseNodeSchema.local_sections`, which `SchemaManager._dump_node_properties` stores,
  holds only the sections with `inherited=False` and `builtin=False`. Profiles and templates are
  not stored at all.
- the node diff: `BaseNodeSchema.diff` compares the hashes of the sections with `builtin=False`,
  in order.
- the schema export: `SchemaExporter._export_element` writes `local_sections`.
- the inheritance merge: `inherit_sections` takes only the `local_sections` of each generic and
  keeps the node's own built-in sections first.

The node hash includes every section, built-in ones too, in order. `SchemaBranch` caches each
kind by its hash, so a hash that left out Details would return the cached copy without Details
after `add_details_sections`. Two processed schemas carry the same Details, so the hash changes
only when a declared section changes.

## Inheritance merge

`backend/infrahub/core/schema/node_inheritance_handler.py::NodeInheritanceHandler.inherit_sections`
runs once per node in `SchemaBranch.process_inheritance`, after the per-generic loop. It rebuilds
`node.sections` from the node's own sections (`inherited=False`) and the generics' sections:

- Inherited sections come first, in the order each generic lists them, the first generic in
  `inherit_from` first. Each is a `model_copy` with `inherited=True`.
- When two generics declare the same name, the first generic provides it.
- A node section with the same name as an inherited one replaces it whole, in the inherited
  one's position.
- The node's other sections follow in declaration order.

Because the existing `inherited=True` copies are discarded and rebuilt from the generics:

- A generic that drops a section removes it from every node that did not redeclare it; a field
  that still references it fails validation.
- Processing twice yields the same list (FR-010).
- A node whose `inherit_from` loses a generic keeps the fields inherited from that generic, so it
  also keeps each inherited section that one of those fields references. A node whose
  `inherit_from` is emptied and whose inherited fields reference no section keeps only its own
  sections.

`SchemaManager` stores only the sections with `inherited=False` and `builtin=False`
(`SchemaManager._dump_node_properties`), as it stores only a node's own attributes and
relationships. A change on a generic therefore does not rewrite the stored `sections` of the
nodes that inherit it. The processed node, its hash and the schema API carry the inherited copies and Details.

Field-level `section` needs no new code: `update_from_generic` copies it to inherited
attributes and relationships. A node that redeclares an inherited field keeps its own
`section`, `details` when it sets none, under the existing `allow_override` rules (FR-009).

## Validation rules

`backend/infrahub/core/validators/schema_branch/section_validator.py::SectionValidator` is
registered in `SchemaBranch.validators` and runs in `SchemaBranch.process_validate`, after
inheritance. For each node, generic, profile and template, it checks the sections the kind
declares (`local_sections`, so neither the inherited nor the built-in ones) and raises
`ValueError`, in this order, with:

1. A name declared twice among the kind's own sections:
   `<Kind>.sections: section names must be unique, duplicate '<x>'`
2. A declared section named `details` (`DETAILS_SECTION_NAME`):
   `<Kind>.sections: 'details' is a built-in section and cannot be declared`
3. A declared section whose name starts with `builtin_` (`BUILTIN_SECTION_PREFIX`). The generated
   `builtin_profile` and `builtin_template` sections have `builtin=True`, so the rule does not
   read them:
   `<Kind>.sections: '<x>' starts with the reserved prefix 'builtin_' and cannot be declared`
4. A declared section with `collapsed: true` and `collapsible: false`:
   `<Kind>.sections.<name>: collapsed requires collapsible`
5. A relationship of kind `Component` or `Generic` (`OWN_TAB_RELATIONSHIP_KINDS`) with
   cardinality many whose `section` is not `details`. Inherited relationships are skipped:
   `<Kind>.relationships.<name>.section: a relationship of kind <kind> with cardinality many has its own tab and cannot be in section '<x>'`
6. A field that references a section the kind does not have:
   `<Kind>.attributes.<name>.section: section '<x>' is not declared on <Kind>`, or the same with
   `relationships`. Inherited fields are skipped, so a wrong reference on a generic's field names
   the generic. `section: advanced` on a kind without a section of that name fails this rule,
   and so do `section: ""` and `section: builtin_profile` or `section: builtin_template` on a
   node or generic. `SectionReferenceValidator` runs this rule;
   `SchemaBranch.process(accept_unknown_sections=True)` skips it, which
   `SchemaManager.load_schema_from_db` does so that a stored reference never stops the server.

`evaluate_candidate_schemas` in `backend/infrahub/api/schema.py` turns the `ValueError` into a
422; the bodies are in [contracts/schema-api.md](contracts/schema-api.md).

## Profile and object template copy

`SchemaBranch.generate_profile_from_node` and `SchemaBranch.generate_object_template_from_node`
copy the sections of the node with `builtin=False`, without the `inherited` flag
(`SchemaBranch._copy_sections`). `add_details_sections` then adds Details to the copy. Attribute
copies already carry `section`; `add_relationships_to_profile` and
`add_relationships_to_template` set `section=relationship.section`. Both generators run in
`process_pre_validation` on every process, before the validator, so the copies follow the node
(FR-011).

`generate_profile_from_node` also puts a Profile section first in the profile's `sections`:
`name=PROFILE_SECTION_NAME` (`builtin_profile`), `label=PROFILE_SECTION_LABEL` (`Profile`),
`order_weight=PROFILE_SECTION_ORDER_WEIGHT` (-100), the constants of
`backend/infrahub/core/constants/__init__.py`, `collapsible=False`, so the Profile card has no
collapse control, and `builtin=True`. It sets `section` to `builtin_profile` on the profile's `profile_name` and
`profile_priority`. The attributes copied from the node keep the
node's `section`. The product owner asked for it on 2026-11-10.

`generate_object_template_from_node` puts a Template section first in the template's
`sections`, for the `TemplateSchema` of a node and for the `GenericSchema` generated for a
generic: `name=TEMPLATE_SECTION_NAME` (`builtin_template`), `label=TEMPLATE_SECTION_LABEL`
(`Template`), `order_weight=TEMPLATE_SECTION_ORDER_WEIGHT` (-100), the constants of
`backend/infrahub/core/constants/__init__.py`, `collapsible=False`, so the Template card has
no collapse control, and `builtin=True`. It sets `section` to `builtin_template` on the template's
`template_name`. The attributes and relationships copied from the node keep the node's
`section`. Added on 2026-11-12.

## Reload merge

`SchemaBranch.load_schema` merges a reloaded node onto the stored one with `HashableModel.update`.
For `sections`, `BaseNodeSchema._merge_sections` keeps the order of the schema file:

- The incoming sections come first, in the incoming order.
- An incoming section with an existing name updates the stored one; a `description` or
  `order_weight` the payload leaves out keeps its previous value.
- An incoming section that replaces an inherited copy or a built-in section is taken whole from
  the payload; a `details` section from the payload is then refused by the validator.
- A section with `state: absent` is removed.
- Stored sections left out of the incoming list follow, in their previous order (FR-007).

On every process, `SchemaBranch.process_sections_state` drops sections with `state: absent`
before inheritance and validation, so they are not stored, inherited or accepted as a reference.

The `section` of a field has the default value `details`, so a reload that sets `section: details`
or leaves the key out moves the field to Details: the parsed field carries `details`, and
`HashableModel.update` copies every value that is not `None`. One load can therefore remove a
section with `state: absent` and move the fields that referenced it to Details. `optional` does
not follow this rule: the schema load keeps its stored value when the file leaves the key out
(see `dev/knowledge/backend/schema-load.md`).
`backend/tests/component/api/test_40_schema.py::test_schema_reload_without_the_section_line_moves_the_field_to_details_and_keeps_optional`
loads both cases through `POST /api/schema/load`.

`BaseNodeSchema` leaves `sections` out of the generic field hash, which sorts list items, and
hashes each section in order instead. A reload that only reorders sections is therefore a schema
change.

## Frontend section model

`frontend/app/src/entities/nodes/object/domain/model/field-section.ts`:

```typescript
export const DETAILS_SECTION = {
  name: "details",
  label: "Details",
  collapsible: false,
  collapsed: false,
} as const;

export const DETAILS_SECTION_ORDER_WEIGHT = 1;

export type FieldSection<T> = {
  section: Pick<SectionSchema, "name" | "label" | "collapsible" | "collapsed"> &
    Partial<Pick<SectionSchema, "description" | "order_weight">>;
  items: T[];
};
```

`SectionSchema` is the generated `SectionSchemaRead` REST type, exported from
`entities/schema/domain/model/schema.ts`.

`groupFieldsBySection(sections, items, getSection)` in
`entities/nodes/object/domain/rules/group-fields-by-section.ts` returns `FieldSection<T>[]`:

1. One section per declared section whose `order_weight` is below
   `DETAILS_SECTION_ORDER_WEIGHT` (1), by ascending weight.
2. Details, with every item whose section is `details`, unset or names no declared section (the
   backend rejects the last case; the rule keeps the field visible).
3. One section per other declared section: sections with an `order_weight` of 1 or more by
   ascending weight, then the sections without a weight in declaration order.
4. A declared section named `details` is ignored. Items keep their input order; callers sort
   them by `order_weight`. Sections without an item are dropped.

The product owner added the rule that a weight lower than that of Details places a section above
Details on 2026-11-10; before it, Details was always first. The schema API lists Details in
`sections` with `builtin: true`; the frontend section model above predates that and is the
frontend's to update.

The rule does not filter or sort items. The detail view passes the fields its visibility rules
show; the form passes the fields `getFormFieldsFromSchema` built.
