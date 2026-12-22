import { focusManager } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { queryClient } from "@/shared/api/rest/client";

import { getAppInfo } from "@/entities/config/domain/use-cases/get-app-info";
import { ConfigContext } from "@/entities/config/ui/config-provider";
import { useGetAppInfo } from "@/entities/config/ui/queries/get-app-info.query";

import { render } from "../../../../tests/components/render";
import { AboutModal } from "./about-modal";

vi.mock("@/entities/config/domain/use-cases/get-app-info");

const config = { installation_type: "community" } as any;

function RefreshFailed() {
  const { isError } = useGetAppInfo();
  return isError ? <span>refresh failed</span> : null;
}

function renderAboutModal(props = {}) {
  return render(
    <ConfigContext value={config}>
      <AboutModal isOpen={true} onOpenChange={() => {}} {...props} />
      <RefreshFailed />
    </ConfigContext>
  );
}

describe("AboutModal", () => {
  beforeEach(() => {
    queryClient.clear();
    vi.mocked(getAppInfo).mockResolvedValue({
      version: "1.8.4",
      deployment_id: "abc-123-def",
      storage_encryption_enabled: false,
      license: {
        status: "not_required",
        kind: null,
        label: null,
        starts_at: null,
        ends_at: null,
        banner: { audience: "none", message: null, link: null },
      },
    });
  });

  test("should display version, edition, and deployment ID", async () => {
    const component = await renderAboutModal();

    await expect.element(component.getByText("v1.8.4")).toBeVisible();
    await expect.element(component.getByText("community")).toBeVisible();
    await expect.element(component.getByText("abc-123-def")).toBeVisible();
  });

  afterEach(() => {
    focusManager.setFocused(undefined);
  });

  test("keeps the version and the deployment ID loaded before when a refresh fails", async () => {
    // GIVEN
    const component = await renderAboutModal();
    await expect.element(component.getByText("v1.8.4")).toBeVisible();
    vi.mocked(getAppInfo).mockRejectedValue(new Error("Failed to fetch"));
    focusManager.setFocused(false);

    // WHEN
    focusManager.setFocused(true);

    // THEN
    await expect.element(component.getByText("refresh failed")).toBeInTheDocument();
    await expect.element(component.getByText("v1.8.4")).toBeVisible();
    await expect.element(component.getByText("abc-123-def")).toBeVisible();
    expect(component.getByText("N/A").query()).toBeNull();
  });

  test("should display N/A when app info fails to load", async () => {
    vi.mocked(getAppInfo).mockRejectedValue(new Error("Failed to fetch"));

    const component = await renderAboutModal();

    await expect.element(component.getByText("community")).toBeVisible();
    await expect.element(component.getByText("N/A").first()).toBeVisible();
    expect(component.getByText("N/A").elements().length).toBe(2);
  });

  test("should render the Infrahub logo", async () => {
    const component = await renderAboutModal();

    await expect.element(component.getByRole("img", { name: "Infrahub logo" })).toBeVisible();
  });

  test("should have copy buttons for each field", async () => {
    const component = await renderAboutModal();

    await expect.element(component.getByText("v1.8.4")).toBeVisible();
    const copyButtons = component.getByRole("button", { name: /copy/i });
    expect(copyButtons.elements().length).toBe(3);
  });

  test("should call onOpenChange when close button is clicked", async () => {
    const onOpenChange = vi.fn();

    const component = await renderAboutModal({ onOpenChange });
    await component.getByRole("button", { name: "Close" }).click();

    expect(onOpenChange).toHaveBeenCalledWith(false);
  });
});
