# Contract: sections in the schema REST API

Applies to `GET /api/schema`, `GET /api/schema/{kind}` and `POST /api/schema/load`. The GraphQL
schema and queries do not change. Examples use the LAG interface; keys this feature does not touch
are left out.

## What GET /api/schema and GET /api/schema/{kind} return

- Nodes, generics, profiles and templates carry `sections`: a list of
  `{name, label, description, order_weight, collapsible, collapsed, state, inherited, builtin}`
  items. `state` is `present` on every item a read returns.
- The list always starts with the Details section, which Infrahub provides:
  `{"name": "details", "label": "Details", "description": null, "order_weight": 1, "collapsible": false, "collapsed": false, "state": "present", "inherited": false, "builtin": true}`.
- On a node, the rest of the list is the result of inheritance: the inherited sections first, in
  the order of the generics in `inherit_from` and of each generic's list, then the node's own
  sections. A node section with the same name as an inherited one takes its position.
- `inherited` is `true` on a copy taken from a generic and `false` on a section the kind
  declares. Profiles and templates return the sections of their node with `inherited: false`.
  A profile also returns, after Details,
  `{"name": "builtin_profile", "label": "Profile", "description": null, "order_weight": -100, "collapsible": false, "collapsed": false, "state": "present", "inherited": false, "builtin": true}`,
  and its `profile_name` and `profile_priority` attributes have `"section": "builtin_profile"`.
  A template, generated for a node or for a generic, also returns, after Details,
  `{"name": "builtin_template", "label": "Template", "description": null, "order_weight": -100, "collapsible": false, "collapsed": false, "state": "present", "inherited": false, "builtin": true}`,
  and its `template_name` attribute has `"section": "builtin_template"`.
- `builtin` is `true` on the sections that Infrahub provides (`details`, `builtin_profile`,
  `builtin_template`) and `false` on the others. A section named `advanced` is listed like any
  other section.
- Attributes and relationships carry `section`: the section name, `details` for the Details
  section.
- Clients order the sections by `order_weight`, lowest first: the sections with a weight lower
  than 1 come before Details, and a section with the weight 1 comes after it. The items without
  a weight come last, in list order.
- Both fields are returned on every branch, with the values stored on that branch.

Example `GET /api/schema/InfraLagInterface` (abridged):

```json
{
  "kind": "InfraLagInterface",
  "sections": [
    {"name": "details", "label": "Details", "description": null, "order_weight": 1, "collapsible": false, "collapsed": false, "state": "present", "inherited": false, "builtin": true},
    {"name": "lacp", "label": "LACP", "description": "Link aggregation settings", "order_weight": 100, "collapsible": true, "collapsed": false, "state": "present", "inherited": false, "builtin": false},
    {"name": "layer2", "label": "Layer 2", "description": "Switching settings of the bundle", "order_weight": 200, "collapsible": true, "collapsed": false, "state": "present", "inherited": false, "builtin": false},
    {"name": "layer3", "label": "Layer 3", "description": "Addressing and MTU", "order_weight": 300, "collapsible": true, "collapsed": true, "state": "present", "inherited": false, "builtin": false}
  ],
  "attributes": [
    {"name": "lacp", "kind": "Text", "section": "lacp"},
    {"name": "minimum_links", "kind": "Number", "section": "lacp"},
    {"name": "max_bundle", "kind": "Number", "section": "details"}
  ],
  "relationships": [
    {"name": "mlag", "peer": "InfraMlagInterface", "section": "lacp"}
  ]
}
```

`GET /api/schema/InfraLagInterfaceL2` returns Details and the same three sections with
`inherited: true`. A kind without sections returns only Details in `sections` and
`"section": "details"` on every field.

## What POST /api/schema/load accepts

- `sections` on a node or generic: items with a required `name` and `label` and an optional
  `description`, `order_weight`, `collapsible`, `collapsed` and `state`. `"state": "absent"`
  removes the item. `collapsible` defaults to `true`.
  `inherited` and `builtin` are read-only: a load that sends one gets the warning
  `'sections.inherited' is a read-only field, the submitted value is ignored`, or the same for
  `builtin`. An unknown key inside an item fails the write contract with a 422.
- `section` on an attribute or relationship: a string, `details` by default. On a reload,
  `section: details` or leaving the key out moves the field to Details.
- A load that only changes sections or assignments reports no migration and no constraint
  check.
- A load that leaves a section out of the list keeps it.
- A load that only reorders sections is a schema change and stores the new order. A branch merge
  where both branches reorder the same kind's sections differently reports a conflict on
  `sections`.

Example request body (abridged):

```json
{
  "schemas": [
    {
      "version": "1.0",
      "generics": [
        {
          "name": "LagInterface",
          "namespace": "Infra",
          "sections": [
            {"name": "lacp", "label": "LACP", "order_weight": 100},
            {"name": "layer2", "label": "Layer 2", "order_weight": 200, "description": "Switching settings of the bundle"},
            {"name": "layer3", "label": "Layer 3", "order_weight": 300, "collapsed": true}
          ],
          "attributes": [
            {"name": "lacp", "kind": "Text", "section": "lacp"},
            {"name": "max_bundle", "kind": "Number", "optional": true}
          ]
        }
      ]
    }
  ]
}
```

## Rejected loads

Each rejection is a 422 with the body
`{"data": null, "errors": [{"message": "<message>", "extensions": {"code": 422}}]}`:

- A field references a section the kind does not have after inheritance, such as `advanced` on
  a kind without a section of that name, or `builtin_profile` or `builtin_template` on a node or
  generic:
  `InfraLagInterfaceL2.attributes.mtu.section: section 'layer4' is not declared on InfraLagInterfaceL2`.
  A relationship gives `relationships.<name>.section`. For a field declared on a generic, the
  message names the generic.
- A kind declares the same section name twice:
  `InfraLagInterface.sections: section names must be unique, duplicate 'lacp'`.
- A section is named `details`:
  `InfraLagInterface.sections: 'details' is a built-in section and cannot be declared`.
- A section name starts with `builtin_`:
  `InfraLagInterface.sections: 'builtin_x' starts with the reserved prefix 'builtin_' and cannot be declared`.
- A section sets `collapsed: true` with `collapsible: false`:
  `InfraLagInterface.sections.summary: collapsed requires collapsible`.
- A relationship of kind `Component` or `Generic` with cardinality many has a `section` other
  than `details`:
  `InfraLagInterfaceL3.relationships.ip_addresses.section: a relationship of kind Component with cardinality many has its own tab and cannot be in section 'layer3'`.

A section item without `label`, or with a `name` outside the attribute name rules, fails the
write contract's Pydantic validation with the standard FastAPI `detail` body, before the validator
runs.

## SDK

- `infrahub_sdk.schema.generated` gains `SectionSchemaRead` (with `inherited` and `builtin`) and
  `SectionSchemaWrite`; the node, attribute and relationship models gain `sections` and
  `section` (default `details`), so offline validation accepts both. `infrahub_sdk.schema.main`
  exports both section models.
- `infrahubctl schema export` calls `GET /api/schema/export`, which writes only the sections
  whose `inherited` and `builtin` are `false`, without `inherited`, `builtin` and `state`.
- `infrahubctl schema format` places `sections` after `uniqueness_constraints` and `section`
  last before the trailing `order_weight` of an attribute or relationship. Section item keys are
  ordered `name`, `label`, `description`, `order_weight`, `collapsible`, `collapsed`, `state`.
