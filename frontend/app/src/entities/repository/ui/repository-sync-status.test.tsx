import { afterEach, describe, expect, test, vi } from "vitest";

import { getRepositorySyncCountsFromApi } from "@/entities/repository/api/get-repository-sync-counts-from-api";
import { GENERIC_REPOSITORY_KIND } from "@/entities/repository/domain/model/repository";
import { RepositorySyncStatus } from "@/entities/repository/ui/repository-sync-status";

import { renderOnWorkingBranch } from "../../../../tests/components/render";
import { initPointerTracking } from "../../../../tests/components/utils";
import { generateBranch } from "../../../../tests/fake/branch";

vi.mock("@/entities/repository/api/get-repository-sync-counts-from-api");

type CountsResponse = Awaited<ReturnType<typeof getRepositorySyncCountsFromApi>>;

const countsResponse = (total: number, failing: number) =>
  ({ data: { total: { count: total }, failing: { count: failing } } }) as unknown as CountsResponse;

const errorResponse = () =>
  ({ data: null, errors: [{ message: "boom" }] }) as unknown as CountsResponse;

const FAILING_LABEL = "Repositories failed to import on this branch";
const IN_SYNC_LABEL = "All Git repositories are in sync on this branch";
const NO_REPOSITORIES_LABEL = "No Git repositories";
const CHECK_FAILED_LABEL = "Git repository sync status could not be checked";

describe("RepositorySyncStatus", () => {
  const getRepositorySyncCountsFromApiMock = vi.mocked(getRepositorySyncCountsFromApi);

  const mockCounts = ({
    total,
    failing,
  }: {
    total: number | "error";
    failing: number | "error";
  }) => {
    getRepositorySyncCountsFromApiMock.mockImplementation(async () =>
      total === "error" || failing === "error" ? errorResponse() : countsResponse(total, failing)
    );
  };

  const mockNeverSettles = () => {
    getRepositorySyncCountsFromApiMock.mockImplementation(() => new Promise(() => {}));
  };

  const glyphIcon = (component: { container: HTMLElement }) =>
    component.container
      .querySelector('[data-testid="repository-sync-status-glyph"]')
      ?.firstElementChild?.getAttribute("icon");

  const hrefOf = async (component: Awaited<ReturnType<typeof renderOnWorkingBranch>>) =>
    (await component.getByTestId("repository-sync-status").element()).getAttribute("href") ?? "";

  afterEach(() => {
    vi.resetAllMocks();
    vi.useRealTimers();
    window.history.pushState({}, "", "/");
  });

  test("renders the failing appearance with a pulsing dot when a repository is failing", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    mockCounts({ total: 3, failing: 1 });

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);

    // THEN
    await expect.element(component.getByRole("link", { name: FAILING_LABEL })).toBeVisible();
    await expect.element(component.getByTestId("repository-sync-status-pulse")).toBeVisible();
    expect(glyphIcon(component)).toBe("mdi:source-branch");
  });

  test("renders the in-sync appearance with no pulsing dot when repositories are healthy", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    mockCounts({ total: 3, failing: 0 });

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);

    // THEN
    await expect.element(component.getByRole("link", { name: IN_SYNC_LABEL })).toBeVisible();
    expect(
      component.container.querySelector('[data-testid="repository-sync-status-pulse"]')
    ).toBeNull();
    expect(glyphIcon(component)).toBe("mdi:source-branch");
  });

  test("treats a syncing repository as in-sync rather than giving it its own treatment", async () => {
    // GIVEN repositories that are syncing rather than failing
    const branch = generateBranch({ name: "branch1" });
    mockCounts({ total: 2, failing: 0 });

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);

    // THEN
    await expect.element(component.getByRole("link", { name: IN_SYNC_LABEL })).toBeVisible();
  });

  test("stays a link, dimmed, when no repositories are configured", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    mockCounts({ total: 0, failing: 0 });

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);

    // THEN it is reachable rather than disabled: the repository list is still where you go
    const indicator = component.getByRole("link", { name: NO_REPOSITORIES_LABEL });
    await expect.element(indicator).toBeVisible();
    await expect.element(indicator).not.toHaveAttribute("data-disabled");
    await expect.element(indicator).not.toHaveAttribute("aria-disabled");
    await expect.element(indicator).toHaveAttribute("href");
    expect((await indicator.element()).className).toContain("opacity-60");
  });

  test.each([
    ["failing", { total: 3, failing: 1 } as const],
    ["in-sync", { total: 3, failing: 0 } as const],
    ["no-repositories", { total: 0, failing: 0 } as const],
  ])("stays an enabled link with somewhere to go in the %s state", async (_label, counts) => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    mockCounts(counts);

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);

    // THEN
    const indicator = component.getByTestId("repository-sync-status");
    await expect.element(indicator).toBeVisible();
    await expect.element(indicator).not.toHaveAttribute("data-disabled");
    expect((await indicator.element()).getAttribute("href")).toContain(
      `/objects/${GENERIC_REPOSITORY_KIND}`
    );
  });

  test("still explains itself on hover when no repositories are configured", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    mockCounts({ total: 0, failing: 0 });

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);
    const indicator = component.getByRole("link", { name: NO_REPOSITORIES_LABEL });
    await expect.element(indicator).toBeVisible();
    await initPointerTracking(component.locator);
    await indicator.hover();

    // THEN
    await expect
      .element(component.getByRole("tooltip", { name: NO_REPOSITORIES_LABEL }))
      .toBeVisible();
    await initPointerTracking(component.locator);
  });

  test("renders the check-failed appearance when a lookup fails", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    mockCounts({ total: "error", failing: "error" });

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);

    // THEN
    await expect.element(component.getByRole("link", { name: CHECK_FAILED_LABEL })).toBeVisible();
    expect(glyphIcon(component)).toBe("mdi:error-outline");
    const glyph = component.container.querySelector(
      '[data-testid="repository-sync-status-glyph"]'
    )?.firstElementChild;
    expect(glyph?.className).toContain("text-foreground-muted");
    expect(glyph?.className).not.toContain("text-danger");
  });

  test("shows a loading treatment, holding its place, until the first lookup settles", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    mockNeverSettles();

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);

    // THEN
    await expect
      .element(component.getByRole("link", { name: "Checking Git repository sync status" }))
      .toBeVisible();
    const slot = component.container.querySelector('[data-testid="repository-sync-status-glyph"]');
    expect(slot?.className).toContain("size-4");
  });

  test("filters the destination to failures only while something is failing", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1", is_default: false });
    mockCounts({ total: 3, failing: 1 });

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);
    await expect.element(component.getByRole("link", { name: FAILING_LABEL })).toBeVisible();

    // THEN
    const href = await hrefOf(component);
    expect(href).toContain(`/objects/${GENERIC_REPOSITORY_KIND}`);
    expect(decodeURIComponent(href)).toContain("sync_status__value");
    expect(decodeURIComponent(href)).toContain("error-import");
  });

  test("leaves the destination unfiltered when nothing is failing", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1", is_default: false });
    mockCounts({ total: 3, failing: 0 });

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);
    await expect.element(component.getByRole("link", { name: IN_SYNC_LABEL })).toBeVisible();

    // THEN the list is not narrowed to an error that is not there, which would render empty
    expect(decodeURIComponent(await hrefOf(component))).not.toContain("error-import");
  });

  test("leaves the destination unfiltered when no repositories are configured", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1", is_default: false });
    mockCounts({ total: 0, failing: 0 });

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);
    await expect
      .element(component.getByRole("link", { name: NO_REPOSITORIES_LABEL }))
      .toBeVisible();

    // THEN
    expect(decodeURIComponent(await hrefOf(component))).not.toContain("error-import");
  });

  test("includes the branch in the link when the branch is not the default", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1", is_default: false });
    mockCounts({ total: 3, failing: 1 });

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);
    await expect.element(component.getByRole("link", { name: FAILING_LABEL })).toBeVisible();

    // THEN
    expect(decodeURIComponent(await hrefOf(component))).toContain("branch1");
  });

  test("omits the branch from the link on the default branch", async () => {
    // GIVEN
    const branch = generateBranch({ name: "main", is_default: true });
    mockCounts({ total: 3, failing: 1 });

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);
    await expect.element(component.getByRole("link", { name: FAILING_LABEL })).toBeVisible();

    // THEN
    expect(await hrefOf(component)).not.toContain("branch=");
  });

  test("asks about the branch from context, not a branch named in the URL", async () => {
    // GIVEN a different branch in the URL
    const branch = generateBranch({ name: "branch1", is_default: false });
    mockCounts({ total: 3, failing: 1 });
    window.history.pushState({}, "", "/?branch=some-other-branch");

    // WHEN
    await renderOnWorkingBranch(<RepositorySyncStatus />, branch);

    // THEN
    expect(getRepositorySyncCountsFromApiMock).toHaveBeenCalledWith(
      expect.objectContaining({ branchName: "branch1" })
    );
  });

  test("asks about now, ignoring the header time frame", async () => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    mockCounts({ total: 3, failing: 0 });

    // WHEN
    await renderOnWorkingBranch(<RepositorySyncStatus />, branch);

    // THEN
    expect(getRepositorySyncCountsFromApiMock).toHaveBeenCalledWith(
      expect.objectContaining({ atDate: null })
    );
  });

  test("does not carry a time-frame selection into the link", async () => {
    // GIVEN a page already scoped to a past moment
    const branch = generateBranch({ name: "branch1", is_default: false });
    mockCounts({ total: 3, failing: 1 });
    window.history.pushState({}, "", "/?at=2020-01-01T00%3A00%3A00.000Z");

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);
    await expect.element(component.getByRole("link", { name: FAILING_LABEL })).toBeVisible();

    // THEN
    expect(await hrefOf(component)).not.toContain("at=");
  });

  test("keeps a resolved state when the refresh interval fires", async () => {
    // GIVEN
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const branch = generateBranch({ name: "branch1" });
    mockCounts({ total: 3, failing: 1 });
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);
    const indicator = component.getByRole("link", { name: FAILING_LABEL });
    await expect.element(indicator).toBeVisible();
    const callsBefore = getRepositorySyncCountsFromApiMock.mock.calls.length;

    // WHEN
    await vi.advanceTimersByTimeAsync(10_000);

    // THEN the lookup ran again and the resolved state stayed put
    expect(getRepositorySyncCountsFromApiMock.mock.calls.length).toBeGreaterThan(callsBefore);
    await expect.element(indicator).toBeVisible();
  });

  test("drops a stale failure when a background refresh stops being able to check", async () => {
    // GIVEN a resolved failing state
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const branch = generateBranch({ name: "branch1", is_default: false });
    mockCounts({ total: 3, failing: 1 });
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);
    await expect.element(component.getByRole("link", { name: FAILING_LABEL })).toBeVisible();

    // WHEN the refresh can no longer reach the counts
    mockCounts({ total: "error", failing: "error" });
    await vi.advanceTimersByTimeAsync(10_000);

    // THEN no alarm is left pulsing on a reading that can no longer be refreshed
    await expect.element(component.getByRole("link", { name: CHECK_FAILED_LABEL })).toBeVisible();
    expect(
      component.container.querySelector('[data-testid="repository-sync-status-pulse"]')
    ).toBeNull();
    expect(decodeURIComponent(await hrefOf(component))).not.toContain("error-import");
  });

  test.each([
    ["failing", { total: 3, failing: 1 } as const, FAILING_LABEL],
    ["in-sync", { total: 3, failing: 0 } as const, IN_SYNC_LABEL],
    ["no-repositories", { total: 0, failing: 0 } as const, NO_REPOSITORIES_LABEL],
  ])("names the %s state exactly", async (_label, counts, name) => {
    // GIVEN
    const branch = generateBranch({ name: "branch1" });
    mockCounts(counts);

    // WHEN
    const component = await renderOnWorkingBranch(<RepositorySyncStatus />, branch);

    // THEN the name is pinned: the e2e suite locates the branch selector by accessible-name
    // substring, so an unexpected name here can collide with it
    await expect.element(component.getByRole("link", { name })).toBeVisible();
  });
});
