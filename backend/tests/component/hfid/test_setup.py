from __future__ import annotations

from typing import TYPE_CHECKING

from prefect.client.orchestration import get_client as get_prefect_client

from infrahub.core import registry
from infrahub.core.template_fingerprint.models import TemplateFamily
from infrahub.display_labels.tasks import display_labels_setup_jinja2
from infrahub.hfid.gather import gather_trigger_hfid
from infrahub.hfid.models import HFIDTriggerDefinition
from infrahub.hfid.tasks import hfid_setup
from infrahub.trigger.constants import TRIGGER_PLACEHOLDER_FIELD
from infrahub.trigger.models import TriggerType
from infrahub.trigger.setup import setup_triggers
from infrahub.workflows.catalogue import TRIGGER_UPDATE_DISPLAY_LABELS, TRIGGER_UPDATE_HFID
from tests.helpers.template_fingerprint import DEVICE, OWNER, TAG, TemplateSetupScenarios, schema_variant

if TYPE_CHECKING:
    from infrahub.core.protocols import CoreAccount
    from infrahub.core.schema import SchemaRoot
    from infrahub.database import InfrahubDatabase
    from infrahub.events.models import EventContext
    from tests.adapters.workflow import WorkflowRecorder


class TestHFIDSetup(TemplateSetupScenarios):
    FAMILY = TemplateFamily.HUMAN_FRIENDLY_ID
    WORKFLOW = TRIGGER_UPDATE_HFID
    CHANGED_KIND = OWNER
    PEER_AUTOMATION = f"human_friendly_id::main::{DEVICE}::by::{OWNER}"
    PLACEHOLDER_AUTOMATION = f"human_friendly_id::main::{OWNER}::by::{OWNER}"
    BRANCH_PREFIX = "hfid"

    async def run_setup(self, context: EventContext, branch_name: str) -> None:
        await hfid_setup(context=context, branch_name=branch_name)

    def changed_schema(self) -> SchemaRoot:
        return schema_variant(owner_hfid=["code__value"])

    async def install_placeholder(self, branch_name: str) -> None:
        definition = registry.schema.get_schema_branch(name=branch_name).hfids.get_node_definition(kind=OWNER)
        placeholder = HFIDTriggerDefinition.new(
            branch=branch_name,
            node_kind=OWNER,
            target_kind=OWNER,
            hfid_hash=definition.get_hash(),
            fields=[TRIGGER_PLACEHOLDER_FIELD],
        )
        peer_triggers = await gather_trigger_hfid()
        async with get_prefect_client(sync_client=False) as prefect_client:
            await setup_triggers(
                client=prefect_client,
                triggers=[*peer_triggers, placeholder],
                trigger_type=TriggerType.HUMAN_FRIENDLY_ID,
            )

    async def test_hfid_added_to_kind_submits_that_kind(
        self, db: InfrahubDatabase, workflow_recorder: WorkflowRecorder, admin_account: CoreAccount
    ) -> None:
        branch_name = "hfid-added"
        await self.create_branch_with_schema(
            db=db, branch_name=branch_name, schema=schema_variant(tag_hfid=["name__value"])
        )
        assert (branch_name, TAG) not in await self.recorded_by_key(db=db, family=self.FAMILY)

        await self.run_setup(context=self.context(admin_account, branch_name), branch_name=branch_name)

        assert len(workflow_recorder.submit_calls) == 1
        assert self.submitted(workflow_recorder, TRIGGER_UPDATE_HFID) == [(branch_name, TAG)]

    async def test_one_update_changing_both_families_submits_once_per_family(
        self, db: InfrahubDatabase, workflow_recorder: WorkflowRecorder, admin_account: CoreAccount
    ) -> None:
        branch_name = "hfid-both"
        schema = schema_variant(owner_display_label="{{ code__value }}", device_hfid=["name__value"])
        await self.create_branch_with_schema(db=db, branch_name=branch_name, schema=schema)
        context = self.context(admin_account, branch_name)

        await display_labels_setup_jinja2(context=context, branch_name=branch_name)
        await hfid_setup(context=context, branch_name=branch_name)

        assert len(workflow_recorder.submit_calls) == 2
        assert self.submitted(workflow_recorder, TRIGGER_UPDATE_DISPLAY_LABELS) == [(branch_name, OWNER)]
        assert self.submitted(workflow_recorder, TRIGGER_UPDATE_HFID) == [(branch_name, DEVICE)]
