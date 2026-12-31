import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { store } from "@/shared/stores";

import { deleteObject } from "@/entities/nodes/object/domain/use-cases/delete-object";
import {
  IP_PREFIX_POOL,
  NUMBER_POOL_KIND,
  RESOURCE_GENERIC_KIND,
} from "@/entities/resource-manager/domain/model/pool";
import { IpPoolHeader } from "@/entities/resource-manager/ui/ip-pool/details/ip-pool-header";
import { NumberPoolActionsMenu } from "@/entities/resource-manager/ui/number-pool/details/number-pool-actions-menu";
import { genericSchemasAtom } from "@/entities/schema/stores/schema.atom";

import { render } from "../../../../../tests/components/render";
import { generateIpPrefixPoolData } from "../../../../../tests/fake/ip-pool";
import { generateNumberPoolData } from "../../../../../tests/fake/number-pool";
import { generatePermission } from "../../../../../tests/fake/permission";
import { generateGenericSchema, generateNodeSchema } from "../../../../../tests/fake/schema";
import { deferred } from "../../../../../tests/helpers/deferred";

vi.mock("@/entities/nodes/object/domain/use-cases/delete-object");

const initialUrl = window.location.href;
const initialSchemas = store.get(genericSchemasAtom);

beforeEach(() => {
  store.set(genericSchemasAtom, [generateGenericSchema({ kind: RESOURCE_GENERIC_KIND })]);
});
afterEach(() => {
  vi.resetAllMocks();
  store.set(genericSchemasAtom, initialSchemas);
  window.history.replaceState(null, "", initialUrl);
});

test.each([
  { kind: IP_PREFIX_POOL, changeBranch: true },
  { kind: IP_PREFIX_POOL, changeBranch: false },
  { kind: NUMBER_POOL_KIND, changeBranch: true },
  { kind: NUMBER_POOL_KIND, changeBranch: false },
])(
  "deleting $kind respects navigation while pending, changeBranch=$changeBranch",
  async ({ kind, changeBranch }) => {
    const request = deferred<void>();
    vi.mocked(deleteObject).mockReturnValue(request.promise);
    const path = "/resource-manager/pool";
    window.history.replaceState(null, "", path + "?branch=work");
    const schema = generateNodeSchema({ kind });
    const permission = generatePermission();
    const page = await render(
      kind === IP_PREFIX_POOL ? (
        <IpPoolHeader
          pool={generateIpPrefixPoolData({ id: "pool" })}
          schema={schema}
          permission={permission}
        />
      ) : (
        <NumberPoolActionsMenu
          pool={generateNumberPoolData({ id: "pool" })}
          schema={schema}
          permission={permission}
        />
      )
    );
    await page.getByRole("button", { name: "Actions" }).click();
    await page.getByRole("menuitem", { name: "Delete" }).click();
    await page.getByTestId("modal-delete-confirm").click();
    await expect.poll(() => vi.mocked(deleteObject).mock.calls.length).toBe(1);

    if (changeBranch) window.history.replaceState(null, "", path + "?branch=other");
    request.resolve();

    await expect.element(page.getByText(/Object .* deleted/)).toBeVisible();
    expect(window.location.pathname + window.location.search).toBe(
      changeBranch ? path + "?branch=other" : "/resource-manager/?branch=work"
    );
  }
);
