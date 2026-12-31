# File Naming Conventions

> Part of: `dev/guidelines/frontend/`

## File Suffixes

| Suffix | Purpose | Location | Example |
|--------|---------|----------|---------|
| `.tsx` | React component | ui/ or shared/components/ | `user-profile.tsx` |
| `.ts` | TypeScript module | any | `format-date.ts` |
| `.field.tsx` | Form field component | shared/components/form/fields/ | `input.field.tsx` |
| `.atom.ts` | Jotai atom | shared/stores/ or ui/stores/ | `page-title.atom.ts` |
| `.mappers.ts` | Wire → domain mappers (optional) | api/ | `branch.mappers.ts` |
| `.query.ts` | queryOptions + useQuery hook | ui/queries/ | `get-branches.query.ts` |
| `.mutation.ts` | useMutation hook | ui/queries/ | `create-branch.mutation.ts` |
| `.query-keys.ts` | Query key factory | ui/queries/ | `branch.query-keys.ts` |
| `.test.ts(x)` | Test (colocated) | any | `button.test.tsx` |
| `.generated.ts` | Auto-generated | generated/ | `types.generated.ts` |

## Directory Patterns

| Directory | Pattern | Example |
|-----------|---------|---------|
| `shared/components/` | `kebab-case.tsx` | `button.tsx` |
| `shared/components/form/fields/` | `kebab-case.field.tsx` | `input.field.tsx` |
| `shared/hooks/` | `useCamelCase.ts` | `useDebounce.ts` |
| `shared/stores/` | `kebab-case.atom.ts` | `page-title.atom.ts` |
| `entities/{name}/api/` | `verb-noun-from-api.ts` | `get-branches-from-api.ts` |
| `entities/{name}/api/` | `verb-noun-query.ts` (shared query builder only — inline single-consumer builders) | `get-nodes-query.ts` |
| `entities/{name}/api/` | `{noun}.mappers.ts` (optional) | `branch.mappers.ts` |
| `entities/{name}/domain/model/` | `{noun}.ts` | `branch.ts` |
| `entities/{name}/domain/rules/` | `kebab-case.ts` (pure functions) | `branch-filters.ts` |
| `entities/{name}/domain/use-cases/` | `verb-noun.ts` | `get-branches.ts` |
| `entities/{name}/ui/queries/` | `verb-noun.query.ts` | `get-branches.query.ts` |
| `entities/{name}/ui/queries/` | `verb-noun.mutation.ts` | `create-branch.mutation.ts` |
| `entities/{name}/ui/queries/` | `{noun}.query-keys.ts` (singular file, plural export — `branchesQueryKeys`) | `branch.query-keys.ts` |
| `entities/{name}/ui/hooks/` | `use-kebab-case.ts` | `use-branch-exists.ts` |
| `entities/{name}/ui/stores/` | `kebab-case.atom.ts` | `listed-branches.atom.ts` |
| `entities/{name}/ui/routing/` | `{noun}-urls.ts`, `use-{noun}-outlet.ts` | `branch-urls.ts` |
| `entities/{name}/ui/` | `kebab-case.tsx` | `branches-table.tsx` |
| `pages/` | `kebab-case.tsx` | `login.tsx` |

## Rules

- All files: `kebab-case`
- Tests: colocate with source, never in `__tests__/`
- Types: `{noun}.ts` in the entity's `domain/model/` (no `.types` suffix), or inline in component
- Avoid `index.ts` barrel exports; prefer direct imports

## Domain Function Types

Every `entities/*/domain/use-cases/{verb-noun}.ts` exports a matched pair of types so callers stay decoupled from the GraphQL shape:

- `{Verb}{Noun}Params` — the input the domain function accepts. Aliases the `*FromApiParams` type 1:1 unless the domain wraps additional fields.
- `{Verb}{Noun}Result` — the value the domain function returns. Either an explicit shape or `Awaited<ReturnType<typeof verbNoun>>`.

```ts
// ✅ Good
export type GetDiffSummaryParams = GetDiffTreeSummaryFromApiParams;
export type GetDiffSummaryResult = {
  num_added: number;
  num_updated: number;
  num_removed: number;
  num_conflicts: number;
};

// ❌ Bad — `*Response` ties the type to the wire shape
export type GetDiffSummaryResponse = { /* ... */ };
```

Do not use `*Response`, `*Output`, `*Outcome`, or `*Data` suffixes — `*Result` is the only sanctioned name.

## Hook Names

Hooks that fetch or mutate through the API carry a CRUD verb, so a reader sees the operation at the call site and `grep` finds it by verb:

```ts
// ✅ Good
useGetEffectivePreferences();
useUpsertUserPreferences();

// ❌ Bad — no verb; reads like a value, not a call
useEffectivePreferences();
```

Match the verb to the operation (`useGet…`, `useCreate…`, `useUpdate…`, `useUpsert…`, `useDelete…`) and keep it consistent with the underlying `domain/use-cases/{verb-noun}.ts` function.

## Query Keys

Build query keys from a single object, not positional spreads. Object-shaped keys are easier to read in devtools, easier to invalidate by partial match, and easier to diff.

```ts
// ✅ Good
export const pathTraversalKeys = {
  all: [...objectQueryKeys.all, "path-traversal"] as const,
  traverse: (params: {
    branchName: string;
    atDate?: Date | null;
    sourceId: string;
    destinationId: string;
    maxDepth: number;
  }) => [...pathTraversalKeys.all, "traverse", params] as const,
};

// ❌ Bad: positional spread
traverse: (sourceId, destinationId, maxDepth) =>
  [...pathTraversalKeys.all, "traverse", sourceId, destinationId, maxDepth] as const,
```

Order a key from general to specific, so that a mutation can refresh one part of the cache with a prefix from the key factory:

1. The entity, and the branch and the date when the entity depends on them
2. The operation, such as `"list"`, `"count"` or `"detail"`, so that two queries of one entity never share a key
3. One object with every other value, by name

Use `null` for a missing date, never `undefined`: a prefix with `null` does not match a key with `undefined`, so the mutation would skip that query.

A stale time does not belong in a key: it says how long the data is reused, not which data it is.

When you change an existing key, keep its prefix, because mutations and refresh buttons match on it. Search for the key factory and for the texts in the key before you change either.

Read the params of a previous query from that object by name, not by its position in the key.

The params hold each of `branchName` and `atDate` that the request sends, as `traverse` does above; without them the cache serves the rows of the previous branch or date. Test the key, not only the first request: render the hook, change the branch, and assert a new request on the new branch (for a GraphQL query, the `context` argument of `graphqlClient.query` holds the branch and the date); then do the same for the date. A test that changes both at once passes when one of them is missing from the key.

Put every value the `queryFn` uses in the key. `lint/nursery/useTanstackQueryExhaustiveDependencies` reports a missing one. Pass the whole `params` to both the key helper and the request, or, when the key lists the values one by one, destructure the params and pass the same names to both:

```ts
// ✅ Good
export function getBranchActionStateQueryOptions({
  branchName,
  workflow,
  state,
}: GetBranchActionStateParams) {
  return queryOptions({
    queryKey: branchesQueryKeys.actionState({ branchName, workflow, state }),
    queryFn: () => getBranchActionState({ branchName, workflow, state }),
  });
}

// ❌ Bad: a param added later reaches the request but not the key
queryKey: branchesQueryKeys.actionState({ branchName: params.branchName, workflow: params.workflow, state: params.state }),
queryFn: () => getBranchActionState(params),
```

When a value stays out of the key on purpose, put a `biome-ignore` with the reason above `queryKey`. The rule does not check what a key helper does with its arguments, nor whether a mutation refreshes the key.

### Keys of queries that read nodes

Start the key of a query that reads node data with `objectQueryKeys` (`entities/nodes/object/ui/queries/object.query-keys.ts`) when a user can change that data while the page shows it. The mutations that create, update or delete a node invalidate that root, which loads every query under it that is on screen again.

```ts
// ✅ Good: a node mutation refreshes the query
queryKey: [...objectQueryKeys.allWithContext({ branchName, atDate }), "nextIpAddressAvailable", { parentPrefixId }],

// ❌ Bad: the query displays the old value until it turns stale
queryKey: ["nextIpAddressAvailable", { branchName, atDate, parentPrefixId }],
```

**The key must contain everything the request depends on**, because every page that builds the same key gets the same data. The lint rule cannot check a value that passes through a key helper, so check these yourself:

- The fields that the request selects. Two tables of the same kind can show different columns, which is why the `list` helpers of the objects, the relationships and the proposed changes require a `request`. Build it with `getObjectListFields` and `getNames`.
- What the request reads from the schema on its own: put the `hash` of each schema it looks up in the key. Do not put a whole schema or a function in a key: a schema is large, and a function is lost when the key is hashed.
- Values from a React context, such as the object that a create form was opened from.
- The name of the GraphQL query, when two queries read the same kind.

```ts
// ✅ Good: the form of another device has another key
queryKey: [..., "default-parent", { parentRelationship: params.parentRelationship, parentId: params.parentData?.id }],

// ❌ Bad: the form of device B starts with device A
queryKey: [..., "default-parent", { peer: params.parentRelationship?.peer }],
```

To test a key, build the options of two different requests and compare `hashKey(options.queryKey)`: different requests need different hashes, and equal requests share one.

Keep the key outside the root when the page already refreshes the query itself, or when many copies of the query are on screen, such as the comment thread of each node in a diff: every node change would load all of them again.

## Stale Times

`shared/api/query-stale-time.ts` holds the two shared stale times. Do not write a number in a query.

- `DEFAULT_QUERY_STALE_TIME_MS` (2 seconds) applies to every query that sets no `staleTime`.
- `displayQueryStaleTime` (30 seconds) is for data that pages only display. Within that time, a page that is opened again sends no request. It shortens itself to 2 seconds for data that a background task can still change: data loaded within 30 seconds after a change by the user, and a result that is `null` because the server does not have it yet.

A query can use the 30 seconds when all of these are true:

- Its key contains everything the request depends on.
- No form starts from its data, and no form offers its data as choices.
- It decides no action. A response that contains `permissions` decides one.
- Its data does not change by itself, as a task, an event, a check or the sync status of a repository does.

When every reader only displays the data, set the stale time in the query options. When a form also reads the query, keep the default there and pass the stale time at each component that displays the data:

```ts
// ✅ Good: the table opts in, and a dropdown that uses the same hook stays recent
useObjects({ schema, filters }, { staleTime: displayQueryStaleTime });
```

A list that can display nodes of any kind takes its stale time from `getObjectListStaleTime(schema)`. It keeps 2 seconds for the kinds whose status a task writes: repositories, artifacts and generator instances.

`shared/api/query-stale-time.test.ts` lists the queries that must stay recent, with the reason. Add a query to it when it starts to feed a form or to decide an action.

The 30 seconds limit how late a page shows a change that this browser does not know about: one made by another user, through the API or by a background task. The `queryClient` in `shared/api/rest/client.ts` handles the changes it does know about:

- After each mutation, it marks every query that uses a shared stale time as stale, and refetches none. A page that the user opens after the change therefore loads its data again. A response that was requested before the change and arrives after it is marked as stale too.
- When the user returns to the tab, the queries on screen use the 2-second limit, and the queries off screen are marked as stale, because the user can have changed data elsewhere, such as in a terminal or in another tab.
- When a branch gets another schema, it marks the queries as stale, because the menu and the permissions depend on the schema.

A query with a stale time of its own keeps it in all three cases. A write that does not go through `useMutation`, such as the GraphQL sandbox, must mark the queries stale itself.

**A form that saves a complete list must load that list when it opens**, and wait for it. A form that starts from cached data removes what another user added in the meantime. The 2-second limit is not enough, because TanStack Query displays the cached data while it loads the new data. Pass `refetchOnMount: "always"` and render the form once `isFetchedAfterMount` is true.

A background task writes its result after the mutation has answered: a diff, a computed attribute, a profile value or the nodes that a generator creates. For that reason, `displayQueryStaleTime` uses 2 seconds for data loaded within 30 seconds after a change. A task that takes longer can still leave an earlier result in the cache for up to 30 seconds. When that misleads the user, refresh the queries at the end of the task with `refreshQueriesAfterTask`, as a merge and a rebase do.

### Testing what a page shows after a change

The query client that `render` creates in a test is new for each page and marks nothing as stale, so it hides most problems with cached data. To test what a user sees when a page is opened again, use `openPage` from `tests/components/application-query-client.tsx`. It renders on the query client of the application. `passTime` moves the clock, and `createPendingResponse` lets a response arrive after the change.

## Mutation Invalidation

**Invalidation lives in the mutation hook, not at the callsite.** Co-locating `onSuccess`/`onSettled` with the `useMutation` makes the cache contract auditable — every callsite gets it for free, and you can grep for missing invalidations in CI.

```ts
// ✅ Good — invalidation in the hook
export function useMergeBranch() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: mergeBranch,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: branchesQueryKeys.all });
      queryClient.invalidateQueries({ queryKey: tasksQueryKeys.all });
    },
  });
}
```

Use callsite-level invalidation **only** when the queryKey depends on context the hook does not have (e.g., the conflict resolution mutation needs the proposed-change id from the page it is rendered on). When you make that choice, leave a top-of-file comment containing the literal phrase `invalidation-at-callsite` so the audit script below stays green:

```ts
// invalidation-at-callsite: callers pass an explicit `onSuccess` because
// the queryKey depends on the proposed change being viewed.
```

For mutations that genuinely don't change any cached server state (e.g., a connectivity probe), use the same comment and explain why.

### Audit

Every `.mutation.ts` file must contain either `onSuccess`, `onSettled`, or the marker comment:

```bash
for f in $(find frontend/app/src/entities -name '*.mutation.ts'); do
  grep -q 'onSuccess\|onSettled\|invalidation-at-callsite' "$f" || echo "MISSING: $f"
done
```

The output must be empty.

## API files: `*-from-api.ts` / `*-query.ts` / `*.mappers.ts`

The dot suffixes `.query.ts` / `.mutation.ts` / `.query-keys.ts` are **reserved for TanStack Query
files in `ui/queries/`** — never use them in `api/`.

Every file under `entities/*/api/` ends in one of:

- `*-from-api.ts` — calls `graphqlClient.query`/`graphqlClient.mutate` (or REST equivalent).
  Query/mutation string builders (e.g., `jsonToGraphQLQuery`) with a single consumer — the common
  case — are inlined here, not split into their own file.
- `*-query.ts` (hyphenated) — a pure query-string builder shared by **several** `*-from-api.ts`
  files. Don't create one for a single consumer (none exist today).
- `*.mappers.ts` — generated wire shape → domain type mappers (optional, see `dev/knowledge/frontend/entities-structure.md`).

Known exception: `authentication/api/token-storage.ts` (localStorage token I/O — storage keys live
with their consumer, see `dev/knowledge/frontend/auth-methods.md`).

The check is enforced by:

```bash
find frontend/app/src/entities -type f -path '*/api/*.ts' \
  ! -name '*-from-api.ts' ! -name '*-query.ts' ! -name '*.mappers.ts' \
  ! -path '*/authentication/api/token-storage.ts'
```

The output must be empty.
