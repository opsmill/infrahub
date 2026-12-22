import { Provider } from "jotai";
import type React from "react";
import { afterEach, describe, expect, test } from "vitest";
import { cleanup, renderHook } from "vitest-browser-react";

import { store } from "@/shared/stores";

import {
  genericSchemasAtom,
  nodeSchemasAtom,
  profileSchemasAtom,
  templateSchemasAtom,
} from "@/entities/schema/stores/schema.atom";
import { useAllSchemas } from "@/entities/schema/ui/hooks/use-all-schemas";

import {
  generateGenericSchema,
  generateNodeSchema,
  generateProfileSchema,
  generateTemplateSchema,
} from "../../../../../tests/fake/schema";

const wrapper = ({ children }: { children: React.ReactNode }) => (
  <Provider store={store}>{children}</Provider>
);

describe("useAllSchemas", () => {
  afterEach(async () => {
    await cleanup();
    store.set(nodeSchemasAtom, []);
    store.set(genericSchemasAtom, []);
    store.set(profileSchemasAtom, []);
    store.set(templateSchemasAtom, []);
  });

  test("covers every type of schema", async () => {
    // GIVEN
    const node = generateNodeSchema({ kind: "InfraDevice" });
    const generic = generateGenericSchema({ kind: "InfraInterface" });
    const profile = generateProfileSchema({ kind: "ProfileInfraDevice" });
    const template = generateTemplateSchema({ kind: "TemplateInfraDevice" });
    store.set(nodeSchemasAtom, [node]);
    store.set(genericSchemasAtom, [generic]);
    store.set(profileSchemasAtom, [profile]);
    store.set(templateSchemasAtom, [template]);

    // WHEN
    const { result } = await renderHook(() => useAllSchemas(), { wrapper });

    // THEN
    expect(result.current).toEqual([node, generic, profile, template]);
  });
});
