import { describe, expect, it } from "vitest";

import { renderUrlHook } from "../../../../../tests/components/render-url-hook";
import { useBranchUrls } from "./branch-urls";

describe("useBranchUrls", () => {
  it("encodes the viewed branch independently of the working branch", async () => {
    const urls = await renderUrlHook(useBranchUrls, { branch: "work" });
    expect(urls.details("feature/a", "data")).toBe("/branches/feature%2Fa/data?branch=work");
  });
  it("targets a specific branch while keeping the time-machine date", async () => {
    const at = new Date("2026-01-01T00:00:00Z");
    const urls = await renderUrlHook(useBranchUrls, { branch: "work", at });
    const url = new URL(
      urls.details("feature", undefined, { branch: "feature" }),
      window.location.origin
    );
    expect(url.pathname).toBe("/branches/feature");
    expect(url.searchParams.get("branch")).toBe("feature");
    expect(url.searchParams.get("at")).toBe(at.toISOString());
  });
});
