# URL and path construction

## Build internal links in the component

Call the entity’s URL hook once at the top of the component. Use its methods for links,
menu items, redirects and calls to React Router’s `navigate`. A table or notification
outside the providers can receive the finished URL as a prop. Pass each finished URL
directly to its consumer. Resolving it again can restore a branch or time that the
destination explicitly cleared.

Biome flags root-relative path literals in `to`, `href`, `redirectTo`, `navigate()` and
`redirect()`. Use an entity hook or `useAppHref` for dynamic paths too. Login carries the
return location in router state, and `AppRedirect` resolves its own destination.

```tsx
const objectUrls = useObjectUrls();
const branchUrls = useBranchUrls();
const proposedChangeUrls = useProposedChangeUrls();

const members = objectUrls.details(kind, id, { tab: "members" });
const branchData = branchUrls.details(branchName, "data");
const overview = proposedChangeUrls.details(proposedChangeId);
```

Use `useObjectUrls` for a kind and an optional ID. It routes IPAM objects, pools and
proposed changes to their own pages. Omit the ID for a list. A branch name in the path
identifies the branch being viewed. The `branch` query parameter selects the working branch.

For a new family, put `useXxxUrls` in the entity’s `ui/routing/<noun>-urls.ts`. Build
destinations with `useAppHref` from `@/shared/routing/use-app-href`.
Use a string literal union for fixed tabs. Schema-driven relationship names can vary
at runtime. Tabs are child routes, so put the segment in the path.

## Choose what follows the user

For a standalone application route, call `useAppHref` directly.

```tsx
const href = useAppHref();

const home = href("/");
const liveTasks = href("/tasks", { at: null });
const onDefault = href("/schema", { branch: null });
const onBranch = href("/schema", { branch: branchName, query: { kind } });
```

- Omit `branch` and `at` to inherit the current branch and time. The default branch
  and live view need no query parameters. Pass `null` to clear either value.
- A value in the destination URL takes precedence over inherited state. An explicit
  option takes precedence over both. Pass other parameters as unencoded strings in
  `query`. Set `branch` and `at` only through their top-level options. Filters and
  pagination only follow the user when requested.
- For event and task references, call `useSourceObjectUrls(sourceBranch)` and
  use its `details` method. Branch-aware objects follow the source unless a
  second list confirms its removal. Branch-agnostic objects stay on the working
  branch. An explicit `branch` always wins.
- IPAM routes use `useIpamHref` to carry the namespace and kind. Pool hooks own
  the parameters for their views.
- Use `taskUrls.details(id)` for a standalone task. Pass the Tasks tab pathname as
  the second argument to keep a task or retried run inside its parent page.
- Build a link to a specific task when the action starts. Branch deletion builds
  it after navigation so the link omits a deleted working branch. For the shared Tasks
  tab of a proposed change, render the link inside the notification so it follows
  later selections.
- If a redirect follows the current selection, render `Navigate` on success
  while the form is mounted and `useNavigation().state` is idle.
- For a conversion or deletion that applies to the original page, call
  `const prepareRedirect = usePrepareRedirect()` in the component. Capture
  `const redirect = prepareRedirect()` at submission and call `redirect(url)` on
  success. It skips the redirect if the URL changed or a route is loading.
  For `ModalDeleteObject`, pass the destination as `redirectTo`.
- Call `onBranchesDeleted` from `useNavigateAfterBranchRemoval` after the server
  accepts a deletion or a merge configured to delete its source branch. Pass only
  accepted names. The hook checks the final location if another navigation interrupts
  the redirect.
- Use `useLoginReturnPath` for the login return target. It combines React Router’s
  pathname and fragment with the current search parameters from nuqs and any
  selection made during a pending navigation.
- Read the historical date with `useTimeFrameDate()` in queries. The selector
  and `TimeFrameProvider` use `useTimeFrameQuery()` to parse the same URL value.
  Links inherit the original timestamp so they keep submillisecond precision.

React Router resolves relative paths and handles history. The branch and time selectors
use `useSelectionQuery` to update the destination if a route is already loading.
Otherwise nuqs changes the selection with a shallow update, without a router navigation.
Reading `window.location` during render can leave cached links stale. Use the hooks above
to subscribe to changes. The pure `buildHref` in `shared/routing` only merges supplied
values with a destination and preserves its fragment.

Test links after switching away from a branch and back with cached data. Check both the
rendered `href` and the result of clicking it. While a tab loads, switch branches and
click another link. It should carry the new branch without copying the tab’s filters.
Check the task filter after switching while a route loads. Switch before and after
opening Login and check the return path and the next link while Login loads.
During Back, change both the branch and time and check that Forward still works.
After a replacement redirect, Back should skip the replaced page.
See [route architecture](route-architecture.md) for tab bars and redirects.

## Build Links to the Server from `INFRAHUB_API_SERVER_URL`

Write a link to an address the server answers (`/api/...`, `/docs/...`) as an absolute URL. The
client-side router receives every path-only link that has no `target`, and it has no route for
these addresses, so the click requests nothing from the server.

```tsx
// ✅ Good - an absolute URL is loaded as a full page
<LinkButton href={`${INFRAHUB_API_SERVER_URL}${provider.authorize_path}`}>

// ❌ Bad - the client-side router receives the path and finds no route
<LinkButton href={provider.authorize_path}>
```

A link that opens in a new tab (`target="_blank"`) is loaded by the browser in both forms.

## Match a location with `matchPath`

To test whether the current location is a route or a page under it, use `matchPath` (or `useMatch`
in a component) from React Router. Do not compare path strings by hand: a `startsWith` check also
matches a sibling path that shares the prefix.

```ts
// ❌ "/objects/Ntp" also matches "/objects/NtpServer"
pathname.startsWith(itemPath);

// ✅ Matches "/objects/Ntp" and "/objects/Ntp/123", not "/objects/NtpServer"
matchPath({ path: itemPath, end: false }, pathname) !== null;
```

Pass a path with no query string or fragment, and exclude an empty path and `/` before the call:
with `end: false` they match every page. `matchPath` ignores letter case unless the pattern sets
`caseSensitive: true`.
