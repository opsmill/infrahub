/**
 * React Aria tooltips require a prior pointer interaction to "warm up"
 * before they respond to hover events. Call this once before any `.hover()`
 * that needs to trigger a tooltip.
 */
export async function initPointerTracking(locator: {
  click(options?: { position?: { x: number; y: number } }): Promise<void>;
}) {
  await locator.click({ position: { x: 0, y: 0 } });
}

/** The opacity the user sees, which an ancestor of the element can lower. */
export function visibleOpacity(element: Element | null) {
  let opacity = element ? 1 : 0;
  for (let node = element; node; node = node.parentElement) {
    opacity *= Number(getComputedStyle(node).opacity);
  }
  return opacity;
}

type UrlFilter = { name: string; value: unknown };

/** Puts the filters in the URL, as a list page holds them, before the component renders. */
export function seedFilters(filters: UrlFilter[], filterKey = "filters") {
  window.history.replaceState(
    null,
    "",
    `/?${filterKey}=${encodeURIComponent(JSON.stringify(filters))}`
  );
}

export function getAppliedFilters(filterKey = "filters"): UrlFilter[] {
  const raw = new URLSearchParams(window.location.search).get(filterKey);

  return raw ? JSON.parse(raw) : [];
}

export function clearUrlSearch() {
  window.history.replaceState(null, "", window.location.pathname);
}

const URL_WRITE_DELAY_MS = 150;

/**
 * For a test that expects the URL to stay as it is: the filters are written to the URL after the
 * click that applies them returns, so an assertion made at once passes before the write.
 */
export async function waitForUrlWrite() {
  await new Promise((resolve) => setTimeout(resolve, URL_WRITE_DELAY_MS));
}
