// The inline script of index.html also records its reload under this key, so both count toward one limit.
const LAST_LOAD_KEY = "infrahub.new-version.loaded-at";
const MINIMUM_MS_BETWEEN_LOADS = 10_000;
const VERSION_CHECK_TIMEOUT_MS = 3000;

// Tests replace this, because a browser does not let them replace window.location.reload.
export const __page = {
  reload: () => window.location.reload(),
};

function wasLoadedRecently() {
  return Date.now() - Number(sessionStorage.getItem(LAST_LOAD_KEY)) < MINIMUM_MS_BETWEEN_LOADS;
}

async function serverHasAnotherBuild(signal: AbortSignal) {
  const entryFile = document.querySelector('script[type="module"][src]')?.getAttribute("src");
  if (!entryFile) return false;
  try {
    const response = await fetch("/", {
      cache: "no-store",
      // An overloaded server refuses other requests, but never a page load.
      headers: { Accept: "text/html" },
      signal: AbortSignal.any([signal, AbortSignal.timeout(VERSION_CHECK_TIMEOUT_MS)]),
    });
    return response.ok && !(await response.text()).includes(entryFile);
  } catch {
    return false;
  }
}

/** Reload the page when the server has another build than the one that runs, and tell whether it does so. */
export async function loadNewVersion(signal: AbortSignal) {
  if (wasLoadedRecently() || !(await serverHasAnotherBuild(signal))) return false;

  sessionStorage.setItem(LAST_LOAD_KEY, String(Date.now()));
  __page.reload();
  return true;
}
