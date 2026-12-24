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

## Deleting the selected branch

When the URL names a branch that the branch list omits, `BranchesProvider` fetches the list again. If
the branch is still missing, it shows an error and redirects to the homepage. That is right when
somebody else deleted the branch, and wrong when the user is deleting it.

`useDeleteBranchMutation` and `useDeleteBranchesMutation` prevent this in two ways, which any other
code that deletes a branch has to repeat:

- **They leave the branch before the caches drop it.** Pass `leaveDeletedBranch`, from
  `useNavigateAfterBranchRemoval`, as an option of the hook. Calling it after the mutation resolves is
  too late, because the hook has reloaded the list by then.
- **They use `DELETE_BRANCHES_MUTATION_KEY` as their mutation key.** The server drops a branch from
  the list when its deletion starts, before it answers the request. While a mutation with this key is
  pending, the provider leaves a branch that disappears from the list without showing an error.
