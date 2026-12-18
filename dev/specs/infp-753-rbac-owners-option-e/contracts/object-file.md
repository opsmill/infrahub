# Object file contract for owners and sources

The storage option does not change this contract. The key names are proposals. An API review fixes them before the pull request on the Python SDK (FR-028).

Decision of 2026-11-16 ([provisional-decisions.md](../provisional-decisions.md), PD-6): these key names are confirmed. Decision of 2026-12-02: `MetadataNodeInput` of the GraphQL contract has no field `name`.

## Node owners and sources

```yaml
- name: srv-fra-01
  node_metadata:
    owners: [dc-emea, {kind: CoreAccount, hfid: [jdoe]}]
    sources: [cmdb-sync]
```

- `owners` left out: no change. `null`: inherit. `[]`: no owner. A list: own owners.
- `sources` left out: no change. `null` and `[]`: no sources.
- A plain name is an account group.
- An account, or a source of another kind, uses the typed form `{kind, hfid}`, like a reference to a node in another relationship of an object file. As there, `hfid` is a list or, for an HFID with one value, a string (`normalize_kind_hfid_reference` of `python_sdk/infrahub_sdk/spec/object.py`). Decision of 2026-12-02: it replaces the typed form `{kind, name}`.
- A plain name cannot match an account, because the SDK sends it with the kind of an account group (see [What the Python SDK sends](#what-the-python-sdk-sends)).

## Field owners

```yaml
  description:
    value: Spare server
    owners: []                 # no owner
  ip_addresses:
    owners: [network-emea]     # owners of the relationship field, no peers needed
```

- A field can carry owners without a value.
- Not decided: a relationship that holds both references to existing nodes and owners, for example `rack: {data: fra1-r12, owners: [facilities]}`. The earlier draft did not support it.

## Profiles and object templates

```yaml
- profile_name: EMEA servers
  node_metadata:
    owners: [platform-team]         # own owners of the profile
    target_owners: [server-emea]    # owners given to the nodes
    target_sources: [{kind: CoreRepository, hfid: [cmdb-sync]}]   # sources given to the nodes (pull request 4)
  description:
    value: Managed by EMEA
    owners: [network-emea]          # owners given to the field of the nodes
    sources: [{kind: CoreRepository, hfid: [cmdb-sync]}]          # sources given with this value (pull request 4)
```

- `target_owners` is valid only on profiles and object templates. The SDK and Infrahub refuse it on other kinds.
- On a profile or an object template, the owners of a field are the owners that it gives to that field of its nodes.
- Decision of 2026-12-17, for pull request 4: Infrahub refuses a profile as a source in `target_sources` and in the `sources` of a field of a profile or an object template.
- Decision of 2026-12-11, for pull request 4: `target_sources` is valid only on profiles and object templates, as `target_owners`. On a profile or an object template, the `sources` of an attribute or a relationship are the sources that it gives with that value or those peers (provisional PD-21 and PD-22 in [provisional-decisions.md](../provisional-decisions.md)).

## What the Python SDK sends

Decisions of the implementation (tasks T139 and T140):

- The SDK sends the keys inside the `data` input of the upsert mutation of each node, as `node_metadata`.
- Each owner and each source goes as `{kind, hfid}`, with the name as the only value of the HFID. `MetadataNodeInput` has no field `name` (decision of 2026-12-02).
  - A plain name is an account group, so it goes as `{kind: "CoreAccountGroup", hfid: ["dc-emea"]}`.
  - The typed form goes as `{kind: "CoreAccount", hfid: ["jdoe"]}`.
  - The name is the HFID of the node. This works for a kind whose HFID has one value.
  - Before 2026-11-26, this contract said that the SDK sends a plain name as `{name: "dc-emea"}`. From 2026-11-26 to 2026-12-02, it said `{kind, name}`. The SDK change of task T139 must send `{kind, hfid}`.
- The owners of an attribute go next to its value, as `owners`. The owners of a relationship go as `node_metadata.field_owners`, or next to the peers when the server takes the relationship input as an object (T161 to T164). On a profile or an object template, the owners of a field go as `node_metadata.target_field_owners`.
  - Decision of 2026-12-11, for pull request 4: on a profile or an object template, the sources of an attribute or a relationship go as `node_metadata.target_field_sources`.
- A field that has only `owners` sends no value and no peers.
- The SDK refuses these files before the load:
  - `target_owners` on a kind that is not a profile or an object template
  - `target_sources` on a kind that is not a profile or an object template (pull request 4)
  - an unknown key under `node_metadata`
  - an owner that is not a name or `{kind, hfid}`
  - `owners` next to the peers of a relationship
- The SDK does not check `node_metadata` of the peers that an object declares inline for a relationship whose mutation takes the peer fields. This case is not supported.

## Refusals

- An owner that is not valid refuses the whole node, with the errors of the GraphQL contract.
- When the change check refuses a node, the load stops at that node (FR-045).
