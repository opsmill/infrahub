"""Schema and fixtures shared by the tests that record display label and HFID template fingerprints."""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING

import pytest

from infrahub.core.constants import RelationshipCardinality
from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.template_fingerprint.collector import TemplateFingerprintCollector
from infrahub.core.template_fingerprint.repository import TemplateFingerprintRepository
from infrahub.schema.storage.branches import RegistrySchemaBranches
from infrahub.workers.dependencies import build_component
from tests.adapters.cache import MemoryCache
from tests.helpers.component import build_worker_component
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema import save_schema
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.template_fingerprint.models import RecordedFingerprint, TemplateFamily
    from infrahub.database import InfrahubDatabase

OWNER = "TestingFpOwner"
DEVICE = "TestingFpDevice"
TAG = "TestingFpTag"

# The device display label reads its owner's name, so each family keeps a peer automation for the owner.
FP_OWNER = NodeSchema(
    name="FpOwner",
    namespace="Testing",
    display_label="{{ name__value }}",
    human_friendly_id=["name__value"],
    attributes=[
        AttributeSchema(name="name", kind="Text", unique=True),
        AttributeSchema(name="code", kind="Text", unique=True),
    ],
)
FP_DEVICE = NodeSchema(
    name="FpDevice",
    namespace="Testing",
    display_label="{{ name__value }} of {{ owner__name__value }}",
    human_friendly_id=["name__value", "owner__name__value"],
    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    relationships=[
        RelationshipSchema(name="owner", peer=OWNER, optional=False, cardinality=RelationshipCardinality.ONE),
    ],
)
FP_TAG = NodeSchema(
    name="FpTag",
    namespace="Testing",
    attributes=[AttributeSchema(name="name", kind="Text")],
)
FINGERPRINT_SCHEMA = SchemaRoot(nodes=[FP_OWNER, FP_DEVICE, FP_TAG])


def schema_variant(owner_display_label: str | None = None, tag_note: bool = False) -> SchemaRoot:
    """Return the test schema with the owner display label replaced, or with an attribute added to the tag."""
    schema = deepcopy(FINGERPRINT_SCHEMA)
    owner, _, tag = schema.nodes
    if owner_display_label is not None:
        owner.display_label = owner_display_label
    if tag_note:
        tag.attributes.append(AttributeSchema(name="note", kind="Text", optional=True))
    return schema


class TemplateFingerprintTestBase(TestInfrahubApp):
    """Start the application on the Prefect test server and load the test schema on the default branch."""

    @pytest.fixture(scope="class", autouse=True)
    async def live_worker(self, db: InfrahubDatabase, dependency_provider: Provider) -> AsyncGenerator[None]:
        """Report one live worker, so a setup flow finds the schema converged on its first check."""
        component = await build_worker_component(db=db, cache=MemoryCache())
        with override_dependency(build_component, lambda: component, dependency_provider=dependency_provider):
            yield

    @pytest.fixture(scope="class")
    async def fingerprint_schema(self, db: InfrahubDatabase, default_branch: Branch) -> None:
        await save_schema(db=db, schema=FINGERPRINT_SCHEMA)

    @staticmethod
    async def delete_all_records(db: InfrahubDatabase) -> None:
        await db.execute_query(query="MATCH (f:TemplateFingerprint) DETACH DELETE f")

    @staticmethod
    def collector() -> TemplateFingerprintCollector:
        return TemplateFingerprintCollector(schema_branches=RegistrySchemaBranches(registry=registry).in_scope())

    @staticmethod
    async def recorded(db: InfrahubDatabase, family: TemplateFamily) -> list[RecordedFingerprint]:
        return await TemplateFingerprintRepository(db=db).get_by_family(family=family)

    @staticmethod
    async def create_branch_with_schema(db: InfrahubDatabase, branch_name: str, schema: SchemaRoot) -> None:
        await create_branch(branch_name=branch_name, db=db)
        await save_schema(db=db, schema=schema, branch_name=branch_name)
