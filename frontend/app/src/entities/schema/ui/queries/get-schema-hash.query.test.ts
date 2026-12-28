import { expect, test } from "vitest";

import { getSchemaHashQueryOptions } from "./get-schema-hash.query";

test("the schema hash is read again when the user returns to the tab after 2 seconds", () => {
  // WHEN
  const options = getSchemaHashQueryOptions({ branchName: "main" });

  // THEN
  expect(options.staleTime).toBe(2000);
});
