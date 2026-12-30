import { CombinedError } from "@urql/core";
import React, { act } from "react";
import { beforeEach, describe, expect, test, vi } from "vitest";

import { QSP } from "@/shared/config/qsp";

import type { BranchListItem } from "@/entities/branches/domain/model/branch";
import { BranchesProvider, useCurrentBranch } from "@/entities/branches/ui/branches-provider";
import { useGetBranches } from "@/entities/branches/ui/queries/get-branches.query";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";

vi.mock("@/entities/branches/ui/queries/get-branches.query");

// Deliberately not named "main": INFRAHUB_INITIAL_DEFAULT_BRANCH can rename the default branch,
// so the provider has to resolve it from is_default.
const defaultBranch = generateBranch({ id: "branch-default", name: "primary", is_default: true });
const featureBranch = generateBranch({ id: "branch-feature", name: "feature-1" });

type BranchesQueryState = Partial<ReturnType<typeof useGetBranches>>;

// Behaves like React Query: one shared store for every call site, a stable refetch resolving with
// the next scripted response and re-rendering subscribers, the last response reused once the
// script runs out.
const mockBranchesQuery = (...responses: BranchesQueryState[]) => {
  const lastIndex = responses.length - 1;
  let index = 0;
  const listeners = new Set<() => void>();
  const subscribe = (listener: () => void) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  };

  const advanceList = () => {
    index = Math.min(index + 1, lastIndex);
    for (const listener of listeners) listener();
  };

  const refetch = () => {
    advanceList();
    return Promise.resolve(responses[index]);
  };

  vi.mocked(useGetBranches).mockImplementation(() => {
    const fetchIndex = React.useSyncExternalStore(subscribe, () => index);

    return {
      ...responses[fetchIndex],
      dataUpdatedAt: fetchIndex,
      refetch,
    } as ReturnType<typeof useGetBranches>;
  });

  return { advanceList, refetch };
};

const mockFetchedBranches = () =>
  mockBranchesQuery({ data: [defaultBranch, featureBranch], isPending: false, error: null });

const seedBranchInUrl = (branchName: string) =>
  window.history.replaceState(null, "", `${window.location.pathname}?${QSP.BRANCH}=${branchName}`);

const getBranchInUrl = () => new URLSearchParams(window.location.search).get(QSP.BRANCH);

// The state React Query reports while it refetches a list it already holds.
const refetchingState = { isFetching: true, isRefetching: true, fetchStatus: "fetching" } as const;

// vitest-browser-react enables React's act environment only inside its own calls, so a test that
// moves the mocked query forward enables it for that step.
const actOnQuery = async (update: () => void) => {
  const scope = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean };
  const previous = scope.IS_REACT_ACT_ENVIRONMENT;
  scope.IS_REACT_ACT_ENVIRONMENT = true;
  try {
    await act(async () => update());
  } finally {
    scope.IS_REACT_ACT_ENVIRONMENT = previous;
  }
};

function BranchProbe({ switchTo }: { switchTo?: BranchListItem }) {
  const { currentBranch, setCurrentBranch, mergeProtection } = useCurrentBranch();

  return (
    <>
      <p>Current branch: {currentBranch.name}</p>
      {mergeProtection && <p>Protected: {mergeProtection}</p>}

      {switchTo && (
        <button type="button" onClick={() => setCurrentBranch(switchTo)}>
          Switch branch
        </button>
      )}
    </>
  );
}

// Holds local state, which a remount resets, so a test can tell "kept mounted" from "mounted again".
function StatefulBranchProbe() {
  const { currentBranch } = useCurrentBranch();
  const [count, setCount] = React.useState(0);

  return (
    <>
      <p>Description: {currentBranch.description}</p>
      <p>Count: {count}</p>
      <button type="button" onClick={() => setCount((value) => value + 1)}>
        Increment
      </button>
    </>
  );
}

describe("BranchesProvider", () => {
  beforeEach(() => {
    window.history.replaceState(null, "", window.location.pathname);
  });

  test("the default branch follows the merge source through failure and recovery", async () => {
    const snapshot = (status: BranchListItem["status"]): BranchesQueryState => ({
      data: [defaultBranch, { ...featureBranch, status }],
      isPending: false,
      error: null,
    });
    const { advanceList } = mockBranchesQuery(
      snapshot("MERGING"),
      snapshot("MERGE_FAILED"),
      snapshot("MERGED")
    );
    const component = await render(
      <BranchesProvider>
        <BranchProbe />
      </BranchesProvider>
    );
    await expect.element(component.getByText("Protected: MERGING")).toBeVisible();
    await actOnQuery(advanceList);
    await expect.element(component.getByText("Protected: MERGE_FAILED")).toBeVisible();
    await actOnQuery(advanceList);
    await expect.element(component.getByText(/Protected:/)).not.toBeInTheDocument();
    await expect.element(component.getByText("Current branch: primary")).toBeVisible();
  });

  test("another branch stays writable during a merge", async () => {
    seedBranchInUrl(featureBranch.name);
    mockBranchesQuery({
      data: [defaultBranch, featureBranch, generateBranch({ name: "source", status: "MERGING" })],
      isPending: false,
      error: null,
    });
    const component = await render(
      <BranchesProvider>
        <BranchProbe />
      </BranchesProvider>
    );
    await expect.element(component.getByText("Current branch: feature-1")).toBeVisible();
    expect(component.getByText(/Protected:/).query()).toBeNull();
  });

  test("resolves the default branch when the URL has no branch", async () => {
    // GIVEN
    mockFetchedBranches();

    // WHEN
    const component = await render(
      <BranchesProvider>
        <BranchProbe />
      </BranchesProvider>
    );

    // THEN
    await expect.element(component.getByText("Current branch: primary")).toBeVisible();
  });

  test("resolves the branch named in the URL", async () => {
    // GIVEN
    mockFetchedBranches();
    seedBranchInUrl(featureBranch.name);

    // WHEN
    const component = await render(
      <BranchesProvider>
        <BranchProbe />
      </BranchesProvider>
    );

    // THEN
    await expect.element(component.getByText("Current branch: feature-1")).toBeVisible();
  });

  test("resolves the default branch when the URL names it explicitly", async () => {
    // GIVEN
    mockFetchedBranches();
    seedBranchInUrl(defaultBranch.name);

    // WHEN
    const component = await render(
      <BranchesProvider>
        <BranchProbe />
      </BranchesProvider>
    );

    // THEN
    await expect.element(component.getByText("Current branch: primary")).toBeVisible();
    expect(getBranchInUrl()).toBe("primary");
  });

  test("hides its children while the branches are being fetched", async () => {
    // GIVEN
    mockBranchesQuery({ isPending: true, error: null });

    // WHEN
    const component = await render(
      <BranchesProvider>
        <BranchProbe />
      </BranchesProvider>
    );

    // THEN
    await expect.element(component.getByText("Loading branches...")).toBeVisible();
    expect(component.getByText(/Current branch/).query()).toBeNull();
  });

  test("shows its children, not the loading screen, while the branches are refetched in the background", async () => {
    // GIVEN
    mockBranchesQuery({
      data: [defaultBranch, featureBranch],
      isPending: false,
      error: null,
      ...refetchingState,
    });

    // WHEN
    const component = await render(
      <BranchesProvider>
        <BranchProbe />
      </BranchesProvider>
    );

    // THEN
    await expect.element(component.getByText("Current branch: primary")).toBeVisible();
    expect(component.getByText("Loading branches...").query()).toBeNull();
  });

  test("keeps its children mounted while the branches are refetched in the background", async () => {
    // GIVEN children with local state, rendered from a settled branch list
    const refreshedDefaultBranch = { ...defaultBranch, description: "Refreshed description" };
    const { advanceList } = mockBranchesQuery(
      { data: [defaultBranch, featureBranch], isPending: false, isFetching: false, error: null },
      { data: [defaultBranch, featureBranch], isPending: false, error: null, ...refetchingState },
      {
        data: [refreshedDefaultBranch, featureBranch],
        isPending: false,
        isFetching: false,
        error: null,
      }
    );
    const component = await render(
      <BranchesProvider>
        <StatefulBranchProbe />
      </BranchesProvider>
    );
    await component.getByRole("button", { name: "Increment" }).click();
    await expect.element(component.getByText("Count: 1")).toBeVisible();

    // WHEN a background refetch starts, then returns an updated list
    await actOnQuery(advanceList);
    await actOnQuery(advanceList);

    // THEN the children show the refreshed data without losing their state
    await expect.element(component.getByText("Description: Refreshed description")).toBeVisible();
    await expect.element(component.getByText("Count: 1")).toBeVisible();
  });

  test("shows an error screen when the branches cannot be fetched", async () => {
    // GIVEN
    mockBranchesQuery({ isPending: false, error: new Error("Branches are unreachable") });

    // WHEN
    const component = await render(
      <BranchesProvider>
        <BranchProbe />
      </BranchesProvider>
    );

    // THEN
    await expect.element(component.getByText("Branches are unreachable")).toBeVisible();
  });

  test("keeps its children and reports the error when a later fetch of the branches fails", async () => {
    // GIVEN
    const { advanceList } = mockBranchesQuery(
      { data: [defaultBranch, featureBranch], isPending: false, error: null },
      {
        data: [defaultBranch, featureBranch],
        isPending: false,
        error: new Error("Branches are unreachable"),
      }
    );
    const component = await render(
      <BranchesProvider>
        <BranchProbe />
      </BranchesProvider>
    );

    // WHEN
    await actOnQuery(advanceList);

    // THEN
    await expect.element(component.getByText("Current branch: primary")).toBeVisible();
    await expect
      .element(
        component.getByText("The branch list could not be reloaded. Branches are unreachable")
      )
      .toBeVisible();
  });

  test("adds no message to the one the GraphQL client shows", async () => {
    // GIVEN
    const { advanceList } = mockBranchesQuery(
      { data: [defaultBranch, featureBranch], isPending: false, error: null },
      {
        data: [defaultBranch, featureBranch],
        isPending: false,
        error: new Error("Database unavailable", {
          cause: new CombinedError({ graphQLErrors: ["Database unavailable"] }),
        }),
      }
    );
    const component = await render(
      <BranchesProvider>
        <BranchProbe />
      </BranchesProvider>
    );

    // WHEN
    await actOnQuery(advanceList);

    // THEN
    await expect.element(component.getByText("Current branch: primary")).toBeVisible();
    expect(component.getByText(/could not be reloaded/).query()).toBeNull();
  });

  test("drops the branch parameter when switching to the default branch", async () => {
    // GIVEN
    mockFetchedBranches();
    seedBranchInUrl(featureBranch.name);
    const component = await render(
      <BranchesProvider>
        <BranchProbe switchTo={defaultBranch} />
      </BranchesProvider>
    );

    // WHEN
    await component.getByRole("button", { name: "Switch branch" }).click();

    // THEN
    await expect.poll(getBranchInUrl).toBeNull();
  });

  test("writes the branch name when switching to a non-default branch", async () => {
    // GIVEN
    mockFetchedBranches();
    const component = await render(
      <BranchesProvider>
        <BranchProbe switchTo={featureBranch} />
      </BranchesProvider>
    );

    // WHEN
    await component.getByRole("button", { name: "Switch branch" }).click();

    // THEN
    await expect.poll(getBranchInUrl).toBe("feature-1");
  });

  test("stays on the branch when only one fetched list omitted it", async () => {
    // GIVEN
    mockBranchesQuery(
      { data: [defaultBranch], isPending: false, error: null },
      { data: [defaultBranch, featureBranch], isPending: false, error: null }
    );
    seedBranchInUrl(featureBranch.name);

    // WHEN
    const component = await render(
      <BranchesProvider>
        <BranchProbe />
      </BranchesProvider>
    );

    // THEN
    await expect.element(component.getByText("Current branch: feature-1")).toBeVisible();
    expect(getBranchInUrl()).toBe("feature-1");
  });

  test("falls back to the default branch when the URL names an unknown branch", async () => {
    // GIVEN
    mockFetchedBranches();
    seedBranchInUrl("does-not-exist");

    // WHEN
    const component = await render(
      <BranchesProvider>
        <BranchProbe />
      </BranchesProvider>
    );

    // THEN
    await expect
      .element(component.getByText(/not found, you have been redirected to the default branch/))
      .toBeVisible();
    await expect.poll(getBranchInUrl).toBeNull();
  });
  test("shows an error screen when the default branch is confirmed missing", async () => {
    // GIVEN a deployment whose branch list carries no default branch, on the default branch
    mockBranchesQuery({ data: [featureBranch], isPending: false, error: null });

    // WHEN
    const component = await render(
      <BranchesProvider>
        <BranchProbe />
      </BranchesProvider>
    );

    // THEN it reports the broken deployment instead of redirecting into a loop
    await expect
      .element(component.getByText(/The default branch is missing from this deployment/))
      .toBeVisible();
    expect(component.getByText(/Current branch/).query()).toBeNull();
  });
});
