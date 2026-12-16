import { describe, expect, test } from "vitest";

import { getNextPageOffsets } from "./pages";

describe("getNextPageOffsets", () => {
  test("reads no other page when the first page holds every item", () => {
    expect(getNextPageOffsets(10, 10, 50)).toEqual([]);
    expect(getNextPageOffsets(0, 10, 50)).toEqual([]);
  });

  test("reads the pages after the first one until the count is reached", () => {
    expect(getNextPageOffsets(120, 10, 50)).toEqual([10, 60, 110]);
    expect(getNextPageOffsets(101, 50, 50)).toEqual([50, 100]);
  });
});
