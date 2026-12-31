import { afterEach, describe, expect, it } from "vitest";

import { render } from "../../../../../tests/components/render";
import { useIpPoolUrls } from "./ip-pool-urls";

function ResourceLink({ resourceId }: { resourceId?: string }) {
  const urls = useIpPoolUrls();
  return <a href={urls.resource("pool", resourceId)}>Resource</a>;
}

const initialUrl = window.location.href;

const openUrl = (search: string) =>
  window.history.replaceState({}, "", `/resource-manager/pool${search}`);

const searchOf = (url: string) => new URLSearchParams(url.split("?")[1] ?? "");

describe("IP pool URLs", () => {
  afterEach(() => {
    window.history.replaceState({}, "", initialUrl);
  });

  it("links a resource prefix and keeps the branch and the IPAM namespace", async () => {
    // GIVEN
    openUrl("?branch=b1&namespace=ns-id&kind=IpamIPPrefix&pagination=nope");

    // WHEN
    const component = await render(<ResourceLink resourceId="resource" />);
    const url =
      component
        .getByRole("link", { name: "Resource", exact: true })
        .element()
        .getAttribute("href") ?? "";

    // THEN
    expect(url.split("?")[0]).toBe("/resource-manager/pool/resources/resource");
    expect(Object.fromEntries(searchOf(url))).toEqual({
      branch: "b1",
      namespace: "ns-id",
      kind: "IpamIPPrefix",
    });
  });

  it("links the pool itself without a resource prefix", async () => {
    // GIVEN
    openUrl("");

    // WHEN
    const component = await render(<ResourceLink />);
    const url =
      component
        .getByRole("link", { name: "Resource", exact: true })
        .element()
        .getAttribute("href") ?? "";

    // THEN
    expect(url).toBe("/resource-manager/pool");
  });
});
