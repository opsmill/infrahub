import { describe, expect, test } from "vitest";

import { QSP } from "@/shared/config/qsp";

import { useTaskUrls } from "@/entities/tasks/ui/routing/task-urls";
import {
  getTaskFieldSchemas,
  getTaskFilterDefinitions,
} from "@/entities/tasks/ui/task-list-table/task-list-fields";

import { renderUrlHook } from "../../../../../tests/components/render-url-hook";

const getFieldName = (filterName: string) => filterName.split("__").slice(0, -1).join("__");

describe("getTaskFilterDefinitions", () => {
  test("gives a tag to every filter of a scheduled task's runs link", async () => {
    // GIVEN
    const urls = await renderUrlHook(useTaskUrls);
    const url = new URL(
      urls.scheduledRuns(
        "clean-up-deadlocks",
        "2026-12-03T12:00:00+00:00",
        "2026-12-04T12:00:00+00:00"
      ),
      "http://localhost"
    );
    const linkFilters: Array<{ name: string }> = JSON.parse(
      url.searchParams.get(QSP.FILTER) ?? "[]"
    );

    // WHEN
    const { byName } = getTaskFilterDefinitions(getTaskFieldSchemas([]));

    // THEN
    expect(linkFilters.map(({ name }) => getFieldName(name))).toEqual([
      "workflow",
      "workflow_type",
      "expected_start",
      "expected_start",
    ]);
    expect(linkFilters.every(({ name }) => getFieldName(name) in byName)).toBe(true);
  });

  test("lists the branches as the choices of the branch filter", () => {
    // GIVEN
    const fields = getTaskFieldSchemas(["main", "feature-1"]);

    // WHEN
    const { byName } = getTaskFilterDefinitions(fields);

    // THEN
    const branch = byName.branch;
    expect(branch?.type === "attribute" && branch.schema.choices).toEqual([
      { name: "main", label: "main" },
      { name: "feature-1", label: "feature-1" },
    ]);
  });
});
