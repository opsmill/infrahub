import { afterEach, beforeEach, describe, expect, test } from "vitest";

import { store } from "@/shared/stores";

import { PERMISSION_ALLOW_ALL } from "@/entities/permission/domain/model/permission";
import { nodeSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../../../tests/components/render";
import { generateNodeSchema } from "../../../../../../../tests/fake/schema";
import { ObjectActionsCell } from "./object-actions-cell";

const initialSchemas = store.get(nodeSchemasAtom);
const schema = generateNodeSchema();

describe("ObjectActionsCell", () => {
  beforeEach(() => store.set(nodeSchemasAtom, [schema]));
  afterEach(() => store.set(nodeSchemasAtom, initialSchemas));

  test("identifies the object in each action button's accessible name", async () => {
    // GIVEN
    const firstObjectLabel = "atl1-edge1";
    const secondObjectLabel = "atl1-edge2";

    // WHEN
    const component = await render(
      <>
        <ObjectActionsCell
          objectKind={schema.kind}
          objectId="first-object"
          objectLabel={firstObjectLabel}
          permission={PERMISSION_ALLOW_ALL}
        />
        <ObjectActionsCell
          objectKind={schema.kind}
          objectId="second-object"
          objectLabel={secondObjectLabel}
          permission={PERMISSION_ALLOW_ALL}
        />
      </>
    );

    // THEN
    await expect
      .element(component.getByRole("button", { name: "Actions for atl1-edge1" }))
      .toBeVisible();
    await expect
      .element(component.getByRole("button", { name: "Actions for atl1-edge2" }))
      .toBeVisible();
  });
});
