import { describe, expect, test } from "vitest";

import { getNextPageOffsets } from "./pages";

describe("getNextPageOffsets", () => {
  test.each([
    [10, 10, 50],
    [0, 10, 50],
  ])(
    "reads no other page when the first page holds every item (%i items)",
    (count, firstPageSize, pageSize) => {
      // GIVEN
      const params = [count, firstPageSize, pageSize] as const;

      // WHEN
      const offsets = getNextPageOffsets(...params);

      // THEN
      expect(offsets).toEqual([]);
    }
  );

  test.each([
    [120, 10, 50, [10, 60, 110]],
    [101, 50, 50, [50, 100]],
  ])(
    "reads the pages after the first one until the count of %i is reached",
    (count, firstPageSize, pageSize, expected) => {
      // GIVEN
      const params = [count, firstPageSize, pageSize] as const;

      // WHEN
      const offsets = getNextPageOffsets(...params);

      // THEN
      expect(offsets).toEqual(expected);
    }
  );
});
