import { describe, expect, test } from "vitest";

import { toScheduledWorkflows } from "@/entities/tasks/api/scheduled-workflows.mappers";

import {
  generateScheduledWorkflowEdge as generateEdge,
  type ScheduledWorkflowsWire as ScheduledWorkflowsResponse,
} from "../../../../tests/fake/scheduled-workflow";

const generateFailedScheduledEdge = () =>
  generateEdge({
    failed_count: 2,
    cancelled_count: 57,
    latest_run: {
      id: "run-1",
      state: "SCHEDULED",
      expected_start_time: "2026-12-01T11:59:00+00:00",
      start_time: null,
    },
  });

describe("toScheduledWorkflows", () => {
  test("maps each edge to a scheduled workflow with its latest run", () => {
    // GIVEN
    const response: ScheduledWorkflowsResponse = { edges: [generateFailedScheduledEdge()] };

    // WHEN
    const workflows = toScheduledWorkflows(response);

    // THEN
    expect(workflows).toEqual([
      {
        name: "clean-up-deadlocks",
        schedules: ["* * * * *"],
        paused: false,
        failedCount: 2,
        cancelledCount: 57,
        windowStart: "2026-11-30T12:00:00+00:00",
        windowEnd: "2026-12-01T12:00:00+00:00",
        latestRun: {
          id: "run-1",
          state: "SCHEDULED",
          expectedStartTime: "2026-12-01T11:59:00+00:00",
          startTime: null,
        },
      },
    ]);
  });

  test("maps a flow that has never run to a workflow without a latest run", () => {
    // GIVEN
    const response: ScheduledWorkflowsResponse = { edges: [generateEdge({ latest_run: null })] };

    // WHEN
    const workflows = toScheduledWorkflows(response);

    // THEN
    expect(workflows[0]?.latestRun).toBeNull();
  });

  test("rejects a window time that is not a string", () => {
    // GIVEN
    const response: ScheduledWorkflowsResponse = { edges: [generateEdge({ window_start: 42 })] };

    // WHEN
    const mapAll = () => toScheduledWorkflows(response);

    // THEN
    expect(mapAll).toThrow("Expected an ISO 8601 DateTime string");
  });
});
