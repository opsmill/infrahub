"""Schema and fixtures shared by the tests that record display label and HFID template fingerprints."""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.constants import RelationshipCardinality
from infrahub.core.initialization import create_branch
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.template_fingerprint.collector import TemplateFingerprintCollector
from infrahub.core.template_fingerprint.repository import TemplateFingerprintRepository
from infrahub.server import app
from tests.helpers.schema import load_schema
from tests.helpers.test_app import TestInfrahubAppWithoutLocalWorkflow

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.template_fingerprint.models import RecordedFingerprint, TemplateFamily
    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices
    from infrahub.services.adapters.workflow.local import WorkflowLocalExecution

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


class TemplateFingerprintTestBase(TestInfrahubAppWithoutLocalWorkflow):
    """Start the application on the Prefect test server and load the test schema on the default branch."""

    @pytest.fixture(scope="class", autouse=True)
    async def service(self, workflow_local: WorkflowLocalExecution, test_client: Any) -> InfrahubServices:
        return app.state.service

    @pytest.fixture(scope="class")
    async def fingerprint_schema(self, db: InfrahubDatabase, default_branch: Branch) -> None:
        await load_schema(db=db, schema=FINGERPRINT_SCHEMA, update_db=True)

    @staticmethod
    async def delete_all_records(db: InfrahubDatabase) -> None:
        await db.execute_query(query="MATCH (f:TemplateFingerprint) DETACH DELETE f")

    @staticmethod
    def collector() -> TemplateFingerprintCollector:
        return TemplateFingerprintCollector(
            schema_manager=registry.schema,
            default_branch=registry.default_branch,
            altered_branches=registry.get_altered_schema_branches(),
        )

    @staticmethod
    async def recorded(db: InfrahubDatabase, family: TemplateFamily) -> list[RecordedFingerprint]:
        return await TemplateFingerprintRepository(db=db).get_by_family(family=family)

    @staticmethod
    async def create_branch_with_schema(db: InfrahubDatabase, branch_name: str, schema: SchemaRoot) -> None:
        await create_branch(branch_name=branch_name, db=db)
        await load_schema(db=db, schema=schema, branch_name=branch_name, update_db=True)
