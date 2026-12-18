from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.trigger.models import TriggerType
from infrahub.trigger.setup import template_fingerprint_locks, trigger_configuration_lock

if TYPE_CHECKING:
    from tests.adapters.lock import LockTimeline

DISPLAY_LABEL_LOCK = "global.trigger-rules.configure-action-rules-display_label_jinja2"
HFID_LOCK = "global.trigger-rules.configure-action-rules-human_friendly_id"


async def test_template_locks_take_both_family_locks_in_order(recording_lock_timeline: LockTimeline) -> None:
    async with template_fingerprint_locks():
        assert recording_lock_timeline.currently_held() == {DISPLAY_LABEL_LOCK, HFID_LOCK}

    assert recording_lock_timeline.acquire_sequence() == [DISPLAY_LABEL_LOCK, HFID_LOCK]
    assert recording_lock_timeline.currently_held() == set()


async def test_template_locks_are_the_locks_of_the_family_setup_flows(recording_lock_timeline: LockTimeline) -> None:
    async with template_fingerprint_locks():
        assert await trigger_configuration_lock(trigger_type=TriggerType.DISPLAY_LABEL_JINJA2).locked()
        assert await trigger_configuration_lock(trigger_type=TriggerType.HUMAN_FRIENDLY_ID).locked()
        assert not await trigger_configuration_lock(trigger_type=TriggerType.COMPUTED_ATTR_JINJA2).locked()


async def test_template_locks_are_released_when_the_body_raises(recording_lock_timeline: LockTimeline) -> None:
    with pytest.raises(RuntimeError, match=r"^setup failed$"):
        async with template_fingerprint_locks():
            raise RuntimeError("setup failed")

    assert recording_lock_timeline.currently_held() == set()
