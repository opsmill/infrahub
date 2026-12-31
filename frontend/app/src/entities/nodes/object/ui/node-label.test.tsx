import { afterEach, describe, expect, test, vi } from "vitest";

import { store } from "@/shared/stores";

import { fetchAllBranches } from "@/entities/branches/domain/use-cases/get-branches";
import { branchesState } from "@/entities/branches/stores";
import { getNodeLabelFromApi } from "@/entities/nodes/object/api/get-display-label-from-api";
import { NodeLabel } from "@/entities/nodes/object/ui/node-label";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../tests/components/render";
import { generateBranch } from "../../../../../tests/fake/branch";
import { generateNodeSchema } from "../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/object/api/get-display-label-from-api");
vi.mock("@/entities/branches/domain/use-cases/get-branches");

type NodeLabelApiResult = Awaited<ReturnType<typeof getNodeLabelFromApi>>;

const NODE_ID = "18a2e83c-0e80-fa90-3392-c51809fb54cf";
const EXISTING_BRANCH = "feature-open";

const setBranchList = (names: string[]) =>
  store.set(
    branchesState,
    names.map((name) => generateBranch({ id: `branch-${name}`, name, is_default: name === "main" }))
  );

const mockEmptyLabel = () =>
  vi.mocked(getNodeLabelFromApi).mockResolvedValue({
    data: { CoreAccount: { edges: [] } },
  } as unknown as NodeLabelApiResult);

const mockLabelOnlyAt = (date: Date, displayLabel: string) =>
  vi.mocked(getNodeLabelFromApi).mockImplementation(
    async ({ atDate }) =>
      ({
        data: {
          CoreAccount: {
            edges:
              atDate?.getTime() === date.getTime()
                ? [
                    {
                      node: {
                        id: NODE_ID,
                        hfid: null,
                        display_label: displayLabel,
                        __typename: "CoreAccount",
                      },
                    },
                  ]
                : [],
          },
        },
      }) as unknown as NodeLabelApiResult
  );

describe("NodeLabel", () => {
  afterEach(() => {
    vi.resetAllMocks();
    store.set(branchesState, []);
    store.set(nodeSchemasAtom, []);
  });

  test("shows the node id without querying a branch that no longer exists", async () => {
    // GIVEN
    setBranchList(["main"]);
    vi.mocked(fetchAllBranches).mockResolvedValue(store.get(branchesState));

    // WHEN
    const component = await render(
      <NodeLabel id={NODE_ID} kind="CoreAccount" branch="merged-and-deleted" />
    );

    // THEN
    await expect.element(component.getByText(NODE_ID)).toBeVisible();
    expect(getNodeLabelFromApi).not.toHaveBeenCalled();
  });

  test("shows the node id when the query returns no node", async () => {
    // GIVEN
    mockEmptyLabel();

    // WHEN
    const component = await render(<NodeLabel id={NODE_ID} kind="CoreAccount" />);

    // THEN
    await expect.element(component.getByText(NODE_ID)).toBeVisible();
    expect(getNodeLabelFromApi).toHaveBeenCalledTimes(1);
  });

  test("shows the label the node had at a time it existed when it no longer exists", async () => {
    // GIVEN
    const occurredAt = new Date("2026-03-04T10:00:00Z");
    store.set(nodeSchemasAtom, [
      generateNodeSchema({ kind: "CoreAccount", namespace: "Core", name: "Account" }),
    ]);
    mockLabelOnlyAt(occurredAt, "John Doe");

    // WHEN
    const component = await render(
      <NodeLabel id={NODE_ID} kind="CoreAccount" fallbackAtDate={occurredAt} />
    );

    // THEN
    await expect.element(component.getByText("John Doe")).toBeVisible();
    expect(getNodeLabelFromApi).toHaveBeenCalledWith(
      expect.objectContaining({ objectId: NODE_ID, atDate: occurredAt })
    );
  });

  test("shows the node id when the node is not found at the time it existed either", async () => {
    // GIVEN
    mockEmptyLabel();

    // WHEN
    const component = await render(
      <NodeLabel
        id={NODE_ID}
        kind="CoreAccount"
        fallbackAtDate={new Date("2026-03-04T10:00:00Z")}
      />
    );

    // THEN
    await expect.element(component.getByText(NODE_ID)).toBeVisible();
    expect(getNodeLabelFromApi).toHaveBeenCalledTimes(2);
  });

  test("queries an existing branch as given", async () => {
    // GIVEN
    setBranchList(["main", EXISTING_BRANCH]);
    mockEmptyLabel();

    // WHEN
    await render(<NodeLabel id={NODE_ID} kind="CoreAccount" branch={EXISTING_BRANCH} />);

    // THEN
    await vi.waitFor(() =>
      expect(getNodeLabelFromApi).toHaveBeenCalledWith(
        expect.objectContaining({ objectId: NODE_ID, branchName: EXISTING_BRANCH })
      )
    );
    expect(getNodeLabelFromApi).toHaveBeenCalledTimes(1);
  });

  test("requests the label once its branch is added to the branch list", async () => {
    // GIVEN
    const createdElsewhere = "created-elsewhere";
    setBranchList(["main"]);
    vi.mocked(fetchAllBranches).mockResolvedValue(store.get(branchesState));
    mockEmptyLabel();
    const component = await render(
      <NodeLabel id={NODE_ID} kind="CoreAccount" branch={createdElsewhere} />
    );
    await expect.element(component.getByText(NODE_ID)).toBeVisible();
    expect(getNodeLabelFromApi).not.toHaveBeenCalled();

    // WHEN
    setBranchList(["main", createdElsewhere]);

    // THEN
    await vi.waitFor(() =>
      expect(getNodeLabelFromApi).toHaveBeenCalledWith(
        expect.objectContaining({ objectId: NODE_ID, branchName: createdElsewhere })
      )
    );
    expect(getNodeLabelFromApi).toHaveBeenCalledTimes(1);
  });
});
