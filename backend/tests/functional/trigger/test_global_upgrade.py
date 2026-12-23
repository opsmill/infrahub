from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from prefect.client.orchestration import get_client as get_prefect_client
from prefect.client.schemas.filters import DeploymentFilter, DeploymentFilterName

from infrahub.core.template_fingerprint.models import (
    FingerprintKey,
    TemplateFamily,
)
from infrahub.core.template_fingerprint.repository import TemplateFingerprintRepository
from infrahub.display_labels.gather import gather_trigger_display_labels_jinja2
from infrahub.display_labels.models import DisplayLabelTriggerDefinition
from infrahub.hfid.gather import gather_trigger_hfid
from infrahub.hfid.models import HFIDTriggerDefinition
from infrahub.trigger.constants import TRIGGER_PLACEHOLDER_FIELD
from infrahub.trigger.models import TriggerType
from infrahub.trigger.setup import gather_all_automations, setup_triggers
from infrahub.trigger.tasks import trigger_configure_all
from infrahub.workflows.catalogue import (
    DISPLAY_LABELS_PROCESS_JINJA2,
    TRIGGER_UPDATE_DISPLAY_LABELS,
    TRIGGER_UPDATE_HFID,
    WORKER_POOLS,
)
from tests.helpers.template_fingerprint import DEVICE, OWNER, TemplateFingerprintTestBase, schema_variant

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Iterable, Sequence

    from fast_depends import Provider

    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from infrahub.trigger.models import TriggerBranchDefinition, TriggerDefinition
    from infrahub.workflows.models import WorkflowDefinition

DIVERGING_BRANCH = "upgrade/b"
UPGRADE_BRANCHES = ["main", "upgrade-a", DIVERGING_BRANCH]
PLACEHOLDER_KINDS = [OWNER, DEVICE]
OUT_OF_SCOPE_KEY = FingerprintKey(family=TemplateFamily.DISPLAY_LABEL_JINJA2, branch="upgrade-gone", kind=OWNER)
HAND_DELETED_KEY = FingerprintKey(family=TemplateFamily.DISPLAY_LABEL_JINJA2, branch="main", kind=OWNER)
HFID_HAND_DELETED_KEY = FingerprintKey(family=TemplateFamily.HUMAN_FRIENDLY_ID, branch="main", kind=DEVICE)


def _in_key_order(records: Iterable[tuple[FingerprintKey, str]]) -> list[tuple[FingerprintKey, str]]:
    return sorted(records, key=lambda record: (record[0].family, record[0].branch, record[0].kind))


def _placeholder(key: FingerprintKey, fingerprint: str) -> TriggerBranchDefinition:
    match key.family:
        case TemplateFamily.DISPLAY_LABEL_JINJA2:
            return DisplayLabelTriggerDefinition.new(
                branch=key.branch,
                node_kind=key.kind,
                target_kind=key.kind,
                template_hash=fingerprint,
                fields=[TRIGGER_PLACEHOLDER_FIELD],
            )
        case TemplateFamily.HUMAN_FRIENDLY_ID:
            return HFIDTriggerDefinition.new(
                branch=key.branch,
                node_kind=key.kind,
                target_kind=key.kind,
                hfid_hash=fingerprint,
                fields=[TRIGGER_PLACEHOLDER_FIELD],
            )


class WorkflowDeployment:
    """Remove the deployment of a workflow from the task manager, so configuring an automation that runs it raises."""

    def __init__(self, workflow: WorkflowDefinition) -> None:
        self._workflow = workflow
        self.removed = False

    async def remove(self) -> None:
        async with get_prefect_client(sync_client=False) as prefect_client:
            deployments = await prefect_client.read_deployments(
                deployment_filter=DeploymentFilter(name=DeploymentFilterName(any_=[self._workflow.name]))
            )
            assert len(deployments) == 1
            await prefect_client.delete_deployment(deployment_id=deployments[0].id)
        self.removed = True

    async def restore(self) -> None:
        async with get_prefect_client(sync_client=False) as prefect_client:
            await self._workflow.save(client=prefect_client, work_pool=WORKER_POOLS[0])
        self.removed = False


class TestGlobalUpgrade(TemplateFingerprintTestBase):
    """Upgrade from a release that kept one placeholder automation per kind and per branch in scope."""

    @pytest.fixture(scope="class")
    async def branches_in_scope(self, db: InfrahubDatabase, fingerprint_schema: None) -> None:
        await self.create_branch_with_schema(db=db, branch_name="upgrade-a", schema=schema_variant(tag_note=True))
        await self.create_branch_with_schema(
            db=db,
            branch_name=DIVERGING_BRANCH,
            schema=schema_variant(owner_display_label="{{ code__value }}", tag_note=True),
        )

    @pytest.fixture
    async def display_labels_deployment(self) -> AsyncGenerator[WorkflowDeployment]:
        deployment = WorkflowDeployment(workflow=DISPLAY_LABELS_PROCESS_JINJA2)
        yield deployment
        if deployment.removed:
            await deployment.restore()

    @pytest.fixture(autouse=True)
    async def records_of_other_kinds(self, db: InfrahubDatabase, branches_in_scope: None) -> None:
        """Record every kind except the kinds whose placeholders a test installs."""
        await self.delete_all_records(db=db)
        collector = self.collector()
        await TemplateFingerprintRepository(db=db).upsert(
            records=[
                record
                for family in TemplateFamily
                for record in collector.collect(family=family).as_records()
                if record.key.kind not in PLACEHOLDER_KINDS
            ]
        )

    def schema_fingerprints(self) -> dict[FingerprintKey, str]:
        collector = self.collector()
        fingerprints = {
            FingerprintKey(family=family, branch=branch, kind=kind): by_kind[kind]
            for family in TemplateFamily
            for branch, by_kind in collector.collect(family=family).by_branch.items()
            for kind in PLACEHOLDER_KINDS
        }
        assert sorted({key.branch for key in fingerprints}) == sorted(UPGRADE_BRANCHES)
        return fingerprints

    async def install_placeholders(self, fingerprints: dict[FingerprintKey, str]) -> None:
        """Configure the automations of both families with the given placeholders, as the previous release did."""
        gathered: dict[TemplateFamily, Sequence[TriggerDefinition]] = {
            TemplateFamily.DISPLAY_LABEL_JINJA2: await gather_trigger_display_labels_jinja2(),
            TemplateFamily.HUMAN_FRIENDLY_ID: await gather_trigger_hfid(),
        }
        async with get_prefect_client(sync_client=False) as prefect_client:
            for family, triggers in gathered.items():
                placeholders = [
                    _placeholder(key=key, fingerprint=fingerprint)
                    for key, fingerprint in fingerprints.items()
                    if key.family == family
                ]
                placeholder_names = {placeholder.generate_name() for placeholder in placeholders}
                others = [trigger for trigger in triggers if trigger.generate_name() not in placeholder_names]
                await setup_triggers(
                    client=prefect_client, triggers=[*others, *placeholders], trigger_type=TriggerType(family.value)
                )

    async def automation_names(self) -> set[str]:
        async with get_prefect_client(sync_client=False) as prefect_client:
            return {automation.name for automation in await gather_all_automations(client=prefect_client)}

    async def recorded_placeholder_kinds(self, db: InfrahubDatabase) -> list[tuple[FingerprintKey, str]]:
        """Every record of the test kinds, duplicates included."""
        records = [record for family in TemplateFamily for record in await self.recorded(db=db, family=family)]
        return _in_key_order(
            (record.key, record.fingerprint) for record in records if record.key.kind in PLACEHOLDER_KINDS
        )

    async def test_interrupted_upgrade_records_each_live_placeholder_and_retry_finishes(
        self,
        db: InfrahubDatabase,
        admin_account: CoreAccount,
        dependency_provider: Provider,
        display_labels_deployment: WorkflowDeployment,
    ) -> None:
        fingerprints = self.schema_fingerprints()
        await self.install_placeholders({**fingerprints, OUT_OF_SCOPE_KEY: "h-out-of-scope"})
        async with get_prefect_client(sync_client=False) as prefect_client:
            hand_deleted = await prefect_client.read_automations_by_name(
                name=_placeholder(key=HAND_DELETED_KEY, fingerprint="").generate_name()
            )
            await prefect_client.delete_automation(automation_id=hand_deleted[0].id)
        live = {key: fingerprint for key, fingerprint in fingerprints.items() if key != HAND_DELETED_KEY}
        placeholder_names = {_placeholder(key=key, fingerprint="").generate_name() for key in live}
        out_of_scope_name = _placeholder(key=OUT_OF_SCOPE_KEY, fingerprint="").generate_name()
        names_before = await self.automation_names()
        assert names_before & (placeholder_names | {out_of_scope_name}) == placeholder_names | {out_of_scope_name}

        await display_labels_deployment.remove()
        with pytest.raises(KeyError, match=rf"^'{DISPLAY_LABELS_PROCESS_JINJA2.name}'$"):
            await trigger_configure_all()
        await display_labels_deployment.restore()

        async with db.start_session() as other_session:
            assert await self.recorded_placeholder_kinds(db=other_session) == _in_key_order(live.items())
        assert await self.automation_names() == names_before

        await trigger_configure_all()

        assert out_of_scope_name not in await self.automation_names()
        assert await self.placeholder_automation_names() == set()
        assert await self.recorded_placeholder_kinds(db=db) == _in_key_order(live.items())

        recorder = await self.run_setup_flows(
            admin_account=admin_account, dependency_provider=dependency_provider, branches=UPGRADE_BRANCHES
        )

        assert len(recorder.submit_calls) == 1
        assert self.submitted(recorder, TRIGGER_UPDATE_DISPLAY_LABELS) == [("main", OWNER)]
        assert await self.recorded_placeholder_kinds(db=db) == _in_key_order(fingerprints.items())

    async def test_setup_flows_record_the_placeholders_they_delete(
        self, db: InfrahubDatabase, admin_account: CoreAccount, dependency_provider: Provider
    ) -> None:
        fingerprints = self.schema_fingerprints()
        await self.install_placeholders(fingerprints)
        hand_deleted_keys = [HAND_DELETED_KEY, HFID_HAND_DELETED_KEY]
        async with get_prefect_client(sync_client=False) as prefect_client:
            for key in hand_deleted_keys:
                hand_deleted = await prefect_client.read_automations_by_name(
                    name=_placeholder(key=key, fingerprint="").generate_name()
                )
                await prefect_client.delete_automation(automation_id=hand_deleted[0].id)
        assert len(await self.placeholder_automation_names()) == len(fingerprints) - len(hand_deleted_keys)

        recorder = await self.run_setup_flows(
            admin_account=admin_account, dependency_provider=dependency_provider, branches=UPGRADE_BRANCHES
        )

        assert await self.placeholder_automation_names() == set()
        assert len(recorder.submit_calls) == 2
        assert self.submitted(recorder, TRIGGER_UPDATE_DISPLAY_LABELS) == [("main", OWNER)]
        assert self.submitted(recorder, TRIGGER_UPDATE_HFID) == [("main", DEVICE)]
        assert await self.recorded_placeholder_kinds(db=db) == _in_key_order(fingerprints.items())
