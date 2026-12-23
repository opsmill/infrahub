import pytest


@pytest.fixture(scope="module", autouse=True)
def start_without_kept_core_schema(graph_without_kept_core_schema: None) -> None:
    """The code under test reads or changes every vertex of the graph."""
