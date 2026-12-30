import { afterEach, expect, test, vi } from "vitest";

import type { ArtifactEvent } from "@/shared/api/graphql/generated/types";
import { store } from "@/shared/stores";

import { fetchAllBranches } from "@/entities/branches/domain/use-cases/get-branches";
import { branchesState } from "@/entities/branches/stores";
import { getNodeLabelFromApi } from "@/entities/nodes/object/api/get-display-label-from-api";

import { render, renderOnWorkingBranch } from "../../../../../tests/components/render";
import { generateBranch } from "../../../../../tests/fake/branch";
import { generateEvent } from "../../../../../tests/fake/event";
import { deferred } from "../../../../../tests/helpers/deferred";
import { ArtifactEventTitle } from "./artifact-event-title";

vi.mock("@/entities/nodes/object/api/get-display-label-from-api");
vi.mock("@/entities/branches/domain/use-cases/get-branches");

const initialUrl = window.location.href;
const initialBranches = store.get(branchesState);
afterEach(() => {
  window.history.replaceState(null, "", initialUrl);
  vi.resetAllMocks();
  store.set(branchesState, initialBranches);
});

const artifactEvent: ArtifactEvent = {
  ...generateEvent({ event: "infrahub.artifact.created", branch: "source" }),
  __typename: "ArtifactEvent",
  primary_node: { __typename: "RelatedNode", kind: "CoreArtifact", id: "artifact" },
  artifact_definition_id: "definition",
  checksum: "new",
  checksum_previous: null,
  storage_id: "file",
  storage_id_previous: null,
};

test("loads both artifact labels on the same live source as their links after confirmation", async () => {
  const work = generateBranch({ name: "work" });
  store.set(branchesState, [work]);
  const pending = deferred<Awaited<ReturnType<typeof fetchAllBranches>>>();
  vi.mocked(fetchAllBranches).mockReturnValue(pending.promise);
  vi.mocked(getNodeLabelFromApi).mockResolvedValue({ data: {} } as Awaited<
    ReturnType<typeof getNodeLabelFromApi>
  >);
  const component = await renderOnWorkingBranch(<ArtifactEventTitle {...artifactEvent} />, work);

  await expect.poll(() => fetchAllBranches).toHaveBeenCalledTimes(1);
  expect(getNodeLabelFromApi).not.toHaveBeenCalled();
  expect(component.getByRole("link", { name: "definition" }).query()).toBeNull();
  pending.resolve([work, generateBranch({ name: "source" })]);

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

test.each(["source", "another"])(
  "a prior response cannot send labels for a new %s row to the working branch",
  async (branch) => {
    const work = generateBranch({ name: "work" });
    store.set(branchesState, [work]);
    const pending = deferred<Awaited<ReturnType<typeof fetchAllBranches>>>();
    vi.mocked(fetchAllBranches).mockResolvedValueOnce([work]).mockReturnValue(pending.promise);
    vi.mocked(getNodeLabelFromApi).mockResolvedValue({ data: {} } as Awaited<
      ReturnType<typeof getNodeLabelFromApi>
    >);
    window.history.replaceState(null, "", "/activities?branch=work");
    function Rows({ more }: { more?: ArtifactEvent }) {
      return (
        <>
          <ArtifactEventTitle {...artifactEvent} />
          {more && <ArtifactEventTitle {...more} />}
        </>
      );
    }
    const component = await render(<Rows />);
    await expect
      .element(component.getByRole("link", { name: "artifact" }))
      .toHaveAttribute("href", "/objects/CoreArtifact/artifact?branch=work");

    const next = {
      ...artifactEvent,
      branch,
      primary_node: { ...artifactEvent.primary_node!, id: "another-artifact" },
    };
    await component.rerender(<Rows more={next} />);
    await expect.poll(() => fetchAllBranches).toHaveBeenCalledTimes(2);
    await expect
      .element(component.getByRole("link", { name: "artifact", exact: true }))
      .toHaveAttribute("href", "/objects/CoreArtifact/artifact?branch=work");
    expect(getNodeLabelFromApi).not.toHaveBeenCalledWith(
      expect.objectContaining({ objectId: "another-artifact" })
    );

    pending.resolve([work, generateBranch({ name: branch })]);
    await expect
      .element(component.getByRole("link", { name: "another-artifact" }))
      .toHaveAttribute("href", "/objects/CoreArtifact/another-artifact?branch=" + branch);
    expect(getNodeLabelFromApi).toHaveBeenCalledWith(
      expect.objectContaining({ objectId: "another-artifact", branchName: branch })
    );
    expect(fetchAllBranches).toHaveBeenCalledTimes(2);
  }
);
