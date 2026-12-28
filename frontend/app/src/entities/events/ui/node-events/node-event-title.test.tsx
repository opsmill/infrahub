import { afterEach, describe, expect, it } from "vitest";

import type { NodeMutatedEvent } from "@/shared/api/graphql/generated/types";
import { store } from "@/shared/stores";

import { branchesState } from "@/entities/branches/stores";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../tests/components/render";
import { generateBranch } from "../../../../../tests/fake/branch";
import { generateEvent } from "../../../../../tests/fake/event";
import { generateNodeSchema } from "../../../../../tests/fake/schema";
import { NodeEventTitle } from "./node-event-title";

function buildEvent(kind: string): NodeMutatedEvent {
  return {
    ...generateEvent({ branch: "main" }),
    __typename: "NodeMutatedEvent",
    primary_node: { id: "node-id", kind, __typename: "RelatedNode" },
    attributes: [],
    relationships: [],
    payload: { data: { node_kind: kind, changelog: { display_label: "Node" } } },
  };
}

describe("NodeEventTitle", () => {
  const initialUrl = window.location.href;
  const initialBranches = store.get(branchesState);
  const initialSchemas = store.get(nodeSchemasAtom);
  afterEach(() => {
    window.history.replaceState(null, "", initialUrl);
    store.set(nodeSchemasAtom, initialSchemas);
    store.set(branchesState, initialBranches);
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
    const feature = generateBranch({ name: "feature" });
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
});
