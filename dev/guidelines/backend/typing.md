# Python Typing

> Part of: `dev/guidelines/backend/` | Related: [Python Standards](python.md)

Typing rules for the Python backend. Two of them are hard rules: no new suppression and no `cast()`.
When a branch needs narrowing, prefer `isinstance` over `getattr`, as the rest of this page details.

- All function parameters and return types must be type-hinted
- Write built-in generics and PEP 604 unions (`list[str]`, `str | None`), including persisted nullable fields on `StandardNode` subclasses: `StandardNode.guess_field_type` supports both `Optional[X]` and `X | None`. Ruff's path-based legacy ignores in `pyproject.toml` leave some older spellings unflagged, including UP045 in graph modules and UP007 in query modules; they do not change the preferred syntax.

## Type a closed value set as an enum, not `str`

When a field or argument accepts only a fixed set of values, don't type it as a bare `str` — a bare `str` lets a typo through silently and hides the valid set from readers and from the schema. Use one of:

- **`Literal["a", "b"]`** — the lighter option for a small closed set used in a **single file**. Still type-checked, no class to declare.
- **An enum** — when the set is shared across modules, needs a name, round-trips through the database, or is exposed over GraphQL. Subclass `str` so the value round-trips as text: use `StrEnum`. In `python_testcontainers`, keep `class X(str, Enum)` for a public enum: `StrEnum` changes what `str()` and f-strings return for its members.

A value that also leaves the process as an external label — a metric label, a response field, a log key — is shared by definition, so it gets the enum even if only one module reads it today. Note that second role in the enum's docstring, and pass the member itself at the emit site rather than a parallel string literal, so the exported set and the branched-on set cannot drift apart.

```python
# ❌ Bad - any string is accepted; a typo silently bypasses downstream logic
origin: str | None = None

# ✅ Good - the valid set is discoverable and reusable; the owning model validates input
class NodeMutationOrigin(StrEnum):
    LIVE = "live"
    MERGE = "merge"
    REBASE = "rebase"

origin: NodeMutationOrigin | None = None
```

The annotation alone does not reject a bad value at runtime — a validation layer enforces it (a Pydantic model, or an explicit `NodeMutationOrigin(value)` conversion at the boundary for plain dataclasses/adapters). For a value exposed over GraphQL, reuse the existing Python-enum → GraphQL-enum conversion rather than re-declaring the values as strings in the GraphQL layer.

The same applies on the read side: where an enum exists, branch on the member (`if rel.cardinality == RelationshipCardinality.MANY`), never on its string value — a comparison or query literal that hardcodes the value drifts silently when the enum changes. To map each member to a value (a message, a state), write a `match` with a `case` per member and `assert_never` in the last one, not a dict: the type checker then flags a new member, where a dict raises `KeyError` at runtime, and inside an `except` block that `KeyError` replaces the error being handled.

## A struct of mode flags is a union of dataclasses

When a class carries several booleans of which most combinations are invalid (one flag excludes the others, two only make sense together), name the legal states instead: model each legal case as its own small dataclass and type the value as their union. Invalid combinations become unrepresentable, each case carries a name, and a `match` over the union replaces flag-order-sensitive `if` chains.

```python
# ❌ Bad - widen=True silently makes the other flags meaningless
@dataclass
class _Selection:
    widen: bool = False
    self_ids: bool = False
    reader_lookup: bool = False

# ✅ Good - each legal case is a type; invalid mixes cannot be built
@dataclass(frozen=True)
class Widen: ...

@dataclass(frozen=True)
class SelfTarget:
    ids: list[str]

@dataclass(frozen=True)
class ReaderLookup:
    reader_kind: str

Selection = Widen | SelfTarget | ReaderLookup
```

## Do not narrow a type in an override (Liskov / `ty`)

An override may not make a parameter type *narrower* (or a return type *wider*) than the base declaration — `ty` rejects it as a Liskov violation. When an abstract method and its implementations must accept a union, declare the full shared type on the abstract **and** on every implementation; do not tighten one adapter.

```python
# ❌ Bad - RedisCache narrows the abstract's `int` to `KVTTL`; ty errors
class InfrahubCache(ABC):
    async def set(self, key: str, value: str, expires: int | None = None) -> None: ...
class RedisCache(InfrahubCache):
    async def set(self, key: str, value: str, expires: KVTTL | None = None) -> None: ...

# ✅ Good - the shared union on the base and all adapters
async def set(self, key: str, value: str, expires: KVTTL | int | None = None) -> None: ...
```

## Prefer `isinstance` over `getattr` for narrowing

To branch on or read from a typed object, use `isinstance` so the type checker can narrow it; reaching for `getattr(obj, "attr", default)` defeats type analysis. When guarding a schema object, cover the whole family that carries the attribute — `isinstance(schema, (NodeSchema, ProfileSchema, TemplateSchema))` — since profiles and templates inherit node behavior and a `NodeSchema`-only check silently drops them.

The same goes for named accessors: read a relationship manager with `node.get_relationship(name)` and an attribute with `node.get_attribute(name)`, not `getattr(node, name)` or dotted access — a `Node`'s attributes are attached dynamically, so `pool.start_range` only type-checks behind a `# type: ignore[attr-defined]`, while the accessor returns a typed `BaseAttribute` and is greppable. When the field is optional, use the raising accessor instead of coercing: `str(rel_schema.identifier)` turns a missing identifier into the literal string `"None"`, which then matches nothing downstream — `rel_schema.get_identifier()` raises at the fault instead.

## Narrow with a check that returns the value, never with `cast()`

`cast()` is a suppression, not a narrowing tool: like an inline `# type: ignore` or a
`disable_error_code` entry, it asserts what the checker could not verify, exactly where a bug would
hide. Narrow a union with a positive `isinstance` on the type you need and return the narrowed value.
The same check then rejects an object outside the declared union, which narrowing by elimination
lets through to fail later as an `AttributeError`:

```python
# ❌ Bad - rules out the other members, then asserts what is left
if connection is None or isinstance(connection, redis.Redis):
    raise TypeError(f"expected an InfrahubServices connection, got {type(connection).__name__}")
return cast("InfrahubServices", connection)

# ✅ Good - the check itself narrows, and a foreign object fails here too
if not isinstance(connection, InfrahubServices):
    raise TypeError(f"expected an InfrahubServices connection, got {type(connection).__name__}")
return connection
```

Elimination is also what made the `cast()` look necessary: the type checker did not subtract a generic class
such as `redis.Redis` from a union on the negative branch, so the leftover never narrows. A `cast()`
that "only records" what a check above established is still a `cast()` — make the check return the value.

Three signs that you are reaching for the escape hatch instead of the fix:

- **The real check trips the checker in files you did not touch.** An import added for a runtime
  `isinstance` can change the order in which the type checker resolves an import cycle; errors that appear
  elsewhere are a second defect to root-cause, usually an ambiguous import, not a reason to fall back.
- **The real check needs an import that closes a cycle.** The type lives in a layer above the
  module, and neither a function-local import nor `cast()` fixes that: depend on the narrower
  interface — see [Imports](python.md#imports).
- **The suppression needs a paragraph.** A `# type: ignore[code]` carries its reason on the same
  line; when justifying one takes a docstring, remove it instead of documenting it.

Narrow only a union that is the real contract. A union of two backends' clients for one role, such as
the `redis.Redis | InfrahubServices` connection above, is a missing interface: narrowing it, or
splitting it into one parameter per backend, satisfies the checker and leaves the component tied to
each backend. See
[Interfaces for multiple implementations](component-design.md#interfaces-for-multiple-implementations).

## Don't widen to `Any` to make a wrong annotation type-check

Clearing a suppression often exposes an annotation that was never true, such as a result wrapper
declaring `list[Node | Relationship]` for columns that also carry paths, scalars and nulls. Do not
repair it with `Any`: `Any` matches everything, so it hides every mismatch downstream, and ruff's
`ANN401` is ignored for `backend/infrahub/**`, so nothing flags it. Declare the closed set the value
can hold, and narrow to one member where a caller needs it. The neo4j driver annotates every `Record`
column as `Any` because it cannot know the query; the wrapper can, since Cypher has a closed set of
value types.

```python
# ❌ Bad - the checker is satisfied because nothing is checked any more
def _get(self, label: str) -> Any: ...

# ✅ Good - the closed set the column can hold, narrowed where a caller needs one member
# (abridged: a full alias also lists the driver's temporal and spatial types)
CypherValue = Node | Relationship | Path | str | int | float | bool | None | list["CypherValue"] | dict[str, "CypherValue"]

def _get(self, label: str) -> CypherValue: ...

def get_node(self, label: str) -> Node:
    value = self._get(label=label)
    if isinstance(value, Node):
        return value
    raise ValueError(f"{label} is not a Node")
```

If the correct type causes many errors in callers, keep the callers' annotation for now, retype it in
a separate change, and say so in the PR.

Arguments collected in a `dict[str, Any]` and splatted into a call are the same widening: the checker
does not check the keys or values of the dictionary against the parameters of the callee. To vary
one argument between two calls, call through a small typed helper or `functools.partial`.

```python
async def load_nodes(db: InfrahubDatabase, ids: list[str], branch: Branch, group_values: bool) -> list[Node]: ...

# ❌ Bad - nothing flags a renamed or removed parameter of load_nodes()
load_args: dict[str, Any] = {"db": db, "ids": ids, "branch": branch}
nodes = await load_nodes(**load_args, group_values=True)

# ✅ Good - every argument is checked; only group_values varies
load = functools.partial(load_nodes, db=db, ids=ids, branch=branch)
nodes = await load(group_values=True)
```

## A global set at startup starts as a placeholder that raises, not `None`

Give a module global that an `initialize_*()` function sets at startup a placeholder of the global's
own type, whose operations raise `InitializationError`. `None` under a non-optional annotation needs
a suppression, and `| None` adds a guard at every read. A module-level `__getattr__` that raises
`InitializationError` is not an alternative: type checkers then accept any attribute of the module, and `hasattr()` and
`monkeypatch` raise instead of reporting the attribute as missing.

```python
# ❌ Bad - the annotation is false until startup, and a suppression hides it
registry: InfrahubLockRegistry = None  # type: ignore[assignment]

# ✅ Good - the annotation is always true, and use before startup raises
class UninitializedLockRegistry(InfrahubLockRegistry):
    def __init__(self) -> None:
        super().__init__(local_only=True)

    def _find(self, lock_name: str) -> InfrahubLock | None:
        raise InitializationError("The lock registry has not been initialized")

registry: InfrahubLockRegistry = UninitializedLockRegistry()

def is_initialized() -> bool:
    return not isinstance(registry, UninitializedLockRegistry)
```

- Override the method every operation goes through, so the placeholder returns no result.
- Build the placeholder without reading configuration or opening a connection, because the module
  creates it at import.
- A caller that tested `is None` calls the predicate instead.
- Check each attribute callers read from the global. An empty value on the placeholder, such as a
  connection that is `None`, must not select a fallback: move that caller to a method that raises.

When callers read typed sections from the global and call no methods on it, hold the optional value
in a wrapper whose properties raise, as `infrahub/config.py::ConfiguredSettings` does.

## A change that makes a type real retires its suppressions

ty reports an unused `# ty: ignore[rule]` as a warning (`unused-ignore-comment`), and counts only the
rules enabled for the file, so a rule that a `[[tool.ty.overrides]]` block turns off does not keep an
ignore in use. When a change makes a type real, run `uv run ty check .` and delete each ignore it
reports as unused, including in files the change does not otherwise touch.

## Suppress with `# ty: ignore[rule]`, never with a bare or coded `# type: ignore`

ty is the only type checker in this repository. Suppress a violation with `# ty: ignore[rule]`, and name
the rule that ty reports.

- A bare `# type: ignore` is a blanket ignore for ty and hides every ty error on the line. Ruff rule `PGH003` rejects it.
- A coded `# type: ignore[code]` (a mypy error code) suppresses nothing in ty. Do not add one.

```python
# ❌ Bad - hides every ty error on the line
result = build()  # type: ignore

# ❌ Bad - a mypy error code that ty does not read
result = build()  # type: ignore[call-arg]

# ✅ Good - names the rule ty reports
result = build()  # ty: ignore[missing-argument]
```

## Don't write "one or many" unions — take the plural form and let callers wrap

A parameter typed `T | Sequence[T]` forces runtime `isinstance` dispatch on every consumer, and when `T` includes `str` the dispatch is a trap: a bare string satisfies `Sequence[str]`, so it falls into the "many" branch and gets iterated character-by-character. Declare the plural form only — `list[str]` or `tuple[str]` — and have callers pass `[value]`.
Prefer a concrete container over `Sequence[str]` when the element type is or includes `str`: a type
checker rejects a bare `str` for `list[str]`, but accepts it for `Sequence[str]`, so the annotation alone
still lets the character-iteration bug through. Reserve `Sequence[T]` for a parameter that
deliberately accepts any sequence of a non-string `T`. In existing code that already carries such a union, exclude `str` before the `Sequence` check (`if isinstance(data, str) or not isinstance(data, Sequence): data = [data]`), and whenever an annotation widens, widen the runtime check in step and test with a bare `str` and a `tuple`.

## When a wrong-type bug slips through

`ty` gates CI, but modules opt out of checks through `[[tool.ty.overrides]]` blocks whose `include` globs scope each ignore to a directory, a submodule, or an exact file list. There is no tree-wide switch: `invalid-argument-type`, for example, is ignored in some blocks and enforced everywhere else. These suppressions hide real bugs.

So when a bug is caused by a **wrong type being passed** (e.g. a class where a `str` was expected), the checker should have caught it — treat it as a gap to close, not just a runtime fix:

1. Find why it was missed — usually `invalid-argument-type` is suppressed for that module.
2. Re-enable the rule for that module and fix the whole typing chain it surfaces. A scoped `# ty: ignore[rule]  # reason` may grandfather a **pre-existing** violation that is unrelated to the fix and too wide to take on now — the rule turns on today and the debt stays visible line by line, which beats leaving the rule off. It never covers a violation your change introduces, and `cast()` is never the alternative.
3. Fix the source. Never widen a parameter's type to silence the checker when the real contract is narrower — that entrenches the defect. Re-enabling `invalid-argument-type` means removing the module's entry from the `include` list of the `[[tool.ty.overrides]]` block that ignores it, then clearing every violation that surfaces — a per-block effort, not a per-file exception.
