# SDK Contract (`python_sdk`)

The change is one pull request in [opsmill/infrahub-sdk-python](https://github.com/opsmill/infrahub-sdk-python) on the branch `infrahub-develop`, which ships with the next Infrahub release. That pull request merges first; the Infrahub pull request updates the `python_sdk` pointer after it.

## Methods

`save`, `create`, `update` and `delete` on `InfrahubNode` and `InfrahubNodeSync` take `report_changes: bool = False`. The return type follows the argument through `@overload`:

```python
@overload
async def save(self, ..., *, report_changes: Literal[False] = False) -> None: ...
@overload
async def save(self, ..., *, report_changes: Literal[True]) -> SaveResult: ...
@overload
async def save(self, ..., *, report_changes: bool) -> SaveResult | None: ...
async def save(self, ..., *, report_changes: bool = False) -> SaveResult | None: ...
```

`report_changes` is keyword-only: the `Literal[True]` overload has no default and follows parameters that have one, which Python allows only after `*`. The existing parameters keep their positions. The last line is the implementation signature.

`create` and `update` follow the same overloads with `SaveResult`. `delete` follows them with `DeleteResult`. The synchronous class has the same overloads without `async`. `CoreNode` and `CoreNodeSync` in `infrahub_sdk/protocols_base.py`, the base classes of the generated node protocols, declare the same overloads and the implementation signature with the body `...`. They are plain classes, not `Protocol` classes, so the type checkers require the implementation signature.

## Request

- `report_changes=False`: the same GraphQL document as today.
- `report_changes=True`, on `save`, `create` and `update`: today's selection plus `action` and `affected_nodes { id kind action display_label hfid }`.
- `report_changes=True`, on `delete`: `ok` plus `affected_nodes { id kind action display_label hfid }`.
- The SDK does not read the server version. A server without the fields rejects the request at validation, writes nothing, and the SDK raises the GraphQL error it receives.

## Results

```python
class NodeMutationAction(str, Enum):
    CREATED = "CREATED"
    UPDATED = "UPDATED"
    DELETED = "DELETED"
    UNCHANGED = "UNCHANGED"

class AffectedNode(BaseModel):
    id: str
    kind: str
    action: NodeMutationAction
    display_label: str | None
    hfid: list[str] | None

class MutationResult(BaseModel):
    affected_nodes: list[AffectedNode]

class SaveResult(MutationResult):
    outcome: NodeMutationAction               # CREATED, UPDATED or UNCHANGED

class DeleteResult(MutationResult):
    pass
```

- `outcome` is the payload's `action`.
- When a server returns null for `affected_nodes` with `report_changes=True`, the SDK raises an error instead of reading it as an empty list (research R5). It raises only after it has applied the response as it does today (the node's ID, the client store, the group context), and the message says that the mutation was applied, so a caller that retries `save` updates the node instead of creating it again.
- `save` keeps its steps after the mutation: it updates the group context and the client store, then returns the result.
- `create` and `update` build `SaveResult` in `_process_mutation_result`. `delete` builds `DeleteResult` itself, because the delete payload has no `object` field and `delete` does not call `_process_mutation_result`.
- Deleted nodes are not removed from the client store.

## Batch

`InfrahubBatch.add(task=node.save, node=node, report_changes=True)` passes the argument to each save, and `execute()` yields `(node, SaveResult)` for each task.

## No client setting

The client has no setting that turns the report on for every call.
