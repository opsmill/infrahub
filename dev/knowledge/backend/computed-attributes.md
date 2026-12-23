# Computed Attributes

> Part of: `dev/knowledge/backend/` | Related: [display-labels-and-hfid.md](display-labels-and-hfid.md), [mutations.md](mutations.md), [merge-recompute.md](merge-recompute.md)

Computed attributes are schema-defined attributes whose values Infrahub derives instead of a user setting them. There are two kinds: **Jinja2** attributes rendered from a template, and **Python transform** attributes whose value comes from running a Python transformation. The Jinja2 sections come first; Python transform computed attributes have their own section below.

## Jinja2 Evaluation Paths

There are four distinct paths for evaluating computed attributes, depending on when and where the triggering change occurs.

### 1. Creation — Inline via `_process_macros()`

**When**: A new node is created (`Node.new()` → `_process_fields()` → `_process_macros()`)

All Jinja2 computed attributes of the node's kind (both mandatory and optional) are evaluated synchronously during node creation. The method iterates over `_computed_jinja2_attributes`, renders each template with resolved variables, and sets the attribute value via a generator method (`_generate_attribute_default` or a custom `generate_<name>`).

This includes the attributes whose template reads a peer: a relationship the template reads is registered as a field of the owner kind, so `get_local_jinja2_targets()` returns these attributes too, and `_resolve_jinja2_variables()` reads the peer's value at creation.

### 2. Local Update — Inline via `_recompute_local_jinja2()`

**When**: An existing node is updated and the changed fields include dependencies of a computed attribute on the **same node**.

During `Node._update()`, after persisting attribute and relationship changes, `_recompute_local_jinja2()` is called. It:

1. Queries `schema_branch.computed_attributes.get_local_jinja2_targets()` to find self-targeting computed attributes whose dependencies overlap with the changed fields
2. Returns targets in **dependency order** — if computed attribute `fqdn` depends on `label`, and `label` depends on `name`, updating `name` recomputes `label` first, then `fqdn`
3. For each target, renders the Jinja2 template, validates the result, and persists it
4. Tracks failed attributes to prevent cascading from broken computations

This path eliminates background task overhead for local changes and provides immediate results in mutation responses.

### 3. Remote Update — Async via Prefect

**When**: A peer node's attribute changes, affecting a computed attribute on a different node (e.g., changing a device's `role.name` triggers recomputation of the device's `label` which references `{{ role__name__value }}`).

These changes are handled by Prefect background tasks. Each automation built from a `ComputedAttrJinja2TriggerDefinition` matches the `NodeUpdatedEvent` of one peer kind on the peer attributes the template reads and the relationship it reads them through, and also the `NodeCreatedEvent` of that peer kind when the computed attribute is optional. There is no automation for a peer of the attribute's own kind (see [the limit below](#limit-a-peer-of-the-same-kind)).

### 4. Merge / Rebase — Coalesced via a bulk recompute

**When**: A branch merge or rebase changes nodes that feed computed attributes.

A merge or rebase runs a single coalesced recompute for the whole change set, writes the results in bulk, and chains any value that reads them. It replaces the per-node path for all four derived-value families: Jinja2 computed attributes, display labels, human-friendly ids and Python transform computed attributes. Their triggers are suppressed for merge/rebase/recompute-origin events, so the change is processed once. See [merge-recompute.md](merge-recompute.md).

## Self-Targeting Trigger Nodes (`targets_self`)

`get_jinja2_trigger_nodes()` returns, for each Jinja2 computed attribute, one `ComputedAttributeTriggerNode` per kind whose change can affect the value. The trigger node of the attribute's own kind has `ComputedAttributeTriggerNode.targets_self` set; it lists the attributes the template reads on the node and the relationships it reads through.

`gather_trigger_computed_attribute_jinja2` builds **no automation** for a trigger node with `targets_self`, because saving a node already recomputes the values that read its own fields (`_process_macros()` at creation, `_recompute_local_jinja2()` on update). It builds one automation for every other trigger node, so a computed attribute that reads its own node and a peer of another kind has an automation for that peer kind.

### Limit: a peer of the same kind

Trigger nodes are keyed by kind, so a template that reads a peer of its own kind (for example `{{ parent__name__value }}` where `parent` points to the same kind) puts that peer attribute and the relationship on the `targets_self` trigger node. That trigger node gets no automation, so changing `name` on the peer does not recompute the computed attribute of the nodes that read it through `parent`.

### Setup flow

The setup flow `computed_attribute_setup_jinja2` reads the recompute candidates from the schema:

- The candidates are the computed attributes with a `targets_self` trigger node in `get_jinja2_trigger_nodes()` of the event branch schema. There are candidates only when the event is not a `BranchDeletedEvent` and the event branch is the default branch or owns its schema (`registry.get_altered_schema_branches()`).
- With a change set, `RecomputeScoper` selects among the candidates; without one, every candidate is submitted.
- Without a change set, on a branch other than the default branch, a candidate whose template `get_hash()` equals the hash of the same kind and attribute in the default branch schema is not submitted. With a change set, the templates are not compared, because a schema change can alter a rendered value without altering the template: a template that reads `role__label` renders a new value when the label of the dropdown choice changes.

### Automation reconcile

A reconcile deletes every automation of the family that the gather does not return, including one that matches only the `_trigger_placeholder` field. Two flows reconcile it:

- `computed_attribute_setup_jinja2`, through `setup_triggers_specific`, reconciles the Jinja2 computed attribute family only.
- `trigger_configure_all`, which `infrahub upgrade` runs, reconciles every family at once and recomputes no value.

## Extra Filters for Relationship Peers

**Location**: `Node._collect_extra_filters()` in `core/node/__init__.py`

When a computed attribute template references peer attributes (e.g., `{{ role__name__value }}`), those attributes must be loaded during `resolve_relationships()`. The `_collect_extra_filters()` method reads `relationship_fields` from three sources:

```text
_collect_extra_filters(schema_branch)
  -> HFID relationship fields       (for new nodes or when HFID is set)
  -> Display label relationship fields (for new nodes or when display_label is set)
  -> Computed attribute relationship fields (for existing nodes / updates)
       via schema_branch.computed_attributes.get_registered_jinja2_node()
```

The computed attribute source is gated by `self._existing` — it only applies during updates, not creation (creation uses `_process_macros()` which resolves its own variables).

## Schema Registration

**Location**: `core/schema/schema_branch_computed/`

The `ComputedAttributes` facade on `SchemaBranch` maintains a registry of Jinja2 computed attributes per node kind. Registration happens during schema processing via `register_computed_jinja2()`.

Each registered node stores:

- **`local_fields`**: Attribute dependencies on the same node (e.g., `{"name", "label"}`)
- **`relationship_fields`**: Map of relationship name → peer attribute names (e.g., `{"role": {"name"}}`)
- **Local dependency graph**: Tracks which computed attributes depend on other computed attributes on the same node, enabling correct evaluation order

Key methods:

| Method | Purpose |
|--------|---------|
| `get_registered_jinja2_node(kind)` | Returns the registered node definition for a kind |
| `get_local_jinja2_targets(kind, updates)` | Returns self-targeting targets whose dependencies overlap with changed fields, in dependency order |

## Jinja2 Lifecycle Summary

| Event | Path | Method | Scope |
|-------|------|--------|-------|
| Node creation | Inline | `_process_macros()` | All Jinja2 computed attrs of the kind (mandatory and optional), including those that read a peer |
| Local attribute/relationship change | Inline | `_recompute_local_jinja2()` | Computed attrs of the node that read the changed field |
| Remote peer attribute change | Async | Prefect task | Computed attrs that read a peer of another kind |
| Branch merge or rebase | Coalesced | `CoalescedRecomputeBuilder` + `BulkRecomputeWriter` | Affected computed attrs across the whole change set |
| Template added or changed (schema update), or `InfrahubRecomputeComputedAttribute` without `node_ids` | Coalesced, one flow per chunk of node ids | `trigger_update_jinja2_computed_attributes` | Every node of the kind |

The async and coalesced process flow skips a node whose template raises while rendering: the node keeps its stored value, a warning is logged, and the rest of the flow's nodes are still written.

## Python Transform Computed Attributes

Python transform computed attributes take their value from a Python transformation rather than a Jinja2 template. The schema wires an attribute to a transform with `computed_attribute: {kind: TransformPython, transform: <name-or-id>}`. Computation always runs asynchronously in a worker, so the value appears a few seconds after the triggering change.

### Registration

The `ComputedAttributes` facade builds `python_attributes_by_transform`, a `dict[transform -> list[PythonDefinition]]` keyed by the raw `transform` value, which is **either a transform name or a transform UUID**. One transform can feed several attributes; one attribute is fed by exactly one transform.

### Recompute Drivers

Two independent paths recompute these attributes:

- **Schema change** — a `SchemaUpdatedEvent` runs `computed_attribute_setup_python`, which reconciles the automations and, via `RecomputeScoper`, submits a recompute only for the attributes whose backing fields changed. On the default branch, the selected attributes pass the regeneration barrier first, so an attribute whose transform belongs to a repository with pending pushes waits for the release that follows the push or an abandonment ([merge-recompute.md](merge-recompute.md#held-python-targets)).
- **Git change** — importing a repository writes each transform's `fingerprint`. That write emits a `CoreTransformPython` node lifecycle event, matched by three builtin triggers:

| Trigger | Event | Match | Action |
|---------|-------|-------|--------|
| created | `NodeCreatedEvent` | kind + `origin=live` | recompute the attributes it feeds (first computation) |
| updated | `NodeUpdatedEvent` | kind + `origin=live` + related `field.name == fingerprint` | selective recompute |
| deleted | `NodeDeletedEvent` | kind + `origin=live` | reconcile automations (prunes the removed transform's) |

All three run `process_transform_lifecycle`. On create or update it waits for the schema to converge, then `TransformRecomputeSubmitter` resolves the transform to its attributes through `RecomputeResolver` and fans out one recompute per attribute across every node of each attribute's kind. Every event, including a delete or a failed recompute, reconciles the node-input automations in a `finally` block.

`RecomputeResolver` looks the transform up by **both** name and UUID and dedupes by `(kind, attribute)`, so an attribute wired by name and another wired by UUID both recompute for the same transform.

### Node-Input Automations

Besides the transform-lifecycle triggers, two families of data-path automations recompute the value when a node feeding the transform's query changes.

- **Owner automations** are keyed on `(key_name, transform)` and match the attribute's own kind. The action names the attribute it submits, so each attribute needs a definition of its own.
- **Query automations** are keyed on the transform, with one definition per kind its query reads. The action names no attribute and the flow behind it resolves them, so one definition covers every attribute the transform feeds. A definition per attribute would start the same flow once per attribute for one change, with no difference in what gets recomputed.
- **Ownership.** A branch owns both families or neither — see [Branch scoping of automations](events.md#branch-scoping-of-automations).
- **Backfill.** `computed_attribute_setup_python` builds its recompute candidates from the owner automations scoped to the event's branch, so a `SchemaUpdatedEvent` backfills attributes only on a branch that owns its automations.

The coalesced pass owns merge and rebase, so both trigger types match `origin=live` only. `_reconcile_python_computed_attribute_automations` rebuilds these from the schema. One gather builds both trigger lists and they are applied under a single trigger-registry lock, so a concurrent reconcile cannot delete an automation another run just created, and a transform delete prunes its automation rather than leaving it stale.

The flow behind the second family resolves its targets from query-group membership: every node subscribed to a group that holds the changed node as a member. It is told which query and which transform its automation was built for, so it keeps only the groups of that query and submits only the attributes that transform feeds. A node reported once per matching group is submitted once. Both parameters are optional, and each one fails open on its own axis: without the transform every Python attribute of every subscriber kind is recomputed, and without the query id every group is kept. An automation the schema cannot explain has to recompute rather than narrow to nothing. Zero matching groups is not that case: the automation exists per kind its own query reads, so it means no reader of that query moved, and the flow submits nothing.

**The baked query id is the one value that can go stale.** The query is identified by its id, so renaming the query changes nothing, and deleting it cascade-deletes its groups so nothing reports the old id. A repoint does not: pointing `CoreTransformPython.query` at another query leaves the automation holding the previous id while the groups report the new one, and every reader is filtered out until the automations are rebuilt. The transform-lifecycle update trigger therefore matches a relationship update on `query` as well as the `fingerprint` attribute, so a repoint reconciles.

One window survives that. A repository import that repoints a transform submits the recompute before it reconciles, and the old query's groups are not deleted, so a live edit landing after a node's own recompute but before its group is rewritten is dropped by this flow. The recompute in flight rewrites those values anyway; what is lost is only an edit arriving inside that gap.

### Batch Execution

`process_transform` processes its node ids as one batch per attribute, not one task per node:

- It recomputes the one attribute named in `computed_attribute_name`. Every caller submits one flow per attribute, so processing every Python attribute of the kind would run each transform once per attribute of that kind.
- The transform's git repository is initialized once for the whole batch and shared across the per-node executions. Transform execution must not mutate the shared checkout.
- Each node's read still runs individually with `update_group=True`, keeping the node subscribed to the transform's query group (the reverse index that routes future source changes to affected readers).
- A coalesced pass tells the flow so through `coalesced` and `recompute_depth`: its writes are stamped with the recompute origin and drive the next chain level, instead of re-entering the live per-node paths with no depth guard. A third flag, `widened`, marks the batches a resolution could not narrow, and only those may skip an attribute nothing can compute.
- The recomputed values persist through the shared bulk recompute writer (bounded transactions), not via per-node GraphQL mutations. The writer's skip-unchanged gating is per node, not per value: a save that produces no effective change emits no event and dispatches no follow-on recompute, which is what keeps a wide fan-out from echoing into further waves. A node whose save changes another of its fields still emits an event.
- A node whose transform raises or returns a non-string is skipped with its previous value intact and a logged reason; the rest of the batch persists. The flow ends with a `submitted/written/skipped` summary line.
- A whole-kind recompute reads only the kind's node ids, a page at a time in node uuid order, and submits one batch per submission chunk. Paging in the schema `order_by` would let the submitted batches rewrite a sort field mid-paging and skip nodes.
- Each submission carries the branch tag at creation so the flow run stays visible in branch-filtered task queries; tags added mid-run do not survive later in-flow tag updates.
- Crash semantics: the writer commits in bounded chunks, so a mid-batch crash leaves earlier chunks persisted. Recovery is re-running the recompute; skip-unchanged makes redone work no-op-cheap. Rollback of the whole feature is a clean revert (no schema or data migration).

### Invariants

- **Over-recompute is acceptable, under-recompute is not.** Any fallback or error path recomputes rather than risk a stale value. The one exception is a widened run whose attribute the database has nothing to run for, no transform configured or none in the branch: nothing can compute it until that changes, and the recompute that follows covers it then.
- **The `origin=live` filter** keeps merge and rebase replays out; those are handled by the coalesced merge/rebase recompute path, so the lifecycle triggers do not fire a second time.
- **The recompute write targets the attribute's own node kind, not `CoreTransformPython`,** so it never re-fires the lifecycle triggers (no loop).
- **A null fingerprint** (a pre-upgrade node) is treated as unknown: the first import stamps a value and recomputes once, then self-heals.
- **No `watch` declaration** folds the commit id into the fingerprint, so such a transform recomputes on every commit, but still only its own attributes.

## Key Files

| File | What |
|------|------|
| `core/node/__init__.py` | `_process_macros()`, `_recompute_local_jinja2()`, `_collect_extra_filters()` |
| `core/schema/schema_branch_computed/facade.py` | `ComputedAttributes` facade, `get_local_jinja2_targets()`, `python_attributes_by_transform` |
| `core/schema/schema_branch_computed/jinja2.py` | `RegisteredNodeComputedAttribute`, `ComputedAttributeTriggerNode`, dependency ordering |
| `computed_attribute/models.py` | `ComputedAttrJinja2TriggerDefinition` |
| `computed_attribute/tasks.py` | Prefect flows: async recomputation, `process_transform_lifecycle`, automation reconcile |
| `computed_attribute/gather.py` | Gathers computed attribute triggers from schema |
| `computed_attribute/triggers.py` | `CoreTransformPython` lifecycle triggers (create/update/delete) |
| `computed_attribute/recompute_resolution.py` | `RecomputeResolver` — transform to the attributes it feeds |
| `computed_attribute/transform_recompute.py` | `TransformRecomputeSubmitter` — per-attribute recompute fan-out |

## See Also

- [Testing](testing.md) — integration_docker test patterns for computed attributes
- [Mutations](mutations.md) — where `_recompute_local_jinja2()` fits in the update flow
- [Display Labels & HFID](display-labels-and-hfid.md) — parallel `_collect_extra_filters()` pattern
- [Merge/Rebase Recompute](merge-recompute.md) — the coalesced recompute path for merges and rebases
- [Events](events.md) — trigger action parameters and the branch scoping these automations follow
