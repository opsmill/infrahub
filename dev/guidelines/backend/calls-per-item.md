# Calls Made Once per Item

> Part of: `dev/guidelines/backend/` | Related: [Python Standards](python.md), [Query Pattern](../../knowledge/backend/query-pattern.md)

When code gets moved into a function that runs once per item, check every call inside it. If a call
returns the same result for every item, make it once before and pass the result in. If a call sends a
request to the API or the database, the items may now run at the same time, so limit how many of
those requests run at once, or make the calls in a loop before the items start and catch each item's
failure inside it, so that one failed call does not stop the other items. For database queries, the
order in the next section decides between the two.

```python
# ❌ Bad - every target looks up the same repository, and all targets send their API request at once
async def check_target(member: InfrahubNode) -> ValidatorConclusion:
    repository = branch_diff.get_repository(repository_id=repository_id)
    variables = await member.extract(params=params)
    return await run_check(repository=repository, member=member, variables=variables)

await asyncio.gather(*(check_target(member=member) for member in members))

# ✅ Good - one repository lookup, the API requests one at a time, then the checks together
repository = branch_diff.get_repository(repository_id=repository_id)
prepared = []
for member in members:
    try:
        variables = await member.extract(params=params)
    except SdkError as exc:
        await record_failure(member=member, error=exc)
        continue
    prepared.append((member, variables))
await asyncio.gather(
    *(run_check(repository=repository, member=member, variables=variables) for member, variables in prepared)
)
```

`client.create_batch()` sends SDK requests in parallel, at most the client's `max_concurrent_execution`
at a time.

Save each item once, with its final state. Every save through the API, a GraphQL mutation such as the
one an SDK `save()` sends, is an event that goes to the message bus and to Prefect, which stores it and
checks it against every automation ([Events](../../knowledge/backend/events.md#events-a-mutation-sends)),
and each webhook that matches it delivers it in a flow
run of its own ([Webhooks](../../knowledge/backend/webhooks.md)). A second save per item, such as an
in-progress status, doubles all of that: add one only when users need what it shows, and announce it in
a `changed` changelog fragment, because webhook consumers receive the extra events.

## Several queries of the same shape: one query, then parallel, a loop last

When the same query has to run for several inputs, choose in this order:

1. **One query for all inputs.** Pass the inputs as one list parameter and let Cypher iterate over it (`UNWIND $ids`, `WHERE n.uuid IN $ids`, or one `CALL` subquery per input). Every query awaited on its own is a round trip to the database. Page the list when it has no upper bound.
2. **Parallel, when independent queries cannot be merged and `db.is_transaction` is false.** Give each query its own session, because a session cannot serve two coroutines at once. Bound concurrent database work: sessions borrow connections from the pool as needed, rather than when created. The read chunks of a merged query, split to stay under `query_size_limit`, are independent queries too: run them this way, not one after another. Write chunks that lock the same node stay in order.
3. **A query awaited inside a `for` loop, as the last resort.** It is right when a query needs the result of the one before it, or when the queries belong to one transaction: a transaction has one connection, and a new session does not read what the transaction has not committed.

```python
# ✅ Best - one query for all inputs
query = await ItemsQuery.init(db=db, item_ids=item_ids)
await query.execute(db=db)

# ✅ Independent queries that cannot be merged
if db.is_transaction:
    results = []
    for item_id in item_ids:
        query = await ItemQuery.init(db=db, item_id=item_id)
        await query.execute(db=db)
        results.append(query.get_item())
else:
    semaphore = asyncio.Semaphore(MAX_PARALLEL_READS)

    async def read(item_id: str) -> ItemResult:
        async with semaphore, db.start_session(read_only=True) as session:
            query = await ItemQuery.init(db=session, item_id=item_id)
            await query.execute(db=session)
            return query.get_item()

    results = await asyncio.gather(*(read(item_id=item_id) for item_id in item_ids))
```

Check what an `await` in a loop does before changing it: an `async` function that only builds query text sends nothing to the database.
