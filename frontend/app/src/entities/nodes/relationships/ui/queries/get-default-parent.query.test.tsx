import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";
import { FormContext } from "@/shared/components/form/utils/form-context";

import { getDefaultParentFromApi } from "@/entities/nodes/relationships/api/get-default-parent-from-api";
import { useDefaultParent } from "@/entities/nodes/relationships/ui/queries/get-default-parent.query";

import {
  openPage,
  passTime,
  useMovableClock,
} from "../../../../../../tests/components/application-query-client";
import { generateNodeSchema } from "../../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/relationships/api/get-default-parent-from-api");

const deviceSchema = generateNodeSchema({
  kind: "InfraDevice",
  name: "Device",
  namespace: "Infra",
});

function DeviceField() {
  const { data } = useDefaultParent({ parentRelationship: { peer: "InfraDevice" } });
  return <p>Device: {data?.display_label ?? "none"}</p>;
}

const addInterfaceTo = (deviceName: string) =>
  openPage(
    <FormContext
      value={{
        parentSchema: deviceSchema,
        parentData: { id: deviceName, display_label: deviceName, __typename: "InfraDevice" },
      }}
    >
      <DeviceField />
    </FormContext>
  );

beforeEach(() => {
  useMovableClock();
  vi.mocked(getDefaultParentFromApi).mockResolvedValue({ data: null } as unknown as Awaited<
    ReturnType<typeof getDefaultParentFromApi>
  >);
});

afterEach(async () => {
  await cleanup();
  queryClient.clear();
  vi.useRealTimers();
  vi.resetAllMocks();
});

test("a create form starts with the object it was opened from, right after the same form of another object", async () => {
  // GIVEN
  const firstForm = await addInterfaceTo("atl1-edge1");
  await expect.element(firstForm.getByText("Device: atl1-edge1")).toBeVisible();
  await firstForm.unmount();
  passTime(5);

  // WHEN
  const secondForm = await addInterfaceTo("ord1-edge1");

  // THEN
  await expect.element(secondForm.getByText("Device: ord1-edge1")).toBeVisible();
});
