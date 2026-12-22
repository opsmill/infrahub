import { expect, it } from "vitest";

import { mergeProfileDefaults } from "./reset-with-profile-defaults";

it("keeps local edits without reverting owners or sources refreshed from the server", () => {
  const inherited = { owners: { status: "not-set" }, sources: { nodes: [], deletedIds: [] } };
  const owners = { status: "no-owner" };
  const sources = { nodes: [{ id: "repo", __typename: "CoreRepository" }], deletedIds: [] };
  const description = { value: "Initial", source: { type: "user" }, metadata: { own: inherited } };
  const next = { ...inherited, owners };
  const result = mergeProfileDefaults(
    { node_metadata: inherited, description },
    { node_metadata: { ...inherited, owners }, description: { ...description, value: "Edited" } },
    {
      node_metadata: { ...inherited, sources },
      description: { ...description, metadata: { own: next } },
    }
  );
  expect(result).toEqual({
    node_metadata: { owners, sources },
    description: { ...description, value: "Edited", metadata: { own: next } },
  });
});
