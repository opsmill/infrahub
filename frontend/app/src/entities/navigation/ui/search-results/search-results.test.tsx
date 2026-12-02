import { afterEach, describe, expect, test, vi } from "vitest";
import { userEvent } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import type { SearchResultsBatch } from "@/entities/navigation/domain/use-cases/get-search-results";
import type { ObjectResult } from "@/entities/navigation/domain/use-cases/search-anywhere";
import { useGetSearchResults } from "@/entities/navigation/ui/queries/get-search-results.query";
import { useGetSearchResultsCount } from "@/entities/navigation/ui/queries/get-search-results-count.query";
import { useGetSearchResultObject } from "@/entities/navigation/ui/search-anywhere/search-result-node";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";

import { render } from "../../../../../tests/components/render";
import { generateNodeSchema } from "../../../../../tests/fake/schema";
import { SearchResults } from "./search-results";

vi.mock("@/entities/navigation/ui/queries/get-search-results.query", async (importOriginal) => ({
  ...(await importOriginal()),
  useGetSearchResults: vi.fn(),
}));

vi.mock("@/entities/navigation/ui/queries/get-search-results-count.query", () => ({
  useGetSearchResultsCount: vi.fn(),
}));

vi.mock("@/entities/navigation/ui/search-anywhere/search-result-node", async (importOriginal) => ({
  ...(await importOriginal()),
  useGetSearchResultObject: vi.fn(),
}));

vi.mock("@/entities/schema/ui/hooks/useSchema", () => ({
  useSchema: vi.fn(),
}));

const initialUrl = `${window.location.pathname}${window.location.search}`;

const tag = (index: number): ObjectResult => ({ id: `tag-${index}`, kind: "BuiltinTag" });

const tags = (count: number) => Array.from({ length: count }, (_, index) => tag(index + 1));

interface Response {
  batches?: Array<Partial<SearchResultsBatch>>;
  totalCount?: number;
  hasNextPage?: boolean;
  error?: Error | null;
  isFetchNextPageError?: boolean;
}

const respondWith = ({
  batches = [{}],
  totalCount,
  hasNextPage = false,
  error = null,
  isFetchNextPageError = false,
}: Response = {}) => {
  const fetchNextPage = vi.fn();
  const refetch = vi.fn();
  vi.mocked(useGetSearchResults).mockReturnValue({
    data: error
      ? undefined
      : {
          pages: batches.map((batch) => ({
            matchingObjects: [],
            hasMore: false,
            parentPrefixes: null,
            ...batch,
          })),
          pageParams: batches.map((_, index) => index * 30),
        },
    error,
    isPending: false,
    isPlaceholderData: false,
    refetch,
    hasNextPage,
    fetchNextPage,
    isFetchingNextPage: false,
    isFetchNextPageError,
  } as unknown as ReturnType<typeof useGetSearchResults>);
  vi.mocked(useGetSearchResultsCount).mockReturnValue({
    data: totalCount,
  } as unknown as ReturnType<typeof useGetSearchResultsCount>);
  return { fetchNextPage, refetch };
};

const renderAt = (url: string, { failingIds = [] }: { failingIds?: string[] } = {}) => {
  window.history.replaceState(null, "", url);
  vi.mocked(useSchema).mockImplementation(
    (kind) =>
      ({ schema: generateNodeSchema({ kind: kind as string }) }) as unknown as ReturnType<
        typeof useSchema
      >
  );
  vi.mocked(useGetSearchResultObject).mockImplementation(
    ({ node }) =>
      (failingIds.includes(node.id)
        ? { data: undefined, isPending: false, error: new Error("Node not found") }
        : {
            data: { id: node.id, __typename: node.kind, display_label: node.id },
            isPending: false,
            error: null,
          }) as unknown as ReturnType<typeof useGetSearchResultObject>
  );

  return render(<SearchResults />);
};

describe("SearchResults", () => {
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
  });

  test("shows the number of matching objects", async () => {
    // GIVEN
    respondWith({ batches: [{ matchingObjects: tags(30), hasMore: true }], totalCount: 92 });

    // WHEN
    const component = await renderAt("/search?q=atl");

    // THEN
    await expect
      .element(component.getByRole("region", { name: "Objects" }).getByText("92"))
      .toBeVisible();
  });

  test("lists the objects of every loaded batch, then the end of the results", async () => {
    // GIVEN
    respondWith({
      batches: [{ matchingObjects: tags(30), hasMore: true }, { matchingObjects: [tag(31)] }],
      totalCount: 31,
    });

    // WHEN
    const component = await renderAt("/search?q=atl");

    // THEN
    await expect.element(component.getByRole("link", { name: /^tag-31/ })).toBeInTheDocument();
    await expect.element(component.getByText("End of results · 31 objects")).toBeInTheDocument();
  });

  test("offers to load the next objects again when they could not be loaded", async () => {
    // GIVEN
    const { fetchNextPage } = respondWith({
      batches: [{ matchingObjects: tags(30), hasMore: true }],
      hasNextPage: true,
      isFetchNextPageError: true,
    });
    const component = await renderAt("/search?q=atl");

    // WHEN
    await component.getByRole("button", { name: "Try again" }).click();

    // THEN
    expect(fetchNextPage).toHaveBeenCalled();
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
      .element(component.getByRole("link", { name: /Could not load the details/ }))
      .toHaveAttribute("href", "/objects/BuiltinTag/tag-1");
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
    respondWith({ totalCount: 0 });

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
