# Display Labels and Human-Friendly IDs

> Part of: `dev/knowledge/backend/` | Related: [mutations.md](mutations.md), [architecture.md](architecture.md), [merge-recompute.md](merge-recompute.md)

Display labels and HFIDs are computed node properties. Display labels use Jinja2 templates; HFIDs use schema path lists.
## Schema Definition

On `BaseNodeSchema`:

- **`display_label`**: Jinja2 template string (e.g., `"{{ name__value }} {{ color__name__value }}"`)
- **`human_friendly_id`**: List of schema paths (e.g., `["name__value", "owner__name__value"]`)
- **`display_labels`** (deprecated): Legacy list format, auto-converted to `display_label` during schema processing

Schema paths use `__` separators: `color__name__value` means "follow the `color` relationship, read the `name` attribute's `value` property."

## Key Classes

### NodePropertyAttribute subclasses

**Location:** `backend/infrahub/core/node/node_property_attribute.py`

- **`DisplayLabel`**: Wraps a Jinja2 `display_label` template
- **`HumanFriendlyIdentifier`**: Wraps an HFID path list

Both provide:

| Method | Purpose |
|--------|---------|
| `analyze_variables()` | Parses template to extract attribute/relationship dependencies |
| `compute(db, node)` | Resolves variables via `node.get_path_value()`, renders template |
| `needs_update(fields)` | Returns True if any dependent field changed |
| `set_value(value, manually_assigned)` | Manual override; skips future `compute()` calls |

### HFID Storage and Indexing

**Location:** `backend/infrahub/core/attribute.py`

HFID values are stored using `IndexedListAttribute`, a subclass of `ListAttributeOptional` that:

- Returns `AttributeDBNodeType.INDEXED` from `get_db_node_type()`, so the `AttributeValue` node gets the `AttributeValueIndexed` label in Neo4j (enabling RANGE/TEXT index lookups)
- Falls back to non-indexed storage (`DEFAULT`) with a warning when the serialized value exceeds `MAX_STRING_LENGTH` (4096 bytes). These oversized HFIDs are still saved but are not retrievable via `get_one_by_hfid`.

`HumanFriendlyIdentifier.compute()` converts all resolved path values to strings via `str()`, so callers, the GraphQL API and the stored value all use `list[str]`.

### HFID Lookup

**Location:** `backend/infrahub/core/manager.py`, `backend/infrahub/core/query/node.py`

`NodeManager.get_one_by_hfid()` uses `NodeGetByHFIDQuery` to match directly on the stored `human_friendly_id` attribute value. The query starts from `AttributeValueIndexed` nodes matching the serialized HFID, traverses back to the owning node, and branch-filters each edge (`IS_PART_OF`, `HAS_ATTRIBUTE`, `HAS_VALUE`). Because the query only matches indexed values, HFIDs exceeding `MAX_STRING_LENGTH` are not searchable.

### Schema Registries

**Location:** `backend/infrahub/core/schema/schema_branch_display.py`, `schema_branch_hfid.py`

Each registry stores per-kind definitions with:

- **`attributes`**: Direct attribute dependencies (e.g., `{"name"}`)
- **`relationships`**: Relationship names referenced (e.g., `{"color"}`)
- **`relationship_fields`**: Map of relationship name to peer attribute names (e.g., `{"color": {"name"}}`)

Registries also maintain **`RelationshipTriggers`** -- inverse mappings for recomputation when a peer's attribute changes.

Registration happens during schema processing: display labels are registered inside `SchemaBranch.validate_display_label()`, and HFIDs are registered via `SchemaBranch.register_human_friendly_id()` (a separate step from `process_human_friendly_id()`, both called from `process_post_validation()`).

## resolve_relationships() and extra_filters

**Location:** `Node.resolve_relationships()` and `Node._collect_extra_filters()` in `backend/infrahub/core/node/__init__.py`

When a node's display label or HFID template references relationship peer attributes (e.g., `color__name__value`), those attributes must be loaded during `Relationship.resolve()`. The `resolve_relationships()` method calls `_collect_extra_filters()`, which reads `relationship_fields` from the registries and builds the filter map. These are then passed as `extra_filters` to each `RelationshipManager.resolve()`.

```
resolve_relationships()
  -> _collect_extra_filters()
       -> read relationship_fields from schema_branch.hfids / schema_branch.display_labels
       -> build extra_filters: {"color": {"name"}, "owner": {"family_name"}}
  -> for each RelationshipManager:
       relm.resolve(db, fields=extra_filters[rel_name])
         -> Relationship.resolve() loads peer with those fields populated
```

### Guard Conditions

In `_collect_extra_filters()`, extra filters are computed for three sources:

```python
if not self._existing or self._human_friendly_id:
    # Fetch HFID-related peer attributes
if not self._existing or self._display_label:
    # Fetch display-label-related peer attributes
if self._existing:
    # Fetch peer attributes needed by Jinja2 computed attribute templates
```

- **New nodes** (`not self._existing`): Always need HFID/display_label extra filters
- **Existing nodes with HFID/display_label set**: Need extra filters for recomputation during updates
- **Existing nodes (updates)**: Always include peer attributes needed by Jinja2 computed attribute templates (via `computed_attributes.get_registered_jinja2_node`)

## Lifecycle

### Create

1. `Node.new()` -> `_process_fields()` -> `_process_fields_relationships()` (creates RelationshipManagers)
2. `Node.save()` -> `resolve_relationships()` (loads peers with extra_filters) -> `_create()`
3. `_create()` -> `add_human_friendly_id()` / `add_display_label()` (compute and persist)

**Note:** `NodeCreateAllQuery` (`core/query/node.py`) routes HFID and display_label attributes based on their `get_db_node_type()`. The `IndexedListAttribute` used for HFID returns `INDEXED` when within size limits, so the value lands in the `attributes_indexed` bucket and gets the `AttributeValueIndexed` label. Oversized values fall back to `DEFAULT` (no index).

### Update

1. `Node.load()` receives `human_friendly_id` and `display_label` kwargs, wraps them in property objects
2. `Node.save()` -> `resolve_relationships()` (extra_filters gated by `self._human_friendly_id` / `self._display_label` for those sources, plus always-on computed attribute extra filters via `computed_attributes.get_registered_jinja2_node`)
3. `_update()` checks `needs_update(fields)` for each property; recomputes and persists if needed

### Query-Time Resolution (`get_display_label`)

`Node.get_display_label(db)` returns the display label for a node during GraphQL queries. It distinguishes between saved and virtual nodes:

1. **Stored value exists** (`_display_label` set with a non-empty value): return it directly.
2. **Stored attribute is empty** (`_display_label` set but value is null): return `""`. The async backfill workflow is responsible for populating stored values after schema changes. Computing on the fly here would cause the backfill to detect no difference and skip the update.
3. **No `display_label` template** in schema: return `repr(self)`.
4. **No stored attribute at all** (virtual nodes like IPAM available nodes that are never saved): compute on the fly using `DisplayLabel.compute()`.

### Bulk Reads of Stored Labels

Loading node objects to read their labels costs about a millisecond of CPU per node, so code that needs the labels of many nodes reads the stored attributes instead, through `NodeManager.get_stored_labels()` (`core/manager.py`). It runs `NodeListGetStoredLabelsQuery` (`core/query/node.py`) in batches of `query_size_limit` ids and reads only the requested label attributes (`display_label`, `human_friendly_id` or both). Each node active on the branch comes back as a `NodeStoredLabels` with its kind and its stored values; an empty value, including the `NULL_VALUE` sentinel an unset label stores, reads as `None`, because whether it means empty or must be computed depends on the schema. A caller takes a non-`None` value as the node's label and loads the node for the rest.

### Async Backfill After Schema Changes

When a schema is updated to add or change a `display_label` or a `human_friendly_id`, the async Prefect workflow chain updates existing nodes:

```
SchemaUpdatedEvent
  -> display_labels_setup_jinja2 / hfid_setup (configures the peer automations, compares template fingerprints with the recorded ones)
  -> trigger_update_display_labels / trigger_update_hfid (pages through all node ids of the kind in uuid order, at the client's pagination size, never below one submission chunk)
  -> process_display_label / process_hfid (one flow per submission chunk: queries the chunk via GraphQL, renders the values, bulk-writes changed ones)
```

Each chunk runs as a coalesced pass (`object_ids`, origin `recompute`), the same shape as the merge and rebase recompute. One flow per node would cost a Prefect submission and a flow run for every node, even when every value is already current, as after a merge that carried the recomputed values. The trigger definitions and gathering logic live in `backend/infrahub/display_labels/` and `backend/infrahub/hfid/`.

#### Template fingerprints decide which kinds are recomputed

The setup flows decide a whole-kind recompute from `TemplateFingerprint` vertices. Each vertex holds `family` (`display_label_jinja2` or `human_friendly_id`), `branch`, `kind` and `fingerprint`, the `get_hash()` of the kind's template on that branch. The task manager holds automations only for templates that read a peer node; a template that reads only its own node is computed when the node is saved and has no automation.

Each setup flow builds a `TemplateFamilyReconciler` (`trigger/template_family_reconciler.py`) for its family and runs it. The component holds the family's `configure-action-rules-<family>` lock (namespace `trigger-rules`) from the placeholder copy until the records are written, so two runs never act on the same records. Under the lock it:

1. Collects the schema fingerprints of the default branch and of every branch that owns its schema (`core/template_fingerprint/collector.py`).
2. Carries over the fingerprint of every placeholder automation of the family that the task manager holds, for the default branch and the branches that own their schema (see below). The records are written before the automation setup deletes the placeholders.
3. Compares the schema fingerprints with the recorded ones (`core/template_fingerprint/planner.py`).
4. Writes a pending record, with an empty fingerprint, for each kind of the plan that has no record. An upgrade that runs before the recompute then finds a record and does not take the hash of the automation written in step 5 for an applied template; the next run compares the empty fingerprint with the schema and submits the recompute.
5. Configures the peer automations with `setup_triggers`.
6. Deletes the records of kinds that have no template in the schema of their branch, including every record of a branch that no longer owns its schema.
7. Submits one recompute per kind of the event branch whose fingerprint changed. On a branch other than the default branch, a template identical to the default branch template is recorded without a recompute.
8. Writes the records after the submissions, so a submission that raises leaves the records unchanged and the next run submits again.

A `BranchDeletedEvent`, or an event branch that does not own its schema, submits nothing and records no fingerprint of its own; step 2 still runs and can record carried-over fingerprints. `FamilyTriggerConfigurer` (`trigger/family_trigger_configurer.py`) configures the automations, `SchemaFingerprintReader` (`core/template_fingerprint/schema_reader.py`) collects the fingerprints of the branches in scope at call time, `TemplateFingerprintRefresher` (`core/template_fingerprint/refresher.py`) deletes, submits and records, and `TemplateFingerprintRepository` holds the queries. The planner unit tests cover the decision cases. The unit tests of `TemplateFamilyReconciler` (`tests/unit/trigger/test_template_family_reconciler.py`) cover what the component adds: the branch deleted flag, the placeholder copy before the automation setup and the plan, the pending records, the family lock around every step and a failed submission. `tests/functional/trigger/test_global_upgrade.py` runs both setup flows against the database and the task manager.

On the first start of an instance, `TaskManagerInitializer` (`services/adapters/workflow/initializer.py`) runs `TemplateFingerprintSeeder` (`core/template_fingerprint/seeder.py`) under both family locks. The seeder writes the missing records without submitting a recompute, so a first start does not recompute every kind.

Releases before these records kept the fingerprint in the description (`| hash: <fingerprint>`) of a placeholder automation named `<family>::<branch>::<kind>::by::<kind>`, whose trigger matched only the `_trigger_placeholder` field. For a template that reads a peer of its own kind, the peer automation has the same name and holds the same hash, and those releases could overwrite the placeholder with it, so the recorder reads the fingerprint from either. `PlaceholderFingerprintRecorder` (`trigger/placeholder_fingerprint_recorder.py`) writes such a fingerprint as a record when none exists, so an upgrade with an unchanged schema submits no recompute. `trigger_configure_all` runs it on every automation in the task manager, under both family locks, and commits the records before it deletes any automation; a setup flow runs it on the automations of its family before its automation setup. Before it collects the fingerprints, `trigger_configure_all` loads the stored schema of every migrated branch that owns its schema (`schema/storage/loader.py`). A branch waiting for its upgrade rebase is left out, so no record is written for it, and its next setup run recomputes every kind whose template differs from the default branch.

`BranchDataDeleter` deletes the records of a branch with the branch's other data, and the repository writes a record only when a `Branch` vertex of that name exists and is not being deleted, so a setup run with a stale registry cannot write records for a deleted branch.

A node whose display label template raises while rendering keeps its stored label and logs a warning; the rest of its flow's nodes are still written.

A branch merge or rebase refreshes display labels and human-friendly ids through the coalesced recompute of the changed nodes rather than this whole-kind chain. See [merge-recompute.md](merge-recompute.md).

### Manual Override

`set_display_label(value)` and `set_human_friendly_id(value)` set `manually_assigned=True`, which causes `compute()` to no-op on future calls.

### Value Normalization (HFID Round-Trip)

For attribute kinds whose accepted input form differs from their normalized storage form, `BaseAttribute.__init__()` calls `_normalize_value()` after `validate()` so `attr.value` always matches what `serialize_value()` writes to the DB. Without this, HFID compute (which reads `attr.value` *before* serialization) would emit the raw input while the DB stored the normalized form, breaking `get_one_by_hfid()` round-trips.

| Kind | Normalized form |
|------|-----------------|
| `IPHost` | `ipaddress.ip_interface(value).with_prefixlen` (e.g. `192.0.2.1` → `192.0.2.1/32`) |
| `IPNetwork` | `ipaddress.ip_network(value).with_prefixlen` (e.g. `2001:db8:0:0::/32` → `2001:db8::/32`) |
| `IPAddress` | `str(ipaddress.ip_address(value))` (e.g. `2001:0DB8::0001` → `2001:db8::1`); a prefix or netmask is rejected, not normalized |
| `MacAddress` | `netaddr.EUI(addr=value).format(dialect=netaddr.mac_unix_expanded).upper()` (e.g. `aa-bb-cc-dd-ee-ff` → `AA:BB:CC:DD:EE:FF`) |

`_normalize_value()` is a separate hook from `serialize_value()`. The latter is also used by `HashedPassword` (destructive hash), `ListAttribute`/`JSONAttribute` (type-changing JSON dump), and the base class (Enum unwrap) — transforms that cannot run on `attr.value` itself. For kinds that need input-time normalization, `serialize_value()` delegates to `_normalize_value(self.value)` so the normalized form has a single source of truth per class. When adding a new kind that needs input-time normalization, override `_normalize_value()` (not `serialize_value`).

`_normalize_value()` is a `classmethod` so a value can be checked without building an attribute instance. `AttributeKindUpdateValidatorQuery` relies on that to enforce canonicality when an attribute's kind changes: a kind change runs no data migration over the stored values, so a value that parses under the new kind but is not already in its canonical form would survive un-rewritten and then miss every `__value` filter and uniqueness comparison. The check is unconditional — kinds that do not normalize inherit the identity `_normalize_value()`, so it is a no-op for them and a newly added normalizing kind is covered without touching the validator.

A kind change into a normalizing kind is allowed only when the existing values are already canonical. Converting `Text` → `MacAddress` over `aa-bb-cc-dd-ee-ff` is refused, and `IPAddress` ↔ `IPHost` is refused in both directions because neither side's stored form is canonical for the other.


## Hierarchical Relationships and Inline Fragments

When a display label, HFID, or computed attribute template references an attribute through a hierarchical relationship (e.g., `parent__name__value`), the GraphQL query must use an **inline fragment** to access attributes that exist on the concrete peer type but not on the hierarchical generic.

**Why:** A hierarchical relationship's GraphQL type resolves to the generic (e.g., `LocationGeneric`), not the concrete peer (e.g., `LocationSite`). Attributes defined only on the concrete type are not queryable directly — they require `... on LocationSite { name { value } }`.

**Condition:** `relationship.hierarchical and relationship.peer != relationship.hierarchical`

This logic lives in the `query_fields` property of all three GraphQL model classes:

- `ComputedAttrJinja2GraphQL` in `computed_attribute/models.py`
- `DisplayLabelJinja2GraphQL` in `display_labels/models.py`
- `HFIDGraphQL` in `hfid/models.py`

Example generated query structure:

```graphql
# Without hierarchy (peer == type):
parent { node { name { value } } }

# With hierarchy (peer != generic):
parent { node { ... on LocationSite { name { value } } } }
```

## Key Files

| File | What |
|------|------|
| `core/attribute.py` | `IndexedListAttribute` (HFID storage with indexing and size fallback) |
| `core/node/node_property_attribute.py` | `DisplayLabel`, `HumanFriendlyIdentifier` classes |
| `core/node/__init__.py` | `resolve_relationships()`, `_collect_extra_filters()`, `add_display_label()`, `_update()` |
| `core/query/node.py` | `NodeGetByHFIDQuery` (branch-aware HFID lookup), `NodeListGetStoredLabelsQuery` (bulk read of stored labels) |
| `core/manager.py` | `NodeManager.get_one_by_hfid()` (uses `NodeGetByHFIDQuery`), `NodeManager.get_stored_labels()` (batched stored-label read) |
| `core/schema/schema_branch_display.py` | `DisplayLabels` registry, `TemplateLabel` |
| `core/schema/schema_branch_hfid.py` | `HFIDs` registry, `HFIDDefinition` |
| `core/schema/schema_branch.py` | `validate_display_label()`, `process_human_friendly_id()` |
| `core/schema/basenode_schema.py` | `SchemaAttributePath` (parsed template variables) |
| `display_labels/models.py` | `DisplayLabelJinja2GraphQL` (GraphQL query generation) |
| `hfid/models.py` | `HFIDGraphQL` (GraphQL query generation) |
| `computed_attribute/models.py` | `ComputedAttrJinja2GraphQL` (GraphQL query generation) |
| `graphql/mutations/display_label.py` | Manual display_label override mutation |
