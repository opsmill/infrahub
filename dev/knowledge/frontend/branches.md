# Branches

Location: `frontend/app/src/entities/branches/`

How the frontend identifies the current and default branch, and the assumptions that break when a
deployment renames its default branch.

## The default branch name is not `main`

`main` is a default, not an invariant. A deployment sets the name once at initialization through
`INFRAHUB_INITIAL_DEFAULT_BRANCH`, and the backend resolves it from configuration everywhere. The
frontend cannot know the name ahead of the API response.

Identify the default branch by the `is_default` flag on the branch, never by comparing its name to
`main` or to a constant holding `main`:

```ts
// ✅ Works on any deployment
const defaultBranch = branches.find((branch) => branch.is_default);

// ❌ Silently wrong wherever the default branch was renamed
const defaultBranch = branches.find((branch) => branch.name === "main");
```

The same applies to "am I on the default branch" checks: read `currentBranch.is_default` rather than
comparing the name.

## The branch query string parameter

The current branch lives in the URL, and the default branch is represented by the *absence* of the
branch parameter — so its pages keep clean, shareable URLs. Writing the branch means writing that
parameter; there is no separate client-side store to keep in step.

`BranchesProvider` reads the selection through nuqs. A shallow branch switch can leave
React Router’s location unchanged while the selected branch changes. Links built with
`useAppHref` subscribe to the branch context, so a cached sidebar menu updates its links
on each switch. See [URL and path construction](../../guidelines/frontend/url-construction.md).

A request without branch context goes to the default branch, so do not look up the default branch only
to send it with a request. Pass the branch context when a request must run on the user's current branch,
which can differ from the default branch.

## A branch being deleted

A deletion runs as a background task. The server keeps listing the branch until that task sets its
status to `DELETING`, so the frontend leaves it out itself: `deletingBranchIdsState` holds the ids of
the branches the server accepted to delete, and `useGetBranches`, `useGetBranchesPaginated` and
`listedBranchesState` exclude them on read. Read the branch lists through these, not from the query
cache or `branchesState`, which both still hold the branches being deleted.
`useGetBranchesCount` asks the server, in one request, how many branches the filters match and how
many of those are being deleted, and subtracts the second number from the first.

The ids matter because a new branch can take the name of a deleted one. The exclusion is on read
because a cached page with one branch less than the page size passes for the last page.

## Source branches in tasks and events

Keep the source branch in links to branch-aware objects when the cached branch list
omits it. A colleague may have created that branch since the list loaded.
`SourceBranchesProvider` batches missing names into one list request. Names that
appear during a request wait for a fresh read. When another row names the same
source, existing rows keep their links and labels until that read finishes.
If a later read fails, all rows keep the named source even when the cache
still holds the previous response.
Both reads exclude ids being deleted. When a nonempty response also omits the
source, links inherit the working branch.
A branch that reappears in the provider’s full branch list takes precedence over
that confirmation.
