# Actions That Start a Background Task

> Part of: `dev/guidelines/frontend/` | Related:
> [Entities Structure](../../knowledge/frontend/entities-structure.md)

Load before you add or change an action whose mutation accepts `wait_until_completion`, such as
deleting, merging or rebasing a branch.

## Follow the task and report how it ends

Start the work in a background task, then ask the server for its result. A successful answer to the
mutation means only that the task started. An action that stops there never tells the user that the
work failed, and a request that waits for the work gives the user no answer until it ends.

```mermaid
sequenceDiagram
  participant F as Frontend
  participant B as Backend
  F->>B: Mutation with wait_until_completion: false
  alt The request is refused
    B-->>F: Error with the reason
    Note over F: Shows the reason, stays on the page
  else The request is accepted
    B-->>F: Task ID
    Note over F: Says that the work started
    loop Until the task ends
      F->>B: Has this task ended?
      B-->>F: Yes or no
    end
    F->>B: Did this task fail?
    B-->>F: Yes or no
    Note over F: Shows a message if it failed, reloads the data
  end
```

- **Show why a request is refused, and change the page only after the server accepts it.** The
  GraphQL client leaves some errors to the caller; see
  [the call conventions](../../knowledge/frontend/entities-structure.md#api-layer-graphqlclient-call-conventions).
- **Say "started", not "done".** `toastTaskStarted` shows the message with a link to the task.
- **Follow the task from the `onSuccess` of `useMutation`.** It runs after the user leaves the page. A
  callback passed to `mutate`, or an effect of the component, does not.
- **Handle the three answers of `waitForTaskEnd`.** `ended`: ask `hasTaskFailed`, and show nothing if
  the session ended before the answer. `unknown`: say that the result is not known. `interrupted`:
  show nothing, because the session ended.
- **Reload the data when the task ends.** At the start, the server still returns the old data.

```ts
// ✅ The user learns that the merge failed, on whichever page they are
const toastTaskStarted = useToastTaskStarted();
return useMutation({
  mutationFn: mergeBranch,
  onSuccess: ({ taskId }) => {
    toastTaskStarted("Branch merge started.", taskId ?? undefined);
    if (taskId) reportMergeResult(taskId); // not awaited: calls waitForTaskEnd, then hasTaskFailed
  },
  onError: (error) => {
    if (!isErrorNotToastedByClient(error)) return;
    toast(<Alert type={ALERT_TYPES.ERROR} message={error.message} />);
  },
});

// ❌ The last message the user views is a success, also when the merge fails
return useMutation({
  mutationFn: mergeBranch,
  onSuccess: () => toast(<Alert type={ALERT_TYPES.SUCCESS} message="Branch merged!" />),
});
```

An action that opens the page of its task needs no message at the end: that page shows the result.

`useDeleteBranchesMutation` in `entities/branches/ui/queries/delete-branches.mutation.ts` applies all
of these rules. The helpers are in `entities/tasks/`.
