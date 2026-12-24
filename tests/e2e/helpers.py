"""Shared helpers for the pytest-playwright e2e suite (fully async).

Python ports of frontend/app/tests/utils.ts and
frontend/app/tests/e2e/utils/graphql.ts so the behaviour matches the legacy
TypeScript suite. Everything runs on pytest-asyncio's session event loop,
shared with pytest-playwright-asyncio's browser fixtures.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from constants import AUTHENTICATED_MENU_TRIGGER
from playwright.async_api import expect

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub_sdk import InfrahubClient
    from playwright.async_api import Locator, Page, Response

# docs/docs/media relative to the repo root (helpers.py is tests/e2e/helpers.py).
_DOCS_MEDIA_DIR = Path(__file__).resolve().parents[2] / "docs" / "docs" / "media"

_RESPONSE_DELAY = int(os.environ.get("INFRAHUB_TESTING_RESPONSE_DELAY") or "0")

_TASK_FINAL_STATES = {"COMPLETED", "FAILED", "CRASHED", "CANCELLED"}
# The link keeps the page's branch query parameter after the task id.
_TASK_HREF = re.compile(r"/tasks/([0-9a-f-]+)(?:\?|$)")

_TASK_STATE_QUERY = """
query TaskState($id: String!) {
  InfrahubTask(ids: [$id]) {
    edges {
      node {
        state
      }
    }
  }
}
"""


class Deadline:
    """Bound a reload-until-condition poll loop.

    The legacy TS suite relied on Playwright's per-test timeout (3 min in CI) to
    bound its ``while (...) reload()`` loops; this suite deliberately runs without
    a per-test timeout, so an async effect that never materializes (artifact
    generation, activity-log propagation, profile refresh) would otherwise spin
    until the CI job ceiling and take the whole run down with it. Await ``tick()``
    on every iteration: it pauses briefly (the loop conditions are
    immediate-return locator checks) and fails the test once the deadline
    expires. The budget doubles in response-delay mode, mirroring the widened
    ``expect`` timeout.
    """

    def __init__(self, waiting_for: str, timeout: float = 180.0) -> None:
        self._waiting_for = waiting_for
        self._timeout = timeout * (2 if _RESPONSE_DELAY else 1)
        self._expires_at = time.monotonic() + self._timeout

    async def tick(self, pause: float = 0.5) -> None:
        if time.monotonic() >= self._expires_at:
            raise AssertionError(f"Timed out after {self._timeout:.0f}s waiting for {self._waiting_for}")
        await asyncio.sleep(pause)


def generate_random_branch_name(prefix: str = "") -> str:
    """Port of generateRandomBranchName: a random suffix to avoid collisions.

    The suffix must stay hexadecimal. Playwright's ``name`` option substring-matches, and the
    branch selector renders the current branch name on every page, so a suffix that spells a word
    the suites locate by ("save", "name", "path", "main", ...) makes that locator match two
    elements and the test dies with a strict-mode violation. None of those names are spellable in
    hex; a wider alphabet reintroduces the flake at roughly one branch in twelve thousand.
    """
    return f"{prefix}{uuid.uuid4().hex[:12]}"


async def save_screenshot_for_docs(page: Page, filename: str) -> None:
    """Port of saveScreenshotForDocs: capture a docs screenshot.

    No-op unless UPDATE_DOCS_SCREENSHOTS is set (matching the TS helper).
    """
    if not os.environ.get("UPDATE_DOCS_SCREENSHOTS"):
        return
    # The published documentation is written against the light theme, while a test may have chosen
    # or emulated dark. Without pinning it here, a regeneration run would quietly turn those
    # screenshots dark.
    await page.evaluate(
        """() => {
            localStorage.setItem("infrahub.theme.choice", "light");
            window.dispatchEvent(new StorageEvent("storage", { key: "infrahub.theme.choice" }));
        }"""
    )
    # The flip re-renders every theme consumer (diagrams and the sandbox rebuild whole subtrees),
    # so settle the network and let two frames paint before capturing.
    await page.wait_for_load_state("networkidle")
    await wait_for_two_frames(page)
    await page.screenshot(path=str(_DOCS_MEDIA_DIR / f"{filename}.png"), animations="disabled")


async def wait_for_two_frames(page: Page) -> None:
    """Wait until the page has painted twice, so the renders and effects that pending updates start have run."""
    await page.evaluate("() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))")


def graphql_operation(name: str) -> Callable[[Response], bool]:
    """Match the response of the GraphQL request that names the operation."""

    def matches(response: Response) -> bool:
        return "/graphql" in response.url and name in (response.request.post_data or "")

    return matches


async def open_actions_menu(page: Page, after_operation: str | None = None) -> None:
    """Open a node's Actions menu, waiting for the named GraphQL operation the menu sends when given.

    Waiting for the request that decides whether a section of the menu renders keeps an absence check
    from passing before the section had a chance to render.
    """
    menu_button = page.get_by_test_id("object-details-menu")
    if after_operation is None:
        await menu_button.click()
    else:
        async with page.expect_response(graphql_operation(after_operation)) as response_info:
            await menu_button.click()
        await (await response_info.value).finished()
    await expect(page.get_by_role("menuitem", name="Copy ID")).to_be_visible()


def get_data_table_row(page: Page, name: str) -> Locator:
    """Port of getDataTableRow: the data-table row containing a link with the exact name."""
    return page.get_by_test_id("data-table-row").filter(has=page.get_by_role("link", name=name, exact=True))


async def select_pool(page: Page, pool_name: str) -> None:
    """Switch a pool-backed field to its pool tab and select the pool by name.

    The "open the resource-pool dropdown, then click the named pool" pair is
    identical across every from-pool allocation flow (IPAM create, object
    create / relationship / bulk-edit, object templates), so it lives here once.
    Callers keep their own surrounding navigation, field fills and assertions.
    """
    await page.get_by_role("tab", name="From pool").click()
    await page.get_by_test_id("select-open-pool-option-button").click()
    await page.get_by_role("option", name=pool_name).click()


async def login(page: Page, username: str, password: str) -> None:
    """Port of the auth.setup.ts UI login flow.

    Navigates to /login, optionally opens the credentials form (SSO-enabled UI),
    fills the credentials, submits, and waits for the authenticated user menu.
    """
    await page.goto("/login")
    await expect(page.get_by_text("Log in to your account")).to_be_visible()

    # In SSO-enabled deployments the credentials form is hidden behind this button.
    credentials_button = page.get_by_role("button", name="Log in with your credentials")
    if await credentials_button.is_visible():
        await credentials_button.click()

    await page.get_by_label("Username").fill(username)
    await page.get_by_label("Password").fill(password)
    await page.get_by_role("button", name="Log in", exact=True).click()

    await expect(page.get_by_test_id(AUTHENTICATED_MENU_TRIGGER)).to_be_visible()


async def select_combobox_option(page: Page, label: str, option: str) -> None:
    """Open a Combobox by its accessible name and pick an option by its exact label.

    The preference forms use a searchable Combobox — a button trigger (its
    accessible name is ``label``) that opens a dialog holding a searchbox and a
    listbox. Typing into the search narrows the list, which the virtualized
    timezone picker needs (only rendered options are in the DOM) and the short
    date-format list tolerates. The option is then clicked by its exact label, so
    a value that is a prefix of another (``yyyy-MM-dd HH:mm`` vs
    ``yyyy-MM-dd HH:mm:ss``) still resolves unambiguously.
    """
    await page.get_by_role("button", name=label, exact=True).click()
    dialog = page.get_by_role("dialog", name=label)
    await dialog.get_by_role("searchbox").fill(option)
    await dialog.get_by_role("option", name=option, exact=True).click()


class BranchAPI:
    """Port of tests/e2e/utils/graphql.ts branch helpers.

    Mirrors createBranchAPI / mergeBranchAPI / deleteBranchAPI.
    The legacy helper POSTed raw GraphQL mutations to ``${INFRAHUB_ADDRESS}/graphql``
    with the admin ``X-INFRAHUB-KEY`` token. Here we drive the equivalent
    mutations through the async SDK client, which authenticates with the same
    admin credentials. Used by specs to create/merge/delete throwaway branches
    via the API (instead of the UI) in setup/teardown.
    """

    def __init__(self, client: InfrahubClient) -> None:
        self._client = client

    async def create(self, name: str, *, sync_with_git: bool = False) -> None:
        await self._client.branch.create(branch_name=name, sync_with_git=sync_with_git)

    async def merge(self, name: str) -> bool:
        return await self._client.branch.merge(branch_name=name)

    async def delete(self, name: str) -> bool:
        return await self._client.branch.delete(branch_name=name)


async def get_group_member_ids(client: InfrahubClient, group_name: str, branch: str) -> dict[str, str]:
    """Return the ID of each device in a standard group, keyed by device name."""
    group = await client.get(kind="CoreStandardGroup", name__value=group_name, branch=branch)
    devices = await client.filters(kind="InfraDevice", member_of_groups__ids=[group.id], branch=branch)
    return {device.name.value: device.id for device in devices}


async def get_check_last_runs(
    client: InfrahubClient, definition_name: str, branch: str
) -> dict[str | None, str | None]:
    """Return when each check instance of a check definition last ran, keyed by the ID of the node it checks.

    The instance of a global check checks no node, so its key is None.
    """
    definition = await client.get(kind="CoreCheckDefinition", name__value=definition_name, branch=branch)
    instances = await client.filters(
        kind="CoreCheckInstance", definition__ids=[definition.id], include=["object"], branch=branch
    )
    return {instance.object.id: instance.last_run_at.value for instance in instances}


async def wait_for_new_runs(
    client: InfrahubClient,
    definition_name: str,
    branch: str,
    before: dict[str | None, str | None],
    keys: tuple[str | None, ...],
) -> dict[str | None, str | None]:
    """Wait until the check instance of each key has a `last_run_at` that differs from the one in `before`.

    Return the `last_run_at` of every check instance of the definition once they all have.
    """
    deadline = Deadline(f"a new run of {definition_name} for {sorted(map(str, keys))} on {branch}")
    while True:
        after = await get_check_last_runs(client, definition_name, branch)
        if all(after.get(key) and after.get(key) != before.get(key) for key in keys):
            return after
        await deadline.tick(pause=2)


async def read_task_id(link: Locator) -> str:
    """Return the ID of the task that the task link of a run notification opens."""
    await expect(link).to_have_attribute("href", _TASK_HREF)
    match = _TASK_HREF.search(await link.get_attribute("href") or "")
    assert match is not None
    return match.group(1)


async def wait_for_task_end(client: InfrahubClient, task_id: str) -> str:
    """Wait until the task reaches a final state and return that state."""
    deadline = Deadline(f"task {task_id} to end")
    while (state := await _read_task_state(client, task_id)) not in _TASK_FINAL_STATES:
        await deadline.tick(pause=2)
    return state


async def _read_task_state(client: InfrahubClient, task_id: str) -> str:
    response = await client.execute_graphql(
        query=_TASK_STATE_QUERY, variables={"id": task_id}, tracker="query-task-state"
    )
    return response["InfrahubTask"]["edges"][0]["node"]["state"]
