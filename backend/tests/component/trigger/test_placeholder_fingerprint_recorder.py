from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import uuid4

from prefect.events.schemas.automations import Automation

from infrahub.core.initialization import create_branch
from infrahub.core.template_fingerprint.models import (
    FingerprintKey,
    RecordedFingerprint,
    SchemaFingerprints,
    TemplateFamily,
)
from infrahub.core.template_fingerprint.repository import TemplateFingerprintRepository
from infrahub.display_labels.models import DisplayLabelTriggerDefinition
from infrahub.hfid.models import HFIDTriggerDefinition
from infrahub.trigger.constants import TRIGGER_PLACEHOLDER_FIELD
from infrahub.trigger.placeholder_fingerprint_recorder import (
    PlaceholderAutomationParser,
    PlaceholderFingerprintRecorder,
)

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase
    from infrahub.trigger.models import TriggerBranchDefinition

BRANCH = "feature/a-b"
SCHEMAS = [
    SchemaFingerprints(family=TemplateFamily.DISPLAY_LABEL_JINJA2, by_branch={"main": {}, BRANCH: {}}),
    SchemaFingerprints(family=TemplateFamily.HUMAN_FRIENDLY_ID, by_branch={"main": {}}),
]


def _automation(trigger: TriggerBranchDefinition) -> Automation:
    return Automation(
        id=uuid4(),
        name=trigger.generate_name(),
        description=trigger.get_description(),
        enabled=True,
        trigger=trigger.trigger.get_prefect(),
        actions=[],
    )


def _record(family: TemplateFamily, branch: str, kind: str, fingerprint: str) -> RecordedFingerprint:
    return RecordedFingerprint(key=FingerprintKey(family=family, branch=branch, kind=kind), fingerprint=fingerprint)


async def test_record_missing_creates_missing_records_once(db: InfrahubDatabase, default_branch: Branch) -> None:
    await create_branch(branch_name=BRANCH, db=db)
    repository = TemplateFingerprintRepository(db=db)
    await repository.upsert([_record(TemplateFamily.HUMAN_FRIENDLY_ID, "main", "TestCar", "h-recorded")])
    automations = [
        _automation(
            DisplayLabelTriggerDefinition.new(
                branch="main",
                node_kind="TestCar",
                target_kind="TestCar",
                template_hash="h-label-main",
                fields=[TRIGGER_PLACEHOLDER_FIELD],
            )
        ),
        _automation(
            DisplayLabelTriggerDefinition.new(
                branch=BRANCH,
                node_kind="TestCar",
                target_kind="TestCar",
                template_hash="h-label-branch",
                fields=[TRIGGER_PLACEHOLDER_FIELD],
            )
        ),
        _automation(
            HFIDTriggerDefinition.new(
                branch="main",
                node_kind="TestCar",
                target_kind="TestCar",
                hfid_hash="h-placeholder",
                fields=[TRIGGER_PLACEHOLDER_FIELD],
            )
        ),
        _automation(
            HFIDTriggerDefinition.new(
                branch=BRANCH,
                node_kind="TestCar",
                target_kind="TestCar",
                hfid_hash="h-hfid-branch",
                fields=[TRIGGER_PLACEHOLDER_FIELD],
            )
        ),
        _automation(
            DisplayLabelTriggerDefinition.new(
                branch="main",
                node_kind="TestPerson",
                target_kind="TestPerson",
                template_hash="h-peer",
                fields=["name"],
            )
        ),
    ]

    recorder = PlaceholderFingerprintRecorder(repository=repository, parser=PlaceholderAutomationParser())

    assert await recorder.record_missing(automations=automations, schemas=SCHEMAS) == 2
    assert await recorder.record_missing(automations=automations, schemas=SCHEMAS) == 0

    assert await repository.get_by_family(TemplateFamily.DISPLAY_LABEL_JINJA2) == [
        _record(TemplateFamily.DISPLAY_LABEL_JINJA2, BRANCH, "TestCar", "h-label-branch"),
        _record(TemplateFamily.DISPLAY_LABEL_JINJA2, "main", "TestCar", "h-label-main"),
    ]
    assert await repository.get_by_family(TemplateFamily.HUMAN_FRIENDLY_ID) == [
        _record(TemplateFamily.HUMAN_FRIENDLY_ID, "main", "TestCar", "h-recorded")
    ]
