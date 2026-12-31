import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type React from "react";
import { beforeEach, describe, expect, test, vi } from "vitest";
import { renderHook } from "vitest-browser-react";

import { TimeFrameContext } from "@/shared/routing/time-frame-provider";

import { checkArtifactEncryption } from "@/entities/artifacts/domain/use-cases/check-artifact-encryption";
import { useCheckArtifactEncryption } from "@/entities/artifacts/ui/queries/check-artifact-encryption.query";
import { useAuth } from "@/entities/authentication/ui/auth-provider";
import { CurrentBranchProvider } from "@/entities/branches/ui/current-branch-provider";

import { generateBranch } from "../../../../../tests/fake/branch";

vi.mock("@/entities/artifacts/domain/use-cases/check-artifact-encryption");
vi.mock("@/entities/authentication/ui/auth-provider");

const branch = generateBranch();

const wrapperAt = (date: Date | null) => {
  return ({ children }: { children: React.ReactNode }) => (
    <TimeFrameContext value={date ? { date, value: date.toISOString() } : null}>
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <CurrentBranchProvider value={{ currentBranch: branch, setCurrentBranch: () => {} }}>
          {children}
        </CurrentBranchProvider>
      </QueryClientProvider>
    </TimeFrameContext>
  );
};

describe("useCheckArtifactEncryption", () => {
  const checkArtifactEncryptionMock = vi.mocked(checkArtifactEncryption);

  beforeEach(() => {
    checkArtifactEncryptionMock.mockReset();
    checkArtifactEncryptionMock.mockResolvedValue({ encryption: "encrypted", updated: false });
    vi.mocked(useAuth).mockReturnValue({ isAuthenticated: true } as ReturnType<typeof useAuth>);
  });

  test("sends the check when the current data is viewed", async () => {
    // WHEN
    const { result } = await renderHook(() => useCheckArtifactEncryption("artifact-1"), {
      wrapper: wrapperAt(null),
    });

    // THEN
    await expect.poll(() => result.current.data).toMatchObject({ encryption: "encrypted" });
    expect(checkArtifactEncryptionMock).toHaveBeenCalledTimes(1);
    expect(checkArtifactEncryptionMock).toHaveBeenCalledWith({
      artifactId: "artifact-1",
      branchName: branch.name,
    });
  });

  test("does not send the check while a past date is viewed", async () => {
    // WHEN
    const { result } = await renderHook(() => useCheckArtifactEncryption("artifact-1"), {
      wrapper: wrapperAt(new Date("2026-01-01T00:00:00Z")),
    });

    // THEN
    expect(result.current.fetchStatus).toBe("idle");
    expect(result.current.data).toBeUndefined();
    expect(checkArtifactEncryptionMock).not.toHaveBeenCalled();
  });

  test("does not send the check for an anonymous visitor", async () => {
    // GIVEN
    vi.mocked(useAuth).mockReturnValue({ isAuthenticated: false } as ReturnType<typeof useAuth>);

    // WHEN
    const { result } = await renderHook(() => useCheckArtifactEncryption("artifact-1"), {
      wrapper: wrapperAt(null),
    });

    // THEN
    expect(result.current.fetchStatus).toBe("idle");
    expect(result.current.data).toBeUndefined();
    expect(checkArtifactEncryptionMock).not.toHaveBeenCalled();
  });
});
