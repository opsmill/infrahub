import { InfiniteQueryObserver, QueryClient, QueryObserver } from "@tanstack/react-query";
import { expect, test } from "vitest";

import {
  mapToSchemaChangeDetail,
  mapToSchemaChangeSummaryPage,
} from "@/entities/schema-changes/api/schema-change.mappers";

import {
  generateDetailWire,
  generateSchemaChangesApiResult,
  generateSummaryWire,
} from "../../../../../tests/fake/schema-change";
import { getSchemaChangeQueryOptions } from "./get-schema-change.query";
import { getSchemaChangesQueryOptions } from "./get-schema-changes.query";

test.each(["RUNNING", "APPLIED", "FAILED"] as const)(
  "refreshes detail and history only while a direct load is running (%s)",
  (status) => {
    const detail = mapToSchemaChangeDetail(generateDetailWire({ status }));
    const location = { branchName: detail.branch, schemaChangeId: detail.id };
    const client = new QueryClient();
    const detailOptions = getSchemaChangeQueryOptions(location);
    const historyOptions = getSchemaChangesQueryOptions({ ...location, scope: "BRANCH" });
    expect(getSchemaChangesQueryOptions({ ...location, scope: "MERGE" }).refetchInterval).toBe(
      false
    );
    const detailQuery = new QueryObserver(client, detailOptions).getCurrentQuery();
    const historyQuery = new InfiniteQueryObserver(client, historyOptions).getCurrentQuery();
    detailQuery.setData(detail);
    const history = generateSchemaChangesApiResult([generateSummaryWire({ status })]);
    historyQuery.setData({ pages: [mapToSchemaChangeSummaryPage(history.data)], pageParams: [0] });
    const { refetchInterval: detailInterval } = detailOptions;
    const { refetchInterval: historyInterval } = historyOptions;
    if (typeof detailInterval !== "function" || typeof historyInterval !== "function")
      throw new Error("Missing query polling callbacks");
    for (const interval of [detailInterval(detailQuery), historyInterval(historyQuery)]) {
      if (status === "RUNNING") expect(Number(interval)).toBeGreaterThan(0);
      else expect(interval).toBe(false);
    }
  }
);
