import React from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { page, userEvent } from "vitest/browser";
import { cleanup } from "vitest-browser-react";

import { useMenu } from "@/entities/navigation/ui/queries/get-menu.query";
import { useGetObject } from "@/entities/nodes/object/ui/queries/get-object.query";
import { useSchema } from "@/entities/schema/ui/hooks/useSchema";
import type { ObjectResult } from "@/entities/search/domain/model/search-result";
import { useGetSearchAnywhere } from "@/entities/search/ui/queries/search-anywhere.query";
import { useGetSearchDocs } from "@/entities/search/ui/queries/search-docs.query";

import { render } from "../../../../../tests/components/render";
import { generateNodeSchema } from "../../../../../tests/fake/schema";
import { SearchAnywhere } from "./search-anywhere";

vi.mock("@/entities/search/ui/queries/search-anywhere.query", async (importOriginal) => ({
  ...(await importOriginal()),
  useGetSearchAnywhere: vi.fn(),
}));

vi.mock("@/entities/search/ui/queries/search-docs.query", async (importOriginal) => ({
  ...(await importOriginal()),
  useGetSearchDocs: vi.fn(),
}));

vi.mock("@/entities/navigation/ui/queries/get-menu.query", async (importOriginal) => ({
  ...(await importOriginal()),
  useMenu: vi.fn(),
}));

vi.mock("@/entities/nodes/object/ui/queries/get-object.query", () => ({
  useGetObject: vi.fn(),
}));

vi.mock("@/entities/schema/ui/hooks/useSchema", () => ({
  useSchema: vi.fn(),
}));

const initialUrl = `${window.location.pathname}${window.location.search}`;

const tag = (index: number): ObjectResult => ({ id: `tag-${index}`, kind: "BuiltinTag" });

let searchResponse: ReturnType<typeof useGetSearchAnywhere>;
const searchResponseListeners = new Set<() => void>();

// Renders the dialog again when a test changes the response, as the query does when its data changes.
function useMockedSearchAnywhere() {
  return React.useSyncExternalStore(
    (listener) => {
      searchResponseListeners.add(listener);
      return () => searchResponseListeners.delete(listener);
    },
    () => searchResponse
  );
}

const respondWith = (matchingObjects: ObjectResult[] | null) => {
  searchResponse = {
    data: matchingObjects ? { matchingObjects, parentPrefixes: null } : undefined,
    isPending: matchingObjects === null,
    isFetching: false,
    isFetchingNextPage: false,
    hasNextPage: false,
    fetchNextPage: vi.fn(),
    isFetchNextPageError: false,
  } as unknown as ReturnType<typeof useGetSearchAnywhere>;
  for (const listener of searchResponseListeners) listener();
};

describe("SearchAnywhere", () => {
  beforeEach(() => {
    respondWith(null);
    vi.mocked(useGetSearchAnywhere).mockImplementation(useMockedSearchAnywhere);
    vi.mocked(useGetSearchDocs).mockReturnValue({
      data: [],
      error: null,
      isPending: false,
    } as unknown as ReturnType<typeof useGetSearchDocs>);
    vi.mocked(useMenu).mockReturnValue({
      data: undefined,
      isPending: false,
      isError: false,
    } as unknown as ReturnType<typeof useMenu>);
    vi.mocked(useSchema).mockImplementation(
      (kind) =>
        ({ schema: generateNodeSchema({ kind: kind as string }) }) as unknown as ReturnType<
          typeof useSchema
        >
    );
    vi.mocked(useGetObject).mockReturnValue({
      data: undefined,
      isPending: true,
      error: null,
    } as unknown as ReturnType<typeof useGetObject>);
  });

  afterEach(async () => {
    await cleanup();
    vi.resetAllMocks();
    window.history.replaceState(null, "", initialUrl);
  });

  test("opens the first object with Enter when the objects load after a pasted search text", async () => {
    // GIVEN
    const component = await render(<SearchAnywhere />);
    await component.getByTestId("search-anywhere-trigger").click();
    await userEvent.fill(page.getByTestId("search-anywhere-input"), "atl");

    // WHEN
    respondWith([tag(1), tag(2)]);
    await expect.element(page.getByRole("option").first()).toHaveAttribute("aria-selected", "true");
    await userEvent.keyboard("{Enter}");

    // THEN
    await expect.poll(() => window.location.pathname).toBe("/objects/BuiltinTag/tag-1");
  });

  test("opens the first object with Enter after a typo that matched nothing is corrected", async () => {
    // GIVEN
    respondWith([]);
    const component = await render(<SearchAnywhere />);
    await component.getByTestId("search-anywhere-trigger").click();
    await userEvent.fill(page.getByTestId("search-anywhere-input"), "atlx");
    await expect.element(page.getByRole("option", { name: /^Search in docs/ })).toBeVisible();
    await userEvent.keyboard("{Backspace}");
    respondWith([tag(1), tag(2)]);
    await expect.element(page.getByRole("option").first()).toHaveAttribute("aria-selected", "true");

    // WHEN
    await userEvent.keyboard("{Enter}");

    // THEN
    await expect.poll(() => window.location.pathname).toBe("/objects/BuiltinTag/tag-1");
  });

  test("opens the documentation search with Enter when nothing matches", async () => {
    // GIVEN
    const openWindow = vi.spyOn(window, "open").mockReturnValue(null);
    respondWith([]);
    const component = await render(<SearchAnywhere />);
    await component.getByTestId("search-anywhere-trigger").click();
    await userEvent.fill(page.getByTestId("search-anywhere-input"), "nothing");
    await expect.element(page.getByRole("option", { name: /^Search in docs/ })).toBeVisible();

    // WHEN
    await userEvent.keyboard("{Enter}");

    // THEN
    expect(openWindow).toHaveBeenCalledWith(
      expect.stringMatching(/\/docs\/search\?q=nothing$/),
      "_blank",
      expect.any(String)
    );
  });

  test("does not open the documentation search with an Enter that confirms an input method composition", async () => {
    // GIVEN
    const openWindow = vi.spyOn(window, "open").mockReturnValue(null);
    respondWith([]);
    const component = await render(<SearchAnywhere />);
    await component.getByTestId("search-anywhere-trigger").click();
    await userEvent.fill(page.getByTestId("search-anywhere-input"), "nothing");
    await expect.element(page.getByRole("option", { name: /^Search in docs/ })).toBeVisible();

    // WHEN
    page
      .getByTestId("search-anywhere-input")
      .element()
      .dispatchEvent(
        new KeyboardEvent("keydown", { key: "Enter", isComposing: true, bubbles: true })
      );

    // THEN
    expect(openWindow).not.toHaveBeenCalled();
    await expect.element(page.getByTestId("search-anywhere-input")).toBeVisible();
  });

  test("cuts a long search text short in the row that searches the documentation", async () => {
    // GIVEN
    respondWith([]);
    const component = await render(<SearchAnywhere />);
    await component.getByTestId("search-anywhere-trigger").click();

    // WHEN
    await userEvent.fill(page.getByTestId("search-anywhere-input"), "x".repeat(200));

    // THEN
    const row = page.getByRole("option", { name: /^Search in docs/ });
    await expect.element(row).toBeVisible();
    expect(row.element().scrollWidth).toBeLessThanOrEqual(row.element().clientWidth);
  });

  test("keeps the row the user selected when more objects load", async () => {
    // GIVEN
    const component = await render(<SearchAnywhere />);
    await component.getByTestId("search-anywhere-trigger").click();
    await userEvent.fill(page.getByTestId("search-anywhere-input"), "atl");
    respondWith([tag(1), tag(2)]);
    await expect.element(page.getByRole("option").first()).toHaveAttribute("aria-selected", "true");
    await userEvent.keyboard("{ArrowDown}");
    await expect.element(page.getByRole("option").nth(1)).toHaveAttribute("aria-selected", "true");

    // WHEN
    respondWith([tag(1), tag(2), tag(3)]);
    await expect.element(page.getByRole("option").nth(2)).toBeInTheDocument();

    // THEN
    await userEvent.keyboard("{Enter}");
    await expect.poll(() => window.location.pathname).toBe("/objects/BuiltinTag/tag-2");
  });
});
