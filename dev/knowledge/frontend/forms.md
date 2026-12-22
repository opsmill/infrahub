# Building forms

> Part of: `dev/knowledge/frontend/` | Related: [Form Guidelines](../../guidelines/frontend/object-forms.md), [Shared Components Inventory](shared-components.md)

How a form in the web app is built: the component a feature starts from, the side panel that
contains it, what happens on submit and on close, and the button bar. Field values, field components,
validation, and profiles are in [Form Guidelines](../../guidelines/frontend/object-forms.md).

## Choose the starting component

| Need | Start from | Location |
|------|------------|----------|
| Create or edit a node of a schema kind | `ObjectForm` | `shared/components/form/object-form.tsx` |
| A list of fields described as data, each one an attribute kind, an enum, a select, or a relationship | `DynamicForm` | `shared/components/form/dynamic-form.tsx` |
| A custom layout, or values that are not `{ source, value }` | `Form` with field components | `shared/components/ui/form.tsx` |

`DynamicForm` renders one field component per entry of `fields`, picked from the entry's `type`, then
the button bar: a Cancel button when `onCancel` is set, and a submit button labeled `submitLabel`, or
"Save" by default. The template selection screen and the generic kind selector that `ObjectForm` can
show first render no `Form`; the form shown after the user's choice renders one, directly or through
`DynamicForm`.

### `ObjectForm` picks a form from the kind

`ObjectForm` checks, in this order:

1. No schema for the kind: a "not found" message.
2. On create, a kind that is not generic, has a template relationship, and has `objectTemplate` still
   `undefined`: the template form, where the user selects "Start from template" or "Start from
   scratch" before the object form renders.
3. A kind with a dedicated form: repositories, number pools, accounts, account groups, account roles,
   global and object permissions, IP address and IP prefix pools, and the node attribute and node
   relationship match triggers.
4. A file kind that generates profiles: `FileWithProfileForm`.
5. A generic kind: `GenericObjectForm`, where the user selects one of the node kinds that use the
   generic, then `ObjectForm` renders for that kind. When only one node kind uses the generic,
   `GenericObjectForm` selects it.
6. On create, an IP address or IP prefix kind: the IPAM creation form, which can allocate the address
   or prefix from a pool.
7. A node kind that generates profiles, or a template kind: `NodeWithProfileForm`, a profile selector
   above `NodeForm`.
8. Any other kind: `NodeForm`.

To give a kind its own form, add a branch next to the other dedicated forms and pass on at least
`onSuccess` and `onCancel` from `ObjectFormProps`, because the side panel closes through them.

### `NodeForm` builds its fields from the schema

`getFormFieldsFromSchema` turns the schema's attributes and relationships into `DynamicForm` entries.
A relationship field takes its default value from the first of these that has one: the node being
edited, the parent node in `FormContext`, the object template, and the selected profiles.

`FormContext` (`shared/components/form/utils/form-context.tsx`) passes a parent node and its schema to
every form below it. The IPAM details layout and the add relationship form provide it. A form below
it fills the new node's parent relationship with that node: a `Parent` relationship when the parent
node's schema has a `Component` relationship to the new node's kind, or the parent side of a
hierarchy when its peer accepts the parent node's kind.

Without `onSubmit`, `NodeForm` creates the node and shows a success toast. On that path, submitting a
form with no values and no profiles does nothing, unless every attribute and relationship of the
schema is read-only. A custom `onSubmit` receives `submittedValues`, `initialValues`, and `profiles`.
Forward the optional metadata values to the payload builder so it can include owner and source
changes. `objectLineageMetadata` and `targetLineageMetadata` each hold `initial` and `submitted` values
for the object and its targets respectively. Bulk edits supply `bulkLineageMetadata` instead.

The payload builders in `shared/components/form/utils/mutations/object-payload.ts` take the schema,
the initial values and the submitted values. They read each field's type and cardinality from the
schema by the field's name, so a form that renders its own fields can use them as well. They send
only the values whose name is an attribute or a relationship of the schema, or a bulk add or remove
key, so a form can keep other values beside them, such as the file that `CoreFileForm` uploads. A
field missing from the submitted values is left unchanged.

### Owners and sources of a field

A `NodeForm` that is not a filter form or a bulk update form adds `metadata` to each field value, with
one key for each scope of owners and sources the field has:

- `own`: the field's own owners and sources on the node the form saves. The payload builders send
  them inside the attribute or relationship input.
- `target`: the owners and sources a profile or an object template gives to that field of its nodes.
  The payload builders send them as `target_field_owners` and `target_field_sources` in
  `node_metadata`.

`getFieldLineageMetadataScopes` (`shared/components/form/utils/get-field-lineage-metadata-scopes.ts`)
gives each field its scopes:

- In the form of any other kind, a field has `own`.
- In a profile or object template form, a field has `own`, and also `target` when the profile or
  the template sets that field on its nodes (`isFieldSetOnObjects`). The name and the priority of the
  profile or template have no scope.

A field without a scope renders no metadata button. Change a scope through
`useFieldLineageMetadata` (`entities/nodes/object/ui/metadata/use-lineage-metadata.ts`), which
keeps the other scope of the field.

## Open a form in a side panel

Render the form in a side panel, `Sheet` from `@infrahub/ui`, with `SlideOverTitle` above it, and close
the side panel from both `onSuccess` and `onCancel`. `ObjectCreateFormTrigger` in
`shared/components/form/object-create-form-trigger.tsx` is the reference:

```tsx
<Sheet isOpen={isOpen} onOpenChange={setIsOpen}>
  <SlideOverTitle schema={schema} currentObjectLabel="New" title={`Create ${schema.label}`} />
  <ObjectForm
    kind={schema.kind}
    onSuccess={() => setIsOpen(false)}
    onCancel={() => setIsOpen(false)}
  />
</Sheet>
```

The side panel's dialog is the scroll area of the form.

### Closing a form with unsaved changes

`Sheet` provides `DismissGuardContext`. While the form has unsaved changes, `Form` blocks any request
from the side panel to close and opens a "Closing form" confirmation instead. Confirming calls
`onCancel`, so a form in a side panel without `onCancel` closes nothing when the user confirms.

The Cancel button calls `onCancel` directly and closes without asking. A form outside a side panel,
such as the proposed change creation page, has no guard.

## Submit and report errors

`Form` validates the fields, then calls `onSubmit` with the values and `{ initialValues }`, the values
the form started from, and waits for its promise. `FormSubmit` shows a pending state while validation
or that promise runs.

- When the promise resolves, `Form` makes the submitted values the new defaults, so the form no
  longer has unsaved changes and the next submit starts from them. Errors the handler set stay.
- When the promise rejects, `Form` logs the error and keeps the values unsaved, so the user can retry.
  The handler reports the failure itself.

A GraphQL error shows as an error toast by default. A permission error shows no message, and an
expired or missing session redirects to the login page. To show any other error in the form instead,
pass `processErrorMessage` to the mutation, store the message as a root error, and render it above
the button bar. Scroll the message into view when it appears, because the buttons stay in view while
the end of the form, where the message is, may not be. The number pool forms do both. In
`entities/resource-manager/ui/number-pool/form/number-pool-create-form.tsx`:

```tsx
await createObject.mutateAsync({
  objectKind: NUMBER_POOL_KIND,
  data: values,
  processErrorMessage: (message) => form.setError("root.server", { type: "server", message }),
});
```

In `number-pool-form.tsx`, next to it:

```tsx
const revealServerError = (element: HTMLDivElement | null) => {
  element?.scrollIntoView({ block: "nearest" });
};

{serverError && (
  <Row ref={revealServerError} role="alert" className="scroll-mb-24 …">
    {serverError}
  </Row>
)}
```

Pass your own `useForm()` result as `form` when the submit handler needs it, as the number pool forms
do to call `form.setError`. `Form` then ignores
its `defaultValues` and `mode` props. Without `form`, `Form` creates one and resets it whenever
`defaultValues` changes. Its `ref` exposes the react-hook-form instance either way.

## Keep the buttons in view with `FormActions`

Put the Cancel and submit buttons of a form that can scroll in `FormActions`, as the form's last
child. Render anything else, such as an error message, above it:

```tsx
// ✅
<Form onSubmit={onSubmit} onCancel={onCancel}>
  <InputField name="name" label="Name" />
  {serverError && <p role="alert">{serverError}</p>}
  <FormActions>
    <Button variant="outline" onPress={onCancel}>Cancel</Button>
    <FormSubmit>Save</FormSubmit>
  </FormActions>
</Form>

// ❌ the separator disappears while the message below the bar is still out of view
<Form onSubmit={onSubmit} onCancel={onCancel}>
  <InputField name="name" label="Name" />
  <FormActions>…</FormActions>
  {serverError && <p role="alert">{serverError}</p>}
</Form>
```

`FormActions` keeps the buttons at the bottom of the box that sticky positioning uses: the nearest
ancestor whose overflow is not `visible` or `clip`. While the end of the form is out of view, the bar
draws a separator and a background, and covers up to 2rem of that box's bottom padding. The separator
comes from a scroll-driven animation in CSS, the `pinned-until-form-end`, `view-timeline-form-end`,
and `timeline-scope-form-end` utilities in `frontend/app/src/app/styles/index.css`. A browser that lacks
`timeline-scope`, `view-timeline`, or `animation-timeline` draws the separator and the background at
all times, and does not cover the padding.

The bar's 13px negative top margin assumes the 24px that the form's default `space-y-6` puts above it.
When less than 13px separates the last child from the bar, for example with `space-y-3` or smaller,
the bar overlaps that child. A flex or grid `gap` adds to that space instead, and also opens the same
gap between the bar and the marker after it.

When `FormActions` is a direct child, `Form` gives its inputs, text areas, selects, buttons, and
editable elements a 6rem bottom scroll margin, so a control scrolled into view at the bottom edge
stops above the bar. The buttons in the bar are left out, because sticky positioning keeps them in
view while the form is in view. Another
element that scrolls into view, such as an error message, needs `scroll-mb-24` itself.

Do not put a wrapper whose overflow is not `visible` or `clip`, and that grows with its content,
between the form and its scroll area: the bar sticks to that wrapper and scrolls away with the form.
A form in a popover that never scrolls uses a plain `Row`.

## Test a form

- Component tests: [Writing Component Tests](../../guides/frontend/writing-component-tests.md) shows a
  form rendered with default values, submitted through its button, and checked on the visible
  outcome. `shared/components/ui/form.test.tsx` covers `FormActions` in a scroll area.
- End-to-end tests: [Writing E2E Tests](../../guides/frontend/writing-e2e-tests.md) lists the helpers
  that fill form fields. `tests/e2e/form/` contains the tests of the multi-select and two-step select
  fields; the tests of a feature's form are in that feature's folder, such as `tests/e2e/objects/`.
