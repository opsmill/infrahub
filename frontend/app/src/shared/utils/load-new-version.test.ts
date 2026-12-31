import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import indexHtml from "../../../index.html?raw";
import { __page, loadNewVersion } from "./load-new-version";

const LAST_LOAD_KEY = "infrahub.new-version.loaded-at";
const RUNNING_ENTRY_FILE = "/assets/index-RunningB.js";

const pageOfBuild = (entryFile: string, init?: ResponseInit) =>
  new Response(`<script type="module" crossorigin src="${entryFile}"></script>`, init);

describe("loadNewVersion", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    // A script added as HTML text is not requested.
    document.head.insertAdjacentHTML(
      "afterbegin",
      `<script type="module" src="${RUNNING_ENTRY_FILE}"></script>`
    );
    vi.stubGlobal("fetch", fetchMock);
    vi.spyOn(__page, "reload").mockImplementation(() => {});
  });

  afterEach(() => {
    document.querySelector(`script[src="${RUNNING_ENTRY_FILE}"]`)?.remove();
    sessionStorage.clear();
    fetchMock.mockReset();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("reloads the page when the server has another build", async () => {
    // GIVEN
    fetchMock.mockResolvedValue(pageOfBuild("/assets/index-NewBuild.js"));

    // WHEN
    const isLoading = await loadNewVersion(new AbortController().signal);

    // THEN
    expect(isLoading).toBe(true);
    expect(__page.reload).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith("/", expect.objectContaining({ cache: "no-store" }));
  });

  it("asks for the version as a page load, which an overloaded server does not refuse", async () => {
    // GIVEN
    fetchMock.mockResolvedValue(pageOfBuild(RUNNING_ENTRY_FILE));

    // WHEN
    await loadNewVersion(new AbortController().signal);

    // THEN
    expect(fetchMock).toHaveBeenCalledWith(
      "/",
      expect.objectContaining({ headers: { Accept: "text/html" } })
    );
  });

  it("does not reload the page when the check is cancelled", async () => {
    // GIVEN
    const controller = new AbortController();
    fetchMock.mockImplementation(
      (_, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => reject(init.signal?.reason));
        })
    );

    // WHEN
    const check = loadNewVersion(controller.signal);
    controller.abort();

    // THEN
    expect(fetchMock.mock.lastCall?.[1]?.signal?.aborted).toBe(true);
    expect(await check).toBe(false);
    expect(__page.reload).not.toHaveBeenCalled();
  });

  it("does not reload the page when the server has the build that runs", async () => {
    // GIVEN
    fetchMock.mockResolvedValue(pageOfBuild(RUNNING_ENTRY_FILE));

    // WHEN
    const isLoading = await loadNewVersion(new AbortController().signal);

    // THEN
    expect(isLoading).toBe(false);
    expect(__page.reload).not.toHaveBeenCalled();
  });

  it("does not reload the page when the server cannot be reached", async () => {
    // GIVEN
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));

    // WHEN
    const isLoading = await loadNewVersion(new AbortController().signal);

    // THEN
    expect(isLoading).toBe(false);
    expect(__page.reload).not.toHaveBeenCalled();
  });

  it("does not reload the page when the server answers with an error", async () => {
    // GIVEN
    fetchMock.mockResolvedValue(pageOfBuild("/assets/index-NewBuild.js", { status: 502 }));

    // WHEN
    const isLoading = await loadNewVersion(new AbortController().signal);

    // THEN
    expect(isLoading).toBe(false);
    expect(__page.reload).not.toHaveBeenCalled();
  });

  it("does not reload the page again within 10 seconds", async () => {
    // GIVEN
    sessionStorage.setItem(LAST_LOAD_KEY, String(Date.now() - 9000));
    fetchMock.mockResolvedValue(pageOfBuild("/assets/index-NewBuild.js"));

    // WHEN
    const isLoading = await loadNewVersion(new AbortController().signal);

    // THEN
    expect(isLoading).toBe(false);
    expect(__page.reload).not.toHaveBeenCalled();
  });

  it("reloads the page again after 10 seconds", async () => {
    // GIVEN
    sessionStorage.setItem(LAST_LOAD_KEY, String(Date.now() - 11_000));
    fetchMock.mockResolvedValue(pageOfBuild("/assets/index-NewBuild.js"));

    // WHEN
    const isLoading = await loadNewVersion(new AbortController().signal);

    // THEN
    expect(isLoading).toBe(true);
    expect(__page.reload).toHaveBeenCalledTimes(1);
  });
});

describe("index.html", () => {
  const PAGE_STARTED = "page started";
  const onMessage = vi.fn((event: MessageEvent) => event.data);
  const countPageStarts = () =>
    onMessage.mock.results.filter(({ value }) => value === PAGE_STARTED).length;

  const openPageWithEntryFile = (entryFile: string) => {
    const frame = document.createElement("iframe");
    frame.srcdoc = indexHtml
      .replace("<head>", `<head><script>parent.postMessage("${PAGE_STARTED}", "*")</script>`)
      .replace("/src/main.tsx", entryFile);
    document.body.append(frame);
  };

  beforeEach(() => {
    window.addEventListener("message", onMessage);
  });

  afterEach(() => {
    window.removeEventListener("message", onMessage);
    onMessage.mockClear();
    document.querySelector("iframe[srcdoc]")?.remove();
    sessionStorage.clear();
  });

  it("reloads the page once when the entry file is missing", async () => {
    // GIVEN
    const missingFile = "/assets/index-Removed1.js";

    // WHEN
    openPageWithEntryFile(missingFile);

    // THEN
    await expect.poll(countPageStarts).toBe(2);
    await new Promise((resolve) => setTimeout(resolve, 500));
    expect(countPageStarts()).toBe(2);
  });

  it("does not reload the page again within 10 seconds when the entry file is missing", async () => {
    // GIVEN
    sessionStorage.setItem(LAST_LOAD_KEY, String(Date.now()));

    // WHEN
    openPageWithEntryFile("/assets/index-Removed1.js");

    // THEN
    await expect.poll(countPageStarts).toBe(1);
    await new Promise((resolve) => setTimeout(resolve, 500));
    expect(countPageStarts()).toBe(1);
  });

  it("does not reload the page when the entry file loads", async () => {
    // GIVEN
    const existingFile = "data:text/javascript,";

    // WHEN
    openPageWithEntryFile(existingFile);

    // THEN
    await expect.poll(countPageStarts).toBe(1);
    await new Promise((resolve) => setTimeout(resolve, 500));
    expect(countPageStarts()).toBe(1);
  });
});
