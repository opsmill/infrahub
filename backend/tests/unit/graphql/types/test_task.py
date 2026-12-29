from typing import Any

from graphene import Field, ObjectType, Schema

from infrahub.graphql.types.task import ScheduledWorkflows

SUMMARY_WITH_A_RUN_WITHOUT_STATE: dict[str, Any] = {
    "count": 1,
    "edges": [
        {
            "name": "clean-up-deadlocks",
            "workflow_type": "INTERNAL",
            "schedules": ["* * * * *"],
            "paused": False,
            "latest_run": {"id": "run-1", "state": None, "expected_start_time": None, "start_time": None},
            "failed_count": 0,
            "cancelled_count": 0,
            "window_start": "2026-12-01T11:00:00+00:00",
            "window_end": "2026-12-02T11:00:00+00:00",
        }
    ],
}


class SummaryQuery(ObjectType):
    summary = Field(ScheduledWorkflows, required=True)

    @staticmethod
    def resolve_summary(root: Any, info: Any) -> dict[str, Any]:  # noqa: ARG004
        return SUMMARY_WITH_A_RUN_WITHOUT_STATE


async def test_a_latest_run_without_a_state_keeps_the_rest_of_the_summary() -> None:
    result = await Schema(query=SummaryQuery, auto_camelcase=False).execute_async(
        "{ summary { count edges { name latest_run { id state } } } }"
    )

    assert result.errors is None
    assert result.data == {
        "summary": {"count": 1, "edges": [{"name": "clean-up-deadlocks", "latest_run": {"id": "run-1", "state": None}}]}
    }
