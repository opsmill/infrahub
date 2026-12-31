# Backend Component Design (SOLID / DI)

> Part of: `dev/guidelines/backend/` | Related: [Testing Standards](testing.md)

Applies when creating a new backend component or making significant changes to an existing one. It also applies when a Prefect `@flow` or an endpoint gains a loop or a filter over its data: that logic is a new component, even though no class existed before. Does not apply to other small bug fixes, single-function tweaks, or changes confined to existing code paths; a guard or an early return added to a flow stays in the flow. When in doubt for anything that introduces a new class or reshapes responsibilities, follow this rule.

## Use modular components with dependency injection

New logic lives in components that receive their collaborators through constructor injection rather than instantiating them internally, which keeps them composable, swappable, and testable without patching. A dataclass is data — inputs and outputs of functions; the moment it needs a collaborator to do work, it is a component: make it a plain class with the collaborator injected at construction. Construction is the same boundary in disguise: a `from_*` classmethod that pairs, groups or filters its inputs to build the object is component logic, and it belongs in the component that retrieves those inputs and returns the data object — the dataclass keeps its fields and trivial derived properties; [returned data-backed predicates](#return-data-backed-predicates-as-frozen-dataclasses) may also expose a pure check method. Every collaborator is a **required** parameter — not `collaborator: Collaborator | None = None` with an internal default, and not a defaulted factory (`cache_factory: CacheFactory = build_heartbeat_cache`) whose default reaches into settings: either shape hides that the dependency exists and lets a caller silently skip wiring it.

The single exception is editing existing code where adding a required parameter would force a large change across many call sites. There, an optional parameter is a transitional compromise to keep the change small - not the target shape for new components.

Late registration is the same anti-pattern in another shape. `set_collaborator(x)`, `register_handler(fn)`, or assigning `obj.on_change = fn` after construction hides the dependency at construction, lets a caller skip wiring it, lets a second caller silently clobber the first's, and forces a `None` check at every use site. Pass it to `__init__`. When the component feeds zero or more collaborators rather than exactly one, that argument is a required `list[...]`, and callers with nothing to wire pass `[]` explicitly.

## Build components near the application entry point

Construct components as close to the application entry point as possible. Use a builder class or factory function when wiring is non-trivial, and inject each sub-component rather than constructing it inside a parent component's `__init__`.

**The whole graph is built there, in one pass, before the work starts.** A component that builds a collaborator part-way through a run — when the flow reaches the step that needs it — has the same problem as one that builds it in `__init__`, and is harder to follow because the wiring is spread across the execution. Pass the collaborator in, and pass per-run values to the entry method instead of holding them as constructor state.

**Invalid wiring fails while you build the graph.** Validate the combination at construction and raise; never let a missing or mismatched collaborator surface later as a silently skipped step or a degraded fallback. Where a generic ties two sides together, parameterize both so the mismatch is a type error rather than a runtime discovery — a `Handler[Any]` paired with `Output[Any]` type-checks against anything and defers the failure to the run.

Prefect `@flow` functions are application entry points: resolve singleton getters (`get_database()`, `get_workflow()`, …) at the top of the flow only — never inside helpers or component internals — then build the component and delegate to it. The `db` a flow passes to a component comes from `start_session()` or `start_transaction()`, because `get_database()` returns the object every flow run in the worker shares; a component that holds that object instead opens a session for each unit of work (see [Database Sessions in Application Code](../../knowledge/backend/database-sessions.md)). The flow body stays a thin composition root; the business logic lives in the component.

A REST endpoint is an entry point too. When an endpoint needs a component, the `Depends()` function that provides it only builds and returns it; the endpoint calls it. A value that needs no injection is a plain call, not a dependency.

```python
# ✅ Good - the dependency builds, the endpoint calls (placeholder names)
async def build_identity_resolver(db: InfrahubDatabase = Depends(get_db)) -> IdentityResolver:
    return IdentityResolver(repository=PreferenceRepository(db=db), defaults=load_defaults())

@router.get("/identity")
async def get_identity(resolver: IdentityResolver = Depends(build_identity_resolver)) -> Identity:
    return await resolver.resolve()

# ❌ Bad - the dependency reads the database and applies the fallback itself
async def read_identity(db: InfrahubDatabase = Depends(get_db)) -> Identity: ...
```

Anything that comes from outside the component's own domain — loaded settings, an external service client, a telemetry sink — is resolved at that entry point, never inside the component:

- **Settings resolve in the factory, not the component.** A component takes plain values (`window_seconds: float`, `max_retries: int`), never a `Settings` object and never a module-global read. The factory is then the only place that knows a value came from configuration, which is also what makes the component directly testable with hand-picked values.
- **The factory takes its out-of-domain collaborators as parameters too**, rather than choosing them. A factory that both reads settings *and* picks the concrete adapters has only moved the coupling one level out; take them as arguments so the entry point names them and the factory stays reusable with different ones.
- **Configure at construction, never by assignment afterwards.** Reaching into a built object to finish setting it up leaves a window in which it is misconfigured, makes a fixed value look mutable, and scatters the wiring across two places. Pass it to `__init__`, and expose it through a read-only property if callers need to read it back.
- **A lazily-built process-global lives in its own registry module**, separate from the component it builds, so importing the component never drags the wiring — and the dependencies behind it — into the import chain. Build on first use rather than at import, so the settings read happens after configuration is loaded and importing the module stays free of side effects.

## Single entry point, operating on arguments

Give a component one entry method unless its responsibility calls for several. Pass data to those methods. Inject collaborators through the constructor and call their named methods to keep control flow explicit.

Do not pass functions, lambdas, bound methods, or objects whose protocol defines only `__call__` as arguments. A [clock](testing.md#time-inject-a-clock-dont-freeze-one) may be a plain callable. Pass a callback when an external interface requires one, for example when registering a GraphQL field resolver.

## Return data-backed predicates as frozen dataclasses

When a component returns a predicate based on stored data for its caller to apply later, use a small frozen dataclass rather than a function. Its check method must be a pure predicate over its fields and method arguments, with no side effects or collaborators. The named type shows the data the check reads. Handlers and clocks injected through `__init__` stay callables.

```python
# ✅ Good - the caller receives a named type (placeholder names)
@dataclass(frozen=True)
class ItemFilter:
    item_ids: frozenset[str]

    def selects(self, *, item_id: str) -> bool:
        return not self.item_ids or item_id in self.item_ids

# ❌ Bad - the caller receives a function it cannot inspect
def build_item_filter(item_ids: list[str]) -> Callable[[str], bool]: ...
```

## Constructor vs. method arguments

- `db` is always injected to the constructor.
- `branch` is usually injected to the constructor, but not always — inject it when the component's lifetime is tied to a single branch; pass it per-call when the component is reused across branches.
- Connection-like collaborators (a Prefect or HTTP client, a cache handle) are injected to the constructor, never passed to each method. Key a per-client cache on the client when one component instance must serve several clients.
- Entities being examined or updated (nodes, schemas, diffs, request payloads) are passed to the entry method, not stored on the instance.

The boundary is: long-lived collaborators go in the constructor; transient work items go in the method.

## Single Responsibility Principle

Each component should have one reason to change. If a class is doing two unrelated things, split it. Prefer composition of small components over large multi-purpose ones.

## Reset means reset everything derived

A component that is reused across calls via an `initialize()`/`reset()` method (rather than being constructed fresh each time) must clear every value it memoized from the previous input in that same method — not just the field the method obviously replaces. A cache or derived value left over from the prior input silently serves stale results on the component's next call, and nothing else in the reuse pattern catches it.

## Persistence lives in Repository/Query classes, not on models

For new code, database access and (de)serialization do not belong on the model. A model is a plain data holder; give it no `save`/`get`/`get_list`/`from_db`/`to_db` methods. Instead:

- Put read/write access behind a `Repository` class that takes `db` in its constructor and exposes intent-named methods (`get_for_owner`, `get_all`, `save`).
- Put the Cypher and the row→typed-result deserialization in a `Query` class (see `dev/knowledge/backend/query-pattern.md`), returning a `*QueryResult` with exactly the fields the Repository needs; the Repository maps that result to the domain model. Don't return the model directly from `get_data()`.

The older `StandardNode`/`Branch` shape — persistence methods and `from_db` on the model itself — is legacy. Do not copy it into new code; when you extend an existing model that follows it, prefer adding a Repository/Query rather than another method on the model.

## Lookups live on the component that owns the data

A helper that digs through a context object to reach another component's data, or filters that component's internals, belongs as a method on the owning component (the schema branch, a facade, the registry) — not as a private helper beside its one caller. Needing to test a private helper directly is the tell that it wants to be a public method on the owner.

## Interfaces for multiple implementations

When more than one implementation of a component is required (e.g. real vs. in-memory adapter, different backends, A/B variants), define a `Protocol` or abstract base class. The correct implementation is selected at the wiring layer and injected to the constructor — the consumer codes against the interface, not a concrete class.

A single implementation does not need an interface yet; introduce one when the second implementation arrives. The second implementation can be a testing version (an in-memory version of a component backed by the database) or a no-op version, for an enterprise-only feature or for a step that only some runs need:

```python
# ❌ Bad - the step is optional, so every use checks for None (placeholder names)
class PageProcessor:
    def __init__(self, node_filter: NodeFilter | None) -> None: ...

# ✅ Good - the entry point picks the no-op filter or the real one; the processor always calls it
class PageProcessor:
    def __init__(self, node_filter: NodeFilter) -> None: ...
```

When a second backend arrives, put both behind an interface the component owns and choose the backend at the wiring layer. Do not attach the second backend to the first one's client. The attached shape shows up as:

- the component reads the configured driver and branches on it
- the constructor takes a union of the backends' clients, or one optional parameter per backend
- the new backend copies the first client's method signatures and defaults
- the shared code still catches the first client's exceptions

```python
# ❌ Bad - written for Redis with NATS attached: the lock picks its backend itself
class InfrahubLock:
    def __init__(self, name: str, connection: redis.Redis | InfrahubServices | None = None) -> None:
        if config.SETTINGS.cache.driver == config.CacheDriver.Redis:
            self.remote = GlobalLock(redis=connection, name=name)
        else:
            self.remote = NATSLock(service=connection, name=name)

# ✅ Good - the lock codes against an interface it owns, and the wiring layer picks the backend
class LockBackend(ABC):
    @abstractmethod
    async def acquire(self, name: str, token: str) -> None: ...
    @abstractmethod
    async def release(self, name: str, token: str) -> None: ...

class InfrahubLock:
    def __init__(self, name: str, backend: LockBackend) -> None:
        self.name = name
        self.backend = backend
```

The cache and message-bus adapters already have this shape: an ABC in `services/adapters/<kind>/__init__.py`, one module per backend, and the driver setting resolved once where the service is built (`build_cache()` in `workers/dependencies.py`). If adding the interface is more than the change at hand can take, raise that before changing the union (see [Existing code](#existing-code)).

## Interfaces to keep an out-of-domain dependency out

The other reason to declare a `Protocol` is to invert a dependency direction, and there **one implementation is enough**. The situation: a component's logic has no business knowing about some out-of-domain concern — metrics, tracing, analytics, an audit trail, a notification service — but something has to feed that concern from inside the component's flow. Importing the client directly is what you are avoiding: it makes the dependency viral, drags a third-party package into the import chain of pure logic, and means the component can no longer be constructed in a test without it.

There are two acceptable shapes for the interface itself. Both keep the adapter and the logic from importing each other; pick one per interface and be consistent within it.

1. **Implicit — a `Protocol` declared beside the consumer, which the adapter never imports.** Structural typing is what makes this work: the adapter satisfies the protocol by having matching signatures, so nothing in the adapter's module points back at the consumer's. This is the lower-friction option: one new class, no new module, and no coordination with the adapter.
2. **Explicit — an interface in a module of its own that both sides import.** Put the `Protocol` (or an ABC, if you want subclassing enforced) in a small, dependency-free interface module; the consumer imports it to type its constructor parameter, and the adapter imports it to declare that it implements it — by subclassing the ABC, or by subclassing the `Protocol` / annotating itself against it. Neither side imports the other, so the dependency still points inward at the interface, but the contract is now named at both ends: the adapter states what it implements, `ty` checks it at the definition rather than only at the wiring call, and a reader of the adapter can find the interface without knowing which component motivated it. Explicit is better than implicit — prefer this one whenever the interface is worth naming as a contract, which is the case as soon as it has more than one implementer or more than one consumer.

An ABC only works in shape 2 — a subclass must import whatever module the base lives in, so an ABC declared in the consumer's module drags the dependency backwards. Never do that; if you want an ABC, give it its own module.

Whichever shape you pick, the remaining two parts do not change:

- **Name the methods in the depending component's vocabulary**, not the adapter's — `on_depth_changed(*, queued: int, running: int)`, not `set_gauges(...)` — and pass the values as arguments rather than handing over `self`, so the adapter can never read back into the component. The component then depends on a shape it defined, has no idea what is on the other side, and stays free to change its internals.
- **Put the concrete adapter in a separate, purpose-named module** that is the only place importing the library, and **let only the wiring layer import both** (see "Build components near the application entry point").

The acceptance test is an import-graph one: after this, the library is reachable from the entry point and from the adapter module, and from nowhere in the logic. Verify it by grepping for the package name — if it appears anywhere under the component's own package, the split is incomplete.

This is the deliberate exception to "a single implementation does not need an interface yet" above. The interface earns its place by fixing which way the dependency points, not by abstracting over variants — and in practice the test doubles become the second and third implementations anyway.

`backend/infrahub/api/admission/` is a worked example: the decision logic, its protocols, the concrete sinks, and the factory that names them are four separate concerns in four modules.

## Dispatching across implementations

When a component must pick one of several implementations at runtime based on the input, do not branch with `isinstance` (or a `match` on the input's type) inside one class. Give each implementation a predicate on the shared interface (e.g. `supports(request) -> bool`) alongside its entry method, hold the implementations as an injected list in an aggregator component, and let the aggregator delegate to the first that supports the input:

```python
class CheckerInterface(ABC):
    @abstractmethod
    def supports(self, request: Request) -> bool: ...
    @abstractmethod
    def check(self, request: Request) -> Result: ...

class AggregatedChecker:
    def __init__(self, checkers: list[CheckerInterface]) -> None:
        self.checkers = checkers

    def run(self, request: Request) -> Result:
        for checker in self.checkers:
            if checker.supports(request):
                return checker.check(request)
        raise NoCheckerError(request)
```

The aggregator depends only on the interface; the concrete list is assembled by the factory at the wiring layer, so adding an implementation is one new class plus one line in the factory, with no edit to the dispatch logic. `AggregatedConstraintChecker` (`backend/infrahub/core/validators/`) is wired the same way, though it runs every checker that supports the request and collects their results rather than stopping at the first match.

This is for an open, extensible set of implementations. When the set is closed and fixed (an enum, a sealed union), an exhaustive `match` with `typing.assert_never` is the right tool instead.

## Why this design matters

Stepping back from the individual rules above: constructor-injected long-lived dependencies plus method-passed transient entities is the boundary that lets components be reused across requests/operations and mocked with adapter implementations instead of `unittest.mock`. The [testing rule](testing.md) requires adapter/protocol patterns for tests — that requirement is only practical when production code follows this design.

Use this as a design driver, not just a constraint: the no-mock rule is the forcing function for this structure. When you make a component's decision logic testable without patching — collaborators injected through the constructor, a single entry point that is pure and operates only on its arguments — dependency inversion and single responsibility fall out as the path of least resistance rather than discipline you have to summon. The corollary is a useful smell test: if a component is hard to test without a mock, that is the signal it needs splitting or its dependencies injected, not that it needs a mock.

## Existing code

If existing nearby code violates this pattern, do not refactor it as part of an unrelated change. Raise it as a separate discussion — drive-by refactors balloon scope and make reviews harder.
