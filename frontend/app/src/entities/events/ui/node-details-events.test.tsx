import { afterEach, describe, expect, it, vi } from "vitest";

import type { EventType } from "@/entities/events/domain/model/event";
import { getEvents } from "@/entities/events/domain/use-cases/get-events";

import { render } from "../../../../tests/components/render";
import { generateEvent } from "../../../../tests/fake/event";
import { NodeEvents } from "./node-details-events";

vi.mock("@/entities/events/domain/use-cases/get-events", () => ({ getEvents: vi.fn() }));

const getEventsMock = vi.mocked(getEvents);

function subActivities(count: number): Array<EventType> {
  return Array.from({ length: count }, (_, index) =>
    generateEvent({
      id: `child-${index}`,
      event: `infrahub.test.child_${index}`,
      occurred_at: `2026-10-04T12:00:00.${String(1000 - index).padStart(6, "0")}+00:00`,
    })
  );
}

describe("NodeEvents", () => {
  afterEach(() => {
    vi.resetAllMocks();
  });

  it("asks for 50 sub-activities, the most the events API returns in one request", async () => {
    // GIVEN
    getEventsMock.mockResolvedValue([generateEvent({ id: "child-0" })]);

    // WHEN
    await render(<NodeEvents parentId="parent-event" />);

    // THEN
    await expect
      .poll(() => getEventsMock.mock.calls[0]?.[0])
      .toEqual({ parentIds: ["parent-event"], relatedNodeIds: undefined, limit: 50 });
  });

  it("offers to load more sub-activities when 50 came back", async () => {
    // GIVEN
    getEventsMock.mockResolvedValue(subActivities(50));

    // WHEN
    const component = await render(<NodeEvents parentId="parent-event" />);

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Load more sub-activities" }))
      .toBeVisible();
  });

  it("appends older sub-activities without repeating the boundary event when Load more is pressed", async () => {
    // GIVEN
    const activities = subActivities(53);
    const firstPage = activities.slice(0, 50);
    const secondPage = activities.slice(firstPage.length - 1);
    getEventsMock.mockResolvedValueOnce(firstPage).mockResolvedValueOnce(secondPage);
    const component = await render(<NodeEvents parentId="parent-event" />);

    // WHEN
    await component.getByRole("button", { name: "Load more sub-activities" }).click();

    // THEN
    const titles = component.getByText(/^infrahub\.test\.child_\d+$/);
    await expect
      .poll(() => titles.elements().map((title) => title.textContent))
      .toEqual(activities.map((activity) => activity.event));
    expect(getEventsMock.mock.calls[1]?.[0]).toEqual({
      parentIds: ["parent-event"],
      relatedNodeIds: undefined,
      limit: 50,
      until: firstPage.at(-1)?.occurred_at,
    });
  });

  it("does not offer to load more when fewer than 50 sub-activities came back", async () => {
    // GIVEN
    getEventsMock.mockResolvedValue(subActivities(49));

    // WHEN
    const component = await render(<NodeEvents parentId="parent-event" />);

    // THEN
    await expect.element(component.getByText("infrahub.test.child_0")).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "Load more sub-activities" }))
      .not.toBeInTheDocument();
  });

  it("does not offer to load more in a node's activity panel", async () => {
    // GIVEN
    getEventsMock.mockResolvedValue(subActivities(5));

    // WHEN
    const component = await render(<NodeEvents objectId="node-1" />);

    // THEN
    await expect.element(component.getByText("infrahub.test.child_0")).toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "Load more sub-activities" }))
      .not.toBeInTheDocument();
  });
});
