import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { render } from "../../../../tests/components/render";
import { ACCESS_TOKEN_KEY } from "../api/token-storage";
import { AuthProvider, useAuth } from "./auth-provider";

// Tiny probe component: renders the current auth state so the test can
// observe AuthProvider's reaction to `storage` events without poking at
// React internals.
function AuthProbe() {
  const { accessToken, isAuthenticated } = useAuth();
  return (
    <div>
      <span data-testid="token">{accessToken ?? ""}</span>
      <span data-testid="status">{isAuthenticated ? "auth" : "anon"}</span>
    </div>
  );
}

function CaptureQueryClient({ onClient }: { onClient: (client: QueryClient) => void }) {
  onClient(useQueryClient());
  return null;
}

const tokenOfAccount = (accountId: string, issuedAt: number) =>
  ["header", btoa(JSON.stringify({ sub: accountId, iat: issuedAt })), "signature"].join(".");

const ACCOUNT_PROFILE_KEY = ["account-profile", "details"];

describe("AuthProvider — cross-tab storage reconciliation", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    localStorage.clear();
  });

  it("seeds state from localStorage on mount", async () => {
    // GIVEN a populated access token before the provider mounts (mirrors
    // a page load after the user is already signed in)
    localStorage.setItem(ACCESS_TOKEN_KEY, "seeded-token");

    // WHEN the provider mounts
    const component = await render(
      <AuthProvider>
        <AuthProbe />
      </AuthProvider>
    );

    // THEN it picks up the existing token without waiting for a write
    await expect.element(component.getByTestId("token")).toHaveTextContent("seeded-token");
    await expect.element(component.getByTestId("status")).toHaveTextContent("auth");
  });

  it("logs the user out when another tab clears the access token", async () => {
    // GIVEN this tab is authenticated
    localStorage.setItem(ACCESS_TOKEN_KEY, "tab-A-token");
    const component = await render(
      <AuthProvider>
        <AuthProbe />
      </AuthProvider>
    );
    await expect.element(component.getByTestId("status")).toHaveTextContent("auth");

    // WHEN another tab logs out — simulated by clearing storage and
    // dispatching the same StorageEvent the browser would emit cross-tab
    localStorage.removeItem(ACCESS_TOKEN_KEY);
    window.dispatchEvent(
      new StorageEvent("storage", {
        key: ACCESS_TOKEN_KEY,
        oldValue: "tab-A-token",
        newValue: null,
      })
    );

    // THEN this tab follows: state flips to unauthenticated
    await expect.element(component.getByTestId("status")).toHaveTextContent("anon");
    await expect.element(component.getByTestId("token")).toHaveTextContent("");
  });

  it("ignores storage events for unrelated keys", async () => {
    // GIVEN this tab is authenticated
    localStorage.setItem(ACCESS_TOKEN_KEY, "still-good");
    const component = await render(
      <AuthProvider>
        <AuthProbe />
      </AuthProvider>
    );
    await expect.element(component.getByTestId("status")).toHaveTextContent("auth");

    // WHEN a storage event fires for something else (e.g. sidebar collapse,
    // which also uses localStorage)
    window.dispatchEvent(
      new StorageEvent("storage", {
        key: "sidebar:collapsed",
        oldValue: "false",
        newValue: "true",
      })
    );

    // THEN our auth state is undisturbed
    await expect.element(component.getByTestId("status")).toHaveTextContent("auth");
    await expect.element(component.getByTestId("token")).toHaveTextContent("still-good");
  });

  it("logs the user out when another tab calls localStorage.clear()", async () => {
    // GIVEN this tab is authenticated
    localStorage.setItem(ACCESS_TOKEN_KEY, "tab-A-token");
    const component = await render(
      <AuthProvider>
        <AuthProbe />
      </AuthProvider>
    );
    await expect.element(component.getByTestId("status")).toHaveTextContent("auth");

    // WHEN another tab (or DevTools "Clear site data") wipes storage — the
    // browser dispatches a `storage` event with `key: null` for `.clear()`,
    // not a per-key event. The naive `event.key === ACCESS_TOKEN_KEY` guard
    // skipped this case, leaving this tab signed-in against dead tokens.
    localStorage.clear();
    window.dispatchEvent(
      new StorageEvent("storage", { key: null, oldValue: null, newValue: null })
    );

    // THEN this tab reconciles to unauthenticated
    await expect.element(component.getByTestId("status")).toHaveTextContent("anon");
    await expect.element(component.getByTestId("token")).toHaveTextContent("");
  });

  it("marks the cached queries stale when another tab signs in with a different account", async () => {
    // GIVEN this tab holds the first account's cached profile
    const firstAccountToken = tokenOfAccount("account-1", 1);
    const secondAccountToken = tokenOfAccount("account-2", 2);
    localStorage.setItem(ACCESS_TOKEN_KEY, firstAccountToken);
    let client: QueryClient | undefined;
    const component = await render(
      <AuthProvider>
        <AuthProbe />
        <CaptureQueryClient onClient={(c) => (client = c)} />
      </AuthProvider>
    );
    client?.setQueryData(ACCOUNT_PROFILE_KEY, { name: "First account" });

    // WHEN another tab signs in with the second account
    localStorage.setItem(ACCESS_TOKEN_KEY, secondAccountToken);
    window.dispatchEvent(
      new StorageEvent("storage", {
        key: ACCESS_TOKEN_KEY,
        oldValue: firstAccountToken,
        newValue: secondAccountToken,
      })
    );

    // THEN this tab follows the new account and no longer treats the first account's data as fresh
    await expect.element(component.getByTestId("token")).toHaveTextContent(secondAccountToken);
    expect(client?.getQueryState(ACCOUNT_PROFILE_KEY)?.isInvalidated).toBe(true);
  });

  it("keeps the cached queries fresh when another tab refreshes the token of the same account", async () => {
    // GIVEN this tab holds the account's cached profile
    const firstToken = tokenOfAccount("account-1", 1);
    const refreshedToken = tokenOfAccount("account-1", 2);
    localStorage.setItem(ACCESS_TOKEN_KEY, firstToken);
    let client: QueryClient | undefined;
    const component = await render(
      <AuthProvider>
        <AuthProbe />
        <CaptureQueryClient onClient={(c) => (client = c)} />
      </AuthProvider>
    );
    client?.setQueryData(ACCOUNT_PROFILE_KEY, { name: "First account" });

    // WHEN another tab refreshes the access token
    localStorage.setItem(ACCESS_TOKEN_KEY, refreshedToken);
    window.dispatchEvent(
      new StorageEvent("storage", {
        key: ACCESS_TOKEN_KEY,
        oldValue: firstToken,
        newValue: refreshedToken,
      })
    );

    // THEN this tab uses the new token and keeps its cache
    await expect.element(component.getByTestId("token")).toHaveTextContent(refreshedToken);
    expect(client?.getQueryState(ACCOUNT_PROFILE_KEY)?.isInvalidated).toBe(false);
  });

  it("marks the cached queries stale when another tab signs out", async () => {
    // GIVEN this tab holds the account's cached profile
    const token = tokenOfAccount("account-1", 1);
    localStorage.setItem(ACCESS_TOKEN_KEY, token);
    let client: QueryClient | undefined;
    const component = await render(
      <AuthProvider>
        <AuthProbe />
        <CaptureQueryClient onClient={(c) => (client = c)} />
      </AuthProvider>
    );
    client?.setQueryData(ACCOUNT_PROFILE_KEY, { name: "First account" });

    // WHEN another tab signs out
    localStorage.removeItem(ACCESS_TOKEN_KEY);
    window.dispatchEvent(
      new StorageEvent("storage", { key: ACCESS_TOKEN_KEY, oldValue: token, newValue: null })
    );

    // THEN
    await expect.element(component.getByTestId("status")).toHaveTextContent("anon");
    expect(client?.getQueryState(ACCOUNT_PROFILE_KEY)?.isInvalidated).toBe(true);
  });
});
