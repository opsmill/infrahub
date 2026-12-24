import pytest

from utilities.ci_split.plugin import scope_of, split_scopes


@pytest.mark.parametrize(
    ("nodeid", "expected"),
    [
        pytest.param("tests/test_a.py::test_one", "tests/test_a.py", id="module-function"),
        pytest.param("tests/test_a.py::TestA::test_one", "tests/test_a.py::TestA", id="method"),
        pytest.param("tests/test_a.py::TestA::test_one[2001:db8::1]", "tests/test_a.py::TestA", id="colons-in-param"),
    ],
)
def test_scope_of(nodeid: str, expected: str) -> None:
    assert scope_of(nodeid) == expected


def test_split_scopes_places_every_scope_in_exactly_one_group() -> None:
    nodeids = [
        "test_a.py::TestSteps::test_step01",
        "test_a.py::TestSteps::test_step02",
        "test_b.py::test_one",
        "test_b.py::test_two",
        "test_c.py::test_one",
    ]

    groups = split_scopes(nodeids=nodeids, durations={}, splits=2)

    assert sorted(scope for group in groups for scope in group) == ["test_a.py::TestSteps", "test_b.py", "test_c.py"]


def test_split_scopes_balances_on_the_total_duration_of_each_scope() -> None:
    durations = {
        "test_a.py::TestSteps::test_step01": 4.0,
        "test_a.py::TestSteps::test_step02": 5.0,
        "test_b.py::test_one": 6.0,
        "test_c.py::test_one": 2.0,
    }

    groups = split_scopes(nodeids=list(durations), durations=durations, splits=2)

    assert groups == [{"test_a.py::TestSteps"}, {"test_b.py", "test_c.py"}]


def test_split_scopes_counts_an_unrecorded_test_as_the_average() -> None:
    nodeids = ["test_a.py::test_one", "test_b.py::test_one", "test_new.py::test_one", "test_new.py::test_two"]
    durations = {"test_a.py::test_one": 9.0, "test_b.py::test_one": 1.0}

    groups = split_scopes(nodeids=nodeids, durations=durations, splits=2)

    assert groups == [{"test_new.py"}, {"test_a.py", "test_b.py"}]
