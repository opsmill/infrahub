import { type MutationOptions, QueryObserver } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PRIORITY_HEADER } from "@/shared/api/priority";
import { MAX_RETRIES } from "@/shared/api/rate-limit/policy";
import { SHED_USER_MESSAGE } from "@/shared/api/rate-limit/shed-envelope";

import { schemaQueryKeys } from "@/entities/schema/ui/queries/schema.query-keys";

import { shedResponse } from "../../../../tests/fake/shed-response";
import { apiClient, authMiddleware, queryClient } from "./client";

function createResponse() {
  let resolve: (data: string) => void = () => {};
  const promise = new Promise<string>((r) => {
    resolve = r;
  });
  return { promise, resolve: (data: string) => resolve(data) };
}

describe("queryClient — how long fetched data stays fresh", () => {
  const PAGE_KEY = ["some-query"];

  const openPage = async (queryKey: readonly unknown[] = PAGE_KEY) => {
    const queryFn = vi.fn(() => "data");
    await queryClient.query({ queryKey, queryFn });
    return { sentRequest: queryFn.mock.calls.length === 1 };
  };

  const save = (options: MutationOptions) =>
    queryClient
      .getMutationCache()
      .build(queryClient, options)
      .execute(undefined)
      .catch(() => null);

  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    queryClient.clear();
    vi.useRealTimers();
  });

  it.each([
    { seconds: 29, sentRequest: false },
    { seconds: 30, sentRequest: true },
  ])(
    "sends a request again after $seconds seconds: $sentRequest",
    async ({ seconds, sentRequest }) => {
      // GIVEN
      await openPage();

      // WHEN
      vi.advanceTimersByTime(seconds * 1000);

      // THEN
      expect(await openPage()).toEqual({ sentRequest });
    }
  );

  it.each([
    ["succeeded", () => Promise.resolve(null)],
    ["failed", () => Promise.reject(new Error("refused"))],
  ])("loads a page again when it is opened after a change has %s", async (_, mutationFn) => {
    // GIVEN
    await openPage();

    // WHEN
    await save({ mutationFn });

    // THEN
    expect(await openPage()).toEqual({ sentRequest: true });
  });

  it("reuses the data that a page loaded after the change", async () => {
    // GIVEN
    await save({ mutationFn: () => Promise.resolve(null) });
    await openPage();

    // WHEN
    vi.advanceTimersByTime(3000);

    // THEN
    expect(await openPage()).toEqual({ sentRequest: false });
  });

  it("does not load the page on screen again after a change", async () => {
    // GIVEN
    const queryFn = vi.fn(() => "data");
    const page = new QueryObserver(queryClient, { queryKey: PAGE_KEY, queryFn });
    const closePage = page.subscribe(() => undefined);
    await vi.advanceTimersByTimeAsync(0);

    // WHEN
    await save({ mutationFn: () => Promise.resolve(null) });
    await vi.advanceTimersByTimeAsync(0);

    // THEN
    expect(queryFn).toHaveBeenCalledTimes(1);
    closePage();
  });

  it("keeps fresh the data that the change itself has loaded again", async () => {
    // GIVEN
    await openPage();

    // WHEN
    await save({
      mutationFn: () => Promise.resolve(null),
      onSuccess: () => queryClient.fetchQuery({ queryKey: PAGE_KEY, queryFn: () => "new data" }),
    });

    // THEN
    expect(await openPage()).toEqual({ sentRequest: false });
  });

  describe("a request sent before a change whose response arrives after it", () => {
    const requestPage = () => {
      const { promise, resolve } = createResponse();
      const queryFn = vi.fn(() => promise);
      const request = queryClient.query({ queryKey: PAGE_KEY, queryFn });
      return { request, respondWith: resolve };
    };

    it("loads the page again when the user opens it later", async () => {
      // GIVEN
      const { request, respondWith } = requestPage();
      await save({ mutationFn: () => Promise.resolve(null) });

      // WHEN
      respondWith("data from before the change");
      await request;

      // THEN
      expect(await openPage()).toEqual({ sentRequest: true });
    });

    it("loads a page on screen again at once", async () => {
      // GIVEN
      const { promise, resolve } = createResponse();
      const queryFn = vi.fn(async () => "data from after the change");
      queryFn.mockReturnValueOnce(promise);
      const page = new QueryObserver(queryClient, { queryKey: PAGE_KEY, queryFn });
      const closePage = page.subscribe(() => undefined);
      await save({ mutationFn: () => Promise.resolve(null) });

      // WHEN
      resolve("data from before the change");

      // THEN
      await vi.waitFor(() =>
        expect(page.getCurrentResult().data).toBe("data from after the change")
      );
      expect(queryFn).toHaveBeenCalledTimes(2);
      closePage();
    });

    it("keeps the response of a request sent after the change", async () => {
      // GIVEN
      await save({ mutationFn: () => Promise.resolve(null) });
      const { request, respondWith } = requestPage();

      // WHEN
      respondWith("data from after the change");
      await request;

      // THEN
      expect(await openPage()).toEqual({ sentRequest: false });
    });
  });

  it("does not download the schema again after a change", async () => {
    // GIVEN
    const schemaKey = schemaQueryKeys.load({ branchName: "main", atDate: null, schemaHash: "1" });
    await openPage(schemaKey);

    // WHEN
    await save({ mutationFn: () => Promise.resolve(null) });

    // THEN
    expect(await openPage(schemaKey)).toEqual({ sentRequest: false });
  });
});

describe("authMiddleware.onRequest — outbound X-Priority header", () => {
  beforeEach(() => {
    // The middleware calls getAccessToken(), which reads localStorage. In
    // node mode there is no localStorage, so provide a minimal stub returning
    // no token (the auth branch is irrelevant to the priority assertion).
    vi.stubGlobal("localStorage", {
      getItem: () => null,
      setItem: () => {},
      removeItem: () => {},
      clear: () => {},
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("stamps X-Priority: high by default", async () => {
    const request = new Request("http://localhost:8000/api/test");

    await authMiddleware.onRequest?.({ request } as never);

    expect(request.headers.get(PRIORITY_HEADER)).toBe("high");
  });
});

describe("authMiddleware 401 replay — X-Priority survives the stored clone", () => {
  let querySpy: ReturnType<typeof vi.spyOn>;
  let fetchSpy: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    // getAccessToken() must return a token so `onRequest` takes the branch that
    // captures the retry clone (no clone is stored when there is no token).
    vi.stubGlobal("localStorage", {
      getItem: (key: string) => (key === "access_token" ? "old-token" : null),
      setItem: () => {},
      removeItem: () => {},
      clear: () => {},
    });
    // Capture the Request handed to the replay `fetch(clonedRequest)`.
    fetchSpy = vi.fn(async () => new Response(null, { status: 200 }));
    vi.stubGlobal("fetch", fetchSpy);
    querySpy = vi.spyOn(queryClient, "query");
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("replays the 401'd request with the original X-Priority carried on the clone", async () => {
    // GIVEN
    querySpy.mockResolvedValue({ access_token: "new-token", refresh_token: "new-refresh" });
    const request = new Request("http://localhost:8000/api/test");

    // WHEN
    await authMiddleware.onRequest?.({ request } as never);
    const response = new Response(null, { status: 401 });
    await authMiddleware.onResponse?.({ request, response } as never);

    // THEN
    expect(fetchSpy).toHaveBeenCalledOnce();
    const replayed = fetchSpy.mock.calls[0]?.[0] as Request;
    expect(replayed.headers.get(PRIORITY_HEADER)).toBe("high");
    expect(replayed.headers.get("Authorization")).toBe("Bearer new-token");
  });
});

describe("apiClient — a shed request", () => {
  let fetchSpy: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    vi.stubGlobal("localStorage", {
      getItem: () => null,
      setItem: () => {},
      removeItem: () => {},
      clear: () => {},
    });
    fetchSpy = vi.fn(async () => shedResponse());
    vi.stubGlobal("fetch", fetchSpy);
    vi.spyOn(Math, "random").mockReturnValue(0);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("hands the caller the user-facing wording once the retries are spent", async () => {
    // GIVEN a server that sheds every attempt

    // WHEN
    const { error, response } = await apiClient.GET("/api/config");

    // THEN
    expect(fetchSpy).toHaveBeenCalledTimes(MAX_RETRIES + 1);
    expect(response.status).toBe(429);
    expect(error).toMatchObject({ errors: [{ message: SHED_USER_MESSAGE }] });
  });
});
