import { afterEach, describe, expect, it } from "vitest";

import { INFRAHUB_DOC_LOCAL } from "@/shared/config/config";
import { QSP } from "@/shared/config/qsp";
import { store } from "@/shared/stores";

import { branchesState } from "@/entities/branches/stores";
import { RESOURCE_GENERIC_KIND } from "@/entities/resource-manager/domain/model/pool";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render, renderOnWorkingBranch } from "../../../../../../tests/components/render";
import { generateBranch } from "../../../../../../tests/fake/branch";
import { generateNodeSchema } from "../../../../../../tests/fake/schema";
import {
  getDocumentationUrl,
  getObjectDetailsTabSegment,
  useObjectUrls,
  useSourceObjectUrls,
} from "./object-urls";

function ObjectLink({ kind }: { kind: string }) {
  const urls = useObjectUrls();
  return <a href={urls.details(kind, "pool-id", { tab: "ranges/range-id" })}>Pool</a>;
}

function ActionLinks() {
  const urls = useObjectUrls();
  return (
    <>
      <a href={urls.tasks("pool-id")}>Tasks</a>
      <a href={urls.graphqlSandbox("CoreNumberPool", "pool-id")}>GraphQL</a>
    </>
  );
}

describe("useObjectUrls", () => {
  const initialBranches = store.get(branchesState);
  const initialNodeSchemas = store.get(nodeSchemasAtom);

  afterEach(() => {
    store.set(branchesState, initialBranches);
    store.set(nodeSchemasAtom, initialNodeSchemas);
  });

  it("honors an explicit branch even for an agnostic object with a different event source", async () => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreProposedChange", branch: "agnostic" }),
    ]);

    function ChangeLink() {
      const urls = useSourceObjectUrls("origin");
      const href = urls.details("CoreProposedChange", "change", {
        branch: "review",
        tab: "data",
      });
      return <a href={href}>Review</a>;
    }

    const component = await render(<ChangeLink />);
    await expect
      .element(component.getByRole("link"))
      .toHaveAttribute("href", "/proposed-changes/change/data?branch=review");
  });

  it.each([
    ["review", "/objects/BuiltinTag/tag?branch=review"],
    [null, "/objects/BuiltinTag/tag"],
    [undefined, "/objects/BuiltinTag/tag?branch=origin"],
  ])("resolves an aware source with explicit branch %s", async (branch, expected) => {
    const work = generateBranch({ name: "work" });
    store.set(branchesState, [
      generateBranch({ name: "primary", is_default: true }),
      work,
      generateBranch({ name: "origin" }),
    ]);
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "BuiltinTag", branch: "aware" })]);

    function TagLink() {
      const urls = useSourceObjectUrls("origin");
      return <a href={urls.details("BuiltinTag", "tag", { branch })}>Tag</a>;
    }

    const component = await renderOnWorkingBranch(<TagLink />, work);
    await expect.element(component.getByRole("link")).toHaveAttribute("href", expected);
  });

  it("appends the tab segment to the pool's address", async () => {
    // GIVEN
    store.set(nodeSchemasAtom, [
      generateNodeSchema({
        kind: "CoreNumberPool",
        name: "NumberPool",
        namespace: "Core",
        inherit_from: [RESOURCE_GENERIC_KIND],
      }),
    ]);

    // WHEN
    const component = await render(<ObjectLink kind="CoreNumberPool" />);

    // THEN
    await expect
      .element(component.getByRole("link"))
      .toHaveAttribute("href", "/resource-manager/pool-id/ranges/range-id");
  });
});

describe("getObjectDetailsTabSegment", () => {
  it("returns the tab segment after the object id", () => {
    // WHEN
    const tabSegment = getObjectDetailsTabSegment(
      "/objects/InfraDevice/device-1/interfaces",
      "device-1"
    );

    // THEN
    expect(tabSegment).toBe("interfaces");
  });

  it("returns only the tab when the path goes deeper than the tab", () => {
    // WHEN
    const tabSegment = getObjectDetailsTabSegment(
      "/objects/InfraDevice/device-1/tasks/task-1",
      "device-1"
    );

    // THEN
    expect(tabSegment).toBe("tasks");
  });

  it.each([
    "/objects/InfraDevice/device-1/",
    "/objects/InfraDevice/device-1/convert",
    "/objects/InfraDevice/device-1/convert/",
  ])("returns undefined on %s, which is not a tab", (pathname) => {
    // WHEN
    const tabSegment = getObjectDetailsTabSegment(pathname, "device-1");

    // THEN
    expect(tabSegment).toBeUndefined();
  });
});

describe("useObjectUrls().tasks", () => {
  it("filters the tasks list on the node id", async () => {
    // WHEN
    const component = await render(<ActionLinks />);
    const url = component.getByRole("link", { name: "Tasks" }).element().getAttribute("href");

    // THEN
    expect(url).toBe(
      `/tasks?${QSP.FILTER}=${encodeURIComponent('[{"name":"node__value","value":"pool-id"}]')}`
    );
  });
});

describe("useObjectUrls().graphqlSandbox", () => {
  it("opens the sandbox with a query for the node by id", async () => {
    // WHEN
    const component = await render(<ActionLinks />);
    const url =
      component.getByRole("link", { name: "GraphQL" }).element().getAttribute("href") ?? "";

    // THEN
    const [path, search] = url.split("?");
    const query = new URLSearchParams(search).get("query");
    expect(path).toBe("/graphql");
    expect(query).toContain("CoreNumberPool");
    expect(query).toContain('ids: ["pool-id"]');
    expect(query).toContain("display_label");
  });
});

describe("getDocumentationUrl", () => {
  it("keeps an absolute documentation url", () => {
    // WHEN
    const url = getDocumentationUrl("https://example.com/pools");

    // THEN
    expect(url).toBe("https://example.com/pools");
  });

  it("prefixes a relative documentation path with the local docs url", () => {
    // WHEN
    const url = getDocumentationUrl("/topics/resource-manager");

    // THEN
    expect(url).toBe(`${INFRAHUB_DOC_LOCAL}/topics/resource-manager`);
  });
});
