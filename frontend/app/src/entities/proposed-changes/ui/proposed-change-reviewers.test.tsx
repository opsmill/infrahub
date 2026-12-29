import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";
import type { DynamicFormProps } from "@/shared/components/form/dynamic-form";
import type { FormFieldValue } from "@/shared/components/form/type";
import { store } from "@/shared/stores";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import { updateObject } from "@/entities/nodes/object/domain/use-cases/update-object";
import { getPermission } from "@/entities/permission/domain/rules/get-permission";
import { useGetObjectPermissions } from "@/entities/permission/ui/queries/get-object-permissions.query";
import { PROPOSED_CHANGE_OBJECT } from "@/entities/proposed-changes/domain/model/proposed-change";
import { getProposedChangeDetails } from "@/entities/proposed-changes/domain/use-cases/get-proposed-change-details";
import { ProposedChangeEditTrigger } from "@/entities/proposed-changes/ui/proposed-change-edit-trigger";
import { useGetProposedChangeDetails } from "@/entities/proposed-changes/ui/queries/get-proposed-change-details.query";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import {
  openPage,
  passTime,
  useMovableClock,
} from "../../../../tests/components/application-query-client";
import { generateNodePermissionData } from "../../../../tests/fake/permission";
import {
  generateAttributeSchema,
  generateNodeSchema,
  generateRelationshipSchema,
} from "../../../../tests/fake/schema";

const reviewer = (name: string): NodeCore => ({
  id: name,
  display_label: name,
  __typename: "CoreAccount",
});

vi.mock("@/entities/proposed-changes/domain/use-cases/get-proposed-change-details");
vi.mock("@/entities/nodes/object/domain/use-cases/update-object");
vi.mock("@/entities/permission/ui/queries/get-object-permissions.query", () => ({
  useGetObjectPermissions: vi.fn(),
}));
// Stands in for the account picker: it adds Carol to the reviewers that the form starts with.
vi.mock("@/shared/components/form/dynamic-form", () => ({
  default: ({ fields, onSubmit }: DynamicFormProps) => {
    const initialValues = Object.fromEntries(
      fields.map(({ name, defaultValue }) => [name, defaultValue as FormFieldValue])
    );
    const reviewers = initialValues.reviewers?.value as NodeCore[];
    const submittedValues = {
      ...initialValues,
      reviewers: { source: { type: "user" }, value: [...reviewers, reviewer("carol")] },
    } as Record<string, FormFieldValue>;
    return (
      <button type="button" onClick={() => onSubmit?.(submittedValues, { initialValues })}>
        Add Carol and save
      </button>
    );
  },
}));

const detailsWithReviewers = (...names: string[]) =>
  ({
    proposedChangeData: {
      id: "pc-1",
      display_label: "Add edge routers",
      __typename: PROPOSED_CHANGE_OBJECT,
      state: { value: "open" },
      name: { value: "Add edge routers" },
      reviewers: { edges: names.map((name) => ({ node: reviewer(name) })) },
    },
    metadata: {},
  }) as unknown as Awaited<ReturnType<typeof getProposedChangeDetails>>;

function ProposedChangePage() {
  const { data } = useGetProposedChangeDetails({ proposedChangeId: "pc-1" });
  return data ? (
    <ProposedChangeEditTrigger proposedChangesDetails={data.proposedChangeData} />
  ) : null;
}

const openProposedChange = async () => {
  const page = await openPage(<ProposedChangePage />);
  await expect.element(page.getByTestId("edit-button")).toBeVisible();
  return page;
};

const addCarol = async (page: Awaited<ReturnType<typeof openProposedChange>>) => {
  await page.getByTestId("edit-button").click();
  await page.getByRole("button", { name: "Add Carol and save" }).click();
  await vi.waitFor(() => expect(updateObject).toHaveBeenCalled());
};

const savedReviewers = () => vi.mocked(updateObject).mock.lastCall?.[0].data.reviewers;

describe("adding a reviewer to a proposed change that another user has given a new reviewer", () => {
  const initialSchemas = store.get(nodeSchemasAtom);

  beforeEach(() => {
    useMovableClock();
    store.set(nodeSchemasAtom, [
      generateNodeSchema({
        kind: PROPOSED_CHANGE_OBJECT,
        attributes: [generateAttributeSchema({ name: "name", kind: "Text" })],
        relationships: [
          generateRelationshipSchema({
            name: "reviewers",
            peer: "CoreGenericAccount",
            cardinality: "many",
          }),
        ],
      }),
    ]);
    vi.mocked(useGetObjectPermissions).mockReturnValue({
      isPending: false,
      data: getPermission(undefined, { node: generateNodePermissionData({ update: "ALLOW" }) }),
    } as unknown as ReturnType<typeof useGetObjectPermissions>);
    vi.mocked(updateObject).mockResolvedValue({
      id: "pc-1",
    } as unknown as Awaited<ReturnType<typeof updateObject>>);
    vi.mocked(getProposedChangeDetails)
      .mockResolvedValueOnce(detailsWithReviewers("alice"))
      .mockResolvedValue(detailsWithReviewers("alice", "bob"));
  });

  afterEach(async () => {
    await cleanup();
    queryClient.clear();
    store.set(nodeSchemasAtom, initialSchemas);
    vi.useRealTimers();
    vi.resetAllMocks();
  });

  test("keeps the reviewer of the other user when the page was open all the time", async () => {
    // GIVEN
    const page = await openProposedChange();

    // WHEN
    await addCarol(page);

    // THEN
    expect(savedReviewers()).toEqual({
      peers: [{ id: "alice" }, { id: "bob" }, { id: "carol" }],
    });
  });

  test("keeps the reviewer of the other user when the page is opened again 5 seconds later", async () => {
    // GIVEN
    const firstVisit = await openProposedChange();
    await firstVisit.unmount();
    passTime(5);
    const secondVisit = await openProposedChange();

    // WHEN
    await addCarol(secondVisit);

    // THEN
    expect(savedReviewers()).toEqual({
      peers: [{ id: "alice" }, { id: "bob" }, { id: "carol" }],
    });
  });

  test("does not show the form when the current reviewers cannot be loaded", async () => {
    // GIVEN
    const page = await openProposedChange();
    vi.mocked(getProposedChangeDetails).mockReset().mockRejectedValue(new Error("Unavailable"));

    // WHEN
    await page.getByTestId("edit-button").click();

    // THEN
    await expect
      .element(page.getByText("Something went wrong when fetching the proposed change."))
      .toBeVisible();
    expect(page.getByRole("button", { name: "Add Carol and save" }).query()).toBeNull();
  });
});
