"""Schema and fixtures shared by the tests that record display label and HFID template fingerprints."""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING

import pytest
from prefect.client.orchestration import get_client as get_prefect_client

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core.constants import RelationshipCardinality
from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.template_fingerprint.collector import TemplateFingerprintCollector
from infrahub.core.template_fingerprint.repository import TemplateFingerprintRepository
from infrahub.display_labels.tasks import display_labels_setup_jinja2
from infrahub.hfid.tasks import hfid_setup
from infrahub.schema.storage.branches import RegistrySchemaBranches
from infrahub.trigger.constants import TRIGGER_PLACEHOLDER_FIELD
from infrahub.trigger.setup import gather_all_automations
from infrahub.workers.dependencies import build_component
from tests.adapters.cache import MemoryCache
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.component import build_worker_component
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema import save_schema
from tests.helpers.test_app import TestInfrahubApp
from tests.helpers.workflow_override import override_workflow

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Sequence

    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.core.template_fingerprint.models import RecordedFingerprint, TemplateFamily
    from infrahub.database import InfrahubDatabase
    from infrahub.events.models import EventContext
    from infrahub.workflows.models import WorkflowDefinition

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

    @staticmethod
    def context(admin_account: CoreAccount, branch_name: str) -> EventContext:
        branch = registry.get_branch_from_registry(branch=branch_name)
        account = AccountSession(auth_type=AuthType.JWT, authenticated=True, account_id=admin_account.id)
        return InfrahubContext.init(branch=branch, account=account).to_event_context()

    @staticmethod
    def submitted(recorder: WorkflowRecorder, workflow: WorkflowDefinition) -> list[tuple[str, str]]:
        return sorted(
            (call["parameters"]["branch_name"], call["parameters"]["kind"])
            for call in recorder.get_submit_calls_for(workflow)
        )

    @staticmethod
    async def placeholder_automation_names() -> set[str]:
        """Return the names of the automations whose trigger matches the placeholder field."""
        async with get_prefect_client(sync_client=False) as prefect_client:
            automations = await gather_all_automations(client=prefect_client)
        return {
            automation.name
            for automation in automations
            if TRIGGER_PLACEHOLDER_FIELD in automation.trigger.model_dump_json()
        }

    async def run_setup_flows(
        self, admin_account: CoreAccount, dependency_provider: Provider, branches: Sequence[str]
    ) -> WorkflowRecorder:
        """Run the display label then the HFID setup flow for each branch, and return the recorded submissions."""
        with override_workflow(WorkflowRecorder(), dependency_provider=dependency_provider) as recorder:
            for branch_name in branches:
                context = self.context(admin_account, branch_name)
                await display_labels_setup_jinja2(context=context, branch_name=branch_name)
                await hfid_setup(context=context, branch_name=branch_name)
        return recorder
