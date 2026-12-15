from __future__ import annotations

import pytest

from infrahub.core.schema.manager import SchemaManager
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema.schema_branch_display import DisplayLabels, TemplateLabel
from infrahub.core.schema.schema_branch_display import RelationshipIdentifier as LabelRelationshipIdentifier
from infrahub.core.schema.schema_branch_display import RelationshipTriggers as LabelRelationshipTriggers
from infrahub.core.schema.schema_branch_hfid import HFIDDefinition, HFIDs
from infrahub.core.schema.schema_branch_hfid import RelationshipIdentifier as HFIDRelationshipIdentifier
from infrahub.core.schema.schema_branch_hfid import RelationshipTriggers as HFIDRelationshipTriggers
from infrahub.core.template_fingerprint.collector import TemplateFingerprintCollector
from infrahub.core.template_fingerprint.models import SchemaFingerprints, TemplateFamily
from infrahub.display_labels.models import DisplayLabelTriggerDefinition
from infrahub.hfid.models import HFIDTriggerDefinition
from infrahub.trigger.constants import NAME_SEPARATOR
from infrahub.trigger.models import TriggerType

CAR_LABEL = "{{ name__value }} {{ owner__name__value }}"
PERSON_LABEL = "{{ name__value }}"
CAR_HFID = ["name__value", "owner__name__value"]
PERSON_HFID = ["name__value"]

# Pinned so that a change of the hashing, which would trigger a full recompute after an upgrade, breaks the test.
CAR_LABEL_HASH = "a2696446d5f2f9d5acea3d72bde0bfbe"
PERSON_LABEL_HASH = "74576abd51e4daecda5aada7d4050835"
CAR_HFID_HASH = "42959de8acc8b6417a6486e286492eec"
PERSON_HFID_HASH = "9e3cf3278510d5197f64cabcd4b126ac"


def _schema_branch(name: str, car_label: str = CAR_LABEL, car_hfid: list[str] | None = None) -> SchemaBranch:
    hfid = car_hfid or CAR_HFID
    display_labels = DisplayLabels(
        template_based_display_labels={
            "TestCar": TemplateLabel(template=car_label, attributes={"name"}, relationships={"owner"}),
            "TestPerson": TemplateLabel(template=PERSON_LABEL, attributes={"name"}),
        },
        template_relationship_triggers={
            "TestPerson": LabelRelationshipTriggers(
                attributes={
                    "name": {LabelRelationshipIdentifier(kind="TestCar", filter_key="owner__ids", template=car_label)}
                }
            )
        },
    )
    hfids = HFIDs(
        node_level_hfids={
            "TestCar": HFIDDefinition(hfid=hfid, attributes={"name"}, relationships={"owner"}),
            "TestPerson": HFIDDefinition(hfid=PERSON_HFID, attributes={"name"}),
        },
        relationship_triggers={
            "TestPerson": HFIDRelationshipTriggers(
                attributes={"name": {HFIDRelationshipIdentifier(kind="TestCar", hfid=hfid, filter_key="owner__ids")}}
            )
        },
    )
    return SchemaBranch(cache={}, name=name, display_labels=display_labels, hfids=hfids)


def _collector(*schema_branches: SchemaBranch) -> TemplateFingerprintCollector:
    """Build a collector whose first schema branch is the default branch and the others are altered."""
    schema_manager = SchemaManager()
    for schema_branch in schema_branches:
        schema_manager.set_schema_branch(name=schema_branch.name, schema=schema_branch)
    default, *altered = (schema_branch.name for schema_branch in schema_branches)
    return TemplateFingerprintCollector(schema_manager=schema_manager, default_branch=default, altered_branches=altered)


def test_families_match_the_trigger_types_of_the_automations() -> None:
    assert TemplateFamily.DISPLAY_LABEL_JINJA2.value == TriggerType.DISPLAY_LABEL_JINJA2.value
    assert TemplateFamily.HUMAN_FRIENDLY_ID.value == TriggerType.HUMAN_FRIENDLY_ID.value


def test_display_label_fingerprints_are_the_template_hashes() -> None:
    collector = _collector(_schema_branch("main"), _schema_branch("b1", car_label="{{ name__value }}"))

    fingerprints = collector.collect(TemplateFamily.DISPLAY_LABEL_JINJA2)

    assert fingerprints == SchemaFingerprints(
        family=TemplateFamily.DISPLAY_LABEL_JINJA2,
        by_branch={
            "main": {"TestCar": CAR_LABEL_HASH, "TestPerson": PERSON_LABEL_HASH},
            "b1": {"TestCar": PERSON_LABEL_HASH, "TestPerson": PERSON_LABEL_HASH},
        },
    )


def test_hfid_fingerprints_are_the_hfid_hashes() -> None:
    fingerprints = _collector(_schema_branch("main")).collect(TemplateFamily.HUMAN_FRIENDLY_ID)

    assert fingerprints == SchemaFingerprints(
        family=TemplateFamily.HUMAN_FRIENDLY_ID,
        by_branch={"main": {"TestCar": CAR_HFID_HASH, "TestPerson": PERSON_HFID_HASH}},
    )


def _target_hashes(definitions: list[DisplayLabelTriggerDefinition] | list[HFIDTriggerDefinition]) -> dict[str, str]:
    """Map the kind each automation refreshes, the first part of its name, to the hash in its description."""
    hashes: dict[str, str] = {}
    for definition in definitions:
        target_kind = definition.name.split(NAME_SEPARATOR)[0]
        if isinstance(definition, DisplayLabelTriggerDefinition):
            hashes[target_kind] = definition.template_hash
        else:
            hashes[target_kind] = definition.hfid_hash
    return hashes


def test_fingerprints_equal_the_hashes_in_the_automations() -> None:
    schema_branch = _schema_branch("main")
    collector = _collector(schema_branch)

    label_hashes = _target_hashes(
        DisplayLabelTriggerDefinition.from_schema_display_labels(
            branch="main", display_labels=schema_branch.display_labels
        )
    )
    hfid_hashes = _target_hashes(HFIDTriggerDefinition.from_schema_hfids(branch="main", hfids=schema_branch.hfids))

    label_fingerprints = collector.collect(TemplateFamily.DISPLAY_LABEL_JINJA2).by_branch
    hfid_fingerprints = collector.collect(TemplateFamily.HUMAN_FRIENDLY_ID).by_branch

    # The peer automation of TestPerson carries the hash of the TestCar template it refreshes.
    assert label_hashes["TestCar"] == label_fingerprints["main"]["TestCar"] == CAR_LABEL_HASH
    assert hfid_hashes["TestCar"] == hfid_fingerprints["main"]["TestCar"] == CAR_HFID_HASH
    assert {kind: label_fingerprints["main"][kind] for kind in label_hashes} == label_hashes
    assert {kind: hfid_fingerprints["main"][kind] for kind in hfid_hashes} == hfid_hashes


@pytest.fixture
def collector() -> TemplateFingerprintCollector:
    schema_manager = SchemaManager()
    for name, car_label in [("main", CAR_LABEL), ("same", CAR_LABEL), ("altered", PERSON_LABEL)]:
        schema_manager.set_schema_branch(name=name, schema=_schema_branch(name, car_label=car_label))
    return TemplateFingerprintCollector(
        schema_manager=schema_manager, default_branch="main", altered_branches=["altered"]
    )


def test_collect_reads_default_branch_and_altered_branches(collector: TemplateFingerprintCollector) -> None:
    fingerprints = collector.collect(TemplateFamily.DISPLAY_LABEL_JINJA2)

    assert fingerprints == SchemaFingerprints(
        family=TemplateFamily.DISPLAY_LABEL_JINJA2,
        by_branch={
            "main": {"TestCar": CAR_LABEL_HASH, "TestPerson": PERSON_LABEL_HASH},
            "altered": {"TestCar": PERSON_LABEL_HASH, "TestPerson": PERSON_LABEL_HASH},
        },
    )


def test_collect_hfid_reads_default_branch_and_altered_branches(collector: TemplateFingerprintCollector) -> None:
    fingerprints = collector.collect(TemplateFamily.HUMAN_FRIENDLY_ID)

    assert fingerprints == SchemaFingerprints(
        family=TemplateFamily.HUMAN_FRIENDLY_ID,
        by_branch={
            "main": {"TestCar": CAR_HFID_HASH, "TestPerson": PERSON_HFID_HASH},
            "altered": {"TestCar": CAR_HFID_HASH, "TestPerson": PERSON_HFID_HASH},
        },
    )
