from __future__ import annotations

from prefect import flow, get_run_logger

from infrahub import config
from infrahub.core.merge.failure_identifier import scan_for_failed_merges
from infrahub.core.rebase.factory import build_stopped_rebase_scanner
from infrahub.services import InfrahubServices  # noqa: TC001  needed for prefect flow


@flow(name="merge-watcher", flow_run_name="Detect failed merges", persist_result=False)
async def detect_failed_merges(service: InfrahubServices) -> None:
    """Flag merges whose worker died mid-flight, keep the write-protection key in sync, and end the stopped rebases.

    Runs on a one-minute cron, single-flighted across workers. Each tick flips any dead merge to
    ``MERGE_FAILED`` and reconciles the shared write-protection cache key against the durable branch
    status, so the protection self-heals after a restart or cache flush. It then submits one task for each
    branch whose rebase stopped with its worker, and that task ends the rebase.
    """
    async with service.database.start_session() as db:
        await scan_for_failed_merges(db=db, service=service)
        await build_stopped_rebase_scanner(
            db=db,
            cache=service.cache,
            worker_liveness=service.component,
            grace_period_seconds=config.SETTINGS.main.merge_failure_grace_period_seconds,
            workflow=service.workflow,
            log=get_run_logger(),
        ).scan()
