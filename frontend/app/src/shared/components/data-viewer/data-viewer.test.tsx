import { describe, expect, test } from "vitest";

import { DataViewer } from "@/shared/components/data-viewer/data-viewer";

import { render } from "../../../../tests/components/render";

const SVG_CONTENT =
  '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><rect width="100" height="100" fill="red"/></svg>';

describe("DataViewer", () => {
  test("preserves escaped double quotes in CSV cells", async () => {
    // GIVEN
    const data = 'Name,Role\n"Jane ""JJ"" Doe",Engineer';

    // WHEN
    const component = await render(<DataViewer data={data} contentType="text/csv" />);

    // THEN
    await expect
      .element(component.getByRole("cell", { name: 'Jane "JJ" Doe', exact: true }))
      .toBeVisible();
    await expect
      .element(component.getByRole("cell", { name: "Engineer", exact: true }))
      .toBeVisible();
  });

  test("keeps line breaks inside quoted CSV fields in the same cell", async () => {
    // GIVEN
    const data = 'Name,Address\n"Jane Doe","1 Main St\nSpringfield"\nJohn Doe,2 Side St';

    // WHEN
    const component = await render(<DataViewer data={data} contentType="text/csv" />);

    // THEN
    const addressCell = component.getByRole("cell", { name: "1 Main St Springfield", exact: true });
    await expect.element(addressCell).toBeVisible();
    expect(addressCell.element().textContent).toBe("1 Main St\nSpringfield");
    await expect
      .element(component.getByRole("cell", { name: "John Doe", exact: true }))
      .toBeVisible();
    expect(component.getByRole("row").elements()).toHaveLength(3);
  });

  test("renders an svg with zoom controls", async () => {
    // WHEN
    const component = await render(<DataViewer data={SVG_CONTENT} contentType="image/svg+xml" />);

    // THEN
    await expect.element(component.getByRole("img", { name: "svg-image" })).toBeVisible();
    await expect.element(component.getByRole("button", { name: "Zoom in" })).toBeVisible();
    await expect.element(component.getByRole("button", { name: "Zoom out" })).toBeVisible();
    await expect.element(component.getByRole("button", { name: "Reset zoom" })).toBeVisible();
  });

  test("stretches the svg viewport to the height available to the viewer", async () => {
    // WHEN
    const component = await render(
      <div className="flex h-150 flex-col">
        <DataViewer data={SVG_CONTENT} contentType="image/svg+xml" />
      </div>
    );

    // THEN
    const viewport = component.container.querySelector(".react-transform-wrapper");
    await expect.poll(() => viewport?.getBoundingClientRect().height ?? 0).toBeGreaterThan(400);
  });

  test("zooms the svg in when pressing zoom in", async () => {
    // GIVEN
    const component = await render(<DataViewer data={SVG_CONTENT} contentType="image/svg+xml" />);
    const content = component.container.querySelector(".react-transform-component");

    // WHEN
    await component.getByRole("button", { name: "Zoom in" }).click();

    // THEN
    await expect.poll(() => getScale(content)).toBeGreaterThan(1);
  });
});

function getScale(element: Element | null): number {
  const match = element?.getAttribute("style")?.match(/scale\(([\d.]+)\)/);
  return match ? Number(match[1]) : Number.NaN;
}
