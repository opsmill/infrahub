import { expect, test } from "vitest";

import { getEffectivePreferencesQueryOptions } from "./get-effective-preferences.query";
import { getGlobalPreferencesQueryOptions } from "./get-global-preferences.query";

test.each([
  { name: "global", options: getGlobalPreferencesQueryOptions() },
  { name: "effective", options: getEffectivePreferencesQueryOptions() },
])(
  "an edit form does not start from $name preferences loaded more than 2 seconds ago",
  ({ options }) => {
    expect(options.staleTime).toBe(2000);
  }
);
