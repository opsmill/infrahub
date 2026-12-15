from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch.data_deleter import BranchDataDeleter
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.initialization import create_branch
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.core.template_fingerprint.models import FingerprintKey, RecordedFingerprint, TemplateFamily
from infrahub.core.template_fingerprint.repository import TemplateFingerprintRepository

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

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
