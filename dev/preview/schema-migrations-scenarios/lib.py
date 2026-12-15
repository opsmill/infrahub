"""Helpers to drive an Infrahub instance through its REST and GraphQL APIs."""

from __future__ import annotations

import copy
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import yaml

ADDRESS = os.environ.get("INFRAHUB_ADDRESS", "http://localhost:8000").rstrip("/")
TOKEN = os.environ.get("INFRAHUB_API_TOKEN", "")
if not TOKEN:
    sys.exit(
        "INFRAHUB_API_TOKEN is not set. Create an API token in Infrahub (account menu > Account settings > Tokens) "
        "and run again with INFRAHUB_API_TOKEN=<token>."
    )
CLIENT = httpx.Client(base_url=ADDRESS, headers={"X-INFRAHUB-KEY": TOKEN}, timeout=600)

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
BASE_DIR = REPOSITORY_ROOT / "models" / "base"
SCHEMAS_DIR = Path(__file__).resolve().parent / "schemas"


def wait_for_server(timeout: float = 600) -> None:
    """Wait until the server answers /api/config again after a connection error or a 503."""
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        try:
            if CLIENT.get("/api/config", timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(5)
    raise TimeoutError(f"{ADDRESS}/api/config did not answer within {timeout:.0f}s")


def post_with_retry(url: str, **kwargs: Any) -> httpx.Response:
    for attempt in range(12):
        try:
            response = CLIENT.post(url, **kwargs)
        except (httpx.TransportError, httpx.TimeoutException) as exc:
            print(f"  {url}: {exc!r}, attempt {attempt + 1}", flush=True)
            wait_for_server()
            continue
        if response.status_code == 429 or "shedding load" in response.text:
            print(f"  {url}: server shedding load, attempt {attempt + 1}", flush=True)
            time.sleep(15)
            continue
        if response.status_code == 503 or "Unable to connect to the database" in response.text:
            print(f"  {url}: database unavailable, attempt {attempt + 1}", flush=True)
            wait_for_server()
            continue
        return response
    raise RuntimeError(f"{url} failed after retries")


def gql(
    query: str, variables: dict[str, Any] | None = None, branch: str = "main", check: bool = True
) -> dict[str, Any]:
    response = post_with_retry(f"/graphql/{branch}", json={"query": query, "variables": variables or {}})
    body = response.json()
    if check and body.get("errors"):
        raise RuntimeError(json.dumps(body["errors"], indent=1))
    return body


def load(
    branch: str, schemas: dict[str, Any] | list[dict[str, Any]], check: bool = True, force: bool = False
) -> httpx.Response:
    started = time.monotonic()
    if isinstance(schemas, dict):
        schemas = [schemas]
    params: dict[str, Any] = {"branch": branch}
    if force:
        params["force"] = "true"
    response = post_with_retry("/api/schema/load", params=params, json={"schemas": schemas})
    print(f"  load on {branch}: HTTP {response.status_code} in {time.monotonic() - started:.1f}s {response.text[:400]}")
    if check and response.status_code >= 300:
        raise RuntimeError(response.text)
    return response


def create_branch(name: str) -> None:
    existing = gql("query { Branch { name } }")["data"]["Branch"]
    if any(branch["name"] == name for branch in existing):
        print(f"  branch {name} exists")
        return
    gql(
        "mutation($name: String!) { BranchCreate(data: {name: $name, sync_with_git: false}, wait_until_completion: true) { ok } }",
        {"name": name},
    )
    print(f"  branch {name} created")


def schema_ids(branch: str) -> dict[str, Any]:
    """Return {kind: {"id": ..., "attributes": {name: id}, "relationships": {name: id}}}."""
    body = CLIENT.get("/api/schema", params={"branch": branch}).json()
    result: dict[str, Any] = {}
    for section in ("nodes", "generics"):
        for item in body[section]:
            result[item["namespace"] + item["name"]] = {
                "id": item["id"],
                "attributes": {a["name"]: a["id"] for a in item["attributes"]},
                "relationships": {r["name"]: r["id"] for r in item["relationships"]},
            }
    return result


def create(kind: str, data: dict[str, Any], branch: str = "main") -> str:
    mutation = f"mutation($data: {kind}CreateInput!) {{ {kind}Create(data: $data) {{ ok object {{ id }} }} }}"
    return gql(mutation, {"data": data}, branch=branch)["data"][f"{kind}Create"]["object"]["id"]


def get_or_create(kind: str, name: str, data: dict[str, Any] | None = None, branch: str = "main") -> str:
    """Return the ID of the node of the kind with this name, creating it only when no such node exists yet."""
    body = gql(
        f"query($name: String!) {{ {kind}(name__value: $name) {{ edges {{ node {{ id }} }} }} }}",
        {"name": name},
        branch=branch,
    )
    edges = body["data"][kind]["edges"]
    if edges:
        print(f"  {kind} {name} exists")
        return edges[0]["node"]["id"]
    return create(kind, {"name": {"value": name}, **(data or {})}, branch=branch)


def schema_diff(branch: str, schemas: dict[str, Any] | list[dict[str, Any]]) -> dict[str, Any]:
    """Return what loading the schemas would add, change and remove on the branch (POST /api/schema/check)."""
    if isinstance(schemas, dict):
        schemas = [schemas]
    response = post_with_retry("/api/schema/check", params={"branch": branch}, json={"schemas": schemas})
    if response.status_code >= 300:
        raise RuntimeError(response.text)
    return response.json()["diff"]


def update(kind: str, data: dict[str, Any], branch: str = "main") -> None:
    mutation = f"mutation($data: {kind}UpdateInput!) {{ {kind}Update(data: $data) {{ ok }} }}"
    gql(mutation, {"data": data}, branch=branch)


def ids_by_name(kind: str, branch: str = "main") -> dict[str, str]:
    body = gql(f"query {{ {kind}(limit: 1000) {{ edges {{ node {{ id name {{ value }} }} }} }} }}", branch=branch)
    return {edge["node"]["name"]["value"]: edge["node"]["id"] for edge in body["data"][kind]["edges"]}


def base_schema() -> dict[str, Any]:
    """Return the six files of models/base merged into one schema document."""
    merged: dict[str, Any] = {"version": "1.0", "generics": [], "nodes": []}
    for path in sorted(BASE_DIR.glob("*.yml")):
        content = yaml.safe_load(path.read_text())
        merged["generics"].extend(content.get("generics", []))
        merged["nodes"].extend(content.get("nodes", []))
    return copy.deepcopy(merged)


def find_kind(schema: dict[str, Any], kind: str) -> dict[str, Any]:
    for item in schema["generics"] + schema["nodes"]:
        if item["namespace"] + item["name"] == kind:
            return item
    raise KeyError(kind)


def find_attr(schema: dict[str, Any], kind: str, name: str) -> dict[str, Any]:
    for attribute in find_kind(schema, kind).setdefault("attributes", []):
        if attribute["name"] == name:
            return attribute
    raise KeyError(f"{kind}.{name}")


def find_rel(schema: dict[str, Any], kind: str, name: str) -> dict[str, Any]:
    for relationship in find_kind(schema, kind).setdefault("relationships", []):
        if relationship["name"] == name:
            return relationship
    raise KeyError(f"{kind}.{name}")


def add_attr(schema: dict[str, Any], kind: str, attribute: dict[str, Any]) -> None:
    find_kind(schema, kind).setdefault("attributes", []).append(attribute)


LEGACY_ASSET = {
    "name": "LegacyAsset",
    "namespace": "Testing",
    "description": "Assets imported from the old inventory",
    "label": "Legacy asset",
    "display_label": "{{ name__value }}",
    "human_friendly_id": ["name__value"],
    "attributes": [
        {"name": "name", "kind": "Text", "unique": True},
        {"name": "imported_at", "kind": "DateTime", "optional": True},
    ],
    "relationships": [
        {"name": "site", "peer": "LocationSite", "cardinality": "one", "optional": True, "kind": "Attribute"}
    ],
}
INVENTORY_CODE = {
    "name": "inventory_code",
    "kind": "Text",
    "unique": True,
    "optional": True,
    "description": "Code of the rack in the inventory system",
}


def main_schema() -> dict[str, Any]:
    """Return the schema of main after the pre-branch load (02_main_prebranch.py)."""
    schema = base_schema()
    add_attr(schema, "LocationRack", copy.deepcopy(INVENTORY_CODE))
    schema["nodes"].append(copy.deepcopy(LEGACY_ASSET))
    return schema


def export_schema(branch: str) -> dict[str, Any]:
    """Return the stored schema of the branch as a loadable document (GET /api/schema/export)."""
    response = CLIENT.get("/api/schema/export", params={"branch": branch})
    response.raise_for_status()
    body = response.json()
    return {"version": "1.0", "generics": body.get("generics", []), "nodes": body.get("nodes", [])}


def only(schema: dict[str, Any], *kinds: str) -> dict[str, Any]:
    """Keep only the given kinds of a schema document."""
    return {
        "version": "1.0",
        "generics": [g for g in schema["generics"] if g["namespace"] + g["name"] in kinds],
        "nodes": [n for n in schema["nodes"] if n["namespace"] + n["name"] in kinds],
    }


def stage(branch: str, schemas: dict[str, Any] | list[dict[str, Any]]) -> dict[str, Any]:
    """Stage schema files on a branch (POST /api/schema/stage) and return the response body."""
    if isinstance(schemas, dict):
        schemas = [schemas]
    response = post_with_retry("/api/schema/stage", params={"branch": branch}, json={"schemas": schemas})
    body = response.json()
    print(
        f"  stage on {branch}: HTTP {response.status_code} schema_change_id={body.get('schema_change_id')} task_id={body.get('task_id')}"
    )
    if response.status_code >= 300:
        raise RuntimeError(response.text)
    return body


STAGED_QUERY = """{ InfrahubSchemaChange(status: [STAGED]) { count edges { node { id name status expected_version
  operations { count }
  impact { id status error out_of_date data_changed schema_error calculated_at
    invalid_operations { position reason current_value }
    steps { edges { node { status
      migrations(limit: 500) { count edges { node { migration_name schema_kind field_name status kind_counts { kind node_count deleted_count } kind_counts_unknown_reason } } }
      validations(limit: 500) { count edges { node { constraint_name schema_kind field_name result failing_nodes { total count } } } } } } } } } } } }"""


def staged(branch: str) -> dict[str, Any] | None:
    edges = gql(STAGED_QUERY, branch=branch)["data"]["InfrahubSchemaChange"]["edges"]
    return edges[0]["node"] if edges else None


def wait_impact(branch: str, timeout: float = 600) -> dict[str, Any] | None:
    """Wait until the impact of the staged schema change of the branch is no longer RUNNING."""
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        node = staged(branch)
        if node is None or node["impact"] is None or node["impact"]["status"] != "RUNNING":
            return node
        time.sleep(3)
    raise TimeoutError(f"impact of {branch} still RUNNING")


def summarize_staged(branch: str) -> None:
    node = staged(branch)
    if node is None:
        print(f"== {branch}: no staged schema change")
        return
    impact = node["impact"]
    print(
        f"== {branch}: {node['status']} {node['name']} ops={node['operations']['count']} expected_version={node['expected_version']}"
    )
    if impact is None:
        print("   no impact")
        return
    print(
        f"   impact {impact['status']} out_of_date={impact['out_of_date']} data_changed={impact['data_changed']} error={impact['error']} schema_error={impact['schema_error']}"
    )
    for invalid in impact["invalid_operations"]:
        print(
            f"   invalid operation {invalid['position']} {invalid['reason']} current={str(invalid['current_value'])[:80]}"
        )
    for step in impact["steps"]["edges"]:
        step = step["node"]
        print(
            f"   step {step['status']} migrations={step['migrations']['count']} validations={step['validations']['count']}"
        )
        for m in step["migrations"]["edges"][:8]:
            m = m["node"]
            print(
                f"     migration {m['migration_name']} {m['schema_kind']}.{m['field_name']} {m['status']} counts={m['kind_counts']} unknown={m['kind_counts_unknown_reason']}"
            )
        for v in step["validations"]["edges"]:
            v = v["node"]
            if v["result"] != "PASSED":
                print(
                    f"     validation {v['constraint_name']} {v['schema_kind']}.{v['field_name']} {v['result']} failing={v['failing_nodes']['total']}"
                )


def apply_staged(branch: str, timeout: float = 900) -> dict[str, Any]:
    """Apply the staged schema change of the branch and wait until its apply application ends."""
    schema_change_id = staged(branch)["id"]
    result = gql(
        "mutation($id: String!) { SchemaChangeStagedApply(schema_change_id: $id) { ok task { id } } }",
        {"id": schema_change_id},
        branch=branch,
        check=False,
    )
    print(f"  apply on {branch}: {json.dumps(result)[:300]}")
    query = """{ InfrahubSchemaChange(limit: 50) { edges { node { id name status version
      steps { edges { node { status error application { type status error } migrations { count } } } } } } } }"""
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        for edge in gql(query, branch=branch)["data"]["InfrahubSchemaChange"]["edges"]:
            node = edge["node"]
            if node["id"] != schema_change_id:
                continue
            applies = [
                s["node"]
                for s in node["steps"]["edges"]
                if s["node"]["application"] and s["node"]["application"]["type"] == "APPLY"
            ]
            if applies and applies[-1]["application"]["status"] != "RUNNING":
                print(
                    f"  apply ended: schema change {node['status']} v{node['version']}, application {applies[-1]['application']['status']}: {str(applies[-1]['application']['error'])[:300]}"
                )
                return node
        time.sleep(5)
    raise TimeoutError(f"apply of {branch} did not end")


if __name__ == "__main__":
    print(json.dumps(gql(sys.argv[2], branch=sys.argv[1]), indent=1))
