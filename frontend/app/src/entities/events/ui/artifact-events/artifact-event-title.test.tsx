import { afterEach, expect, test, vi } from "vitest";

import type { ArtifactEvent } from "@/shared/api/graphql/generated/types";
import { store } from "@/shared/stores";

import { fetchAllBranches } from "@/entities/branches/domain/use-cases/get-branches";
import { branchesState } from "@/entities/branches/stores";
import { getNodeLabelFromApi } from "@/entities/nodes/object/api/get-display-label-from-api";

import { renderOnWorkingBranch } from "../../../../../tests/components/render";
import { generateBranch } from "../../../../../tests/fake/branch";
import { generateEvent } from "../../../../../tests/fake/event";
import { ArtifactEventTitle } from "./artifact-event-title";

vi.mock("@/entities/nodes/object/api/get-display-label-from-api");
vi.mock("@/entities/branches/domain/use-cases/get-branches");

const initialBranches = store.get(branchesState);
afterEach(() => {
  vi.resetAllMocks();
  store.set(branchesState, initialBranches);
});

test("loads both artifact labels on the same live source as their links after confirmation", async () => {
  const work = generateBranch({ name: "work" });
  store.set(branchesState, [work]);
  vi.mocked(fetchAllBranches).mockResolvedValue([work, generateBranch({ name: "source" })]);
  vi.mocked(getNodeLabelFromApi).mockResolvedValue({ data: {} } as Awaited<
    ReturnType<typeof getNodeLabelFromApi>
  >);
  const event: ArtifactEvent = {
    ...generateEvent({ event: "infrahub.artifact.created", branch: "source" }),
    __typename: "ArtifactEvent",
    primary_node: { __typename: "RelatedNode", kind: "CoreArtifact", id: "artifact" },
    artifact_definition_id: "definition",
    checksum: "new",
    checksum_previous: null,
    storage_id: "file",
    storage_id_previous: null,
  };

  const component = await renderOnWorkingBranch(<ArtifactEventTitle {...event} />, work);

  for (const [kind, objectId] of [
    ["CoreArtifact", "artifact"],
    ["CoreArtifactDefinition", "definition"],
  ] as const) {
    await expect
      .element(component.getByRole("link", { name: objectId }))
      .toHaveAttribute("href", `/objects/${kind}/${objectId}?branch=source`);
    await expect
      .poll(() => getNodeLabelFromApi)
      .toHaveBeenCalledWith(expect.objectContaining({ kind, objectId, branchName: "source" }));
  }
  expect(getNodeLabelFromApi).toHaveBeenCalledTimes(2);
  expect(fetchAllBranches).toHaveBeenCalledTimes(1);
});
