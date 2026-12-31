import { afterEach, expect, test, vi } from "vitest";

import { convertObject } from "@/entities/nodes/convert/domain/use-cases/convert-object";
import { GetObjectConvertFieldsMapping } from "@/entities/nodes/convert/domain/use-cases/get-object-convert-fields-mapping";

import { render } from "../../../../../tests/components/render";
import { generateNodeCore } from "../../../../../tests/fake/node";
import { generateNodeSchema } from "../../../../../tests/fake/schema";
import { deferred } from "../../../../../tests/helpers/deferred";
import ConvertForm from "./convert-form";

vi.mock("@/entities/nodes/convert/domain/use-cases/convert-object");
vi.mock("@/entities/nodes/convert/domain/use-cases/get-object-convert-fields-mapping");

const initialUrl = window.location.href;
const path = "/objects/BuiltinTag/tag/convert";
const source = path + "?branch=work";

afterEach(() => {
  vi.resetAllMocks();
  window.history.replaceState(null, "", initialUrl);
});

test.each([
  [source, "/objects/TestGroup/new?branch=work"],
  [path, path],
  [path + "?branch=work&at=2026-01-01", path + "?branch=work&at=2026-01-01"],
])("conversion finishing on %s leaves the user at %s", async (current, expected) => {
  window.history.replaceState(null, "", source);
  const request = deferred<Awaited<ReturnType<typeof convertObject>>>();
  vi.mocked(GetObjectConvertFieldsMapping).mockResolvedValue({});
  vi.mocked(convertObject).mockReturnValue(request.promise);
  const page = await render(
    <ConvertForm
      sourceObject={{ ...generateNodeCore({ id: "tag" }) }}
      sourceSchema={generateNodeSchema()}
      targetSchema={generateNodeSchema({ kind: "TestGroup", attributes: [], relationships: [] })}
    />
  );
  await page.getByRole("button", { name: "Convert", exact: true }).click();
  await expect.poll(() => vi.mocked(convertObject).mock.calls.length).toBe(1);

  window.history.replaceState(null, "", current);
  request.resolve(generateNodeCore({ id: "new", __typename: "TestGroup" }));

  await expect.element(page.getByText(/Successfully converted/)).toBeVisible();
  expect(window.location.pathname + window.location.search).toBe(expected);
});
