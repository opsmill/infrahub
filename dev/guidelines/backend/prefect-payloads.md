# Prefect flow and task payloads

> Part of: `dev/guidelines/backend/` | Related: [Python Standards](python.md), [Async Tasks](../../knowledge/backend/async-tasks.md), [Creating Workflows Guide](../../guides/backend/creating-async-tasks.md)

Rules for what a `@flow` returns and takes as parameters, and what a `@task` receives. What Prefect
does with each of those values is explained in
[What crosses a flow or task boundary](../../knowledge/backend/async-tasks.md#what-crosses-a-flow-or-task-boundary).

## Return only what the caller reads back

Return nothing, or identifiers, and let the caller read the data back through the repository layer.
Prefect walks every flow return value. Set `persist_result=True` on a flow run through
`execute_workflow`, whose caller reads the result back from another process, and keep its return
value small. Otherwise leave the default, except on a flow that returns a large object tree.

When a flow must hand a large object tree to an in-process caller, return it inside `quote()` and
set `persist_result=False` on the decorator. `quote()` stops the walk. `persist_result=False` keeps
the tree out of the result store: a flow called inside another flow takes the persistence of that
flow when it leaves `persist_result` unset. `quote` derives from `tuple[T]`, which mypy types as a
plain tuple, so annotate the flow with a bare `quote` and restore the payload type in one typed
wrapper with a positive `isinstance` check that returns the value, never with `cast()`.

```python
async def _update_diffs(self, ...) -> tuple[EnrichedDiffs, set[NodeIdentifier]]:
    quoted = await self._update_diffs_flow(...)
    enriched_diffs, node_identifiers_to_drop = quoted.unquote()
    if not isinstance(enriched_diffs, EnrichedDiffs) or not isinstance(node_identifiers_to_drop, set):
        raise TypeError("expected (EnrichedDiffs, set) from the update-diff flow")
    return enriched_diffs, node_identifiers_to_drop

@flow(name="update-diff", validate_parameters=False, persist_result=False)
async def _update_diffs_flow(self, ...) -> quote:
    ...
    return quote((enriched_diffs, node_identifiers_to_drop))
```

## Wrap large task arguments in quote()

Wrap any task argument whose size scales with the data in the database, such as a GraphQL response,
a diff, or a long list of identifiers, in `quote()` at the call site. Prefect walks each argument
twice before the task body runs and strips the annotation before calling the function, so the task
body and its type annotations stay unchanged. Identifiers, names, and small models do not need it.

```python
artifact_content = await self.render_jinja2_template.with_options(timeout_seconds=timeout)(
    commit=commit, location=location, data=quote(response)
)
```

Keep `cache_policy=NONE` on every task; the default policy hashes every argument for a cache key
and persists the result. State the quoting expectation once, in the task's docstring, rather than
at each call site.

## Pass identifiers, not objects, to in-process subflows

Pass branch names, node identifiers, and hashes to a `@flow` called from another flow, and resolve
the objects inside it. Subflow parameters are JSON-encoded and stored with the run in the Prefect
database, and `quote()` does not prevent that. Never pass `SchemaBranch`, `InfrahubServices`,
`InfrahubClient`, or an enriched diff as a subflow parameter.

Set `validate_parameters=False` when the parameters are internal objects; it removes the walk and
the Pydantic re-validation of the arguments. When the subflow exists only to appear in the Prefect
UI, use a plain function instead.

## Require the ID of what the run changes

A run can wait in the queue while another run deletes a branch and a user creates a new one with the
same name. A flow that finds its data by name then changes the new branch.

- Pass the ID next to the name, as a required parameter, and compare it with the ID of the branch that
  the flow loads by name. Do not make it optional to keep the runs
  that were queued before an upgrade working: a deletion that fails can be requested again, one that
  skips the check can delete the wrong branch.
- When another run can change the same branch, take the lock first, check by ID that the branch still
  exists, and only then do work that finds data by name. A check made before the lock is out of date
  once the lock is held.

```python
# ❌ Bad - the ID can be missing, and the diffs found by name can belong to a new branch
async def delete_branch(branch: str, branch_id: str | None = None) -> None:
    obj = await Branch.get_by_name(db=db, name=branch)
    await diff_freezer.freeze_diffs_for_branch(branch_name=obj.name)
    async with lock_registry.get(name=obj.name, namespace="branch_delete", local=False):
        await data_deleter.delete(branch=obj, user_id=user_id)

# ✅ Good - a new branch with the old name is refused, also when it is created while the flow waits for the lock
async def delete_branch(branch: str, branch_id: str) -> None:
    obj = await Branch.get_by_name(db=db, name=branch)
    if str(obj.uuid) != branch_id:
        raise BranchNotFoundError(identifier=branch)
    async with lock_registry.get(name=obj.name, namespace="branch_delete", local=False):
        if await data_deleter.branch_exists(branch=obj):  # looks the branch up by ID
            await diff_freezer.freeze_diffs_for_branch(branch_name=obj.name)
        await data_deleter.delete(branch=obj, user_id=user_id)
```
