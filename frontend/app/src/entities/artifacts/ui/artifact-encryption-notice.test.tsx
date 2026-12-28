import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { render } from "../../../../tests/components/render";

vi.mock("@/entities/config/ui/queries/get-app-info.query", () => ({
  useGetAppInfo: vi.fn(),
}));
vi.mock("@/entities/artifacts/ui/queries/check-artifact-encryption.query", () => ({
  useCheckArtifactEncryption: vi.fn(),
}));

import { store } from "@/shared/stores";
import { datetimeAtom } from "@/shared/stores/time.atom";

import type { ArtifactObject } from "@/entities/artifacts/domain/model/artifact";
import { ArtifactEncryptionNotice } from "@/entities/artifacts/ui/artifact-encryption-notice";
import { useCheckArtifactEncryption } from "@/entities/artifacts/ui/queries/check-artifact-encryption.query";
import { useGetAppInfo } from "@/entities/config/ui/queries/get-app-info.query";

const artifact = (encryption: "plaintext" | "encrypted" | "unreadable") =>
  ({ id: "artifact-1", encryption: { value: encryption } }) as unknown as ArtifactObject;

const appInfo = (isEnabled: boolean) =>
  ({
    data: { version: "1.13.0", deployment_id: "d", storage_encryption_enabled: isEnabled },
  }) as unknown as ReturnType<typeof useGetAppInfo>;

const check = (data: object | undefined) =>
  ({ data }) as unknown as ReturnType<typeof useCheckArtifactEncryption>;

describe("ArtifactEncryptionNotice", () => {
  beforeEach(() => {
    vi.mocked(useCheckArtifactEncryption).mockReturnValue(check(undefined));
  });

  const initialUrl = window.location.href;
  afterEach(() => {
    window.history.replaceState(null, "", initialUrl);
    store.set(datetimeAtom, null);
  });

  test("shows the value stored at a past date, not a check result of the current file", async () => {
    // GIVEN
    vi.mocked(useGetAppInfo).mockReturnValue(appInfo(true));
    vi.mocked(useCheckArtifactEncryption).mockReturnValue(check({ encryption: "encrypted" }));
    window.history.replaceState(null, "", "/?at=2026-01-01T00:00:00Z");

    // WHEN
    const component = await render(<ArtifactEncryptionNotice artifact={artifact("plaintext")} />);

    // THEN
    await expect
      .element(component.getByText(/This artifact is stored without encryption/))
      .toBeVisible();
  });

  test("reports an unreadable artifact at a past date without the reason of a current check", async () => {
    // GIVEN
    vi.mocked(useGetAppInfo).mockReturnValue(appInfo(true));
    vi.mocked(useCheckArtifactEncryption).mockReturnValue(
      check({ encryption: "unreadable", reason: "unknown_key" })
    );
    window.history.replaceState(null, "", "/?at=2026-01-01T00:00:00Z");

    // WHEN
    const component = await render(<ArtifactEncryptionNotice artifact={artifact("unreadable")} />);

    // THEN
    await expect.element(component.getByText(/cannot be read/)).toBeVisible();
    await expect
      .element(component.getByText(/It was not encrypted with the current key/))
      .not.toBeInTheDocument();
  });

  test("warns when the file is plaintext and encryption is enabled", async () => {
    vi.mocked(useGetAppInfo).mockReturnValue(appInfo(true));

    const component = await render(<ArtifactEncryptionNotice artifact={artifact("plaintext")} />);

    await expect
      .element(component.getByText(/This artifact is stored without encryption/))
      .toBeVisible();
  });

  test("shows nothing when the file is plaintext and encryption is disabled", async () => {
    vi.mocked(useGetAppInfo).mockReturnValue(appInfo(false));

    const component = await render(<ArtifactEncryptionNotice artifact={artifact("plaintext")} />);

    await expect
      .element(component.getByTestId("artifact-encryption-notice"))
      .not.toBeInTheDocument();
  });

  test("shows no notice when the check confirms that the file is encrypted", async () => {
    vi.mocked(useGetAppInfo).mockReturnValue(appInfo(true));
    vi.mocked(useCheckArtifactEncryption).mockReturnValue(
      check({ encryption: "encrypted", reason: null, updated: false })
    );

    const component = await render(<ArtifactEncryptionNotice artifact={artifact("encrypted")} />);

    await expect
      .element(component.getByTestId("artifact-encryption-notice"))
      .not.toBeInTheDocument();
  });

  test("does not warn about plaintext when the check found the file missing", async () => {
    vi.mocked(useGetAppInfo).mockReturnValue(appInfo(true));
    vi.mocked(useCheckArtifactEncryption).mockReturnValue(
      check({ encryption: "plaintext", reason: "missing", updated: false })
    );

    const component = await render(<ArtifactEncryptionNotice artifact={artifact("plaintext")} />);

    await expect
      .element(component.getByTestId("artifact-encryption-notice"))
      .not.toBeInTheDocument();
  });

  test("shows an error with the reason when the check finds the file unreadable", async () => {
    vi.mocked(useGetAppInfo).mockReturnValue(appInfo(true));
    vi.mocked(useCheckArtifactEncryption).mockReturnValue(
      check({ encryption: "unreadable", reason: "unknown_key", updated: true })
    );

    const component = await render(<ArtifactEncryptionNotice artifact={artifact("encrypted")} />);

    await expect
      .element(
        component.getByText(
          /cannot be read with the current encryption key. It was not encrypted with the current key./
        )
      )
      .toBeVisible();
  });

  test.each([
    ["no_key", "No encryption key is configured."],
    ["unsupported_format", "The file is in a format this version cannot read."],
    ["truncated", "The file is incomplete."],
  ])("explains an unreadable file with the reason %s", async (reason, detail) => {
    vi.mocked(useGetAppInfo).mockReturnValue(appInfo(true));
    vi.mocked(useCheckArtifactEncryption).mockReturnValue(
      check({ encryption: "unreadable", reason, updated: false })
    );

    const component = await render(<ArtifactEncryptionNotice artifact={artifact("unreadable")} />);

    await expect
      .element(
        component.getByText(
          `This artifact is encrypted but cannot be read with the current encryption key. ${detail}`
        )
      )
      .toBeVisible();
  });

  test("reports that the file of an unreadable artifact is missing", async () => {
    vi.mocked(useGetAppInfo).mockReturnValue(appInfo(true));
    vi.mocked(useCheckArtifactEncryption).mockReturnValue(
      check({ encryption: "unreadable", reason: "missing", updated: false })
    );

    const component = await render(<ArtifactEncryptionNotice artifact={artifact("unreadable")} />);

    await expect
      .element(component.getByText("The file of this artifact is missing from the storage."))
      .toBeVisible();
  });

  test("the check overrides the stored value", async () => {
    vi.mocked(useGetAppInfo).mockReturnValue(appInfo(true));
    vi.mocked(useCheckArtifactEncryption).mockReturnValue(
      check({ encryption: "encrypted", reason: null, updated: true })
    );

    const component = await render(<ArtifactEncryptionNotice artifact={artifact("unreadable")} />);

    await expect
      .element(component.getByTestId("artifact-encryption-notice"))
      .not.toBeInTheDocument();
  });
});
