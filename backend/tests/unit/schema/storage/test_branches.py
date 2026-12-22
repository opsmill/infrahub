from __future__ import annotations

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import GLOBAL_BRANCH_NAME
from infrahub.core.graph import GRAPH_VERSION
from infrahub.core.models import SchemaBranchHash
from infrahub.core.registry import Registry
from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.schema.storage.branches import RegistrySchemaBranches

DEFAULT_HASH = "default-hash"
UNMIGRATED = "unmigrated"


def _registry(hash_by_branch: dict[str, str]) -> Registry:
    registry = Registry()
    registry.default_branch = "main"
    registry.schema = SchemaManager()
    for name, schema_hash in hash_by_branch.items():
        registry.branch[name] = Branch(
            name=name,
            status=BranchStatus.OPEN,
            is_default=name == "main",
            sync_with_git=False,
            schema_hash=SchemaBranchHash(main=schema_hash),
            graph_version=GRAPH_VERSION - 1 if name == UNMIGRATED else GRAPH_VERSION,
        )
        registry.schema.set_schema_branch(name=name, schema=SchemaBranch(cache={}, name=name))
    return registry


def test_in_scope_returns_the_default_branch_first_then_the_migrated_branches_that_own_their_schema() -> None:
    registry = _registry(
        {
            "altered": "altered-hash",
            UNMIGRATED: "unmigrated-hash",
            "same": DEFAULT_HASH,
            "main": DEFAULT_HASH,
            GLOBAL_BRANCH_NAME: "global-hash",
        }
    )

    schema_branches = RegistrySchemaBranches(registry=registry).in_scope()

    assert list(schema_branches) == ["main", "altered"]
    assert schema_branches["altered"] is registry.schema.get_schema_branch(name="altered")
