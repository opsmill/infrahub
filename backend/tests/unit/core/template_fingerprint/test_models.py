from __future__ import annotations

from infrahub.core.template_fingerprint.models import (
    FingerprintKey,
    RecordedFingerprint,
    SchemaFingerprints,
    TemplateFamily,
)

FAMILY = TemplateFamily.HUMAN_FRIENDLY_ID


def test_as_records_returns_one_record_per_branch_and_kind() -> None:
    schema = SchemaFingerprints(
        family=FAMILY,
        by_branch={"main": {"TestCar": "h-car", "TestPerson": "h-person"}, "branch1": {"TestCar": "h-car-b1"}},
    )

    assert schema.as_records() == [
        RecordedFingerprint(key=FingerprintKey(family=FAMILY, branch="main", kind="TestCar"), fingerprint="h-car"),
        RecordedFingerprint(
            key=FingerprintKey(family=FAMILY, branch="main", kind="TestPerson"), fingerprint="h-person"
        ),
        RecordedFingerprint(
            key=FingerprintKey(family=FAMILY, branch="branch1", kind="TestCar"), fingerprint="h-car-b1"
        ),
    ]


def test_as_records_skips_a_branch_without_templates() -> None:
    schema = SchemaFingerprints(family=FAMILY, by_branch={"main": {"TestCar": "h-car"}, "branch1": {}})

    assert schema.as_records() == [
        RecordedFingerprint(key=FingerprintKey(family=FAMILY, branch="main", kind="TestCar"), fingerprint="h-car")
    ]
