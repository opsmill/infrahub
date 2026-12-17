from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.branch.data_deleter import BranchDataDeleter
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.initialization import create_branch
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.core.template_fingerprint.models import FingerprintKey, RecordedFingerprint, TemplateFamily
from infrahub.core.template_fingerprint.repository import TemplateFingerprintRepository
from infrahub.display_labels.tasks import display_labels_setup_jinja2
from infrahub.workflows.catalogue import TRIGGER_UPDATE_DISPLAY_LABELS
from tests.helpers.template_fingerprint import OWNER, TemplateSetupTestBase, schema_variant

if TYPE_CHECKING:
    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from tests.adapters.workflow import WorkflowRecorder

LABEL = TemplateFamily.DISPLAY_LABEL_JINJA2
HFID = TemplateFamily.HUMAN_FRIENDLY_ID
BATCH_SIZE = 100


def _record(family: TemplateFamily, branch: str, kind: str, fingerprint: str) -> RecordedFingerprint:
    return RecordedFingerprint(key=FingerprintKey(family=family, branch=branch, kind=kind), fingerprint=fingerprint)


def _deleter(db: InfrahubDatabase) -> BranchDataDeleter:
    return BranchDataDeleter(
        db=db,
        batch_size=BATCH_SIZE,
        schema_change_records=build_schema_change_repository(db=db),
        template_fingerprint_deleter=TemplateFingerprintRepository(db=db),
    )


async def _seed(db: InfrahubDatabase, deleted: str, kept: str) -> TemplateFingerprintRepository:
    repository = TemplateFingerprintRepository(db=db)
    await repository.upsert(
        [
            _record(LABEL, "main", "TestCar", "h-main"),
            _record(LABEL, deleted, "TestCar", "h-deleted"),
            _record(HFID, deleted, "TestPerson", "h-deleted"),
            _record(LABEL, kept, "TestCar", "h-kept"),
            _record(HFID, kept, "TestPerson", "h-kept"),
        ]
    )
    return repository


async def test_delete_removes_only_the_records_of_the_deleted_branch(
    db: InfrahubDatabase, default_branch: Branch
) -> None:
    deleted = await create_branch(branch_name="fp-deleted", db=db)
    await create_branch(branch_name="fp-kept", db=db)
    repository = await _seed(db=db, deleted="fp-deleted", kept="fp-kept")

    await _deleter(db=db).delete(branch=deleted)

    assert await repository.get_by_family(LABEL) == [
        _record(LABEL, "fp-kept", "TestCar", "h-kept"),
        _record(LABEL, "main", "TestCar", "h-main"),
    ]
    assert await repository.get_by_family(HFID) == [_record(HFID, "fp-kept", "TestPerson", "h-kept")]


async def test_resumed_delete_removes_the_records_of_the_branch(db: InfrahubDatabase, default_branch: Branch) -> None:
    deleted = await create_branch(branch_name="fp-interrupted", db=db)
    await create_branch(branch_name="fp-other", db=db)
    repository = await _seed(db=db, deleted="fp-interrupted", kept="fp-other")
    # A delete that stopped after it marked the branch leaves the branch in this status with its data.
    deleted.status = BranchStatus.DELETING
    await deleted.save(db=db)

    await _deleter(db=db).delete(branch=deleted)

    assert await repository.get_by_family(LABEL) == [
        _record(LABEL, "fp-other", "TestCar", "h-kept"),
        _record(LABEL, "main", "TestCar", "h-main"),
    ]
    assert await repository.get_by_family(HFID) == [_record(HFID, "fp-other", "TestPerson", "h-kept")]


class TestCleanupWithSetupFlow(TemplateSetupTestBase):
    """A branch whose display label template differs from the default branch, deleted while workers still run."""

    async def create_recorded_branch(self, db: InfrahubDatabase, admin_account: CoreAccount, branch_name: str) -> None:
        await self.create_branch_with_schema(
            db=db,
            branch_name=branch_name,
            schema=schema_variant(owner_display_label="{{ name__value }} ({{ code__value }})"),
        )
        await display_labels_setup_jinja2(context=self.context(admin_account, branch_name), branch_name=branch_name)

    @staticmethod
    async def delete_branch(db: InfrahubDatabase, branch_name: str) -> None:
        await _deleter(db=db).delete(branch=await Branch.get_by_name(db=db, name=branch_name))

    async def recorded_branches(self, db: InfrahubDatabase) -> set[str]:
        return {branch for family in TemplateFamily for branch, _ in await self.recorded_by_key(db=db, family=family)}

    async def test_setup_started_for_deleted_branch_writes_no_record(
        self, db: InfrahubDatabase, workflow_recorder: WorkflowRecorder, admin_account: CoreAccount
    ) -> None:
        await self.create_recorded_branch(db=db, admin_account=admin_account, branch_name="fp-stale")
        assert "fp-stale" in await self.recorded_branches(db=db)
        await self.delete_branch(db=db, branch_name="fp-stale")
        try:
            assert "fp-stale" in registry.get_altered_schema_branches()
            assert "fp-stale" not in await self.recorded_branches(db=db)
            workflow_recorder.reset()

            await display_labels_setup_jinja2(context=self.context(admin_account, "fp-stale"), branch_name="fp-stale")

            assert workflow_recorder.submit_calls == []
            assert await self.recorded_branches(db=db) == {"main"}
        finally:
            await registry.purge_inactive_branches(db=db)

    async def test_recreated_branch_with_same_template_is_recomputed(
        self, db: InfrahubDatabase, workflow_recorder: WorkflowRecorder, admin_account: CoreAccount
    ) -> None:
        await self.create_recorded_branch(db=db, admin_account=admin_account, branch_name="fp-reused")
        await self.delete_branch(db=db, branch_name="fp-reused")
        await registry.purge_inactive_branches(db=db)
        assert "fp-reused" not in await self.recorded_branches(db=db)
        workflow_recorder.reset()

        await self.create_recorded_branch(db=db, admin_account=admin_account, branch_name="fp-reused")

        assert len(workflow_recorder.submit_calls) == 1
        assert self.submitted(workflow_recorder, TRIGGER_UPDATE_DISPLAY_LABELS) == [("fp-reused", OWNER)]
        assert ("fp-reused", OWNER) in await self.recorded_by_key(db=db, family=LABEL)
