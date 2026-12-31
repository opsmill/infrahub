import { afterEach, describe, expect, it, vi } from "vitest";

import {
  buildClearBranchIfCurrent,
  buildNavigateToBranchList,
} from "./use-navigate-after-branch-removal";

const initialUrl = window.location.href;
afterEach(() => {
  window.history.replaceState(null, "", initialUrl);
});

describe("buildNavigateToBranchList", () => {
  it.each([
    ["first", "/branches?branch=second&at=2025-03-01"],
    ["second", "/branches?at=2025-03-01"],
  ])("reads the branch and date at completion when deleting %s", (deleted, expected) => {
    const navigate = vi.fn();
    window.history.replaceState(null, "", "/branches?branch=first&at=2025-01-01");
    const go = buildNavigateToBranchList(navigate);

    window.history.replaceState(null, "", "/branches?branch=second&at=2025-03-01");
    go(deleted);

    expect(navigate).toHaveBeenCalledWith(expected, { replace: true });
  });

  it("should strip branch QSP when deleted branch matches current branch", () => {
    // GIVEN
    const navigate = vi.fn();
    window.history.replaceState(null, "", "/branches?branch=feature-1");
    const navigateToBranchList = buildNavigateToBranchList(navigate);

    // WHEN
    navigateToBranchList("feature-1");

    // THEN
    expect(navigate).toHaveBeenCalledWith("/branches", { replace: true });
  });

  it("should preserve branch QSP when deleted branch does not match current branch", () => {
    // GIVEN
    const navigate = vi.fn();
    window.history.replaceState(null, "", "/branches?branch=main");
    const navigateToBranchList = buildNavigateToBranchList(navigate);

    // WHEN
    navigateToBranchList("feature-1");

    // THEN
    expect(navigate).toHaveBeenCalledWith("/branches?branch=main", { replace: true });
  });

  it("should preserve branch QSP when deletedBranchName is undefined", () => {
    // GIVEN
    const navigate = vi.fn();
    window.history.replaceState(null, "", "/branches?branch=main");
    const navigateToBranchList = buildNavigateToBranchList(navigate);

    // WHEN
    navigateToBranchList();

    // THEN
    expect(navigate).toHaveBeenCalledWith("/branches?branch=main", { replace: true });
  });

  it("should navigate when no branch QSP is set", () => {
    // GIVEN
    const navigate = vi.fn();
    window.history.replaceState(null, "", "/branches");
    const navigateToBranchList = buildNavigateToBranchList(navigate);

    // WHEN
    navigateToBranchList("feature-1");

    // THEN
    expect(navigate).toHaveBeenCalledWith("/branches", { replace: true });
  });
});

describe("buildClearBranchIfCurrent", () => {
  it("uses the location at completion and leaves unrelated parameters and the fragment intact", () => {
    const navigate = vi.fn();
    window.history.replaceState(null, "", "/branches?branch=first");
    const clear = buildClearBranchIfCurrent(navigate);

    window.history.replaceState(null, "", "/tasks?branch=second&filter=a&filter=b#logs");
    clear("first");
    expect(navigate).not.toHaveBeenCalled();

    clear("second");
    expect(navigate).toHaveBeenCalledWith(
      { pathname: "/tasks", search: "filter=a&filter=b", hash: "#logs" },
      { replace: true }
    );
  });

  it("should clear branch QSP when deleted branch matches current branch", () => {
    // GIVEN
    const navigate = vi.fn();
    window.history.replaceState(null, "", "/branches?branch=feature-1");
    const currentPathname = window.location.pathname;
    const clearBranchIfCurrent = buildClearBranchIfCurrent(navigate);

    // WHEN
    clearBranchIfCurrent("feature-1");

    // THEN
    expect(navigate).toHaveBeenCalledWith(
      { pathname: currentPathname, search: "", hash: "" },
      { replace: true }
    );
  });

  it("should not navigate when deleted branch does not match current branch", () => {
    // GIVEN
    const navigate = vi.fn();
    window.history.replaceState(null, "", "/branches?branch=main");
    const clearBranchIfCurrent = buildClearBranchIfCurrent(navigate);

    // WHEN
    clearBranchIfCurrent("feature-1");

    // THEN
    expect(navigate).not.toHaveBeenCalled();
  });

  it("should not navigate when deletedBranchName is undefined", () => {
    // GIVEN
    const navigate = vi.fn();
    window.history.replaceState(null, "", "/branches?branch=main");
    const clearBranchIfCurrent = buildClearBranchIfCurrent(navigate);

    // WHEN
    clearBranchIfCurrent();

    // THEN
    expect(navigate).not.toHaveBeenCalled();
  });
});
