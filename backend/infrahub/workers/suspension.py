from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

# Prefect 3.9 offers no public way to keep the flow engine from observing a flow run for suspension.
from prefect._flow_run_suspension import (
    FlowRunSuspensionRequest,  # noqa: PLC2701
    ObserverReadyEvent,  # noqa: PLC2701
    PrestartedFlowRunSuspensionObserver,  # noqa: PLC2701
    _prestarted_flow_run_suspension_observers,  # noqa: PLC2701
    _prestarted_flow_run_suspension_observers_lock,  # noqa: PLC2701
)


@contextmanager
def skip_flow_run_suspension_observer(flow_run_id: UUID) -> Iterator[None]:
    """Keep the Prefect flow engine from starting a suspension observer for `flow_run_id` while the context is open.

    The Prefect flow engine (checked up to 3.9.8) starts one thread, event loop, client and event subscription per
    deployment flow run to watch for a `Suspended` state, unless an observer was prestarted for that run. Infrahub never
    suspends or pauses a flow run, so the worker registers an observer that is already ready and watches nothing, which
    the engine adopts instead.
    """
    ready_event = ObserverReadyEvent()
    ready_event.set()
    observer = PrestartedFlowRunSuspensionObserver(
        suspension_request=FlowRunSuspensionRequest(), ready_event=ready_event
    )
    with _prestarted_flow_run_suspension_observers_lock:
        _prestarted_flow_run_suspension_observers[flow_run_id] = observer
    try:
        yield
    finally:
        with _prestarted_flow_run_suspension_observers_lock:
            if _prestarted_flow_run_suspension_observers.get(flow_run_id) is observer:
                del _prestarted_flow_run_suspension_observers[flow_run_id]
