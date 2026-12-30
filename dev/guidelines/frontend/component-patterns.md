# Component Patterns

> Part of: `dev/guidelines/frontend/`

## Reuse Before Reinvent

Before adding a component or applying the same UI change in multiple places, consult the inventories and search existing implementations:

1. `dev/knowledge/frontend/shared-components.md` — full primitive map
2. `dev/knowledge/frontend/design-system.md` — `@infrahub/ui` package
3. `rg -i "<name-or-behavior>" frontend/app/src/` — components and their callers across all application layers
4. `rg -i "<name>" frontend/app/src/shared/components/`
5. `rg -i "<name>" frontend/packages/ui/src/components/`

If an existing component serves the same responsibility, **compose or extend it** to add the missing behavior. Examples:

- Need a peer picker with a paste-UUID toggle? Wrap `PeerInput` and add the toggle.
- Need a card with a custom header slot? Extend `Card`/`CardHeader` in `@infrahub/ui`, not in feature code.
- Need a single-object lookup by UUID? Use `useGetObject` — never hand-roll a `gql` string.

If you genuinely need a new primitive:

- Justify it in the PR description ("evaluated `PeerInput`, `Combobox`, `RelationshipComboboxList` — none cover X because Y").
- Add an entry to `shared-components.md` so the next person finds it.
- Keep entity-specific components in the owning entity's `ui/`, even when several consumers reuse them. Use `shared/components/` for entity-agnostic components and `frontend/packages/ui/` for design-system primitives. Follow the [architecture dependency rules](../../knowledge/frontend/architecture.md).

Reuse stops at the component's contract. If your data cannot satisfy a shared component's prop type —
your query selects four of `Dropdown`'s twelve fields — do not reshape the shared component's props to
fit (switching its `Dropdown` prop to `Pick<Dropdown, …>`), and do not fabricate the missing fields to
squeeze through it. Build a small feature-local component over
your own row type and leave the shared one to the callers it is named for. (Adding an optional,
default-preserving prop is fine — weakening the type contract is not.)

### Anti-patterns

| Anti-pattern | Replacement |
|---|---|
| `<section className="rounded-md border bg-white p-4 shadow-lg">…</section>` | `Card` from `@infrahub/ui` |
| Hand-rolled `gql` + `graphqlClient.query(...)` for a single node | `useGetObject({ objectId, objectSchema: { kind: "CoreNode" } })` |
| Reinvented kind combobox + object combobox | Wrap `PeerInput` (`shared/components/inputs/peer.tsx`) |
| Custom dialog with focus trap | `Modal` from `@infrahub/ui` |
| `<button className="bg-custom-blue-700 …">` | `Button` from `@infrahub/ui` |

## Extract repeated UI behavior during implementation

When a requirement makes multiple components repeat the same UI responsibility, **extract that
responsibility into a reusable component in the same PR**. Do this as part of implementation and
self-review; do not wait for the user or reviewer to request it. Two call sites are enough when
their behavior must change together. This applies to styling changes as well as new functionality.

1. Search for the behavior being changed, including existing component usages, metadata wiring,
   interaction classes, and action controls. Check sibling render paths such as attributes,
   single relationships, and relationship list items.
2. Reuse or compose existing components first. Extract a cohesive responsibility, such as a
   metadata control with its reveal behavior. Moving only a class string into a constant leaves
   duplicated markup and interaction logic behind.
3. Represent supported differences with typed props or slots. Keep field-specific decisions at
   the caller; avoid a general-purpose component with unrelated modes or a growing set of boolean
   flags. Preserve hover boundaries, keyboard access, permissions, and layout at every call site.
4. Replace the equivalent copies within the feature being changed and document the reusable
   component in the [inventory](../../knowledge/frontend/shared-components.md). Validate meaningful
   differences between callers, especially nested interactions that a standalone test can miss.

Similar markup alone does not require an abstraction. Keep components separate when they own
different behavior or are expected to evolve independently; explain that distinction in the PR
if the change still repeats a substantial block. Do not generalize for hypothetical future uses
or expand a focused change into a repository-wide refactor.

Before finishing, check the diff for the same requirement implemented in several places. A
future change to that shared behavior should have one implementation to update. For example,
attribute and relationship rows of either cardinality share `FieldEditLock` for the lock icon and
`FieldMetadata` for the popover and its inline edit form. See
[Object field metadata](../../knowledge/frontend/shared-components.md#object-field-metadata).

## Early Return Style

Use early returns instead of nested ternaries for components with multiple states.

```tsx
// ❌ Bad: Nested ternaries
function MyComponent() {
  return (
    <Container>
      {isPending ? (
        <Loading />
      ) : error ? (
        <Error />
      ) : isSuccess ? (
        <Success />
      ) : (
        <Default />
      )}
    </Container>
  );
}

// ✅ Good: Early returns
function MyComponent() {
  if (isPending) {
    return <Container><Loading /></Container>;
  }

  if (error) {
    return <Container><Error /></Container>;
  }

  if (isSuccess) {
    return <Container><Success /></Container>;
  }

  return <Container><Default /></Container>;
}
```

### State Order

For mutation-based components, check states in this order:

1. `isPending` - loading state
2. `error` - error state
3. `isSuccess` - success state
4. Default - initial state

### A failed refetch keeps the data

Render a query's error state only when the query has no data. A failed refetch keeps `data` and sets
`error`, so blocks that each check one flag show the error next to the old rows, or next to the empty
state. Keep the rows, and show a notice with a retry while `isRefetchError` is true.

The exception is a verdict that the user acts on, such as whether a check passes. Check pending and
error before `data`, so that the last verdict does not stay on screen after a failed check. See
[A failed refetch keeps the previous data](../../knowledge/frontend/react.md#a-failed-refetch-keeps-the-previous-data).

```tsx
// ❌ Bad: after a failed refetch, the error and the old rows render together
{error && <Error />}
{data && <Rows rows={data} />}

// ✅ Good: the error replaces the content only when nothing was loaded
if (isPending) return <Loading />;
if (error && data === undefined) return <Error />;

return (
  <Col>
    <Rows rows={data} />
    {isRefetchError && (
      <RetryNotice
        message="The rows could not be refreshed."
        isRetrying={isRefetching}
        onRetry={() => refetch()}
      />
    )}
  </Col>
);
```

`PagedTableCard` also keeps the loaded rows after a failed refetch, but it shows no notice.

### Inactive states: dim, don't disable

A state that only *looks* inactive (nothing to act on, but the tooltip still explains it) keeps the
same focusable element as every other state, dimmed with an opacity class (`opacity-60`). Disabling
removes it from hover/focus, and swapping element types between states (`Button` in one, `LinkButton`
in another) remounts the subtree, changes the ARIA role mid-session, and breaks role-based selectors
in e2e tests. Reserve disabling for a control whose action must actually be blocked; when that control
still needs its tooltip, `Button`'s `isDisabledAndFocusable` keeps it hoverable and focusable.

## Layout Extraction

When multiple early returns share structure, extract a layout component.

```tsx
// ❌ Bad: Duplicated structure
function CheckConnectivity() {
  if (isPending) {
    return (
      <Col className="gap-4 p-2">
        <Heading>Loading...</Heading>
        <p>Please wait</p>
        <Row>{/* buttons */}</Row>
      </Col>
    );
  }

  if (error) {
    return (
      <Col className="gap-4 p-2">
        <Heading>Error</Heading>
        <p>{error.message}</p>
        <Row>{/* buttons */}</Row>
      </Col>
    );
  }
  // ...
}

// ✅ Good: Shared layout component
interface LayoutProps {
  title: string;
  description: string;
  actions: React.ReactNode;
}

function Layout({ title, description, actions }: LayoutProps) {
  return (
    <Col className="gap-4 p-2">
      <Heading>{title}</Heading>
      <p>{description}</p>
      <Row>{actions}</Row>
    </Col>
  );
}

function CheckConnectivity() {
  if (isPending) {
    return <Layout title="Loading..." description="Please wait" actions={/* ... */} />;
  }

  if (error) {
    return <Layout title="Error" description={error.message} actions={/* ... */} />;
  }
  // ...
}
```

### When to Extract

- Multiple returns share the same wrapper responsibility; do not wait for a third copy when they must change together
- Wrapper has styling or layout logic
- Structure is unlikely to diverge between states

## Aria Overlay Open State

Always pass the boolean to `isOpen`. Don't conditionally render the overlay — it needs to stay mounted to animate closed.

```tsx
// ❌ Bad: unmounts before exit animation
{showConfirm && (
  <Modal isOpen={true} onOpenChange={() => setShowConfirm(false)}>
    {/* ... */}
  </Modal>
)}

// ✅ Good: Modal stays mounted, animates open and close
<Modal isOpen={showConfirm} onOpenChange={() => setShowConfirm(false)}>
  {/* ... */}
</Modal>
```

Applies to all react-aria overlays in `src/shared/components/aria/` (`Sheet`, `Modal`, `Popover`, `Tooltip`).

## Mutations started from a menu item

Selecting a `MenuItem` closes the menu and unmounts the item before its request returns. A
`useMutation` inside the item loses its state with it: callbacks passed to `mutate` never run, and
`isPending` is `false` again when the menu reopens, so the user can send the same request twice.
Pass the callbacks as hook options, give the mutation a `mutationKey` that names what it runs (the
definition, the node and the branch), and read the pending state from the mutation cache:

```tsx
const mutationKey = checksMutationKeys.runForNode({ checkDefinitionId, nodeId, branchName });
const { mutate } = useRunCheckDefinitionMutation({ mutationKey, onSuccess, onError });
const isPending = useIsMutating({ mutationKey }) > 0;
```

## Keyboard focus and screen readers

- **Ignore the Enter that confirms an input method composition.** A keydown handler that acts on Enter
  outside a library's own key handling returns early when `event.nativeEvent.isComposing` is true or
  `event.keyCode` is 229.
- **Keep one button when its action changes with its state.** Render a single button and change its
  props, so that keyboard focus stays on it.
- **Announce the end of a list that loads more rows.** Render it as one `aria-live="polite"` region
  that stays mounted, so that screen readers announce the loading, the failure and the end of the list.
  Give a `Spinner` inside it `aria-hidden`: the `Spinner` is its own status region and would announce
  the loading a second time.

## Table columns and test IDs

- **Keep the width or grid track of a column in its column definition (`meta`).** A list indexed by
  column position no longer matches the columns when one is added, hidden or moved.
- **Give each new table cell a `data-testid` that ends with the row key,** so that E2E tests do not
  locate the cell by its position in the row.
- **Update the E2E tests in the same change** when you remove or rename a `data-testid` or a visible
  label, or change a layout. Search `tests/e2e/` for the old value.

## Comments

Comment the non-obvious *why* — rationale, gotchas, invariants. Never narrate the *what*: the code already shows it, and a comment restating it is noise that rots as the code changes.

```tsx
// ❌ Bad: narrating what the next line does
// compose the cards directly
<Col>{cards}</Col>

// ✅ Good: a why the reader can't see, or no comment at all
// ObjectDetails owns the useTitle call; composing cards here bypasses it, so set the title explicitly
useTitle(account.display_label);
<Col>{cards}</Col>
```

This is the single most common review nit on agent-written PRs. If you catch yourself writing `// <verb> the <noun>`, delete it.
