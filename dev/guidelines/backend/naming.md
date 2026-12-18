# Python Naming

> Part of: `dev/guidelines/backend/` | Related: [Python Standards](python.md)

How to choose what the name of a variable, a parameter, an attribute or a method says. The case
conventions (`snake_case`, `PascalCase`, `UPPER_SNAKE_CASE`) are in
[Python Standards](python.md#naming-conventions).

The identifiers in the examples below are illustrative and do not exist in the repository.

## Name a value after what it holds

A reader guesses the type of a variable, a parameter or an attribute from its name before they read
its annotation. A plural noun reads as a collection of data. An object that reads, writes or deletes
that data takes its role as the last word of the name.

```python
# ❌ Bad - reads as a list of records
def __init__(self, records: RecordDeleter) -> None: ...

# ✅ Good - the name says the object deletes records
def __init__(self, record_deleter: RecordDeleter) -> None: ...
```

## Name a method after its action and its scope

When a parameter limits which records the method acts on, join it to the verb with a preposition. A
bare noun after the verb reads as the thing the method acts on.

```python
# ❌ Bad - reads as deleting the branch
async def delete_branch(self, branch: str) -> None: ...

# ✅ Good - deletes the records that belong to the branch
async def delete_for_branch(self, branch: str) -> None: ...
```

## Neighbouring code does not set the name

A name copied from the code next to it repeats that code's mistake. When a neighbouring name breaks
these rules, name the new one correctly and rename the neighbour in its own change.
