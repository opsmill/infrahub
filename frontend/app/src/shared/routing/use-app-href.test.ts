import { describe, expect, expectTypeOf, it } from "vitest";

import { renderUrlHook } from "../../../tests/components/render-url-hook";
import { type AppHrefOptions, useAppHref } from "./use-app-href";

describe("useAppHref", () => {
  const at = new Date("2025-01-02T03:04:00Z");
  it("reserves branch and at for top-level options", () => {
    expectTypeOf<{ branch: string }>().not.toMatchTypeOf<NonNullable<AppHrefOptions["query"]>>();
    expectTypeOf<{ at: string }>().not.toMatchTypeOf<NonNullable<AppHrefOptions["query"]>>();
  });

  it("omits a default branch regardless of its name", async () => {
    const href = await renderUrlHook(useAppHref);
    expect(href("/profile")).toBe("/profile");
  });

  it("allows explicit destinations, overrides and clearing inherited values", async () => {
    const href = await renderUrlHook(useAppHref, { branch: "work", at });
    expect(href("/tasks?branch=other#logs")).toBe(
      "/tasks?branch=other&at=2025-01-02T03%3A04%3A00.000Z#logs"
    );
    expect(href("/tasks?branch=other", { branch: null, at: null })).toBe("/tasks");
    expect(href("/tasks", { branch: "feature/a", at: null, query: { q: "a+b" } })).toBe(
      "/tasks?branch=feature%2Fa&q=a%2Bb"
    );
    expect(href("/", { at: new Date("2026-03-04T00:00:00Z") })).toBe(
      "/?branch=work&at=2026-03-04T00%3A00%3A00.000Z"
    );
  });
});
