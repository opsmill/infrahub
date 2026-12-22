import React from "react";
import { Link, Route, Routes } from "react-router";
import { afterEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import { useGetObject } from "@/entities/nodes/object/ui/queries/get-object.query";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import type { ObjectResult } from "@/entities/search/domain/model/search-result";
import type { GetSearchResultsResult } from "@/entities/search/domain/use-cases/get-search-results";
import {
  SEARCH_RESULTS_BATCH_SIZE,
  useGetSearchResults,
} from "@/entities/search/ui/queries/get-search-results.query";
import { OpenedFromSearchDialogState } from "@/entities/search/ui/routing/search-results-urls";

import { render } from "../../tests/components/render";
import { generateNodeSchema } from "../../tests/fake/schema";
import { Component as SearchPage } from "./search";

vi.mock("@/entities/search/ui/queries/get-search-results.query", async (importOriginal) => ({
  ...(await importOriginal()),
  useGetSearchResults: vi.fn(),
}));

vi.mock("@/entities/nodes/object/ui/queries/get-object.query", () => ({
  useGetObject: vi.fn(),
}));

vi.mock("@/entities/schema/ui/hooks/useSchema", () => ({
  useSchema: vi.fn(),
}));

const initialUrl = `${window.location.pathname}${window.location.search}`;

const tag = (index: number): ObjectResult => ({ id: `tag-${index}`, kind: "BuiltinTag" });

const tags = (count: number) => Array.from({ length: count }, (_, index) => tag(index + 1));

interface MockedSearch {
  batches?: Array<Partial<GetSearchResultsResult>>;
  hasNextPage?: boolean;
  error?: Error | null;
  isFetchNextPageError?: boolean;
  isPlaceholderData?: boolean;
  isRefetchError?: boolean;
}

const respondWith = ({
  batches = [{}],
  hasNextPage = false,
  error = null,
  isFetchNextPageError = false,
  isPlaceholderData = false,
  isRefetchError = false,
}: MockedSearch = {}) => {
  const fetchNextPage = vi.fn();
  const refetch = vi.fn();
  searchResponse = {
    // A failed refetch keeps the data of the previous successful request.
    data:
      error && !isRefetchError
        ? undefined
        : {
            pages: batches.map((batch) => ({
              matchingObjects: [],
              hasMore: false,
              parentPrefixes: null,
              ...batch,
            })),
          },
    error,
    isPending: false,
    isFetching: false,
    isPlaceholderData,
    refetch,
    hasNextPage,
    fetchNextPage,
    isFetchingNextPage: false,
    isFetchNextPageError,
    isRefetchError,
  } as unknown as ReturnType<typeof useGetSearchResults>;
  vi.mocked(useGetSearchResults).mockImplementation(useMockedSearchResults);
  for (const listener of searchResponseListeners) listener();
  return { fetchNextPage, refetch };
};

let searchResponse: ReturnType<typeof useGetSearchResults>;
const searchResponseListeners = new Set<() => void>();

// Renders the list again when a test changes the response, as the query does when its data changes.
function useMockedSearchResults() {
  return React.useSyncExternalStore(
    (listener) => {
      searchResponseListeners.add(listener);
      return () => searchResponseListeners.delete(listener);
    },
    () => searchResponse
  );
}

interface RenderOptions {
  failingIds?: string[];
  height?: number;
}

const mockRowDetails = (failingIds: string[] = []) => {
  vi.mocked(useSchema).mockImplementation(
    (kind) =>
      ({ schema: generateNodeSchema({ kind: kind as string }) }) as unknown as ReturnType<
        typeof useSchema
      >
  );
  vi.mocked(useGetObject).mockImplementation(
    ({ objectId, objectSchema }) =>
      (failingIds.includes(objectId)
        ? { data: undefined, isPending: false, error: new Error("Node not found") }
        : {
            data: { id: objectId, __typename: objectSchema.kind, display_label: objectId },
            isPending: false,
            error: null,
          }) as unknown as ReturnType<typeof useGetObject>
  );
};

const renderAt = (url: string, { failingIds = [], height }: RenderOptions = {}) => {
  window.history.replaceState(null, "", url);
  mockRowDetails(failingIds);

  return render(
    <div style={{ height, display: "flex", flexDirection: "column" }}>
      <SearchPage />
    </div>
  );
};

const scrollContainerOf = (element: Element) => {
  let container = element.parentElement;
  while (container && !["auto", "scroll"].includes(getComputedStyle(container).overflowY)) {
    container = container.parentElement;
  }
  if (!container) throw new Error("The results are not in a scroll container");
  return container;
};

describe("SearchPage", () => {
  afterEach(async () => {
    await cleanup();
    vi.resetAllMocks();
    window.history.replaceState(null, "", initialUrl);
  });

  test("links each matching object to its details page", async () => {
    // GIVEN
    respondWith({ batches: [{ matchingObjects: [tag(1)] }] });

    // WHEN
    const component = await renderAt("/search?q=atl");

    // THEN
    await expect
      .element(component.getByRole("link", { name: /^tag-1/ }))
      .toHaveAttribute("href", "/objects/BuiltinTag/tag-1");
    expect(useGetSearchResults).toHaveBeenCalledWith({ search: "atl", caseSensitive: false });
  });

  test("fills the search field with the search text of the address", async () => {
    // GIVEN
    respondWith();

    // WHEN
    const component = await renderAt("/search?q=atl&case_sensitive=true");

    // THEN
    await expect.element(component.getByRole("textbox", { name: "Search" })).toHaveValue("atl");
    await expect
      .element(component.getByRole("button", { name: "Case sensitive" }))
      .toHaveAttribute("aria-pressed", "true");
  });

  test("searches again when the user changes the search text", async () => {
    // GIVEN
    respondWith();
    const component = await renderAt("/search?q=atl");

    // WHEN
    await component.getByRole("textbox", { name: "Search" }).fill("ord");

    // THEN
    await expect.poll(() => window.location.search).toBe("?q=ord");
    await expect
      .poll(() => vi.mocked(useGetSearchResults).mock.lastCall?.[0])
      .toEqual({ search: "ord", caseSensitive: false });
  });

  test("searches again with case sensitivity when the user turns it on in the search field", async () => {
    // GIVEN
    respondWith();
    const component = await renderAt("/search?q=atl");

    // WHEN
    await component.getByRole("button", { name: "Case sensitive" }).click();

    // THEN
    await expect.poll(() => window.location.search).toBe("?q=atl&case_sensitive=true");
    await expect
      .poll(() => vi.mocked(useGetSearchResults).mock.lastCall?.[0])
      .toEqual({ search: "atl", caseSensitive: true });
  });

  test("returns to the page where the search dialog was opened when the user closes the search page", async () => {
    // GIVEN
    respondWith();
    window.history.replaceState(null, "", "/objects/BuiltinTag");
    mockRowDetails();
    const component = await render(
      <Routes>
        <Route path="/search" element={<SearchPage />} />
        <Route
          path="*"
          element={
            <Link to="/search?q=atl" state={OpenedFromSearchDialogState}>
              Open the search page
            </Link>
          }
        />
      </Routes>
    );
    await component.getByRole("link", { name: "Open the search page" }).click();

    // WHEN
    await component.getByRole("button", { name: "Close search" }).click();

    // THEN
    await expect.poll(() => window.location.pathname).toBe("/objects/BuiltinTag");
    await expect
      .element(component.getByRole("link", { name: "Open the search page" }))
      .toBeVisible();
  });

  test("opens the home page of the current branch when the user closes a search page opened from its address", async () => {
    // GIVEN
    respondWith();
    const component = await renderAt("/search?q=atl&branch=feature");

    // WHEN
    await component.getByRole("button", { name: "Close search" }).click();

    // THEN
    await expect
      .poll(() => `${window.location.pathname}${window.location.search}`)
      .toBe("/?branch=feature");
  });

  test("shows the number of loaded objects followed by a plus while more objects match", async () => {
    // GIVEN
    respondWith({
      batches: [{ matchingObjects: tags(SEARCH_RESULTS_BATCH_SIZE), hasMore: true }],
      hasNextPage: true,
    });

    // WHEN
    const component = await renderAt("/search?q=atl");

    // THEN
    await expect
      .element(
        component
          .getByRole("region", { name: "Objects" })
          .getByText(`${SEARCH_RESULTS_BATCH_SIZE}+`, { exact: true })
      )
      .toBeVisible();
  });

  test("shows the exact number of objects once every match is loaded", async () => {
    // GIVEN
    respondWith({ batches: [{ matchingObjects: tags(2) }] });

    // WHEN
    const component = await renderAt("/search?q=atl");

    // THEN
    await expect
      .element(component.getByRole("region", { name: "Objects" }).getByText("2", { exact: true }))
      .toBeVisible();
  });

  test("opens a new search at the top of its results", async () => {
    // GIVEN
    respondWith({ batches: [{ matchingObjects: tags(SEARCH_RESULTS_BATCH_SIZE) }] });
    const component = await renderAt("/search?q=atl", { height: 400 });
    await expect
      .element(component.getByRole("link", { name: `tag-${SEARCH_RESULTS_BATCH_SIZE}` }))
      .toBeInTheDocument();
    const objects = component.getByRole("region", { name: "Objects" });
    const scrolledResults = scrollContainerOf(objects.element());
    scrolledResults.scrollTop = scrolledResults.scrollHeight;
    expect(scrolledResults.scrollTop).toBeGreaterThan(0);

    // WHEN
    respondWith({ batches: [{ matchingObjects: tags(SEARCH_RESULTS_BATCH_SIZE) }] });
    await component.getByRole("textbox", { name: "Search" }).fill("ord");

    // THEN
    await expect.poll(() => scrolledResults.scrollTop).toBe(0);
  });

  test("opens the results of a new search at the top once they replace the previous ones", async () => {
    // GIVEN
    respondWith({ batches: [{ matchingObjects: tags(SEARCH_RESULTS_BATCH_SIZE) }] });
    const component = await renderAt("/search?q=atl", { height: 400 });
    await expect
      .element(component.getByRole("link", { name: `tag-${SEARCH_RESULTS_BATCH_SIZE}` }))
      .toBeInTheDocument();
    const scrolledResults = scrollContainerOf(
      component.getByRole("region", { name: "Objects" }).element()
    );
    scrolledResults.scrollTop = scrolledResults.scrollHeight;
    respondWith({
      batches: [{ matchingObjects: tags(SEARCH_RESULTS_BATCH_SIZE) }],
      isPlaceholderData: true,
    });
    await component.getByRole("textbox", { name: "Search" }).fill("ord");
    await expect
      .poll(() => vi.mocked(useGetSearchResults).mock.lastCall?.[0])
      .toEqual({ search: "ord", caseSensitive: false });
    expect(scrolledResults.scrollTop).toBeGreaterThan(0);

    // WHEN
    respondWith({ batches: [{ matchingObjects: tags(SEARCH_RESULTS_BATCH_SIZE) }] });

    // THEN
    await expect.poll(() => scrolledResults.scrollTop).toBe(0);
  });

  test("keeps the scroll position when the same search loads again", async () => {
    // GIVEN
    respondWith({ batches: [{ matchingObjects: tags(SEARCH_RESULTS_BATCH_SIZE) }] });
    const component = await renderAt("/search?q=atl", { height: 400 });
    await expect
      .element(component.getByRole("link", { name: `tag-${SEARCH_RESULTS_BATCH_SIZE}` }))
      .toBeInTheDocument();
    const scrolledResults = scrollContainerOf(
      component.getByRole("region", { name: "Objects" }).element()
    );
    scrolledResults.scrollTop = scrolledResults.scrollHeight;

    // WHEN
    respondWith({ batches: [{ matchingObjects: tags(SEARCH_RESULTS_BATCH_SIZE + 1) }] });

    // THEN
    await expect
      .element(component.getByRole("link", { name: `tag-${SEARCH_RESULTS_BATCH_SIZE + 1}` }))
      .toBeInTheDocument();
    expect(scrolledResults.scrollTop).toBeGreaterThan(0);
  });

  test("shows loading rows instead of the empty message of the previous search", async () => {
    // GIVEN
    respondWith({ isPlaceholderData: true });

    // WHEN
    const component = await renderAt("/search?q=atl");

    // THEN
    await expect
      .poll(() => component.getByRole("region", { name: "Objects" }).getByRole("listitem").all())
      .toHaveLength(8);
    await expect.element(component.getByText(/No objects match/)).not.toBeInTheDocument();
  });

  test("does not end the results of a new search with the rows of the previous one", async () => {
    // GIVEN
    respondWith({
      batches: [
        { matchingObjects: tags(SEARCH_RESULTS_BATCH_SIZE), hasMore: true },
        { matchingObjects: [tag(SEARCH_RESULTS_BATCH_SIZE + 1)] },
      ],
      isPlaceholderData: true,
    });

    // WHEN
    const component = await renderAt("/search?q=atl");

    // THEN
    await expect
      .element(component.getByRole("link", { name: `tag-${SEARCH_RESULTS_BATCH_SIZE + 1}` }))
      .toBeInTheDocument();
    await expect.element(component.getByText(/End of results/)).not.toBeInTheDocument();
  });

  test("lists a node once when the next batch returns it again", async () => {
    // GIVEN
    respondWith({
      batches: [
        { matchingObjects: tags(SEARCH_RESULTS_BATCH_SIZE), hasMore: true },
        { matchingObjects: [tag(SEARCH_RESULTS_BATCH_SIZE), tag(SEARCH_RESULTS_BATCH_SIZE + 1)] },
      ],
    });

    // WHEN
    const component = await renderAt("/search?q=atl");

    // THEN
    await expect
      .element(component.getByRole("link", { name: `tag-${SEARCH_RESULTS_BATCH_SIZE + 1}` }))
      .toBeInTheDocument();
    expect(
      component
        .getByRole("link", { name: new RegExp(`^tag-${SEARCH_RESULTS_BATCH_SIZE}(?!\\d)`) })
        .all()
    ).toHaveLength(1);
  });

  test("hides the numbers of matches while the results of the previous search are shown", async () => {
    // GIVEN
    respondWith({
      batches: [
        { matchingObjects: tags(2), parentPrefixes: [{ id: "prefix-1", kind: "IpamIPPrefix" }] },
      ],
      isPlaceholderData: true,
    });

    // WHEN
    const component = await renderAt("/search?q=10.0.0.1");

    // THEN
    await expect.element(component.getByRole("link", { name: /^tag-2/ })).toBeVisible();
    await expect.element(component.getByRole("link", { name: /^prefix-1/ })).toBeVisible();
    await expect
      .element(component.getByRole("region", { name: "Objects" }).getByText("2", { exact: true }))
      .not.toBeInTheDocument();
    await expect
      .element(
        component.getByRole("region", { name: "Parent prefixes" }).getByText("1", { exact: true })
      )
      .not.toBeInTheDocument();
  });

  test("lists the objects of every loaded batch, then the end of the results", async () => {
    // GIVEN
    respondWith({
      batches: [
        { matchingObjects: tags(SEARCH_RESULTS_BATCH_SIZE), hasMore: true },
        { matchingObjects: [tag(SEARCH_RESULTS_BATCH_SIZE + 1)] },
      ],
    });

    // WHEN
    const component = await renderAt("/search?q=atl");

    // THEN
    await expect
      .element(component.getByRole("link", { name: `tag-${SEARCH_RESULTS_BATCH_SIZE + 1}` }))
      .toBeInTheDocument();
    await expect
      .element(component.getByText(`End of results · ${SEARCH_RESULTS_BATCH_SIZE + 1} objects`))
      .toBeInTheDocument();
  });

  test("announces that the next objects could not be loaded", async () => {
    // GIVEN
    respondWith({
      batches: [{ matchingObjects: tags(SEARCH_RESULTS_BATCH_SIZE), hasMore: true }],
      hasNextPage: true,
      isFetchNextPageError: true,
    });

    // WHEN
    const component = await renderAt("/search?q=atl");

    // THEN
    const message = component.getByText("Could not load more objects.");
    await expect.element(message).toBeVisible();
    expect(message.element().closest('[aria-live="polite"]')).not.toBeNull();
  });

  test("offers to load the next objects again when they could not be loaded", async () => {
    // GIVEN
    const { fetchNextPage } = respondWith({
      batches: [{ matchingObjects: tags(SEARCH_RESULTS_BATCH_SIZE), hasMore: true }],
      hasNextPage: true,
      isFetchNextPageError: true,
    });
    const component = await renderAt("/search?q=atl");

    // WHEN
    await component.getByRole("button", { name: "Try again" }).click();

    // THEN
    expect(fetchNextPage).toHaveBeenCalled();
  });

  test("keeps the results and offers to try again when they could not be refreshed", async () => {
    // GIVEN
    const { refetch } = respondWith({
      batches: [{ matchingObjects: tags(2) }],
      error: new Error("Network error"),
      isRefetchError: true,
    });
    const component = await renderAt("/search?q=atl");

    // WHEN
    await component.getByRole("alert").getByRole("button", { name: "Try again" }).click();

    // THEN
    await expect
      .element(component.getByText("Could not refresh the results: Network error"))
      .toBeVisible();
    await expect.element(component.getByRole("link", { name: /^tag-2/ })).toBeVisible();
    expect(refetch).toHaveBeenCalledOnce();
  });

  test("offers to search again when the search fails", async () => {
    // GIVEN
    const { refetch } = respondWith({ error: new Error("Timeout") });
    const component = await renderAt("/search?q=atl");

    // WHEN
    await component.getByRole("button", { name: "Try again" }).click();

    // THEN
    await expect
      .element(component.getByRole("alert").getByText("Could not search for “atl”: Timeout"))
      .toBeVisible();
    expect(refetch).toHaveBeenCalled();
  });

  test("still links to an object whose details could not be loaded", async () => {
    // GIVEN
    respondWith({ batches: [{ matchingObjects: [tag(1)] }] });

    // WHEN
    const component = await renderAt("/search?q=atl", { failingIds: ["tag-1"] });

    // THEN
    await expect
      .element(component.getByRole("link", { name: /Could not load this .*: Node not found\./ }))
      .toHaveAttribute("href", "/objects/BuiltinTag/tag-1");
  });

  test("cuts a long object name short and keeps its kind label whole", async () => {
    // GIVEN
    const longName = `tag-${"x".repeat(300)}`;
    respondWith({ batches: [{ matchingObjects: [{ id: longName, kind: "BuiltinTag" }] }] });

    // WHEN
    const component = await renderAt("/search?q=tag");

    // THEN
    const kindLabel = component.getByTitle("Tag", { exact: true });
    await expect.element(kindLabel).toBeVisible();
    expect(kindLabel.element().scrollWidth).toBeLessThanOrEqual(kindLabel.element().clientWidth);
  });

  test("lists the prefixes that contain a searched IP address", async () => {
    // GIVEN
    respondWith({
      batches: [{ parentPrefixes: [{ id: "prefix-1", kind: "IpamIPPrefix" }] }],
    });

    // WHEN
    const component = await renderAt("/search?q=10.0.0.1");

    // THEN
    await expect
      .element(
        component
          .getByRole("region", { name: "Parent prefixes" })
          .getByRole("link", { name: /^prefix-1/ })
      )
      .toBeVisible();
  });

  test("suggests a broader search when no object matches", async () => {
    // GIVEN
    respondWith();

    // WHEN
    const component = await renderAt("/search?q=zzz&case_sensitive=true");

    // THEN
    await expect
      .element(component.getByText(/No objects match “zzz”. Turn off case sensitivity/))
      .toBeVisible();
  });

  test("asks for a search text when the address has none", async () => {
    // GIVEN
    respondWith();

    // WHEN
    const component = await renderAt("/search?q=%20%20");

    // THEN
    await expect.element(component.getByText("No search text")).toBeVisible();
  });

  test("moves between the search field and the rows with the arrow keys", async () => {
    // GIVEN
    respondWith({ batches: [{ matchingObjects: tags(2) }] });
    const component = await renderAt("/search?q=atl");
    await expect.element(component.getByRole("link", { name: /^tag-2/ })).toBeVisible();

    // WHEN
    await userEvent.keyboard("{ArrowDown}{ArrowDown}");

    // THEN
    await expect.element(component.getByRole("link", { name: /^tag-2/ })).toHaveFocus();

    // WHEN
    await userEvent.keyboard("{ArrowUp}{ArrowUp}");

    // THEN
    await expect.element(component.getByRole("textbox", { name: "Search" })).toHaveFocus();
  });

  test("keeps the focus where it is when an arrow key is pressed with Shift", async () => {
    // GIVEN
    respondWith({ batches: [{ matchingObjects: tags(2) }] });
    const component = await renderAt("/search?q=atl");
    await expect.element(component.getByRole("link", { name: /^tag-1/ })).toBeVisible();

    // WHEN
    await userEvent.keyboard("{Shift>}{ArrowDown}{/Shift}");

    // THEN
    await expect.element(component.getByRole("textbox", { name: "Search" })).toHaveFocus();

    // WHEN
    await userEvent.keyboard("{ArrowDown}{Shift>}{ArrowDown}{/Shift}");

    // THEN
    await expect.element(component.getByRole("link", { name: /^tag-1/ })).toHaveFocus();
  });

  test("moves from the parent prefixes to the objects with the arrow keys", async () => {
    // GIVEN
    respondWith({
      batches: [
        { matchingObjects: [tag(1)], parentPrefixes: [{ id: "prefix-1", kind: "IpamIPPrefix" }] },
      ],
    });
    const component = await renderAt("/search?q=10.0.0.1");
    await expect.element(component.getByRole("link", { name: /^tag-1/ })).toBeVisible();

    // WHEN
    await userEvent.keyboard("{ArrowDown}");

    // THEN
    await expect.element(component.getByRole("link", { name: /^prefix-1/ })).toHaveFocus();

    // WHEN
    await userEvent.keyboard("{ArrowDown}");

    // THEN
    await expect.element(component.getByRole("link", { name: /^tag-1/ })).toHaveFocus();
  });
});
