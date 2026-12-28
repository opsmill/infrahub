import { expect, test, vi } from "vitest";

import type { GroupEvent } from "@/shared/api/graphql/generated/types";

import { render } from "../../../../../tests/components/render";
import { generateEvent } from "../../../../../tests/fake/event";
import { GroupEventTitle } from "./group-event-title";

vi.mock("@/entities/nodes/object/ui/node-label", () => ({
  NodeLabel: ({ id }: { id: string }) => <span>{id}</span>,
}));

test.each([
  { action: "added", visible: 3, remaining: 3 },
  { action: "removed", visible: 5, remaining: 1 },
])(
  "links the group and counts hidden members when $action",
  async ({ action, visible, remaining }) => {
    const event: GroupEvent = {
      ...generateEvent({ branch: "origin", event: "infrahub.group.member_" + action }),
      __typename: "GroupEvent",
      ancestors: [],
      members: [],
      primary_node: { __typename: "RelatedNode", id: "group", kind: "CoreGroup" },
      related_nodes: Array.from({ length: 6 }, (_, i) => ({
        __typename: "RelatedNode",
        id: "tag-" + i,
        kind: "BuiltinTag",
      })),
    };

    const component = await render(<GroupEventTitle {...event} />);
    expect(component.getByRole("link").elements()).toHaveLength(visible + 1);
    await expect.element(component.getByText(`(+${remaining})`)).toBeVisible();
    await expect
      .element(component.getByRole("link", { name: "tag-0" }))
      .toHaveAttribute("href", "/objects/BuiltinTag/tag-0?branch=origin");
    await expect
      .element(component.getByRole("link", { name: "group" }))
      .toHaveAttribute("href", "/objects/CoreGroup/group?branch=origin");
  }
);
