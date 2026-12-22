from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from prefect.events.schemas.automations import Automation, EventTrigger, Posture
from prefect.events.schemas.events import ResourceSpecification

from infrahub.core.template_fingerprint.models import (
    FingerprintKey,
    RecordedFingerprint,
    TemplateFamily,
)
from infrahub.display_labels.models import DisplayLabelTriggerDefinition
from infrahub.hfid.models import HFIDTriggerDefinition
from infrahub.trigger.constants import TRIGGER_PLACEHOLDER_FIELD
from infrahub.trigger.placeholder_fingerprint_recorder import PlaceholderAutomationParser

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub.trigger.models import TriggerDefinition

DESCRIPTION = "Automation for Trigger TestCar::by::TestCar of type display_label_jinja2 (v1.12.0) | hash:abc123"

IN_SCOPE = {
    TemplateFamily.DISPLAY_LABEL_JINJA2: frozenset({"main", "feature/a-b"}),
    TemplateFamily.HUMAN_FRIENDLY_ID: frozenset({"main"}),
}


def _automation(name: str, fields: list[str], description: str) -> Automation:
    match_related: list[ResourceSpecification] = [
        ResourceSpecification(
            {
                "prefect.resource.role": ["infrahub.node.attribute_update", "infrahub.node.relationship_update"],
                "infrahub.field.name": fields,
            }
        ),
        ResourceSpecification({"prefect.resource.role": "infrahub.branch", "infrahub.resource.label": "!other"}),
    ]
    return Automation(
        id=uuid4(),
        name=name,
        description=description,
        enabled=True,
        trigger=EventTrigger(
            expect={"infrahub.node.updated"},
            match=ResourceSpecification({"infrahub.node.kind": "TestCar"}),
            match_related=match_related,
            posture=Posture.Reactive,
        ),
        actions=[],
    )


@dataclass
class ParseCase:
    name: str
    automation_name: str
    expected: RecordedFingerprint | None
    fields: list[str] = field(default_factory=lambda: [TRIGGER_PLACEHOLDER_FIELD])
    description: str = DESCRIPTION


PARSE_CASES = [
    ParseCase(
        name="other-family-prefix",
        automation_name="computed_attr_jinja2::main::TestCar::by::TestCar",
        expected=None,
    ),
    ParseCase(
        name="family-prefix-without-separator",
        automation_name="display_label_jinja2_extra::main::TestCar::by::TestCar",
        expected=None,
    ),
    ParseCase(
        name="branch-name-with-slash-and-dash",
        automation_name="display_label_jinja2::feature/a-b::TestCar::by::TestCar",
        expected=RecordedFingerprint(
            key=FingerprintKey(family=TemplateFamily.DISPLAY_LABEL_JINJA2, branch="feature/a-b", kind="TestCar"),
            fingerprint="abc123",
        ),
    ),
    ParseCase(
        name="different-kinds-around-by",
        automation_name="display_label_jinja2::main::TestCar::by::TestPerson",
        expected=None,
    ),
    ParseCase(
        name="no-by-segment",
        automation_name="display_label_jinja2::main::TestCar::from::TestCar",
        expected=None,
    ),
    ParseCase(
        name="no-branch-segment",
        automation_name="display_label_jinja2::TestCar::by::TestCar",
        expected=None,
    ),
    ParseCase(
        name="description-without-hash",
        automation_name="display_label_jinja2::main::TestCar::by::TestCar",
        description="Automation for Trigger TestCar::by::TestCar (v1.12.0)",
        expected=None,
    ),
    ParseCase(
        name="description-with-empty-hash",
        automation_name="display_label_jinja2::main::TestCar::by::TestCar",
        description="Automation for Trigger TestCar::by::TestCar (v1.12.0) | hash:",
        expected=None,
    ),
    ParseCase(
        name="branch-not-in-scope",
        automation_name="display_label_jinja2::deleted-branch::TestCar::by::TestCar",
        expected=None,
    ),
    ParseCase(
        name="branch-in-scope-of-the-other-family-only",
        automation_name="human_friendly_id::feature/a-b::TestCar::by::TestCar",
        expected=None,
    ),
    ParseCase(
        name="display-label-placeholder",
        automation_name="display_label_jinja2::main::TestCar::by::TestCar",
        expected=RecordedFingerprint(
            key=FingerprintKey(family=TemplateFamily.DISPLAY_LABEL_JINJA2, branch="main", kind="TestCar"),
            fingerprint="abc123",
        ),
    ),
    ParseCase(
        name="hfid-placeholder",
        automation_name="human_friendly_id::main::TestCar::by::TestCar",
        expected=RecordedFingerprint(
            key=FingerprintKey(family=TemplateFamily.HUMAN_FRIENDLY_ID, branch="main", kind="TestCar"),
            fingerprint="abc123",
        ),
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in PARSE_CASES])
def test_parse(case: ParseCase) -> None:
    automation = _automation(name=case.automation_name, fields=case.fields, description=case.description)

    assert PlaceholderAutomationParser().parse(automation=automation, in_scope=IN_SCOPE) == case.expected


def _automation_from(trigger: TriggerDefinition) -> Automation:
    """Return the automation that the task manager stores for a trigger definition, as the automation setup builds it."""
    return Automation(
        id=uuid4(),
        name=trigger.generate_name(),
        description=trigger.get_description(),
        enabled=True,
        trigger=trigger.trigger.get_prefect(),
        actions=[],
    )


@dataclass
class DefinitionCase:
    name: str
    build: Callable[[], TriggerDefinition]
    expected: RecordedFingerprint | None


DEFINITION_CASES = [
    DefinitionCase(
        name="display-label-placeholder-of-the-default-branch",
        build=lambda: DisplayLabelTriggerDefinition.new(
            branch="main",
            node_kind="TestCar",
            target_kind="TestCar",
            template_hash="h-label",
            fields=[TRIGGER_PLACEHOLDER_FIELD],
            branches_out_of_scope=["feature/a-b"],
        ),
        expected=RecordedFingerprint(
            key=FingerprintKey(family=TemplateFamily.DISPLAY_LABEL_JINJA2, branch="main", kind="TestCar"),
            fingerprint="h-label",
        ),
    ),
    DefinitionCase(
        name="display-label-placeholder-of-a-branch",
        build=lambda: DisplayLabelTriggerDefinition.new(
            branch="feature/a-b",
            node_kind="TestCar",
            target_kind="TestCar",
            template_hash="h-label-branch",
            fields=[TRIGGER_PLACEHOLDER_FIELD],
        ),
        expected=RecordedFingerprint(
            key=FingerprintKey(family=TemplateFamily.DISPLAY_LABEL_JINJA2, branch="feature/a-b", kind="TestCar"),
            fingerprint="h-label-branch",
        ),
    ),
    DefinitionCase(
        name="hfid-placeholder",
        build=lambda: HFIDTriggerDefinition.new(
            branch="main",
            node_kind="TestCar",
            target_kind="TestCar",
            hfid_hash="h-hfid",
            fields=[TRIGGER_PLACEHOLDER_FIELD],
        ),
        expected=RecordedFingerprint(
            key=FingerprintKey(family=TemplateFamily.HUMAN_FRIENDLY_ID, branch="main", kind="TestCar"),
            fingerprint="h-hfid",
        ),
    ),
    DefinitionCase(
        name="display-label-peer-trigger-of-its-own-kind-holds-the-fingerprint",
        build=lambda: DisplayLabelTriggerDefinition.new(
            branch="main",
            node_kind="TestCar",
            target_kind="TestCar",
            template_hash="h-own-peer",
            fields=["name"],
        ),
        expected=RecordedFingerprint(
            key=FingerprintKey(family=TemplateFamily.DISPLAY_LABEL_JINJA2, branch="main", kind="TestCar"),
            fingerprint="h-own-peer",
        ),
    ),
    DefinitionCase(
        name="display-label-peer-trigger",
        build=lambda: DisplayLabelTriggerDefinition.new(
            branch="main",
            node_kind="TestPerson",
            target_kind="TestCar",
            template_hash="h-peer",
            fields=["name"],
        ),
        expected=None,
    ),
]


@pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in DEFINITION_CASES])
def test_parse_automation_built_from_trigger_definition(case: DefinitionCase) -> None:
    automation = _automation_from(case.build())

    assert PlaceholderAutomationParser().parse(automation=automation, in_scope=IN_SCOPE) == case.expected
