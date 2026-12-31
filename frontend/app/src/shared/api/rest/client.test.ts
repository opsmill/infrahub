import { focusManager, type MutationOptions, QueryObserver } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PRIORITY_HEADER } from "@/shared/api/priority";
import { displayQueryStaleTime } from "@/shared/api/query-stale-time";
import { MAX_RETRIES } from "@/shared/api/rate-limit/policy";
import { SHED_USER_MESSAGE } from "@/shared/api/rate-limit/shed-envelope";

import { invalidateQueriesExceptSchemaLoad } from "@/entities/schema/ui/queries/invalidate-queries-except-schema-load";
import { schemaQueryKeys } from "@/entities/schema/ui/queries/schema.query-keys";

import { getNextTestStart } from "../../../../tests/components/application-query-client";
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

  const DISPLAY = { staleTime: displayQueryStaleTime };

  const openPage = async (
    queryKey: readonly unknown[] = PAGE_KEY,
    options: { staleTime?: number | typeof displayQueryStaleTime } = DISPLAY
  ) => {
    const queryFn = vi.fn(() => "data");
    await queryClient.query({ queryKey, queryFn, ...options });
    return { sentRequest: queryFn.mock.calls.length === 1 };
  };

  const save = (options: MutationOptions) =>
    queryClient
      .getMutationCache()
      .build(queryClient, options)
      .execute(undefined)
      .catch(() => null);

  beforeEach(() => {
    vi.useFakeTimers({ now: getNextTestStart() });
  });

  afterEach(() => {
    queryClient.clear();
    vi.useRealTimers();
  });

  it.each([
    { query: "without a stale time", options: {}, seconds: 1, sentRequest: false },
    { query: "without a stale time", options: {}, seconds: 2, sentRequest: true },
    { query: "that only displays data", options: DISPLAY, seconds: 29, sentRequest: false },
    { query: "that only displays data", options: DISPLAY, seconds: 30, sentRequest: true },
  ])(
    "sends a query $query again after $seconds seconds: $sentRequest",
    async ({ options, seconds, sentRequest }) => {
      // GIVEN
      await openPage(PAGE_KEY, options);

      // WHEN
      vi.advanceTimersByTime(seconds * 1000);

      // THEN
      expect(await openPage(PAGE_KEY, options)).toEqual({ sentRequest });
    }
  );

  it("loads a list again after a change when a form has read the same data last", async () => {
    // GIVEN
    await openPage();
    await openPage(PAGE_KEY, {});

    // WHEN
    await save({ mutationFn: () => Promise.resolve(null) });

    // THEN
    expect(await openPage()).toEqual({ sentRequest: true });
  });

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

  describe("while a background task can still write the results of a change", () => {
    it.each([
      { loadedAfter: 0, sentRequest: true },
      { loadedAfter: 29, sentRequest: true },
      { loadedAfter: 30, sentRequest: false },
    ])(
      "loads a page opened $loadedAfter seconds after the change again 3 seconds later: $sentRequest",
      async ({ loadedAfter, sentRequest }) => {
        // GIVEN
        await save({ mutationFn: () => Promise.resolve(null) });
        vi.advanceTimersByTime(loadedAfter * 1000);
        await openPage();

        // WHEN
        vi.advanceTimersByTime(3000);

        // THEN
        expect(await openPage()).toEqual({ sentRequest });
      }
    );

    it("loads a page again 3 seconds after it was opened at the end of a merge", async () => {
      // GIVEN
      await invalidateQueriesExceptSchemaLoad(queryClient);
      await openPage();

      // WHEN
      vi.advanceTimersByTime(3000);

      // THEN
      expect(await openPage()).toEqual({ sentRequest: true });
    });
  });

  it("requests a result again after 3 seconds when the server had none yet", async () => {
    // GIVEN
    const queryFn = vi.fn(async () => null);
    const openSummary = () => queryClient.query({ queryKey: ["summary"], queryFn, ...DISPLAY });
    await openSummary();

    // WHEN
    vi.advanceTimersByTime(3000);
    await openSummary();

    // THEN
    expect(queryFn).toHaveBeenCalledTimes(2);
  });

  it("does not load the page on screen again after a change", async () => {
    // GIVEN
    const queryFn = vi.fn(() => "data");
    const page = new QueryObserver(queryClient, { queryKey: PAGE_KEY, queryFn, ...DISPLAY });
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
      onSuccess: () =>
        queryClient.fetchQuery({ queryKey: PAGE_KEY, queryFn: () => "new data", ...DISPLAY }),
    });

    // THEN
    expect(await openPage()).toEqual({ sentRequest: false });
  });

  describe("a request sent before a change whose response arrives after it", () => {
    const requestPage = () => {
      const { promise, resolve } = createResponse();
      const queryFn = vi.fn(() => promise);
      const request = queryClient.query({ queryKey: PAGE_KEY, queryFn, ...DISPLAY });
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
      const page = new QueryObserver(queryClient, { queryKey: PAGE_KEY, queryFn, ...DISPLAY });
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

  it("keeps data that has its own limit fresh after a change", async () => {
    // GIVEN
    const queryFn = vi.fn(async () => "commits");
    const openCommitLog = () =>
      queryClient.query({ queryKey: ["commit-log"], queryFn, staleTime: 60_000 });
    await openCommitLog();

    // WHEN
    await save({ mutationFn: () => Promise.resolve(null) });
    await openCommitLog();

    // THEN
    expect(queryFn).toHaveBeenCalledTimes(1);
  });

  describe("when the user returns to the tab", () => {
    const leaveFor = (seconds: number) => {
      focusManager.setFocused(false);
      vi.advanceTimersByTime(seconds * 1000);
      focusManager.setFocused(true);
    };

    const showPage = (options: { staleTime?: number | typeof displayQueryStaleTime } = DISPLAY) => {
      const queryFn = vi.fn(async () => "data");
      const page = new QueryObserver(queryClient, { queryKey: PAGE_KEY, queryFn, ...options });
      const closePage = page.subscribe(() => undefined);
      return { queryFn, closePage };
    };

    beforeEach(() => {
      queryClient.mount();
    });

    afterEach(() => {
      queryClient.unmount();
      focusManager.setFocused(undefined);
    });

    it.each([
      { seconds: 1, requests: 1 },
      { seconds: 5, requests: 2 },
    ])(
      "has sent $requests requests for the page on screen after $seconds seconds away",
      async ({ seconds, requests }) => {
        // GIVEN
        const { queryFn, closePage } = showPage();
        await vi.advanceTimersByTimeAsync(0);

        // WHEN
        leaveFor(seconds);
        await vi.advanceTimersByTimeAsync(0);

        // THEN
        expect(queryFn).toHaveBeenCalledTimes(requests);
        closePage();
      }
    );

    it("loads a page that was off screen again when the user opens it", async () => {
      // GIVEN
      await openPage();

      // WHEN
      leaveFor(5);

      // THEN
      expect(await openPage()).toEqual({ sentRequest: true });
    });

    it("does not load data again that never becomes too old", async () => {
      // GIVEN
      const { queryFn, closePage } = showPage({ staleTime: Number.POSITIVE_INFINITY });
      await vi.advanceTimersByTimeAsync(0);

      // WHEN
      leaveFor(300);
      await vi.advanceTimersByTimeAsync(0);

      // THEN
      expect(queryFn).toHaveBeenCalledTimes(1);
      closePage();
    });
  });

  describe("after a schema download", () => {
    const download = (schemaHash: string, branchName = "main") =>
      openPage(schemaQueryKeys.load({ branchName, atDate: null, schemaHash }));

    it("loads the menu again when the branch has another schema", async () => {
      // GIVEN
      await download("hash-1");
      await openPage(["main", null, "menu"]);

      // WHEN
      await download("hash-2");

      // THEN
      expect(await openPage(["main", null, "menu"])).toEqual({ sentRequest: true });
    });

    it("reuses the menu when the user opens another branch for the first time", async () => {
      // GIVEN
      await download("hash-1");
      await openPage(["main", null, "menu"]);

      // WHEN
      await download("hash-1", "add-serial");

      // THEN
      expect(await openPage(["main", null, "menu"])).toEqual({ sentRequest: false });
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
