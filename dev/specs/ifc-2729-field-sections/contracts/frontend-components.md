# Contract: frontend components for field sections

The new pieces, the props added to existing components, and the accessibility behavior the tests
assert. Paths are under `frontend/app/src/`.

## Section partition rule

`entities/nodes/object/domain/rules/group-fields-by-section.ts::groupFieldsBySection`

```typescript
function groupFieldsBySection<T>(
  sections: SectionSchema[] | null | undefined,
  items: T[],
  getSectionName: (item: T) => string | null | undefined
): FieldSection<T>[];
```

`sections` is the list that the schema API returns, Details included. Order and dropping rules:
[data-model.md](../data-model.md#frontend-section-model). The detail view and the form both call
it, so both show the same sections in the same order. It returns no group when `sections` has no
Details section, and the callers then fall back to the layout without sections.

## ObjectDetailsSections

`entities/nodes/object/ui/object-details/object-details-sections.tsx::ObjectDetailsSections` takes
the props of the plain card (`objectSchema`, `objectData`, `permission`, `excludeRelationships`).
It partitions the fields that `getDataDisplayFields` returns (the detail view's visibility rules,
sorted by order weight) and renders one `ObjectDetailsCard` per section with the full schema,
`fieldNames` set to the section's field names, and the section of the schema API as `section`,
Details included. When the partition returns no group, it renders the plain card.

Callers: `ObjectDetails` (the object detail page) and the IPAM detail page. The repository,
GraphQL query and user profile pages keep `ObjectDetailsCard`.

## ObjectDetailsCard

`entities/nodes/object/ui/object-details/object-details-card.tsx::ObjectDetailsCard` gains two
optional props.

```typescript
interface ObjectDetailsCardProps {
  // existing props unchanged
  fieldNames?: string[];    // show only these fields of objectSchema
  section?: SectionSchema;  // undefined: plain card titled `title`, "Details" by default
}
```

- `fieldNames`: the card keeps the full schema, so an attribute allocated from a resource pool
  still finds its `<name>_from_resource_pool` relationship.
- `section` undefined: the header is the title and the Extra button.
- `section` set with `collapsible: true`: the card is a react-aria `Disclosure` that starts open
  unless `section.collapsed` is true. The header is
  `CardHeader > [h2 > trigger button(chevron, label)] [p description] [Extra button]`. The trigger
  button has `aria-describedby` set to the description.
- `section` set with `collapsible: false`: the card has no `Disclosure` and is always expanded,
  whatever `section.collapsed` says. The header is `CardHeader > [h2 label] [p description]
  [Extra button]`. Details, `builtin_profile` and `builtin_template` take this form, because the
  schema API returns them with `collapsible: false`.
- `section` undefined or Details: the card has `data-testid="object-details"`. Any other section:
  the card has `data-testid="object-details-section"` and `data-section={section.name}`.
- The Extra button appears only when one of the card's fields has `display: extra`
  (`hasExtraFields`), and is hidden while the card is collapsed. Its state is local to the card.
  This also applies to the callers that pass no `section`: on stable, the button appeared when any
  field of the schema had `display: extra`.
- Collapsing is not stored; a reload restores the schema's `collapsed` value.

`entities/nodes/object/domain/rules/get-data-display-fields.ts::getDataDisplayFields` is the one
place that applies the visibility rules, for the card, the sections and the data display.
`has-extra-fields.ts::hasExtraFields` tells whether one of the fields it is given has
`display: extra`.

## TitleWithDescription

`shared/components/display/title-with-description.tsx::TitleWithDescription` takes `label`,
`description`, `titleId` and `descriptionId`. It renders the label in an `h2` and, when set, the
description as a muted `<p>` after the `h2`, never inside it. The detail card passes the trigger
button as the label; the form panel passes text. Both headers use it (FR-020).

## DynamicForm, DynamicFields and FormSectionPanel

`shared/components/form/dynamic-form.tsx`:

- `DynamicForm` gains the optional props `sections?: SectionSchema[]` and
  `leadingContentBySection?: Partial<Record<string, React.ReactNode>>`, and renders
  `DynamicFields`.
- `DynamicFields({ fields, sections, leadingContentBySection })` partitions `fields` with the
  rule, reading each field's section from the schema attached to it
  (`field.relationship.section` or `field.attribute?.section`). When the partition returns no
  group, or only Details, it renders the flat list. Otherwise it renders one `FormSectionPanel`
  per section, with `leadingContentBySection[section.name]` above the fields of that panel.
- `fields` stays the only source of default values and submitted data, so a sectioned form sends
  the same request as a flat one (FR-025).
- Panels are always expanded and have no Extra control. A section whose fields the form left out
  has no panel.

Callers that pass sections: `NodeForm` (`sections={schema.sections}`, and its own
`leadingContentBySection` prop) and `CoreFileForm`
(`<DynamicFields fields={fields} sections={schema.sections} />`). Other forms pass none.

`shared/components/form/form-section-panel.tsx::FormSectionPanel` takes `label`, `description`
and `children`, and renders a `Card` with `variant="panel"`, `role="region"`, a `CardHeader` with
`TitleWithDescription`, and the fields in `CardContent`.

## Object type selector of the Profile form

`shared/components/form/generic-object-form.tsx::GenericObjectForm` renders the create form of an
object from a generic, such as `CoreProfile`. When the selected kind has a section named
`builtin_profile` (`PROFILE_SECTION_NAME`), it passes the `GenericSelector` to `ObjectForm` as
`leadingContentBySection={{ builtin_profile: selector }}`, so the selector is the first control of
the Profile panel (FR-022). Before a kind is selected, and for a kind without that section, such
as an object template, the selector stays above the form.

## Schema viewer

- `entities/schema/ui/schema-viewer.tsx`: the tabs are Properties, Sections, Attributes and
  Relationships (`SchemaViewerTab`, also the type of `SchemaViewerModal`'s `defaultTab`). The
  selected tab is state of `SchemaViewerDetails`, so a section link can select the Sections tab.
  The Sections tab renders one `SectionDisplay` per section of the schema API, Details and the
  other built-in sections included, or "No section" when the list is empty. The Properties tab
  does not list sections.
- `entities/schema/ui/section-display.tsx::SectionDisplay`: an `AccordionStyled`, like the
  attribute and relationship accordions, closed by default, titled with the section label and
  its name in the badge, with the description under the title. The body lists Name, Label,
  Description, Order weight, Collapsible, Collapsed, Inherited and Builtin with `PropertyRow`. It
  does not list the section's fields. `defaultOpen` opens it and scrolls it into view.
- `entities/schema/ui/attribute-display.tsx` and `relationship-display.tsx`: a Section row whose
  value is a `SectionLink` button named after the section (`styled.tsx`). Pressing it selects the
  Sections tab and opens the accordion of that section (FR-026).

## Detail page tabs

The first tab of `entities/nodes/object/ui/object-details/object-details-tabs.tsx` and of the IPAM
detail layout (`pages/ipam/ipam-details-layout.tsx`) is named Overview. The card of the fields in
Details keeps the title Details.

## Accessibility

- Each detail card and each form panel is a `region` labelled by its `h2`, so tests find it by
  name: `Details` or the section label (`LACP`). The description is not part of the name.
- A collapsible card's trigger button is named by the section label and has `aria-expanded`.
  A non-collapsible card and a form panel have no button in the title.
- The Extra control is a button named `Extra`.
- The section of a field in the schema viewer is a button named after the section.
- Tests query by role and name (`getByRole("region", { name })`, `getByRole("button", { name })`),
  plus the `data-testid` values above.
