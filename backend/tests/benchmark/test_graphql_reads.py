"""Benchmarks of the GraphQL reads that the UI and the SDK send most often."""

from collections.abc import Callable
from typing import Any

from tests.benchmark.conftest import CARS_PER_OWNER, Fleet

PAGE_SIZE = 20
LIMIT = {"limit": PAGE_SIZE}


def test_paginated_list(run_graphql: Callable[..., Any], fleet: Fleet) -> None:
    """The list view of a kind: one page of nodes with the total count."""
    query = """
    query ($limit: Int) {
        TestCar(limit: $limit, offset: 0) {
            count
            edges {
                node {
                    id
                    display_label
                    name { value }
                    color { value }
                    nbr_seats { value }
                }
            }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        assert data["TestCar"]["count"] == fleet.car_count
        assert len(data["TestCar"]["edges"]) == PAGE_SIZE

    run_graphql(source=query, check=check, variables=LIMIT)


def test_list_with_labels_of_nodes_and_peers(run_graphql: Callable[..., Any], fleet: Fleet) -> None:
    """The page that the SDK reads by default: every attribute value, and the labels of the nodes and of their peers."""
    query = """
    query ($limit: Int) {
        TestCar(limit: $limit, offset: 0) {
            count
            edges {
                node {
                    id
                    hfid
                    display_label
                    __typename
                    name { value }
                    color { value }
                    nbr_seats { value }
                    owner { node { id hfid display_label __typename } }
                }
            }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        nodes = [edge["node"] for edge in data["TestCar"]["edges"]]
        assert len(nodes) == PAGE_SIZE
        assert all(node["hfid"] == [node["name"]["value"]] for node in nodes)
        assert all(node["owner"]["node"]["hfid"][0] in fleet.owner_names for node in nodes)

    run_graphql(source=query, check=check, variables=LIMIT)


def test_list_of_identifiers(run_graphql: Callable[..., Any], fleet: Fleet) -> None:
    """A client that needs only the ids, for example to read the nodes later or to delete them."""
    query = """
    query ($limit: Int) {
        TestCar(limit: $limit) { edges { node { id __typename } } }
    }
    """

    def check(data: dict[str, Any]) -> None:
        nodes = [edge["node"] for edge in data["TestCar"]["edges"]]
        assert len({node["id"] for node in nodes}) == PAGE_SIZE
        assert {node["__typename"] for node in nodes} == {"TestCar"}

    run_graphql(source=query, check=check, variables=LIMIT)


def test_list_filtered_on_attribute(run_graphql: Callable[..., Any], fleet: Fleet) -> None:
    query = """
    query ($limit: Int) {
        TestCar(color__value: "red", limit: $limit) {
            count
            edges { node { id name { value } color { value } } }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        assert data["TestCar"]["count"] == fleet.car_count // 3
        assert data["TestCar"]["edges"]

    run_graphql(source=query, check=check, variables=LIMIT)


def test_list_filtered_on_attribute_with_every_match(run_graphql: Callable[..., Any], fleet: Fleet) -> None:
    """A filtered read that returns every match, so that the page shows the total."""
    query = """
    query ($name: String, $limit: Int) {
        TestCar(name__value: $name, offset: 0, limit: $limit) {
            count
            edges { node { id name { value } } }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        assert data["TestCar"]["count"] == 1
        assert [edge["node"]["id"] for edge in data["TestCar"]["edges"]] == [fleet.car_ids[0]]

    run_graphql(source=query, check=check, variables={"name": fleet.car_names[0], **LIMIT})


def test_list_filtered_on_relationship(run_graphql: Callable[..., Any], fleet: Fleet) -> None:
    query = """
    query ($owner: String) {
        TestCar(owner__name__value: $owner) {
            count
            edges { node { id name { value } } }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        assert data["TestCar"]["count"] == CARS_PER_OWNER

    run_graphql(source=query, check=check, variables={"owner": fleet.owner_names[0]})


def test_list_ordered_by_attribute(run_graphql: Callable[..., Any], fleet: Fleet) -> None:
    query = """
    query ($limit: Int) {
        TestCar(limit: $limit, order: {by: [{field: "nbr_seats__value", direction: DESC}]}) {
            edges { node { id name { value } nbr_seats { value } } }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        seats = [edge["node"]["nbr_seats"]["value"] for edge in data["TestCar"]["edges"]]
        assert seats == sorted(seats, reverse=True)

    run_graphql(source=query, check=check, variables=LIMIT)


def test_list_ordered_by_attribute_of_related_node(run_graphql: Callable[..., Any], fleet: Fleet) -> None:
    """Many cars share an owner, so the name of an owner sorts all the cars of that owner."""
    query = """
    query ($limit: Int) {
        TestCar(limit: $limit, order: {by: [{field: "owner__name__value", direction: DESC}]}) {
            edges { node { id owner { node { id name { value } } } } }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        owner_names = [edge["node"]["owner"]["node"]["name"]["value"] for edge in data["TestCar"]["edges"]]
        assert owner_names == [max(fleet.owner_names)] * PAGE_SIZE

    run_graphql(source=query, check=check, variables=LIMIT)


def test_list_with_attribute_metadata(run_graphql: Callable[..., Any], fleet: Fleet) -> None:
    """Reading the properties of an attribute, which adds the metadata of every attribute to the query."""
    query = """
    query ($limit: Int) {
        TestCar(limit: $limit) {
            edges {
                node {
                    id
                    name {
                        value
                        is_default
                        is_protected
                        updated_at
                        owner { id }
                        source { id }
                    }
                }
            }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        assert len(data["TestCar"]["edges"]) == PAGE_SIZE

    run_graphql(source=query, check=check, variables=LIMIT)


def test_list_with_relationship_metadata(run_graphql: Callable[..., Any], fleet: Fleet) -> None:
    """Reading the properties of a relationship, which the SDK selects for every relationship when a client asks."""
    query = """
    query ($limit: Int) {
        TestCar(limit: $limit) {
            edges {
                node {
                    id
                    owner {
                        node { id display_label }
                        properties { is_protected owner { id display_label } source { id display_label } }
                    }
                }
            }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        owners = [edge["node"]["owner"]["node"] for edge in data["TestCar"]["edges"]]
        assert len(owners) == PAGE_SIZE
        assert {owner["id"] for owner in owners} <= set(fleet.owner_ids)

    run_graphql(source=query, check=check, variables=LIMIT)


def test_one_level_relationship_traversal(run_graphql: Callable[..., Any], fleet: Fleet) -> None:
    """An owner with the cars it owns, which is the one-to-many read of a detail view."""
    query = """
    query {
        TestPerson {
            count
            edges {
                node {
                    id
                    name { value }
                    cars { count edges { node { id name { value } } } }
                }
            }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        assert data["TestPerson"]["count"] == len(fleet.owner_ids)
        assert all(len(edge["node"]["cars"]["edges"]) == CARS_PER_OWNER for edge in data["TestPerson"]["edges"])

    run_graphql(source=query, check=check)


def test_two_level_relationship_traversal(run_graphql: Callable[..., Any], fleet: Fleet) -> None:
    """Owners, their cars and the owner of each car, which returns to the node that the read started from."""
    query = """
    query {
        TestPerson {
            edges {
                node {
                    id
                    cars {
                        edges {
                            node {
                                id
                                owner { node { id name { value } } }
                            }
                        }
                    }
                }
            }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        edges = data["TestPerson"]["edges"]
        assert len(edges) == len(fleet.owner_ids)
        assert all(
            car["node"]["owner"]["node"]["id"] == edge["node"]["id"]
            for edge in edges
            for car in edge["node"]["cars"]["edges"]
        )

    run_graphql(source=query, check=check)


def test_generic_list(run_graphql: Callable[..., Any], fleet: Fleet) -> None:
    """A read on a generic spans every kind that inherits from it, here every node of the database."""
    query = """
    query ($limit: Int) {
        CoreNode(limit: $limit) {
            count
            edges { node { id __typename display_label } }
        }
    }
    """

    def check(data: dict[str, Any]) -> None:
        assert data["CoreNode"]["count"] >= fleet.car_count + len(fleet.owner_ids)
        assert len(data["CoreNode"]["edges"]) == PAGE_SIZE

    run_graphql(source=query, check=check, variables=LIMIT)
