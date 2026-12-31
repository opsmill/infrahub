import { afterEach, describe, expect, test, vi } from "vitest";

import { store } from "@/shared/stores";

import { fetchAllBranches } from "@/entities/branches/domain/use-cases/get-branches";
import { branchesState } from "@/entities/branches/stores";
import type { EventType } from "@/entities/events/domain/model/event";
import { EventDetails } from "@/entities/events/ui/event-details";
import { getNodeLabelFromApi } from "@/entities/nodes/object/api/get-display-label-from-api";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../tests/components/render";
import { generateBranch } from "../../../../tests/fake/branch";
import { generateNodeSchema } from "../../../../tests/fake/schema";

vi.mock("@/entities/nodes/object/api/get-display-label-from-api");
vi.mock("@/entities/branches/domain/use-cases/get-branches");

type NodeLabelApiResult = Awaited<ReturnType<typeof getNodeLabelFromApi>>;

const initialBranches = store.get(branchesState);
const initialSchemas = store.get(nodeSchemasAtom);
const NODE_ID = "18efd7f7-bba7-6d28-2ce0-c517da00697a";
const EVENT_BRANCH = "feature-x";
const CURRENT_BRANCH = generateBranch().name;

const setBranchList = (names: string[]) =>
  store.set(
    branchesState,
    names.map((name) => generateBranch({ id: `branch-${name}`, name, is_default: name === "main" }))
  );

const renderEventOnBranch = () =>
  render(
    <EventDetails
      {...({
        __typename: "StandardEvent",
        id: "event-1",
        event: "infrahub.node.created",
        branch: EVENT_BRANCH,
        occurred_at: "2026-12-10T08:43:58Z",
        account_id: null,
        primary_node: { id: NODE_ID, kind: "BuiltinTag" },
        related_nodes: [],
      } as unknown as EventType)}
    />
  );

describe("EventDetails", () => {
  afterEach(() => {
    vi.resetAllMocks();
    store.set(branchesState, initialBranches);
    store.set(nodeSchemasAtom, initialSchemas);
  });

  test("queries node labels on the event branch while it exists", async () => {
    // GIVEN
    setBranchList(["main", EVENT_BRANCH]);
    vi.mocked(getNodeLabelFromApi).mockResolvedValue({
      data: { BuiltinTag: { edges: [] } },
    } as unknown as NodeLabelApiResult);

    // WHEN
    await renderEventOnBranch();

    // THEN
    await vi.waitFor(() =>
      expect(getNodeLabelFromApi).toHaveBeenCalledWith(
        expect.objectContaining({ objectId: NODE_ID, branchName: EVENT_BRANCH })
      )
    );
  });

  test("queries node labels on the current branch once the event branch is deleted", async () => {
    // GIVEN
    setBranchList(["main"]);
    vi.mocked(fetchAllBranches).mockResolvedValue(store.get(branchesState));
    vi.mocked(getNodeLabelFromApi).mockResolvedValue({
      data: { BuiltinTag: { edges: [] } },
    } as unknown as NodeLabelApiResult);

    // WHEN
    await renderEventOnBranch();

    // THEN
    await vi.waitFor(() =>
      expect(getNodeLabelFromApi).toHaveBeenCalledWith(
        expect.objectContaining({ objectId: NODE_ID, branchName: CURRENT_BRANCH })
      )
    );
    expect(getNodeLabelFromApi).not.toHaveBeenCalledWith(
      expect.objectContaining({ branchName: EVENT_BRANCH })
    );
  });

  test("links and labels a live source missing from the first list", async () => {
    store.set(nodeSchemasAtom, [
      generateNodeSchema({
        kind: "BuiltinTag",
        name: "Tag",
        namespace: "Builtin",
        branch: "aware",
        display_labels: ["name"],
      }),
    ]);
    setBranchList(["main"]);
    vi.mocked(fetchAllBranches).mockResolvedValue([
      ...store.get(branchesState),
      generateBranch({ name: EVENT_BRANCH }),
    ]);
    vi.mocked(getNodeLabelFromApi).mockImplementation(
      async ({ branchName }) =>
        ({
          data: {
            BuiltinTag: {
              edges: [
                {
                  node: {
                    id: NODE_ID,
                    display_label: branchName === EVENT_BRANCH ? "Source tag" : "Working tag",
                    __typename: "BuiltinTag",
                  },
                },
              ],
            },
          },
        }) as unknown as NodeLabelApiResult
    );

    const component = await renderEventOnBranch();

    await expect
      .element(component.getByRole("link", { name: "Source tag" }))
      .toHaveAttribute("href", `/objects/BuiltinTag/${NODE_ID}?branch=${EVENT_BRANCH}`);
    expect(fetchAllBranches).toHaveBeenCalledTimes(1);
    expect(getNodeLabelFromApi).toHaveBeenCalledTimes(1);
  });
});
