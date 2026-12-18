# UI contract: run actions

The GraphQL documents the UI sends, and the text it shows. Text in `{}` is filled in at run time.

## GraphQL

Run a check definition (`entities/checks/api/run-check-definition-from-api.ts`). Defined by #12068 in
`backend/infrahub/graphql/mutations/check_definition.py`.

```graphql
mutation RunCheckDefinition($id: String!, $nodes: [String!]) {
  CoreCheckDefinitionRun(data: { id: $id, nodes: $nodes }, wait_until_completion: false) {
    ok
    task { id }
  }
}
```

- `nodes` is omitted for "All targets" and for a global check.
- Errors: the account lacks create and update on `CoreCheckInstance` for the branch; the definition does not exist;
  the branch refuses writes; on the default branch, the account lacks `edit_default_branch`. The UI shows the
  backend's message.

Definitions that target a node: one static document per kind, same shape, each in its own entity
(`entities/checks/api/get-check-definitions-targeting-node-from-api.ts` for checks).

```graphql
query GetCheckDefinitionsTargetingNode($nodeId: ID!) {
  CoreCheckDefinition {
    edges { node { id display_label targets { node { id display_label members(ids: [$nodeId]) { count } } } } }
  }
}
```

The generator document, `GetGeneratorDefinitionsForNode` in
`entities/generators/api/get-generator-definitions-for-node-from-api.ts`, keeps its current shape on
`CoreGeneratorDefinition`. The kind-count query (`entities/groups/api/get-target-group-kind-counts-from-api.ts`)
takes its operation name from the definition kind, such as `GetTargetGroupKindCountsForCoreCheckDefinition`.

## Check definition page (FR-001 to FR-006)

| Element | Text |
|---|---|
| Button | Run |
| Popover option 1 | All targets — "Run for all members of the target group" |
| Popover option 2 | Selected targets — "Choose specific members of the target group" |
| Submit of Selected targets | Run check |
| Global check | Run (no popover) |
| Disabled tooltip | the permission rule's message (data-model.md, CheckRunPermission) |
| Success notification | Check {definition} started. — link "View task details" |
| Error notification | Could not start check {definition}: {reason} |

The generator definition page keeps its text ("All targets", "Selected targets", "Run Generator", "Generator started
successfully.").

## Node page, Actions menu (FR-007 to FR-014)

| Element | Text |
|---|---|
| Section title | Checks (after Generators) |
| Item | Run {definition} |
| Tooltip, enabled item | Runs {definition} for {node} only, not for every member of {group} |
| Tooltip, disabled item | {node} is not a member of the target group {group} |
| Success notification | Check {definition} started for {node}. — link "View task" |
| Error notification | Could not start check {definition}: {reason} |
| Item when the list fails to load (disabled) | Could not load checks — tooltip "Open the menu again to retry." |

Generator items use the same enabled tooltip with the generator's name (FR-012); their other text stays. When the
list of Generator definitions fails to load, the Generators section shows one disabled item, "Could not load
Generators", with the same tooltip as for checks (FR-012).

## CI Pipeline tab (FR-016 to FR-021)

Labels per scope: [research.md R6](../research.md). The notification of each action names the same scope as its
label, for example "Running all user-defined checks again.".

## Task list (FR-022, FR-023)

See [data-model.md](../data-model.md), Workflow labels.
