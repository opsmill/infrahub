import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { NodeMutatedEvent } from "@/shared/api/graphql/generated/types";
import { store } from "@/shared/stores";

import { fetchAllBranches } from "@/entities/branches/domain/use-cases/get-branches";
import { branchesState } from "@/entities/branches/stores";
import { branchesQueryKeys } from "@/entities/branches/ui/queries/branch.query-keys";
import {
  SourceBranchesProvider,
  useSourceBranch,
} from "@/entities/branches/ui/queries/source-branch.query";
import { deletingBranchIdsState } from "@/entities/branches/ui/stores/listed-branches.atom";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../tests/components/render";
import { generateBranch } from "../../../../../tests/fake/branch";
import { generateEvent } from "../../../../../tests/fake/event";
import { generateNodeSchema } from "../../../../../tests/fake/schema";
import { deferred } from "../../../../../tests/helpers/deferred";
import { NodeEventTitle } from "./node-event-title";

vi.mock("@/entities/branches/domain/use-cases/get-branches");

const primary = generateBranch({ name: "primary", is_default: true });
const feature = generateBranch({ name: "feature" });
const source = generateBranch({ name: "source" });

function buildEvent(kind: string, branch = "main"): NodeMutatedEvent {
  return {
    ...generateEvent({ branch }),
    __typename: "NodeMutatedEvent",
    primary_node: { id: "node-id", kind, __typename: "RelatedNode" },
    attributes: [],
    relationships: [],
    payload: { data: { node_kind: kind, changelog: { display_label: "Node" } } },
  };
}

describe("NodeEventTitle", () => {
  const initialUrl = window.location.href;
  const initialDeleting = store.get(deletingBranchIdsState);
  const initialBranches = store.get(branchesState);
  const initialSchemas = store.get(nodeSchemasAtom);
  afterEach(() => {
    vi.mocked(fetchAllBranches).mockReset();
    window.history.replaceState(null, "", initialUrl);
    store.set(nodeSchemasAtom, initialSchemas);
    store.set(branchesState, initialBranches);
    store.set(deletingBranchIdsState, initialDeleting);
  });

  it("keeps the working branch when opening a proposed change recorded on the default branch", async () => {
    window.history.replaceState(null, "", "/activities?branch=feature&kind=IpamPrefix");
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreProposedChange", branch: "agnostic" }),
    ]);
    const component = await render(<NodeEventTitle {...buildEvent("CoreProposedChange")} />);
    await expect
      .element(component.getByRole("link"))
      .toHaveAttribute("href", "/proposed-changes/node-id?branch=feature");
  });

  it("uses the event branch for branch-aware nodes and reacts if the schema changes", async () => {
    window.history.replaceState(null, "", "/activities?branch=feature");
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "TestObject", branch: "aware" })]);
    const component = await render(<NodeEventTitle {...buildEvent("TestObject")} />);
    const link = component.getByRole("link");
    await expect.element(link).toHaveAttribute("href", "/objects/TestObject/node-id?branch=main");
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "TestObject", branch: "agnostic" })]);
    await expect
      .element(link)
      .toHaveAttribute("href", "/objects/TestObject/node-id?branch=feature");
  });

  it("omits the default branch and falls back to the working branch if the source disappears", async () => {
    window.history.replaceState(null, "", "/activities?branch=feature");
    vi.mocked(fetchAllBranches).mockResolvedValue([primary, feature]);
    store.set(branchesState, [feature, generateBranch({ name: "main", is_default: true })]);
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "TestObject", branch: "aware" })]);

    const component = await render(<NodeEventTitle {...buildEvent("TestObject")} />);
    const link = component.getByRole("link");
    await expect.element(link).toHaveAttribute("href", "/objects/TestObject/node-id");

    store.set(branchesState, [feature]);
    await expect
      .element(link)
      .toHaveAttribute("href", "/objects/TestObject/node-id?branch=feature");
  });

  it("ignores a deleting source in both lists and accepts its replacement by id", async () => {
    window.history.replaceState(null, "", "/activities?branch=feature");
    const deleting = generateBranch({ name: "source", id: "old" });
    store.set(branchesState, [primary, feature, deleting]);
    store.set(deletingBranchIdsState, [deleting.id]);
    vi.mocked(fetchAllBranches).mockResolvedValue([primary, feature, deleting]);
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "TestObject", branch: "aware" })]);

    const component = await render(<NodeEventTitle {...buildEvent("TestObject", "source")} />);
    const link = component.getByRole("link");
    await expect
      .element(link)
      .toHaveAttribute("href", "/objects/TestObject/node-id?branch=feature");

    store.set(branchesState, [primary, feature, source]);
    await expect.element(link).toHaveAttribute("href", "/objects/TestObject/node-id?branch=source");
  });

  it("shares one confirmation and restores a deleted source when it reappears", async () => {
    window.history.replaceState(null, "", "/activities?branch=feature");
    store.set(branchesState, [primary, feature]);
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "TestObject", branch: "aware" })]);
    const pending = deferred<Awaited<ReturnType<typeof fetchAllBranches>>>();
    vi.mocked(fetchAllBranches).mockReturnValue(pending.promise);
    const component = await render(
      <>
        <NodeEventTitle {...buildEvent("TestObject", "source")} />
        <NodeEventTitle {...buildEvent("TestObject", "gone")} />
        <NodeEventTitle {...buildEvent("TestObject", "primary")} />
      </>
    );
    const links = component.getByRole("link");
    const path = "/objects/TestObject/node-id";
    await expect.element(links.nth(0)).toHaveAttribute("href", path + "?branch=source");
    await expect.element(links.nth(1)).toHaveAttribute("href", path + "?branch=gone");
    await expect.element(links.nth(2)).toHaveAttribute("href", path);

    pending.resolve([primary, feature, source]);

    await expect.element(links.nth(1)).toHaveAttribute("href", path + "?branch=feature");
    await expect.element(links.nth(0)).toHaveAttribute("href", path + "?branch=source");
    expect(fetchAllBranches).toHaveBeenCalledTimes(1);

    store.set(branchesState, [primary, feature, source, generateBranch({ name: "gone" })]);
    await expect.element(links.nth(1)).toHaveAttribute("href", path + "?branch=gone");
    vi.mocked(fetchAllBranches).mockResolvedValue([
      primary,
      feature,
      source,
      generateBranch({ name: "gone" }),
    ]);
    store.set(branchesState, [primary, feature, source]);
    await expect.poll(() => fetchAllBranches).toHaveBeenCalledTimes(2);
    await expect.element(links.nth(1)).toHaveAttribute("href", path + "?branch=gone");
    await links.nth(0).click();
    expect(window.location.pathname + window.location.search).toBe(path + "?branch=source");
  });

  it("preserves the source when the confirmation fails", async () => {
    store.set(branchesState, [primary, feature]);
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "TestObject", branch: "aware" })]);
    vi.mocked(fetchAllBranches).mockRejectedValue(new Error("offline"));

    let client: QueryClient;
    function SourceLink() {
      client = useQueryClient();
      return <NodeEventTitle {...buildEvent("TestObject", "source")} />;
    }
    const component = await render(<SourceLink />);
    await expect
      .poll(() => client.getQueryState(branchesQueryKeys.sourceConfirmation())?.status)
      .toBe("error");
    const link = component.getByRole("link");
    await expect.element(link).toHaveAttribute("href", "/objects/TestObject/node-id?branch=source");
    await link.click();
    expect(window.location.search).toBe("?branch=source");
  });

  it("updates already mounted links when another row confirms a missing source", async () => {
    window.history.replaceState(null, "", "/activities?branch=feature");
    store.set(branchesState, [primary, feature]);
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "TestObject", branch: "aware" })]);
    vi.mocked(fetchAllBranches)
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValue([primary, feature]);

    let client: QueryClient;
    function Rows({ second = false }: { second?: boolean }) {
      client = useQueryClient();
      return (
        <>
          <NodeEventTitle {...buildEvent("TestObject", "source")} />
          {second && <NodeEventTitle {...buildEvent("TestObject", "source")} />}
        </>
      );
    }
    const component = await render(<Rows />);
    await expect
      .poll(() => client.getQueryState(branchesQueryKeys.sourceConfirmation())?.status)
      .toBe("error");
    const links = component.getByRole("link");
    await expect
      .element(links.first())
      .toHaveAttribute("href", "/objects/TestObject/node-id?branch=source");

    await component.rerender(<Rows second />);

    const fallback = "/objects/TestObject/node-id?branch=feature";
    await expect.element(links.nth(1)).toHaveAttribute("href", fallback);
    await expect.element(links.first()).toHaveAttribute("href", fallback);
    expect(fetchAllBranches).toHaveBeenCalledTimes(2);
  });

  it("keeps a confirmed fallback stable while another row checks the same source", async () => {
    window.history.replaceState(null, "", "/activities?branch=feature");
    store.set(branchesState, [primary, feature]);
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "TestObject", branch: "aware" })]);
    const pending = deferred<Awaited<ReturnType<typeof fetchAllBranches>>>();
    vi.mocked(fetchAllBranches)
      .mockResolvedValueOnce([primary, feature, source])
      .mockReturnValue(pending.promise);
    const rendered = vi.fn();
    function KnownRow() {
      const known = useSourceBranch("feature");
      const confirmed = useSourceBranch("source");
      rendered(known.status, confirmed.status);
      return null;
    }
    const known = <KnownRow />;
    function Rows({ more = false }: { more?: boolean }) {
      return (
        <>
          {known}
          <NodeEventTitle {...buildEvent("TestObject", "gone")} />
          {more && <NodeEventTitle {...buildEvent("TestObject", "gone")} />}
        </>
      );
    }
    const component = await render(<Rows />);
    const links = component.getByRole("link");
    const fallback = "/objects/TestObject/node-id?branch=feature";
    await expect.element(links.first()).toHaveAttribute("href", fallback);
    await expect.poll(() => rendered).toHaveBeenLastCalledWith("available", "available");
    rendered.mockClear();

    await component.rerender(<Rows more />);
    await expect.poll(() => fetchAllBranches).toHaveBeenCalledTimes(2);
    expect(links.first().element().getAttribute("href")).toBe(fallback);
    expect(links.nth(1).element().getAttribute("href")).toBe(
      "/objects/TestObject/node-id?branch=gone"
    );
    pending.resolve([primary, feature, { ...source }]);
    await expect.element(links.nth(1)).toHaveAttribute("href", fallback);
    expect(rendered).not.toHaveBeenCalled();
  });

  it("keeps both rows on the named source when a later confirmation fails", async () => {
    window.history.replaceState(null, "", "/activities?branch=feature");
    store.set(branchesState, [primary, feature]);
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "TestObject", branch: "aware" })]);
    vi.mocked(fetchAllBranches)
      .mockResolvedValueOnce([primary, feature])
      .mockRejectedValueOnce(new Error("offline"));

    let client: QueryClient;
    function Rows({ second = false }: { second?: boolean }) {
      client = useQueryClient();
      return (
        <>
          <NodeEventTitle {...buildEvent("TestObject", "source")} />
          {second && <NodeEventTitle {...buildEvent("TestObject", "source")} />}
        </>
      );
    }
    const component = await render(<Rows />);
    const links = component.getByRole("link");
    await expect
      .element(links.first())
      .toHaveAttribute("href", "/objects/TestObject/node-id?branch=feature");

    await component.rerender(<Rows second />);

    await expect
      .poll(() => client.getQueryState(branchesQueryKeys.sourceConfirmation())?.status)
      .toBe("error");
    const path = "/objects/TestObject/node-id?branch=source";
    await expect.element(links.nth(1)).toHaveAttribute("href", path);
    await expect.element(links.first()).toHaveAttribute("href", path);
    expect(fetchAllBranches).toHaveBeenCalledTimes(2);
  });

  it("does not confirm a branch for a deleted node with no link", async () => {
    store.set(branchesState, [primary, feature]);
    const component = await render(
      <NodeEventTitle {...buildEvent("TestObject", "source")} event="infrahub.node.deleted" />
    );
    await expect.element(component.getByText("Node")).toBeVisible();
    expect(fetchAllBranches).not.toHaveBeenCalled();
  });

  it("requires a fresh list after remounting during an older request", async () => {
    window.history.replaceState(null, "", "/activities?branch=feature");
    store.set(branchesState, [primary, feature]);
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "TestObject", branch: "aware" })]);
    const oldList = deferred<Awaited<ReturnType<typeof fetchAllBranches>>>();
    const nextList = deferred<Awaited<ReturnType<typeof fetchAllBranches>>>();
    vi.mocked(fetchAllBranches)
      .mockReturnValueOnce(oldList.promise)
      .mockReturnValue(nextList.promise);
    const component = await render(
      <SourceBranchesProvider key="first">
        <NodeEventTitle {...buildEvent("TestObject", "gone")} />
      </SourceBranchesProvider>
    );
    await expect.poll(() => fetchAllBranches).toHaveBeenCalledTimes(1);
    await component.rerender(
      <SourceBranchesProvider key="second">
        <NodeEventTitle {...buildEvent("TestObject", "new")} />
      </SourceBranchesProvider>
    );
    oldList.resolve([primary, feature]);
    await expect.poll(() => fetchAllBranches).toHaveBeenCalledTimes(2);
    const link = component.getByRole("link");
    expect(link.element().getAttribute("href")).toBe("/objects/TestObject/node-id?branch=new");
    nextList.resolve([primary, feature]);
    await expect
      .element(link)
      .toHaveAttribute("href", "/objects/TestObject/node-id?branch=feature");
  });

  it("treats a list containing only deleting branches as inconclusive", async () => {
    window.history.replaceState(null, "", "/activities?branch=feature");
    store.set(branchesState, [primary, feature]);
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "TestObject", branch: "aware" })]);
    store.set(deletingBranchIdsState, ["deleting"]);
    vi.mocked(fetchAllBranches).mockResolvedValue([
      generateBranch({ id: "deleting", name: "other" }),
    ]);
    function Status() {
      return <output>{useSourceBranch("source").status}</output>;
    }
    const component = await render(
      <>
        <Status />
        <NodeEventTitle {...buildEvent("TestObject", "source")} />
      </>
    );
    await expect.element(component.getByRole("status")).toHaveTextContent("failed");
    await expect
      .element(component.getByRole("link"))
      .toHaveAttribute("href", "/objects/TestObject/node-id?branch=source");
  });

  it("shares a fresh confirmation for rows that appear during an older request", async () => {
    window.history.replaceState(null, "", "/activities?branch=feature");
    store.set(branchesState, [primary, feature]);
    store.set(nodeSchemasAtom, [generateNodeSchema({ kind: "TestObject", branch: "aware" })]);
    const oldList = deferred<Awaited<ReturnType<typeof fetchAllBranches>>>();
    const newList = deferred<Awaited<ReturnType<typeof fetchAllBranches>>>();
    vi.mocked(fetchAllBranches)
      .mockReturnValueOnce(oldList.promise)
      .mockReturnValue(newList.promise);
    function Rows({ more = false }: { more?: boolean }) {
      return (
        <>
          <NodeEventTitle {...buildEvent("TestObject", "gone")} />
          {more && <NodeEventTitle {...buildEvent("TestObject", "source")} />}
          {more && <NodeEventTitle {...buildEvent("TestObject", "another")} />}
        </>
      );
    }
    const component = await render(<Rows />);
    await expect.poll(() => fetchAllBranches).toHaveBeenCalledTimes(1);
    await component.rerender(<Rows more />);
    oldList.resolve([primary, feature]);
    const links = component.getByRole("link");
    const path = "/objects/TestObject/node-id?branch=";
    await expect.element(links.first()).toHaveAttribute("href", path + "feature");
    await expect.poll(() => fetchAllBranches).toHaveBeenCalledTimes(2);
    await expect.element(links.nth(1)).toHaveAttribute("href", path + "source");
    await expect.element(links.nth(2)).toHaveAttribute("href", path + "another");

    newList.resolve([primary, feature, source]);

    await expect.element(links.nth(2)).toHaveAttribute("href", path + "feature");
    await expect.element(links.nth(1)).toHaveAttribute("href", path + "source");
    expect(fetchAllBranches).toHaveBeenCalledTimes(2);
  });
});
