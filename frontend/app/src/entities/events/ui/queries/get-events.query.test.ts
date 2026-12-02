import { describe, expect, it } from "vitest";

import { getEventsQueryOptions } from "@/entities/events/ui/queries/get-events.query";

describe("getEventsQueryOptions", () => {
  it("fetches the events again every time the list is opened", () => {
    // WHEN
    const options = getEventsQueryOptions({});

    // THEN
    expect(options.staleTime).toBe(0);
  });
});
