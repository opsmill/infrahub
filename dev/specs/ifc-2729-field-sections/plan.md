# Implementation Plan: Schema-defined field sections

**Branch**: `ple-field-sections-ifc-2729` | **Spec**: [spec.md](spec.md) | **Model**:
[data-model.md](data-model.md) | **Contracts**: [schema API](contracts/schema-api.md),
[frontend components](contracts/frontend-components.md)

## Summary

A `SectionSchema` model and three properties of the schema-of-the-schema (`sections` on nodes
and generics, `section` on attributes and relationships) let a schema designer group fields into
sections. The inheritance handler merges a node's sections with its generics' by name, a
schema-branch validator checks names and references, and generated profiles and templates copy the
sections. The backend, SDK, OpenAPI, REST type and reference doc files are regenerated. In the
frontend, one partition rule feeds the detail page (one card per section) and the forms (one panel
per section). Infrahub provides the Details section, with order weight 1, on every kind and lists
it in `sections` with `builtin: true`; `details` is the default value of `section`. Generated
profiles add a Profile section above it, generated object templates add a Template section above
it, and the GraphQL schema does not change. Only the detail cards of sections with
`collapsible: true` can be collapsed, the schema viewer lists sections in a Sections tab, and
the first tab of the object and IPAM detail pages is named Overview.

## Design decisions

**Validator plug-in.** `SectionValidator` is a `SchemaBranchValidator` registered next to
`HierarchicalNodesRestrictedWords`; the plug-in loop runs after inheritance, so it sees the merged
sections. Rejected: an inline `SchemaBranch` method, which would add to a file of several thousand
lines with no ordering need.

**Inherited copies carry an `inherited` flag and are not stored.** `inherit_sections` discards the
node's `inherited=True` copies and rebuilds them from the generics on every process, so a generic
that drops a section updates its nodes and a second process gives the same list.
`SchemaManager` stores only the node's own sections, as for inherited attributes and
relationships. The API returns the flag; the write contract treats it as read-only. Rejected: a
merge by name without a marker, which cannot tell a stale copy from a local declaration; adding
`sections` to `properties_to_inherit`, which copies a property only when the node has none.

**Reload merge keeps the file order.** `BaseNodeSchema._merge_sections` replaces the generic list
merge for `sections`: incoming order first, left-out sections kept after, `state: absent`
removes. The node hash and diff read the sections in order, and `ordered=True` makes two
branches that reorder differently conflict on merge. Rejected: replacing the whole list on reload,
which differs from every other item list in the schema.

**Details is a built-in section that the API lists.** `details` is the default value of
`section`, so a field without `section` is in Details, and a reload that leaves the key out moves
the field back to Details. `SchemaBranch.add_details_sections` puts the Details section, with
`builtin: true`, first in the `sections` of every node, generic, profile and template at the end
of `process_pre_validation`, so the validator resolves `section: details` like any other section
and the API returns Details with its label and order weight. `details` cannot be declared. The
product owner decided on 2026-11-10 that the API lists Details and left its storage to the
backend: Infrahub does not store it (`local_sections` leaves out `builtin` sections), the node
diff leaves it out and the schema export leaves it out, so an exported file loads again. The node
hash includes it, because `SchemaBranch` caches each kind by its hash and a hash without Details
would return the cached copy without it. Rejected: adding Details only when the API serializes
a schema, which leaves `section: details` without a section to resolve against in the
validator. Before 2026-11-10, fields without a section had `section: null`, `details` could not
be referenced, and `section: ""` moved a field back to Details on a reload; that path is
removed. The first version of this plan also made `advanced`
implicit: never stored or returned, always accepted as a reference, and not declarable (rejected
alternative: a derived read-only section in the API, which the write contract and the formatter
would have to strip). The product owner reversed that decision on 2026-11-10: `advanced` is an
ordinary section name, and the frontend has no Advanced section.

**A weight lower than 1 places a section above Details.** The product owner decided on
2026-11-10 that Details has order weight 1: a section with a lower `order_weight` renders before
it, and a section with a weight of 1 or more, or without a weight, after it.
`groupFieldsBySection` applies the rule to the sections that the API returns, Details included, so
the detail page, the IPAM detail page and the forms follow it. A section with order weight 1 comes
after Details. The backend does not order sections and `SectionSchema.order_weight` has no lower
bound; it returns Details with order weight 1 and the Profile and Template sections with -100.

**The `builtin_` prefix is reserved.** The product owner decided on 2026-11-10 that a node or
generic cannot declare a section whose name starts with `builtin_`
(`BUILTIN_SECTION_PREFIX`), so a generated section never collides with a declared one. The
solution overview of 2026-11-19 names the generated sections `profile` and `template`; the team
kept `builtin_profile` and `builtin_template`. The generated sections carry `builtin: true`, and
`SectionValidator` checks only the sections a kind declares (`local_sections`), so it never reads
them.

**A relationship with its own tab has no section.** The product owner decided on 2026-11-10 that
a load fails when a relationship of kind `Component` or `Generic` with cardinality many sets a
`section` other than `details`, because the detail page shows such a relationship in its own tab.
`SectionValidator` refuses it on the node or generic that declares the relationship.

**Profiles get a generated Profile section.** The product owner asked on 2026-11-10 that a
profile show its name and priority first. `generate_profile_from_node` adds `builtin_profile`
(label Profile, order weight -100, not collapsible, built-in) before the node's copied sections and sets
`section: builtin_profile` on `profile_name` and `profile_priority`. The copied node attributes
keep the node's sections. Profiles are generated on every process and are not stored
(`SchemaManager.load_schema_to_db` stores nodes and generics), and `SchemaBranch.diff` and
`SchemaBranch.get_hash` compare nodes and generics only, so the section is never reported as a
schema change or a merge conflict.

**Object templates get a generated Template section.** Added on 2026-11-12 so that a template
shows its name first, as a profile does. `generate_object_template_from_node` adds
`builtin_template` (label Template, order weight -100, not collapsible, built-in) before the node's copied
sections and sets `section: builtin_template` on `template_name`, for both the `TemplateSchema`
of a node and the `GenericSchema` generated for a generic. Only the negative weight places it above
Details; the frontend has no rule for `builtin_` sections. Templates are generated on every
process and are not stored (`SchemaManager.load_schema_to_db` stores
`node_names + generic_names_without_templates`). `SchemaBranch.diff` compares the kinds of
`get_all_kind_id_map(nodes_and_generics_only=True)`, which leaves out the `Template` namespace, so
the section is never reported as a schema change or a merge conflict. Unlike a profile, the
template generated for a generic is stored in `SchemaBranch.generics`, so `SchemaBranch.get_hash`
includes it, together with the node sections it already copied.

**Migration087 adds the attribute rows.** It is not released yet, so it keeps its number after the
rename of `containers` to `sections`. The three properties use `UpdateSupport.ALLOWED` and
`Visibility.WRITE`, as `display` and `order_weight` do: sections only affect rendering, so changing
them runs no schema migration. A schema vertex stored before the change has no `sections` or
`section` attribute row, and `Attribute.save` writes nothing for an attribute without a stored
row. `Migration087` (`backend/infrahub/core/migrations/graph/m087_add_schema_section_attrs.py`)
adds `sections` to the stored `SchemaNode` and `SchemaGeneric` vertices and `section` to the
stored `SchemaAttribute` and `SchemaRelationship` vertices, as `Migration086` does for `migrate`.

**Profiles and templates copy sections.** The profile and template generators copy
the node's sections that are not built-in and each relationship's `section`, so references on
the copies resolve. They run
on every process, so no refresh code is needed. Rejected: stripping `section` from the copies,
which leaves profile and template forms flat.

**One partition rule for the detail view and the form.** `groupFieldsBySection` takes items already
filtered by the caller, so a section whose fields are all hidden (for example a relationship shown
in its own tab) is dropped. The form reads the section from the schema attached to each field.
Rejected: a `section` prop on form fields or a name-to-section map, which duplicate data the
field already holds.

**A `collapsible` flag decides which cards collapse.** Added on 2026-11-12. `SectionSchema`
has `collapsible` (default true) next to `collapsed`. `ObjectDetailsCard` renders a `Disclosure`
only for a section with `collapsible: true`; `collapsed` sets its initial state. A section with
`collapsible: false`, as the API returns Details, renders the plain header, so the Details,
Profile and Template cards are always expanded. `SectionValidator` refuses `collapsed: true` with
`collapsible: false`, so a stored schema never asks for a collapsed card that cannot open. The
generated `builtin_profile` and `builtin_template` sections set `collapsible=False`. Rejected:
deciding collapsibility in the frontend from the `builtin_` prefix, which the API would not
expose to other clients.

**Schema viewer Sections tab.** Added on 2026-11-12. The schema viewer lists sections in
their own tab, between Properties and Attributes, with one `SectionDisplay` accordion per
section built on `AccordionStyled`, so sections look like attributes and relationships. The
Properties tab stays as on `develop`. The tab lists every section that the API returns, Details
and the other built-in sections included, with the Inherited and Builtin flags. The accordion does
not list the section's fields: the Section row of each attribute and relationship already shows
them, as a button that selects the Sections tab and opens the accordion of that section.

**Object type selector in the Profile panel.** Added on 2026-12-21 from the product decision of
2026-11-10. When the kind selected in the create form of a Profile has the `builtin_profile`
section, `GenericObjectForm` passes the object type selector to the form through
`leadingContentBySection`, and the Profile panel shows it above the profile name and priority.
Before a kind is selected, the selector stays above the form, because no section exists yet.
Object templates keep the selector above the form: the product decision covers only the Profile
section.

**Overview tab.** Added on 2026-11-12. The first tab of the object detail page and of the IPAM
detail layout is named Overview, so it no longer shares its name with the Details card it
contains. Only the label changes; the route stays the same.

**Collapsible card with react-aria `Disclosure`.** `@infrahub/ui` already depends on
`react-aria-components`, and the repository activity card uses `Disclosure`. The Extra button stays
a sibling of the trigger because a button cannot nest in a button. Rejected: the Radix accordion,
whose header padding conflicts with `CardHeader`.

**Demo schema on the LAG interface.** `InfraLagInterface` declares `lacp`, `layer2` and `layer3`;
`InfraLagInterfaceL3` redeclares `mtu` with `section: layer3`. The L2 node shows no Layer 3 card
and the L3 node no Layer 2 card, which tests the empty-section rule. Rejected: sections on
`InfraInterface`, which would put sections on every physical interface.

## Files touched

Backend:

- Model and constants: `backend/infrahub/core/schema/section.py` (with `collapsible`),
  `backend/infrahub/core/schema/__init__.py`, `backend/infrahub/core/constants/__init__.py`.
- Schema definitions: `backend/infrahub/core/schema/definitions/internal.py`,
  `backend/templates/basenodeschema_imports.j2`.
- Inheritance, merge, storage, copy: `node_inheritance_handler.py`, `basenode_schema.py`,
  `schema_branch.py`, `manager.py` under `backend/infrahub/core/schema/`.
- Validator: `backend/infrahub/core/validators/schema_branch/section_validator.py`.
- SDK generator: `tasks/backend.py`.
- Generated: `backend/infrahub/core/schema/generated/`, `schema/openapi.json`,
  `docs/docs/reference/schema/`.

Backend tests:

- Unit: `test_schema_branch_sections.py`, `test_node_inheritance.py`,
  `test_schema_update_validation.py`, `test_generated_visibility.py` under
  `backend/tests/unit/core/schema/`, and `backend/tests/unit/api/test_schema_load_contract.py`.
- Component: `backend/tests/component/api/test_40_schema.py`,
  `backend/tests/component/core/schema_manager/test_manager_schema.py`,
  `backend/tests/component/core/schema/schema_branch/test_process_idempotency.py`,
  `backend/tests/component/core/diff/test_ordered_attribute_conflicts.py`.
- Integration: `backend/tests/integration/schema_lifecycle/test_schema_sections_branch_merge.py`.
- Fixtures: `backend/tests/helpers/schema/lag_interface.py`,
  `backend/tests/fixtures/schemas/not_valid_section_01.json`.

SDK (`python_sdk` submodule, separate PR): `infrahub_sdk/ctl/schema_format.py`,
`infrahub_sdk/schema/main.py`, the generated `infrahub_sdk/schema/generated/`, and their tests.
The schema export moved to the server on `develop`, so `backend/infrahub/schema/export/exporter.py`
leaves out the inherited and built-in sections and the `state` of each section.

Frontend (`frontend/app/src/`):

- Section model and rules: `entities/nodes/object/domain/model/field-section.ts`,
  `entities/schema/domain/model/section.ts`, and `group-fields-by-section.ts`,
  `get-data-display-fields.ts` and `has-extra-fields.ts` under
  `entities/nodes/object/domain/rules/`.
- Detail view: `object-details-sections.tsx`, `object-details-card.tsx`, `object-details.tsx`,
  `object-details-tabs.tsx`, `object-data-display/object-data-display.tsx` under
  `entities/nodes/object/ui/object-details/`,
  `shared/components/display/title-with-description.tsx`, `pages/ipam/ipam-details-page.tsx` and
  `pages/ipam/ipam-details-layout.tsx`.
- Forms: `shared/components/form/dynamic-form.tsx`, `form-section-panel.tsx`, `node-form.tsx`,
  `core-file-form.tsx`, `generic-object-form.tsx`, `generic-selector.tsx`.
- Schema viewer: `entities/schema/ui/schema-viewer.tsx`, `schema-viewer-modal.tsx`,
  `section-display.tsx`, `attribute-display.tsx`, `relationship-display.tsx`, `styled.tsx`,
  `hooks/use-scroll-into-view-when-open.ts`; type in `entities/schema/domain/model/schema.ts`.
- Generated: `shared/api/rest/types.generated.ts`, `frontend/app/.betterer.results`.

Demo, end-to-end and documentation:

- `models/base/dcim.yml`, `tests/e2e/data/sites.py`, `tests/e2e/objects/test_object_sections.py`,
  `tests/e2e/README.md`, and `tests/e2e/ipam/test_ip_prefix_list.py` for the Overview tab.
- `docs/docs/schema/field-sections.mdx`, `docs/docs/schema/overview.mdx`, `docs/sidebars.ts`.
- `docs/docs/schema/field-visibility.mdx` for the Extra toggle of each card.
- `dev/knowledge/backend/schema-definitions.md`, `dev/knowledge/frontend/shared-components.md`,
  `dev/knowledge/frontend/entities-structure.md`.
- Changelog fragments `changelog/+ifc-2729-*.md`.

## Known gaps

- Merge validation builds its candidate schema with a two-way update, so a branch that adds a
  field to a section that the default branch removed can pass validation. This belongs to the
  merge schema validation work in `dev/specs/006-merge-schema-validation`.
- An inherited field can be placed in a section only by redeclaring it on the node, as
  `InfraLagInterfaceL3` does for `mtu`. The redeclaration must keep the generic's `kind`.
- The end-to-end test `tests/e2e/objects/test_object_sections.py` has not been run locally; it
  runs in CI.
- A database that loaded the demo schema of this branch before 2026-11-10 stores `max_bundle` with
  `section: advanced`. The server builds its schema from the stored schema without refusing a
  field whose section is not declared (`SchemaManager.load_schema_from_db` passes
  `accept_unknown_sections=True`), and the UI shows that field in Details. A schema load or a
  branch merge validation on that branch still refuses the reference until a load fixes it.
