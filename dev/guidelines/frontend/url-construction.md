# URL and Path Construction

> Part of: `dev/guidelines/frontend/`

Guidelines for constructing URLs and paths in the React TypeScript frontend.

## Use `getObjectDetailsUrl` for Object URLs

**Always use `getObjectDetailsUrl` for constructing URLs to object detail pages:**

```typescript
import { getObjectDetailsUrl } from "@/entities/nodes/object/ui/routing/object-urls";

// ✅ Good - handles all object types consistently
const url = getObjectDetailsUrl(objectKind, objectId);
const listUrl = getObjectDetailsUrl(objectKind, undefined, queryParams);

// ❌ Bad - hardcoded paths, doesn't handle IPAM/proposed changes/etc
const url = constructPath(`/objects/${kind}/${id}`);
const url = constructPath(`/proposed-changes/${id}`);
```

**Why?** `getObjectDetailsUrl` automatically handles special routing for:
- IPAM objects (IP prefixes, addresses, namespaces) → `/ipam/*`
- Proposed changes → `/proposed-changes/*`
- Resource manager objects → `/resource-manager/*`
- Generic objects → `/objects/*`

**When to use `constructPath`:** Only for non-object URLs that don't represent data objects:
- Settings pages: `/settings`, `/schema`
- Custom application routes: `/dashboard`, `/reports`
- Static pages: `/about`, `/help`

**Location:** `frontend/app/src/entities/nodes/object/ui/routing/object-urls.ts`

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

## Tab Navigation Uses Path Segments

Tabs on detail pages are nested child routes, not query string parameters. Build tab URLs as path segments:

```typescript
// ✅ Good - path-based tab navigation
const url = getObjectDetailsUrl(objectKind, objectId, undefined, "members");
// → /objects/CoreTag/abc123/members

// ❌ Bad - QSP-based (legacy pattern, no longer supported)
const url = constructPath(`/objects/${kind}/${id}`, [{ name: "tab", value: "members" }]);
```

`getObjectDetailsUrl(kind, id, overrideParams, tabSegment)` accepts an optional fourth argument that appends `/<tabSegment>` to the path.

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

## One URL helper per detail-page family

Each detail-page family owns a dedicated URL helper. Inline `/feature/${id}/${tab}` templates duplicated across the tab bar, summary widgets, and deep-link callsites are an antipattern — a single rename of the route segment must not require an N-file find-and-replace.

| Family | Helper | Location |
|---|---|---|
| Generic objects (incl. IPAM, resource manager) | `getObjectDetailsUrl(kind, id, overrideParams?, tabSegment?)` | `frontend/app/src/entities/nodes/object/ui/routing/object-urls.ts` |
| Branches | `getBranchDetailsUrl(branchName, tab?, overrideParams?)` | `frontend/app/src/entities/branches/ui/routing/branch-urls.ts` |
| Proposed changes | `getProposedChangeDetailsUrl(id, tab?, overrideParams?)` | `frontend/app/src/entities/proposed-changes/ui/routing/proposed-change-urls.ts` |

When you add a new detail-page family with tabs:

1. Add `getXxxDetailsUrl(id, tab?, overrideParams?)` in the entity's `ui/routing/<noun>-urls.ts`.
2. Use it from the tab bar AND from every external callsite (search bars, table cells, summary widgets, redirects).
3. Define a small string-literal union for the tab argument and require it on the helper signature:

```ts
// ✅ Typed tab union prevents typos and unknown tabs
export type BranchDetailsTab = "data" | "files" | "artifacts" | "schema";
export function getBranchDetailsUrl(branchName: string, tab?: BranchDetailsTab, …): string

// ❌ Plain string accepts anything and collides with dynamic segments like :relationshipName
export function getObjectDetailsUrl(…, tabSegment?: string): string
```

If the underlying helper takes a generic `string` for legacy reasons (e.g. `getObjectDetailsUrl`'s `tabSegment` argument), pass it through a typed wrapper for each detail-page family rather than letting raw strings flow through.

See [route-architecture.md](route-architecture.md) for the surrounding tab-bar / outlet-context pattern.
