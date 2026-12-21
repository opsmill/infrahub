# Feature Specification: Schema-defined field sections

**Feature Branch**: `ple-field-sections-ifc-2729`

**Created**: 2026-11-04

**Input**: Epic [IFC-2729](https://opsmill.atlassian.net/browse/IFC-2729) (tasks
[IFC-3566](https://opsmill.atlassian.net/browse/IFC-3566) schema,
[IFC-3567](https://opsmill.atlassian.net/browse/IFC-3567) schema API,
[IFC-3568](https://opsmill.atlassian.net/browse/IFC-3568) detail view,
[IFC-3569](https://opsmill.atlassian.net/browse/IFC-3569) forms,
[IFC-3570](https://opsmill.atlassian.net/browse/IFC-3570) documentation), product idea
[INFP-596](https://opsmill.atlassian.net/browse/INFP-596),
[field sections mockup](https://claude.ai/artifact/NZNYnYuRGviP3X6TgYoSUS),
[UI check-in of 2026-10-13](https://docs.google.com/document/d/1RIxR2abmaqtkr7vSy7Oggs9-xmFiifxOBA6sxrt89C0/edit).

A schema designer declares named sections on a node or generic and assigns attributes and
relationships to them. Operators then view one card per section on the node detail page and one
panel per section in the create and edit forms. The schema API and the SDK return the sections so
other clients can group fields the same way. The schema, the API and the UI all say "section":
the schema properties were named `containers` and `container` until the product owner renamed
them to `sections` and `section` on 2026-11-19
([INFP-596 solution overview](https://app.notion.com/p/414228b8302580769d48fe65d3d3c3ce)).

## Decisions

- The schema-of-the-schema gains `sections` on nodes and generics and `section` on attributes
  and relationships. A graph migration adds these attributes to the stored schema; no GraphQL
  change.
- The form uses bordered panels with the same header as the detail card (mockup option B). The
  section description is muted text under the section title.
- Infrahub provides the Details section on every node, generic, profile and template, with the
  name `details`, the label Details and order weight 1. `details` is the default value of
  `section`, so a field without `section` is in Details. A section with an `order_weight` lower
  than 1 is shown above Details; a section with a weight of 1 or more, or without a weight, is
  shown below it. The product owner set these rules on 2026-11-10; before them, Details was
  always the first section and fields without a section had no `section` value.
- The schema API lists Details in `sections`, first, with the read-only flag `builtin: true`.
  Infrahub does not store it, does not count it in the schema diff and leaves it out of the
  schema export, so an exported file loads again. `details` cannot be declared, and a node
  cannot change the properties of Details. The original
  decision also made an Advanced section implicit (never stored, never returned in `sections`,
  always accepted as a `section` value, shown last and collapsed). The product owner reversed it
  on 2026-11-10: `advanced` is an ordinary section name, and a field can reference it only when
  the node declares or inherits a section of that name.
- Section names that start with `builtin_` are reserved for the sections Infrahub generates:
  a node or generic cannot declare one. The product owner added this rule on 2026-11-10. The
  solution overview names the generated sections `profile` and `template`; the team kept
  `builtin_profile` and `builtin_template` with the `builtin_` prefix rule.
- A relationship of kind `Component` or `Generic` with cardinality many has its own tab on the
  detail page, so a load that sets its `section` to anything other than `details` is rejected.
  The product owner decided this on 2026-11-10.
- A section has a `collapsible` flag, true by default. Only the detail card of a collapsible
  section has a collapse control. `collapsed` sets the initial state of that card, applies to
  the detail view only and requires `collapsible`: a load that sets `collapsed: true` with
  `collapsible: false` is rejected. The Details card and the cards of the generated Profile and
  Template sections are not collapsible. Form panels are always expanded. Added on 2026-11-12.
- The schema viewer lists the sections of a kind in a Sections tab, between Properties and
  Attributes, and the Properties tab does not list them. Added on 2026-11-12. The schema viewer
  decisions below come from a design exploration in draft pull request
  [#11519](https://github.com/opsmill/infrahub/pull/11519), now closed; its record is
  [03-decisions.md](https://github.com/opsmill/infrahub/blob/bb87b6906250bdc2f7a98bd1771595c5cd2e0bbb/.design/schema-viewer-sections/03-decisions.md):
  - Each section is an accordion styled like the attribute and relationship accordions. It
    shows the section's name, label, description, order weight, collapsible, collapsed, inherited
    and builtin values, and not the fields placed in it, because the attribute and relationship
    accordions already show each field's section.
  - The tab lists every section of the kind, Details and the other built-in sections included.
    The section of each attribute and relationship links to it: selecting the link opens the
    Sections tab with the accordion of that section open. Added on 2026-12-21 from the product
    page of INFP-596.
  - The tab was first named Containers, after the schema key of the time. It follows the rename
    of the schema keys to `sections` and `section`.
  - Rejected: a sections block or summary in the Properties tab (revisions 1 to 4 of the
    exploration). Reading how a kind's fields are grouped is a separate task from reading the
    kind's properties, so it has its own tab, and the Properties tab stays as it is on develop.
  - Dropped with it: titles on the Properties tab groups and moving the Icon row to the Menu
    group, which only made sense while the Properties tab changed.
- The first tab of the object detail page and of the IPAM detail page is named Overview instead
  of Details. The card of the fields without a section keeps the title Details. Added on
  2026-11-12.
- The Extra toggle is per section.
- The object type selector of the create form of a Profile is in the Profile panel, once the
  operator has selected a kind. Added on 2026-12-21 from the decision of 2026-11-10 on the product
  page of INFP-596.
- Sections inherited from a generic merge by name; the node's definition wins, then the first
  generic in `inherit_from`.
- Generated profiles and object templates copy the node's sections. Generated profiles also get
  a Profile section (`builtin_profile`, label Profile, order weight -100, not collapsible) that
  holds `profile_name` and `profile_priority`, so a profile shows its name and priority above
  Details. The product owner added this on 2026-11-10. Generated object templates also get a
  Template section (`builtin_template`, label Template, order weight -100, not collapsible) that
  holds `template_name`, so a template shows its name above Details. This was added on 2026-11-12.
- The demo schema (`models/base/dcim.yml`) carries LACP, Layer 2 and Layer 3 sections on the
  `InfraLagInterface` generic, and the end-to-end test uses it.

## User scenarios

### User Story 1 - Declare sections in the schema (P1)

A schema designer models a LAG interface with about sixteen attributes and relationships. They add
LACP, Layer 2 and Layer 3 sections to the node and set `section` on the matching fields. Name,
description, status, role, device and tags keep no section. The load succeeds. When they mistype
a section name, the load fails with a message that names the node, the field and the section.

1. **Given** a node with three sections and fields that reference them, **When** it is loaded,
   **Then** reading it back returns the sections with name, label, description, order weight,
   collapsible and collapsed flags, and each field with its section name.
2. **Given** a field whose `section` the node does not declare, **When** it is loaded, **Then**
   the load is rejected with
   `<Kind>.attributes.<name>.section: section '<x>' is not declared on <Kind>` (or
   `relationships.<name>` for a relationship).
3. **Given** two sections with the same name on one node, **When** it is loaded, **Then** the
   load is rejected with `<Kind>.sections: section names must be unique, duplicate '<x>'`.
4. **Given** a section named `details`, **When** it is loaded, **Then** the load is rejected
   with `<Kind>.sections: 'details' is a built-in section and cannot be declared`. A section
   whose name starts with `builtin_` is rejected with
   `<Kind>.sections: '<x>' starts with the reserved prefix 'builtin_' and cannot be declared`.
   A field with `section: details` loads and is in Details.
5. **Given** a field with `section: advanced` and no declared section of that name, **When**
   it is loaded, **Then** the load is rejected with the unknown section error of scenario 2. With
   a declared `advanced` section, the load succeeds.
6. **Given** a loaded schema, **When** it is loaded again with a section left out of the list,
   **Then** the section stays; removing it needs `state: absent` on the item.
7. **Given** a schema with sections, **When** a section label changes or a field moves to
   another section, **Then** the load needs no migration and no constraint check.
8. **Given** a section with `collapsed: true` and `collapsible: false`, **When** it is loaded,
   **Then** the load is rejected with `<Kind>.sections.<name>: collapsed requires collapsible`.
9. **Given** a loaded schema with sections, **When** the designer opens the kind in the schema
   viewer, **Then** a Sections tab between Properties and Attributes lists one closed accordion
   per section, Details included, titled with its label and name. Opening one shows its name,
   label, description, order weight, collapsible, collapsed, inherited and builtin values, and
   not the fields it holds. The Properties tab does not list the sections. Selecting the section
   of an attribute or a relationship opens the Sections tab with that section open.
10. **Given** a relationship of kind `Component` or `Generic` with cardinality many and
   `section: layer2`, **When** it is loaded, **Then** the load is rejected with
   `<Kind>.relationships.<name>.section: a relationship of kind <kind> with cardinality many has its own tab and cannot be in section '<x>'`.
11. **Given** a loaded field in a section, **When** the schema is loaded again with
   `section: details` on the field or without its `section` line, **Then** the field is in
   Details. `optional` behaves differently: a file that leaves it out keeps the stored value.

### User Story 2 - Inherit sections from a generic (P1)

The schema designer declares the sections once on the LAG interface generic. The L2 and L3 LAG
interface nodes show the same sections.

1. **Given** a generic with sections and a node that declares none, **When** the schema is
   loaded, **Then** the node returns the generic's sections and its inherited fields keep their
   section.
2. **Given** a node that declares a section with the same name as one of the generic's, **When**
   the schema is loaded, **Then** the node returns its own definition for that name and the
   generic's for the other names.
3. **Given** a node that redeclares an inherited attribute with another `section`, **When** the
   schema is loaded, **Then** the node's attribute uses the node's section, under the existing
   override rules. When the node redeclares it without `section`, the node's attribute is in
   Details.
4. **Given** two generics in `inherit_from` that declare the same section name, **When** the
   schema is loaded, **Then** the first generic's definition is used.
5. **Given** an inherited field whose section exists only on the generic, **When** the section
   is removed from the generic, **Then** the next load is rejected with the unknown section error.
6. **Given** a schema with inherited sections, **When** it is processed twice, **Then** the
   sections are the same, with no duplicates.

### User Story 3 - View a node by section (P1)

An operator opens the Overview tab of LAG interface `bond0`. They view a Details card, then LACP,
Layer 2 and Layer 3 cards. They collapse Layer 2. The MAC address
is an extra field of Layer 2, so it appears only after they switch on Extra in that card.

1. **Given** a node with sections, **When** the detail page opens, **Then** it shows one card
   per section with an order weight below 1, then a Details card with the fields in Details, then
   one card per other section, each group in order weight order, a section with order weight 1
   after Details and the sections without order weight last, and each card listing its fields in
   order weight order.
2. **Given** a collapsible section with `collapsed: true`, **When** the page opens, **Then** that
   card shows only its header, and selecting the header expands it.
3. **Given** a section with `collapsible: false`, **When** the page opens, **Then** its card has
   no collapse control and is expanded. The Details card and the Profile and Template cards are
   never collapsible.
4. **Given** a section with fields marked `display: extra`, **When** the page opens, **Then** those
   fields are hidden behind that card's own Extra control; a card without extra fields has none.
5. **Given** a node without sectioned fields, **When** the detail page opens, **Then** it shows the
   single Details card as before.
6. **Given** a section for which the node has no field of the detail page, Details included,
   **When** the page opens, **Then** no card is shown for it. A section whose fields all have
   `display: extra` keeps its card, with only its Extra control.
7. **Given** a profile or object template of a node with sections, **When** its detail page
   opens, **Then** it shows the same sections as the node. A profile also shows a Profile card,
   with the profile name and priority, above the Details card, and an object template shows a
   Template card, with the template name, above the Details card.
8. **Given** the detail page of an object or of an object opened from the IPAM pages, **When** it
   opens, **Then** its first tab is named Overview and the card of the fields without a section
   is titled Details.

### User Story 4 - Edit a node by section (P2)

The operator edits `bond0` to change the LACP rate. The form shows a Details panel, then one panel
per section with the same titles and order as the detail page, all expanded. The saved value is
the same as without panels.

1. **Given** the create or edit form of a node with sections, **When** it opens, **Then** the
   fields are grouped into bordered panels, one per section in order weight order, headed with
   the section label, and the panels of sections with a negative order weight come before the
   Details panel. The form of a Profile shows the Profile panel first, with the object type
   selector at its top in the create form, and the form of an object template shows the Template
   panel first.
2. **Given** a section whose fields are all read-only or left out of the form, **When** the form
   opens, **Then** no panel is shown for it.
3. **Given** a sectioned form, **When** the operator saves, **Then** the request is identical to
   the one sent without sections.
4. **Given** a node without sections, **When** the form opens, **Then** it is the flat list.
5. **Given** a section with `collapsed: true`, **When** the form opens, **Then** its panel is
   expanded.
6. **Given** a validation error on a field, **When** it is reported, **Then** it is shown on that
   field inside its panel.

### User Story 5 - Reuse the sections outside the web interface (P2)

An automation engineer reads the node schema through the Python SDK and groups the fields of a
portal form with the same sections.

1. **Given** a node with sections, **When** a client reads the schema API, **Then** the node
   carries `sections`, Details first, and each field its `section`, `details` when unset.
2. **Given** a node without sections, **When** a client reads the schema API, **Then**
   `sections` lists only Details and each `section` is `details`.
3. **Given** a schema file with sections, **When** the SDK validates it offline, **Then** it is
   accepted, and `infrahubctl schema format` writes the new keys in a fixed position.

### User Story 6 - Read how sections work (P3)

A schema designer reads the schema reference and a schema guide and finds the section
properties, the Details section, the order rules, the inheritance rules and the
errors.

1. **Given** the schema reference, **When** the designer opens the node, generic, attribute and
   relationship pages, **Then** `sections` and `section` are listed with a description.
2. **Given** the schema guides, **When** the designer looks for sections, **Then** one guide
   explains them with an example schema.

## Edge cases

- A section name and an attribute name are separate namespaces; both may be `mtu`.
- A section without `order_weight` comes after the weighted ones, in declaration order. Infrahub
  does not fill section order weights.
- A section with `order_weight: 1` is shown below Details, which also has the weight 1. Only a
  weight lower than 1 places a section above Details.
- On a node, inherited sections come first, in the order the generics list them (first generic
  in `inherit_from` first), then the node's own sections. A node section with the same name
  as an inherited one takes the inherited one's position.
- A field marked `display: extra` stays behind its section's Extra control on the detail page and
  is shown in the form as before.
- A relationship of kind `Component` or `Generic` with cardinality many has its own tab on the
  detail page and is in no section; a `section` other than `details` on it is rejected.
- A node that declares a section with no field loads without error and shows no card for it.
- Collapsing a card is not remembered across page loads or users.

## Requirements

### Schema contract

- **FR-001**: A node or generic schema MUST accept an optional `sections` list. Each item has a
  required `name` and `label`, an optional `description` and `order_weight`, a `collapsible` flag
  (default true), a `collapsed` flag (default false, detail view only) and a `state` (default
  `present`, `absent` removes the item on reload). The API also returns the read-only flags
  `inherited` and `builtin`; a load that sends them gets a read-only warning and the values are
  not used.
- **FR-002**: An attribute or relationship schema MUST accept an optional `section` text value
  whose default is `details`. A reload that sets `section: details` or leaves `section` out
  moves the field to Details.
- **FR-003**: A section `name` MUST follow the attribute name format and length rules, MUST be
  unique among the sections a node declares, MUST NOT be `details` and MUST NOT start with
  `builtin_`. Only the fields of a generated profile can reference `builtin_profile`, and only
  the fields of a generated template can reference `builtin_template`. A section MUST NOT set
  `collapsed: true` with `collapsible: false`. A relationship of kind `Component` or `Generic`
  with cardinality many MUST have `section: details`.
- **FR-004**: Schema loading MUST reject a field whose `section` is not a section of the node
  after inheritance, Details included. For a field declared on a generic, the message names the
  generic.
- **FR-005**: Changing sections or section assignments MUST NOT require a migration or a
  constraint check.
- **FR-006**: Sections and assignments MUST be stored with the schema of each branch, returned
  unchanged after a reload, and carried to the default branch by a branch merge.
- **FR-007**: A reload MUST merge `sections` by name, keep the declaration order of the schema
  file, keep sections it leaves out, and remove items with `state: absent`. A load or merge that
  only reorders sections is a schema change, and two branches that reorder the same kind's
  sections differently report a conflict on `sections`.

### Inheritance

- **FR-008**: A node MUST receive the sections of its generics, merged by name. A node section
  replaces the generic's section of the same name entirely. Between generics, the first in
  `inherit_from` wins.
- **FR-009**: An inherited field MUST keep the generic's `section`. A node that redeclares the
  field MAY set another section.
- **FR-010**: Processing a schema twice MUST yield the same sections.
- **FR-011**: Generated profiles and object templates MUST carry the node's sections. Generated
  profiles MUST also carry the `builtin_profile` section (label Profile, order weight -100, not
  collapsible, `builtin: true`) and
  place `profile_name` and `profile_priority` in it. Generated object templates, of a node or of
  a generic, MUST also carry the `builtin_template` section (label Template, order weight -100,
  not collapsible, `builtin: true`)
  and place `template_name` in it.

### Schema API and SDK

- **FR-012**: The schema API MUST return `sections` on nodes, generics, profiles and templates
  and `section` on attributes and relationships (`details` when unset), after inheritance, with
  `inherited: true` on each section a node takes from a generic. `sections` MUST list Details
  first (label Details, order weight 1, not collapsible, `builtin: true`); a profile also lists
  `builtin_profile` and a template `builtin_template`, both with `builtin: true`. Infrahub stores
  only the sections a node declares and rebuilds the inherited and built-in ones on load; the
  built-in sections do not count in the schema diff.
- **FR-013**: The schema load endpoint and the SDK offline validation MUST accept both properties.
  The SDK formatter MUST place them in a fixed position, and the schema export (`GET /api/schema/export`,
  which `infrahubctl schema export` calls) MUST leave out the sections a node inherits, the
  built-in sections and the `state` of each section.
- **FR-014**: The GraphQL schema and queries MUST NOT change.

### Detail view

- **FR-015**: The detail page MUST order the cards by the `order_weight` of their section, lowest
  first, with Details at order weight 1 before the other sections of that weight and the sections
  without `order_weight` last in declaration order, and MUST omit the card of a section that holds
  no field of the detail page, Details included. A field whose `section` names no section of the
  kind MUST be shown in Details.
- **FR-016**: Each section card MUST use the rows of the Details card, titled with the section
  label, with its fields ordered by `order_weight`.
- **FR-017**: The card of a section with `collapsible: true` MUST be collapsible from its header
  and start collapsed when the section sets `collapsed: true`. The card of a section with
  `collapsible: false` MUST have no collapse control and MUST always be expanded. The Details card
  and the cards of `builtin_profile` and `builtin_template` are not collapsible.
- **FR-018**: Each section card MUST have its own Extra control, shown only when the section has a
  `display: extra` field.
- **FR-019**: A node without sectioned fields MUST render the single Details card as before. The
  object detail page and the IPAM detail page render sections; the other pages that reuse the
  Details card (repository, GraphQL query, user profile) keep the single card. The first tab of
  the object detail page and of the IPAM detail page MUST be named Overview; the card of the
  fields without a section keeps the title Details.
- **FR-020**: The section header MUST show the section label and, when set, the description as
  muted text under it, in the detail card and in the form panel.

### Forms

- **FR-021**: The create and edit forms, including the file object form, MUST group fields into
  bordered panels, one per section by `order_weight`, with the same header as the detail card.
- **FR-022**: In a form with at least one section other than Details, the fields in Details MUST
  be shown in a Details panel, in the order of FR-015. The object type selector of the create form
  of a Profile MUST be the first control of the Profile panel once a kind is selected.
- **FR-023**: Form panels MUST always be expanded, including those of sections with
  `collapsed: true`.
- **FR-024**: A panel with no field left after the form's own filtering MUST be omitted.
- **FR-025**: Grouping MUST NOT change the data the form sends; a form without sections MUST remain
  the flat list.

### Schema viewer and documentation

- **FR-026**: The schema viewer MUST list a kind's sections in a Sections tab placed between
  the Properties and Attributes tabs, as one accordion per section styled like the attribute
  accordions, closed by default and titled with the section label and name. An open accordion
  MUST show the name, label, description, order weight, collapsible, collapsed, inherited and
  builtin values, and MUST NOT list the section's fields. The tab MUST list every section of the
  kind, Details and the other built-in sections included. The Properties tab MUST NOT list
  sections. Each attribute and relationship accordion MUST show the field's section as a link
  that selects the Sections tab and opens that section.
- **FR-027**: The generated schema reference MUST describe both properties, a schema guide MUST
  explain sections with an example, and changelog fragments MUST describe the change.

## Success criteria

- **SC-001**: On the demo, an operator views the L2 LAG interface as Details, LACP and Layer 2
  cards and the L3 LAG interface as Details, LACP and Layer 3 cards.
- **SC-002**: Every schema that loads today still loads, and every detail page and form of a node
  without sections renders as before.
- **SC-003**: A schema API or SDK client reads the same sections and assignments as the web
  interface renders, with no extra call.

## Out of scope

- A grid layout for sections.
- Configuring sections from the UI.
- Grouping columns in the list view.
- Remembering collapsed sections per user.
- Placing an inherited field in a section without redeclaring it on the node.
