import { createPath, parsePath } from "react-router";

type Query = Record<string, string | null | undefined>;

export function buildHref(path: string, defaults: Query, overrides: Query = {}): string {
  if (!path || path.startsWith("//") || /^[a-z][a-z\d+.-]*:/i.test(path)) return path;

  const destination = parsePath(path);
  const params = new URLSearchParams(destination.search);
  for (const [key, value] of Object.entries(defaults)) {
    if (value != null && !params.has(key)) params.set(key, value);
  }
  for (const [key, value] of Object.entries(overrides)) {
    if (value === null) params.delete(key);
    else if (value !== undefined) params.set(key, value);
  }

  return createPath({
    ...destination,
    pathname: destination.pathname ?? "",
    search: params.toString(),
  });
}
