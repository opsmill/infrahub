---
paths:
  - "frontend/app/src/**/*.ts"
  - "frontend/app/src/**/*.tsx"
---

# Frontend components, styling and forms

Applies to React code in `frontend/app/src/`. Biome, betterer and knip already gate formatting, import order, unused code and dead exports.

## React

- Do not add `useMemo`, `useCallback`, `memo()` or `React.memo`: React Compiler memoizes automatically.
- Do not use `forwardRef`; in React 19 `ref` is a regular prop.
- Do not copy props or query data into `useState` through a `useEffect`, or derive a value in an effect. Derive it during render, or use form `defaultValues`.
- An effect that runs a step which must succeed (a fetch, a redirect) needs the `dataUpdatedAt` of the query it reads as a dependency, so each new response runs the step again; otherwise a step that failed once never runs again. `dataUpdatedAt` does not change when that query itself fails, so give the query a retry action or a `refetchInterval`.
- Import React as `import React from "react"` and call `React.useState`, not named imports.
- Do not read IDs, counts or state from a `keepPreviousData` query while `isPlaceholderData` is true: the data still belongs to the previous key. The total count is the exception when `keepPreviousDataWithin` limits the kept data to other pages of the same list.

## Reuse before building

- Do not build a picker, combobox, kind selector, card, modal, button or input that duplicates `@infrahub/ui` or `shared/components/`; wrap or extend one that fits 80% or more.
  - A styled bordered `<section>` is a `Card`, a focus-trapped dialog is a `Modal`, a styled `<button>` is a `Button`.
  - A kind and object combobox wraps `PeerInput` or `PeerField`; a kind select is `NodeKindSelect`, `NodeKindField` or `KindMultiSelect`.
- Copy to the clipboard with `useCopyToClipboard`, not `navigator.clipboard` and a hand-made "Copied!" state.
- Build a card with a server-paged table with `PagedTableCard`, which renders the pagination and the loading, denied, failed and empty states. Elsewhere, render the denied, failed and empty states with `UnauthorizedScreen`, `LoadFailedScreen` and `NoDataFound` from `shared/components/errors/`, not with local components.
- Use a `.field.tsx` component only inside a `<Form>`; outside one, use the primitive in `shared/components/inputs/`.

## Page and component structure

- Give each piece of state one owner. Pages own URL sync (`useFilters`, `nuqs`); forms own their fields (`useForm`), call `onSubmit`, and never write the URL. Do not mirror URL state into Jotai or form values into `useState`.
- Keep state that a URL should share (filters, selection, mode) in the URL, not in `useState`.
- Move pure helpers (formatters, mappers, aggregations, colour or icon resolvers) out of `.tsx` files into `utils.ts` or `domain/rules`, with a Vitest test.
- Soft size budgets: pages about 250 lines, forms 300, pickers 200, primitives 150. Split a file over budget that mixes concerns.
- Render several states with early returns in the order `isPending`, `error`, `isSuccess`, default, not with nested ternaries. Render a query's error state only when it has no `data`: a failed refetch keeps the data and sets `error`, so keep the rows and show a notice with a retry while `isRefetchError` is true. The exception is a verdict the user acts on, such as whether a check passes: there, pending and error come before the kept `data`.
- Pass the open state of a react-aria overlay to `isOpen`; do not mount it conditionally (`{open && <Modal isOpen>}`), which skips the exit animation.
- A keydown handler that acts on Enter outside a library's own key handling returns early on `event.nativeEvent.isComposing` or `keyCode` 229, as `cmdk` does: that Enter confirms an input method composition.
- When an action's button changes with its state (Retry on a failed item, Run again once it passed), render one button and change its props, so keyboard focus stays on it when the state changes.
- A tab badge does not use `count ?? 0`, which hides errors, and loads like its sibling tabs.
- Render the end of a list that loads more rows as one `aria-live="polite"` region that stays mounted, so screen readers announce the loading, the failure and the end of the list. Give a `Spinner` inside it `aria-hidden`: the `Spinner` is its own status region and would announce "Loading..." a second time.
- Keep a table column's width or grid track in its column definition (`meta`), not in a list indexed by column position: the list goes out of step when a column is added, hidden or moved.
- Give each new table cell a `data-testid` that ends with the row key (`branch-actions-cell-${branch.name}`), so E2E tests do not locate it by its position in the row.
- When a change removes or renames a `data-testid`, a visible label or a layout, search `tests/e2e/` for it and update the tests that read it in the same change.

## Styling

- Use `Row` and `Col` from `@/shared/components/container`, not `<div className="flex ...">`.
- Do not use inline `style={{}}`, CSS modules or arbitrary colours (`bg-[#1e40af]`).
- Build conditional classes with `classNames()`, and with CVA for two or more variants, not with concatenation or template literals.
- In a row or list item, give the fixed parts (icons, badges, labels) `shrink-0`, and cut long user text with `min-w-0 truncate` and a `title` that holds the full text.
- Use a semantic theme token (`bg-surface`, `text-foreground-muted`) where one exists, not a raw palette class. Do not put readable text in the faintest tier, which fails WCAG AA, or theme tokens on a surface with a fixed colour scheme.

## Forms

- Form fields use the `{ source, value }` shape: empty defaults are `DEFAULT_FORM_FIELD_VALUE`, and every new value comes from `formFieldValueFactory` (`fromUser`, `fromPool`, `fromDefault` or `empty`).
- Style focus rings with `focus-visible` or `focusVisibleStyle`, not `focus:`. Do not use `autoFocus` in long forms.

## Not violations

- A missing `useMemo`, `useCallback` or `memo`, or an inline function or object passed as a prop.
- `export function Component()` in route shims, and default exports in `.field.tsx` files.
- A mount gate on `isAuthenticated` instead of `enabled: isAuthenticated`.
- Flex classes on a semantic element (`header`, `nav`, `ul`, `li`) or in a component's
  `className` prop: `Row` and `Col` render a `div`.
- Queries that do not retry on failure.
- An effect that writes a default selection to the URL once, so a list that reorders keeps the item the user views.

Full reference: `dev/guidelines/frontend/component-patterns.md`, `page-architecture.md`, `styling.md`, `object-forms.md`; `dev/knowledge/frontend/react.md`, `shared-components.md`.
