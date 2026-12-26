from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub import config
from infrahub.core.rebase.constants import BRANCH_REBASE_LOCK_NAMESPACE
from infrahub.core.rebase.gate import RebaseGate
from infrahub.core.schema_change.staging.apply_state import StagedApplyStateReader
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from infrahub.services.adapters.cache import InfrahubCache
    from infrahub.services.protocols import WorkerLiveness


def build_rebase_gate(*, cache: InfrahubCache, worker_liveness: WorkerLiveness) -> RebaseGate:
    """Build the gate of a request on a branch, with the grace period of the settings.

    Args:
        cache: The cache that holds the locks of the workers.
        worker_liveness: Tells which workers are active.

    """
    return _build_rebase_gate(
        cache=cache,
        worker_liveness=worker_liveness,
        grace_period_seconds=config.SETTINGS.main.merge_failure_grace_period_seconds,
    )


def _build_rebase_gate(
    *, cache: InfrahubCache, worker_liveness: WorkerLiveness, grace_period_seconds: int
) -> RebaseGate:
    return RebaseGate(
        state_reader=StagedApplyStateReader(
            cache=cache,
            worker_liveness=worker_liveness,
            grace_period_seconds=grace_period_seconds,
            lock_namespace=BRANCH_REBASE_LOCK_NAMESPACE,
        ),
        clock=Timestamp,
    )
