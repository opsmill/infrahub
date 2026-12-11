from uuid import uuid4

from prefect import _flow_run_suspension, flow_engine

from infrahub.workers.suspension import skip_flow_run_suspension_observer


def test_flow_engine_adopts_observers_from_the_registry_the_worker_fills() -> None:
    assert flow_engine.adopt_prestarted_flow_run_suspension_observer is (
        _flow_run_suspension.adopt_prestarted_flow_run_suspension_observer
    )


def test_engine_adopts_a_ready_observer_only_while_the_context_is_open() -> None:
    flow_run_id = uuid4()

    with skip_flow_run_suspension_observer(flow_run_id=flow_run_id):
        observer = flow_engine.adopt_prestarted_flow_run_suspension_observer(flow_run_id)
        assert observer is not None
        assert observer.ready_event.is_set()
        assert observer.suspension_request.is_requested() is False

    assert flow_engine.adopt_prestarted_flow_run_suspension_observer(flow_run_id) is None
