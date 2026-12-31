import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";

import { ACCESS_TOKEN_KEY } from "@/entities/authentication/api/token-storage";
import { AuthProvider, useAuth } from "@/entities/authentication/ui/auth-provider";
import { getAccountProfile } from "@/entities/user-profile/domain/use-cases/get-account-profile";
import { useGetAccountProfile } from "@/entities/user-profile/ui/queries/get-account-profile.query";

import {
  createPendingResponse,
  openPage,
  passTime,
  useMovableClock,
} from "../../../../tests/components/application-query-client";

vi.mock("@/entities/user-profile/domain/use-cases/get-account-profile");

type AccountProfile = Awaited<ReturnType<typeof getAccountProfile>>;

const profileOf = (name: string) => ({ label: { value: name } }) as unknown as AccountProfile;

const tokenOf = (accountId: string) =>
  ["header", btoa(JSON.stringify({ sub: accountId })), "signature"].join(".");

/** Like the date preferences: the server refuses the request of a user who is not signed in. */
function AccountNameOfSignedInUser() {
  return useAuth().isAuthenticated ? <AccountName /> : <p>Not signed in</p>;
}

function AccountName() {
  const { data } = useGetAccountProfile();
  return <p>{data ? `Signed in as ${data.label?.value}` : "Loading account"}</p>;
}

const openAccountPage = () =>
  openPage(
    <AuthProvider>
      <AccountName />
    </AuthProvider>
  );

const signOutInAnotherTab = () => {
  localStorage.removeItem(ACCESS_TOKEN_KEY);
  window.dispatchEvent(
    new StorageEvent("storage", {
      key: ACCESS_TOKEN_KEY,
      oldValue: tokenOf("alice"),
      newValue: null,
    })
  );
};

const signInWithAnotherAccountInAnotherTab = () => {
  localStorage.setItem(ACCESS_TOKEN_KEY, tokenOf("bob"));
  window.dispatchEvent(
    new StorageEvent("storage", {
      key: ACCESS_TOKEN_KEY,
      oldValue: tokenOf("alice"),
      newValue: tokenOf("bob"),
    })
  );
};

describe("an account change in another tab", () => {
  beforeEach(() => {
    useMovableClock();
    localStorage.setItem(ACCESS_TOKEN_KEY, tokenOf("alice"));
  });

  afterEach(async () => {
    await cleanup();
    queryClient.clear();
    localStorage.clear();
    vi.useRealTimers();
    vi.resetAllMocks();
  });

  test("replaces the profile of the previous account", async () => {
    // GIVEN
    vi.mocked(getAccountProfile).mockResolvedValueOnce(profileOf("Alice"));
    const page = await openAccountPage();
    await expect.element(page.getByText("Signed in as Alice")).toBeVisible();
    vi.mocked(getAccountProfile).mockResolvedValue(profileOf("Bob"));

    // WHEN
    signInWithAnotherAccountInAnotherTab();

    // THEN
    await expect.element(page.getByText("Signed in as Bob")).toBeVisible();
  });

  test("hides the profile of the previous account while the next one loads", async () => {
    // GIVEN
    vi.mocked(getAccountProfile).mockResolvedValueOnce(profileOf("Alice"));
    const page = await openAccountPage();
    await expect.element(page.getByText("Signed in as Alice")).toBeVisible();
    vi.mocked(getAccountProfile).mockReturnValue(new Promise(() => {}));

    // WHEN
    signInWithAnotherAccountInAnotherTab();

    // THEN
    await expect.element(page.getByText("Loading account")).toBeVisible();
  });

  test("ignores a profile that was requested for the previous account and arrives later", async () => {
    // GIVEN
    const alice = createPendingResponse<AccountProfile>();
    vi.mocked(getAccountProfile).mockReturnValueOnce(alice.response);
    vi.mocked(getAccountProfile).mockResolvedValue(profileOf("Bob"));
    const page = await openAccountPage();
    await vi.waitFor(() => expect(getAccountProfile).toHaveBeenCalledTimes(1));

    // WHEN
    signInWithAnotherAccountInAnotherTab();
    await expect.element(page.getByText("Signed in as Bob")).toBeVisible();
    alice.respondWith(profileOf("Alice"));

    // THEN
    await page.unmount();
    passTime(5);
    const nextPage = await openAccountPage();
    await expect.element(nextPage.getByText("Signed in as Bob")).toBeVisible();
  });
});

describe("a sign-out in another tab", () => {
  beforeEach(() => {
    localStorage.setItem(ACCESS_TOKEN_KEY, tokenOf("alice"));
  });

  afterEach(async () => {
    await cleanup();
    queryClient.clear();
    localStorage.clear();
    vi.resetAllMocks();
  });

  test("sends no request that needs a signed-in user, which would open the login page", async () => {
    // GIVEN
    vi.mocked(getAccountProfile).mockResolvedValue(profileOf("Alice"));
    const page = await openPage(
      <AuthProvider>
        <AccountNameOfSignedInUser />
      </AuthProvider>
    );
    await expect.element(page.getByText("Signed in as Alice")).toBeVisible();

    // WHEN
    signOutInAnotherTab();

    // THEN
    await expect.element(page.getByText("Not signed in")).toBeVisible();
    expect(getAccountProfile).toHaveBeenCalledTimes(1);
  });
});
