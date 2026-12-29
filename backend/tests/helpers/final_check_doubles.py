from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, override

from infrahub.core.merge.schema_step_applier import StepsFinalCheck

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.timestamp import Timestamp


@dataclass(frozen=True)
class FinalCheckCall:
    application_id: str
    gate_result: MergeSchemaGateResult
    step_timestamps: tuple[Timestamp, ...]


@dataclass
class RecordingFinalCheck(StepsFinalCheck):
    """A final check that always passes and keeps its calls in order."""

    calls: list[FinalCheckCall] = field(default_factory=list)

    @override
    async def check(
        self, *, application_id: str, gate_result: MergeSchemaGateResult, step_timestamps: Sequence[Timestamp]
    ) -> None:
        self.calls.append(
            FinalCheckCall(
                application_id=application_id, gate_result=gate_result, step_timestamps=tuple(step_timestamps)
            )
        )
