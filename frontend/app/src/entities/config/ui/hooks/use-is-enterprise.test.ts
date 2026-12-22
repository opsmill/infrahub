import { describe, expect, it, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { useConfig } from "@/entities/config/ui/config-provider";
import { useIsEnterprise } from "@/entities/config/ui/hooks/use-is-enterprise";

import { generateConfig } from "../../../../../tests/fake/config";

vi.mock("@/entities/config/ui/config-provider");

describe("useIsEnterprise", () => {
  it.each([
    { installationType: "enterprise", expected: true },
    { installationType: "community", expected: false },
    { installationType: "unknown", expected: false },
  ])(
    "treats only the enterprise edition as Enterprise ($installationType)",
    async ({ installationType, expected }) => {
      // GIVEN
      vi.mocked(useConfig).mockReturnValue(generateConfig({ installation_type: installationType }));

      // WHEN
      const { result } = await renderHook(() => useIsEnterprise());

      // THEN
      expect(result.current).toBe(expected);
    }
  );
});
