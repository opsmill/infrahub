import { Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { getDiffThread } from "@/entities/diff/domain/use-cases/get-diff-thread";

import { render } from "../../../../../tests/components/render";
import { MetadataRows } from "./metadata-rows";

vi.mock("@/entities/diff/domain/use-cases/get-diff-thread", () => ({ getDiffThread: vi.fn() }));

afterEach(() => {
  vi.resetAllMocks();
  window.history.replaceState(null, "", "/");
});

test.each([
  ["attribute", "property", 3, 2],
  ["attribute", "property", 0, 1],
  ["property", "property", 3, 1],
  [null, "property", 0, 1],
  ["attribute", null, 3, 1],
] as const)(
  "preserves discussions for paths %s and %s with %i legacy comments",
  async (attributePath, propertyPath, count, expected) => {
    window.history.replaceState(null, "", "/proposed-changes/pc-1/data");
    vi.mocked(getDiffThread).mockImplementation(async ({ objectPath }) => ({
      thread: { id: objectPath, comments: { count: objectPath === "attribute" ? count : 5 } },
      permissions: null,
    }));
    const component = await render(
      <Routes>
        <Route
          path="/proposed-changes/:proposedChangeId/data"
          element={
            <MetadataRows
              status="UPDATED"
              metadata={[
                {
                  attributePath,
                  propertyPath,
                  kind: "target_sources",
                  previous: { state: "unset" },
                  next: { state: "items", items: [] },
                  conflict: null,
                },
              ]}
            />
          }
        />
      </Routes>
    );
    if (attributePath === "attribute" && count)
      await expect.element(component.getByText("3", { exact: true })).toBeVisible();
    if (propertyPath) await expect.element(component.getByText("5", { exact: true })).toBeVisible();
    expect(component.getByTestId("data-diff-add-comment").all()).toHaveLength(expected);
    expect(
      vi
        .mocked(getDiffThread)
        .mock.calls.map(([params]) => params.objectPath)
        .sort()
    ).toEqual([...new Set([attributePath, propertyPath].filter(Boolean))].sort());
  }
);
