import { focusManager } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { getAppInfo } from "@/entities/config/domain/use-cases/get-app-info";
import {
  appInfoRefetchIntervalMs,
  useGetAppInfo,
} from "@/entities/config/ui/queries/get-app-info.query";

import { render } from "../../../../../tests/components/render";
import { generateEvaluation, generateLicenseInfo } from "../../../../../tests/fake/license";

vi.mock("@/entities/config/domain/use-cases/get-app-info");

const ONE_HOUR_MS = 60 * 60 * 1000;

function AppVersion() {
  const { data } = useGetAppInfo();
  return <span>{data ? `v${data.version}` : "loading"}</span>;
}

function answerVersions(first: string, next: string) {
  const appInfo = (version: string) => ({
    version,
    deployment_id: "abc-123-def",
    storage_encryption_enabled: false,
    license: generateLicenseInfo(),
  });
  vi.mocked(getAppInfo).mockResolvedValueOnce(appInfo(first)).mockResolvedValue(appInfo(next));
}

beforeEach(() => {
  answerVersions("1.12.0", "1.12.1");
});

afterEach(() => {
  vi.useRealTimers();
  focusManager.setFocused(undefined);
  vi.clearAllMocks();
});

describe("useGetAppInfo", () => {
  test("refreshes the app info every hour", async () => {
    // GIVEN
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const component = await render(<AppVersion />);
    await expect.element(component.getByText("v1.12.0")).toBeVisible();

    // WHEN
    vi.advanceTimersByTime(ONE_HOUR_MS);

    // THEN
    await expect.element(component.getByText("v1.12.1")).toBeVisible();
  });

  test("refreshes the app info whenever the window regains focus, even while it is fresh", async () => {
    // GIVEN
    const component = await render(<AppVersion />);
    await expect.element(component.getByText("v1.12.0")).toBeVisible();
    focusManager.setFocused(false);

    // WHEN
    focusManager.setFocused(true);

    // THEN
    await expect.element(component.getByText("v1.12.1")).toBeVisible();
  });

  test("refreshes the app info just after the license period ends when that comes before the hour", async () => {
    // GIVEN
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    vi.setSystemTime(new Date("2026-12-31T09:20:00Z"));
    const appInfo = (version: string) => ({
      version,
      deployment_id: "abc-123-def",
      storage_encryption_enabled: false,
      license: generateEvaluation({ ends_at: "2026-12-31T09:30:00Z" }),
    });
    vi.mocked(getAppInfo)
      .mockReset()
      .mockResolvedValueOnce(appInfo("1.12.0"))
      .mockResolvedValue(appInfo("1.12.1"));
    const component = await render(<AppVersion />);
    await expect.element(component.getByText("v1.12.0")).toBeVisible();

    // WHEN
    vi.advanceTimersByTime(10 * 60 * 1000 + 5 * 1000);

    // THEN
    await expect.element(component.getByText("v1.12.1")).toBeVisible();
  });
});

describe("appInfoRefetchIntervalMs", () => {
  const NOW = Date.parse("2026-12-31T09:20:00Z");
  const withDates = (starts_at: string | null, ends_at: string | null) => ({
    version: "1.13.0",
    deployment_id: "abc-123-def",
    storage_encryption_enabled: false,
    license: generateLicenseInfo({ starts_at, ends_at }),
  });
  const withEnd = (ends_at: string | null) => withDates(null, ends_at);

  test.each([
    { case: "no app info yet", appInfo: undefined, wait: ONE_HOUR_MS },
    { case: "no end date", appInfo: withEnd(null), wait: ONE_HOUR_MS },
    {
      case: "an end date that has passed",
      appInfo: withEnd("2026-12-31T09:00:00Z"),
      wait: ONE_HOUR_MS,
    },
    {
      case: "an end date more than an hour away",
      appInfo: withEnd("2026-12-31T11:00:00Z"),
      wait: ONE_HOUR_MS,
    },
    {
      case: "an end date 10 minutes away",
      appInfo: withEnd("2026-12-31T09:30:00Z"),
      wait: 10 * 60 * 1000 + 5 * 1000,
    },
    {
      case: "a start date 10 minutes away",
      appInfo: withDates("2026-12-31T09:30:00Z", "2027-01-30T09:30:00Z"),
      wait: 10 * 60 * 1000 + 5 * 1000,
    },
    {
      case: "a start date and an end date both less than an hour away",
      appInfo: withDates("2026-12-31T09:30:00Z", "2026-12-31T09:40:00Z"),
      wait: 10 * 60 * 1000 + 5 * 1000,
    },
    {
      case: "a start date that has passed and an end date 10 minutes away",
      appInfo: withDates("2026-12-01T09:30:00Z", "2026-12-31T09:30:00Z"),
      wait: 10 * 60 * 1000 + 5 * 1000,
    },
  ])("waits the right time with $case", ({ appInfo, wait }) => {
    expect(appInfoRefetchIntervalMs(appInfo, NOW)).toBe(wait);
  });

  test("waits an hour when the license is malformed", () => {
    // The API contract does not allow this shape, so it is cast to reach the function.
    const appInfo = { ...withEnd(null), license: undefined } as unknown as Parameters<
      typeof appInfoRefetchIntervalMs
    >[0];

    expect(appInfoRefetchIntervalMs(appInfo, NOW)).toBe(ONE_HOUR_MS);
  });
});
