import pytest
from invoke import Config, Context

from tasks.infra_ops import load_infrastructure_data
from tasks.shared import Namespace


@pytest.mark.parametrize("namespace", [Namespace.DEFAULT, Namespace.DEV])
def test_load_infrastructure_data_serializes_writes(namespace: Namespace, capsys: pytest.CaptureFixture[str]) -> None:
    context = Context(config=Config(overrides={"run": {"dry": True}}))

    load_infrastructure_data(context=context, database="neo4j", namespace=namespace)

    assert "infrahubctl run --concurrent 1 models/infrastructure_edge.py" in capsys.readouterr().out
