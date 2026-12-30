import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";

import { OBJECT_COLUMN_SURFACE } from "@/entities/nodes/columns/domain/rules/column-surfaces";
import type { NodeObject } from "@/entities/nodes/object/domain/model/node";
import { createObject } from "@/entities/nodes/object/domain/use-cases/create-object";
import { getObjects } from "@/entities/nodes/object/domain/use-cases/get-objects";
import { getObjectsCount } from "@/entities/nodes/object/domain/use-cases/get-objects-count";
import { ObjectTable } from "@/entities/nodes/object/ui/object-table/object-table";
import { ObjectTableContext } from "@/entities/nodes/object/ui/object-table/object-table-context";
import { useCreateObjectMutation } from "@/entities/nodes/object/ui/queries/create-object.mutation";

import {
  createPendingResponse,
  openPage,
  passTime,
  useMovableClock,
} from "../../../../../../tests/components/application-query-client";
import { generateNodeCore } from "../../../../../../tests/fake/node";
import { generatePermission } from "../../../../../../tests/fake/permission";
import { generateAttributeSchema, generateNodeSchema } from "../../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/object/domain/use-cases/create-object");
vi.mock("@/entities/nodes/object/domain/use-cases/get-objects");
vi.mock("@/entities/nodes/object/domain/use-cases/get-objects-count");

const DEVICE_KIND = "InfraDevice";
const ACTIVE_DEVICES = [{ name: "status__value", value: "active" }];

const schema = generateNodeSchema({
  kind: DEVICE_KIND,
  attributes: [
    generateAttributeSchema({ name: "name", label: "Name", kind: "Text" }),
    generateAttributeSchema({ name: "status", label: "Status", kind: "Text" }),
  ],
  relationships: [],
});

const activeDevice = (name: string) =>
  ({
    ...generateNodeCore({ id: name, display_label: name, __typename: DEVICE_KIND }),
    name: { value: name },
    status: { value: "active" },
  }) as NodeObject;

const openActiveDevices = () =>
  openPage(
    <ObjectTableContext
      value={{
        baseSchema: schema,
        supportsColumnVisibility: true,
        selectedSchema: schema,
        filters: ACTIVE_DEVICES,
        setFilters: vi.fn(),
        permission: generatePermission(),
        columnSurface: OBJECT_COLUMN_SURFACE,
      }}
    >
      <ObjectTable />
    </ObjectTableContext>
  );

function CreateDevicePage() {
  const { mutate, isSuccess } = useCreateObjectMutation();
  const createDevice = () =>
    mutate({ objectKind: DEVICE_KIND, data: { status: { value: "active" } } });
  return isSuccess ? (
    <p>Device created</p>
  ) : (
    <button type="button" onClick={createDevice}>
      Create device
    </button>
  );
}

beforeEach(() => {
  useMovableClock();
  vi.mocked(getObjects).mockResolvedValue([activeDevice("edge-router")]);
  vi.mocked(createObject).mockResolvedValue(generateNodeCore({ __typename: DEVICE_KIND }));
});

afterEach(async () => {
  await cleanup();
  queryClient.clear();
  vi.useRealTimers();
  vi.resetAllMocks();
});

test("a filtered list counts a new object, also when the user left the list before its first count arrived", async () => {
  // GIVEN
  const countBeforeCreation = createPendingResponse<number>();
  vi.mocked(getObjectsCount).mockReturnValueOnce(countBeforeCreation.response).mockResolvedValue(5);
  const firstVisit = await openActiveDevices();
  await vi.waitFor(() => expect(getObjectsCount).toHaveBeenCalledTimes(1));
  await firstVisit.unmount();
  const createPage = await openPage(<CreateDevicePage />);
  await createPage.getByRole("button", { name: "Create device" }).click();
  await expect.element(createPage.getByText("Device created")).toBeVisible();
  await createPage.unmount();
  countBeforeCreation.respondWith(4);
  await vi.waitFor(() => expect(queryClient.isFetching()).toBe(0));
  passTime(5);

  // WHEN
  const secondVisit = await openActiveDevices();

  // THEN
  await expect.element(secondVisit.getByRole("link", { name: "edge-router" })).toBeVisible();
  await expect.element(secondVisit.getByText("5", { exact: true })).toBeVisible();
  expect(getObjectsCount).toHaveBeenCalledTimes(2);
  expect(getObjectsCount).toHaveBeenLastCalledWith(
    expect.objectContaining({ objectKind: DEVICE_KIND, filters: ACTIVE_DEVICES })
  );
});
