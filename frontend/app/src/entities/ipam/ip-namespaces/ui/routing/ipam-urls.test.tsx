import { useQueryState } from "nuqs";
import { afterEach, describe, expect, it } from "vitest";

import { QSP } from "@/shared/config/qsp";

import { useIpamHref, useIpamUrls } from "@/entities/ipam/ip-namespaces/ui/routing/ipam-urls";

import { render } from "../../../../../../tests/components/render";

function NamespaceLink({ isDefault }: { isDefault: boolean }) {
  const urls = useIpamUrls();
  return <a href={urls.namespace({ id: "ns-id", isDefault })}>Namespace</a>;
}

function DetailsLink() {
  const href = useIpamHref();
  const [, select] = useQueryState(QSP.IPAM_NAMESPACE);
  return (
    <>
      <button type="button" onClick={() => select("new-ns")}>
        Change namespace
      </button>
      <a href={href("details")}>Details</a>
    </>
  );
}

const initialUrl = window.location.href;

describe("IPAM URLs", () => {
  afterEach(() => {
    window.history.replaceState({}, "", initialUrl);
  });

  it("names a namespace that is not the default one", async () => {
    // GIVEN
    window.history.replaceState({}, "", "/resource-manager/pool?branch=b1");

    // WHEN
    const component = await render(<NamespaceLink isDefault={false} />);

    // THEN
    await expect
      .element(component.getByRole("link"))
      .toHaveAttribute("href", "/ipam?branch=b1&namespace=ns-id");
  });

  it("leaves the parameter out for the default namespace", async () => {
    // GIVEN
    window.history.replaceState({}, "", "/resource-manager/pool?namespace=other");

    // WHEN
    const component = await render(<NamespaceLink isDefault={true} />);

    // THEN
    await expect.element(component.getByRole("link")).toHaveAttribute("href", "/ipam");
  });

  it("refreshes relative tab links when switching namespace without leaving the page", async () => {
    // GIVEN
    window.history.replaceState(
      {},
      "",
      "/ipam?branch=b1&namespace=old&kind=IpamIPPrefix&pagination=2"
    );
    const component = await render(<DetailsLink />);

    // WHEN
    await component.getByRole("button", { name: "Change namespace" }).click();

    // THEN
    const details = component.getByRole("link");
    await expect
      .element(details)
      .toHaveAttribute("href", expect.stringContaining("namespace=new-ns"));
    const [path, search] = (details.element().getAttribute("href") ?? "").split("?");
    expect(path).toBe("details");
    expect(Object.fromEntries(new URLSearchParams(search))).toEqual({
      branch: "b1",
      namespace: "new-ns",
      kind: "IpamIPPrefix",
    });
  });
});
