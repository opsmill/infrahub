import re
import shutil
from pathlib import Path
from typing import Any, Generator
from unittest.mock import AsyncMock, patch

import anyio
import pytest
import ujson
from git import Repo
from infrahub_sdk import Config, InfrahubClient
from infrahub_sdk.branch import BranchData
from infrahub_sdk.node import InfrahubNode
from infrahub_sdk.schema import NodeSchemaAPI
from infrahub_sdk.schema import SchemaRootAPI as ClientSchemaRoot
from infrahub_sdk.uuidt import UUIDT
from pytest_httpx import HTTPXMock

from infrahub import config
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot, core_models
from infrahub.database import InfrahubDatabase
from infrahub.git import InfrahubRepository
from infrahub.git.repository import InfrahubReadOnlyRepository
from infrahub.utils import find_first_file_in_directory, get_fixtures_dir
from tests.conftest import TestHelper
from tests.helpers.git import clone_repository
from tests.helpers.test_client import dummy_async_request


@pytest.fixture
def no_import_sync_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every remote branch is a candidate for import, whatever the environment configures."""
    monkeypatch.setattr(config.SETTINGS.git, "import_sync_branch_names", [])


@pytest.fixture
def client() -> InfrahubClient:
    return InfrahubClient(config=Config(address="http://mock", insert_tracker=True))


@pytest.fixture
def mock_branch_all() -> Generator[AsyncMock]:
    """Answer the sync's listing of Infrahub branches with the branches the test registered, all of them open.

    The sync reads the listing to skip merged branches and to name the branches it advances.
    """

    async def list_registered_branches() -> dict[str, BranchData]:
        return {
            name: BranchData(
                id=str(branch.uuid),
                name=name,
                sync_with_git=branch.sync_with_git,
                is_default=branch.is_default,
                has_schema_changes=False,
                branched_from=str(branch.branched_from),
            )
            for name, branch in registry.branch.items()
        }

    with patch(
        "infrahub_sdk.branch.InfrahubBranchManager.all", new_callable=AsyncMock, side_effect=list_registered_branches
    ) as mock:
        yield mock


@pytest.fixture
def git_upstream_repo_02(git_upstream_repo_01: dict[str, str | Path]) -> dict[str, str | Path]:
    """Delete all the branches but the main branch from git_upstream_repo_01"""
    repo = Repo(git_upstream_repo_01["path"])

    for local_branch in repo.refs:
        if local_branch.is_remote() or str(local_branch) == "main":
            continue

        repo.git.branch("-D", str(local_branch))

    return git_upstream_repo_01


@pytest.fixture
def git_upstream_repo_03(git_upstream_repo_01: dict[str, str | Path]) -> dict[str, str | Path]:
    """Delete all the branches but the main branch and the branch branch01 from git_upstream_repo_01"""
    repo = Repo(git_upstream_repo_01["path"])

    for local_branch in repo.refs:
        if local_branch.is_remote() or str(local_branch) in {"main", "branch01"}:
            continue

        repo.git.branch("-D", str(local_branch))

    return git_upstream_repo_01


@pytest.fixture
async def git_repo_01_read_only(
    client: InfrahubClient, git_upstream_repo_01: dict[str, str | Path], git_repos_dir: Path
) -> InfrahubReadOnlyRepository:
    """Git Repository with git_upstream_repo_01 as remote"""
    return await InfrahubReadOnlyRepository.new(
        id=UUIDT.new(),
        name=git_upstream_repo_01["name"],
        location=str(git_upstream_repo_01["path"]),
        ref="branch01",
        infrahub_branch_name="main",
        client=InfrahubClient(config=Config(requester=dummy_async_request)),
    )


@pytest.fixture
async def git_repo_01_w_client(git_repo_01: InfrahubRepository, client: InfrahubClient) -> InfrahubRepository:
    """Same as fixture git_repo_01 but with a Infrahub client initialized."""
    git_repo_01.client = client
    return git_repo_01


@pytest.fixture
async def git_repo_02(git_upstream_repo_02: dict[str, str | Path], git_repos_dir: Path) -> InfrahubRepository:
    """Git Repository with git_upstream_repo_02 as remote"""
    return await clone_repository(
        id=UUIDT.new(),
        name=git_upstream_repo_02["name"],
        location=str(git_upstream_repo_02["path"]),
        client=InfrahubClient(config=Config(requester=dummy_async_request)),
    )


@pytest.fixture
async def git_repo_03(
    client: InfrahubClient, git_upstream_repo_03: dict[str, str | Path], git_repos_dir: Path
) -> InfrahubRepository:
    """Git Repository with git_upstream_repo_03 as remote"""
    return await clone_repository(
        id=UUIDT.new(),
        name=git_upstream_repo_03["name"],
        location=str(git_upstream_repo_03["path"]),
        client=InfrahubClient(config=Config(requester=dummy_async_request)),
    )


@pytest.fixture
async def git_repo_03_w_client(git_repo_03: InfrahubRepository, client: InfrahubClient) -> InfrahubRepository:
    """Same as fixture git_repo_03 but with a Infrahub client initialized."""
    git_repo_03.client = client
    return git_repo_03


@pytest.fixture
async def git_repo_04(
    client: InfrahubClient, git_upstream_repo_03: dict[str, str | Path], git_repos_dir: Path, branch01: BranchData
) -> InfrahubRepository:
    """Git Repository with git_upstream_repo_03 as remote.

    The repo has 2 local branches: main and branch01.
    The content of the branch branch01 has been updated after the repo has been initialized
    to generate a diff between the local and the remote branch branch01.
    """
    repo = await clone_repository(
        id=UUIDT.new(),
        name=git_upstream_repo_03["name"],
        location=str(git_upstream_repo_03["path"]),
        client=InfrahubClient(config=Config(requester=dummy_async_request)),
    )
    await repo.create_branch_in_git(branch_name=branch01.name, branch_id=branch01.id)

    # Checkout branch01 in the upstream repo after the repo has been cloned
    # Update the first file at the top level and commit the change in the branch
    upstream = Repo(git_upstream_repo_03["path"])
    upstream.git.checkout("branch01")

    first_file = find_first_file_in_directory(git_upstream_repo_03["path"])
    assert first_file
    async with await anyio.open_file(first_file, mode="a", encoding="utf-8") as file:
        await file.write("new line\n")
    upstream.index.add([first_file])
    upstream.index.commit("Change first file")

    upstream.git.checkout("main")

    await repo.fetch()

    return repo


@pytest.fixture
async def git_repo_05(
    client: InfrahubClient, git_upstream_repo_01: dict[str, str | Path], git_repos_dir: Path
) -> InfrahubRepository:
    """Git Repository with git_upstream_repo_01 as remote.

    The repo has 1 local: main.
    The content of the main branch has been updated after the repo has been initialized
    to generate a diff between the local and the remote branch main.
    """
    repo = await clone_repository(
        id=UUIDT.new(),
        name=git_upstream_repo_01["name"],
        location=str(git_upstream_repo_01["path"]),
        client=InfrahubClient(config=Config(requester=dummy_async_request)),
    )

    # Update the first file at the top level and commit the change in the branch
    upstream = Repo(git_upstream_repo_01["path"])
    first_file = find_first_file_in_directory(git_upstream_repo_01["path"])
    assert first_file
    async with await anyio.open_file(first_file, mode="a", encoding="utf-8") as file:
        await file.write("new line\n")
    upstream.index.add([first_file])
    upstream.index.commit("Change first file")

    await repo.fetch()

    return repo


@pytest.fixture
async def git_repo_06(
    client: InfrahubClient, git_upstream_repo_01: dict[str, str | Path], git_repos_dir: Path, branch01: BranchData
) -> InfrahubRepository:
    """Git Repository with git_upstream_repo_01 as remote.

    The repo has 2 local branches: main and branch01.
    The content of the branch branch01 has been updated both locally and in the remote
    after the repo has been initialized to generate a conflict between the local and the
    remote branch branch01.
    """
    repo = await clone_repository(
        id=UUIDT.new(),
        name=git_upstream_repo_01["name"],
        location=str(git_upstream_repo_01["path"]),
        client=InfrahubClient(config=Config(requester=dummy_async_request)),
    )
    await repo.create_branch_in_git(branch_name=branch01.name, branch_id=branch01.id)

    # Checkout branch01 in the upstream repo after the repo has been cloned
    # Update the first file at the top level and commit the change in the branch
    upstream = Repo(git_upstream_repo_01["path"])
    upstream.git.checkout(branch01.name)

    first_file = find_first_file_in_directory(git_upstream_repo_01["path"])
    assert first_file
    async with await anyio.open_file(first_file, mode="a", encoding="utf-8") as file:
        await file.write("new line\n")
    upstream.index.add([first_file])
    upstream.index.commit("Change first file")

    upstream.git.checkout("main")

    # Update the local branch branch01 to create a conflict.
    branch_wt = repo.get_worktree(identifier=branch01.name)
    branch_repo = Repo(branch_wt.directory)
    first_file = find_first_file_in_directory(branch_wt.directory)
    assert first_file
    async with await anyio.open_file(first_file, mode="a", encoding="utf-8") as file:
        await file.write("not the same line\n")
    branch_repo.index.add([first_file])
    branch_repo.index.commit("Change first file in main")

    await repo.fetch()

    return repo


@pytest.fixture
async def git_repo_07(
    client: InfrahubClient,
    git_upstream_repo_03: dict[str, str | Path],
    git_repos_dir: Path,
    branch01: BranchData,
    branch02: BranchData,
) -> InfrahubRepository:
    """Git Repository with git_upstream_repo_03 as remote.

    The repo has 3 local branches: main, branch01 and branch02.
    After the repo has been initialized:
    - branch01 has been updated both locally and in the remote with different changes to the
      same file, so pulling branch01 fails with a conflict.
    - branch02 has been updated in the remote only, so pulling branch02 is a clean fast-forward.
    """
    upstream = Repo(git_upstream_repo_03["path"])

    # Create branch02 in the remote with a dedicated file so it cannot conflict with main
    upstream.git.checkout("-b", "branch02", "main")
    branch02_file = Path(git_upstream_repo_03["path"]) / "branch02-file.txt"
    branch02_file.write_text("initial content\n", encoding="utf-8")
    upstream.index.add([str(branch02_file)])
    upstream.index.commit("Add branch02 file")
    upstream.git.checkout("main")

    repo = await clone_repository(
        id=UUIDT.new(),
        name=git_upstream_repo_03["name"],
        location=str(git_upstream_repo_03["path"]),
        client=InfrahubClient(config=Config(requester=dummy_async_request)),
    )
    await repo.create_branch_in_git(branch_name=branch01.name, branch_id=branch01.id)
    await repo.create_branch_in_git(branch_name=branch02.name, branch_id=branch02.id)

    # Update the first file of branch01 in the remote
    upstream.git.checkout(branch01.name)
    first_file = find_first_file_in_directory(Path(git_upstream_repo_03["path"]))
    assert first_file
    async with await anyio.open_file(first_file, mode="a", encoding="utf-8") as file:
        await file.write("remote line\n")
    upstream.index.add([first_file])
    upstream.index.commit("Change first file in the remote")
    upstream.git.checkout("main")

    # Update the same file of branch01 locally with a different change to create a conflict on pull
    branch_wt = repo.get_worktree(identifier=branch01.name)
    branch_repo = Repo(branch_wt.directory)
    local_first_file = find_first_file_in_directory(branch_wt.directory)
    assert local_first_file
    async with await anyio.open_file(local_first_file, mode="a", encoding="utf-8") as file:
        await file.write("local line\n")
    branch_repo.index.add([local_first_file])
    branch_repo.index.commit("Change first file locally")

    # Advance branch02 in the remote with a fast-forward commit
    upstream.git.checkout("branch02")
    async with await anyio.open_file(branch02_file, mode="a", encoding="utf-8") as file:
        await file.write("new line\n")
    upstream.index.add([str(branch02_file)])
    upstream.index.commit("Change branch02 file")
    upstream.git.checkout("main")

    await repo.fetch()

    return repo


@pytest.fixture
async def git_repo_jinja(
    client: InfrahubClient, git_upstream_repo_02: dict[str, str | Path], git_repos_dir: Path, branch01: BranchData
) -> InfrahubRepository:
    """Git Repository with git_upstream_repo_02 as remote.

    The repo has 2 local branches: main and branch01.
    The main branch contains 2 jinja templates, 1 valid and 1 not valid.
    The content of the first (valid) template has been modified in the branch branch01.

    TODO At some point if would be good to include all these changes in the base repository
    """
    upstream = Repo(git_upstream_repo_02["path"])

    files_to_add = [
        {
            "name": "template01.tpl.j2",
            "content": """
{% for item in data["items"] %}
{{ item }}
{% endfor %}
""",
        },
        {
            "name": "template02.tpl.j2",
            "content": """
{% for item in data["items"] %}
{{ item }}
{% end %}
""",
        },
    ]

    for file_to_add in files_to_add:
        file_path = git_upstream_repo_02["path"] / file_to_add["name"]
        file_path.write_text(file_to_add["content"], encoding="utf-8")

        upstream.index.add(file_to_add["name"])
    upstream.index.commit("Add 2 Jinja templates")

    # Create a new branch branch01
    #  Update the first jinja template in the branch
    upstream.git.branch(branch01.name)
    upstream.git.checkout(branch01.name)

    file_to_add = files_to_add[0]
    file_path = git_upstream_repo_02["path"] / file_to_add["name"]
    new_content = """
{% for item in data["items"] %}
 - {{ item }} -
{% endfor %}
"""
    file_path.write_text(new_content, encoding="utf-8")
    upstream.index.add(file_to_add["name"])
    upstream.index.commit("Update the first jinja template in the branch")
    upstream.git.checkout("main")

    # Clone the repo and create a local branch for branch01
    repo = await clone_repository(
        id=UUIDT.new(),
        name=git_upstream_repo_02["name"],
        location=str(git_upstream_repo_02["path"]),
        client=InfrahubClient(config=Config(requester=dummy_async_request)),
    )
    await repo.create_branch_in_git(branch_name=branch01.name, branch_id=branch01.id)

    return repo


@pytest.fixture
async def git_repo_jinja_w_client(git_repo_jinja: InfrahubRepository, client: InfrahubClient) -> InfrahubRepository:
    git_repo_jinja.client = client
    return git_repo_jinja


@pytest.fixture
async def git_repo_checks(
    client: InfrahubClient, git_upstream_repo_02: dict[str, str | Path], git_repos_dir: Path
) -> InfrahubRepository:
    """Git Repository with git_upstream_repo_02 as remote.

    The repo has 1 local branch: main.
    The main branch contains 2 checks: check01 and check02.
    Check01 always return False and check02 is not valid.
    """
    checks_fixture_dir = get_fixtures_dir() / "checks"
    upstream = Repo(git_upstream_repo_02["path"])

    files_to_copy = ["check01.py", "check02.py"]

    for file_to_copy in files_to_copy:
        shutil.copyfile(checks_fixture_dir / file_to_copy, git_upstream_repo_02["path"] / file_to_copy)
        upstream.index.add(file_to_copy)

    upstream.index.commit("Add 2 checks files")

    return await clone_repository(
        id=UUIDT.new(),
        name=git_upstream_repo_02["name"],
        location=str(git_upstream_repo_02["path"]),
        client=InfrahubClient(config=Config(requester=dummy_async_request)),
    )


@pytest.fixture
async def git_repo_transforms(
    client: InfrahubClient, git_upstream_repo_02: dict[str, str | Path], git_repos_dir: Path
) -> InfrahubRepository:
    """Git Repository with git_upstream_repo_02 as remote.

    The repo has 1 local branch: main.
    The main branch contains 3 transforms: transform01, transform02 and transform03.
    Transform01 will change to uppercase the keys in the data dict always, Transform02 is not valid and
    Transform03 returns no payload.
    """
    checks_fixture_dir = get_fixtures_dir() / "transforms"
    upstream = Repo(git_upstream_repo_02["path"])

    files_to_copy = ["transform01.py", "transform02.py", "transform03.py"]

    for file_to_copy in files_to_copy:
        shutil.copyfile(checks_fixture_dir / file_to_copy, git_upstream_repo_02["path"] / file_to_copy)
        upstream.index.add(file_to_copy)

    upstream.index.commit("Add 3 Transforms files")

    return await clone_repository(
        id=UUIDT.new(),
        name=git_upstream_repo_02["name"],
        location=str(git_upstream_repo_02["path"]),
        client=InfrahubClient(config=Config(requester=dummy_async_request)),
    )


@pytest.fixture
async def git_repo_transforms_w_client(
    git_repo_transforms: InfrahubRepository, client: InfrahubClient
) -> InfrahubRepository:
    git_repo_transforms.client = client
    return git_repo_transforms


@pytest.fixture
async def mock_branches_list_query(httpx_mock: HTTPXMock) -> HTTPXMock:
    response = {
        "data": {
            "Branch": [
                {
                    "id": "eca306cf-662e-4e03-8180-2b788b191d3c",
                    "name": "main",
                    "sync_with_git": True,
                    "is_default": True,
                    "origin_branch": None,
                    "branched_from": "2023-02-17T09:30:17.811719Z",
                    "is_isolated": False,
                    "has_schema_changes": False,
                },
                {
                    "id": "7d9f817a-b958-4e76-8528-8afd0c689ada",
                    "name": "cr1234",
                    "sync_with_git": False,
                    "is_default": False,
                    "origin_branch": "main",
                    "branched_from": "2023-02-17T09:30:17.811719Z",
                    "is_isolated": False,
                    "has_schema_changes": False,
                },
            ]
        }
    }

    httpx_mock.add_response(method="POST", json=response, match_headers={"X-Infrahub-Tracker": "query-branch-all"})
    return httpx_mock


@pytest.fixture
async def mock_repositories_query(httpx_mock: HTTPXMock) -> HTTPXMock:
    response1 = {
        "data": {
            InfrahubKind.REPOSITORY: {
                "edges": [
                    {
                        "node": {
                            "__typename": "CoreRepository",
                            "id": "9486cfce-87db-479d-ad73-07d80ba96a0f",
                            "name": {"value": "infrahub-test-fixture-01"},
                            "location": {"value": "git@github.com:mock/infrahub-test-fixture-01.git"},
                            "commit": {"value": "aaaaaaaaaaaaaaaaaaaa"},
                            "internal_status": {"value": "active"},
                        }
                    }
                ]
            }
        }
    }
    response2 = {
        "data": {
            InfrahubKind.REPOSITORY: {
                "edges": [
                    {
                        "node": {
                            "__typename": "CoreRepository",
                            "id": "9486cfce-87db-479d-ad73-07d80ba96a0f",
                            "name": {"value": "infrahub-test-fixture-01"},
                            "location": {"value": "git@github.com:mock/infrahub-test-fixture-01.git"},
                            "commit": {"value": "bbbbbbbbbbbbbbbbbbbb"},
                            "internal_status": {"value": "active"},
                        }
                    }
                ]
            }
        }
    }

    httpx_mock.add_response(method="POST", url="http://mock/graphql/main", json=response1)
    httpx_mock.add_response(method="POST", url="http://mock/graphql/cr1234", json=response2)
    return httpx_mock


@pytest.fixture
async def mock_add_branch01_query(httpx_mock: HTTPXMock) -> HTTPXMock:
    response = {
        "data": {
            "BranchCreate": {
                "ok": True,
                "object": {
                    "id": "8927425e-fd89-482a-bcec-aad267eb2c66",
                    "name": "branch01",
                    "is_default": False,
                    "sync_with_git": True,
                    "description": "",
                    "branched_from": "2023-02-17T09:30:17.811719Z",
                    "is_isolated": False,
                    "has_schema_changes": False,
                },
            }
        }
    }

    httpx_mock.add_response(
        method="POST", json=response, match_headers={"X-Infrahub-Tracker": "mutation-branch-create"}
    )
    return httpx_mock


@pytest.fixture
async def mock_gql_query_my_query(httpx_mock: HTTPXMock) -> HTTPXMock:
    response = {"data": {"mock": []}}

    httpx_mock.add_response(
        method="POST", json=response, url="http://mock/api/query/my_query?branch=main&update_group=false"
    )
    return httpx_mock


@pytest.fixture
async def gql_query_data_01() -> dict:
    return {
        "node": {
            "id": "rrrrrrrr-rrrr-rrrr-rrrr-rrrrrrrrrrrr",
            "display_label": "MyQuery",
            "name": {"is_protected": False, "owner": None, "source": None, "value": "MyQuery"},
            "description": {"is_protected": False, "owner": None, "source": None, "value": None},
            "query": {
                "is_protected": False,
                "owner": None,
                "source": None,
                "value": "query MyQuery { location { edges { node { name { value }}}}}",
            },
        }
    }


@pytest.fixture
async def gql_query_data_02() -> dict:
    return {
        "node": {
            "id": "mmmmmmmm-nnnn-bbbb-vvvv-cccccccccccc",
            "display_label": "MyOtherQuery",
            "name": {"is_protected": False, "owner": None, "source": None, "value": "MyQuery"},
            "description": {"is_protected": False, "owner": None, "source": None, "value": None},
            "query": {
                "is_protected": False,
                "owner": None,
                "source": None,
                "value": "query MyOtherQuery { location { edges { node { name { value }}}}}",
            },
        }
    }


@pytest.fixture
async def mock_schema_query_01(helper: TestHelper, httpx_mock: HTTPXMock) -> HTTPXMock:
    response_text = (helper.get_fixtures_dir() / "schemas" / "schema_01.json").read_text(encoding="UTF-8")

    httpx_mock.add_response(
        method="GET",
        url=re.compile(r"^http://mock/api/schema\?branch=(main|cr1234)"),
        json=ujson.loads(response_text),
        is_reusable=True,
    )
    return httpx_mock


@pytest.fixture
async def mock_schema_query_02(helper: TestHelper, httpx_mock: HTTPXMock) -> HTTPXMock:
    response_text = (helper.get_fixtures_dir() / "schemas" / "schema_02.json").read_text(encoding="UTF-8")

    httpx_mock.add_response(method="GET", url="http://mock/api/schema?branch=main", json=ujson.loads(response_text))
    return httpx_mock


@pytest.fixture
async def mock_check_create(helper: TestHelper, httpx_mock: HTTPXMock) -> HTTPXMock:
    response = {
        "data": {
            f"{InfrahubKind.CHECKDEFINITION}Create": {
                "ok": True,
                "object": {"id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"},
            }
        }
    }

    relationship_input = {
        "data": {"relationship_input": {"inputFields": [{"name": "members", "type": {"kind": "LIST"}}]}}
    }
    httpx_mock.add_response(
        method="POST",
        json=relationship_input,
        match_headers={"X-Infrahub-Tracker": "query-relationship-input"},
    )
    httpx_mock.add_response(method="POST", url=re.compile(r"http(.*){3}mock\/graphql\/.*"), json=response)
    return httpx_mock


@pytest.fixture
async def check_definition_data_01() -> dict:
    return {
        "node": {
            "id": "d32f30f8-1d1e-4dfb-96d9-91234a9ffbe1",
            "display_label": "Check01",
            "name": {
                "value": "Check01",
                "is_protected": True,
                "source": {
                    "id": "0b843de7-9a5e-4330-acee-9991c359f40a",
                    "display_label": "infrahub-demo-edge",
                    "__typename": "Repository",
                },
                "owner": None,
            },
            "description": {
                "value": None,
                "is_protected": False,
                "source": None,
                "owner": None,
            },
            "file_path": {
                "value": "checks/check01/check.py",
                "is_protected": True,
                "source": {
                    "id": "0b843de7-9a5e-4330-acee-9991c359f40a",
                    "display_label": "infrahub-demo-edge",
                    "__typename": "Repository",
                },
                "owner": None,
            },
            "class_name": {
                "value": "Check01",
                "is_protected": True,
                "source": {
                    "id": "0b843de7-9a5e-4330-acee-9991c359f40a",
                    "display_label": "infrahub-demo-edge",
                    "__typename": "Repository",
                },
                "owner": None,
            },
            "timeout": {
                "value": 60,
                "is_protected": True,
                "source": {
                    "id": "0b843de7-9a5e-4330-acee-9991c359f40a",
                    "display_label": "infrahub-demo-edge",
                    "__typename": "Repository",
                },
                "owner": None,
            },
            "fingerprint": {"value": "fingerprint-01", "is_protected": True, "source": None, "owner": None},
            "dependencies": {"value": ["checks/check01/check.py"], "is_protected": True, "source": None, "owner": None},
            "dependencies_complete": {"value": True, "is_protected": True, "source": None, "owner": None},
            "repository": {
                "node": {
                    "id": "0b843de7-9a5e-4330-acee-9991c359f40a",
                    "display_label": "infrahub-demo-edge",
                    "__typename": "Repository",
                },
                "properties": {
                    "is_protected": True,
                    "source": {
                        "id": "0b843de7-9a5e-4330-acee-9991c359f40a",
                        "display_label": "infrahub-demo-edge",
                        "__typename": "Repository",
                    },
                    "owner": None,
                },
            },
            "query": {
                "node": {
                    "id": "rrrrrrrr-rrrr-rrrr-rrrr-rrrrrrrrrrrr",
                    "display_label": "check_backbone_link_redundancy",
                    "__typename": "GraphQLQuery",
                },
                "properties": {
                    "is_protected": True,
                    "source": {
                        "id": "0b843de7-9a5e-4330-acee-9991c359f40a",
                        "display_label": "infrahub-demo-edge",
                        "__typename": "Repository",
                    },
                    "owner": None,
                },
            },
            "tags": {"edges": []},
            "__typename": "Check",
        },
    }


@pytest.fixture
async def gql_query_data_03() -> dict[str, Any]:
    # QUERY
    query_string = """
    query {
        TestPerson {
            edges {
                node {
                    name {
                        value
                    }
                    cars {
                        edges {
                            node {
                                name {
                                    value
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    """

    return {
        "id": "42665742-002b-4f98-b2e0-1ae716c1efbe",
        "type": InfrahubKind.GRAPHQLQUERY,
        "name": {
            "id": "55d01ee8-d839-4cc4-b312-3fbdd935f40b",
            "__typename": "Text",
            "value": "query01",
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "description": {
            "id": "1088765d-92ad-46c3-bfec-bafc74a77682",
            "__typename": "Text",
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "query": {
            "id": "226cec9e-2b01-450b-a5cb-ebfa6c87d736",
            "__typename": "TextArea",
            "value": query_string,
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "__typename": InfrahubKind.GRAPHQLQUERY,
        "display_label": "query01",
    }


@pytest.fixture
async def schema_02(client: InfrahubClient, helper: TestHelper, car_data_01: dict) -> ClientSchemaRoot:
    full_schema = ujson.loads((helper.get_fixtures_dir() / "schemas" / "schema_02.json").read_text(encoding="UTF-8"))

    return ClientSchemaRoot(**full_schema)


@pytest.fixture
async def gql_query_node_03(client: InfrahubClient, gql_query_data_03: dict[str, Any]) -> InfrahubNode:
    backend_schema = next(model for model in SchemaRoot(**core_models).nodes if model.kind == InfrahubKind.GRAPHQLQUERY)
    schema = NodeSchemaAPI(**backend_schema.model_dump())
    return InfrahubNode(client=client, schema=schema, data=gql_query_data_03)


@pytest.fixture
async def mock_gql_query_03(httpx_mock: HTTPXMock) -> HTTPXMock:
    response = {"data": {"key1": "value1", "key2": "value2"}}
    httpx_mock.add_response(
        method="POST", json=response, match_headers={"X-Infrahub-Tracker": "artifact-query-graphql-data"}
    )
    return httpx_mock


@pytest.fixture
async def mock_gql_query_04(httpx_mock: HTTPXMock) -> HTTPXMock:
    response = {"data": {"items": ["consilium", "potum", "album", "magnum"]}}
    httpx_mock.add_response(
        method="POST", json=response, match_headers={"X-Infrahub-Tracker": "artifact-query-graphql-data"}
    )
    return httpx_mock


@pytest.fixture
async def mock_upload_content(httpx_mock: HTTPXMock) -> HTTPXMock:
    response = {"identifier": "ee04f134-a68c-4158-a3c8-3ba5e9cc0c9a", "checksum": "9f60b79b76a902ab130c1313de6a8ac0"}
    httpx_mock.add_response(
        method="POST", json=response, match_headers={"X-Infrahub-Tracker": "artifact-upload-content"}
    )
    return httpx_mock


@pytest.fixture
async def mock_artifact_encryption_check(httpx_mock: HTTPXMock) -> HTTPXMock:
    httpx_mock.add_response(
        method="POST",
        url=re.compile(r".*/api/artifact/[^/]+/encryption\?branch=main$"),
        json={"encryption": "plaintext", "reason": None, "updated": False},
        match_headers={"X-Infrahub-Tracker": "artifact-encryption-check"},
    )
    return httpx_mock


@pytest.fixture
async def artifact_definition_data_01() -> dict[str, Any]:
    return {
        "id": "c4908d78-7b24-45e2-9252-96d0fb3e2c78",
        "type": InfrahubKind.ARTIFACTDEFINITION,
        "name": {
            "id": "8b0423a7-cd5c-4642-b518-db56cc8185c7",
            "__typename": "Text",
            "value": "artifactdef01",
        },
        "artifact_name": {
            "id": "bfca3cdb-d294-4b3a-863a-b74d0a103460",
            "__typename": "Text",
            "value": "myartifact",
        },
        "description": {
            "id": "cb2e8084-8769-4dca-acca-077d15ebb85f",
            "__typename": "Text",
        },
        "parameters": {
            "id": "66e58d66-be81-4ea3-a139-af39a7450055",
            "__typename": "JSON",
            "value": {"name": "name__value"},
        },
        "content_type": {
            "id": "a5acbbb5-c6f7-418e-9f53-c4039d9e5c19",
            "__typename": "Text",
            "value": "application/json",
        },
        "__typename": InfrahubKind.ARTIFACTDEFINITION,
        "display_label": "artifactdef01",
    }


@pytest.fixture
async def artifact_definition_node_01(
    client: InfrahubClient, schema_02: ClientSchemaRoot, artifact_definition_data_01: dict[str, Any]
) -> InfrahubNode:
    schema = next(model for model in schema_02.nodes if model.kind == InfrahubKind.ARTIFACTDEFINITION)
    return InfrahubNode(client=client, schema=schema, data=artifact_definition_data_01)


@pytest.fixture
async def artifact_definition_data_02() -> dict[str, Any]:
    return {
        "id": "c4908d78-7b24-45e2-9252-96d0fb3e2c78",
        "type": InfrahubKind.ARTIFACTDEFINITION,
        "name": {
            "id": "8b0423a7-cd5c-4642-b518-db56cc8185c7",
            "__typename": "Text",
            "value": "artifactdef02",
        },
        "artifact_name": {
            "id": "bfca3cdb-d294-4b3a-863a-b74d0a103460",
            "__typename": "Text",
            "value": "myartifact",
        },
        "description": {
            "id": "cb2e8084-8769-4dca-acca-077d15ebb85f",
            "__typename": "Text",
        },
        "parameters": {
            "id": "66e58d66-be81-4ea3-a139-af39a7450055",
            "__typename": "JSON",
            "value": {"name": "name__value"},
        },
        "content_type": {
            "id": "a5acbbb5-c6f7-418e-9f53-c4039d9e5c19",
            "__typename": "Text",
            "value": "text/plain",
        },
        "__typename": InfrahubKind.ARTIFACTDEFINITION,
        "display_label": "artifactdef02",
    }


@pytest.fixture
async def artifact_definition_node_02(
    client: InfrahubClient, schema_02: ClientSchemaRoot, artifact_definition_data_02: dict[str, Any]
) -> InfrahubNode:
    schema = next(model for model in schema_02.nodes if model.kind == InfrahubKind.ARTIFACTDEFINITION)
    return InfrahubNode(client=client, schema=schema, data=artifact_definition_data_02)


@pytest.fixture
async def artifact_data_01() -> dict[str, Any]:
    return {
        "id": "c4908d78-7b24-45e2-9252-96d0fb3e2c78",
        "type": "CoreArtifact",
        "name": {
            "id": "8b0423a7-cd5c-4642-b518-db56cc8185c7",
            "__typename": "Text",
            "value": "artifact01",
        },
        "content_type": {
            "id": "a5acbbb5-c6f7-418e-9f53-c4039d9e5c19",
            "__typename": "Text",
            "value": "text/plain",
        },
        "status": {
            "id": "qwertyui-c6f7-418e-9f53-c4039d9e5c19",
            "__typename": "Text",
            "value": "Pending",
        },
        "__typename": InfrahubKind.ARTIFACT,
        "display_label": "artifact01",
    }


@pytest.fixture
async def artifact_node_01(
    client: InfrahubClient, schema_02: ClientSchemaRoot, artifact_data_01: dict[str, Any]
) -> InfrahubNode:
    schema = next(model for model in schema_02.nodes if model.kind == InfrahubKind.ARTIFACT)
    return InfrahubNode(client=client, schema=schema, data=artifact_data_01)


@pytest.fixture
async def artifact_data_02() -> dict[str, Any]:
    return {
        "id": "c4908d78-7b24-45e2-9252-96d0fb3e2c78",
        "type": InfrahubKind.ARTIFACT,
        "name": {
            "id": "8b0423a7-cd5c-4642-b518-db56cc8185c7",
            "__typename": "Text",
            "value": "artifact01",
        },
        "content_type": {
            "id": "a5acbbb5-c6f7-418e-9f53-c4039d9e5c19",
            "__typename": "Text",
            "value": "text/plain",
        },
        "status": {
            "id": "qwertyui-c6f7-418e-9f53-c4039d9e5c19",
            "__typename": "Text",
            "value": "Pending",
        },
        "checksum": {"value": "e889b9fab24aab3b23ea01d5342b514a", "__typename": "Text"},
        "storage_id": {"value": "13c8914b-0ac0-4c8c-83ec-a79a1f8ad483", "__typename": "Text"},
        "__typename": InfrahubKind.ARTIFACT,
        "display_label": "artifact01",
    }


@pytest.fixture
async def artifact_node_02(
    client: InfrahubClient, schema_02: ClientSchemaRoot, artifact_data_02: dict[str, Any]
) -> InfrahubNode:
    schema = next(model for model in schema_02.nodes if model.kind == InfrahubKind.ARTIFACT)
    return InfrahubNode(client=client, schema=schema, data=artifact_data_02)


@pytest.fixture
async def transformation_data_01() -> dict:
    return {
        "id": "a0d4c22a-5f60-4bf9-a53f-f9a335420492",
        "type": "CoreTransformPython",
        "file_path": {
            "id": "bad6d5d0-8801-41bc-9c8c-d584b2a47a58",
            "__typename": "Text",
            "value": "transform01.py",
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "class_name": {
            "id": "8dc7b35b-c303-4799-9b31-3252a3609252",
            "__typename": "Text",
            "value": "Transform01",
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "url": {
            "id": "c02141df-52d7-4295-823f-1fda0896344b",
            "__typename": "Text",
            "value": "mytransform",
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "name": {
            "id": "41c4a6e0-b951-476d-a449-ca252a9db851",
            "__typename": "Text",
            "value": "transform01",
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "label": {
            "id": "e28f56f6-ac4d-4fdf-b5d2-9cf2dd9ad6bd",
            "__typename": "Text",
            "value": "Transform01",
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "description": {
            "id": "e287d237-18a2-4e50-9e06-e562cb822b02",
            "__typename": "Text",
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "timeout": {
            "id": "f9acd2fe-d535-48c6-9f3e-cdc4b430b3b5",
            "__typename": "Number",
            "value": 10,
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "convert_query_response": {
            "id": "e53b4f75-3f2d-4aed-98dd-1d6f049b87f4",
            "__typename": "Boolean",
            "value": False,
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "__typename": "CoreTransformPython",
        "display_label": "transform01",
    }


@pytest.fixture
async def transformation_node_01(
    client: InfrahubClient, schema_02: ClientSchemaRoot, transformation_data_01: dict
) -> InfrahubNode:
    schema = next(model for model in schema_02.nodes if model.kind == "CoreTransformPython")
    return InfrahubNode(client=client, schema=schema, data=transformation_data_01)


@pytest.fixture
async def transformation_data_02() -> dict:
    return {
        "id": "70a58c98-6185-4004-b4bf-713baccfdc87",
        "display_label": "device_startup",
        "template_path": {"value": "template01.tpl.j2", "__typename": "TextAttribute"},
        "name": {"value": "mytemplate", "__typename": "TextAttribute"},
        "label": {"value": "My Rendered File", "__typename": "TextAttribute"},
        "description": {"value": "", "__typename": "TextAttri bute"},
        "timeout": {"value": 10, "__typename": "NumberAttribute"},
        "query": {
            "node": {
                "id": "47800bff-adf1-450d-8388-b04ef2ffb129",
                "display_label": "query02",
                "__typename": InfrahubKind.GRAPHQLQUERY,
            },
            "__typename": f"NestedEdged{InfrahubKind.GRAPHQLQUERY}",
        },
        "repository": {
            "node": {
                "id": "7d1ee159-97c7-4787-8728-e10f998d0122",
                "display_label": "test-repo",
                "__typename": InfrahubKind.REPOSITORY,
            },
            "__typename": f"NestedEdged{InfrahubKind.REPOSITORY}",
        },
        "__typename": InfrahubKind.TRANSFORMJINJA2,
    }


@pytest.fixture
async def transformation_node_02(
    client: InfrahubClient, schema_02: ClientSchemaRoot, transformation_data_02: dict
) -> InfrahubNode:
    schema = next(model for model in schema_02.nodes if model.kind == InfrahubKind.TRANSFORMJINJA2)
    return InfrahubNode(client=client, schema=schema, data=transformation_data_02)


@pytest.fixture
async def car_data_01() -> dict:
    return {
        "id": "b663d7a4-5f95-48dd-b04d-e03169e7fcf3",
        "type": "TestElectricCar",
        "nbr_engine": {
            "id": "f6ec8006-cd76-436a-8d68-dec052cc3ff1",
            "__typename": "Number",
            "value": 2,
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "name": {
            "id": "8614f59a-c6ac-469d-96c8-feaa2a773013",
            "__typename": "Text",
            "value": "bolt",
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "nbr_seats": {
            "id": "943e9eca-34c1-4823-a591-27f02d159087",
            "__typename": "Number",
            "value": 2,
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "color": {
            "id": "064005b8-5182-4452-ba0c-7215bfc73cc6",
            "__typename": "Text",
            "value": "#444444",
            "source": None,
            "owner": None,
            "is_protected": False,
        },
        "__typename": "TestElectricCar",
        "display_label": "TestElectricCar(ID: b663d7a4-5f95-48dd-b04d-e03169e7fcf3)",
    }


@pytest.fixture
async def car_node_01(client: InfrahubClient, schema_02: ClientSchemaRoot, car_data_01: dict) -> InfrahubNode:
    schema = next(model for model in schema_02.nodes if model.name == "ElectricCar")
    return InfrahubNode(client=client, schema=schema, data=car_data_01)


@pytest.fixture
async def mock_update_artifact(httpx_mock: HTTPXMock) -> HTTPXMock:
    response = {"data": {"CoreArtifactUpdate": {"ok": True, "object": {"id": "0d9a10bd-77f3-4388-a2fb-3cff9586cbb8"}}}}

    httpx_mock.add_response(
        method="POST", json=response, match_headers={"X-Infrahub-Tracker": "mutation-coreartifact-update"}
    )
    return httpx_mock


@pytest.fixture
def import_sync_branch_names() -> Generator[None]:
    initial_import_sync_branch_names = config.SETTINGS.git.import_sync_branch_names
    config.SETTINGS.git.import_sync_branch_names = ["branch.*"]
    yield
    config.SETTINGS.git.import_sync_branch_names = initial_import_sync_branch_names


@pytest.fixture
async def mock_create_branch_git_repo_01(db: InfrahubDatabase, default_branch: Branch) -> None:
    await create_branch(branch_name="branch01", db=db)
    await create_branch(branch_name="branch02", db=db)
    await create_branch(branch_name="clean-branch", db=db)


@pytest.fixture
async def mock_create_branch_git_repo_03(db: InfrahubDatabase, default_branch: Branch) -> None:
    await create_branch(branch_name="branch01", db=db)


@pytest.fixture
def git_use_explicit_merge_commit_config() -> Generator[None]:
    initial_use_explicit_merge_commit = config.SETTINGS.git.use_explicit_merge_commit
    config.SETTINGS.git.use_explicit_merge_commit = True
    yield
    config.SETTINGS.git.use_explicit_merge_commit = initial_use_explicit_merge_commit
