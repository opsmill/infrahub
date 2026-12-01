# Building Forms

> Part of: `dev/knowledge/frontend/` | Related: [Form Guidelines](../../guidelines/frontend/object-forms.md), [Shared Components Inventory](shared-components.md)

How a form in the web app is put together: the component a feature starts from, the side panel that
holds it, what happens on submit and on close, and the button bar. Field values, field components,
validation and profiles are in [Form Guidelines](../../guidelines/frontend/object-forms.md).

## Choose the starting component

| Need | Start from | Location |
|------|------------|----------|
| Create or edit a node of a schema kind | `ObjectForm` | `shared/components/form/object-form.tsx` |
| A list of fields described as data, each one an attribute kind, an enum, a select or a relationship | `DynamicForm` | `shared/components/form/dynamic-form.tsx` |
| A custom layout, or values that are not `{ source, value }` | `Form` with field components | `shared/components/ui/form.tsx` |

`DynamicForm` renders one field component per entry of `fields`, picked from the entry's `type`, then
the button bar: a Cancel button when `onCancel` is set, and a submit button labeled `submitLabel`, or
"Save" by default. `Form` is the shell under both of the others.

### `ObjectForm` picks a form from the kind

`ObjectForm` checks, in this order:

1. No schema for the kind: a "not found" message.
2. On create, a kind that is not generic, has a template relationship and has `objectTemplate` still
   `undefined`: the template form, where the user selects "Start from template" or "Start from scratch" before the
   object form renders.
3. A kind with a dedicated form: repositories, number pools, accounts, account groups, account roles,
   global and object permissions, IP address and IP prefix pools, and the node attribute and node
   relationship match triggers.
4. A file kind that generates profiles: `FileWithProfileForm`.
5. A generic kind: `GenericObjectForm`, where the user selects one of the node kinds that use the
   generic, then `ObjectForm` renders for that kind. A generic used by one node kind selects it.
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
edited, the parent node in `FormContext`, the object template, the selected profiles.

`FormContext` (`shared/components/form/utils/form-context.tsx`) carries a parent node and its schema
to every form below it. The IPAM details layout and the add relationship form provide it, so a form
opened from a node fills the new node's parent relationship with that node: a `Parent` relationship
whose peer has a `Component` relationship to the new node's kind, or the parent side of a hierarchy.

Without `onSubmit`, `NodeForm` creates the node and shows a success toast. Submitting a form with no
values and no profiles does nothing, unless every attribute and relationship of the schema is read-only.
With `onSubmit`, `NodeForm` calls it with the values, the field entries and the profiles; the edit
form uses this to send an update with only the fields that differ from their defaults
(`entities/nodes/object/ui/object-edit/object-item-edit-paginated.tsx`).

## Open a form in a side panel

Render the form in `Sheet` from `@infrahub/ui`, with `SlideOverTitle` above it, and close the sheet
from both `onSuccess` and `onCancel`. `ObjectCreateFormTrigger` in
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

The sheet's dialog is the scroll area of the form: it scrolls and has 12px of padding.

### Closing a form with unsaved changes

`Sheet` provides `DismissGuardContext`. While the form has unsaved changes, `Form` blocks any request
from the sheet to close and opens a "Closing form" confirmation instead. Confirming calls `onCancel`,
so a form in a sheet without `onCancel` closes nothing when the user confirms.

The Cancel button calls `onCancel` directly and closes without asking. A form outside a sheet, such as
the proposed change creation page, has no guard.

## Submit and report errors

`Form` validates the fields, then calls `onSubmit` with the values and waits for its promise.
`FormSubmit` shows a pending state while validation or that promise runs.

- When the promise resolves, `Form` makes the submitted values the new defaults, so the form no
  longer has unsaved changes. Errors the handler set stay.
- When the promise rejects, `Form` logs the error and keeps the values unsaved, so the user can retry.
  The handler reports the failure itself.

A GraphQL error shows as an error toast by default. To show it in the form instead, pass
`processErrorMessage` to the mutation, store the message as a root error, and render it above the
button bar. The number pool forms do this
(`entities/resource-manager/ui/number-pool/form/number-pool-create-form.tsx`):

```tsx
const form = useForm<NumberPoolFormData>({ defaultValues });

await createObject.mutateAsync({
  objectKind: NUMBER_POOL_KIND,
  data: values,
  processErrorMessage: (message) => form.setError("root.server", { type: "server", message }),
});
```

Pass your own `useForm()` result as `form` when the handler needs it, as above. `Form` then ignores
its `defaultValues` and `mode` props. Without `form`, `Form` creates one and resets it whenever
`defaultValues` changes. Its `ref` exposes the react-hook-form instance either way.

`FormField` unregisters a field when it unmounts, so a field hidden by a condition is left out of the
submitted values.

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
comes from a scroll-driven animation in CSS, the `pinned-until-form-end`, `view-timeline-form-end` and
`timeline-scope-form-end` utilities in `frontend/app/src/app/styles/index.css`. A browser that lacks
`timeline-scope`, `view-timeline` or `animation-timeline` draws the separator and the background at
all times.

When `FormActions` is a direct child, `Form` gives its inputs, text areas, selects, buttons and
editable elements a 6rem bottom scroll margin, so a control scrolled into view at the bottom edge
stops above the bar.

Keep an `overflow-hidden` wrapper that grows with its content out from between the form and the area
that scrolls: the bar sticks to that wrapper and scrolls away with the form. A form in a popover that
never scrolls keeps a plain `Row`.

## Test a form

- Component tests: [Writing Component Tests](../../guides/frontend/writing-component-tests.md) shows a
  form rendered with default values, submitted through its button, and checked on the visible
  outcome. `shared/components/ui/form.test.tsx` covers `FormActions` in a scroll area.
- End-to-end tests: `tests/e2e/helpers.py` has `select_combobox_option` and `select_pool` to fill
  fields; `tests/e2e/form/` holds the form tests. See
  [Writing E2E Tests](../../guides/frontend/writing-e2e-tests.md).
