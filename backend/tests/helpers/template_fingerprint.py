"""Schema, fixtures and shared scenarios for the tests that record display label and HFID template fingerprints."""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, ClassVar

import pytest
from prefect.client.orchestration import get_client as get_prefect_client

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.context import InfrahubContext
from infrahub.core import registry
from infrahub.core.constants import RelationshipCardinality
from infrahub.core.initialization import create_branch
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.template_fingerprint.collector import TemplateFingerprintCollector
from infrahub.core.template_fingerprint.models import FingerprintKey, RecordedFingerprint, TemplateFamily
from infrahub.core.template_fingerprint.repository import TemplateFingerprintRepository
from infrahub.display_labels.tasks import display_labels_setup_jinja2
from infrahub.hfid.tasks import hfid_setup
from infrahub.trigger.constants import TRIGGER_PLACEHOLDER_FIELD
from infrahub.trigger.setup import gather_all_automations
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.schema import load_schema
from tests.helpers.test_app import TestInfrahubApp
from tests.helpers.workflow_override import override_workflow

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Sequence
    from typing import Any

    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from infrahub.events.models import EventContext
    from infrahub.services import InfrahubServices
    from infrahub.workflows.constants import WorkflowPriority
    from infrahub.workflows.models import WorkflowDefinition, WorkflowInfo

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


def schema_variant(
    owner_display_label: str | None = None,
    owner_hfid: list[str] | None = None,
    device_hfid: list[str] | None = None,
    tag_hfid: list[str] | None = None,
    tag_note: bool = False,
) -> SchemaRoot:
    """Return the test schema with the given templates replaced, or with an attribute added to the tag."""
    schema = deepcopy(FINGERPRINT_SCHEMA)
    owner, device, tag = schema.nodes
    if owner_display_label is not None:
        owner.display_label = owner_display_label
    if owner_hfid is not None:
        owner.human_friendly_id = owner_hfid
    if device_hfid is not None:
        device.human_friendly_id = device_hfid
    if tag_hfid is not None:
        tag.human_friendly_id = tag_hfid
    if tag_note:
        tag.attributes.append(AttributeSchema(name="note", kind="Text", optional=True))
    return schema


class TemplateFingerprintTestBase(TestInfrahubApp):
    """Start the application on the Prefect test server and load the test schema on the default branch."""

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
    async def recorded_by_key(db: InfrahubDatabase, family: TemplateFamily) -> dict[tuple[str, str], str]:
        records = await TemplateFingerprintRepository(db=db).get_by_family(family=family)
        by_key = {(record.key.branch, record.key.kind): record.fingerprint for record in records}
        assert len(by_key) == len(records)
        return by_key

    @staticmethod
    async def record(db: InfrahubDatabase, family: TemplateFamily, branch: str, kind: str, fingerprint: str) -> None:
        await TemplateFingerprintRepository(db=db).upsert(
            records=[
                RecordedFingerprint(
                    key=FingerprintKey(family=family, branch=branch, kind=kind), fingerprint=fingerprint
                )
            ]
        )

    @staticmethod
    async def create_branch_with_schema(db: InfrahubDatabase, branch_name: str, schema: SchemaRoot) -> None:
        await create_branch(branch_name=branch_name, db=db)
        await load_schema(db=db, schema=schema, branch_name=branch_name, update_db=True)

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
    async def automation_triggers(prefix: str) -> dict[str, str]:
        """Return the serialized trigger of each automation whose name starts with the prefix, by automation name."""
        async with get_prefect_client(sync_client=False) as prefect_client:
            automations = await gather_all_automations(client=prefect_client)
        return {
            automation.name: automation.trigger.model_dump_json()
            for automation in automations
            if automation.name.startswith(prefix)
        }

    async def placeholder_automation_names(self) -> set[str]:
        """Return the names of the automations whose trigger matches the placeholder field."""
        return {
            name
            for name, trigger in (await self.automation_triggers(prefix="")).items()
            if TRIGGER_PLACEHOLDER_FIELD in trigger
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


class FailingWorkflow(WorkflowRecorder):
    """Record the calls like its parent, and raise on every submission of one workflow."""

    def __init__(self, failing: WorkflowDefinition) -> None:
        super().__init__()
        self.failing = failing

    async def submit_workflow(
        self,
        workflow: WorkflowDefinition,
        context: InfrahubContext | EventContext | None = None,
        parameters: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        priority: WorkflowPriority | None = None,
    ) -> WorkflowInfo:
        info = await super().submit_workflow(
            workflow=workflow, context=context, parameters=parameters, tags=tags, priority=priority
        )
        if workflow == self.failing:
            raise RuntimeError("submission refused")
        return info


class TemplateSetupTestBase(TemplateFingerprintTestBase):
    """Record every workflow submission, and start each test with the records a completed setup run leaves.

    Every test starts with one record per kind on the default branch and on every branch in scope, matching the
    schema.
    """

    @pytest.fixture(scope="class", autouse=True)
    async def workflow_recorder(
        self, service: InfrahubServices, dependency_provider: Provider
    ) -> AsyncGenerator[WorkflowRecorder]:
        with override_workflow(WorkflowRecorder(), dependency_provider=dependency_provider) as recorder:
            yield recorder

    @pytest.fixture(autouse=True)
    async def recorded_current_schema(
        self, db: InfrahubDatabase, fingerprint_schema: None, workflow_recorder: WorkflowRecorder
    ) -> None:
        await self.delete_all_records(db=db)
        collector = self.collector()
        await TemplateFingerprintRepository(db=db).upsert(
            records=[record for family in TemplateFamily for record in collector.collect(family=family).as_records()]
        )
        workflow_recorder.reset()


class TemplateSetupScenarios(TemplateSetupTestBase):
    """Scenarios that both setup flows must satisfy; a subclass names the family and runs its flow."""

    FAMILY: ClassVar[TemplateFamily]
    WORKFLOW: ClassVar[WorkflowDefinition]
    # The kind whose template the changed schema changes, and the automations the family keeps and removes.
    CHANGED_KIND: ClassVar[str]
    PEER_AUTOMATION: ClassVar[str]
    PLACEHOLDER_AUTOMATION: ClassVar[str]
    # Both families run in one database, so each names its own branches.
    BRANCH_PREFIX: ClassVar[str]

    async def run_setup(self, context: EventContext, branch_name: str) -> None:
        raise NotImplementedError

    def changed_schema(self) -> SchemaRoot:
        raise NotImplementedError

    async def install_placeholder(self, branch_name: str) -> None:
        """Configure the peer automations of the family and the placeholder automation of the previous release."""
        raise NotImplementedError

    async def test_unchanged_schema_submits_nothing(
        self, db: InfrahubDatabase, workflow_recorder: WorkflowRecorder, admin_account: CoreAccount
    ) -> None:
        before = await self.recorded_by_key(db=db, family=self.FAMILY)
        assert ("main", self.CHANGED_KIND) in before

        await self.run_setup(context=self.context(admin_account, "main"), branch_name="main")

        assert workflow_recorder.submit_calls == []
        assert await self.recorded_by_key(db=db, family=self.FAMILY) == before

    async def test_default_branch_change_submits_kind_and_records_it(
        self, db: InfrahubDatabase, workflow_recorder: WorkflowRecorder, admin_account: CoreAccount
    ) -> None:
        before = await self.recorded_by_key(db=db, family=self.FAMILY)
        await load_schema(db=db, schema=self.changed_schema(), update_db=True)
        try:
            expected = self.collector().collect(family=self.FAMILY).by_branch["main"][self.CHANGED_KIND]
            assert expected != before["main", self.CHANGED_KIND]

            await self.run_setup(context=self.context(admin_account, "main"), branch_name="main")

            assert self.submitted(workflow_recorder, self.WORKFLOW) == [("main", self.CHANGED_KIND)]
            assert await self.recorded_by_key(db=db, family=self.FAMILY) == {
                **before,
                ("main", self.CHANGED_KIND): expected,
            }
        finally:
            await load_schema(db=db, schema=FINGERPRINT_SCHEMA, update_db=True)

    async def test_second_run_for_same_change_submits_nothing(
        self, db: InfrahubDatabase, workflow_recorder: WorkflowRecorder, admin_account: CoreAccount
    ) -> None:
        await self.record(db=db, family=self.FAMILY, branch="main", kind=OWNER, fingerprint="older-template")

        await self.run_setup(context=self.context(admin_account, "main"), branch_name="main")
        await self.run_setup(context=self.context(admin_account, "main"), branch_name="main")

        assert self.submitted(workflow_recorder, self.WORKFLOW) == [("main", OWNER)]

    async def test_branch_identical_to_default_records_without_submitting(
        self, db: InfrahubDatabase, workflow_recorder: WorkflowRecorder, admin_account: CoreAccount
    ) -> None:
        branch_name = f"{self.BRANCH_PREFIX}-identical"
        await self.create_branch_with_schema(db=db, branch_name=branch_name, schema=schema_variant(tag_note=True))
        assert branch_name not in {branch for branch, _ in await self.recorded_by_key(db=db, family=self.FAMILY)}

        await self.run_setup(context=self.context(admin_account, branch_name), branch_name=branch_name)

        assert workflow_recorder.submit_calls == []
        recorded = await self.recorded_by_key(db=db, family=self.FAMILY)
        assert {kind for branch, kind in recorded if branch == branch_name} == {
            kind for branch, kind in recorded if branch == "main"
        }
        assert recorded[branch_name, OWNER] == recorded["main", OWNER]
        assert recorded[branch_name, DEVICE] == recorded["main", DEVICE]

    async def test_branch_different_from_default_submits_on_that_branch_only(
        self, db: InfrahubDatabase, workflow_recorder: WorkflowRecorder, admin_account: CoreAccount
    ) -> None:
        branch_name = f"{self.BRANCH_PREFIX}-diverging"
        await self.create_branch_with_schema(db=db, branch_name=branch_name, schema=self.changed_schema())
        main_before = (await self.recorded_by_key(db=db, family=self.FAMILY))["main", self.CHANGED_KIND]

        await self.run_setup(context=self.context(admin_account, branch_name), branch_name=branch_name)

        assert len(workflow_recorder.submit_calls) == 1
        assert self.submitted(workflow_recorder, self.WORKFLOW) == [(branch_name, self.CHANGED_KIND)]
        recorded = await self.recorded_by_key(db=db, family=self.FAMILY)
        assert recorded["main", self.CHANGED_KIND] == main_before
        assert recorded[branch_name, self.CHANGED_KIND] != main_before

    async def test_failed_submission_keeps_record_and_next_run_submits_again(
        self,
        db: InfrahubDatabase,
        workflow_recorder: WorkflowRecorder,
        admin_account: CoreAccount,
        dependency_provider: Provider,
    ) -> None:
        await self.record(db=db, family=self.FAMILY, branch="main", kind=OWNER, fingerprint="older-template")

        with (
            override_workflow(
                FailingWorkflow(failing=self.WORKFLOW), dependency_provider=dependency_provider
            ) as failing,
            pytest.raises(RuntimeError, match=r"^submission refused$"),
        ):
            await self.run_setup(context=self.context(admin_account, "main"), branch_name="main")

        assert self.submitted(failing, self.WORKFLOW) == [("main", OWNER)]
        assert (await self.recorded_by_key(db=db, family=self.FAMILY))["main", OWNER] == "older-template"

        await self.run_setup(context=self.context(admin_account, "main"), branch_name="main")

        assert self.submitted(workflow_recorder, self.WORKFLOW) == [("main", OWNER)]
        assert (await self.recorded_by_key(db=db, family=self.FAMILY))["main", OWNER] != "older-template"

    async def test_removed_kind_record_deleted_without_submission(
        self, db: InfrahubDatabase, workflow_recorder: WorkflowRecorder, admin_account: CoreAccount
    ) -> None:
        before = await self.recorded_by_key(db=db, family=self.FAMILY)
        await self.record(db=db, family=self.FAMILY, branch="main", kind="TestingFpGone", fingerprint="gone")

        await self.run_setup(context=self.context(admin_account, "main"), branch_name="main")

        assert workflow_recorder.submit_calls == []
        assert await self.recorded_by_key(db=db, family=self.FAMILY) == before

    async def test_setup_removes_placeholder_and_keeps_peer_automation(
        self, db: InfrahubDatabase, workflow_recorder: WorkflowRecorder, admin_account: CoreAccount
    ) -> None:
        await self.install_placeholder(branch_name="main")
        prefix = f"{self.FAMILY.value}::main::"
        before = await self.automation_triggers(prefix)
        assert TRIGGER_PLACEHOLDER_FIELD in before[self.PLACEHOLDER_AUTOMATION]

        await self.run_setup(context=self.context(admin_account, "main"), branch_name="main")

        after = await self.automation_triggers(prefix)
        assert {name for name, trigger in after.items() if TRIGGER_PLACEHOLDER_FIELD in trigger} == set()
        assert set(after) == set(before) - {self.PLACEHOLDER_AUTOMATION}
        assert self.PEER_AUTOMATION in after
        assert workflow_recorder.submit_calls == []
