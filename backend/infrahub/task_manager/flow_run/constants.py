from infrahub.core.constants import TaskConclusion

LOG_LEVEL_MAPPING = {10: "debug", 20: "info", 30: "warning", 40: "error", 50: "critical"}

# The Prefect API rejects a flow-run read with a larger limit.
PREFECT_MAX_FLOW_RUNS_PER_CALL = 200

WEBHOOK_HTTP_ARTIFACT_KEY = "infrahub-webhook-http"
WEBHOOK_HTTP_ARTIFACT_TYPE = "result"

CONCLUSION_STATE_MAPPING: dict[str, TaskConclusion] = {
    "Scheduled": TaskConclusion.UNKNOWN,
    "Pending": TaskConclusion.UNKNOWN,
    "Running": TaskConclusion.UNKNOWN,
    "Completed": TaskConclusion.SUCCESS,
    "Failed": TaskConclusion.FAILURE,
    "Cancelled": TaskConclusion.FAILURE,
    "Crashed": TaskConclusion.FAILURE,
    "Paused": TaskConclusion.UNKNOWN,
    "Cancelling": TaskConclusion.FAILURE,
}
