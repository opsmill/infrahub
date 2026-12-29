import { Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

import { getDiffThread } from "@/entities/diff/domain/use-cases/get-diff-thread";

import { render } from "../../../../../tests/components/render";
import { DiffLineageMetadataRows } from "./diff-lineage-metadata-rows";

vi.mock("@/entities/diff/domain/use-cases/get-diff-thread", () => ({ getDiffThread: vi.fn() }));

afterEach(() => {
  vi.resetAllMocks();
  window.history.replaceState(null, "", "/");
});

function mockThreads(attributeComments: number) {
  window.history.replaceState(null, "", "/proposed-changes/pc-1/data");
  vi.mocked(getDiffThread).mockImplementation(async ({ objectPath }) => ({
    thread: {
      id: objectPath,
      comments: { count: objectPath === "attribute" ? attributeComments : 5 },
    },
    permissions: null,
  }));
}

function renderMetadata({
  attributePath,
  propertyPath,
}: {
  attributePath: string | null;
  propertyPath: string | null;
}) {
  return render(
    <Routes>
      <Route
        path="/proposed-changes/:proposedChangeId/data"
        element={
          <DiffLineageMetadataRows
            status="UPDATED"
            metadata={[
              {
                attributePath,
                propertyPath,
                lineageMetadataProperty: "target_sources",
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
}

function requestedPaths() {
  return vi
    .mocked(getDiffThread)
    .mock.calls.map(([params]) => params.objectPath)
    .sort();
}

test("keeps both discussions accessible when the field has comments", async () => {
  // GIVEN
  mockThreads(3);

  // WHEN
  const component = await renderMetadata({ attributePath: "attribute", propertyPath: "property" });

  // THEN
  await expect.element(component.getByText("3", { exact: true })).toBeVisible();
  await expect.element(component.getByText("5", { exact: true })).toBeVisible();
  expect(component.getByTestId("data-diff-add-comment").all()).toHaveLength(2);
  expect(requestedPaths()).toEqual(["attribute", "property"]);
});

test("offers only the property discussion when the field has no comments", async () => {
  // GIVEN
  mockThreads(0);

  // WHEN
  const component = await renderMetadata({ attributePath: "attribute", propertyPath: "property" });

  // THEN
  await expect.element(component.getByText("5", { exact: true })).toBeVisible();
  expect(component.getByTestId("data-diff-add-comment").all()).toHaveLength(1);
  expect(requestedPaths()).toEqual(["attribute", "property"]);
});

test("renders a shared path only once", async () => {
  // GIVEN
  mockThreads(3);

  // WHEN
  const component = await renderMetadata({ attributePath: "property", propertyPath: "property" });

  // THEN
  await expect.element(component.getByText("5", { exact: true })).toBeVisible();
  expect(component.getByTestId("data-diff-add-comment").all()).toHaveLength(1);
  expect(requestedPaths()).toEqual(["property"]);
});

test("loads only the property discussion without a field path", async () => {
  // GIVEN
  mockThreads(0);

  // WHEN
  const component = await renderMetadata({ attributePath: null, propertyPath: "property" });

  // THEN
  await expect.element(component.getByText("5", { exact: true })).toBeVisible();
  expect(component.getByTestId("data-diff-add-comment").all()).toHaveLength(1);
  expect(requestedPaths()).toEqual(["property"]);
});

test("retains existing field comments without a property path", async () => {
  // GIVEN
  mockThreads(3);

  // WHEN
  const component = await renderMetadata({ attributePath: "attribute", propertyPath: null });

  // THEN
  await expect.element(component.getByText("3", { exact: true })).toBeVisible();
  expect(component.getByTestId("data-diff-add-comment").all()).toHaveLength(1);
  expect(requestedPaths()).toEqual(["attribute"]);
});

test.each([
  { label: null, expected: "This metadata could not be displayed." },
  { label: "Original source", expected: "Original source" },
])("renders unavailable metadata as $expected", async ({ label, expected }) => {
  // GIVEN
  const next = { state: "unavailable" as const, label };

  // WHEN
  const component = await render(
    <DiffLineageMetadataRows
      status="UPDATED"
      metadata={[
        {
          lineageMetadataProperty: "sources",
          previous: { state: "unset" },
          next,
          attributePath: null,
          propertyPath: null,
          conflict: null,
        },
      ]}
    />
  );

  // THEN
  await expect.element(component.getByText(expected, { exact: true })).toBeVisible();
  await expect.element(component.getByText("Refresh the diff.")).not.toBeInTheDocument();
});
