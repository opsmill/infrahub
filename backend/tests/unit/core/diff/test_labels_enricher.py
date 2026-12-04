from unittest.mock import MagicMock

import pytest

from infrahub.core.diff.enricher.labels import DiffLabelsEnricher
from infrahub.core.ownership.fields import DELETED_OWNER_LABEL, owner_list_value


def _owner_labels(value: str, found: dict[str, str | None]) -> list[str]:
    """Run the label read of a diff value, with the label that the read finds for each node ID."""
    labels: list[str] = []
    iterator = DiffLabelsEnricher(db=MagicMock())._labels_iterator(
        value=value, branch_name="main", labels=labels, deleted=DELETED_OWNER_LABEL
    )
    request = next(iterator)
    try:
        while True:
            request = iterator.send(found[request.node_id])
    except StopIteration:
        pass
    return labels


@pytest.mark.parametrize(
    ("found", "expected"),
    [
        pytest.param({"a": "dc-emea", "b": ""}, ["dc-emea", ""], id="active_owner_with_an_empty_label"),
        pytest.param({"a": "dc-emea", "b": None}, ["dc-emea", DELETED_OWNER_LABEL], id="deleted_owner"),
    ],
)
def test_owner_list_marks_only_an_owner_with_no_label_as_deleted(
    found: dict[str, str | None], expected: list[str]
) -> None:
    value = owner_list_value(owner_ids=("a", "b"))
    assert value is not None

    assert _owner_labels(value=value, found=found) == expected
