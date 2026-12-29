from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from infrahub.checks.instances import CheckInstanceSet, StoredCheckInstance, keep_one_instance_per_member

EARLIER = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 1, 11, 0, tzinfo=UTC)


def instance(instance_id: str, member_id: str | None, updated_at: datetime | None) -> StoredCheckInstance:
    return StoredCheckInstance(
        instance_id=instance_id, definition_id="definition", member_id=member_id, subscribed=True, updated_at=updated_at
    )


@dataclass
class KeepCase:
    name: str
    instances: list[StoredCheckInstance]
    kept: dict[str | None, str]
    not_kept: list[str]


KEEP_CASES = [
    KeepCase(
        name="one-instance-per-member",
        instances=[instance("b", "red", EARLIER), instance("a", "green", LATER), instance("c", None, EARLIER)],
        kept={"red": "b", "green": "a", None: "c"},
        not_kept=[],
    ),
    KeepCase(
        name="most-recently-updated-wins",
        instances=[instance("a", "red", EARLIER), instance("b", "red", LATER)],
        kept={"red": "b"},
        not_kept=["a"],
    ),
    KeepCase(
        name="lowest-id-breaks-a-tie",
        instances=[instance("c", "red", LATER), instance("b", "red", LATER), instance("a", "red", EARLIER)],
        kept={"red": "b"},
        not_kept=["a", "c"],
    ),
    KeepCase(
        name="an-instance-without-update-time-loses",
        instances=[instance("a", "red", None), instance("b", "red", EARLIER)],
        kept={"red": "b"},
        not_kept=["a"],
    ),
]


@pytest.mark.parametrize("case", KEEP_CASES, ids=[case.name for case in KEEP_CASES])
def test_keep_one_instance_per_member(case: KeepCase) -> None:
    result = keep_one_instance_per_member(instances=case.instances)

    assert {member_id: kept.instance_id for member_id, kept in result.kept.items()} == case.kept
    assert [duplicate.instance_id for duplicate in result.not_kept] == case.not_kept


def test_subscriptions_cover_only_the_kept_instances_of_members() -> None:
    instances = CheckInstanceSet(
        kept={
            "red": instance("a", "red", LATER),
            "green": StoredCheckInstance(
                instance_id="b", definition_id="definition", member_id="green", subscribed=False, updated_at=LATER
            ),
            None: instance("c", None, LATER),
        },
        not_kept=(instance("d", "red", EARLIER),),
    )

    assert instances.subscriber_ids_by_member == {"red": "a", "green": "b"}
    assert instances.subscribed_ids == {"a", "c"}
