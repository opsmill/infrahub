import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { cleanup } from "vitest-browser-react";

import { queryClient } from "@/shared/api/rest/client";
import { store } from "@/shared/stores";

import type { NodeCore, NodeObjectWithMetadata } from "@/entities/nodes/object/domain/model/node";
import { getObject } from "@/entities/nodes/object/domain/use-cases/get-object";
import { ObjectAttributeRow } from "@/entities/nodes/object/ui/object-details/object-data-display/object-attribute-row";
import { useGetObject } from "@/entities/nodes/object/ui/queries/get-object.query";
import { getRelationships } from "@/entities/nodes/relationships/domain/use-cases/get-relationships";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import {
  openPage,
  useMovableClock,
} from "../../../../../../tests/components/application-query-client";
import { generateNodeAttributeWithMetadata } from "../../../../../../tests/fake/node";
import { generateAttributeSchema, generateNodeSchema } from "../../../../../../tests/fake/schema";

vi.mock("@/entities/nodes/object/domain/use-cases/get-object");
vi.mock("@/entities/nodes/relationships/domain/use-cases/get-relationships");

const nameSchema = generateAttributeSchema({ name: "name", label: "Name" });
const deviceSchema = generateNodeSchema({ kind: "TestDevice", attributes: [nameSchema] });
const accountSchema = generateNodeSchema({ kind: "CoreAccount", name: "Account" });

const account = (name: string): NodeCore => ({
  id: name,
  display_label: name,
  __typename: "CoreAccount",
});

const deviceWithSources = (...names: string[]) =>
  ({
    id: "device-1",
    display_label: "atl1-edge1",
    __typename: "TestDevice",
    name: generateNodeAttributeWithMetadata({
      value: "atl1-edge1",
      sources: { nodes: names.map(account), deletedIds: [] },
      permissions: { edit: "ALLOW" },
    }),
  }) as unknown as NodeObjectWithMetadata;

function DevicePage() {
  const { data } = useGetObject({ objectSchema: deviceSchema, objectId: "device-1" });
  if (!data) return null;
  const device = data as NodeObjectWithMetadata;
  return (
    <ObjectAttributeRow
      attributeSchema={nameSchema}
      attributeData={device.name as ReturnType<typeof generateNodeAttributeWithMetadata>}
      objectData={device}
    />
  );
}

const initialSchemas = store.get(nodeSchemasAtom);

beforeEach(() => {
  useMovableClock();
  store.set(nodeSchemasAtom, [deviceSchema, accountSchema]);
  vi.mocked(getRelationships).mockResolvedValue([]);
});

afterEach(async () => {
  await cleanup();
  queryClient.clear();
  store.set(nodeSchemasAtom, initialSchemas);
  vi.useRealTimers();
  vi.resetAllMocks();
});

test("the metadata form starts with the sources that the server holds when the user starts editing", async () => {
  // GIVEN
  vi.mocked(getObject)
    .mockResolvedValueOnce(deviceWithSources("NetBox"))
    .mockResolvedValue(deviceWithSources("NetBox", "Nautobot"));
  const page = await openPage(<DevicePage />);
  await page.getByRole("button", { name: "View metadata" }).click();

  // WHEN
  await page.getByRole("button", { name: "Edit metadata" }).click();

  // THEN
  await expect.element(page.getByRole("button", { name: "Save" })).toBeVisible();
  await expect.element(page.getByText("NetBox")).toBeVisible();
  await expect.element(page.getByText("Nautobot")).toBeVisible();
});
