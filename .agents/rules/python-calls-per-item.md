---
paths:
  - "backend/**/*.py"
---

# Calls made once per item

Applies when code makes the same call for several items, including code moved into a function that runs once per item.

- A call that returns the same result for every item runs once, before the items, and its result is passed in.
- When the items run at the same time, so does every API request or database query inside them: limit how many run at once, or make those calls in a loop before the items start, catching each item's failure inside the loop.
- Save each item once, with its final state: every save through the API is an event that reaches the message bus, Prefect and every matching webhook.
- For database queries, first merge them into one query that takes the inputs as a list parameter.
- When independent queries cannot be merged and `db.is_transaction` is false, start them together and await them together, each in its own session and with a bound on how many run at once. The read chunks of a merged query split by `query_size_limit` are such independent queries; write chunks that lock the same node stay in order.
- Await a query inside a `for` loop only as the last resort: when a query needs the result of the one before it, or when the queries belong to one transaction.

Full reference: `dev/guidelines/backend/calls-per-item.md`
