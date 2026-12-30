# React

React 19 with React Compiler enabled.

## React Compiler

The compiler automatically memoizes components and values.

**Do NOT use:**

- `memo()`
- `useMemo()`
- `useCallback()`

Write simple code; the compiler optimizes it.

A consequence worth knowing before writing a test: **an assertion that a value keeps its identity
across renders cannot verify a `useMemo`.** The compiler re-adds the memoization, so the test passes
whether or not the hook is there. Mutation-test a stability assertion by removing the thing it claims
to protect; if it still passes, it does not test that thing. Keep identity assertions that cover
behavior other code owns, such as a function that reuses unchanged data across refetches.

**`useDeferredValue` needs the slow part in its own component.** The compiler can group JSX that
reads the urgent value and JSX that reads the deferred value into one cached block, which then
rebuilds on every update. Render the slow part from a child component that receives only the deferred
value; the compiler caches that child's element, so React skips it on the urgent render.

## React 19: No forwardRef

`ref` is a regular prop in React 19.

```tsx
interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  ref?: React.Ref<HTMLInputElement>;
}

function Input({ ref, ...props }: InputProps) {
  return <input ref={ref} {...props} />;
}
```

## Rules of React

Required for compiler to work:

1. **Components must be pure** - Same inputs = same output, no mutations during render
2. **Hooks at top level only** - No hooks in conditions, loops, or nested functions
3. **Hooks from React functions only** - Components or custom hooks

## Patterns

**Derive state during render** (not with effects):

```tsx
// Do this
const filtered = items.filter(item => item.active);

// Not this
const [filtered, setFiltered] = useState([]);
useEffect(() => setFiltered(items.filter(i => i.active)), [items]);
```

## URL is the source of truth for shareable state

Anything a user might bookmark, share, or refresh-and-resume (filters, current selection, mode toggle) lives in the URL — not in `useState`. Use `nuqs` for typed URL params, or `useFilters` for the standard filter pattern.

The page component reads URL params and passes them down. Children should not read `searchParams` for state the page already owns. See `dev/guidelines/frontend/page-architecture.md` for the full state-ownership rules.

## A failed refetch keeps the previous data

TanStack Query retains the last successful `data` when a background refetch fails, so `data` and
`error` are set at once. What the component shows decides which of the two it renders.

**Loaded content** (a list, a menu, a popover, a page) stays on screen. Return the error screen only
when nothing was loaded:

```tsx
// ❌ One failed refetch replaces the owners that the user is reading
if (error) return <ErrorScreen message={error.message} />;

// ✅
if (error && data === undefined) return <ErrorScreen message={error.message} />;
```

**A verdict that the user acts on** (whether a check passes) must not outlive a failed check. Resolve
a single state value in which pending and error outrank the retained data, and drive every rendered
detail from it:

```ts
const state = isPending ? "pending" : error || (data === undefined) ? "check-failed" : data;
```

## A failed next page is not a failed list

An infinite query keeps its loaded pages when `fetchNextPage` fails. Read `isFetchNextPageError` for
that case, not `error`, which a failed background refetch also sets.

- After a failed `fetchNextPage`, render the loaded rows and return the empty or error state only when
  no row is loaded. A failed refetch follows the section above.
- Stop the scroll trigger while `isFetchNextPageError` is set, or it requests the failed page again
  on every scroll.

## Queries do not retry by default

The query client sets `retry: false` app-wide (`shared/api/rest/client.ts`), so do not repeat it in the options of a query. A failed query stays failed until something re-triggers it, unless the query sets its own `retry`, as the repository commits query does (see [repository-commits.md](repository-commits.md)). A 429 load-shed is replayed in the transport below the cache (see `dev/knowledge/frontend/request-priority.md`).

Do not add a general retry, back-off or polling helper. Set `retry` on a single query only when its error
says that the server is still preparing the answer, and give it a maximum number of retries. Poll with a
conditional `refetchInterval`.

## Placeholder data belongs to the previous key

Do not read IDs, counts or state from a `keepPreviousData` query while `isPlaceholderData` is true: the
data still belongs to the previous key. The total count is the exception when `keepPreviousDataWithin`
limits the kept data to other pages of the same list.

## An effect-driven retry needs a dependency that changes with each response

An effect that launches a must-eventually-succeed step re-runs only when a dependency changes; if every dependency is stable after a failure (same name, same boolean, a stable `refetch`), the step never retries and the screen wedges until reload. Give such an effect a fetch-identity dependency — TanStack Query's `dataUpdatedAt` — so each fresh response re-arms it. `dataUpdatedAt` does not change when the query itself fails, so give that query a retry action or a `refetchInterval`.
